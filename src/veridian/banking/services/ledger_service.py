"""Ledger service managing double-entry bookkeeping with hash chain integrity."""

from __future__ import annotations

import copy
import threading
import uuid
from decimal import Decimal
from typing import TYPE_CHECKING

from ..enums import EntryType
from ..ledger import DoubleEntryViolationError, LedgerChain, LedgerEntry

if TYPE_CHECKING:
    from datetime import datetime


class LedgerService:
    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._chains: dict[str, LedgerChain] = {}
        self._global_chain = LedgerChain()

    def get_chain(self, account_id: str) -> LedgerChain:
        # Compatibility API: callers must not mutate the returned chain directly.
        with self._lock:
            if account_id not in self._chains:
                self._chains[account_id] = LedgerChain()
            return self._chains[account_id]

    @property
    def global_chain(self) -> LedgerChain:
        return self._global_chain

    def create_entry(
        self,
        transaction_id: str,
        account_id: str,
        entry_type: EntryType,
        amount: Decimal,
        currency: str,
        balance_before: Decimal,
        balance_after: Decimal,
        description: str = "",
        metadata: dict | None = None,
        tenant_id: str = "legacy",
    ) -> LedgerEntry:
        with self._lock:
            entry = LedgerEntry(
                id=str(uuid.uuid4()),
                transaction_id=transaction_id,
                account_id=account_id,
                entry_type=entry_type,
                amount=amount,
                currency=currency,
                balance_before=balance_before,
                balance_after=balance_after,
                description=description,
                metadata=metadata or {},
                tenant_id=tenant_id,
                hash_version=2,
            )

            # Account chains and the global chain have different predecessor hashes.
            # Never append the same mutable object to both: each append seals the entry
            # in place, so sharing it would rewrite the hash already stored in the
            # first chain and silently invalidate that chain.
            account_chain = self.get_chain(account_id)
            account_length = len(account_chain.entries)
            global_length = len(self._global_chain.entries)
            try:
                account_entry = copy.copy(entry)
                account_chain.append(account_entry)

                global_entry = copy.copy(entry)
                self._global_chain.append(global_entry)
                return global_entry
            except BaseException:
                del account_chain.entries[account_length:]
                del self._global_chain.entries[global_length:]
                raise

    def create_double_entry(
        self,
        transaction_id: str,
        debit_account_id: str,
        credit_account_id: str,
        amount: Decimal,
        currency: str,
        debit_balance_before: Decimal,
        debit_balance_after: Decimal,
        credit_balance_before: Decimal,
        credit_balance_after: Decimal,
        description: str = "",
        metadata: dict | None = None,
        tenant_id: str = "legacy",
    ) -> tuple[LedgerEntry, LedgerEntry]:
        with self._lock:
            if debit_account_id == credit_account_id:
                raise DoubleEntryViolationError("Debit and credit accounts must be different")

            debit_chain = self.get_chain(debit_account_id)
            credit_chain = self.get_chain(credit_account_id)
            debit_length = len(debit_chain.entries)
            credit_length = len(credit_chain.entries)
            global_length = len(self._global_chain.entries)
            try:
                debit_entry = self.create_entry(
                    transaction_id=transaction_id,
                    account_id=debit_account_id,
                    entry_type=EntryType.DEBIT,
                    amount=amount,
                    currency=currency,
                    balance_before=debit_balance_before,
                    balance_after=debit_balance_after,
                    description=description,
                    metadata=metadata,
                    tenant_id=tenant_id,
                )

                credit_entry = self.create_entry(
                    transaction_id=transaction_id,
                    account_id=credit_account_id,
                    entry_type=EntryType.CREDIT,
                    amount=amount,
                    currency=currency,
                    balance_before=credit_balance_before,
                    balance_after=credit_balance_after,
                    description=description,
                    metadata=metadata,
                    tenant_id=tenant_id,
                )

            except BaseException:
                del debit_chain.entries[debit_length:]
                del credit_chain.entries[credit_length:]
                del self._global_chain.entries[global_length:]
                raise

            return debit_entry, credit_entry

    def get_balance(self, account_id: str) -> Decimal:
        with self._lock:
            return self.get_chain(account_id).get_account_balance(account_id)

    def get_entries(self, account_id: str) -> list[LedgerEntry]:
        with self._lock:
            return copy.deepcopy(self.get_chain(account_id).get_account_entries(account_id))

    def get_consistent_snapshot(self) -> dict:
        """Return a detached view of all chains under one service lock."""
        with self._lock:
            account_entries = {
                account_id: tuple(copy.deepcopy(entry) for entry in chain.entries)
                for account_id, chain in self._chains.items()
            }
            return {
                "global_entries": tuple(copy.deepcopy(entry) for entry in self._global_chain.entries),
                "account_entries": account_entries,
                "global_integrity": self._global_chain.verify_integrity(),
                "account_integrity": {key: chain.verify_integrity() for key, chain in self._chains.items()},
            }

    def _require_tenant_id(self, tenant_id: str) -> str:
        if not isinstance(tenant_id, str) or not tenant_id.strip():
            raise ValueError("A valid tenant_id is required")
        return tenant_id.strip()

    def get_balance_for_tenant(self, account_id: str, tenant_id: str) -> Decimal:
        """Calculate a balance from entries belonging only to tenant_id."""
        tenant_id = self._require_tenant_id(tenant_id)
        with self._lock:
            entries = (
                entry for entry in self.get_chain(account_id).get_account_entries(account_id)
                if entry.tenant_id == tenant_id
            )
            entries = copy.deepcopy(list(entries))
        balance = Decimal("0.00")
        for entry in entries:
            if entry.entry_type == EntryType.CREDIT:
                balance += entry.amount
            else:
                balance -= entry.amount
        return balance

    def get_entries_for_tenant(self, account_id: str, tenant_id: str) -> list[LedgerEntry]:
        """List account ledger entries without crossing tenant boundaries."""
        tenant_id = self._require_tenant_id(tenant_id)
        with self._lock:
            return copy.deepcopy([
                entry for entry in self.get_chain(account_id).get_account_entries(account_id)
                if entry.tenant_id == tenant_id
            ])

    def get_transaction_entries_for_tenant(
        self, transaction_id: str, tenant_id: str
    ) -> list[LedgerEntry]:
        """Return transaction legs only when they belong to the requested tenant."""
        tenant_id = self._require_tenant_id(tenant_id)
        with self._lock:
            return copy.deepcopy([
                entry for entry in self._global_chain.get_entries_for_transaction(transaction_id)
                if entry.tenant_id == tenant_id
            ])

    def get_statement_for_tenant(
        self,
        account_id: str,
        tenant_id: str,
        from_date: datetime | None = None,
        to_date: datetime | None = None,
        limit: int = 100,
    ) -> list[LedgerEntry]:
        tenant_id = self._require_tenant_id(tenant_id)
        if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= 500:
            raise ValueError("limit must be an integer between 1 and 500")
        entries = self.get_entries_for_tenant(account_id, tenant_id)
        if from_date:
            entries = [entry for entry in entries if entry.timestamp >= from_date]
        if to_date:
            entries = [entry for entry in entries if entry.timestamp <= to_date]
        return entries[-limit:]

    def get_transaction_entries(self, transaction_id: str) -> list[LedgerEntry]:
        with self._lock:
            return copy.deepcopy(self._global_chain.get_entries_for_transaction(transaction_id))

    def verify_integrity(self, account_id: str | None = None) -> bool:
        with self._lock:
            if account_id:
                return self.get_chain(account_id).verify_integrity()
            return self._global_chain.verify_integrity()

    def verify_double_entry(self, transaction_id: str) -> bool:
        with self._lock:
            return self._global_chain.verify_double_entry(transaction_id)

    def get_statement(
        self,
        account_id: str,
        from_date: datetime | None = None,
        to_date: datetime | None = None,
        limit: int = 100,
    ) -> list[LedgerEntry]:
        entries = self.get_entries(account_id)
        if from_date:
            entries = [e for e in entries if e.timestamp >= from_date]
        if to_date:
            entries = [e for e in entries if e.timestamp <= to_date]
        return entries[-limit:]

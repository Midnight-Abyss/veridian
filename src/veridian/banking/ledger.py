"""Double-entry immutable ledger with cryptographic hash chain."""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field
from datetime import datetime, timezone
from decimal import Decimal

from .enums import EntryType


class LedgerError(Exception):
    pass


class ChainIntegrityError(LedgerError):
    pass


class DoubleEntryViolationError(LedgerError):
    pass


@dataclass
class LedgerEntry:
    id: str
    transaction_id: str
    account_id: str
    entry_type: EntryType
    amount: Decimal
    currency: str
    balance_before: Decimal
    balance_after: Decimal
    timestamp: datetime = field(default_factory=lambda: datetime.now(timezone.utc))
    hash: str = ""
    previous_hash: str = ""
    description: str = ""
    metadata: dict = field(default_factory=dict)
    tenant_id: str = "legacy"
    hash_version: int = 1

    def compute_hash(self) -> str:
        # SQLite may return timezone-naive datetimes even when the original
        # value was UTC-aware. Treat naive persisted timestamps as UTC and
        # canonicalize aware values to UTC so a database round-trip does not
        # invalidate an otherwise unchanged ledger hash.
        timestamp = self.timestamp
        if timestamp.tzinfo is None:
            timestamp = timestamp.replace(tzinfo=timezone.utc)
        else:
            timestamp = timestamp.astimezone(timezone.utc)
        if self.hash_version == 1:
            # Preserve the original digest contract for historical ledger rows.
            payload = (
                f"{self.previous_hash}{self.transaction_id}{self.account_id}{self.amount}{timestamp.isoformat()}{self.entry_type.value}"
            )
            encoded = payload.encode()
        elif self.hash_version == 2:
            # Bind every material ledger attribute using deterministic JSON.
            v2_payload = {
                "version": 2,
                "previous_hash": self.previous_hash,
                "id": self.id,
                "tenant_id": self.tenant_id,
                "transaction_id": self.transaction_id,
                "account_id": self.account_id,
                "entry_type": self.entry_type.value,
                "amount": str(self.amount),
                "currency": self.currency,
                "balance_before": str(self.balance_before),
                "balance_after": str(self.balance_after),
                "timestamp": timestamp.isoformat(),
                "description": self.description,
                "metadata": self.metadata,
            }
            encoded = json.dumps(
                v2_payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False
            ).encode("utf-8")
        else:
            raise ValueError(f"Unsupported ledger hash version: {self.hash_version}")
        return hashlib.sha256(encoded).hexdigest()

    def seal(self, previous_hash: str) -> None:
        self.previous_hash = previous_hash
        self.hash = self.compute_hash()

    def verify(self) -> bool:
        return self.hash == self.compute_hash()

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "tenant_id": self.tenant_id,
            "transaction_id": self.transaction_id,
            "account_id": self.account_id,
            "entry_type": self.entry_type.value,
            "amount": str(self.amount),
            "currency": self.currency,
            "balance_before": str(self.balance_before),
            "balance_after": str(self.balance_after),
            "timestamp": self.timestamp.isoformat(),
            "hash": self.hash,
            "previous_hash": self.previous_hash,
            "hash_version": self.hash_version,
            "description": self.description,
        }


@dataclass
class LedgerChain:
    entries: list[LedgerEntry] = field(default_factory=list)
    genesis_hash: str = "0" * 64

    @property
    def head_hash(self) -> str:
        if not self.entries:
            return self.genesis_hash
        return self.entries[-1].hash

    def append(self, entry: LedgerEntry) -> None:
        entry.seal(self.head_hash)
        self.entries.append(entry)

    def verify_integrity(self) -> bool:
        if not self.entries:
            return True
        expected_previous = self.genesis_hash
        for entry in self.entries:
            if entry.previous_hash != expected_previous:
                return False
            if not entry.verify():
                return False
            expected_previous = entry.hash
        return True

    def get_account_balance(self, account_id: str) -> Decimal:
        balance = Decimal("0.00")
        for entry in self.entries:
            if entry.account_id == account_id:
                if entry.entry_type == EntryType.CREDIT:
                    balance += entry.amount
                else:
                    balance -= entry.amount
        return balance

    def get_account_entries(self, account_id: str) -> list[LedgerEntry]:
        return [e for e in self.entries if e.account_id == account_id]

    def get_entries_for_transaction(self, transaction_id: str) -> list[LedgerEntry]:
        return [e for e in self.entries if e.transaction_id == transaction_id]

    def verify_double_entry(self, transaction_id: str) -> bool:
        """Verify non-empty, positive debit/credit legs balance per currency."""
        tx_entries = self.get_entries_for_transaction(transaction_id)
        if len(tx_entries) < 2:
            return False

        totals: dict[str, dict[EntryType, Decimal]] = {}
        for entry in tx_entries:
            if (
                not isinstance(entry.amount, Decimal)
                or not entry.amount.is_finite()
                or entry.amount <= Decimal("0")
                or not isinstance(entry.currency, str)
                or not entry.currency.strip()
            ):
                return False
            if entry.entry_type not in (EntryType.DEBIT, EntryType.CREDIT):
                return False
            currency_totals = totals.setdefault(
                entry.currency,
                {EntryType.DEBIT: Decimal("0"), EntryType.CREDIT: Decimal("0")},
            )
            currency_totals[entry.entry_type] += entry.amount

        return bool(totals) and all(
            amounts[EntryType.DEBIT] > Decimal("0")
            and amounts[EntryType.CREDIT] > Decimal("0")
            and amounts[EntryType.DEBIT] == amounts[EntryType.CREDIT]
            for amounts in totals.values()
        )

    @property
    def total_entries(self) -> int:
        return len(self.entries)

    def to_dict(self) -> dict:
        return {
            "total_entries": self.total_entries,
            "head_hash": self.head_hash,
            "integrity_verified": self.verify_integrity(),
        }

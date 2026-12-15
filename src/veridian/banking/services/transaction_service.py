"""Transaction processing service with idempotency and concurrency control."""

from __future__ import annotations

import threading
import uuid
from typing import TYPE_CHECKING

from ..enums import EntryType, TransactionStatus, TransactionType
from ..transaction import IdempotencyConflictError, InvalidTransactionError, Transaction, TransactionError

if TYPE_CHECKING:
    from decimal import Decimal

    from .account_service import AccountService
    from .ledger_service import LedgerService


class TransactionService:
    def __init__(self, account_service: AccountService, ledger_service: LedgerService) -> None:
        self._account_service = account_service
        self._ledger_service = ledger_service
        self._transactions: dict[str, Transaction] = {}
        self._idempotency_keys: dict[tuple[str, str], str] = {}
        self._locks: dict[str, threading.Lock] = {}
        self._global_lock = threading.Lock()

    def _get_lock(self, key: str) -> threading.Lock:
        # Lock creation must be atomic: two threads that both observe a missing
        # key must not receive different locks for the same account.
        with self._global_lock:
            lock = self._locks.get(key)
            if lock is None:
                lock = threading.Lock()
                self._locks[key] = lock
            return lock

    def _resolve_idempotent_request(
        self,
        existing: Transaction,
        tx_type: TransactionType,
        amount: Decimal,
        source_account_id: str | None,
        dest_account_id: str | None,
        currency: str,
        description: str,
        metadata: dict | None,
        originating_ip: str | None,
        idempotency_key: str,
    ) -> Transaction:
        requested = (
            tx_type,
            amount,
            source_account_id,
            dest_account_id,
            currency,
            description,
            metadata or {},
            originating_ip,
        )
        stored = (
            existing.type,
            existing.amount,
            existing.source_account_id,
            existing.dest_account_id,
            existing.currency,
            existing.description,
            existing.metadata,
            existing.originating_ip,
        )
        if requested != stored:
            raise IdempotencyConflictError(
                f"Idempotency key {idempotency_key} was reused with different transaction parameters"
            )
        if existing.status == TransactionStatus.PENDING:
            raise IdempotencyConflictError(
                f"Idempotency key {idempotency_key} already in use by pending transaction"
            )
        return existing

    def get_transaction(self, transaction_id: str) -> Transaction:
        if transaction_id not in self._transactions:
            raise TransactionError(f"Transaction {transaction_id} not found")
        return self._transactions[transaction_id]

    def get_transaction_for_tenant(self, transaction_id: str, tenant_id: str) -> Transaction:
        """Return a transaction only when it belongs to the caller's tenant.

        Missing and cross-tenant identifiers deliberately share one error so
        callers cannot use this method as a transaction-existence oracle.
        """
        if not isinstance(tenant_id, str) or not tenant_id.strip():
            raise TransactionError("A valid tenant_id is required")
        with self._global_lock:
            transaction = self._transactions.get(transaction_id)
            if transaction is None or transaction.tenant_id != tenant_id:
                raise TransactionError("Transaction not found")
            return transaction

    def list_transactions_for_tenant(
        self, account_id: str, tenant_id: str, limit: int = 50
    ) -> list[Transaction]:
        """List transactions only when the account itself belongs to tenant_id."""
        if not isinstance(tenant_id, str) or not tenant_id.strip():
            raise TransactionError("A valid tenant_id is required")
        if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= 500:
            raise ValueError("limit must be an integer between 1 and 500")
        account = self._account_service.get_account(account_id)
        if account.tenant_id != tenant_id:
            return []
        with self._global_lock:
            txs = [
                transaction for transaction in self._transactions.values()
                if transaction.tenant_id == tenant_id
                and (transaction.source_account_id == account_id or transaction.dest_account_id == account_id)
            ]
        txs.sort(key=lambda transaction: transaction.created_at, reverse=True)
        return txs[:limit]

    def get_transaction_by_idempotency_key(self, idempotency_key: str, tenant_id: str = "legacy") -> Transaction | None:
        scoped_key = (tenant_id, idempotency_key)
        if scoped_key in self._idempotency_keys:
            return self._transactions[self._idempotency_keys[scoped_key]]
        return None

    def list_transactions(self, account_id: str, limit: int = 50) -> list[Transaction]:
        txs = [t for t in self._transactions.values() if t.source_account_id == account_id or t.dest_account_id == account_id]
        txs.sort(key=lambda t: t.created_at, reverse=True)
        return txs[:limit]

    def create_transaction(
        self,
        tx_type: TransactionType,
        amount: Decimal,
        idempotency_key: str,
        source_account_id: str | None = None,
        dest_account_id: str | None = None,
        currency: str = "USD",
        description: str = "",
        metadata: dict | None = None,
        originating_ip: str | None = None,
    ) -> Transaction:
        account_ids = [account_id for account_id in (source_account_id, dest_account_id) if account_id]
        if not account_ids:
            raise InvalidTransactionError("At least one account is required to determine transaction tenant")

        account_tenants = {self._account_service.get_account(account_id).tenant_id for account_id in account_ids}
        if len(account_tenants) != 1:
            raise InvalidTransactionError("A transaction cannot span multiple tenants")
        tenant_id = next(iter(account_tenants))
        scoped_key = (tenant_id, idempotency_key)

        with self._global_lock:
            if scoped_key in self._idempotency_keys:
                existing = self._transactions[self._idempotency_keys[scoped_key]]
                return self._resolve_idempotent_request(
                    existing, tx_type, amount, source_account_id, dest_account_id,
                    currency, description, metadata, originating_ip, idempotency_key,
                )

        transaction = Transaction(
            id=str(uuid.uuid4()),
            idempotency_key=idempotency_key,
            type=tx_type,
            source_account_id=source_account_id,
            dest_account_id=dest_account_id,
            amount=amount,
            currency=currency,
            description=description,
            metadata=metadata or {},
            originating_ip=originating_ip,
            tenant_id=tenant_id,
        )
        transaction.validate()

        with self._global_lock:
            # The first lookup above avoids unnecessary construction in the
            # common case, but another thread may reserve this key while this
            # transaction is being validated. Recheck atomically with insert.
            existing_id = self._idempotency_keys.get(scoped_key)
            if existing_id is not None:
                existing = self._transactions[existing_id]
                return self._resolve_idempotent_request(
                    existing, tx_type, amount, source_account_id, dest_account_id,
                    currency, description, metadata, originating_ip, idempotency_key,
                )
            self._transactions[transaction.id] = transaction
            self._idempotency_keys[scoped_key] = transaction.id

        return transaction

    def process_internal_transfer(
        self,
        transaction: Transaction,
    ) -> Transaction:
        if not transaction.source_account_id or not transaction.dest_account_id:
            raise InvalidTransactionError("Internal transfer requires source and destination accounts")

        source_lock = self._get_lock(transaction.source_account_id)
        dest_lock = self._get_lock(transaction.dest_account_id)

        locks = sorted([source_lock, dest_lock], key=id)

        with locks[0], locks[1]:
            source = self._account_service.get_account(transaction.source_account_id)
            dest = self._account_service.get_account(transaction.dest_account_id)

            if source.currency != dest.currency:
                raise InvalidTransactionError("Currency mismatch between accounts")
            if transaction.currency != source.currency:
                raise InvalidTransactionError("Transaction currency does not match account currency")

            source_state = source.__dict__.copy()
            dest_state = dest.__dict__.copy()
            try:
                source_balance_before = source.balance
                dest_balance_before = dest.balance

                source.debit(transaction.amount)
                dest.credit(transaction.amount)

                source_balance_after = source.balance
                dest_balance_after = dest.balance

                self._ledger_service.create_double_entry(
                    transaction_id=transaction.id,
                    debit_account_id=transaction.source_account_id,
                    credit_account_id=transaction.dest_account_id,
                    amount=transaction.amount,
                    currency=transaction.currency,
                    debit_balance_before=source_balance_before,
                    debit_balance_after=source_balance_after,
                    credit_balance_before=dest_balance_before,
                    credit_balance_after=dest_balance_after,
                    description=transaction.description,
                    metadata=transaction.metadata,
                    tenant_id=transaction.tenant_id,
                )

                transaction.complete()
                return transaction
            except BaseException:
                source.__dict__.clear()
                source.__dict__.update(source_state)
                dest.__dict__.clear()
                dest.__dict__.update(dest_state)
                raise

    def process_deposit(
        self,
        transaction: Transaction,
    ) -> Transaction:
        if not transaction.dest_account_id:
            raise InvalidTransactionError("Deposit requires destination account")

        account_lock = self._get_lock(transaction.dest_account_id)

        with account_lock:
            dest = self._account_service.get_account(transaction.dest_account_id)
            if transaction.currency != dest.currency:
                raise InvalidTransactionError("Transaction currency does not match account currency")
            account_state = dest.__dict__.copy()
            try:
                balance_before = dest.balance

                dest.credit(transaction.amount)
                balance_after = dest.balance

                self._ledger_service.create_entry(
                    transaction_id=transaction.id,
                    account_id=transaction.dest_account_id,
                    entry_type=EntryType.CREDIT,
                    amount=transaction.amount,
                    currency=transaction.currency,
                    balance_before=balance_before,
                    balance_after=balance_after,
                    description=transaction.description,
                    metadata=transaction.metadata,
                    tenant_id=transaction.tenant_id,
                )

                transaction.complete()
                return transaction
            except BaseException:
                dest.__dict__.clear()
                dest.__dict__.update(account_state)
                raise

    def process_withdrawal(
        self,
        transaction: Transaction,
    ) -> Transaction:
        if not transaction.source_account_id:
            raise InvalidTransactionError("Withdrawal requires source account")

        account_lock = self._get_lock(transaction.source_account_id)

        with account_lock:
            source = self._account_service.get_account(transaction.source_account_id)
            if transaction.currency != source.currency:
                raise InvalidTransactionError("Transaction currency does not match account currency")
            account_state = source.__dict__.copy()
            try:
                balance_before = source.balance

                source.debit(transaction.amount)
                balance_after = source.balance

                self._ledger_service.create_entry(
                    transaction_id=transaction.id,
                    account_id=transaction.source_account_id,
                    entry_type=EntryType.DEBIT,
                    amount=transaction.amount,
                    currency=transaction.currency,
                    balance_before=balance_before,
                    balance_after=balance_after,
                    description=transaction.description,
                    metadata=transaction.metadata,
                    tenant_id=transaction.tenant_id,
                )

                transaction.complete()
                return transaction
            except BaseException:
                source.__dict__.clear()
                source.__dict__.update(account_state)
                raise

    def process_transaction(
        self,
        transaction: Transaction,
    ) -> Transaction:
        # Serialize lifecycle transitions for a transaction independently of
        # the account locks that protect balance mutations.
        with self._get_lock(f"transaction:{transaction.id}"):
            return self._process_transaction_locked(transaction)

    def _process_transaction_locked(self, transaction: Transaction) -> Transaction:
        transaction.start_processing()

        try:
            if transaction.type in (TransactionType.TRANSFER, TransactionType.INTERNAL_TRANSFER):
                return self.process_internal_transfer(transaction)
            elif transaction.type in (TransactionType.DEPOSIT, TransactionType.WIRE_IN, TransactionType.ACH_CREDIT):
                return self.process_deposit(transaction)
            elif transaction.type in (TransactionType.WITHDRAWAL, TransactionType.WIRE_OUT, TransactionType.ACH_DEBIT):
                return self.process_withdrawal(transaction)
            elif transaction.type == TransactionType.REVERSAL:
                if transaction.source_account_id and transaction.dest_account_id:
                    return self.process_internal_transfer(transaction)
                if transaction.source_account_id:
                    return self.process_withdrawal(transaction)
                if transaction.dest_account_id:
                    return self.process_deposit(transaction)
                raise InvalidTransactionError("Reversal requires at least one account")
            elif transaction.type == TransactionType.FEE:
                return self._process_fee(transaction)
            elif transaction.type == TransactionType.INTEREST:
                return self._process_interest(transaction)
            else:
                raise InvalidTransactionError(f"Unsupported transaction type: {transaction.type.value}")
        except Exception as e:
            transaction.fail(str(e))
            raise

    def _process_fee(self, transaction: Transaction) -> Transaction:
        if not transaction.source_account_id:
            raise InvalidTransactionError("Fee requires source account")

        account_lock = self._get_lock(transaction.source_account_id)

        with account_lock:
            source = self._account_service.get_account(transaction.source_account_id)
            if transaction.currency != source.currency:
                raise InvalidTransactionError("Transaction currency does not match account currency")
            account_state = source.__dict__.copy()
            try:
                balance_before = source.balance

                source.debit(transaction.amount)
                balance_after = source.balance

                self._ledger_service.create_entry(
                    transaction_id=transaction.id,
                    account_id=transaction.source_account_id,
                    entry_type=EntryType.DEBIT,
                    amount=transaction.amount,
                    currency=transaction.currency,
                    balance_before=balance_before,
                    balance_after=balance_after,
                    description=transaction.description or "Fee",
                    metadata=transaction.metadata,
                    tenant_id=transaction.tenant_id,
                )

                transaction.complete()
                return transaction
            except BaseException:
                source.__dict__.clear()
                source.__dict__.update(account_state)
                raise

    def _process_interest(self, transaction: Transaction) -> Transaction:
        if not transaction.dest_account_id:
            raise InvalidTransactionError("Interest requires destination account")

        account_lock = self._get_lock(transaction.dest_account_id)

        with account_lock:
            dest = self._account_service.get_account(transaction.dest_account_id)
            if transaction.currency != dest.currency:
                raise InvalidTransactionError("Transaction currency does not match account currency")
            account_state = dest.__dict__.copy()
            try:
                balance_before = dest.balance

                dest.credit(transaction.amount)
                balance_after = dest.balance

                self._ledger_service.create_entry(
                    transaction_id=transaction.id,
                    account_id=transaction.dest_account_id,
                    entry_type=EntryType.CREDIT,
                    amount=transaction.amount,
                    currency=transaction.currency,
                    balance_before=balance_before,
                    balance_after=balance_after,
                    description=transaction.description or "Interest",
                    metadata=transaction.metadata,
                    tenant_id=transaction.tenant_id,
                )

                transaction.complete()
                return transaction
            except BaseException:
                dest.__dict__.clear()
                dest.__dict__.update(account_state)
                raise

    def reverse_transaction(
        self,
        transaction_id: str,
        idempotency_key: str,
        reason: str = "",
    ) -> Transaction:
        # Serialize reversals of the same original transaction. Account-level
        # locks still serialize the balance mutations performed by processing.
        with self._get_lock(f"transaction:{transaction_id}"):
            original = self.get_transaction(transaction_id)
            original._assert_reversible()

            reversal = self.create_transaction(
                tx_type=TransactionType.REVERSAL,
                amount=original.amount,
                idempotency_key=idempotency_key,
                source_account_id=original.dest_account_id,
                dest_account_id=original.source_account_id,
                currency=original.currency,
                description=f"Reversal of {transaction_id}: {reason}",
                metadata={"original_transaction_id": transaction_id, "reason": reason},
            )

            # A previously completed idempotent reversal may be retried after
            # the process completed but before the original status was updated.
            if reversal.status == TransactionStatus.COMPLETED:
                original.reverse(reversal.id)
                return reversal

            # Do not mark the original reversed until the compensating ledger
            # operation has completed. A failed reversal must leave it reversible.
            result = self.process_transaction(reversal)
            original.reverse(reversal.id)
            return result

    @property
    def total_transactions(self) -> int:
        return len(self._transactions)

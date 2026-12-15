"""Database-backed banking operations with tenant isolation and atomic ledger writes.

This service is an explicit persistence adapter. The existing demo/API services
remain in-memory until their HTTP entrypoints are wired to this adapter.
"""
from __future__ import annotations

import uuid
from decimal import Decimal
from typing import TYPE_CHECKING

from sqlalchemy.exc import IntegrityError

from ..account import Account, AccountNotFoundError
from ..enums import EntryType, TransactionType
from ..ledger import LedgerEntry
from ..transaction import IdempotencyConflictError, InvalidTransactionError, Transaction

if TYPE_CHECKING:
    from ..customer import Customer
    from ..repositories.unit_of_work import UnitOfWork


class PersistentBankingService:
    """Perform tenant-scoped banking writes inside a SQLAlchemy Unit of Work."""

    def __init__(self, unit_of_work: UnitOfWork) -> None:
        self._uow = unit_of_work

    def save_customer(self, customer: Customer) -> Customer:
        if not customer.tenant_id:
            raise InvalidTransactionError("Customer tenant_id is required")
        with self._uow.begin(tenant_id=customer.tenant_id) as uow:
            uow.customers.add(customer)
        return customer

    def save_account(self, account: Account) -> Account:
        if not account.tenant_id:
            raise InvalidTransactionError("Account tenant_id is required")
        with self._uow.begin(tenant_id=account.tenant_id) as uow:
            customer = uow.customers.get_by_id_for_tenant(account.tenant_id, account.customer_id)
            if customer is None:
                raise AccountNotFoundError("Customer not found in tenant")
            uow.accounts.add(account)
        return account

    def get_account(self, tenant_id: str, account_id: str) -> Account:
        with self._uow.begin(tenant_id=tenant_id) as uow:
            account = uow.accounts.get_by_id_for_tenant(tenant_id, account_id)
            if account is None:
                raise AccountNotFoundError("Account not found")
            return account

    def get_transaction(self, tenant_id: str, transaction_id: str) -> Transaction:
        with self._uow.begin(tenant_id=tenant_id) as uow:
            transaction = uow.transactions.get_by_id_for_tenant(tenant_id, transaction_id)
            if transaction is None:
                raise InvalidTransactionError("Transaction not found")
            return transaction

    def list_transaction_entries(self, tenant_id: str, transaction_id: str) -> list[LedgerEntry]:
        with self._uow.begin(tenant_id=tenant_id) as uow:
            return uow.ledger.get_by_transaction_for_tenant(tenant_id, transaction_id)

    @staticmethod
    def _matches_request(
        existing: Transaction,
        source_account_id: str,
        dest_account_id: str,
        amount: Decimal,
        currency: str,
        description: str,
    ) -> bool:
        return (
            existing.type == TransactionType.INTERNAL_TRANSFER
            and existing.source_account_id == source_account_id
            and existing.dest_account_id == dest_account_id
            and existing.amount == amount
            and existing.currency == currency
            and existing.description == description
        )

    def transfer(
        self,
        tenant_id: str,
        idempotency_key: str,
        source_account_id: str,
        dest_account_id: str,
        amount: Decimal,
        currency: str | None = None,
        description: str = "",
        source_customer_id: str | None = None,
    ) -> Transaction:
        """Atomically debit, credit, persist both ledger legs and enqueue an event."""
        tenant_id = tenant_id.strip()
        idempotency_key = idempotency_key.strip()
        if not tenant_id or len(tenant_id) > 128:
            raise InvalidTransactionError("A valid tenant_id is required")
        if not idempotency_key or len(idempotency_key) > 255:
            raise InvalidTransactionError("A valid idempotency key is required")
        if not source_account_id or not dest_account_id or source_account_id == dest_account_id:
            raise InvalidTransactionError("Distinct source and destination accounts are required")
        if not isinstance(amount, Decimal):
            raise InvalidTransactionError("Transfer amount must be a Decimal")
        if not amount.is_finite():
            raise InvalidTransactionError("Transfer amount must be finite")
        if amount <= Decimal("0.00"):
            raise InvalidTransactionError("Transfer amount must be positive")

        try:
            return self._transfer_once(
                tenant_id,
                idempotency_key,
                source_account_id,
                dest_account_id,
                amount,
                currency,
                description,
                source_customer_id,
            )
        except IntegrityError:
            # The tenant/idempotency unique index chooses the winner in a race.
            with self._uow.begin(tenant_id=tenant_id) as uow:
                existing = uow.transactions.get_by_idempotency_key_for_tenant(tenant_id, idempotency_key)
                account = uow.accounts.get_by_id_for_tenant(tenant_id, source_account_id)
                resolved_currency = currency if currency is not None else (account.currency if account else "")
                if source_customer_id is not None and (account is None or account.customer_id != source_customer_id):
                    raise AccountNotFoundError("Source account not found")
                if existing and self._matches_request(
                    existing, source_account_id, dest_account_id, amount, resolved_currency, description
                ):
                    return existing
            raise

    def _transfer_once(
        self,
        tenant_id: str,
        idempotency_key: str,
        source_account_id: str,
        dest_account_id: str,
        amount: Decimal,
        currency: str | None,
        description: str,
        source_customer_id: str | None,
    ) -> Transaction:
        with self._uow.begin(tenant_id=tenant_id) as uow:
            existing = uow.transactions.get_by_idempotency_key_for_tenant(tenant_id, idempotency_key)
            if existing:
                source = uow.accounts.get_by_id_for_tenant(tenant_id, source_account_id)
                if source_customer_id is not None and (source is None or source.customer_id != source_customer_id):
                    raise AccountNotFoundError("Source account not found")
                expected_currency = currency or (source.currency if source else "")
                if self._matches_request(existing, source_account_id, dest_account_id, amount, expected_currency, description):
                    return existing
                raise IdempotencyConflictError("Idempotency key was already used for a different transfer")

            # Lock accounts in deterministic order to avoid deadlocks.
            locked: dict[str, Account] = {}
            for account_id in sorted({source_account_id, dest_account_id}):
                account = uow.accounts.get_by_id_for_tenant(tenant_id, account_id, for_update=True)
                if account is None:
                    raise AccountNotFoundError("Account not found in tenant")
                locked[account_id] = account

            source = locked[source_account_id]
            destination = locked[dest_account_id]
            if source_customer_id is not None and source.customer_id != source_customer_id:
                raise AccountNotFoundError("Source account not found")
            transfer_currency = currency or source.currency
            if source.currency != destination.currency or transfer_currency != source.currency:
                raise InvalidTransactionError("Transfer currency must match both account currencies")

            transaction = Transaction(
                id=str(uuid.uuid4()),
                tenant_id=tenant_id,
                idempotency_key=idempotency_key,
                type=TransactionType.INTERNAL_TRANSFER,
                source_account_id=source_account_id,
                dest_account_id=dest_account_id,
                amount=amount,
                currency=transfer_currency,
                description=description,
            )
            transaction.validate()

            source_before = source.balance
            destination_before = destination.balance
            source.debit(amount)
            destination.credit(amount)
            transaction.start_processing()
            transaction.complete()

            uow.transactions.add(transaction)
            uow.flush()

            debit_entry = LedgerEntry(
                id=str(uuid.uuid4()),
                tenant_id=tenant_id,
                transaction_id=transaction.id,
                account_id=source_account_id,
                entry_type=EntryType.DEBIT,
                amount=amount,
                currency=transfer_currency,
                balance_before=source_before,
                balance_after=source.balance,
                description=description,
                hash_version=2,
            )
            debit_entry.seal(uow.ledger.get_head_hash_for_tenant(tenant_id, source_account_id))

            credit_entry = LedgerEntry(
                id=str(uuid.uuid4()),
                tenant_id=tenant_id,
                transaction_id=transaction.id,
                account_id=dest_account_id,
                entry_type=EntryType.CREDIT,
                amount=amount,
                currency=transfer_currency,
                balance_before=destination_before,
                balance_after=destination.balance,
                description=description,
                hash_version=2,
            )
            credit_entry.seal(uow.ledger.get_head_hash_for_tenant(tenant_id, dest_account_id))

            uow.ledger.add(debit_entry)
            uow.ledger.add(credit_entry)
            uow.accounts.update_for_tenant(tenant_id, source)
            uow.accounts.update_for_tenant(tenant_id, destination)
            uow.outbox.enqueue(
                tenant_id=tenant_id,
                event_type="transfer.completed",
                aggregate_id=transaction.id,
                dedupe_key=f"transaction:{transaction.id}:transfer.completed",
                payload={
                    "transaction_id": transaction.id,
                    "source_account_id": source_account_id,
                    "dest_account_id": dest_account_id,
                    "amount": str(amount),
                    "currency": transfer_currency,
                },
            )
            return transaction

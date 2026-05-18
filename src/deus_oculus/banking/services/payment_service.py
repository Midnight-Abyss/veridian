"""Payment processing service supporting multiple payment rails."""

from __future__ import annotations

import uuid
from datetime import datetime, timezone
from decimal import Decimal
from typing import Optional

from ..enums import TransactionType
from ..transaction import Transaction, InvalidTransactionError
from .account_service import AccountService
from .ledger_service import LedgerService
from .transaction_service import TransactionService


class PaymentLimits:
    DAILY_TRANSFER_LIMIT = Decimal("50000.00")
    SINGLE_TRANSFER_LIMIT = Decimal("25000.00")
    DAILY_WIRE_LIMIT = Decimal("100000.00")
    SINGLE_WIRE_LIMIT = Decimal("50000.00")
    DAILY_ACH_LIMIT = Decimal("100000.00")
    SINGLE_ACH_LIMIT = Decimal("25000.00")


class PaymentLimitExceededError(InvalidTransactionError):
    pass


class PaymentService:
    def __init__(
        self,
        account_service: AccountService,
        transaction_service: TransactionService,
        ledger_service: LedgerService,
    ) -> None:
        self._account_service = account_service
        self._transaction_service = transaction_service
        self._ledger_service = ledger_service
        self._daily_volumes: dict[str, Decimal] = {}
        self._limits = PaymentLimits()

    def _check_daily_limit(self, account_id: str, amount: Decimal, limit: Decimal) -> None:
        current = self._daily_volumes.get(account_id, Decimal("0.00"))
        if current + amount > limit:
            raise PaymentLimitExceededError(
                f"Daily limit exceeded for account {account_id}: "
                f"current {current} + {amount} > {limit}"
            )

    def _track_volume(self, account_id: str, amount: Decimal) -> None:
        current = self._daily_volumes.get(account_id, Decimal("0.00"))
        self._daily_volumes[account_id] = current + amount

    def reset_daily_volumes(self) -> None:
        self._daily_volumes.clear()

    def transfer(
        self,
        source_account_id: str,
        dest_account_id: str,
        amount: Decimal,
        currency: str = "USD",
        description: str = "",
        idempotency_key: Optional[str] = None,
        metadata: Optional[dict] = None,
        originating_ip: Optional[str] = None,
    ) -> Transaction:
        self._check_daily_limit(source_account_id, amount, self._limits.SINGLE_TRANSFER_LIMIT)

        source = self._account_service.get_account(source_account_id)
        dest = self._account_service.get_account(dest_account_id)

        if source.currency != dest.currency:
            raise InvalidTransactionError("Currency mismatch between accounts")
        if source.customer_id == dest.customer_id:
            tx_type = TransactionType.INTERNAL_TRANSFER
        else:
            tx_type = TransactionType.TRANSFER

        idem_key = idempotency_key or str(uuid.uuid4())

        transaction = self._transaction_service.create_transaction(
            tx_type=tx_type,
            amount=amount,
            idempotency_key=idem_key,
            source_account_id=source_account_id,
            dest_account_id=dest_account_id,
            currency=currency,
            description=description,
            metadata=metadata,
            originating_ip=originating_ip,
        )

        result = self._transaction_service.process_transaction(transaction)
        self._track_volume(source_account_id, amount)
        return result

    def deposit(
        self,
        dest_account_id: str,
        amount: Decimal,
        currency: str = "USD",
        description: str = "",
        idempotency_key: Optional[str] = None,
        metadata: Optional[dict] = None,
    ) -> Transaction:
        idem_key = idempotency_key or str(uuid.uuid4())

        transaction = self._transaction_service.create_transaction(
            tx_type=TransactionType.DEPOSIT,
            amount=amount,
            idempotency_key=idem_key,
            dest_account_id=dest_account_id,
            currency=currency,
            description=description,
            metadata=metadata,
        )

        return self._transaction_service.process_transaction(transaction)

    def withdraw(
        self,
        source_account_id: str,
        amount: Decimal,
        currency: str = "USD",
        description: str = "",
        idempotency_key: Optional[str] = None,
        metadata: Optional[dict] = None,
        originating_ip: Optional[str] = None,
    ) -> Transaction:
        self._check_daily_limit(source_account_id, amount, self._limits.SINGLE_TRANSFER_LIMIT)

        idem_key = idempotency_key or str(uuid.uuid4())

        transaction = self._transaction_service.create_transaction(
            tx_type=TransactionType.WITHDRAWAL,
            amount=amount,
            idempotency_key=idem_key,
            source_account_id=source_account_id,
            currency=currency,
            description=description,
            metadata=metadata,
            originating_ip=originating_ip,
        )

        result = self._transaction_service.process_transaction(transaction)
        self._track_volume(source_account_id, amount)
        return result

    def wire_transfer(
        self,
        source_account_id: str,
        dest_account_id: str,
        amount: Decimal,
        currency: str = "USD",
        description: str = "",
        idempotency_key: Optional[str] = None,
        metadata: Optional[dict] = None,
        originating_ip: Optional[str] = None,
        fee: Decimal = Decimal("25.00"),
    ) -> Transaction:
        self._check_daily_limit(source_account_id, amount, self._limits.SINGLE_WIRE_LIMIT)

        idem_key = idempotency_key or str(uuid.uuid4())

        transaction = self._transaction_service.create_transaction(
            tx_type=TransactionType.WIRE_OUT,
            amount=amount,
            idempotency_key=idem_key,
            source_account_id=source_account_id,
            dest_account_id=dest_account_id,
            currency=currency,
            description=description,
            metadata=metadata or {},
            originating_ip=originating_ip,
        )
        transaction.metadata["wire_fee"] = str(fee)

        result = self._transaction_service.process_transaction(transaction)

        if fee > Decimal("0.00"):
            fee_tx = self._transaction_service.create_transaction(
                tx_type=TransactionType.FEE,
                amount=fee,
                idempotency_key=f"{idem_key}-fee",
                source_account_id=source_account_id,
                currency=currency,
                description="Wire transfer fee",
            )
            self._transaction_service.process_transaction(fee_tx)

        self._track_volume(source_account_id, amount)
        return result

    def ach_transfer(
        self,
        source_account_id: str,
        dest_account_id: str,
        amount: Decimal,
        direction: str = "credit",
        currency: str = "USD",
        description: str = "",
        idempotency_key: Optional[str] = None,
        metadata: Optional[dict] = None,
        originating_ip: Optional[str] = None,
    ) -> Transaction:
        self._check_daily_limit(source_account_id, amount, self._limits.SINGLE_ACH_LIMIT)

        idem_key = idempotency_key or str(uuid.uuid4())
        tx_type = TransactionType.ACH_CREDIT if direction == "credit" else TransactionType.ACH_DEBIT

        transaction = self._transaction_service.create_transaction(
            tx_type=tx_type,
            amount=amount,
            idempotency_key=idem_key,
            source_account_id=source_account_id if direction == "debit" else None,
            dest_account_id=dest_account_id,
            currency=currency,
            description=description,
            metadata=metadata,
            originating_ip=originating_ip,
        )

        result = self._transaction_service.process_transaction(transaction)
        self._track_volume(source_account_id, amount)
        return result

    def apply_fee(
        self,
        account_id: str,
        amount: Decimal,
        description: str = "Service fee",
        idempotency_key: Optional[str] = None,
    ) -> Transaction:
        idem_key = idempotency_key or str(uuid.uuid4())

        transaction = self._transaction_service.create_transaction(
            tx_type=TransactionType.FEE,
            amount=amount,
            idempotency_key=idem_key,
            source_account_id=account_id,
            description=description,
        )

        return self._transaction_service.process_transaction(transaction)

    def apply_interest(
        self,
        account_id: str,
        amount: Decimal,
        description: str = "Interest payment",
        idempotency_key: Optional[str] = None,
    ) -> Transaction:
        idem_key = idempotency_key or str(uuid.uuid4())

        transaction = self._transaction_service.create_transaction(
            tx_type=TransactionType.INTEREST,
            amount=amount,
            idempotency_key=idem_key,
            dest_account_id=account_id,
            description=description,
        )

        return self._transaction_service.process_transaction(transaction)

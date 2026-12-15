"""Transaction domain model with idempotency and fraud integration."""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from decimal import Decimal

from .enums import TransactionStatus, TransactionType


class TransactionError(Exception):
    pass


class IdempotencyConflictError(TransactionError):
    pass


class InvalidTransactionError(TransactionError):
    pass


@dataclass
class Transaction:
    id: str
    idempotency_key: str
    type: TransactionType
    status: TransactionStatus = TransactionStatus.PENDING
    source_account_id: str | None = None
    dest_account_id: str | None = None
    amount: Decimal = Decimal("0.00")
    currency: str = "USD"
    description: str = ""
    metadata: dict = field(default_factory=dict)
    fraud_score: float | None = None
    fraud_decision: str | None = None
    fraud_reason: str | None = None
    created_at: datetime = field(default_factory=lambda: datetime.now(timezone.utc))
    processed_at: datetime | None = None
    completed_at: datetime | None = None
    failed_at: datetime | None = None
    reversed_at: datetime | None = None
    reversal_transaction_id: str | None = None
    reference_number: str = ""
    fee_amount: Decimal = Decimal("0.00")
    exchange_rate: Decimal | None = None
    originating_ip: str | None = None
    user_agent: str | None = None
    tenant_id: str = "legacy"

    @staticmethod
    def generate_reference() -> str:
        ts = datetime.now(timezone.utc).strftime("%Y%m%d%H%M%S")
        unique = str(uuid.uuid4())[:8].upper()
        return f"TXN-{ts}-{unique}"

    def _assert_pending(self) -> None:
        if self.status != TransactionStatus.PENDING:
            raise InvalidTransactionError(f"Transaction {self.id} is in status {self.status.value}, expected pending")

    def _assert_completed(self) -> None:
        if self.status != TransactionStatus.COMPLETED:
            raise InvalidTransactionError(f"Transaction {self.id} is in status {self.status.value}, expected completed")

    def _assert_reversible(self) -> None:
        # Fraud-flagged and review-pending transactions have not posted ledger
        # effects. Reversing them would create an unbacked compensating debit.
        if self.status != TransactionStatus.COMPLETED:
            raise InvalidTransactionError(f"Transaction {self.id} in status {self.status.value} cannot be reversed")

    def validate(self) -> None:
        if not self.amount.is_finite():
            raise InvalidTransactionError("Transaction amount must be finite")
        if self.amount <= Decimal("0.00"):
            raise InvalidTransactionError("Transaction amount must be positive")
        if self.amount.as_tuple().exponent < -2:  # type: ignore[operator]
            raise InvalidTransactionError("Amount cannot have more than 2 decimal places")
        if self.type in (TransactionType.TRANSFER, TransactionType.INTERNAL_TRANSFER, TransactionType.WIRE_OUT, TransactionType.ACH_DEBIT):
            if not self.source_account_id:
                raise InvalidTransactionError("Source account required for this transaction type")
            if not self.dest_account_id:
                raise InvalidTransactionError("Destination account required for this transaction type")
            if self.source_account_id == self.dest_account_id:
                raise InvalidTransactionError("Source and destination accounts must be different")
        if self.type in (TransactionType.DEPOSIT, TransactionType.WIRE_IN, TransactionType.ACH_CREDIT) and not self.dest_account_id:
            raise InvalidTransactionError("Destination account required for this transaction type")
        if self.type in (TransactionType.WITHDRAWAL,) and not self.source_account_id:
            raise InvalidTransactionError("Source account required for this transaction type")

    def start_processing(self) -> None:
        self._assert_pending()
        self.status = TransactionStatus.PROCESSING
        self.processed_at = datetime.now(timezone.utc)

    def complete(self) -> None:
        if self.status not in (TransactionStatus.PENDING, TransactionStatus.PROCESSING):
            raise InvalidTransactionError(f"Transaction {self.id} is in status {self.status.value}, cannot complete")
        self.status = TransactionStatus.COMPLETED
        self.completed_at = datetime.now(timezone.utc)
        self.reference_number = self.reference_number or self.generate_reference()

    def fail(self, reason: str = "") -> None:
        if self.status in (TransactionStatus.COMPLETED, TransactionStatus.REVERSED, TransactionStatus.CANCELLED):
            raise InvalidTransactionError(f"Transaction {self.id} in status {self.status.value} cannot be failed")
        self.status = TransactionStatus.FAILED
        self.failed_at = datetime.now(timezone.utc)
        if reason:
            self.metadata["failure_reason"] = reason

    def flag_fraud(self, score: float, decision: str, reason: str = "") -> None:
        self._assert_pending()
        self.status = TransactionStatus.FLAGGED_FRAUD
        self.fraud_score = score
        self.fraud_decision = decision
        self.fraud_reason = reason
        self.failed_at = datetime.now(timezone.utc)
        self.metadata["fraud_flagged_at"] = datetime.now(timezone.utc).isoformat()

    def mark_for_review(self) -> None:
        self._assert_pending()
        self.status = TransactionStatus.REQUIRES_REVIEW

    def cancel(self) -> None:
        self._assert_pending()
        self.status = TransactionStatus.CANCELLED

    def reverse(self, reversal_transaction_id: str) -> None:
        self._assert_reversible()
        self.status = TransactionStatus.REVERSED
        self.reversed_at = datetime.now(timezone.utc)
        self.reversal_transaction_id = reversal_transaction_id

    def apply_fraud_decision(self, score: float, decision: str, threshold_block: float = 0.8, threshold_review: float = 0.5) -> None:
        self.fraud_score = score
        self.fraud_decision = decision
        if score >= threshold_block:
            self.flag_fraud(score, decision)
        elif score >= threshold_review:
            self.mark_for_review()

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "tenant_id": self.tenant_id,
            "idempotency_key": self.idempotency_key,
            "type": self.type.value,
            "status": self.status.value,
            "source_account_id": self.source_account_id,
            "dest_account_id": self.dest_account_id,
            "amount": str(self.amount),
            "currency": self.currency,
            "description": self.description,
            "metadata": self.metadata,
            "fraud_score": self.fraud_score,
            "fraud_decision": self.fraud_decision,
            "fraud_reason": self.fraud_reason,
            "created_at": self.created_at.isoformat(),
            "processed_at": self.processed_at.isoformat() if self.processed_at else None,
            "completed_at": self.completed_at.isoformat() if self.completed_at else None,
            "failed_at": self.failed_at.isoformat() if self.failed_at else None,
            "reversed_at": self.reversed_at.isoformat() if self.reversed_at else None,
            "reversal_transaction_id": self.reversal_transaction_id,
            "reference_number": self.reference_number,
            "fee_amount": str(self.fee_amount),
        }

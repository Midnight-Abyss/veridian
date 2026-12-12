"""Transaction repository for database access."""

from __future__ import annotations

from decimal import Decimal
from typing import TYPE_CHECKING

from ..enums import TransactionStatus, TransactionType
from ..transaction import Transaction
from .models import AccountModel, TransactionModel

if TYPE_CHECKING:
    from datetime import datetime

    from sqlalchemy.orm import Session


class TransactionRepository:
    def __init__(self, session: Session) -> None:
        self._session = session

    def _validate_reversal_reference(self, tenant_id: str, reversal_transaction_id: str | None) -> None:
        if reversal_transaction_id is None:
            return
        original = (
            self._session.query(TransactionModel)
            .filter_by(tenant_id=tenant_id, id=reversal_transaction_id)
            .first()
        )
        if original is None:
            raise ValueError("Reversal transaction must reference an existing transaction in the same tenant")

    def add(self, transaction: Transaction) -> Transaction:
        self._validate_reversal_reference(transaction.tenant_id, transaction.reversal_transaction_id)
        account_ids = [value for value in (transaction.source_account_id, transaction.dest_account_id) if value]
        if not account_ids:
            raise ValueError("A persisted transaction must reference at least one account")
        accounts = self._session.query(AccountModel).filter(AccountModel.id.in_(account_ids)).all()
        if len(accounts) != len(set(account_ids)) or any(account.tenant_id != transaction.tenant_id for account in accounts):
            raise ValueError("Transaction accounts must exist in the same tenant")
        model = TransactionModel(
            id=transaction.id,
            tenant_id=transaction.tenant_id,
            idempotency_key=transaction.idempotency_key,
            type=transaction.type.value,
            status=transaction.status.value,
            source_account_id=transaction.source_account_id,
            dest_account_id=transaction.dest_account_id,
            amount=transaction.amount,
            currency=transaction.currency,
            description=transaction.description,
            extra_metadata=transaction.metadata,
            fraud_score=transaction.fraud_score,
            fraud_decision=transaction.fraud_decision,
            fraud_reason=transaction.fraud_reason,
            reference_number=transaction.reference_number,
            fee_amount=transaction.fee_amount,
            exchange_rate=transaction.exchange_rate,
            originating_ip=transaction.originating_ip,
            user_agent=transaction.user_agent,
            created_at=transaction.created_at,
            processed_at=transaction.processed_at,
            completed_at=transaction.completed_at,
            failed_at=transaction.failed_at,
            reversed_at=transaction.reversed_at,
            reversal_transaction_id=transaction.reversal_transaction_id,
        )
        self._session.add(model)
        return transaction

    def get_by_id(self, transaction_id: str) -> Transaction | None:
        model = self._session.query(TransactionModel).filter_by(id=transaction_id).first()
        if not model:
            return None
        return self._to_domain(model)

    def get_by_id_for_tenant(self, tenant_id: str, transaction_id: str) -> Transaction | None:
        model = self._session.query(TransactionModel).filter_by(tenant_id=tenant_id, id=transaction_id).first()
        return self._to_domain(model) if model else None

    def get_by_idempotency_key_for_tenant(self, tenant_id: str, idempotency_key: str) -> Transaction | None:
        model = self._session.query(TransactionModel).filter_by(tenant_id=tenant_id, idempotency_key=idempotency_key).first()
        return self._to_domain(model) if model else None

    def get_by_idempotency_key(self, idempotency_key: str) -> Transaction | None:
        model = self._session.query(TransactionModel).filter_by(idempotency_key=idempotency_key).first()
        if not model:
            return None
        return self._to_domain(model)

    def list_by_account(
        self,
        account_id: str,
        limit: int = 50,
        offset: int = 0,
    ) -> list[Transaction]:
        models = (
            self._session.query(TransactionModel)
            .filter((TransactionModel.source_account_id == account_id) | (TransactionModel.dest_account_id == account_id))
            .order_by(TransactionModel.created_at.desc())
            .limit(limit)
            .offset(offset)
            .all()
        )
        return [self._to_domain(m) for m in models]

    def list_by_status(
        self,
        status: TransactionStatus,
        limit: int = 100,
    ) -> list[Transaction]:
        models = (
            self._session.query(TransactionModel)
            .filter_by(status=status.value)
            .order_by(TransactionModel.created_at.desc())
            .limit(limit)
            .all()
        )
        return [self._to_domain(m) for m in models]

    def list_by_date_range(
        self,
        from_date: datetime,
        to_date: datetime,
        limit: int = 100,
    ) -> list[Transaction]:
        models = (
            self._session.query(TransactionModel)
            .filter(
                TransactionModel.created_at >= from_date,
                TransactionModel.created_at <= to_date,
            )
            .order_by(TransactionModel.created_at.desc())
            .limit(limit)
            .all()
        )
        return [self._to_domain(m) for m in models]

    def update(self, transaction: Transaction) -> Transaction:
        model = self._session.query(TransactionModel).filter_by(id=transaction.id).first()
        if not model:
            raise ValueError(f"Transaction {transaction.id} not found")
        if model.tenant_id != transaction.tenant_id:
            raise ValueError("Transaction tenant cannot be changed")
        self._validate_reversal_reference(model.tenant_id, transaction.reversal_transaction_id)

        model.status = transaction.status.value
        model.processed_at = transaction.processed_at
        model.completed_at = transaction.completed_at
        model.failed_at = transaction.failed_at
        model.reversed_at = transaction.reversed_at
        model.reversal_transaction_id = transaction.reversal_transaction_id
        model.fraud_score = transaction.fraud_score
        model.fraud_decision = transaction.fraud_decision
        model.fraud_reason = transaction.fraud_reason
        model.reference_number = transaction.reference_number
        model.extra_metadata = transaction.metadata

        return self._to_domain(model)

    def update_for_tenant(self, tenant_id: str, transaction: Transaction) -> Transaction:
        if transaction.tenant_id != tenant_id:
            raise ValueError("Transaction tenant must match the repository tenant")
        self._validate_reversal_reference(tenant_id, transaction.reversal_transaction_id)
        model = self._session.query(TransactionModel).filter_by(tenant_id=tenant_id, id=transaction.id).first()
        if not model:
            raise ValueError(f"Transaction {transaction.id} not found in tenant {tenant_id}")
        model.status = transaction.status.value
        model.processed_at = transaction.processed_at
        model.completed_at = transaction.completed_at
        model.failed_at = transaction.failed_at
        model.reversed_at = transaction.reversed_at
        model.reversal_transaction_id = transaction.reversal_transaction_id
        model.fraud_score = transaction.fraud_score
        model.fraud_decision = transaction.fraud_decision
        model.fraud_reason = transaction.fraud_reason
        model.reference_number = transaction.reference_number
        model.extra_metadata = transaction.metadata
        return self._to_domain(model)

    def count(self) -> int:
        result: int = self._session.query(TransactionModel).count()
        return result

    def count_by_status(self, status: TransactionStatus) -> int:
        result: int = self._session.query(TransactionModel).filter_by(status=status.value).count()
        return result

    def sum_amount_by_status(self, status: TransactionStatus) -> Decimal:
        result = self._session.query(TransactionModel.amount).filter_by(status=status.value).all()
        if not result:
            return Decimal(0)
        return sum((Decimal(str(r[0])) for r in result), Decimal(0))

    def _to_domain(self, model: TransactionModel) -> Transaction:
        return Transaction(
            id=model.id,
            tenant_id=model.tenant_id,
            idempotency_key=model.idempotency_key,
            type=TransactionType(model.type),
            status=TransactionStatus(model.status),
            source_account_id=model.source_account_id,
            dest_account_id=model.dest_account_id,
            amount=Decimal(str(model.amount)),
            currency=model.currency,
            description=model.description or "",
            metadata=model.extra_metadata or {},
            fraud_score=model.fraud_score,
            fraud_decision=model.fraud_decision,
            fraud_reason=model.fraud_reason,
            reference_number=model.reference_number or "",
            fee_amount=Decimal(str(model.fee_amount)),
            exchange_rate=Decimal(str(model.exchange_rate)) if model.exchange_rate else None,
            originating_ip=model.originating_ip,
            user_agent=model.user_agent,
            created_at=model.created_at,
            processed_at=model.processed_at,
            completed_at=model.completed_at,
            failed_at=model.failed_at,
            reversed_at=model.reversed_at,
            reversal_transaction_id=model.reversal_transaction_id,
        )

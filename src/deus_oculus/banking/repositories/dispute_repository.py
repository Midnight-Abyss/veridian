"""Dispute repository for chargeback workflow."""

from __future__ import annotations

from datetime import datetime, timezone
from decimal import Decimal
from typing import Optional

from sqlalchemy.orm import Session

from .models import DisputeModel


class DisputeRepository:
    def __init__(self, session: Session) -> None:
        self._session = session

    def add(
        self,
        dispute_id: str,
        transaction_id: str,
        customer_id: str,
        dispute_type: str,
        amount: Decimal,
        currency: str,
        reason: str,
        evidence: Optional[dict] = None,
    ) -> DisputeModel:
        model = DisputeModel(
            id=dispute_id,
            transaction_id=transaction_id,
            customer_id=customer_id,
            type=dispute_type,
            status="submitted",
            amount=amount,
            currency=currency,
            reason=reason,
            evidence=evidence,
            created_at=datetime.now(timezone.utc),
            updated_at=datetime.now(timezone.utc),
        )
        self._session.add(model)
        return model

    def get_by_id(self, dispute_id: str) -> Optional[DisputeModel]:
        return self._session.query(DisputeModel).filter_by(id=dispute_id).first()

    def list_by_customer(self, customer_id: str, limit: int = 50) -> list[DisputeModel]:
        return (
            self._session.query(DisputeModel)
            .filter_by(customer_id=customer_id)
            .order_by(DisputeModel.created_at.desc())
            .limit(limit)
            .all()
        )

    def list_by_status(self, status: str, limit: int = 100) -> list[DisputeModel]:
        return (
            self._session.query(DisputeModel)
            .filter_by(status=status)
            .order_by(DisputeModel.created_at.desc())
            .limit(limit)
            .all()
        )

    def update_status(
        self,
        dispute_id: str,
        status: str,
        resolution: Optional[str] = None,
        resolved_by: Optional[str] = None,
    ) -> Optional[DisputeModel]:
        model = self._session.query(DisputeModel).filter_by(id=dispute_id).first()
        if not model:
            return None

        model.status = status
        model.resolution = resolution
        model.resolved_by = resolved_by
        if status in ("resolved", "closed"):
            model.resolved_at = datetime.now(timezone.utc)
        model.updated_at = datetime.now(timezone.utc)

        return model

    def count(self) -> int:
        return self._session.query(DisputeModel).count()

    def count_by_status(self, status: str) -> int:
        return self._session.query(DisputeModel).filter_by(status=status).count()

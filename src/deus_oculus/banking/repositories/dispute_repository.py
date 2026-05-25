"""Dispute repository for chargeback workflow."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import TYPE_CHECKING

from .models import DisputeModel

if TYPE_CHECKING:
    from decimal import Decimal

    from sqlalchemy.orm import Session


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
        evidence: dict | None = None,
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

    def get_by_id(self, dispute_id: str) -> DisputeModel | None:
        return self._session.query(DisputeModel).filter_by(id=dispute_id).first()  # type: ignore[no-any-return]

    def list_by_customer(self, customer_id: str, limit: int = 50) -> list[DisputeModel]:
        return (  # type: ignore[no-any-return]
            self._session.query(DisputeModel)
            .filter_by(customer_id=customer_id)
            .order_by(DisputeModel.created_at.desc())
            .limit(limit)
            .all()
        )

    def list_by_status(self, status: str, limit: int = 100) -> list[DisputeModel]:
        return (  # type: ignore[no-any-return]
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
        resolution: str | None = None,
        resolved_by: str | None = None,
    ) -> DisputeModel | None:
        model = self._session.query(DisputeModel).filter_by(id=dispute_id).first()
        if not model:
            return None

        model.status = status
        model.resolution = resolution
        model.resolved_by = resolved_by
        if status in ("resolved", "closed"):
            model.resolved_at = datetime.now(timezone.utc)
        model.updated_at = datetime.now(timezone.utc)

        return model  # type: ignore[no-any-return]

    def count(self) -> int:
        return self._session.query(DisputeModel).count()  # type: ignore[no-any-return]

    def count_by_status(self, status: str) -> int:
        return self._session.query(DisputeModel).filter_by(status=status).count()  # type: ignore[no-any-return]

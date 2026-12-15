"""Durable, tenant-scoped transactional outbox persistence."""
from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import DateTime, Index, Integer, JSON, String, UniqueConstraint, select
from sqlalchemy.orm import Mapped, Session, mapped_column

from .models import Base


class OutboxEventModel(Base):
    __tablename__ = "banking_outbox"
    __table_args__ = (
        UniqueConstraint("tenant_id", "dedupe_key", name="uq_banking_outbox_tenant_dedupe"),
        Index("idx_banking_outbox_ready", "status", "available_at", "created_at"),
        Index("idx_banking_outbox_tenant_created", "tenant_id", "created_at"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    tenant_id: Mapped[str] = mapped_column(String(128), nullable=False, index=True)
    dedupe_key: Mapped[str] = mapped_column(String(255), nullable=False)
    event_type: Mapped[str] = mapped_column(String(100), nullable=False)
    aggregate_id: Mapped[str] = mapped_column(String(128), nullable=False)
    payload: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="pending")
    attempt_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    available_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    locked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    locked_by: Mapped[str | None] = mapped_column(String(128), nullable=True)
    last_error: Mapped[str | None] = mapped_column(String(1000), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    delivered_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class OutboxRepository:
    """Tenant-scoped outbox operations; all writes share the caller's Unit of Work."""

    def __init__(self, session: Session) -> None:
        self._session = session

    def enqueue(
        self,
        tenant_id: str,
        event_type: str,
        aggregate_id: str,
        dedupe_key: str,
        payload: dict[str, Any],
    ) -> OutboxEventModel:
        if not isinstance(tenant_id, str) or not tenant_id.strip() or len(tenant_id) > 128:
            raise ValueError("A valid outbox tenant_id is required")
        if not event_type or len(event_type) > 100:
            raise ValueError("A valid outbox event_type is required")
        if not aggregate_id or len(aggregate_id) > 128:
            raise ValueError("A valid outbox aggregate_id is required")
        if not dedupe_key or len(dedupe_key) > 255:
            raise ValueError("A valid outbox dedupe_key is required")
        if not isinstance(payload, dict):
            raise ValueError("Outbox payload must be a JSON object")
        now = datetime.now(timezone.utc)
        event = OutboxEventModel(
            tenant_id=tenant_id,
            dedupe_key=dedupe_key,
            event_type=event_type,
            aggregate_id=aggregate_id,
            payload=payload,
            status="pending",
            attempt_count=0,
            available_at=now,
            created_at=now,
        )
        self._session.add(event)
        return event

    def claim_batch(
        self,
        tenant_id: str,
        worker_id: str,
        limit: int = 25,
        lease_seconds: int = 60,
    ) -> list[OutboxEventModel]:
        if not tenant_id or len(tenant_id) > 128:
            raise ValueError("A valid tenant_id is required")
        if not worker_id or len(worker_id) > 128:
            raise ValueError("A valid worker_id is required")
        if not 1 <= limit <= 250:
            raise ValueError("Outbox batch limit must be between 1 and 250")
        if not 5 <= lease_seconds <= 3600:
            raise ValueError("Outbox lease must be between 5 and 3600 seconds")

        now = datetime.now(timezone.utc)
        expired = now - timedelta(seconds=lease_seconds)
        statement = (
            select(OutboxEventModel)
            .where(
                OutboxEventModel.tenant_id == tenant_id,
                OutboxEventModel.available_at <= now,
                (
                    (OutboxEventModel.status == "pending")
                    | (
                        (OutboxEventModel.status == "processing")
                        & (OutboxEventModel.locked_at <= expired)
                    )
                ),
            )
            .order_by(OutboxEventModel.created_at, OutboxEventModel.id)
            .limit(limit)
            .with_for_update(skip_locked=True)
        )
        events = list(self._session.scalars(statement))
        for event in events:
            event.status = "processing"
            event.attempt_count += 1
            event.locked_at = now
            event.locked_by = worker_id
        self._session.flush()
        return events

    def mark_delivered(self, tenant_id: str, event_id: str, worker_id: str) -> bool:
        event = self._session.scalar(
            select(OutboxEventModel).where(
                OutboxEventModel.tenant_id == tenant_id,
                OutboxEventModel.id == event_id,
                OutboxEventModel.status == "processing",
                OutboxEventModel.locked_by == worker_id,
            )
        )
        if event is None:
            return False
        event.status = "delivered"
        event.delivered_at = datetime.now(timezone.utc)
        event.locked_at = None
        event.locked_by = None
        event.last_error = None
        self._session.flush()
        return True

    def mark_failed(
        self,
        tenant_id: str,
        event_id: str,
        worker_id: str,
        error: str,
        retry_delay_seconds: int = 30,
        max_attempts: int = 8,
    ) -> str | None:
        if not 1 <= retry_delay_seconds <= 86400:
            raise ValueError("Retry delay must be between 1 and 86400 seconds")
        if not 1 <= max_attempts <= 100:
            raise ValueError("max_attempts must be between 1 and 100")
        event = self._session.scalar(
            select(OutboxEventModel).where(
                OutboxEventModel.tenant_id == tenant_id,
                OutboxEventModel.id == event_id,
                OutboxEventModel.status == "processing",
                OutboxEventModel.locked_by == worker_id,
            )
        )
        if event is None:
            return None
        event.last_error = str(error)[:1000]
        event.locked_at = None
        event.locked_by = None
        if event.attempt_count >= max_attempts:
            event.status = "dead"
        else:
            event.status = "pending"
            event.available_at = datetime.now(timezone.utc) + timedelta(seconds=retry_delay_seconds)
        self._session.flush()
        return event.status

"""Audit log repository for immutable audit trail."""

from __future__ import annotations

import hashlib
from datetime import datetime, timezone
from typing import TYPE_CHECKING

from .models import AuditLogModel

if TYPE_CHECKING:
    from sqlalchemy.orm import Session


class AuditRepository:
    def __init__(self, session: Session) -> None:
        self._session = session

    def add(
        self,
        entity_type: str,
        entity_id: str,
        action: str,
        user_id: str | None = None,
        previous_state: dict | None = None,
        new_state: dict | None = None,
        ip_address: str | None = None,
        user_agent: str | None = None,
    ) -> AuditLogModel:
        previous_hash = self.get_head_hash()

        payload = f"{previous_hash}{entity_type}{entity_id}{action}{datetime.now(timezone.utc).isoformat()}"
        entry_hash = hashlib.sha256(payload.encode()).hexdigest()

        model = AuditLogModel(
            id=hashlib.sha256(f"{entity_type}{entity_id}{action}{datetime.now(timezone.utc).isoformat()}".encode()).hexdigest()[:36],
            entity_type=entity_type,
            entity_id=entity_id,
            action=action,
            user_id=user_id,
            previous_state=previous_state,
            new_state=new_state,
            ip_address=ip_address,
            user_agent=user_agent,
            timestamp=datetime.now(timezone.utc),
            hash=entry_hash,
            previous_hash=previous_hash,
        )
        self._session.add(model)
        return model

    def get_by_entity(self, entity_type: str, entity_id: str, limit: int = 100) -> list[AuditLogModel]:
        return (  # type: ignore[no-any-return]
            self._session.query(AuditLogModel)
            .filter_by(entity_type=entity_type, entity_id=entity_id)
            .order_by(AuditLogModel.timestamp.desc())
            .limit(limit)
            .all()
        )

    def get_by_action(self, action: str, limit: int = 100) -> list[AuditLogModel]:
        return (  # type: ignore[no-any-return]
            self._session.query(AuditLogModel)
            .filter_by(action=action)
            .order_by(AuditLogModel.timestamp.desc())
            .limit(limit)
            .all()
        )

    def get_by_user(self, user_id: str, limit: int = 100) -> list[AuditLogModel]:
        return (  # type: ignore[no-any-return]
            self._session.query(AuditLogModel)
            .filter_by(user_id=user_id)
            .order_by(AuditLogModel.timestamp.desc())
            .limit(limit)
            .all()
        )

    def get_by_date_range(
        self,
        from_date: datetime,
        to_date: datetime,
        limit: int = 100,
    ) -> list[AuditLogModel]:
        return (  # type: ignore[no-any-return]
            self._session.query(AuditLogModel)
            .filter(
                AuditLogModel.timestamp >= from_date,
                AuditLogModel.timestamp <= to_date,
            )
            .order_by(AuditLogModel.timestamp.desc())
            .limit(limit)
            .all()
        )

    def get_head_hash(self) -> str:
        latest = (
            self._session.query(AuditLogModel)
            .order_by(AuditLogModel.timestamp.desc())
            .first()
        )
        return latest.hash if latest else "0" * 64

    def verify_integrity(self) -> bool:
        entries = (
            self._session.query(AuditLogModel)
            .order_by(AuditLogModel.timestamp.asc())
            .all()
        )
        if not entries:
            return True

        expected_previous = "0" * 64
        for entry in entries:
            if entry.previous_hash != expected_previous:
                return False
            expected_previous = entry.hash

        return True

    def count(self) -> int:
        return self._session.query(AuditLogModel).count()  # type: ignore[no-any-return]

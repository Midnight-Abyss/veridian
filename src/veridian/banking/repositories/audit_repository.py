"""Audit log repository for immutable audit trail."""

from __future__ import annotations

import hashlib
import json
import re
import uuid
from datetime import datetime, timedelta, timezone
from typing import TYPE_CHECKING

from sqlalchemy import text

from .models import AuditLogModel

if TYPE_CHECKING:
    from sqlalchemy.orm import Session


class AuditRepository:
    HASH_VERSION = 2
    _LOCK_NAME = "veridian.audit_logs.chain"

    def __init__(self, session: Session) -> None:
        self._session = session

    @staticmethod
    def _canonical_timestamp(value: datetime) -> str:
        if value.tzinfo is not None:
            value = value.astimezone(timezone.utc).replace(tzinfo=None)
        return value.isoformat(timespec="microseconds")

    @classmethod
    def _entry_hash(cls, values: dict) -> str:
        payload = {
            "version": cls.HASH_VERSION,
            "id": values["id"],
            "previous_hash": values["previous_hash"],
            "tenant_id": values["tenant_id"],
            "entity_type": values["entity_type"],
            "entity_id": values["entity_id"],
            "action": values["action"],
            "user_id": values["user_id"],
            "previous_state": values["previous_state"],
            "new_state": values["new_state"],
            "ip_address": values["ip_address"],
            "user_agent": values["user_agent"],
            "timestamp": cls._canonical_timestamp(values["timestamp"]),
        }
        encoded = json.dumps(
            payload,
            sort_keys=True,
            separators=(",", ":"),
            ensure_ascii=False,
            allow_nan=False,
        ).encode("utf-8")
        return hashlib.sha256(encoded).hexdigest()

    def _lock_chain(self) -> None:
        # Serialize concurrent PostgreSQL appenders so two transactions cannot
        # both extend the same head and create a forked chain.
        if self._session.get_bind().dialect.name == "postgresql":
            self._session.execute(
                text("SELECT pg_advisory_xact_lock(hashtext(:lock_name))"),
                {"lock_name": self._LOCK_NAME},
            )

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
        tenant_id: str | None = None,
    ) -> AuditLogModel:
        dialect = self._session.get_bind().dialect.name
        if tenant_id is None:
            if dialect == "postgresql":
                raise ValueError("tenant_id is required for PostgreSQL audit entries")
            tenant_id = "legacy"
        if (
            not isinstance(tenant_id, str)
            or re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._:-]{0,127}", tenant_id) is None
        ):
            raise ValueError("tenant_id must use the configured 1-128 character identifier syntax")
        self._lock_chain()
        latest = (
            self._session.query(AuditLogModel)
            .order_by(AuditLogModel.timestamp.desc(), AuditLogModel.id.desc())
            .first()
        )
        previous_hash = str(latest.hash) if latest else "0" * 64
        timestamp = datetime.now(timezone.utc).replace(tzinfo=None)
        if latest is not None and timestamp <= latest.timestamp:
            timestamp = latest.timestamp + timedelta(microseconds=1)

        values = {
            "id": str(uuid.uuid4()),
            "previous_hash": previous_hash,
            "tenant_id": tenant_id,
            "entity_type": entity_type,
            "entity_id": entity_id,
            "action": action,
            "user_id": user_id,
            "previous_state": previous_state,
            "new_state": new_state,
            "ip_address": ip_address,
            "user_agent": user_agent,
            "timestamp": timestamp,
        }
        model = AuditLogModel(
            **values,
            hash=self._entry_hash(values),
            hash_version=self.HASH_VERSION,
        )
        self._session.add(model)
        return model

    def get_by_entity(self, entity_type: str, entity_id: str, limit: int = 100) -> list[AuditLogModel]:
        return (
            self._session.query(AuditLogModel)
            .filter_by(entity_type=entity_type, entity_id=entity_id)
            .order_by(AuditLogModel.timestamp.desc(), AuditLogModel.id.desc())
            .limit(limit)
            .all()
        )

    def get_by_action(self, action: str, limit: int = 100) -> list[AuditLogModel]:
        return (
            self._session.query(AuditLogModel)
            .filter_by(action=action)
            .order_by(AuditLogModel.timestamp.desc(), AuditLogModel.id.desc())
            .limit(limit)
            .all()
        )

    def get_by_user(self, user_id: str, limit: int = 100) -> list[AuditLogModel]:
        return (
            self._session.query(AuditLogModel)
            .filter_by(user_id=user_id)
            .order_by(AuditLogModel.timestamp.desc(), AuditLogModel.id.desc())
            .limit(limit)
            .all()
        )

    def get_by_date_range(
        self,
        from_date: datetime,
        to_date: datetime,
        limit: int = 100,
    ) -> list[AuditLogModel]:
        return (
            self._session.query(AuditLogModel)
            .filter(AuditLogModel.timestamp >= from_date, AuditLogModel.timestamp <= to_date)
            .order_by(AuditLogModel.timestamp.desc(), AuditLogModel.id.desc())
            .limit(limit)
            .all()
        )

    def get_head_hash(self) -> str:
        latest = (
            self._session.query(AuditLogModel)
            .order_by(AuditLogModel.timestamp.desc(), AuditLogModel.id.desc())
            .first()
        )
        return str(latest.hash) if latest else "0" * 64

    def verify_integrity(self) -> bool:
        entries = (
            self._session.query(AuditLogModel)
            .order_by(AuditLogModel.timestamp.asc(), AuditLogModel.id.asc())
            .all()
        )
        expected_previous = "0" * 64
        for entry in entries:
            entry_hash = str(entry.hash)
            if str(entry.previous_hash) != expected_previous:
                return False
            if len(entry_hash) != 64 or any(character not in "0123456789abcdef" for character in entry_hash):
                return False
            hash_version = int(getattr(entry, "hash_version", 1))
            if hash_version not in (1, self.HASH_VERSION):
                return False
            if hash_version == self.HASH_VERSION:
                values = {
                    "id": entry.id,
                    "previous_hash": entry.previous_hash,
                    "tenant_id": entry.tenant_id,
                    "entity_type": entry.entity_type,
                    "entity_id": entry.entity_id,
                    "action": entry.action,
                    "user_id": entry.user_id,
                    "previous_state": entry.previous_state,
                    "new_state": entry.new_state,
                    "ip_address": entry.ip_address,
                    "user_agent": entry.user_agent,
                    "timestamp": entry.timestamp,
                }
                if self._entry_hash(values) != entry_hash:
                    return False
            expected_previous = entry_hash
        return True

    def count(self) -> int:
        return int(self._session.query(AuditLogModel).count())

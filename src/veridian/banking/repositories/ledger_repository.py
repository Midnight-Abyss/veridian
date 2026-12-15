"""Ledger repository for database access."""

from __future__ import annotations

from datetime import timezone
from decimal import Decimal
from typing import TYPE_CHECKING

from ..enums import EntryType
from ..ledger import LedgerEntry
from .models import AccountModel, LedgerEntryModel, TransactionModel

if TYPE_CHECKING:
    from datetime import datetime

    from sqlalchemy.orm import Session


class LedgerRepository:
    def __init__(self, session: Session) -> None:
        self._session = session

    def add(self, entry: LedgerEntry) -> LedgerEntry:
        account = self._session.query(AccountModel).filter_by(id=entry.account_id).first()
        transaction = self._session.query(TransactionModel).filter_by(id=entry.transaction_id).first()
        if account is None or transaction is None:
            raise ValueError("Ledger entry account and transaction must exist")
        if account.tenant_id != entry.tenant_id or transaction.tenant_id != entry.tenant_id:
            raise ValueError("Ledger entry, account and transaction must share a tenant")
        model = LedgerEntryModel(
            id=entry.id,
            tenant_id=entry.tenant_id,
            transaction_id=entry.transaction_id,
            account_id=entry.account_id,
            entry_type=entry.entry_type.value,
            amount=entry.amount,
            currency=entry.currency,
            balance_before=entry.balance_before,
            balance_after=entry.balance_after,
            timestamp=entry.timestamp,
            hash=entry.hash,
            previous_hash=entry.previous_hash,
            hash_version=entry.hash_version,
            description=entry.description,
            extra_metadata=entry.metadata,
        )
        self._session.add(model)
        return entry

    def get_by_id(self, entry_id: str) -> LedgerEntry | None:
        model = self._session.query(LedgerEntryModel).filter_by(id=entry_id).first()
        if not model:
            return None
        return self._to_domain(model)

    def get_by_id_for_tenant(self, tenant_id: str, entry_id: str) -> LedgerEntry | None:
        model = self._session.query(LedgerEntryModel).filter_by(tenant_id=tenant_id, id=entry_id).first()
        return self._to_domain(model) if model else None

    def get_by_account_for_tenant(self, tenant_id: str, account_id: str, limit: int = 100) -> list[LedgerEntry]:
        models = (
            self._session.query(LedgerEntryModel)
            .filter_by(tenant_id=tenant_id, account_id=account_id)
            .order_by(LedgerEntryModel.timestamp.desc())
            .limit(limit)
            .all()
        )
        return [self._to_domain(model) for model in models]

    def get_by_transaction_for_tenant(self, tenant_id: str, transaction_id: str) -> list[LedgerEntry]:
        models = self._session.query(LedgerEntryModel).filter_by(tenant_id=tenant_id, transaction_id=transaction_id).all()
        return [self._to_domain(model) for model in models]

    def get_by_account(self, account_id: str, limit: int = 100) -> list[LedgerEntry]:
        models = (
            self._session.query(LedgerEntryModel)
            .filter_by(account_id=account_id)
            .order_by(LedgerEntryModel.timestamp.desc())
            .limit(limit)
            .all()
        )
        return [self._to_domain(m) for m in models]

    def get_by_transaction(self, transaction_id: str) -> list[LedgerEntry]:
        models = self._session.query(LedgerEntryModel).filter_by(transaction_id=transaction_id).all()
        return [self._to_domain(m) for m in models]

    def get_by_date_range(
        self,
        account_id: str,
        from_date: datetime,
        to_date: datetime,
    ) -> list[LedgerEntry]:
        models = (
            self._session.query(LedgerEntryModel)
            .filter(
                LedgerEntryModel.account_id == account_id,
                LedgerEntryModel.timestamp >= from_date,
                LedgerEntryModel.timestamp <= to_date,
            )
            .order_by(LedgerEntryModel.timestamp.asc())
            .all()
        )
        return [self._to_domain(m) for m in models]

    def get_latest_entry(self, account_id: str) -> LedgerEntry | None:
        model = self._session.query(LedgerEntryModel).filter_by(account_id=account_id).order_by(LedgerEntryModel.timestamp.desc()).first()
        if not model:
            return None
        return self._to_domain(model)

    def get_latest_entry_for_tenant(self, tenant_id: str, account_id: str) -> LedgerEntry | None:
        model = (
            self._session.query(LedgerEntryModel)
            .filter_by(tenant_id=tenant_id, account_id=account_id)
            .order_by(LedgerEntryModel.timestamp.desc(), LedgerEntryModel.id.desc())
            .first()
        )
        return self._to_domain(model) if model else None

    def get_head_hash_for_tenant(self, tenant_id: str, account_id: str) -> str:
        entry = self.get_latest_entry_for_tenant(tenant_id, account_id)
        return entry.hash if entry else "0" * 64

    def get_head_hash(self, account_id: str) -> str:
        entry = self.get_latest_entry(account_id)
        return entry.hash if entry else "0" * 64

    def count(self) -> int:
        result: int = self._session.query(LedgerEntryModel).count()
        return result

    def count_by_account(self, account_id: str) -> int:
        result: int = self._session.query(LedgerEntryModel).filter_by(account_id=account_id).count()
        return result

    def _to_domain(self, model: LedgerEntryModel) -> LedgerEntry:
        timestamp = model.timestamp
        if timestamp.tzinfo is None:
            timestamp = timestamp.replace(tzinfo=timezone.utc)
        else:
            timestamp = timestamp.astimezone(timezone.utc)
        return LedgerEntry(
            id=model.id,
            tenant_id=model.tenant_id,
            transaction_id=model.transaction_id,
            account_id=model.account_id,
            entry_type=EntryType(model.entry_type),
            amount=Decimal(str(model.amount)),
            currency=model.currency,
            balance_before=Decimal(str(model.balance_before)),
            balance_after=Decimal(str(model.balance_after)),
            timestamp=timestamp,
            hash=model.hash,
            previous_hash=model.previous_hash,
            hash_version=model.hash_version,
            description=model.description or "",
            metadata=model.extra_metadata or {},
        )

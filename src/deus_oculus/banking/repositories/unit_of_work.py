"""Unit of Work pattern for transaction management."""

from __future__ import annotations

from contextlib import contextmanager
from typing import TYPE_CHECKING

from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker

from .account_repository import AccountRepository
from .audit_repository import AuditRepository
from .customer_repository import CustomerRepository
from .dispute_repository import DisputeRepository
from .ledger_repository import LedgerRepository
from .models import Base
from .transaction_repository import TransactionRepository

if TYPE_CHECKING:
    from collections.abc import Generator


class UnitOfWork:
    def __init__(self, database_url: str = "sqlite:///banking.db", echo: bool = False) -> None:
        self._engine = create_engine(database_url, echo=echo)
        self._session_factory = sessionmaker(bind=self._engine, expire_on_commit=False)
        self._session: Session | None = None

    def create_tables(self) -> None:
        Base.metadata.create_all(self._engine)

    def drop_tables(self) -> None:
        Base.metadata.drop_all(self._engine)

    @contextmanager
    def begin(self) -> Generator[UnitOfWork, None, None]:
        self._session = self._session_factory()
        try:
            yield self
            self._session.commit()
        except Exception:
            self._session.rollback()
            raise
        finally:
            self._session.close()
            self._session = None

    @property
    def session(self) -> Session:
        if self._session is None:
            raise RuntimeError("Unit of Work not started. Use 'with uow.begin() as uow:'")
        return self._session

    @property
    def customers(self) -> CustomerRepository:
        return CustomerRepository(self.session)

    @property
    def accounts(self) -> AccountRepository:
        return AccountRepository(self.session)

    @property
    def transactions(self) -> TransactionRepository:
        return TransactionRepository(self.session)

    @property
    def ledger(self) -> LedgerRepository:
        return LedgerRepository(self.session)

    @property
    def audit(self) -> AuditRepository:
        return AuditRepository(self.session)

    @property
    def disputes(self) -> DisputeRepository:
        return DisputeRepository(self.session)

    def commit(self) -> None:
        if self._session:
            self._session.commit()

    def rollback(self) -> None:
        if self._session:
            self._session.rollback()

    def flush(self) -> None:
        if self._session:
            self._session.flush()

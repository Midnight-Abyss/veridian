"""Unit of Work pattern for transaction management."""

from __future__ import annotations

from contextlib import contextmanager
from contextvars import ContextVar
from typing import TYPE_CHECKING

from sqlalchemy import create_engine, inspect, text
from sqlalchemy.orm import Session, sessionmaker

from .account_repository import AccountRepository
from .audit_repository import AuditRepository
from .customer_repository import CustomerRepository
from .dispute_repository import DisputeRepository
from .ledger_repository import LedgerRepository
from .models import Base
from .outbox_repository import OutboxEventModel, OutboxRepository  # noqa: F401 — register model metadata
from .transaction_repository import TransactionRepository

if TYPE_CHECKING:
    from collections.abc import Generator


class UnitOfWork:
    def __init__(self, database_url: str = "sqlite:///banking.db", echo: bool = False) -> None:
        self._engine = create_engine(database_url, echo=echo)
        self._session_factory = sessionmaker(bind=self._engine, expire_on_commit=False)
        self._session_context: ContextVar[Session | None] = ContextVar(
            f"veridian_uow_session_{id(self)}", default=None
        )

    def create_tables(self) -> None:
        Base.metadata.create_all(self._engine)

    def drop_tables(self) -> None:
        Base.metadata.drop_all(self._engine)

    @contextmanager
    def begin(self, tenant_id: str | None = None) -> Generator[UnitOfWork, None, None]:
        if self._session_context.get() is not None:
            raise RuntimeError("Nested Unit of Work contexts are not supported")
        postgres_tenant_id: str | None = None
        if self._engine.dialect.name == "postgresql":
            if not isinstance(tenant_id, str) or not tenant_id.strip() or len(tenant_id) > 128:
                raise ValueError("A valid tenant_id is required for PostgreSQL banking transactions")
            postgres_tenant_id = tenant_id.strip()
        session = self._session_factory()
        token = self._session_context.set(session)
        try:
            if postgres_tenant_id is not None:
                session.execute(
                    text("SELECT set_config('veridian.tenant_id', :tenant_id, true)"),
                    {"tenant_id": postgres_tenant_id},
                )
            yield self
            session.commit()
        except Exception:
            session.rollback()
            raise
        finally:
            session.close()
            self._session_context.reset(token)

    @property
    def session(self) -> Session:
        session = self._session_context.get()
        if session is None:
            raise RuntimeError("Unit of Work not started. Use 'with uow.begin() as uow:'")
        return session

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

    @property
    def outbox(self) -> OutboxRepository:
        return OutboxRepository(self.session)

    def commit(self) -> None:
        self.session.commit()

    def rollback(self) -> None:
        self.session.rollback()

    def flush(self) -> None:
        self.session.flush()

    def verify_schema_revision(self, expected_revision: str) -> None:
        """Require an Alembic-managed schema at the exact expected head.

        Production startup must not call create_all(): that bypasses migration
        logic, RLS/policy setup and carefully ordered data transformations.
        """
        if not isinstance(expected_revision, str) or not expected_revision.strip():
            raise ValueError("An expected Alembic revision is required")
        if not inspect(self._engine).has_table("alembic_version"):
            raise RuntimeError("Database migrations are missing; apply Alembic migrations before startup")
        with self._engine.connect() as connection:
            if self._engine.dialect.name == "postgresql":
                role_flags = connection.execute(
                    text(
                        "SELECT rolsuper, rolbypassrls FROM pg_roles "
                        "WHERE rolname = current_user"
                    )
                ).one_or_none()
                if role_flags is None or bool(role_flags[0]) or bool(role_flags[1]):
                    raise RuntimeError(
                        "Persistent banking database role must not be SUPERUSER or BYPASSRLS"
                    )
            revisions = connection.execute(text("SELECT version_num FROM alembic_version")).scalars().all()
        if revisions != [expected_revision]:
            raise RuntimeError(
                "Database schema revision is not current; apply Alembic migrations before startup"
            )

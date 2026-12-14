"""Deployment boundary tests for the persistent-only banking server."""
from __future__ import annotations

import pytest
from sqlalchemy import text

from veridian.banking.api.persistent_server import build_persistent_banking_runtime
from veridian.banking.repositories.unit_of_work import UnitOfWork


class FakeUnitOfWork:
    def __init__(self, database_url: str) -> None:
        self.database_url = database_url
        self.created = False
        self.verified_revision = None
        self.disposed = False
        owner = self
        self._engine = type("Engine", (), {"dispose": lambda self: setattr(owner, "disposed", True)})()

    def create_tables(self) -> None:
        self.created = True

    def verify_schema_revision(self, revision: str) -> None:
        self.verified_revision = revision


def _env(**overrides: str) -> dict[str, str]:
    values = {
        "VERIDIAN_BANKING_DATABASE_URL": "postgresql://user:pass@localhost:5432/veridian?sslmode=verify-full",
        "VERIDIAN_JWT_SECRET": "test-secret-that-is-at-least-thirty-two-bytes",
        "VERIDIAN_ALLOWED_TENANTS": "tenant-a,tenant-b",
    }
    values.update(overrides)
    return values


def test_persistent_server_requires_durable_database_url() -> None:
    for url in ("", "sqlite://", "sqlite:///:memory:"):
        with pytest.raises(RuntimeError, match=r"durable storage|PostgreSQL"):
            build_persistent_banking_runtime(_env(VERIDIAN_BANKING_DATABASE_URL=url), unit_of_work_factory=FakeUnitOfWork)


def test_persistent_server_requires_strong_secret_and_explicit_tenants() -> None:
    with pytest.raises(RuntimeError, match="32 bytes"):
        build_persistent_banking_runtime(_env(VERIDIAN_JWT_SECRET="short"), unit_of_work_factory=FakeUnitOfWork)
    with pytest.raises(RuntimeError, match="explicitly enumerate"):
        build_persistent_banking_runtime(_env(VERIDIAN_ALLOWED_TENANTS="*"), unit_of_work_factory=FakeUnitOfWork)

    invalid_values = (
        "tenant-a,tenant-a",
        "tenant-a,bad tenant",
        "tenant-a,../escape",
        ",".join(f"tenant-{index}" for index in range(101)),
    )
    for invalid in invalid_values:
        with pytest.raises(RuntimeError, match="tenant"):
            build_persistent_banking_runtime(
                _env(VERIDIAN_ALLOWED_TENANTS=invalid),
                unit_of_work_factory=FakeUnitOfWork,
            )


def test_persistent_server_builds_only_persistent_routes() -> None:
    app, uow, config = build_persistent_banking_runtime(_env(), unit_of_work_factory=FakeUnitOfWork)
    assert uow.created is False
    assert uow.verified_revision == "005_tenant_scoped_customer_email"
    assert config.allowed_tenants == ("tenant-a", "tenant-b")
    assert app.docs_url is None
    assert set(app.openapi()["paths"]) == {
        "/v1/persistent-banking/accounts/{account_id}",
        "/v1/persistent-banking/transfers",
    }



def test_persistent_server_rejects_unsupported_or_non_durable_database_urls() -> None:
    invalid_urls = (
        "sqlite:///relative.db",
        "mysql+pymysql://user:pass@localhost/veridian",
        "postgresql://",
        "sqlite:////tmp/veridian.db?mode=memory",
    )
    for url in invalid_urls:
        with pytest.raises(RuntimeError):
            build_persistent_banking_runtime(
                _env(VERIDIAN_BANKING_DATABASE_URL=url),
                unit_of_work_factory=FakeUnitOfWork,
            )


def test_persistent_server_requires_encrypted_postgres_transport() -> None:
    for sslmode in (
        "", "?sslmode=disable", "?sslmode=prefer", "?sslmode=allow",
        "?sslmode=require", "?sslmode=verify-ca",
        "?sslmode=verify-full&sslmode=",
    ):
        url = "postgresql://user:pass@localhost:5432/veridian" + sslmode
        with pytest.raises(RuntimeError, match="sslmode"):
            build_persistent_banking_runtime(
                _env(VERIDIAN_BANKING_DATABASE_URL=url),
                unit_of_work_factory=FakeUnitOfWork,
            )


def test_postgres_urls_select_psycopg_v3_driver() -> None:
    _app, uow, config = build_persistent_banking_runtime(
        _env(VERIDIAN_BANKING_DATABASE_URL="postgresql://user:pass@localhost:5432/veridian?sslmode=verify-full"),
        unit_of_work_factory=FakeUnitOfWork,
    )
    assert uow.database_url.startswith("postgresql+psycopg://")
    assert config.db_backend == "postgres"


def test_persistent_server_disposes_database_pool_on_asgi_shutdown() -> None:
    app, uow, _config = build_persistent_banking_runtime(_env(), unit_of_work_factory=FakeUnitOfWork)
    assert uow.disposed is False
    for handler in app.router.on_shutdown:
        handler()
    assert uow.disposed is True



def test_persistent_server_refuses_missing_or_outdated_alembic_schema(tmp_path) -> None:
    database = tmp_path / "schema.db"
    uow = UnitOfWork(f"sqlite:///{database}")
    try:
        with pytest.raises(RuntimeError, match="migrations are missing"):
            uow.verify_schema_revision("005_tenant_scoped_customer_email")
        with uow._engine.begin() as connection:
            connection.execute(text("CREATE TABLE alembic_version (version_num VARCHAR(32) NOT NULL)"))
            connection.execute(text("INSERT INTO alembic_version (version_num) VALUES ('004_audit_actor_subject')"))
        with pytest.raises(RuntimeError, match="not current"):
            uow.verify_schema_revision("005_tenant_scoped_customer_email")
        with uow._engine.begin() as connection:
            connection.execute(text("UPDATE alembic_version SET version_num = '005_tenant_scoped_customer_email'"))
        uow.verify_schema_revision("005_tenant_scoped_customer_email")
    finally:
        uow._engine.dispose()

"""Deployment boundary tests for the persistent-only banking server."""
from __future__ import annotations

import pytest

from veridian.banking.api.persistent_server import build_persistent_banking_runtime


class FakeUnitOfWork:
    def __init__(self, database_url: str) -> None:
        self.database_url = database_url
        self.created = False
        self._engine = type("Engine", (), {"dispose": lambda self: None})()

    def create_tables(self) -> None:
        self.created = True


def _env(**overrides: str) -> dict[str, str]:
    values = {
        "VERIDIAN_BANKING_DATABASE_URL": "sqlite:////tmp/veridian-test.db",
        "VERIDIAN_JWT_SECRET": "test-secret-that-is-at-least-thirty-two-bytes",
        "VERIDIAN_ALLOWED_TENANTS": "tenant-a,tenant-b",
    }
    values.update(overrides)
    return values


def test_persistent_server_requires_durable_database_url() -> None:
    for url in ("", "sqlite://", "sqlite:///:memory:"):
        with pytest.raises(RuntimeError, match="durable storage"):
            build_persistent_banking_runtime(_env(VERIDIAN_BANKING_DATABASE_URL=url), unit_of_work_factory=FakeUnitOfWork)


def test_persistent_server_requires_strong_secret_and_explicit_tenants() -> None:
    with pytest.raises(RuntimeError, match="32 bytes"):
        build_persistent_banking_runtime(_env(VERIDIAN_JWT_SECRET="short"), unit_of_work_factory=FakeUnitOfWork)
    with pytest.raises(RuntimeError, match="explicitly enumerate"):
        build_persistent_banking_runtime(_env(VERIDIAN_ALLOWED_TENANTS="*"), unit_of_work_factory=FakeUnitOfWork)


def test_persistent_server_builds_only_persistent_routes() -> None:
    app, uow, config = build_persistent_banking_runtime(_env(), unit_of_work_factory=FakeUnitOfWork)
    assert uow.created is True
    assert config.allowed_tenants == ("tenant-a", "tenant-b")
    assert app.docs_url is None
    assert set(app.openapi()["paths"]) == {
        "/v1/persistent-banking/accounts/{account_id}",
        "/v1/persistent-banking/transfers",
    }



def test_postgres_urls_select_psycopg_v3_driver() -> None:
    _app, uow, config = build_persistent_banking_runtime(
        _env(VERIDIAN_BANKING_DATABASE_URL="postgresql://user:pass@localhost:5432/veridian"),
        unit_of_work_factory=FakeUnitOfWork,
    )
    assert uow.database_url.startswith("postgresql+psycopg://")
    assert config.db_backend == "postgres"

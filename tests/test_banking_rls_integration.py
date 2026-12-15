"""Real PostgreSQL integration tests for tenant row-level security.

Run with VERIDIAN_RLS_TEST_DATABASE_URL pointing to a non-superuser,
NOBYPASSRLS application role that does not own the banking tables.
"""
from __future__ import annotations

import os
import uuid

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from veridian.banking.repositories import UnitOfWork

DB_URL = os.getenv("VERIDIAN_RLS_TEST_DATABASE_URL", "")
pytestmark = pytest.mark.skipif(
    not DB_URL,
    reason="VERIDIAN_RLS_TEST_DATABASE_URL not set — skipping banking RLS integration tests",
)


@pytest.fixture()
def uow():
    instance = UnitOfWork(DB_URL)
    yield instance
    instance._engine.dispose()


def _insert_customer(uow: UnitOfWork, tenant_id: str, customer_id: str) -> None:
    with uow.begin(tenant_id=tenant_id) as active:
        active.session.execute(
            text(
                "INSERT INTO customers (id, tenant_id, first_name, last_name, email) "
                "VALUES (:id, :tenant_id, 'RLS', 'Test', :email)"
            ),
            {"id": customer_id, "tenant_id": tenant_id, "email": f"{customer_id}@example.test"},
        )


def test_postgres_rls_filters_rows_even_without_repository_tenant_predicates(uow: UnitOfWork) -> None:
    suffix = uuid.uuid4().hex
    tenant_a, tenant_b = f"rls-a-{suffix}", f"rls-b-{suffix}"
    customer_a, customer_b = str(uuid.uuid4()), str(uuid.uuid4())
    _insert_customer(uow, tenant_a, customer_a)
    _insert_customer(uow, tenant_b, customer_b)

    with uow.begin(tenant_id=tenant_a) as active:
        rows = active.session.execute(
            text("SELECT id, tenant_id FROM customers WHERE id IN (:a, :b)"),
            {"a": customer_a, "b": customer_b},
        ).all()
    assert rows == [(customer_a, tenant_a)]

    # SET LOCAL must be cleared when the transaction ends and the pooled
    # connection is returned; a later context-free borrower sees no rows.
    with uow._engine.connect() as connection:
        assert connection.execute(text("SELECT id FROM customers WHERE id = :id"), {"id": customer_a}).all() == []


def test_rls_is_enabled_and_forced_on_every_tenant_owned_banking_table(uow: UnitOfWork) -> None:
    expected = {"customers", "accounts", "transactions", "ledger_entries"}
    with uow._engine.connect() as connection:
        rows = connection.execute(
            text(
                "SELECT c.relname, c.relrowsecurity, c.relforcerowsecurity "
                "FROM pg_class AS c JOIN pg_namespace AS n ON n.oid = c.relnamespace "
                "WHERE n.nspname = current_schema() AND c.relname = ANY(:tables)"
            ),
            {"tables": list(expected)},
        ).all()
    assert {row[0] for row in rows} == expected
    assert all(row[1] and row[2] for row in rows)


def test_postgres_rls_rejects_cross_tenant_writes(uow: UnitOfWork) -> None:
    suffix = uuid.uuid4().hex
    tenant_a, tenant_b = f"rls-a-{suffix}", f"rls-b-{suffix}"
    customer_id = str(uuid.uuid4())

    with pytest.raises(DBAPIError):
        with uow.begin(tenant_id=tenant_a) as active:
            active.session.execute(
                text(
                    "INSERT INTO customers (id, tenant_id, first_name, last_name, email) "
                    "VALUES (:id, :tenant_id, 'RLS', 'Denied', :email)"
                ),
                {
                    "id": customer_id,
                    "tenant_id": tenant_b,
                    "email": f"{customer_id}@example.test",
                },
            )


def test_postgres_rls_denies_reads_without_transaction_local_tenant(uow: UnitOfWork) -> None:
    with uow._engine.connect() as connection:
        rows = connection.execute(text("SELECT id FROM customers")).all()
    assert rows == []


def test_schema_verification_rejects_superuser_runtime_role(uow: UnitOfWork) -> None:
    # The dedicated application role must be accepted at the exact schema head.
    uow.verify_schema_revision("006_banking_tenant_rls")

    admin_url = os.getenv("VERIDIAN_RLS_ADMIN_DATABASE_URL", "")
    if not admin_url:
        pytest.skip("VERIDIAN_RLS_ADMIN_DATABASE_URL not set")
    admin_uow = UnitOfWork(admin_url)
    try:
        with pytest.raises(RuntimeError, match="SUPERUSER or BYPASSRLS"):
            admin_uow.verify_schema_revision("006_banking_tenant_rls")
    finally:
        admin_uow._engine.dispose()


def test_postgres_uow_requires_tenant_context(uow: UnitOfWork) -> None:
    with pytest.raises(ValueError, match="tenant_id"):
        with uow.begin():
            pass

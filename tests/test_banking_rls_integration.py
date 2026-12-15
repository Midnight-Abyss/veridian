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
    expected = {"customers", "accounts", "transactions", "ledger_entries", "disputes", "audit_logs", "audit_events", "banking_outbox"}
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


def test_composite_foreign_keys_reject_cross_tenant_banking_relationships(uow: UnitOfWork) -> None:
    suffix = uuid.uuid4().hex
    tenant_a, tenant_b = f"fk-a-{suffix}", f"fk-b-{suffix}"
    customer_a, customer_b = str(uuid.uuid4()), str(uuid.uuid4())
    account_a, account_b = str(uuid.uuid4()), str(uuid.uuid4())
    transaction_a = str(uuid.uuid4())

    _insert_customer(uow, tenant_a, customer_a)
    _insert_customer(uow, tenant_b, customer_b)

    for tenant_id, customer_id, account_id, number in (
        (tenant_a, customer_a, account_a, f"A{suffix[:9]}"),
        (tenant_b, customer_b, account_b, f"B{suffix[:9]}"),
    ):
        with uow.begin(tenant_id=tenant_id) as active:
            active.session.execute(
                text(
                    "INSERT INTO accounts "
                    "(id, tenant_id, customer_id, account_number, type, status, balance, available_balance, currency) "
                    "VALUES (:id, :tenant_id, :customer_id, :number, 'checking', 'active', 0, 0, 'USD')"
                ),
                {"id": account_id, "tenant_id": tenant_id, "customer_id": customer_id, "number": number},
            )

    with uow.begin(tenant_id=tenant_a) as active:
        active.session.execute(
            text(
                "INSERT INTO transactions "
                "(id, tenant_id, idempotency_key, type, status, source_account_id, amount, currency) "
                "VALUES (:id, :tenant_id, :key, 'withdrawal', 'completed', :account_id, 1, 'USD')"
            ),
            {"id": transaction_a, "tenant_id": tenant_a, "key": f"fk-{transaction_a}", "account_id": account_a},
        )

    # A transaction in tenant A must not reference an account in tenant B,
    # even when the caller writes SQL directly rather than using repositories.
    with uow.begin(tenant_id=tenant_a) as active:
        with pytest.raises(DBAPIError):
            active.session.execute(
                text(
                    "INSERT INTO transactions "
                    "(id, tenant_id, idempotency_key, type, status, source_account_id, amount, currency) "
                    "VALUES (:id, :tenant_id, :key, 'withdrawal', 'completed', :account_id, 1, 'USD')"
                ),
                {"id": str(uuid.uuid4()), "tenant_id": tenant_a, "key": f"fk-{uuid.uuid4()}", "account_id": account_b},
            )

    # The ledger's account and transaction references must independently
    # resolve inside the ledger row's tenant.
    with uow.begin(tenant_id=tenant_a) as active:
        with pytest.raises(DBAPIError):
            active.session.execute(
                text(
                    "INSERT INTO ledger_entries "
                    "(id, tenant_id, transaction_id, account_id, entry_type, amount, currency, "
                    "balance_before, balance_after, hash, previous_hash) "
                    "VALUES (:id, :tenant_id, :transaction_id, :account_id, 'debit', 1, 'USD', "
                    "1, 0, :hash, :previous_hash)"
                ),
                {
                    "id": str(uuid.uuid4()),
                    "tenant_id": tenant_a,
                    "transaction_id": transaction_a,
                    "account_id": account_b,
                    "hash": "a" * 64,
                    "previous_hash": "0" * 64,
                },
            )


def test_schema_verification_rejects_superuser_runtime_role(uow: UnitOfWork) -> None:
    # The dedicated application role must be accepted at the exact schema head.
    uow.verify_schema_revision("013_banking_transactional_outbox")

    admin_url = os.getenv("VERIDIAN_RLS_ADMIN_DATABASE_URL", "")
    if not admin_url:
        pytest.skip("VERIDIAN_RLS_ADMIN_DATABASE_URL not set")
    admin_uow = UnitOfWork(admin_url)
    try:
        with pytest.raises(RuntimeError, match="SUPERUSER or BYPASSRLS"):
            admin_uow.verify_schema_revision("013_banking_transactional_outbox")
    finally:
        admin_uow._engine.dispose()


def test_postgres_uow_requires_tenant_context(uow: UnitOfWork) -> None:
    with pytest.raises(ValueError, match="tenant_id"):
        with uow.begin():
            pass


def _insert_dispute(uow: UnitOfWork, tenant_id: str, customer_id: str, dispute_id: str) -> None:
    transaction_id = str(uuid.uuid4())
    with uow.begin(tenant_id=tenant_id) as active:
        active.session.execute(
            text(
                "INSERT INTO transactions (id, tenant_id, idempotency_key, type, status, amount, currency) "
                "VALUES (:id, :tenant_id, :key, 'deposit', 'completed', 10.00, 'USD')"
            ),
            {"id": transaction_id, "tenant_id": tenant_id, "key": f"rls-{transaction_id}"},
        )
        active.session.execute(
            text(
                "INSERT INTO disputes (id, transaction_id, customer_id, type, status, amount, currency, reason) "
                "VALUES (:id, :transaction_id, :customer_id, 'unauthorized', 'submitted', 10.00, 'USD', 'RLS test')"
            ),
            {"id": dispute_id, "transaction_id": transaction_id, "customer_id": customer_id},
        )


def test_dispute_rls_derives_tenant_from_both_owner_records(uow: UnitOfWork) -> None:
    suffix = uuid.uuid4().hex
    tenant_a, tenant_b = f"dispute-a-{suffix}", f"dispute-b-{suffix}"
    customer_a, customer_b = str(uuid.uuid4()), str(uuid.uuid4())
    dispute_a, dispute_b = str(uuid.uuid4()), str(uuid.uuid4())
    _insert_customer(uow, tenant_a, customer_a)
    _insert_customer(uow, tenant_b, customer_b)
    _insert_dispute(uow, tenant_a, customer_a, dispute_a)
    _insert_dispute(uow, tenant_b, customer_b, dispute_b)

    with uow.begin(tenant_id=tenant_a) as active:
        visible = active.session.execute(
            text("SELECT id FROM disputes WHERE id IN (:a, :b) ORDER BY id"),
            {"a": dispute_a, "b": dispute_b},
        ).scalars().all()
    assert visible == [dispute_a]

    with uow.begin(tenant_id=tenant_a) as active:
        with pytest.raises(DBAPIError):
            active.session.execute(
                text(
                    "INSERT INTO disputes (id, transaction_id, customer_id, type, status, amount, currency, reason) "
                    "VALUES (:id, (SELECT id FROM transactions WHERE tenant_id = :tenant_a LIMIT 1), "
                    ":customer_b, 'unauthorized', 'submitted', 10.00, 'USD', 'cross tenant')"
                ),
                {"id": str(uuid.uuid4()), "tenant_a": tenant_a, "customer_b": customer_b},
            )


def _insert_audit_log(uow: UnitOfWork, tenant_id: str, entry_id: str) -> None:
    with uow.begin(tenant_id=tenant_id) as active:
        active.session.execute(
            text(
                "INSERT INTO audit_logs "
                "(id, tenant_id, entity_type, entity_id, action, hash, previous_hash) "
                "VALUES (:id, :tenant_id, 'customer', :entity_id, 'create', :hash, :previous_hash)"
            ),
            {
                "id": entry_id,
                "tenant_id": tenant_id,
                "entity_id": entry_id,
                "hash": "a" * 64,
                "previous_hash": "0" * 64,
            },
        )


def test_audit_log_rls_scopes_reads_and_rejects_cross_tenant_writes(uow: UnitOfWork) -> None:
    suffix = uuid.uuid4().hex
    tenant_a, tenant_b = f"audit-a-{suffix}", f"audit-b-{suffix}"
    entry_a, entry_b = str(uuid.uuid4()), str(uuid.uuid4())
    _insert_audit_log(uow, tenant_a, entry_a)
    _insert_audit_log(uow, tenant_b, entry_b)

    with uow.begin(tenant_id=tenant_a) as active:
        visible = active.session.execute(
            text("SELECT id FROM audit_logs WHERE id IN (:a, :b) ORDER BY id"),
            {"a": entry_a, "b": entry_b},
        ).scalars().all()
    assert visible == [entry_a]

    with uow.begin(tenant_id=tenant_a) as active:
        with pytest.raises(DBAPIError):
            active.session.execute(
                text(
                    "INSERT INTO audit_logs "
                    "(id, tenant_id, entity_type, entity_id, action, hash, previous_hash) "
                    "VALUES (:id, :tenant_b, 'customer', :entity_id, 'create', :hash, :previous_hash)"
                ),
                {
                    "id": str(uuid.uuid4()),
                    "tenant_b": tenant_b,
                    "entity_id": "cross-tenant",
                    "hash": "b" * 64,
                    "previous_hash": "0" * 64,
                },
            )


def _insert_audit_event(uow: UnitOfWork, tenant_id: str, event_id: str) -> None:
    with uow.begin(tenant_id=tenant_id) as active:
        active.session.execute(
            text(
                "INSERT INTO audit_events (tenant_id, transaction_id, actor_sub, event_type, details_json) "
                "VALUES (:tenant_id, :transaction_id, :actor_sub, 'rls.test', '{}'::json)"
            ),
            {
                "tenant_id": tenant_id,
                "transaction_id": event_id,
                "actor_sub": "rls-test-actor",
            },
        )


def test_decision_audit_events_rls_scopes_reads_and_rejects_cross_tenant_writes(uow: UnitOfWork) -> None:
    suffix = uuid.uuid4().hex
    tenant_a, tenant_b = f"audit-event-a-{suffix}", f"audit-event-b-{suffix}"
    event_a, event_b = str(uuid.uuid4()), str(uuid.uuid4())
    _insert_audit_event(uow, tenant_a, event_a)
    _insert_audit_event(uow, tenant_b, event_b)

    with uow.begin(tenant_id=tenant_a) as active:
        visible = active.session.execute(
            text("SELECT transaction_id FROM audit_events WHERE transaction_id IN (:a, :b) ORDER BY transaction_id"),
            {"a": event_a, "b": event_b},
        ).scalars().all()
    assert visible == [event_a]

    with uow.begin(tenant_id=tenant_a) as active:
        with pytest.raises(DBAPIError):
            active.session.execute(
                text(
                    "INSERT INTO audit_events (tenant_id, transaction_id, actor_sub, event_type, details_json) "
                    "VALUES (:tenant_b, :transaction_id, 'attacker', 'rls.cross_tenant', '{}'::jsonb)"
                ),
                {"tenant_b": tenant_b, "transaction_id": str(uuid.uuid4())},
            )


def test_postgres_decision_repository_sets_audit_rls_context() -> None:
    from veridian.repositories import PostgresDecisionRepository

    tenant_a, tenant_b = f"decision-a-{uuid.uuid4().hex}", f"decision-b-{uuid.uuid4().hex}"
    event_type = f"decision.rls.{uuid.uuid4().hex}"
    psycopg_url = DB_URL.replace("postgresql+psycopg://", "postgresql://", 1)
    repository = PostgresDecisionRepository(psycopg_url)
    try:
        repository.add_audit_event(
            tenant_a,
            event_type,
            {"scope": "tenant-a"},
            actor_sub="rls-authenticated-subject",
        )
        assert any(
            event["event_type"] == event_type
            for event in repository.list_recent_audit(tenant_a, limit=100)
        )
        assert not any(
            event["event_type"] == event_type
            for event in repository.list_recent_audit(tenant_b, limit=100)
        )
    finally:
        repository.close()



def test_outbox_rls_rejects_cross_tenant_writes_and_hides_other_tenants(uow: UnitOfWork) -> None:
    from datetime import datetime, timezone

    tenant_a, tenant_b = f"outbox-a-{uuid.uuid4().hex}", f"outbox-b-{uuid.uuid4().hex}"
    event_id = str(uuid.uuid4())
    now = datetime.now(timezone.utc)

    with pytest.raises(DBAPIError):
        with uow.begin(tenant_id=tenant_a) as active:
            active.session.execute(
                text(
                    "INSERT INTO banking_outbox "
                    "(id, tenant_id, dedupe_key, event_type, aggregate_id, payload, available_at, created_at) "
                    "VALUES (:id, :tenant_id, :dedupe_key, 'transfer.completed', :aggregate_id, "
                    "'{}'::jsonb, :available_at, :created_at)"
                ),
                {
                    "id": event_id,
                    "tenant_id": tenant_b,
                    "dedupe_key": f"transfer:{event_id}",
                    "aggregate_id": event_id,
                    "available_at": now,
                    "created_at": now,
                },
            )

    with uow.begin(tenant_id=tenant_a) as active:
        rows = active.session.execute(
            text("SELECT id FROM banking_outbox WHERE tenant_id = :tenant"),
            {"tenant": tenant_b},
        ).all()
    assert rows == []


def test_outbox_dispatcher_claim_and_ack_are_tenant_scoped_under_restricted_role(uow: UnitOfWork) -> None:
    from sqlalchemy import select

    from veridian.banking.repositories.outbox_repository import OutboxEventModel
    from veridian.banking.services.outbox_dispatcher import OutboxDispatcher

    suffix = uuid.uuid4().hex
    tenant_id = f"outbox-rls-{suffix}"
    other_tenant = f"outbox-other-{suffix}"
    dedupe_key = f"rls-event-{suffix}"

    with uow.begin(tenant_id=tenant_id) as active:
        event = active.outbox.enqueue(
            tenant_id, "rls.lab.event", "aggregate-rls",
            dedupe_key, {"tenant": tenant_id},
        )
        active.flush()
        event_id = event.id

    received = []
    dispatcher = OutboxDispatcher(
        uow, {"rls.lab.event": received.append},
        worker_id=f"rls-worker-{suffix}",
    )
    result = dispatcher.dispatch_batch(tenant_id)

    assert result["claimed"] == 1
    assert result["delivered"] == 1
    assert received[0]["tenant_id"] == tenant_id
    assert received[0]["id"] == event_id

    with uow.begin(tenant_id=tenant_id) as active:
        delivered = active.session.scalar(
            select(OutboxEventModel).where(OutboxEventModel.id == event_id)
        )
        assert delivered is not None
        assert delivered.status == "delivered"

    with uow.begin(tenant_id=other_tenant) as active:
        assert active.session.scalar(
            select(OutboxEventModel).where(OutboxEventModel.id == event_id)
        ) is None

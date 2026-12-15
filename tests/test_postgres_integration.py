"""PostgreSQL integration tests for Veridian.

These tests run against a real PostgreSQL instance in CI via the
postgres-integration job in validate.yml. Skipped if VERIDIAN_DB_URL
is not set (local dev without Postgres).
"""

from __future__ import annotations

import os
import uuid

import pytest

DB_URL = os.getenv("VERIDIAN_DB_URL", "")

pytestmark = pytest.mark.skipif(
    not DB_URL,
    reason="VERIDIAN_DB_URL not set — skipping PostgreSQL integration tests",
)


@pytest.fixture(scope="module")
def repo():
    """Create a fresh PostgresDecisionRepository for the test module."""
    from veridian.repositories import PostgresDecisionRepository

    r = PostgresDecisionRepository(DB_URL)
    yield r
    # These tables are Alembic-managed. Never drop migration-owned tables
    # from a test fixture; the CI database is disposable and migrations own
    # their lifecycle.


SAMPLE_REQUEST = {
    "transactionId": "pg-txn-001",
    "timestamp": "2026-04-08T12:00:00Z",
    "deterministicScore": 0.7,
    "typologies": [{"name": "velocity", "score": 0.5}],
    "ruleSignals": [{"ruleId": "velocity-24h", "triggered": True}],
}

SAMPLE_RESPONSE = {
    "deterministicDecision": "review",
    "finalDecision": "review",
    "audit": {
        "hashAlgo": "SHA-256",
        "artifactHash": "abc123deadbeef",
    },
    "ruleAnalysis": {
        "compositeScore": 0.42,
        "triggeredRules": ["velocity-24h"],
        "reasons": ["high transaction velocity detected"],
        "typologyScores": [{"name": "velocity", "score": 0.5, "triggeredRules": ["velocity-24h"]}],
    },
}

TENANT = "test-tenant"


class TestPostgresRepositoryBasics:
    def test_ping(self, repo):
        assert repo.ping() is True

    def test_save_and_retrieve_decision(self, repo):
        repo.save_decision(TENANT, "pg-txn-001", SAMPLE_REQUEST, SAMPLE_RESPONSE)
        result = repo.get_by_transaction_id(TENANT, "pg-txn-001")
        assert result is not None
        assert result["finalDecision"] == "review"
        assert result["audit"]["artifactHash"] == "abc123deadbeef"

    def test_idempotent_conflict(self, repo):
        from veridian.repositories import RepositoryConflictError

        with pytest.raises(RepositoryConflictError):
            repo.save_decision(TENANT, "pg-txn-001", SAMPLE_REQUEST, SAMPLE_RESPONSE)

    def test_get_nonexistent(self, repo):
        result = repo.get_by_transaction_id(TENANT, "does-not-exist")
        assert result is None

    def test_list_recent(self, repo):
        items = repo.list_recent(TENANT, limit=10)
        assert len(items) >= 1
        assert items[0]["transaction_id"] == "pg-txn-001"

    def test_audit_event_written(self, repo):
        events = repo.list_recent_audit(TENANT, limit=10)
        assert len(events) >= 1
        assert events[0]["event_type"] == "decision.saved"

    def test_manual_audit_event(self, repo):
        repo.add_audit_event(TENANT, "test.event", {"key": "value"}, transaction_id="pg-txn-001")
        events = repo.list_recent_audit(TENANT, limit=10)
        types = [e["event_type"] for e in events]
        assert "test.event" in types


class TestPostgresBatchFlow:
    """Test multiple saves simulate the batch API path."""

    def test_batch_saves(self, repo):
        for i in range(1, 4):
            tx_id = f"pg-batch-{i:03d}"
            req = {**SAMPLE_REQUEST, "transactionId": tx_id}
            resp = {**SAMPLE_RESPONSE}
            resp["audit"] = {**resp["audit"], "artifactHash": f"hash-{i}"}  # type: ignore[dict-item]
            repo.save_decision(TENANT, tx_id, req, resp)

        items = repo.list_recent(TENANT, limit=50)
        tx_ids = {item["transaction_id"] for item in items}
        assert "pg-batch-001" in tx_ids
        assert "pg-batch-002" in tx_ids
        assert "pg-batch-003" in tx_ids

    def test_cross_tenant_isolation(self, repo):
        other_tenant = "other-tenant"
        req = {**SAMPLE_REQUEST, "transactionId": "pg-cross-001"}
        repo.save_decision(other_tenant, "pg-cross-001", req, SAMPLE_RESPONSE)
        # Original tenant should not see it
        result = repo.get_by_transaction_id(TENANT, "pg-cross-001")
        assert result is None
        # Other tenant should
        result = repo.get_by_transaction_id(other_tenant, "pg-cross-001")
        assert result is not None


def test_audit_events_persist_authenticated_actor_subject(repo):
    import psycopg

    repo.add_audit_event(
        TENANT,
        "actor.subject.test",
        {"purpose": "schema contract"},
        transaction_id="pg-actor-subject",
        actor_sub="authenticated-user-42",
    )
    with psycopg.connect(DB_URL) as conn, conn.cursor() as cur:
        cur.execute(
            "SELECT actor_sub FROM audit_events WHERE tenant_id = %s AND event_type = %s",
            (TENANT, "actor.subject.test"),
        )
        row = cur.fetchone()
    assert row is not None
    assert row[0] == "authenticated-user-42"


def test_banking_tables_have_non_nullable_tenant_columns():
    import psycopg

    with psycopg.connect(DB_URL) as conn, conn.cursor() as cur:
        cur.execute(
            """
            SELECT table_name, is_nullable
            FROM information_schema.columns
            WHERE table_schema = current_schema()
              AND column_name = 'tenant_id'
              AND table_name IN ('customers', 'accounts', 'transactions', 'ledger_entries')
            """
        )
        columns = {table: nullable for table, nullable in cur.fetchall()}
    assert set(columns) == {"customers", "accounts", "transactions", "ledger_entries"}
    assert all(nullable == "NO" for nullable in columns.values())


def test_transaction_idempotency_is_unique_per_tenant():
    import psycopg

    suffix = uuid.uuid4().hex
    tenant_a = f"tenant-a-{suffix}"
    tenant_b = f"tenant-b-{suffix}"
    customer_a, customer_b = str(uuid.uuid4()), str(uuid.uuid4())
    account_a, account_b = str(uuid.uuid4()), str(uuid.uuid4())
    shared_key = f"same-key-{suffix}"

    with psycopg.connect(DB_URL) as conn, conn.cursor() as cur:
        cur.execute(
            "INSERT INTO customers (id, tenant_id, first_name, last_name, email) VALUES (%s, %s, 'A', 'One', %s)",
            (customer_a, tenant_a, f"{customer_a}@example.test"),
        )
        cur.execute(
            "INSERT INTO customers (id, tenant_id, first_name, last_name, email) VALUES (%s, %s, 'B', 'Two', %s)",
            (customer_b, tenant_b, f"{customer_b}@example.test"),
        )
        cur.execute(
            "INSERT INTO accounts (id, tenant_id, customer_id, account_number, type) VALUES (%s, %s, %s, %s, 'checking')",
            (account_a, tenant_a, customer_a, suffix[:10]),
        )
        cur.execute(
            "INSERT INTO accounts (id, tenant_id, customer_id, account_number, type) VALUES (%s, %s, %s, %s, 'checking')",
            (account_b, tenant_b, customer_b, suffix[10:20]),
        )
        for tenant_id, account_id in ((tenant_a, account_a), (tenant_b, account_b)):
            cur.execute(
                """
                INSERT INTO transactions (id, tenant_id, idempotency_key, type, dest_account_id, amount)
                VALUES (%s, %s, %s, 'deposit', %s, 100)
                """,
                (str(uuid.uuid4()), tenant_id, shared_key, account_id),
            )

        with pytest.raises(psycopg.errors.UniqueViolation):
            with conn.transaction():
                cur.execute(
                    """
                    INSERT INTO transactions (id, tenant_id, idempotency_key, type, dest_account_id, amount)
                    VALUES (%s, %s, %s, 'deposit', %s, 100)
                    """,
                    (str(uuid.uuid4()), tenant_a, shared_key, account_a),
                )

        cur.execute(
            "SELECT COUNT(*) FROM transactions WHERE idempotency_key = %s AND tenant_id IN (%s, %s)",
            (shared_key, tenant_a, tenant_b),
        )
        assert cur.fetchone()[0] == 2

def test_customer_email_uniqueness_is_enforced_per_tenant():
    """PostgreSQL enforces tenant-scoped email uniqueness (migration 005)."""
    import psycopg

    suffix = uuid.uuid4().hex
    shared_email = f"shared-{suffix}@example.test"
    tenant_a = f"tenant-a-{suffix}"
    tenant_b = f"tenant-b-{suffix}"

    with psycopg.connect(DB_URL) as conn, conn.cursor() as cur:
        for tenant_id in (tenant_a, tenant_b):
            cur.execute(
                """
                INSERT INTO customers (id, tenant_id, first_name, last_name, email)
                VALUES (%s, %s, 'Test', 'Customer', %s)
                """,
                (str(uuid.uuid4()), tenant_id, shared_email),
            )

        with pytest.raises(psycopg.errors.UniqueViolation):
            with conn.transaction():
                cur.execute(
                    """
                    INSERT INTO customers (id, tenant_id, first_name, last_name, email)
                    VALUES (%s, %s, 'Duplicate', 'Customer', %s)
                    """,
                    (str(uuid.uuid4()), tenant_a, shared_email),
                )

        cur.execute(
            "SELECT COUNT(*) FROM customers WHERE email = %s AND tenant_id IN (%s, %s)",
            (shared_email, tenant_a, tenant_b),
        )
        assert cur.fetchone()[0] == 2


def test_postgres_outbox_dispatcher_commits_delivery_with_tenant_context():
    """Exercise the new worker lifecycle against migrated PostgreSQL tables."""
    from decimal import Decimal

    from sqlalchemy import select

    from veridian.banking.account import Account
    from veridian.banking.customer import Customer
    from veridian.banking.enums import AccountStatus, AccountType
    from veridian.banking.repositories.outbox_repository import OutboxEventModel
    from veridian.banking.repositories.unit_of_work import UnitOfWork
    from veridian.banking.services.outbox_dispatcher import OutboxDispatcher
    from veridian.banking.services.persistent_banking_service import PersistentBankingService

    suffix = uuid.uuid4().hex
    tenant_id = f"outbox-lab-{suffix}"
    customer_id = str(uuid.uuid4())
    source_id = str(uuid.uuid4())
    destination_id = str(uuid.uuid4())
    account_base = str(uuid.uuid4().int % 10**10).zfill(10)

    sqlalchemy_url = DB_URL.replace("postgresql://", "postgresql+psycopg://", 1)
    uow = UnitOfWork(sqlalchemy_url)
    service = PersistentBankingService(uow)
    try:
        service.save_customer(Customer(
            id=customer_id, tenant_id=tenant_id, first_name="Outbox",
            last_name="Lab", email=f"{customer_id}@example.test",
        ))
        service.save_account(Account(
            id=source_id, tenant_id=tenant_id, customer_id=customer_id,
            account_number=account_base, type=AccountType.CHECKING,
            status=AccountStatus.ACTIVE, balance=Decimal("100.00"),
            available_balance=Decimal("100.00"), currency="USD",
        ))
        service.save_account(Account(
            id=destination_id, tenant_id=tenant_id, customer_id=customer_id,
            account_number=str((int(account_base) + 1) % 10**10).zfill(10),
            type=AccountType.SAVINGS, status=AccountStatus.ACTIVE, currency="USD",
        ))
        transaction = service.transfer(
            tenant_id, f"outbox-transfer-{suffix}", source_id,
            destination_id, Decimal("7.25"),
        )

        delivered = []
        dispatcher = OutboxDispatcher(
            uow, {"transfer.completed": delivered.append},
            worker_id=f"pg-worker-{suffix}",
        )
        result = dispatcher.dispatch_batch(tenant_id)

        assert result["claimed"] == 1
        assert result["delivered"] == 1
        assert delivered[0]["tenant_id"] == tenant_id
        assert delivered[0]["aggregate_id"] == transaction.id

        with uow.begin(tenant_id=tenant_id) as active:
            event = active.session.scalar(
                select(OutboxEventModel).where(
                    OutboxEventModel.tenant_id == tenant_id,
                    OutboxEventModel.aggregate_id == transaction.id,
                )
            )
            assert event is not None
            assert event.status == "delivered"
            assert event.delivered_at is not None
            assert event.locked_by is None
    finally:
        uow._engine.dispose()

"""PostgreSQL integration tests for Veridian.

These tests run against a real PostgreSQL instance in CI via the
postgres-integration job in validate.yml. Skipped if VERIDIAN_DB_URL
is not set (local dev without Postgres).
"""

from __future__ import annotations

import os

import psycopg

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
    # Cleanup tables after tests
    try:
        import psycopg

        with psycopg.connect(DB_URL) as conn:
            with conn.cursor() as cur:
                cur.execute("DROP TABLE IF EXISTS audit_events")
                cur.execute("DROP TABLE IF EXISTS decisions")
            conn.commit()
    except Exception:
        pass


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

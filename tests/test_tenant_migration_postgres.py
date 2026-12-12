"""PostgreSQL integration checks for tenant-scoped banking migrations."""
from __future__ import annotations

import os
import uuid

import psycopg
import pytest

DB_URL = os.getenv("VERIDIAN_DB_URL", "")
pytestmark = pytest.mark.skipif(not DB_URL, reason="VERIDIAN_DB_URL not set")


def test_banking_tables_have_non_nullable_tenant_columns_and_audit_actor() -> None:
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
        tenant_columns = {table: nullable for table, nullable in cur.fetchall()}
        assert set(tenant_columns) == {"customers", "accounts", "transactions", "ledger_entries"}
        assert all(nullable == "NO" for nullable in tenant_columns.values())

        cur.execute(
            """
            SELECT is_nullable
            FROM information_schema.columns
            WHERE table_schema = current_schema()
              AND table_name = 'audit_events'
              AND column_name = 'actor_sub'
            """
        )
        actor_sub = cur.fetchone()
        assert actor_sub is not None
        assert actor_sub[0] == "YES"


def test_idempotency_key_is_unique_within_tenant_not_globally() -> None:
    suffix = uuid.uuid4().hex
    tenant_a = f"tenant-a-{suffix}"
    tenant_b = f"tenant-b-{suffix}"
    customer_a = str(uuid.uuid4())
    customer_b = str(uuid.uuid4())
    account_a = str(uuid.uuid4())
    account_b = str(uuid.uuid4())
    transaction_a = str(uuid.uuid4())
    transaction_b = str(uuid.uuid4())
    shared_key = f"same-key-{suffix}"

    with psycopg.connect(DB_URL) as conn:
        with conn.cursor() as cur:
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
            cur.execute(
                """
                INSERT INTO transactions (id, tenant_id, idempotency_key, type, dest_account_id, amount)
                VALUES (%s, %s, %s, 'deposit', %s, 100)
                """,
                (transaction_a, tenant_a, shared_key, account_a),
            )
            cur.execute(
                """
                INSERT INTO transactions (id, tenant_id, idempotency_key, type, dest_account_id, amount)
                VALUES (%s, %s, %s, 'deposit', %s, 100)
                """,
                (transaction_b, tenant_b, shared_key, account_b),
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

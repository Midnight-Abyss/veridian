"""Enforce tenant isolation in PostgreSQL with row-level security.

The application sets transaction-local veridian.tenant_id before accessing
tenant-owned banking tables. Missing context matches no rows and rejects writes.
The runtime database role must not be SUPERUSER or BYPASSRLS.
"""
from alembic import op

revision = "006_banking_tenant_rls"
down_revision = "005_tenant_scoped_customer_email"
branch_labels = None
depends_on = None

_TABLES = ("customers", "accounts", "transactions", "ledger_entries")


def upgrade() -> None:
    for table in _TABLES:
        op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE {table} FORCE ROW LEVEL SECURITY")
        op.execute(
            f"""
            CREATE POLICY veridian_tenant_isolation ON {table}
            USING (
                tenant_id = NULLIF(current_setting('veridian.tenant_id', true), '')
            )
            WITH CHECK (
                tenant_id = NULLIF(current_setting('veridian.tenant_id', true), '')
            )
            """
        )


def downgrade() -> None:
    for table in reversed(_TABLES):
        op.execute(f"DROP POLICY IF EXISTS veridian_tenant_isolation ON {table}")
        op.execute(f"ALTER TABLE {table} NO FORCE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE {table} DISABLE ROW LEVEL SECURITY")

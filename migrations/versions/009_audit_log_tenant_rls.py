"""Assign audit log entries to tenants and enforce database row isolation."""
import sqlalchemy as sa
from alembic import op

revision = "009_audit_log_tenant_rls"
down_revision = "008_audit_hash_v2"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "audit_logs",
        sa.Column("tenant_id", sa.String(length=128), nullable=False, server_default="legacy"),
    )
    op.create_index("ix_audit_logs_tenant_id", "audit_logs", ["tenant_id"])
    op.execute("ALTER TABLE audit_logs ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE audit_logs FORCE ROW LEVEL SECURITY")
    op.execute(
        """
        CREATE POLICY veridian_audit_log_tenant_isolation ON audit_logs
        USING (
            tenant_id = NULLIF(current_setting('veridian.tenant_id', true), '')
        )
        WITH CHECK (
            tenant_id = NULLIF(current_setting('veridian.tenant_id', true), '')
        )
        """
    )


def downgrade() -> None:
    op.execute("DROP POLICY IF EXISTS veridian_audit_log_tenant_isolation ON audit_logs")
    op.execute("ALTER TABLE audit_logs NO FORCE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE audit_logs DISABLE ROW LEVEL SECURITY")
    op.drop_index("ix_audit_logs_tenant_id", table_name="audit_logs")
    op.drop_column("audit_logs", "tenant_id")

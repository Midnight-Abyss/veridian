"""Enforce tenant RLS on decision audit events.

Revision ID: 010_audit_events_tenant_rls
Revises: 009_audit_log_tenant_rls
"""
from alembic import op

revision = "010_audit_events_tenant_rls"
down_revision = "009_audit_log_tenant_rls"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("ALTER TABLE audit_events ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE audit_events FORCE ROW LEVEL SECURITY")
    op.execute(
        """
        CREATE POLICY veridian_tenant_isolation ON audit_events
        USING (
            tenant_id = NULLIF(current_setting('veridian.tenant_id', true), '')
        )
        WITH CHECK (
            tenant_id = NULLIF(current_setting('veridian.tenant_id', true), '')
        )
        """
    )


def downgrade() -> None:
    op.execute("DROP POLICY IF EXISTS veridian_tenant_isolation ON audit_events")
    op.execute("ALTER TABLE audit_events NO FORCE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE audit_events DISABLE ROW LEVEL SECURITY")

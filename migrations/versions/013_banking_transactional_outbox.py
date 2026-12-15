"""Create the tenant-isolated transactional banking outbox."""
import sqlalchemy as sa
from alembic import op

revision = "013_banking_transactional_outbox"
down_revision = "012_tenant_bound_foreign_keys"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "banking_outbox",
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column("tenant_id", sa.String(length=128), nullable=False),
        sa.Column("dedupe_key", sa.String(length=255), nullable=False),
        sa.Column("event_type", sa.String(length=100), nullable=False),
        sa.Column("aggregate_id", sa.String(length=128), nullable=False),
        sa.Column("payload", sa.JSON(), nullable=False),
        sa.Column("status", sa.String(length=16), nullable=False, server_default="pending"),
        sa.Column("attempt_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("available_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("locked_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("locked_by", sa.String(length=128), nullable=True),
        sa.Column("last_error", sa.String(length=1000), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("delivered_at", sa.DateTime(timezone=True), nullable=True),
        sa.UniqueConstraint("tenant_id", "dedupe_key", name="uq_banking_outbox_tenant_dedupe"),
    )
    op.create_index("ix_banking_outbox_tenant_id", "banking_outbox", ["tenant_id"])
    op.create_index(
        "idx_banking_outbox_ready", "banking_outbox",
        ["status", "available_at", "created_at"],
    )
    op.create_index(
        "idx_banking_outbox_tenant_created", "banking_outbox",
        ["tenant_id", "created_at"],
    )
    op.execute("ALTER TABLE banking_outbox ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE banking_outbox FORCE ROW LEVEL SECURITY")
    op.execute(
        """
        CREATE POLICY veridian_banking_outbox_tenant_isolation ON banking_outbox
        USING (
            tenant_id = NULLIF(current_setting('veridian.tenant_id', true), '')
        )
        WITH CHECK (
            tenant_id = NULLIF(current_setting('veridian.tenant_id', true), '')
        )
        """
    )


def downgrade() -> None:
    op.execute("DROP POLICY IF EXISTS veridian_banking_outbox_tenant_isolation ON banking_outbox")
    op.execute("ALTER TABLE banking_outbox NO FORCE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE banking_outbox DISABLE ROW LEVEL SECURITY")
    op.drop_index("idx_banking_outbox_tenant_created", table_name="banking_outbox")
    op.drop_index("idx_banking_outbox_ready", table_name="banking_outbox")
    op.drop_index("ix_banking_outbox_tenant_id", table_name="banking_outbox")
    op.drop_table("banking_outbox")

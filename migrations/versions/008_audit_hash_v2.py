"""Add version marker for canonical, fully bound audit entry hashes."""
import sqlalchemy as sa
from alembic import op

revision = "008_audit_hash_v2"
down_revision = "007_dispute_tenant_rls"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "audit_logs",
        sa.Column("hash_version", sa.SmallInteger(), nullable=False, server_default="1"),
    )


def downgrade() -> None:
    op.drop_column("audit_logs", "hash_version")

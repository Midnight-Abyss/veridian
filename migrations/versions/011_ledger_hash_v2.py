"""Add a version marker for backward-compatible ledger hash verification."""
from alembic import op
import sqlalchemy as sa

revision = "011_ledger_hash_v2"
down_revision = "010_audit_events_tenant_rls"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Existing rows retain the legacy v1 digest contract. New writes explicitly
    # use v2, which commits every material ledger field into the hash.
    op.add_column(
        "ledger_entries",
        sa.Column("hash_version", sa.SmallInteger(), nullable=False, server_default="1"),
    )
    op.create_check_constraint(
        "ck_ledger_entries_hash_version",
        "ledger_entries",
        "hash_version IN (1, 2)",
    )


def downgrade() -> None:
    op.drop_constraint("ck_ledger_entries_hash_version", "ledger_entries", type_="check")
    op.drop_column("ledger_entries", "hash_version")

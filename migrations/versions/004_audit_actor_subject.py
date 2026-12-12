"""Persist the authenticated subject on decision audit events.

The PostgreSQL decision repository already writes actor_sub; this migration
brings the original Alembic schema into alignment with that contract.
"""
from alembic import op
import sqlalchemy as sa

revision = "004_audit_actor_subject"
down_revision = "003_tenant_scoped_banking"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("audit_events", sa.Column("actor_sub", sa.Text(), nullable=True))


def downgrade() -> None:
    op.drop_column("audit_events", "actor_sub")

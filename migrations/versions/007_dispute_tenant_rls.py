"""Apply tenant RLS to disputes through their customer and transaction owners."""
import sqlalchemy as sa\nfrom alembic import op

revision = "007_dispute_tenant_rls"
down_revision = "006_banking_tenant_rls"
branch_labels = None
depends_on = None

_POLICY = """
    EXISTS (
        SELECT 1 FROM customers AS dispute_customer
        WHERE dispute_customer.id = disputes.customer_id
          AND dispute_customer.tenant_id =
              NULLIF(current_setting('veridian.tenant_id', true), '')
    )
    AND EXISTS (
        SELECT 1 FROM transactions AS dispute_transaction
        WHERE dispute_transaction.id = disputes.transaction_id
          AND dispute_transaction.tenant_id =
              NULLIF(current_setting('veridian.tenant_id', true), '')
    )
"""


def upgrade() -> None:
    # DisputeModel existed in the ORM but no prior Alembic revision created
    # the table. Create the durable schema before attaching its tenant policy.
    op.create_table(
        "disputes",
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column("transaction_id", sa.String(length=36), sa.ForeignKey("transactions.id"), nullable=False),
        sa.Column("customer_id", sa.String(length=36), sa.ForeignKey("customers.id"), nullable=False),
        sa.Column("type", sa.String(length=50), nullable=False),
        sa.Column("status", sa.String(length=30), nullable=False, server_default="submitted"),
        sa.Column("amount", sa.Numeric(20, 2), nullable=False),
        sa.Column("currency", sa.String(length=3), nullable=False),
        sa.Column("reason", sa.Text(), nullable=False),
        sa.Column("evidence", sa.JSON(), nullable=True),
        sa.Column("resolution", sa.Text(), nullable=True),
        sa.Column("resolved_at", sa.DateTime(), nullable=True),
        sa.Column("resolved_by", sa.String(length=36), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(), nullable=False, server_default=sa.func.now()),
    )
    op.create_index("idx_dispute_transaction", "disputes", ["transaction_id"])
    op.create_index("idx_dispute_status", "disputes", ["status"])
    op.create_index("idx_dispute_customer", "disputes", ["customer_id"])
    op.execute("ALTER TABLE disputes ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE disputes FORCE ROW LEVEL SECURITY")
    op.execute(
        f"""
        CREATE POLICY veridian_dispute_tenant_isolation ON disputes
        USING ({_POLICY})
        WITH CHECK ({_POLICY})
        """
    )


def downgrade() -> None:
    op.execute("DROP POLICY IF EXISTS veridian_dispute_tenant_isolation ON disputes")
    op.execute("ALTER TABLE disputes NO FORCE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE disputes DISABLE ROW LEVEL SECURITY")
    op.drop_index("idx_dispute_customer", table_name="disputes")
    op.drop_index("idx_dispute_status", table_name="disputes")
    op.drop_index("idx_dispute_transaction", table_name="disputes")
    op.drop_table("disputes")

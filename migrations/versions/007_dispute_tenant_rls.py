"""Apply tenant RLS to disputes through their customer and transaction owners."""
from alembic import op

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

"""Make customer email uniqueness tenant-scoped.

Existing customers are already assigned to the isolated legacy tenant by
revision 003. This migration allows the same email in different tenants while
preserving uniqueness inside each tenant.
"""
from alembic import op

revision = "005_tenant_scoped_customer_email"
down_revision = "004_audit_actor_subject"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.drop_constraint("customers_email_key", "customers", type_="unique")
    op.create_unique_constraint(
        "uq_customers_tenant_email",
        "customers",
        ["tenant_id", "email"],
    )


def downgrade() -> None:
    # A downgrade can fail if different tenants now contain the same email.
    op.drop_constraint("uq_customers_tenant_email", "customers", type_="unique")
    op.create_unique_constraint("customers_email_key", "customers", ["email"])

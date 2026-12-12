"""Add tenant ownership to banking records and scope idempotency keys.

Existing records are assigned to the isolated 'legacy' tenant. New records
must carry an explicit tenant_id from their authenticated customer context.
"""
from alembic import op
import sqlalchemy as sa

revision = "003_tenant_scoped_banking"
down_revision = "002_banking_schema"
branch_labels = None
depends_on = None


def upgrade() -> None:
    for table in ("customers", "accounts", "transactions", "ledger_entries"):
        op.add_column(
            table,
            sa.Column("tenant_id", sa.String(length=128), nullable=True),
        )
        op.execute(sa.text(f"UPDATE {table} SET tenant_id = 'legacy' WHERE tenant_id IS NULL"))
        op.alter_column(table, "tenant_id", nullable=False)

    op.create_index("ix_customers_tenant_id", "customers", ["tenant_id"])
    op.create_index("idx_accounts_tenant_customer", "accounts", ["tenant_id", "customer_id"])
    op.create_index("ix_accounts_tenant_id", "accounts", ["tenant_id"])
    op.create_index("idx_transactions_tenant_created", "transactions", ["tenant_id", "created_at"])
    op.create_index("ix_transactions_tenant_id", "transactions", ["tenant_id"])
    op.create_index("idx_ledger_tenant_account", "ledger_entries", ["tenant_id", "account_id"])
    op.create_index("ix_ledger_entries_tenant_id", "ledger_entries", ["tenant_id"])

    # The previous global key uniqueness incorrectly coupled unrelated tenants.
    op.drop_constraint("transactions_idempotency_key_key", "transactions", type_="unique")
    op.create_index(
        "idx_transactions_tenant_idempotency",
        "transactions",
        ["tenant_id", "idempotency_key"],
        unique=True,
    )


def downgrade() -> None:
    op.drop_index("idx_transactions_tenant_idempotency", table_name="transactions")
    op.create_unique_constraint(
        "transactions_idempotency_key_key",
        "transactions",
        ["idempotency_key"],
    )
    op.drop_index("ix_ledger_entries_tenant_id", table_name="ledger_entries")
    op.drop_index("idx_ledger_tenant_account", table_name="ledger_entries")
    op.drop_index("ix_transactions_tenant_id", table_name="transactions")
    op.drop_index("idx_transactions_tenant_created", table_name="transactions")
    op.drop_index("ix_accounts_tenant_id", table_name="accounts")
    op.drop_index("idx_accounts_tenant_customer", table_name="accounts")
    op.drop_index("ix_customers_tenant_id", table_name="customers")

    for table in ("ledger_entries", "transactions", "accounts", "customers"):
        op.drop_column(table, "tenant_id")

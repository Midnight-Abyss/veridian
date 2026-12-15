"""Bind tenant-owned foreign-key relationships to the same tenant."""
from alembic import op

revision = "012_tenant_bound_foreign_keys"
down_revision = "011_ledger_hash_v2"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Composite candidate keys let PostgreSQL enforce tenant identity as part
    # of each relationship, including writes that bypass repository methods.
    op.create_unique_constraint("uq_customers_tenant_id", "customers", ["tenant_id", "id"])
    op.create_unique_constraint("uq_accounts_tenant_id", "accounts", ["tenant_id", "id"])
    op.create_unique_constraint("uq_transactions_tenant_id", "transactions", ["tenant_id", "id"])

    op.drop_constraint("accounts_customer_id_fkey", "accounts", type_="foreignkey")
    op.create_foreign_key(
        "fk_accounts_tenant_customer",
        "accounts",
        "customers",
        ["tenant_id", "customer_id"],
        ["tenant_id", "id"],
    )

    op.drop_constraint("transactions_source_account_id_fkey", "transactions", type_="foreignkey")
    op.create_foreign_key(
        "fk_transactions_tenant_source_account",
        "transactions",
        "accounts",
        ["tenant_id", "source_account_id"],
        ["tenant_id", "id"],
    )
    op.drop_constraint("transactions_dest_account_id_fkey", "transactions", type_="foreignkey")
    op.create_foreign_key(
        "fk_transactions_tenant_dest_account",
        "transactions",
        "accounts",
        ["tenant_id", "dest_account_id"],
        ["tenant_id", "id"],
    )
    op.drop_constraint("transactions_reversal_transaction_id_fkey", "transactions", type_="foreignkey")
    op.create_foreign_key(
        "fk_transactions_tenant_reversal",
        "transactions",
        "transactions",
        ["tenant_id", "reversal_transaction_id"],
        ["tenant_id", "id"],
    )

    op.drop_constraint("ledger_entries_transaction_id_fkey", "ledger_entries", type_="foreignkey")
    op.create_foreign_key(
        "fk_ledger_entries_tenant_transaction",
        "ledger_entries",
        "transactions",
        ["tenant_id", "transaction_id"],
        ["tenant_id", "id"],
    )
    op.drop_constraint("ledger_entries_account_id_fkey", "ledger_entries", type_="foreignkey")
    op.create_foreign_key(
        "fk_ledger_entries_tenant_account",
        "ledger_entries",
        "accounts",
        ["tenant_id", "account_id"],
        ["tenant_id", "id"],
    )


def downgrade() -> None:
    op.drop_constraint("fk_ledger_entries_tenant_account", "ledger_entries", type_="foreignkey")
    op.create_foreign_key(
        "ledger_entries_account_id_fkey",
        "ledger_entries",
        "accounts",
        ["account_id"],
        ["id"],
    )
    op.drop_constraint("fk_ledger_entries_tenant_transaction", "ledger_entries", type_="foreignkey")
    op.create_foreign_key(
        "ledger_entries_transaction_id_fkey",
        "ledger_entries",
        "transactions",
        ["transaction_id"],
        ["id"],
    )

    op.drop_constraint("fk_transactions_tenant_reversal", "transactions", type_="foreignkey")
    op.create_foreign_key(
        "transactions_reversal_transaction_id_fkey",
        "transactions",
        "transactions",
        ["reversal_transaction_id"],
        ["id"],
    )
    op.drop_constraint("fk_transactions_tenant_dest_account", "transactions", type_="foreignkey")
    op.create_foreign_key(
        "transactions_dest_account_id_fkey",
        "transactions",
        "accounts",
        ["dest_account_id"],
        ["id"],
    )
    op.drop_constraint("fk_transactions_tenant_source_account", "transactions", type_="foreignkey")
    op.create_foreign_key(
        "transactions_source_account_id_fkey",
        "transactions",
        "accounts",
        ["source_account_id"],
        ["id"],
    )

    op.drop_constraint("fk_accounts_tenant_customer", "accounts", type_="foreignkey")
    op.create_foreign_key(
        "accounts_customer_id_fkey",
        "accounts",
        "customers",
        ["customer_id"],
        ["id"],
    )

    op.drop_constraint("uq_transactions_tenant_id", "transactions", type_="unique")
    op.drop_constraint("uq_accounts_tenant_id", "accounts", type_="unique")
    op.drop_constraint("uq_customers_tenant_id", "customers", type_="unique")

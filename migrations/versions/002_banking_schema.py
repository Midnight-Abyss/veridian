"""Initial banking schema migration."""

import sqlalchemy as sa
from alembic import op

revision = "002_banking_schema"
down_revision = "001_initial_schema"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "customers",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("external_id", sa.String(255), nullable=True),
        sa.Column("first_name", sa.String(100), nullable=False),
        sa.Column("last_name", sa.String(100), nullable=False),
        sa.Column("email", sa.String(255), nullable=False, unique=True),
        sa.Column("phone", sa.String(20), nullable=True),
        sa.Column("date_of_birth", sa.String(10), nullable=True),
        sa.Column("nationality", sa.String(100), nullable=True),
        sa.Column("address", sa.JSON, nullable=True),
        sa.Column("kyc_status", sa.String(50), nullable=False, server_default="not_started"),
        sa.Column("kyc_verified_at", sa.DateTime, nullable=True),
        sa.Column("kyc_expires_at", sa.DateTime, nullable=True),
        sa.Column("risk_rating", sa.String(20), nullable=False, server_default="low"),
        sa.Column("risk_score", sa.Float, nullable=False, server_default="0.0"),
        sa.Column("sanctions_screened", sa.Boolean, nullable=False, server_default="false"),
        sa.Column("sanctions_last_check", sa.DateTime, nullable=True),
        sa.Column("sanctions_match", sa.Boolean, nullable=False, server_default="false"),
        sa.Column("pep_status", sa.Boolean, nullable=False, server_default="false"),
        sa.Column("metadata", sa.JSON, nullable=True),
        sa.Column("created_at", sa.DateTime, nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime, nullable=False, server_default=sa.func.now()),
    )

    op.create_table(
        "accounts",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("customer_id", sa.String(36), sa.ForeignKey("customers.id"), nullable=False),
        sa.Column("account_number", sa.String(10), nullable=False, unique=True),
        sa.Column("type", sa.String(50), nullable=False),
        sa.Column("status", sa.String(20), nullable=False, server_default="pending_kyc"),
        sa.Column("balance", sa.Numeric(20, 2), nullable=False, server_default="0.00"),
        sa.Column("available_balance", sa.Numeric(20, 2), nullable=False, server_default="0.00"),
        sa.Column("currency", sa.String(3), nullable=False, server_default="USD"),
        sa.Column("overdraft_limit", sa.Numeric(20, 2), nullable=False, server_default="0.00"),
        sa.Column("daily_withdrawal_limit", sa.Numeric(20, 2), nullable=False, server_default="10000.00"),
        sa.Column("daily_withdrawn", sa.Numeric(20, 2), nullable=False, server_default="0.00"),
        sa.Column("monthly_withdrawn", sa.Numeric(20, 2), nullable=False, server_default="0.00"),
        sa.Column("interest_rate", sa.Numeric(5, 4), nullable=False, server_default="0.0000"),
        sa.Column("created_at", sa.DateTime, nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime, nullable=False, server_default=sa.func.now()),
        sa.Column("frozen_at", sa.DateTime, nullable=True),
        sa.Column("closed_at", sa.DateTime, nullable=True),
        sa.Column("last_activity_at", sa.DateTime, nullable=True),
    )

    op.create_table(
        "transactions",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("idempotency_key", sa.String(255), nullable=False, unique=True),
        sa.Column("type", sa.String(50), nullable=False),
        sa.Column("status", sa.String(30), nullable=False, server_default="pending"),
        sa.Column("source_account_id", sa.String(36), sa.ForeignKey("accounts.id"), nullable=True),
        sa.Column("dest_account_id", sa.String(36), sa.ForeignKey("accounts.id"), nullable=True),
        sa.Column("amount", sa.Numeric(20, 2), nullable=False),
        sa.Column("currency", sa.String(3), nullable=False, server_default="USD"),
        sa.Column("description", sa.String(500), nullable=True),
        sa.Column("metadata", sa.JSON, nullable=True),
        sa.Column("fraud_score", sa.Float, nullable=True),
        sa.Column("fraud_decision", sa.String(50), nullable=True),
        sa.Column("fraud_reason", sa.String(500), nullable=True),
        sa.Column("reference_number", sa.String(50), nullable=True),
        sa.Column("fee_amount", sa.Numeric(20, 2), nullable=False, server_default="0.00"),
        sa.Column("exchange_rate", sa.Numeric(10, 6), nullable=True),
        sa.Column("originating_ip", sa.String(45), nullable=True),
        sa.Column("user_agent", sa.String(500), nullable=True),
        sa.Column("created_at", sa.DateTime, nullable=False, server_default=sa.func.now()),
        sa.Column("processed_at", sa.DateTime, nullable=True),
        sa.Column("completed_at", sa.DateTime, nullable=True),
        sa.Column("failed_at", sa.DateTime, nullable=True),
        sa.Column("reversed_at", sa.DateTime, nullable=True),
        sa.Column("reversal_transaction_id", sa.String(36), sa.ForeignKey("transactions.id"), nullable=True),
    )

    op.create_table(
        "ledger_entries",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("transaction_id", sa.String(36), sa.ForeignKey("transactions.id"), nullable=False),
        sa.Column("account_id", sa.String(36), sa.ForeignKey("accounts.id"), nullable=False),
        sa.Column("entry_type", sa.String(10), nullable=False),
        sa.Column("amount", sa.Numeric(20, 2), nullable=False),
        sa.Column("currency", sa.String(3), nullable=False),
        sa.Column("balance_before", sa.Numeric(20, 2), nullable=False),
        sa.Column("balance_after", sa.Numeric(20, 2), nullable=False),
        sa.Column("timestamp", sa.DateTime, nullable=False, server_default=sa.func.now()),
        sa.Column("hash", sa.String(64), nullable=False),
        sa.Column("previous_hash", sa.String(64), nullable=False),
        sa.Column("description", sa.String(500), nullable=True),
        sa.Column("metadata", sa.JSON, nullable=True),
    )

    op.create_table(
        "compliance_alerts",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("alert_type", sa.String(100), nullable=False),
        sa.Column("severity", sa.String(20), nullable=False),
        sa.Column("description", sa.String(1000), nullable=False),
        sa.Column("entity_id", sa.String(36), nullable=False),
        sa.Column("entity_type", sa.String(50), nullable=False),
        sa.Column("metadata", sa.JSON, nullable=True),
        sa.Column("status", sa.String(20), nullable=False, server_default="open"),
        sa.Column("created_at", sa.DateTime, nullable=False, server_default=sa.func.now()),
    )

    op.create_index("idx_accounts_customer", "accounts", ["customer_id"])
    op.create_index("idx_accounts_status", "accounts", ["status"])
    op.create_index("idx_transactions_source", "transactions", ["source_account_id"])
    op.create_index("idx_transactions_dest", "transactions", ["dest_account_id"])
    op.create_index("idx_transactions_status", "transactions", ["status"])
    op.create_index("idx_transactions_created", "transactions", ["created_at"])
    op.create_index("idx_ledger_account", "ledger_entries", ["account_id"])
    op.create_index("idx_ledger_transaction", "ledger_entries", ["transaction_id"])
    op.create_index("idx_compliance_entity", "compliance_alerts", ["entity_id"])
    op.create_index("idx_compliance_status", "compliance_alerts", ["status"])


def downgrade() -> None:
    op.drop_index("idx_compliance_status")
    op.drop_index("idx_compliance_entity")
    op.drop_index("idx_ledger_transaction")
    op.drop_index("idx_ledger_account")
    op.drop_index("idx_transactions_created")
    op.drop_index("idx_transactions_status")
    op.drop_index("idx_transactions_dest")
    op.drop_index("idx_transactions_source")
    op.drop_index("idx_accounts_status")
    op.drop_index("idx_accounts_customer")

    op.drop_table("compliance_alerts")
    op.drop_table("ledger_entries")
    op.drop_table("transactions")
    op.drop_table("accounts")
    op.drop_table("customers")

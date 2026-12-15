"""SQLAlchemy models for banking system."""

from __future__ import annotations

from datetime import datetime, timezone
from decimal import Decimal
from typing import Any

from sqlalchemy import (
    JSON,
    and_,
    Boolean,
    DateTime,
    Float,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    Numeric,
    SmallInteger,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, foreign, mapped_column, relationship


class Base(DeclarativeBase):
    pass


class CustomerModel(Base):
    __tablename__ = "customers"
    __table_args__ = (
        UniqueConstraint("tenant_id", "email", name="uq_customers_tenant_email"),
        UniqueConstraint("tenant_id", "id", name="uq_customers_tenant_id"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    tenant_id: Mapped[str] = mapped_column(String(128), nullable=False, default="legacy", index=True)
    external_id: Mapped[str | None] = mapped_column(String(255), nullable=True, index=True)
    first_name: Mapped[str] = mapped_column(String(100), nullable=False)
    last_name: Mapped[str] = mapped_column(String(100), nullable=False)
    email: Mapped[str] = mapped_column(String(255), nullable=False)
    phone: Mapped[str | None] = mapped_column(String(20), nullable=True)
    date_of_birth: Mapped[str | None] = mapped_column(String(10), nullable=True)
    nationality: Mapped[str | None] = mapped_column(String(100), nullable=True)
    address: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)
    kyc_status: Mapped[str] = mapped_column(String(50), nullable=False, default="not_started")
    kyc_verified_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    kyc_expires_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    risk_rating: Mapped[str] = mapped_column(String(20), nullable=False, default="low")
    risk_score: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    sanctions_screened: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    sanctions_last_check: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    sanctions_match: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    pep_status: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    extra_metadata: Mapped[dict[str, Any] | None] = mapped_column("metadata", JSON, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, default=lambda: datetime.now(timezone.utc)
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime,
        nullable=False,
        default=lambda: datetime.now(timezone.utc),
        onupdate=lambda: datetime.now(timezone.utc),
    )

    accounts: Mapped[list[AccountModel]] = relationship("AccountModel", back_populates="customer")


class AccountModel(Base):
    __tablename__ = "accounts"
    __table_args__ = (
        Index("idx_accounts_tenant_customer", "tenant_id", "customer_id"),
        UniqueConstraint("tenant_id", "id", name="uq_accounts_tenant_id"),
        ForeignKeyConstraint(
            ["tenant_id", "customer_id"], ["customers.tenant_id", "customers.id"],
            name="fk_accounts_tenant_customer",
        ),
        Index("idx_accounts_customer", "customer_id"),
        Index("idx_accounts_status", "status"),
        Index("idx_accounts_number", "account_number"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    tenant_id: Mapped[str] = mapped_column(String(128), nullable=False, default="legacy", index=True)
    customer_id: Mapped[str] = mapped_column(String(36), nullable=False)
    account_number: Mapped[str] = mapped_column(String(10), nullable=False, unique=True)
    type: Mapped[str] = mapped_column(String(50), nullable=False)
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="pending_kyc")
    balance: Mapped[Decimal] = mapped_column(Numeric(20, 2), nullable=False, default=Decimal("0.00"))
    available_balance: Mapped[Decimal] = mapped_column(Numeric(20, 2), nullable=False, default=Decimal("0.00"))
    currency: Mapped[str] = mapped_column(String(3), nullable=False, default="USD")
    overdraft_limit: Mapped[Decimal] = mapped_column(Numeric(20, 2), nullable=False, default=Decimal("0.00"))
    daily_withdrawal_limit: Mapped[Decimal] = mapped_column(Numeric(20, 2), nullable=False, default=Decimal("10000.00"))
    daily_withdrawn: Mapped[Decimal] = mapped_column(Numeric(20, 2), nullable=False, default=Decimal("0.00"))
    monthly_withdrawn: Mapped[Decimal] = mapped_column(Numeric(20, 2), nullable=False, default=Decimal("0.00"))
    interest_rate: Mapped[Decimal] = mapped_column(Numeric(5, 4), nullable=False, default=Decimal("0.0000"))
    created_at: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, default=lambda: datetime.now(timezone.utc)
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime,
        nullable=False,
        default=lambda: datetime.now(timezone.utc),
        onupdate=lambda: datetime.now(timezone.utc),
    )
    frozen_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    closed_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    last_activity_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)

    customer: Mapped[CustomerModel] = relationship("CustomerModel", back_populates="accounts")
    source_transactions: Mapped[list[TransactionModel]] = relationship(
        "TransactionModel", foreign_keys="TransactionModel.source_account_id", back_populates="source_account"
    )
    dest_transactions: Mapped[list[TransactionModel]] = relationship(
        "TransactionModel", foreign_keys="TransactionModel.dest_account_id", back_populates="dest_account"
    )
    ledger_entries: Mapped[list[LedgerEntryModel]] = relationship(
        "LedgerEntryModel",
        primaryjoin=lambda: and_(
            AccountModel.tenant_id == LedgerEntryModel.tenant_id,
            AccountModel.id == foreign(LedgerEntryModel.account_id),
        ),
        back_populates="account",
    )


class TransactionModel(Base):
    __tablename__ = "transactions"
    __table_args__ = (
        Index("idx_transactions_tenant_created", "tenant_id", "created_at"),
        UniqueConstraint("tenant_id", "id", name="uq_transactions_tenant_id"),
        ForeignKeyConstraint(
            ["tenant_id", "source_account_id"], ["accounts.tenant_id", "accounts.id"],
            name="fk_transactions_tenant_source_account",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "dest_account_id"], ["accounts.tenant_id", "accounts.id"],
            name="fk_transactions_tenant_dest_account",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "reversal_transaction_id"], ["transactions.tenant_id", "transactions.id"],
            name="fk_transactions_tenant_reversal",
        ),
        Index("idx_transactions_source", "source_account_id"),
        Index("idx_transactions_dest", "dest_account_id"),
        Index("idx_transactions_status", "status"),
        Index("idx_transactions_created", "created_at"),
        Index("idx_transactions_tenant_idempotency", "tenant_id", "idempotency_key", unique=True),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    tenant_id: Mapped[str] = mapped_column(String(128), nullable=False, default="legacy", index=True)
    idempotency_key: Mapped[str] = mapped_column(String(255), nullable=False)
    type: Mapped[str] = mapped_column(String(50), nullable=False)
    status: Mapped[str] = mapped_column(String(30), nullable=False, default="pending")
    source_account_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    dest_account_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    amount: Mapped[Decimal] = mapped_column(Numeric(20, 2), nullable=False)
    currency: Mapped[str] = mapped_column(String(3), nullable=False, default="USD")
    description: Mapped[str | None] = mapped_column(String(500), nullable=True)
    extra_metadata: Mapped[dict[str, Any] | None] = mapped_column("metadata", JSON, nullable=True)
    fraud_score: Mapped[float | None] = mapped_column(Float, nullable=True)
    fraud_decision: Mapped[str | None] = mapped_column(String(50), nullable=True)
    fraud_reason: Mapped[str | None] = mapped_column(String(500), nullable=True)
    reference_number: Mapped[str | None] = mapped_column(String(50), nullable=True)
    fee_amount: Mapped[Decimal] = mapped_column(Numeric(20, 2), nullable=False, default=Decimal("0.00"))
    exchange_rate: Mapped[Decimal | None] = mapped_column(Numeric(10, 6), nullable=True)
    originating_ip: Mapped[str | None] = mapped_column(String(45), nullable=True)
    user_agent: Mapped[str | None] = mapped_column(String(500), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, default=lambda: datetime.now(timezone.utc)
    )
    processed_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    failed_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    reversed_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    reversal_transaction_id: Mapped[str | None] = mapped_column(String(36), nullable=True)

    source_account: Mapped[AccountModel | None] = relationship(
        "AccountModel", foreign_keys=[source_account_id], back_populates="source_transactions"
    )
    dest_account: Mapped[AccountModel | None] = relationship(
        "AccountModel", foreign_keys=[dest_account_id], back_populates="dest_transactions"
    )
    ledger_entries: Mapped[list[LedgerEntryModel]] = relationship(
        "LedgerEntryModel",
        primaryjoin=lambda: and_(
            TransactionModel.tenant_id == LedgerEntryModel.tenant_id,
            TransactionModel.id == foreign(LedgerEntryModel.transaction_id),
        ),
        back_populates="transaction",
    )
    reversal_transaction: Mapped[TransactionModel | None] = relationship(
        "TransactionModel",
        remote_side="[TransactionModel.tenant_id, TransactionModel.id]",
        foreign_keys="[TransactionModel.tenant_id, TransactionModel.reversal_transaction_id]",
    )


class LedgerEntryModel(Base):
    __tablename__ = "ledger_entries"
    __table_args__ = (
        Index("idx_ledger_tenant_account", "tenant_id", "account_id"),
        ForeignKeyConstraint(
            ["tenant_id", "transaction_id"], ["transactions.tenant_id", "transactions.id"],
            name="fk_ledger_entries_tenant_transaction",
        ),
        ForeignKeyConstraint(
            ["tenant_id", "account_id"], ["accounts.tenant_id", "accounts.id"],
            name="fk_ledger_entries_tenant_account",
        ),
        Index("idx_ledger_account", "account_id"),
        Index("idx_ledger_transaction", "transaction_id"),
        Index("idx_ledger_timestamp", "timestamp"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    tenant_id: Mapped[str] = mapped_column(String(128), nullable=False, default="legacy", index=True)
    transaction_id: Mapped[str] = mapped_column(String(36), nullable=False)
    account_id: Mapped[str] = mapped_column(String(36), nullable=False)
    entry_type: Mapped[str] = mapped_column(String(10), nullable=False)
    amount: Mapped[Decimal] = mapped_column(Numeric(20, 2), nullable=False)
    currency: Mapped[str] = mapped_column(String(3), nullable=False)
    balance_before: Mapped[Decimal] = mapped_column(Numeric(20, 2), nullable=False)
    balance_after: Mapped[Decimal] = mapped_column(Numeric(20, 2), nullable=False)
    timestamp: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, default=lambda: datetime.now(timezone.utc)
    )
    hash: Mapped[str] = mapped_column(String(64), nullable=False)
    previous_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    hash_version: Mapped[int] = mapped_column(SmallInteger, nullable=False, default=1, server_default="1")
    description: Mapped[str | None] = mapped_column(String(500), nullable=True)
    extra_metadata: Mapped[dict[str, Any] | None] = mapped_column("metadata", JSON, nullable=True)

    transaction: Mapped[TransactionModel] = relationship(
        "TransactionModel",
        primaryjoin=lambda: and_(
            LedgerEntryModel.tenant_id == TransactionModel.tenant_id,
            foreign(LedgerEntryModel.transaction_id) == TransactionModel.id,
        ),
        back_populates="ledger_entries",
    )
    account: Mapped[AccountModel] = relationship(
        "AccountModel",
        primaryjoin=lambda: and_(
            LedgerEntryModel.tenant_id == AccountModel.tenant_id,
            foreign(LedgerEntryModel.account_id) == AccountModel.id,
        ),
        back_populates="ledger_entries",
    )


class ComplianceAlertModel(Base):
    __tablename__ = "compliance_alerts"
    __table_args__ = (
        Index("idx_compliance_entity", "entity_id"),
        Index("idx_compliance_status", "status"),
        Index("idx_compliance_severity", "severity"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    alert_type: Mapped[str] = mapped_column(String(100), nullable=False)
    severity: Mapped[str] = mapped_column(String(20), nullable=False)
    description: Mapped[str] = mapped_column(String(1000), nullable=False)
    entity_id: Mapped[str] = mapped_column(String(36), nullable=False)
    entity_type: Mapped[str] = mapped_column(String(50), nullable=False)
    extra_metadata: Mapped[dict[str, Any] | None] = mapped_column("metadata", JSON, nullable=True)
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="open")
    created_at: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, default=lambda: datetime.now(timezone.utc)
    )


class AuditLogModel(Base):
    __tablename__ = "audit_logs"
    __table_args__ = (
        Index("idx_audit_entity", "entity_type", "entity_id"),
        Index("idx_audit_action", "action"),
        Index("idx_audit_timestamp", "timestamp"),
        Index("idx_audit_user", "user_id"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    tenant_id: Mapped[str] = mapped_column(String(128), nullable=False, default="legacy", index=True)
    entity_type: Mapped[str] = mapped_column(String(50), nullable=False)
    entity_id: Mapped[str] = mapped_column(String(36), nullable=False)
    action: Mapped[str] = mapped_column(String(100), nullable=False)
    user_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    previous_state: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)
    new_state: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)
    ip_address: Mapped[str | None] = mapped_column(String(45), nullable=True)
    user_agent: Mapped[str | None] = mapped_column(String(500), nullable=True)
    timestamp: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, default=lambda: datetime.now(timezone.utc)
    )
    hash: Mapped[str] = mapped_column(String(64), nullable=False)
    previous_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    hash_version: Mapped[int] = mapped_column(SmallInteger, nullable=False, default=1)


class DisputeModel(Base):
    __tablename__ = "disputes"
    __table_args__ = (
        Index("idx_dispute_transaction", "transaction_id"),
        Index("idx_dispute_status", "status"),
        Index("idx_dispute_customer", "customer_id"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    transaction_id: Mapped[str] = mapped_column(String(36), ForeignKey("transactions.id"), nullable=False)
    customer_id: Mapped[str] = mapped_column(String(36), ForeignKey("customers.id"), nullable=False)
    type: Mapped[str] = mapped_column(String(50), nullable=False)
    status: Mapped[str] = mapped_column(String(30), nullable=False, default="submitted")
    amount: Mapped[Decimal] = mapped_column(Numeric(20, 2), nullable=False)
    currency: Mapped[str] = mapped_column(String(3), nullable=False)
    reason: Mapped[str] = mapped_column(Text, nullable=False)
    evidence: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)
    resolution: Mapped[str | None] = mapped_column(Text, nullable=True)
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    resolved_by: Mapped[str | None] = mapped_column(String(36), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, default=lambda: datetime.now(timezone.utc)
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime,
        nullable=False,
        default=lambda: datetime.now(timezone.utc),
        onupdate=lambda: datetime.now(timezone.utc),
    )

    transaction: Mapped[TransactionModel] = relationship("TransactionModel")
    customer: Mapped[CustomerModel] = relationship("CustomerModel")

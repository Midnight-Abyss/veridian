"""SQLAlchemy models for banking system."""

from __future__ import annotations

from datetime import datetime, timezone
from decimal import Decimal

from sqlalchemy import (
    JSON,
    Boolean,
    Column,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Numeric,
    String,
    Text,
)
from sqlalchemy.orm import declarative_base, relationship

Base = declarative_base()


class CustomerModel(Base):  # type: ignore[misc,valid-type]
    __tablename__ = "customers"

    id = Column(String(36), primary_key=True)
    external_id = Column(String(255), nullable=True, index=True)
    first_name = Column(String(100), nullable=False)
    last_name = Column(String(100), nullable=False)
    email = Column(String(255), nullable=False, unique=True, index=True)
    phone = Column(String(20), nullable=True)
    date_of_birth = Column(String(10), nullable=True)
    nationality = Column(String(100), nullable=True)
    address = Column(JSON, nullable=True)
    kyc_status = Column(String(50), nullable=False, default="not_started")
    kyc_verified_at = Column(DateTime, nullable=True)
    kyc_expires_at = Column(DateTime, nullable=True)
    risk_rating = Column(String(20), nullable=False, default="low")
    risk_score = Column(Float, nullable=False, default=0.0)
    sanctions_screened = Column(Boolean, nullable=False, default=False)
    sanctions_last_check = Column(DateTime, nullable=True)
    sanctions_match = Column(Boolean, nullable=False, default=False)
    pep_status = Column(Boolean, nullable=False, default=False)
    metadata = Column(JSON, nullable=True)
    created_at = Column(DateTime, nullable=False, default=lambda: datetime.now(timezone.utc))
    updated_at = Column(DateTime, nullable=False, default=lambda: datetime.now(timezone.utc), onupdate=lambda: datetime.now(timezone.utc))

    accounts = relationship("AccountModel", back_populates="customer")


class AccountModel(Base):  # type: ignore[misc,valid-type]
    __tablename__ = "accounts"
    __table_args__ = (
        Index("idx_accounts_customer", "customer_id"),
        Index("idx_accounts_status", "status"),
        Index("idx_accounts_number", "account_number"),
    )

    id = Column(String(36), primary_key=True)
    customer_id = Column(String(36), ForeignKey("customers.id"), nullable=False)
    account_number = Column(String(10), nullable=False, unique=True)
    type = Column(String(50), nullable=False)
    status = Column(String(20), nullable=False, default="pending_kyc")
    balance = Column(Numeric(20, 2), nullable=False, default=Decimal("0.00"))
    available_balance = Column(Numeric(20, 2), nullable=False, default=Decimal("0.00"))
    currency = Column(String(3), nullable=False, default="USD")
    overdraft_limit = Column(Numeric(20, 2), nullable=False, default=Decimal("0.00"))
    daily_withdrawal_limit = Column(Numeric(20, 2), nullable=False, default=Decimal("10000.00"))
    daily_withdrawn = Column(Numeric(20, 2), nullable=False, default=Decimal("0.00"))
    monthly_withdrawn = Column(Numeric(20, 2), nullable=False, default=Decimal("0.00"))
    interest_rate = Column(Numeric(5, 4), nullable=False, default=Decimal("0.0000"))
    created_at = Column(DateTime, nullable=False, default=lambda: datetime.now(timezone.utc))
    updated_at = Column(DateTime, nullable=False, default=lambda: datetime.now(timezone.utc), onupdate=lambda: datetime.now(timezone.utc))
    frozen_at = Column(DateTime, nullable=True)
    closed_at = Column(DateTime, nullable=True)
    last_activity_at = Column(DateTime, nullable=True)

    customer = relationship("CustomerModel", back_populates="accounts")
    source_transactions = relationship(
        "TransactionModel", foreign_keys="TransactionModel.source_account_id", back_populates="source_account"
    )
    dest_transactions = relationship("TransactionModel", foreign_keys="TransactionModel.dest_account_id", back_populates="dest_account")
    ledger_entries = relationship("LedgerEntryModel", back_populates="account")


class TransactionModel(Base):  # type: ignore[misc,valid-type]
    __tablename__ = "transactions"
    __table_args__ = (
        Index("idx_transactions_source", "source_account_id"),
        Index("idx_transactions_dest", "dest_account_id"),
        Index("idx_transactions_status", "status"),
        Index("idx_transactions_created", "created_at"),
        Index("idx_transactions_idempotency", "idempotency_key", unique=True),
    )

    id = Column(String(36), primary_key=True)
    idempotency_key = Column(String(255), nullable=False, unique=True)
    type = Column(String(50), nullable=False)
    status = Column(String(30), nullable=False, default="pending")
    source_account_id = Column(String(36), ForeignKey("accounts.id"), nullable=True)
    dest_account_id = Column(String(36), ForeignKey("accounts.id"), nullable=True)
    amount = Column(Numeric(20, 2), nullable=False)
    currency = Column(String(3), nullable=False, default="USD")
    description = Column(String(500), nullable=True)
    metadata = Column(JSON, nullable=True)
    fraud_score = Column(Float, nullable=True)
    fraud_decision = Column(String(50), nullable=True)
    fraud_reason = Column(String(500), nullable=True)
    reference_number = Column(String(50), nullable=True)
    fee_amount = Column(Numeric(20, 2), nullable=False, default=Decimal("0.00"))
    exchange_rate = Column(Numeric(10, 6), nullable=True)
    originating_ip = Column(String(45), nullable=True)
    user_agent = Column(String(500), nullable=True)
    created_at = Column(DateTime, nullable=False, default=lambda: datetime.now(timezone.utc))
    processed_at = Column(DateTime, nullable=True)
    completed_at = Column(DateTime, nullable=True)
    failed_at = Column(DateTime, nullable=True)
    reversed_at = Column(DateTime, nullable=True)
    reversal_transaction_id = Column(String(36), ForeignKey("transactions.id"), nullable=True)

    source_account = relationship("AccountModel", foreign_keys=[source_account_id], back_populates="source_transactions")
    dest_account = relationship("AccountModel", foreign_keys=[dest_account_id], back_populates="dest_transactions")
    ledger_entries = relationship("LedgerEntryModel", back_populates="transaction")
    reversal_transaction = relationship("TransactionModel", remote_side=[id])


class LedgerEntryModel(Base):  # type: ignore[misc,valid-type]
    __tablename__ = "ledger_entries"
    __table_args__ = (
        Index("idx_ledger_account", "account_id"),
        Index("idx_ledger_transaction", "transaction_id"),
        Index("idx_ledger_timestamp", "timestamp"),
    )

    id = Column(String(36), primary_key=True)
    transaction_id = Column(String(36), ForeignKey("transactions.id"), nullable=False)
    account_id = Column(String(36), ForeignKey("accounts.id"), nullable=False)
    entry_type = Column(String(10), nullable=False)
    amount = Column(Numeric(20, 2), nullable=False)
    currency = Column(String(3), nullable=False)
    balance_before = Column(Numeric(20, 2), nullable=False)
    balance_after = Column(Numeric(20, 2), nullable=False)
    timestamp = Column(DateTime, nullable=False, default=lambda: datetime.now(timezone.utc))
    hash = Column(String(64), nullable=False)
    previous_hash = Column(String(64), nullable=False)
    description = Column(String(500), nullable=True)
    metadata = Column(JSON, nullable=True)

    transaction = relationship("TransactionModel", back_populates="ledger_entries")
    account = relationship("AccountModel", back_populates="ledger_entries")


class ComplianceAlertModel(Base):  # type: ignore[misc,valid-type]
    __tablename__ = "compliance_alerts"
    __table_args__ = (
        Index("idx_compliance_entity", "entity_id"),
        Index("idx_compliance_status", "status"),
        Index("idx_compliance_severity", "severity"),
    )

    id = Column(String(36), primary_key=True)
    alert_type = Column(String(100), nullable=False)
    severity = Column(String(20), nullable=False)
    description = Column(String(1000), nullable=False)
    entity_id = Column(String(36), nullable=False)
    entity_type = Column(String(50), nullable=False)
    metadata = Column(JSON, nullable=True)
    status = Column(String(20), nullable=False, default="open")
    created_at = Column(DateTime, nullable=False, default=lambda: datetime.now(timezone.utc))


class AuditLogModel(Base):  # type: ignore[misc,valid-type]
    __tablename__ = "audit_logs"
    __table_args__ = (
        Index("idx_audit_entity", "entity_type", "entity_id"),
        Index("idx_audit_action", "action"),
        Index("idx_audit_timestamp", "timestamp"),
        Index("idx_audit_user", "user_id"),
    )

    id = Column(String(36), primary_key=True)
    entity_type = Column(String(50), nullable=False)
    entity_id = Column(String(36), nullable=False)
    action = Column(String(100), nullable=False)
    user_id = Column(String(36), nullable=True)
    previous_state = Column(JSON, nullable=True)
    new_state = Column(JSON, nullable=True)
    ip_address = Column(String(45), nullable=True)
    user_agent = Column(String(500), nullable=True)
    timestamp = Column(DateTime, nullable=False, default=lambda: datetime.now(timezone.utc))
    hash = Column(String(64), nullable=False)
    previous_hash = Column(String(64), nullable=False)


class DisputeModel(Base):  # type: ignore[misc,valid-type]
    __tablename__ = "disputes"
    __table_args__ = (
        Index("idx_dispute_transaction", "transaction_id"),
        Index("idx_dispute_status", "status"),
        Index("idx_dispute_customer", "customer_id"),
    )

    id = Column(String(36), primary_key=True)
    transaction_id = Column(String(36), ForeignKey("transactions.id"), nullable=False)
    customer_id = Column(String(36), ForeignKey("customers.id"), nullable=False)
    type = Column(String(50), nullable=False)
    status = Column(String(30), nullable=False, default="submitted")
    amount = Column(Numeric(20, 2), nullable=False)
    currency = Column(String(3), nullable=False)
    reason = Column(Text, nullable=False)
    evidence = Column(JSON, nullable=True)
    resolution = Column(Text, nullable=True)
    resolved_at = Column(DateTime, nullable=True)
    resolved_by = Column(String(36), nullable=True)
    created_at = Column(DateTime, nullable=False, default=lambda: datetime.now(timezone.utc))
    updated_at = Column(DateTime, nullable=False, default=lambda: datetime.now(timezone.utc), onupdate=lambda: datetime.now(timezone.utc))

    transaction = relationship("TransactionModel")
    customer = relationship("CustomerModel")

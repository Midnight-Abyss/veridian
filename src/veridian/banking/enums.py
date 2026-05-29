"""Shared enumerations for the banking domain."""

from __future__ import annotations

from enum import Enum


class AccountType(str, Enum):
    CHECKING = "checking"
    SAVINGS = "savings"
    MONEY_MARKET = "money_market"
    CD = "certificate_of_deposit"
    BUSINESS_CHECKING = "business_checking"
    BUSINESS_SAVINGS = "business_savings"
    ESCROW = "escrow"
    TRUST = "trust"


class AccountStatus(str, Enum):
    PENDING_KYC = "pending_kyc"
    ACTIVE = "active"
    FROZEN = "frozen"
    SUSPENDED = "suspended"
    CLOSED = "closed"


class TransactionType(str, Enum):
    TRANSFER = "transfer"
    DEPOSIT = "deposit"
    WITHDRAWAL = "withdrawal"
    ACH_CREDIT = "ach_credit"
    ACH_DEBIT = "ach_debit"
    WIRE_IN = "wire_in"
    WIRE_OUT = "wire_out"
    FEE = "fee"
    INTEREST = "interest"
    CHARGEBACK = "chargeback"
    REVERSAL = "reversal"
    INTERNAL_TRANSFER = "internal_transfer"


class TransactionStatus(str, Enum):
    PENDING = "pending"
    PROCESSING = "processing"
    COMPLETED = "completed"
    FAILED = "failed"
    REVERSED = "reversed"
    FLAGGED_FRAUD = "flagged_fraud"
    REQUIRES_REVIEW = "requires_review"
    CANCELLED = "cancelled"


class EntryType(str, Enum):
    DEBIT = "debit"
    CREDIT = "credit"


class Currency(str, Enum):
    USD = "USD"
    EUR = "EUR"
    GBP = "GBP"
    JPY = "JPY"
    CAD = "CAD"
    AUD = "AUD"
    CHF = "CHF"
    INR = "INR"


class KYCStatus(str, Enum):
    NOT_STARTED = "not_started"
    PENDING = "pending"
    VERIFIED = "verified"
    REJECTED = "rejected"
    EXPIRED = "expired"
    ENHANCED_DUE_DILIGENCE = "enhanced_due_diligence"


class RiskRating(str, Enum):
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"
    CRITICAL = "critical"

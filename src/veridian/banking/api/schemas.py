"""Pydantic schemas for banking API requests and responses."""

from __future__ import annotations

from decimal import Decimal

from pydantic import BaseModel, Field, field_validator


class CreateCustomerRequest(BaseModel):
    first_name: str = Field(min_length=1, max_length=100)
    last_name: str = Field(min_length=1, max_length=100)
    email: str = Field(min_length=5, max_length=255)
    phone: str | None = None
    date_of_birth: str | None = None
    nationality: str | None = None
    external_id: str | None = None
    address: dict | None = None


class CustomerResponse(BaseModel):
    id: str
    external_id: str | None = None
    first_name: str
    last_name: str
    email: str
    phone: str | None = None
    kyc_status: str
    risk_rating: str
    risk_score: float
    sanctions_screened: bool
    sanctions_match: bool
    created_at: str


class CreateAccountRequest(BaseModel):
    customer_id: str
    account_type: str
    currency: str = "USD"
    overdraft_limit: str = "0.00"
    interest_rate: str = "0.00"
    daily_withdrawal_limit: str = "10000.00"

    @field_validator("account_type")
    @classmethod
    def validate_account_type(cls, v: str) -> str:
        valid = {
            "checking",
            "savings",
            "money_market",
            "certificate_of_deposit",
            "business_checking",
            "business_savings",
            "escrow",
            "trust",
        }
        if v not in valid:
            raise ValueError(f"Invalid account type. Must be one of: {valid}")
        return v


class AccountResponse(BaseModel):
    id: str
    customer_id: str
    account_number: str
    type: str
    status: str
    balance: str
    available_balance: str
    currency: str
    overdraft_limit: str
    created_at: str
    updated_at: str


class CreateTransactionRequest(BaseModel):
    source_account_id: str | None = None
    dest_account_id: str | None = None
    amount: str
    currency: str = "USD"
    description: str = ""
    idempotency_key: str | None = None
    metadata: dict | None = None

    @field_validator("amount")
    @classmethod
    def validate_amount(cls, v: str) -> str:
        amount = Decimal(v)
        if amount <= 0:
            raise ValueError("Amount must be positive")
        if amount.as_tuple().exponent < -2:  # type: ignore[operator]
            raise ValueError("Amount cannot have more than 2 decimal places")
        return v


class TransactionResponse(BaseModel):
    id: str
    idempotency_key: str
    type: str
    status: str
    source_account_id: str | None = None
    dest_account_id: str | None = None
    amount: str
    currency: str
    description: str
    fraud_score: float | None = None
    fraud_decision: str | None = None
    created_at: str
    completed_at: str | None = None
    reference_number: str | None = None


class TransferRequest(BaseModel):
    source_account_id: str
    dest_account_id: str
    amount: str
    currency: str = "USD"
    description: str = ""
    idempotency_key: str | None = None


class DepositRequest(BaseModel):
    account_id: str
    amount: str
    currency: str = "USD"
    description: str = ""
    idempotency_key: str | None = None


class WithdrawalRequest(BaseModel):
    account_id: str
    amount: str
    currency: str = "USD"
    description: str = ""
    idempotency_key: str | None = None


class WireTransferRequest(BaseModel):
    source_account_id: str
    dest_account_id: str
    amount: str
    currency: str = "USD"
    description: str = ""
    idempotency_key: str | None = None
    fee: str = "25.00"


class LedgerEntryResponse(BaseModel):
    id: str
    transaction_id: str
    account_id: str
    entry_type: str
    amount: str
    currency: str
    balance_before: str
    balance_after: str
    timestamp: str
    hash: str


class ComplianceAlertResponse(BaseModel):
    id: str
    alert_type: str
    severity: str
    description: str
    entity_id: str
    entity_type: str
    status: str
    created_at: str


class BalanceResponse(BaseModel):
    account_id: str
    balance: str
    available_balance: str
    currency: str


class ErrorResponse(BaseModel):
    error: str
    message: str
    detail: str | None = None

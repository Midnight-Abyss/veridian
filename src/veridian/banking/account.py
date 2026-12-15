"""Account domain model with business rules and invariants."""

from __future__ import annotations

import secrets
from dataclasses import dataclass, field
from datetime import datetime, timezone
from decimal import Decimal

from .enums import AccountStatus, AccountType


class AccountError(Exception):
    pass


class InsufficientFundsError(AccountError):
    pass


class DailyWithdrawalLimitError(InsufficientFundsError):
    """Raised when a debit would exceed the account's configured daily limit."""

    pass


class AccountFrozenError(AccountError):
    pass


class AccountClosedError(AccountError):
    pass


class InvalidAccountOperationError(AccountError):
    pass


class AccountNotFoundError(AccountError):
    pass


@dataclass
class Account:
    id: str
    customer_id: str
    account_number: str
    type: AccountType
    status: AccountStatus = AccountStatus.PENDING_KYC
    balance: Decimal = field(default_factory=lambda: Decimal("0.00"))
    available_balance: Decimal = field(default_factory=lambda: Decimal("0.00"))
    currency: str = "USD"
    overdraft_limit: Decimal = field(default_factory=lambda: Decimal("0.00"))
    daily_withdrawal_limit: Decimal = field(default_factory=lambda: Decimal("10000.00"))
    daily_withdrawn: Decimal = field(default_factory=lambda: Decimal("0.00"))
    monthly_withdrawn: Decimal = field(default_factory=lambda: Decimal("0.00"))
    interest_rate: Decimal = field(default_factory=lambda: Decimal("0.00"))
    created_at: datetime = field(default_factory=lambda: datetime.now(timezone.utc))
    updated_at: datetime = field(default_factory=lambda: datetime.now(timezone.utc))
    frozen_at: datetime | None = None
    closed_at: datetime | None = None
    last_activity_at: datetime | None = None
    tenant_id: str = "legacy"

    @staticmethod
    def generate_account_number() -> str:
        return "".join([secrets.choice("0123456789") for _ in range(10)])

    def _assert_active(self) -> None:
        if self.status == AccountStatus.FROZEN:
            raise AccountFrozenError(f"Account {self.account_number} is frozen")
        if self.status == AccountStatus.CLOSED:
            raise AccountClosedError(f"Account {self.account_number} is closed")
        if self.status == AccountStatus.SUSPENDED:
            raise InvalidAccountOperationError(f"Account {self.account_number} is suspended")

    def can_debit(self, amount: Decimal) -> bool:
        if self.status not in (AccountStatus.ACTIVE,):
            return False
        effective_limit = self.balance + self.overdraft_limit
        return amount <= effective_limit

    def can_credit(self, amount: Decimal) -> bool:
        return amount > Decimal("0.00")

    def _validate_amount(self, amount: Decimal) -> None:
        if not isinstance(amount, Decimal) or not amount.is_finite():
            raise InvalidAccountOperationError("Amount must be a finite decimal value")
        if amount <= Decimal("0.00"):
            raise InvalidAccountOperationError("Amount must be positive")
        exponent = amount.as_tuple().exponent
        if not isinstance(exponent, int):
            raise InvalidAccountOperationError("Amount must be a finite decimal value")
        if exponent < -2:
            raise InvalidAccountOperationError("Amount cannot have more than 2 decimal places")

    def debit(self, amount: Decimal) -> None:
        self._assert_active()
        self._validate_amount(amount)
        if (
            not isinstance(self.daily_withdrawal_limit, Decimal)
            or not isinstance(self.daily_withdrawn, Decimal)
            or not self.daily_withdrawal_limit.is_finite()
            or not self.daily_withdrawn.is_finite()
            or self.daily_withdrawal_limit < Decimal("0.00")
            or self.daily_withdrawn < Decimal("0.00")
        ):
            raise InvalidAccountOperationError("Daily withdrawal limit state is invalid")
        if self.daily_withdrawn > self.daily_withdrawal_limit or amount > self.daily_withdrawal_limit - self.daily_withdrawn:
            raise DailyWithdrawalLimitError(
                f"Daily withdrawal limit exceeded: limit {self.daily_withdrawal_limit}, "
                f"already withdrawn {self.daily_withdrawn}, requested {amount}"
            )
        if not self.can_debit(amount):
            raise InsufficientFundsError(f"Insufficient funds: available {self.balance + self.overdraft_limit}, requested {amount}")
        self.balance -= amount
        self.available_balance -= amount
        self.daily_withdrawn += amount
        self.monthly_withdrawn += amount
        self.last_activity_at = datetime.now(timezone.utc)
        self.updated_at = datetime.now(timezone.utc)

    def credit(self, amount: Decimal) -> None:
        self._assert_active()
        self._validate_amount(amount)
        self.balance += amount
        self.available_balance += amount
        self.last_activity_at = datetime.now(timezone.utc)
        self.updated_at = datetime.now(timezone.utc)

    def freeze(self, reason: str = "") -> None:
        if self.status == AccountStatus.CLOSED:
            raise AccountClosedError("Cannot freeze a closed account")
        self.status = AccountStatus.FROZEN
        self.frozen_at = datetime.now(timezone.utc)
        self.updated_at = datetime.now(timezone.utc)

    def unfreeze(self) -> None:
        if self.status != AccountStatus.FROZEN:
            raise InvalidAccountOperationError("Account is not frozen")
        self.status = AccountStatus.ACTIVE
        self.frozen_at = None
        self.updated_at = datetime.now(timezone.utc)

    def suspend(self) -> None:
        if self.status == AccountStatus.CLOSED:
            raise AccountClosedError("Cannot suspend a closed account")
        self.status = AccountStatus.SUSPENDED
        self.updated_at = datetime.now(timezone.utc)

    def close(self) -> None:
        self._assert_active()
        if self.balance != Decimal("0.00"):
            raise InvalidAccountOperationError(f"Cannot close account with non-zero balance: {self.balance}")
        self.status = AccountStatus.CLOSED
        self.closed_at = datetime.now(timezone.utc)
        self.updated_at = datetime.now(timezone.utc)

    def apply_interest(self, rate: Decimal | None = None) -> Decimal:
        if self.status != AccountStatus.ACTIVE:
            raise InvalidAccountOperationError("Can only apply interest to active accounts")
        interest_rate = rate if rate is not None else self.interest_rate
        if interest_rate <= Decimal("0.00"):
            return Decimal("0.00")
        interest = (self.balance * interest_rate / Decimal("100")).quantize(Decimal("0.01"))
        if interest > Decimal("0.00"):
            self.credit(interest)
        return interest

    def reset_daily_limit(self) -> None:
        self.daily_withdrawn = Decimal("0.00")
        self.updated_at = datetime.now(timezone.utc)

    def reset_monthly_limit(self) -> None:
        self.monthly_withdrawn = Decimal("0.00")
        self.updated_at = datetime.now(timezone.utc)

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "tenant_id": self.tenant_id,
            "customer_id": self.customer_id,
            "account_number": self.account_number,
            "type": self.type.value,
            "status": self.status.value,
            "balance": str(self.balance),
            "available_balance": str(self.available_balance),
            "currency": self.currency,
            "overdraft_limit": str(self.overdraft_limit),
            "daily_withdrawal_limit": str(self.daily_withdrawal_limit),
            "daily_withdrawn": str(self.daily_withdrawn),
            "interest_rate": str(self.interest_rate),
            "created_at": self.created_at.isoformat(),
            "updated_at": self.updated_at.isoformat(),
            "frozen_at": self.frozen_at.isoformat() if self.frozen_at else None,
            "closed_at": self.closed_at.isoformat() if self.closed_at else None,
            "last_activity_at": self.last_activity_at.isoformat() if self.last_activity_at else None,
        }

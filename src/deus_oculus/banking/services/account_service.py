"""Account management service with business rules and validation."""

from __future__ import annotations

import uuid
from datetime import datetime, timezone
from decimal import Decimal
from typing import Optional

from ..account import Account, AccountError, AccountFrozenError, AccountClosedError, InsufficientFundsError, InvalidAccountOperationError
from ..customer import Customer
from ..enums import AccountStatus, AccountType


class AccountNotFoundError(AccountError):
    pass


class DuplicateAccountError(AccountError):
    pass


class AccountService:
    def __init__(self) -> None:
        self._accounts: dict[str, Account] = {}
        self._account_numbers: dict[str, str] = {}

    def get_account(self, account_id: str) -> Account:
        if account_id not in self._accounts:
            raise AccountNotFoundError(f"Account {account_id} not found")
        return self._accounts[account_id]

    def get_account_by_number(self, account_number: str) -> Account:
        if account_number not in self._account_numbers:
            raise AccountNotFoundError(f"Account with number {account_number} not found")
        return self._accounts[self._account_numbers[account_number]]

    def list_accounts(self, customer_id: str) -> list[Account]:
        return [a for a in self._accounts.values() if a.customer_id == customer_id]

    def create_account(
        self,
        customer: Customer,
        account_type: AccountType,
        currency: str = "USD",
        overdraft_limit: Decimal = Decimal("0.00"),
        interest_rate: Decimal = Decimal("0.00"),
        daily_withdrawal_limit: Decimal = Decimal("10000.00"),
    ) -> Account:
        if not customer.can_open_account():
            raise InvalidAccountOperationError(
                f"Customer {customer.id} cannot open account: KYC={customer.kyc_status.value}, "
                f"sanctions={customer.sanctions_match}"
            )

        account_number = Account.generate_account_number()
        while account_number in self._account_numbers:
            account_number = Account.generate_account_number()

        account_id = str(uuid.uuid4())
        account = Account(
            id=account_id,
            customer_id=customer.id,
            account_number=account_number,
            type=account_type,
            status=AccountStatus.ACTIVE,
            currency=currency,
            overdraft_limit=overdraft_limit,
            interest_rate=interest_rate,
            daily_withdrawal_limit=daily_withdrawal_limit,
        )

        self._accounts[account_id] = account
        self._account_numbers[account_number] = account_id
        return account

    def freeze_account(self, account_id: str, reason: str = "") -> Account:
        account = self.get_account(account_id)
        account.freeze(reason)
        return account

    def unfreeze_account(self, account_id: str) -> Account:
        account = self.get_account(account_id)
        account.unfreeze()
        return account

    def suspend_account(self, account_id: str) -> Account:
        account = self.get_account(account_id)
        account.suspend()
        return account

    def close_account(self, account_id: str) -> Account:
        account = self.get_account(account_id)
        account.close()
        del self._account_numbers[account.account_number]
        return account

    def get_balance(self, account_id: str) -> Decimal:
        account = self.get_account(account_id)
        return account.balance

    def get_available_balance(self, account_id: str) -> Decimal:
        account = self.get_account(account_id)
        return account.available_balance

    def debit_account(self, account_id: str, amount: Decimal) -> None:
        account = self.get_account(account_id)
        account.debit(amount)

    def credit_account(self, account_id: str, amount: Decimal) -> None:
        account = self.get_account(account_id)
        account.credit(amount)

    def apply_interest(self, account_id: str, rate: Optional[Decimal] = None) -> Decimal:
        account = self.get_account(account_id)
        return account.apply_interest(rate)

    def reset_daily_limits(self, account_id: str) -> None:
        account = self.get_account(account_id)
        account.reset_daily_limit()

    def account_exists(self, account_id: str) -> bool:
        return account_id in self._accounts

    def account_number_exists(self, account_number: str) -> bool:
        return account_number in self._account_numbers

    @property
    def total_accounts(self) -> int:
        return len(self._accounts)

    @property
    def active_accounts(self) -> int:
        return sum(1 for a in self._accounts.values() if a.status == AccountStatus.ACTIVE)

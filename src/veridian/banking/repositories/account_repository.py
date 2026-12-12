"""Account repository for database access."""

from __future__ import annotations

from decimal import Decimal
from typing import TYPE_CHECKING

from ..account import Account
from ..enums import AccountStatus, AccountType
from .models import AccountModel, CustomerModel

if TYPE_CHECKING:
    from sqlalchemy.orm import Session


class AccountRepository:
    def __init__(self, session: Session) -> None:
        self._session = session

    def add(self, account: Account) -> Account:
        customer = self._session.query(CustomerModel).filter_by(id=account.customer_id).first()
        if customer is None:
            raise ValueError(f"Customer {account.customer_id} not found")
        if customer.tenant_id != account.tenant_id:
            raise ValueError("Account tenant must match its customer tenant")
        model = AccountModel(
            id=account.id,
            tenant_id=account.tenant_id,
            customer_id=account.customer_id,
            account_number=account.account_number,
            type=account.type.value,
            status=account.status.value,
            balance=account.balance,
            available_balance=account.available_balance,
            currency=account.currency,
            overdraft_limit=account.overdraft_limit,
            daily_withdrawal_limit=account.daily_withdrawal_limit,
            daily_withdrawn=account.daily_withdrawn,
            monthly_withdrawn=account.monthly_withdrawn,
            interest_rate=account.interest_rate,
            created_at=account.created_at,
            updated_at=account.updated_at,
            frozen_at=account.frozen_at,
            closed_at=account.closed_at,
            last_activity_at=account.last_activity_at,
        )
        self._session.add(model)
        return account

    def get_by_id(self, account_id: str) -> Account | None:
        model = self._session.query(AccountModel).filter_by(id=account_id).first()
        if not model:
            return None
        return self._to_domain(model)

    def get_by_id_for_tenant(
        self,
        tenant_id: str,
        account_id: str,
        *,
        for_update: bool = False,
    ) -> Account | None:
        query = self._session.query(AccountModel).filter_by(tenant_id=tenant_id, id=account_id)
        if for_update:
            query = query.with_for_update()
        model = query.first()
        return self._to_domain(model) if model else None

    def get_by_number_for_tenant(self, tenant_id: str, account_number: str) -> Account | None:
        model = self._session.query(AccountModel).filter_by(tenant_id=tenant_id, account_number=account_number).first()
        return self._to_domain(model) if model else None

    def get_by_number(self, account_number: str) -> Account | None:
        model = self._session.query(AccountModel).filter_by(account_number=account_number).first()
        if not model:
            return None
        return self._to_domain(model)

    def list_by_customer(self, customer_id: str) -> list[Account]:
        models = self._session.query(AccountModel).filter_by(customer_id=customer_id).all()
        return [self._to_domain(m) for m in models]

    def list_by_customer_for_tenant(self, tenant_id: str, customer_id: str) -> list[Account]:
        models = self._session.query(AccountModel).filter_by(tenant_id=tenant_id, customer_id=customer_id).all()
        return [self._to_domain(model) for model in models]

    def update_for_tenant(self, tenant_id: str, account: Account) -> Account:
        model = self._session.query(AccountModel).filter_by(tenant_id=tenant_id, id=account.id).first()
        if not model:
            raise ValueError(f"Account {account.id} not found in tenant {tenant_id}")
        self._apply_update(model, account)
        return account

    def update(self, account: Account) -> Account:
        model = self._session.query(AccountModel).filter_by(id=account.id).first()
        if not model:
            raise ValueError(f"Account {account.id} not found")

        self._apply_update(model, account)
        return account

    @staticmethod
    def _apply_update(model: AccountModel, account: Account) -> None:
        model.status = account.status.value
        model.balance = account.balance
        model.available_balance = account.available_balance
        model.overdraft_limit = account.overdraft_limit
        model.daily_withdrawal_limit = account.daily_withdrawal_limit
        model.daily_withdrawn = account.daily_withdrawn
        model.monthly_withdrawn = account.monthly_withdrawn
        model.interest_rate = account.interest_rate
        model.updated_at = account.updated_at
        model.frozen_at = account.frozen_at
        model.closed_at = account.closed_at
        model.last_activity_at = account.last_activity_at

    def list_by_status(self, status: AccountStatus) -> list[Account]:
        models = self._session.query(AccountModel).filter_by(status=status.value).all()
        return [self._to_domain(m) for m in models]

    def count(self) -> int:
        result: int = self._session.query(AccountModel).count()
        return result

    def count_by_status(self, status: AccountStatus) -> int:
        result: int = self._session.query(AccountModel).filter_by(status=status.value).count()
        return result

    def _to_domain(self, model: AccountModel) -> Account:
        return Account(
            id=model.id,
            tenant_id=model.tenant_id,
            customer_id=model.customer_id,
            account_number=model.account_number,
            type=AccountType(model.type),
            status=AccountStatus(model.status),
            balance=Decimal(str(model.balance)),
            available_balance=Decimal(str(model.available_balance)),
            currency=model.currency,
            overdraft_limit=Decimal(str(model.overdraft_limit)),
            daily_withdrawal_limit=Decimal(str(model.daily_withdrawal_limit)),
            daily_withdrawn=Decimal(str(model.daily_withdrawn)),
            monthly_withdrawn=Decimal(str(model.monthly_withdrawn)),
            interest_rate=Decimal(str(model.interest_rate)),
            created_at=model.created_at,
            updated_at=model.updated_at,
            frozen_at=model.frozen_at,
            closed_at=model.closed_at,
            last_activity_at=model.last_activity_at,
        )

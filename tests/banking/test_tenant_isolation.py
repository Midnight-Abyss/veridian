"""Tenant isolation tests for banking domain and SQLAlchemy repositories."""
from __future__ import annotations

from decimal import Decimal

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker

from veridian.banking.account import Account
from veridian.banking.customer import Customer
from veridian.banking.enums import AccountStatus, AccountType, EntryType, KYCStatus, TransactionStatus, TransactionType
from veridian.banking.ledger import LedgerEntry
from veridian.banking.repositories import AccountRepository, CustomerRepository, LedgerRepository, TransactionRepository
from veridian.banking.repositories.models import Base
from veridian.banking.services.account_service import AccountService
from veridian.banking.services.customer_service import CustomerService
from veridian.banking.services.ledger_service import LedgerService
from veridian.banking.services.transaction_service import TransactionService
from veridian.banking.transaction import InvalidTransactionError, Transaction


@pytest.fixture()
def session():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine, expire_on_commit=False)
    with factory() as db:
        yield db
    engine.dispose()


def make_customer(customer_id: str, tenant_id: str) -> Customer:
    return Customer(
        id=customer_id,
        tenant_id=tenant_id,
        first_name="Test",
        last_name="Customer",
        email=f"{customer_id}@example.test",
    )


def make_account(account_id: str, customer_id: str, tenant_id: str) -> Account:
    return Account(
        id=account_id,
        tenant_id=tenant_id,
        customer_id=customer_id,
        account_number=f"{int(account_id[-1], 36):010d}",
        type=AccountType.CHECKING,
        status=AccountStatus.ACTIVE,
        currency="USD",
    )


def make_transaction(tx_id: str, account_id: str, tenant_id: str, key: str = "shared-key") -> Transaction:
    return Transaction(
        id=tx_id,
        tenant_id=tenant_id,
        idempotency_key=key,
        type=TransactionType.DEPOSIT,
        status=TransactionStatus.COMPLETED,
        dest_account_id=account_id,
        amount=Decimal("10.00"),
        currency="USD",
    )


def test_account_repository_scopes_reads_to_tenant(session: Session) -> None:
    customers = CustomerRepository(session)
    customers.add(make_customer("cust-a", "tenant-a"))
    customers.add(make_customer("cust-b", "tenant-b"))
    accounts = AccountRepository(session)
    accounts.add(make_account("acc-a", "cust-a", "tenant-a"))
    accounts.add(make_account("acc-b", "cust-b", "tenant-b"))
    session.commit()

    assert accounts.get_by_id_for_tenant("tenant-a", "acc-a") is not None
    assert accounts.get_by_id_for_tenant("tenant-b", "acc-a") is None
    assert accounts.list_by_customer_for_tenant("tenant-a", "cust-a")[0].tenant_id == "tenant-a"


def test_account_repository_rejects_customer_tenant_mismatch(session: Session) -> None:
    CustomerRepository(session).add(make_customer("cust-a", "tenant-a"))
    with pytest.raises(ValueError, match="tenant must match"):
        AccountRepository(session).add(make_account("acc-b", "cust-a", "tenant-b"))


def test_idempotency_keys_are_unique_per_tenant(session: Session) -> None:
    customers = CustomerRepository(session)
    customers.add(make_customer("cust-a", "tenant-a"))
    customers.add(make_customer("cust-b", "tenant-b"))
    accounts = AccountRepository(session)
    accounts.add(make_account("acc-a", "cust-a", "tenant-a"))
    accounts.add(make_account("acc-b", "cust-b", "tenant-b"))
    transactions = TransactionRepository(session)
    tx_a = make_transaction("tx-a", "acc-a", "tenant-a")
    tx_b = make_transaction("tx-b", "acc-b", "tenant-b")
    transactions.add(tx_a)
    transactions.add(tx_b)
    session.commit()

    assert transactions.get_by_idempotency_key_for_tenant("tenant-a", "shared-key").id == "tx-a"
    assert transactions.get_by_idempotency_key_for_tenant("tenant-b", "shared-key").id == "tx-b"
    assert transactions.get_by_id_for_tenant("tenant-b", "tx-a") is None


def test_transaction_repository_rejects_cross_tenant_account(session: Session) -> None:
    customers = CustomerRepository(session)
    customers.add(make_customer("cust-a", "tenant-a"))
    customers.add(make_customer("cust-b", "tenant-b"))
    accounts = AccountRepository(session)
    accounts.add(make_account("acc-a", "cust-a", "tenant-a"))
    accounts.add(make_account("acc-b", "cust-b", "tenant-b"))

    cross_tenant = make_transaction("tx-cross", "acc-b", "tenant-a")
    with pytest.raises(ValueError, match="same tenant"):
        TransactionRepository(session).add(cross_tenant)


def test_ledger_repository_checks_tenant_and_scopes_reads(session: Session) -> None:
    customers = CustomerRepository(session)
    customers.add(make_customer("cust-a", "tenant-a"))
    customers.add(make_customer("cust-b", "tenant-b"))
    accounts = AccountRepository(session)
    accounts.add(make_account("acc-a", "cust-a", "tenant-a"))
    accounts.add(make_account("acc-b", "cust-b", "tenant-b"))
    transactions = TransactionRepository(session)
    transactions.add(make_transaction("tx-a", "acc-a", "tenant-a"))
    session.flush()

    entry = LedgerEntry(
        id="entry-a",
        tenant_id="tenant-a",
        transaction_id="tx-a",
        account_id="acc-a",
        entry_type=EntryType.CREDIT,
        amount=Decimal("10.00"),
        currency="USD",
        balance_before=Decimal("0.00"),
        balance_after=Decimal("10.00"),
    )
    ledger = LedgerRepository(session)
    ledger.add(entry)
    session.commit()

    assert len(ledger.get_by_account_for_tenant("tenant-a", "acc-a")) == 1
    assert ledger.get_by_account_for_tenant("tenant-b", "acc-a") == []

    foreign_entry = LedgerEntry(
        id="entry-foreign",
        tenant_id="tenant-b",
        transaction_id="tx-a",
        account_id="acc-a",
        entry_type=EntryType.CREDIT,
        amount=Decimal("10.00"),
        currency="USD",
        balance_before=Decimal("0.00"),
        balance_after=Decimal("10.00"),
    )
    with pytest.raises(ValueError, match="share a tenant"):
        ledger.add(foreign_entry)


def test_transaction_service_scopes_idempotency_and_rejects_cross_tenant_transfer() -> None:
    customer_service = CustomerService()
    account_service = AccountService()
    ledger_service = LedgerService()
    transactions = TransactionService(account_service, ledger_service)

    customer_a = customer_service.create_customer("A", "One", "a@example.test", tenant_id="tenant-a")
    customer_b = customer_service.create_customer("B", "Two", "b@example.test", tenant_id="tenant-b")
    customer_a.kyc_status = KYCStatus.VERIFIED
    customer_b.kyc_status = KYCStatus.VERIFIED
    account_a = account_service.create_account(customer_a, AccountType.CHECKING)
    account_b = account_service.create_account(customer_b, AccountType.CHECKING)

    tx_a = transactions.create_transaction(
        TransactionType.DEPOSIT, Decimal("5.00"), "same-key", dest_account_id=account_a.id
    )
    tx_b = transactions.create_transaction(
        TransactionType.DEPOSIT, Decimal("5.00"), "same-key", dest_account_id=account_b.id
    )
    assert tx_a.tenant_id == "tenant-a"
    assert tx_b.tenant_id == "tenant-b"
    assert tx_a.id != tx_b.id

    transactions.process_transaction(tx_a)
    transactions.process_transaction(tx_b)
    assert ledger_service.get_transaction_entries(tx_a.id)[0].tenant_id == "tenant-a"
    assert ledger_service.get_transaction_entries(tx_b.id)[0].tenant_id == "tenant-b"

    with pytest.raises(InvalidTransactionError, match="multiple tenants"):
        transactions.create_transaction(
            TransactionType.INTERNAL_TRANSFER,
            Decimal("1.00"),
            "cross-tenant",
            source_account_id=account_a.id,
            dest_account_id=account_b.id,
        )



def test_customer_email_uniqueness_is_tenant_scoped(session: Session) -> None:
    customers = CustomerRepository(session)
    customer_a = make_customer("customer-a", "tenant-a")
    customer_b = make_customer("customer-b", "tenant-b")
    customer_a.email = "shared@example.test"
    customer_b.email = "shared@example.test"
    customers.add(customer_a)
    customers.add(customer_b)
    session.commit()

    assert customers.get_by_email_for_tenant("tenant-a", "shared@example.test").id == "customer-a"
    assert customers.get_by_email_for_tenant("tenant-b", "shared@example.test").id == "customer-b"


def test_customer_email_cannot_be_duplicated_within_tenant(session: Session) -> None:
    from sqlalchemy.exc import IntegrityError

    customers = CustomerRepository(session)
    customer_a = make_customer("customer-a", "tenant-a")
    customer_b = make_customer("customer-b", "tenant-a")
    customer_a.email = "duplicate@example.test"
    customer_b.email = "duplicate@example.test"
    customers.add(customer_a)
    customers.add(customer_b)
    with pytest.raises(IntegrityError):
        session.commit()

def test_transaction_repository_rejects_cross_tenant_reversal_reference(session: Session) -> None:
    customers = CustomerRepository(session)
    customers.add(make_customer("cust-a", "tenant-a"))
    customers.add(make_customer("cust-b", "tenant-b"))
    accounts = AccountRepository(session)
    accounts.add(make_account("acc-a", "cust-a", "tenant-a"))
    accounts.add(make_account("acc-b", "cust-b", "tenant-b"))
    transactions = TransactionRepository(session)
    original = make_transaction("tx-original", "acc-b", "tenant-b")
    transactions.add(original)
    session.flush()

    reversal = make_transaction("tx-reversal", "acc-a", "tenant-a")
    reversal.reversal_transaction_id = original.id
    with pytest.raises(ValueError, match="same tenant"):
        transactions.add(reversal)


def test_transaction_repository_rejects_cross_tenant_reversal_on_update(session: Session) -> None:
    customers = CustomerRepository(session)
    customers.add(make_customer("cust-a", "tenant-a"))
    customers.add(make_customer("cust-b", "tenant-b"))
    accounts = AccountRepository(session)
    accounts.add(make_account("acc-a", "cust-a", "tenant-a"))
    accounts.add(make_account("acc-b", "cust-b", "tenant-b"))
    transactions = TransactionRepository(session)
    original = make_transaction("tx-original", "acc-b", "tenant-b")
    current = make_transaction("tx-current", "acc-a", "tenant-a")
    transactions.add(original)
    transactions.add(current)
    session.commit()

    current.reversal_transaction_id = original.id
    with pytest.raises(ValueError, match="same tenant"):
        transactions.update_for_tenant("tenant-a", current)

def test_transaction_repository_rejects_tenant_reassignment_on_unscoped_update(session: Session) -> None:
    customers = CustomerRepository(session)
    customers.add(make_customer("cust-a", "tenant-a"))
    accounts = AccountRepository(session)
    accounts.add(make_account("acc-a", "cust-a", "tenant-a"))
    transactions = TransactionRepository(session)
    current = make_transaction("tx-current", "acc-a", "tenant-a")
    transactions.add(current)
    session.commit()

    current.tenant_id = "tenant-attacker"
    with pytest.raises(ValueError, match="cannot be changed"):
        transactions.update(current)

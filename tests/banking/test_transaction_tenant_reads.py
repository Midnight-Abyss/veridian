"""Regression tests for tenant-scoped in-memory transaction reads."""

from decimal import Decimal

import pytest

from veridian.banking.enums import AccountType, TransactionType
from veridian.banking.services.account_service import AccountService
from veridian.banking.services.customer_service import CustomerService
from veridian.banking.services.ledger_service import LedgerService
from veridian.banking.services.transaction_service import TransactionService
from veridian.banking.transaction import TransactionError


def _account(customer_service, account_service, tenant_id, suffix):
    customer = customer_service.create_customer(
        first_name="Test",
        last_name=suffix,
        email=f"{suffix}@example.test",
        tenant_id=tenant_id,
    )
    customer.complete_kyc(verified=True)
    return account_service.create_account(customer, AccountType.CHECKING)


def test_transaction_reads_are_scoped_to_tenant():
    customers = CustomerService()
    accounts = AccountService()
    service = TransactionService(accounts, LedgerService())
    account_a = _account(customers, accounts, "tenant-a", "a")
    account_b = _account(customers, accounts, "tenant-b", "b")

    tx_a = service.create_transaction(
        TransactionType.DEPOSIT, Decimal("10.00"), "key-a",
        dest_account_id=account_a.id,
    )
    tx_b = service.create_transaction(
        TransactionType.DEPOSIT, Decimal("20.00"), "key-b",
        dest_account_id=account_b.id,
    )

    assert service.get_transaction_for_tenant(tx_a.id, "tenant-a") is tx_a
    with pytest.raises(TransactionError, match="Transaction not found"):
        service.get_transaction_for_tenant(tx_a.id, "tenant-b")
    assert service.list_transactions_for_tenant(account_a.id, "tenant-a") == [tx_a]
    assert service.list_transactions_for_tenant(account_a.id, "tenant-b") == []
    assert service.list_transactions_for_tenant(account_b.id, "tenant-a") == []
    assert service.list_transactions_for_tenant(account_b.id, "tenant-b") == [tx_b]


@pytest.mark.parametrize("tenant_id", ["", "   ", None])
def test_tenant_scoped_reads_reject_missing_tenant(tenant_id):
    service = TransactionService(AccountService(), LedgerService())
    with pytest.raises(TransactionError, match="tenant_id"):
        service.get_transaction_for_tenant("missing", tenant_id)


@pytest.mark.parametrize("limit", [0, -1, 501, True, 1.5])
def test_tenant_scoped_transaction_list_bounds_limit(limit):
    service = TransactionService(AccountService(), LedgerService())
    with pytest.raises(ValueError, match="between 1 and 500"):
        service.list_transactions_for_tenant("account", "tenant-a", limit=limit)


def test_concurrent_duplicate_idempotency_key_creates_only_one_transaction(monkeypatch):
    import threading

    from veridian.banking.transaction import IdempotencyConflictError, Transaction

    customers = CustomerService()
    accounts = AccountService()
    service = TransactionService(accounts, LedgerService())
    account = _account(customers, accounts, "tenant-a", "concurrent")
    validation_barrier = threading.Barrier(2)
    original_validate = Transaction.validate

    def synchronized_validate(transaction):
        original_validate(transaction)
        validation_barrier.wait(timeout=5)

    monkeypatch.setattr(Transaction, "validate", synchronized_validate)
    outcomes = []
    errors = []

    def create():
        try:
            outcomes.append(service.create_transaction(
                TransactionType.DEPOSIT,
                Decimal("10.00"),
                "shared-idempotency-key",
                dest_account_id=account.id,
            ))
        except Exception as exc:
            errors.append(exc)

    threads = [threading.Thread(target=create) for _ in range(2)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=10)

    assert all(not thread.is_alive() for thread in threads)
    assert len(outcomes) == 1
    assert len(errors) == 1
    assert isinstance(errors[0], IdempotencyConflictError)
    assert service.total_transactions == 1

"""Regression tests for idempotency-key request binding."""

from decimal import Decimal

import pytest

from veridian.banking.enums import AccountType, TransactionType
from veridian.banking.services.account_service import AccountService
from veridian.banking.services.customer_service import CustomerService
from veridian.banking.services.ledger_service import LedgerService
from veridian.banking.services.transaction_service import TransactionService
from veridian.banking.transaction import IdempotencyConflictError


def _services():
    customers = CustomerService()
    accounts = AccountService()
    ledger = LedgerService()
    transactions = TransactionService(accounts, ledger)
    customer = customers.create_customer(
        first_name="Idem", last_name="Test", email="idempotency@example.test"
    )
    customer.complete_kyc(verified=True)
    account = accounts.create_account(customer, AccountType.CHECKING)
    return accounts, transactions, account


def test_completed_key_cannot_be_reused_for_different_amount():
    _, transactions, account = _services()
    original = transactions.create_transaction(
        tx_type=TransactionType.DEPOSIT,
        amount=Decimal("10.00"),
        idempotency_key="same-key",
        dest_account_id=account.id,
    )
    transactions.process_transaction(original)

    with pytest.raises(IdempotencyConflictError, match="different transaction parameters"):
        transactions.create_transaction(
            tx_type=TransactionType.DEPOSIT,
            amount=Decimal("20.00"),
            idempotency_key="same-key",
            dest_account_id=account.id,
        )

    assert account.balance == Decimal("10.00")


def test_completed_key_returns_original_for_identical_request():
    _, transactions, account = _services()
    original = transactions.create_transaction(
        tx_type=TransactionType.DEPOSIT,
        amount=Decimal("10.00"),
        idempotency_key="same-request",
        dest_account_id=account.id,
        description="Initial funding",
    )
    transactions.process_transaction(original)

    retry = transactions.create_transaction(
        tx_type=TransactionType.DEPOSIT,
        amount=Decimal("10.00"),
        idempotency_key="same-request",
        dest_account_id=account.id,
        description="Initial funding",
    )

    assert retry is original
    assert account.balance == Decimal("10.00")

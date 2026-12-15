"""Failure-injection tests for in-memory posting atomicity."""

from decimal import Decimal

import pytest

from veridian.banking.enums import AccountType, TransactionStatus, TransactionType
from veridian.banking.services.account_service import AccountService
from veridian.banking.services.customer_service import CustomerService
from veridian.banking.services.ledger_service import LedgerService
from veridian.banking.services.transaction_service import TransactionService


@pytest.fixture
def banking():
    customers = CustomerService()
    accounts = AccountService()
    ledger = LedgerService()
    transactions = TransactionService(accounts, ledger)
    customer = customers.create_customer(
        first_name="Atomic", last_name="Posting", email="atomic-posting@example.test"
    )
    customer.complete_kyc(verified=True)
    source = accounts.create_account(customer, AccountType.CHECKING)
    destination = accounts.create_account(customer, AccountType.SAVINGS)
    return ledger, transactions, source, destination


def test_deposit_restores_account_when_ledger_append_fails(banking, monkeypatch):
    ledger, transactions, _, destination = banking
    transaction = transactions.create_transaction(
        tx_type=TransactionType.DEPOSIT,
        amount=Decimal("40.00"),
        idempotency_key="deposit-ledger-failure",
        dest_account_id=destination.id,
    )

    def fail_ledger_append(*args, **kwargs):
        raise RuntimeError("injected ledger failure")

    monkeypatch.setattr(ledger, "create_entry", fail_ledger_append)
    with pytest.raises(RuntimeError, match="injected ledger failure"):
        transactions.process_transaction(transaction)

    assert transaction.status == TransactionStatus.FAILED
    assert destination.balance == Decimal("0.00")
    assert destination.available_balance == Decimal("0.00")
    assert ledger.global_chain.total_entries == 0


def test_transfer_restores_both_accounts_when_ledger_append_fails(banking, monkeypatch):
    ledger, transactions, source, destination = banking
    funding = transactions.create_transaction(
        tx_type=TransactionType.DEPOSIT,
        amount=Decimal("100.00"),
        idempotency_key="fund-source-for-atomic-transfer",
        dest_account_id=source.id,
    )
    transactions.process_transaction(funding)
    before_source = source.__dict__.copy()
    before_destination = destination.__dict__.copy()

    transaction = transactions.create_transaction(
        tx_type=TransactionType.INTERNAL_TRANSFER,
        amount=Decimal("25.00"),
        idempotency_key="transfer-ledger-failure",
        source_account_id=source.id,
        dest_account_id=destination.id,
    )

    def fail_ledger_append(*args, **kwargs):
        raise RuntimeError("injected double-entry failure")

    monkeypatch.setattr(ledger, "create_double_entry", fail_ledger_append)
    entries_before = ledger.global_chain.total_entries
    with pytest.raises(RuntimeError, match="injected double-entry failure"):
        transactions.process_transaction(transaction)

    assert transaction.status == TransactionStatus.FAILED
    assert source.balance == before_source["balance"]
    assert source.available_balance == before_source["available_balance"]
    assert source.daily_withdrawn == before_source["daily_withdrawn"]
    assert destination.balance == before_destination["balance"]
    assert destination.available_balance == before_destination["available_balance"]
    assert ledger.global_chain.total_entries == entries_before

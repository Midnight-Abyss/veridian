"""Regression tests for transaction/account currency consistency."""

from decimal import Decimal

import pytest

from veridian.banking.enums import AccountType, TransactionStatus, TransactionType
from veridian.banking.services.account_service import AccountService
from veridian.banking.services.customer_service import CustomerService
from veridian.banking.services.ledger_service import LedgerService
from veridian.banking.services.transaction_service import TransactionService
from veridian.banking.transaction import InvalidTransactionError


@pytest.fixture
def banking():
    customers = CustomerService()
    accounts = AccountService()
    ledger = LedgerService()
    transactions = TransactionService(accounts, ledger)
    customer = customers.create_customer(
        first_name="Currency", last_name="Guard", email="currency-guard@example.test"
    )
    customer.complete_kyc(verified=True)
    source = accounts.create_account(customer, AccountType.CHECKING, currency="USD")
    destination = accounts.create_account(customer, AccountType.SAVINGS, currency="USD")
    return ledger, transactions, source, destination


def test_deposit_currency_mismatch_fails_without_mutating_account_or_ledger(banking):
    ledger, transactions, _, destination = banking
    transaction = transactions.create_transaction(
        tx_type=TransactionType.DEPOSIT,
        amount=Decimal("25.00"),
        idempotency_key="eur-deposit-to-usd",
        dest_account_id=destination.id,
        currency="EUR",
    )

    with pytest.raises(InvalidTransactionError, match="currency does not match"):
        transactions.process_transaction(transaction)

    assert transaction.status == TransactionStatus.FAILED
    assert destination.balance == Decimal("0.00")
    assert destination.available_balance == Decimal("0.00")
    assert ledger.global_chain.total_entries == 0


def test_transfer_currency_mismatch_fails_without_mutating_either_account(banking):
    ledger, transactions, source, destination = banking
    transaction = transactions.create_transaction(
        tx_type=TransactionType.INTERNAL_TRANSFER,
        amount=Decimal("25.00"),
        idempotency_key="eur-transfer-between-usd",
        source_account_id=source.id,
        dest_account_id=destination.id,
        currency="EUR",
    )

    with pytest.raises(InvalidTransactionError, match="currency does not match"):
        transactions.process_transaction(transaction)

    assert transaction.status == TransactionStatus.FAILED
    assert source.balance == Decimal("0.00")
    assert destination.balance == Decimal("0.00")
    assert ledger.global_chain.total_entries == 0


def test_withdrawal_currency_mismatch_fails_without_mutating_account(banking):
    ledger, transactions, source, _ = banking
    funding = transactions.create_transaction(
        tx_type=TransactionType.DEPOSIT,
        amount=Decimal("50.00"),
        idempotency_key="fund-usd-account",
        dest_account_id=source.id,
        currency="USD",
    )
    transactions.process_transaction(funding)
    before = source.balance
    entries_before = ledger.global_chain.total_entries

    withdrawal = transactions.create_transaction(
        tx_type=TransactionType.WITHDRAWAL,
        amount=Decimal("10.00"),
        idempotency_key="eur-withdrawal-from-usd",
        source_account_id=source.id,
        currency="EUR",
    )

    with pytest.raises(InvalidTransactionError, match="currency does not match"):
        transactions.process_transaction(withdrawal)

    assert withdrawal.status == TransactionStatus.FAILED
    assert source.balance == before
    assert ledger.global_chain.total_entries == entries_before

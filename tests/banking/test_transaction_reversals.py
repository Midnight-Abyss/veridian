"""Regression tests for transaction reversal lifecycle."""

from decimal import Decimal

import pytest

from veridian.banking.account import InsufficientFundsError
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
        first_name="Rhea", last_name="Tester", email="rhea.reversal@example.test"
    )
    customer.complete_kyc(verified=True)
    source = accounts.create_account(customer, AccountType.CHECKING)
    destination = accounts.create_account(customer, AccountType.SAVINGS)
    return accounts, ledger, transactions, source, destination


def _deposit(transactions, account, key, amount):
    tx = transactions.create_transaction(
        tx_type=TransactionType.DEPOSIT,
        amount=Decimal(amount),
        idempotency_key=key,
        dest_account_id=account.id,
    )
    return transactions.process_transaction(tx)


def test_transfer_reversal_completes_and_marks_original_with_reversal_id(banking):
    _accounts, ledger, transactions, source, destination = banking
    _deposit(transactions, source, "fund-source", "100.00")
    transfer = transactions.create_transaction(
        tx_type=TransactionType.INTERNAL_TRANSFER,
        amount=Decimal("30.00"),
        idempotency_key="transfer",
        source_account_id=source.id,
        dest_account_id=destination.id,
    )
    transactions.process_transaction(transfer)

    reversal = transactions.reverse_transaction(transfer.id, "reverse-transfer")

    assert reversal.status == TransactionStatus.COMPLETED
    assert reversal.type == TransactionType.REVERSAL
    assert transfer.status == TransactionStatus.REVERSED
    assert transfer.reversal_transaction_id == reversal.id
    assert source.balance == Decimal("100.00")
    assert destination.balance == Decimal("0.00")
    assert ledger.verify_double_entry(reversal.id)


def test_deposit_reversal_debits_the_original_destination_account(banking):
    _, _, transactions, source, _ = banking
    deposit = _deposit(transactions, source, "deposit", "45.00")

    reversal = transactions.reverse_transaction(deposit.id, "reverse-deposit")

    assert reversal.status == TransactionStatus.COMPLETED
    assert reversal.source_account_id == source.id
    assert reversal.dest_account_id is None
    assert deposit.status == TransactionStatus.REVERSED
    assert deposit.reversal_transaction_id == reversal.id
    assert source.balance == Decimal("0.00")


def test_failed_reversal_does_not_mark_original_transaction_reversed(banking):
    _, _, transactions, source, _ = banking
    deposit = _deposit(transactions, source, "deposit-funds", "100.00")
    withdrawal = transactions.create_transaction(
        tx_type=TransactionType.WITHDRAWAL,
        amount=Decimal("80.00"),
        idempotency_key="spend-funds",
        source_account_id=source.id,
    )
    transactions.process_transaction(withdrawal)

    with pytest.raises(InsufficientFundsError):
        transactions.reverse_transaction(deposit.id, "reverse-unavailable-funds")

    assert deposit.status == TransactionStatus.COMPLETED
    assert deposit.reversal_transaction_id is None
    assert source.balance == Decimal("20.00")
    failed_reversal = transactions.get_transaction_by_idempotency_key(
        "reverse-unavailable-funds", tenant_id=deposit.tenant_id
    )
    assert failed_reversal is not None
    assert failed_reversal.status == TransactionStatus.FAILED


def test_reversal_cannot_be_applied_twice(banking):
    _, _, transactions, source, _ = banking
    deposit = _deposit(transactions, source, "deposit-once", "10.00")
    transactions.reverse_transaction(deposit.id, "reverse-once")

    with pytest.raises(InvalidTransactionError, match="cannot be reversed"):
        transactions.reverse_transaction(deposit.id, "reverse-twice")


def test_fraud_flagged_unposted_transaction_cannot_be_reversed(banking):
    _, _, transactions, source, destination = banking
    flagged = transactions.create_transaction(
        tx_type=TransactionType.INTERNAL_TRANSFER,
        amount=Decimal("25.00"),
        idempotency_key="flagged-transfer",
        source_account_id=source.id,
        dest_account_id=destination.id,
    )
    flagged.flag_fraud(0.95, "block", "High-risk transfer")

    with pytest.raises(InvalidTransactionError, match="cannot be reversed"):
        transactions.reverse_transaction(flagged.id, "reverse-flagged-transfer")

    assert flagged.status == TransactionStatus.FLAGGED_FRAUD
    assert source.balance == Decimal("0.00")
    assert destination.balance == Decimal("0.00")

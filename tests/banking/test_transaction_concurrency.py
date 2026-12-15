"""Concurrency regression tests for transaction state transitions."""

from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal
from threading import Barrier

import pytest

from veridian.banking.enums import AccountType, TransactionStatus, TransactionType
from veridian.banking.services.account_service import AccountService
from veridian.banking.services.customer_service import CustomerService
from veridian.banking.services.ledger_service import LedgerService
from veridian.banking.services.transaction_service import TransactionService
from veridian.banking.transaction import InvalidTransactionError


def test_concurrent_processing_of_same_transaction_posts_once():
    customers = CustomerService()
    accounts = AccountService()
    transactions = TransactionService(accounts, LedgerService())
    customer = customers.create_customer(
        first_name="Concurrent", last_name="Posting", email="concurrent-post@example.test"
    )
    customer.complete_kyc(verified=True)
    account = accounts.create_account(customer, AccountType.CHECKING)
    transaction = transactions.create_transaction(
        tx_type=TransactionType.DEPOSIT,
        amount=Decimal("75.00"),
        idempotency_key="concurrent-post",
        dest_account_id=account.id,
    )

    barrier = Barrier(2)

    def process():
        barrier.wait(timeout=5)
        return transactions.process_transaction(transaction)

    with ThreadPoolExecutor(max_workers=2) as executor:
        futures = [executor.submit(process) for _ in range(2)]
        outcomes = []
        errors = []
        for future in futures:
            try:
                outcomes.append(future.result(timeout=10))
            except InvalidTransactionError as exc:
                errors.append(exc)

    assert len(outcomes) == 1
    assert len(errors) == 1
    assert outcomes[0].status == TransactionStatus.COMPLETED
    assert transaction.status == TransactionStatus.COMPLETED
    assert account.balance == Decimal("75.00")

"""Regression tests for currency-aware global reconciliation."""

from decimal import Decimal

import pytest

from veridian.banking.enums import AccountType, TransactionType
from veridian.banking.services.account_service import AccountService
from veridian.banking.services.customer_service import CustomerService
from veridian.banking.services.ledger_service import LedgerService
from veridian.banking.services.reconciliation_service import ReconciliationEngine
from veridian.banking.services.transaction_service import TransactionService


@pytest.fixture
def services():
    customer_svc = CustomerService()
    account_svc = AccountService()
    ledger_svc = LedgerService()
    tx_svc = TransactionService(account_svc, ledger_svc)
    engine = ReconciliationEngine(ledger_svc, account_svc, tx_svc)
    return customer_svc, account_svc, ledger_svc, tx_svc, engine


@pytest.fixture
def funded_account(services):
    customer_svc, account_svc, _ledger_svc, tx_svc, _engine = services
    customer = customer_svc.create_customer(
        first_name="Bob", last_name="Builder", email="bob-reconcile@example.test"
    )
    customer.complete_kyc(verified=True)
    account = account_svc.create_account(customer, AccountType.CHECKING)
    transaction = tx_svc.create_transaction(
        tx_type=TransactionType.DEPOSIT,
        amount=Decimal("1000.00"),
        idempotency_key="reconcile-currency-fixture",
        dest_account_id=account.id,
    )
    tx_svc.process_transaction(transaction)
    return account, transaction


def test_global_reconciliation_keeps_currency_totals_separate(services):
    customer_svc, account_svc, _ledger, tx_svc, engine = services
    customer = customer_svc.create_customer(
        first_name="Multi", last_name="Currency", email="multi-currency@example.test"
    )
    customer.complete_kyc(verified=True)
    usd = account_svc.create_account(customer, AccountType.CHECKING, currency="USD")
    eur = account_svc.create_account(customer, AccountType.SAVINGS, currency="EUR")

    for account, currency, amount, key in (
        (usd, "USD", Decimal("100.00"), "reconcile-usd-deposit"),
        (eur, "EUR", Decimal("50.00"), "reconcile-eur-deposit"),
    ):
        transaction = tx_svc.create_transaction(
            tx_type=TransactionType.DEPOSIT,
            amount=amount,
            idempotency_key=key,
            dest_account_id=account.id,
            currency=currency,
        )
        tx_svc.process_transaction(transaction)

    result = engine.reconcile_all()

    assert result.is_balanced is True
    assert result.currency_totals == {
        "EUR": {"debits": "0.00", "credits": "50.00"},
        "USD": {"debits": "0.00", "credits": "100.00"},
    }
    assert result.account_balances[usd.id]["difference"] == "0.00"
    assert result.account_balances[eur.id]["difference"] == "0.00"


def test_global_reconciliation_detects_account_balance_drift(services, funded_account):
    _, _, _, _, engine = services
    account, _ = funded_account
    account.balance += Decimal("1.00")

    result = engine.reconcile_all()

    assert result.is_balanced is False
    assert any(
        discrepancy["type"] == "balance_mismatch"
        and discrepancy["account_id"] == account.id
        for discrepancy in result.discrepancies
    )


def test_global_reconciliation_detects_account_currency_tampering(services, funded_account):
    _, _, ledger, _, engine = services
    account, _ = funded_account
    ledger.global_chain.entries[0].currency = "EUR"

    result = engine.reconcile_all()

    assert result.is_balanced is False
    assert any(
        discrepancy["type"] == "global_chain_integrity_failure"
        for discrepancy in result.discrepancies
    )
    assert any(
        discrepancy["type"] == "account_currency_mismatch"
        and discrepancy["account_id"] == account.id
        for discrepancy in result.discrepancies
    )


def test_global_reconciliation_detects_account_chain_tampering(services, funded_account):
    _, _, ledger, _, engine = services
    account, _ = funded_account
    ledger.get_chain(account.id).entries[0].currency = "EUR"

    result = engine.reconcile_all()

    assert result.is_balanced is False
    assert any(
        discrepancy["type"] == "account_chain_integrity_failure"
        and discrepancy["account_id"] == account.id
        for discrepancy in result.discrepancies
    )

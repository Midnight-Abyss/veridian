import pytest
from decimal import Decimal
from veridian.banking.enums import AccountType, TransactionType
from veridian.banking.services.account_service import AccountService, InvalidAccountOperationError
from veridian.banking.services.customer_service import CustomerService
from veridian.banking.services.ledger_service import LedgerService
from veridian.banking.services.transaction_service import TransactionService
from veridian.banking.account import InsufficientFundsError

@pytest.fixture
def setup_services():
    customer_svc = CustomerService()
    account_svc = AccountService()
    ledger_svc = LedgerService()
    tx_svc = TransactionService(account_svc, ledger_svc)
    return customer_svc, account_svc, ledger_svc, tx_svc

def test_create_account_success(setup_services):
    customer_svc, account_svc, _, _ = setup_services
    customer = customer_svc.create_customer(first_name="Alice", last_name="Smith", email="alice@example.com")
    customer.complete_kyc(verified=True)
    account = account_svc.create_account(customer, AccountType.CHECKING)
    assert account.id is not None
    assert account.type == AccountType.CHECKING
    assert account.balance == Decimal("0.00")

def test_create_account_without_kyc_fails(setup_services):
    customer_svc, account_svc, _, _ = setup_services
    customer = customer_svc.create_customer(first_name="Bob", last_name="NoKYC", email="bob@example.com")
    with pytest.raises(InvalidAccountOperationError):
        account_svc.create_account(customer, AccountType.SAVINGS)

def test_deposit_updates_balance(setup_services):
    customer_svc, account_svc, ledger_svc, tx_svc = setup_services
    cust = customer_svc.create_customer(first_name="Carol", last_name="Doe", email="carol@example.com")
    cust.complete_kyc(verified=True)
    acct = account_svc.create_account(cust, AccountType.CHECKING)
    tx = tx_svc.create_transaction(
        tx_type=TransactionType.DEPOSIT,
        amount=Decimal("500.00"),
        idempotency_key="dep-1",
        dest_account_id=acct.id,
    )
    tx_svc.process_transaction(tx)
    refreshed = account_svc.get_account(acct.id)
    assert refreshed.balance == Decimal("500.00")

def test_withdraw_insufficient_funds(setup_services):
    customer_svc, account_svc, ledger_svc, tx_svc = setup_services
    cust = customer_svc.create_customer(first_name="Dave", last_name="Poor", email="dave@example.com")
    cust.complete_kyc(verified=True)
    acct = account_svc.create_account(cust, AccountType.CHECKING)
    tx = tx_svc.create_transaction(
        tx_type=TransactionType.WITHDRAWAL,
        amount=Decimal("100.00"),
        idempotency_key="wid-1",
        source_account_id=acct.id,
    )
    with pytest.raises(InsufficientFundsError):
        tx_svc.process_transaction(tx)

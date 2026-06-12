from decimal import Decimal

import pytest

from veridian.banking.account import Account
from veridian.banking.customer import Customer
from veridian.banking.enums import AccountType, TransactionType
from veridian.banking.services.account_service import AccountService
from veridian.banking.services.compliance_service import ComplianceService
from veridian.banking.services.customer_service import CustomerService
from veridian.banking.services.fraud_integration import FraudIntegrationService
from veridian.banking.services.ledger_service import LedgerService
from veridian.banking.services.payment_service import PaymentService
from veridian.banking.services.transaction_service import TransactionService


@pytest.fixture
def services():
    account_svc = AccountService()
    ledger_svc = LedgerService()
    txn_svc = TransactionService(account_svc, ledger_svc)
    payment_svc = PaymentService(account_svc, txn_svc, ledger_svc)
    compliance_svc = ComplianceService()
    fraud_svc = FraudIntegrationService()
    customer_svc = CustomerService()
    return {
        "account": account_svc,
        "transaction": txn_svc,
        "payment": payment_svc,
        "compliance": compliance_svc,
        "fraud": fraud_svc,
        "customer": customer_svc,
    }

def test_full_flow(services):
    cust_svc = services["customer"]
    acct_svc = services["account"]
    txn_svc = services["transaction"]
    pay_svc = services["payment"]
    comp_svc = services["compliance"]
    fraud_svc = services["fraud"]

    # create two customers
    cust1 = cust_svc.create_customer(first_name="John", last_name="Doe", email="john@example.com")
    cust2 = cust_svc.create_customer(first_name="Jane", last_name="Doe", email="jane@example.com")
    # complete KYC — required before opening accounts
    cust1.complete_kyc(verified=True)
    cust2.complete_kyc(verified=True)
    # create accounts for each
    acc1 = acct_svc.create_account(customer=cust1, account_type=AccountType.CHECKING)
    acc2 = acct_svc.create_account(customer=cust2, account_type=AccountType.CHECKING)

    # deposit into acc1
    deposit_tx = txn_svc.create_transaction(
        tx_type=TransactionType.DEPOSIT,
        amount=Decimal('1000.00'),
        idempotency_key='dep1',
        dest_account_id=acc1.id,
    )
    txn_svc.process_transaction(deposit_tx)
    assert acc1.balance == Decimal('1000.00')

    # internal transfer from acc1 to acc2
    transfer_tx = txn_svc.create_transaction(
        tx_type=TransactionType.INTERNAL_TRANSFER,
        amount=Decimal('250.00'),
        idempotency_key='tr1',
        source_account_id=acc1.id,
        dest_account_id=acc2.id,
    )
    txn_svc.process_transaction(transfer_tx)
    assert acc1.balance == Decimal('750.00')
    assert acc2.balance == Decimal('250.00')

    # outbound payment from acc2 using withdraw
    payment_tx = pay_svc.withdraw(
        source_account_id=acc2.id,
        amount=Decimal('100.00'),
        currency='USD',
        description='ExternalBeneficiary',
        idempotency_key='pay1',
    )
    assert acc2.balance == Decimal('150.00')

    # compliance check passes
    result = comp_svc.screen_transaction(payment_tx)
    assert result is not None

    # fraud check (mock returns 'clean')
    assert fraud_svc.evaluate(payment_tx) == 'clean'

    # reversal: create a reversal record — type check only (reversal processing is handled separately)
    rev_tx = txn_svc.create_transaction(
        tx_type=TransactionType.REVERSAL,
        amount=Decimal('250.00'),
        idempotency_key='rev1',
        source_account_id=acc1.id,
        dest_account_id=acc2.id,
    )
    assert rev_tx.type == TransactionType.REVERSAL

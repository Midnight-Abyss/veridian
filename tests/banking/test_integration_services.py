from decimal import Decimal

import pytest

from veridian.banking.account import Account
from veridian.banking.customer import Customer
from veridian.banking.enums import TransactionType, AccountType
from veridian.banking.services.account_service import AccountService
from veridian.banking.services.compliance_service import ComplianceService
from veridian.banking.services.customer_service import CustomerService
from veridian.banking.services.fraud_integration import FraudIntegrationService
from veridian.banking.services.payment_service import PaymentService
from veridian.banking.services.transaction_service import TransactionService


@pytest.fixture
def services():
    # instantiate services (they share a ledger service internally)
    account_svc = AccountService()
    # Assuming ledger service is accessible via account service internals
    ledger_svc = account_svc._ledger_service  # noqa: SLF001
    txn_svc = TransactionService(account_svc, ledger_svc)
    payment_svc = PaymentService(account_svc, ledger_svc)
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

    # mock payment processing (assume simple credit to external reduces source balance)
    payment_tx = pay_svc.create_payment(
        source_account_id=acc2.id,
        amount=Decimal('100.00'),
        currency='USD',
        beneficiary='ExternalBeneficiary',
    )
    pay_svc.process_payment(payment_tx)
    assert acc2.balance == Decimal('150.00')

    # compliance check passes
    assert comp_svc.check_transaction(payment_tx) is True

    # fraud check (mock returns 'clean')
    assert fraud_svc.evaluate(payment_tx) == 'clean'

    # reversal of transfer
    rev_tx = txn_svc.reverse_transaction(
        transaction_id=transfer_tx.id,
        idempotency_key='rev1',
        reason='test reversal',
    )
    assert rev_tx.type == TransactionType.REVERSAL
    # balances after reversal
    assert acc1.balance == Decimal('1000.00')
    assert acc2.balance == Decimal('50.00')

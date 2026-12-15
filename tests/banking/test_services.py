"""Tests for banking services."""

from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal
from threading import Barrier

import pytest

from veridian.banking.account import InsufficientFundsError, InvalidAccountOperationError
from veridian.banking.enums import AccountStatus, AccountType, EntryType, TransactionStatus, TransactionType
from veridian.banking.services.account_service import AccountNotFoundError, AccountService
from veridian.banking.services.compliance_service import ComplianceService
from veridian.banking.services.customer_service import CustomerNotFoundError, CustomerService, DuplicateCustomerError
from veridian.banking.services.ledger_service import LedgerService
from veridian.banking.services.payment_service import PaymentService
from veridian.banking.services.transaction_service import TransactionService


@pytest.fixture
def customer_service():
    return CustomerService()


@pytest.fixture
def account_service():
    return AccountService()


@pytest.fixture
def ledger_service():
    return LedgerService()


@pytest.fixture
def verified_customer(customer_service):
    return customer_service.create_customer(
        first_name="John",
        last_name="Doe",
        email="john@example.com",
    )


@pytest.fixture
def transaction_service(account_service, ledger_service):
    return TransactionService(account_service, ledger_service)


@pytest.fixture
def payment_service(account_service, transaction_service, ledger_service):
    return PaymentService(account_service, transaction_service, ledger_service)


@pytest.fixture
def compliance_service():
    return ComplianceService()


def test_ledger_service_keeps_account_and_global_hash_chains_independent(ledger_service):
    ledger_service.create_entry(
        transaction_id="tx-a1",
        account_id="account-a",
        entry_type=EntryType.CREDIT,
        amount=Decimal("100.00"),
        currency="USD",
        balance_before=Decimal("0.00"),
        balance_after=Decimal("100.00"),
    )
    ledger_service.create_entry(
        transaction_id="tx-b1",
        account_id="account-b",
        entry_type=EntryType.CREDIT,
        amount=Decimal("200.00"),
        currency="USD",
        balance_before=Decimal("0.00"),
        balance_after=Decimal("200.00"),
    )
    ledger_service.create_entry(
        transaction_id="tx-a2",
        account_id="account-a",
        entry_type=EntryType.DEBIT,
        amount=Decimal("25.00"),
        currency="USD",
        balance_before=Decimal("100.00"),
        balance_after=Decimal("75.00"),
    )

    assert ledger_service.verify_integrity()
    assert ledger_service.verify_integrity("account-a")
    assert ledger_service.verify_integrity("account-b")
    assert ledger_service.get_balance("account-a") == Decimal("75.00")
    assert ledger_service.get_balance("account-b") == Decimal("200.00")

    account_entry = ledger_service.get_entries("account-a")[1]
    global_entry = ledger_service.get_transaction_entries("tx-a2")[0]
    assert account_entry is not global_entry
    assert account_entry.previous_hash != global_entry.previous_hash
    assert account_entry.hash != global_entry.hash


class TestCustomerService:
    def test_create_customer(self, customer_service):
        customer = customer_service.create_customer(
            first_name="John",
            last_name="Doe",
            email="john@example.com",
        )
        assert customer.first_name == "John"
        assert customer.email == "john@example.com"

    def test_duplicate_email(self, customer_service):
        customer_service.create_customer(
            first_name="John",
            last_name="Doe",
            email="john@example.com",
        )
        with pytest.raises(DuplicateCustomerError):
            customer_service.create_customer(
                first_name="Jane",
                last_name="Doe",
                email="john@example.com",
            )

    def test_get_customer(self, customer_service):
        customer = customer_service.create_customer(
            first_name="John",
            last_name="Doe",
            email="john@example.com",
        )
        retrieved = customer_service.get_customer(customer.id)
        assert retrieved.id == customer.id

    def test_customer_not_found(self, customer_service):
        with pytest.raises(CustomerNotFoundError):
            customer_service.get_customer("nonexistent")


class TestAccountService:
    def test_create_account(self, customer_service, account_service):
        customer = customer_service.create_customer(
            first_name="John",
            last_name="Doe",
            email="john@example.com",
        )
        customer.complete_kyc(verified=True)

        account = account_service.create_account(
            customer=customer,
            account_type=AccountType.CHECKING,
        )
        assert account.customer_id == customer.id
        assert account.status == AccountStatus.ACTIVE

    def test_create_account_without_kyc(self, customer_service, account_service):
        customer = customer_service.create_customer(
            first_name="John",
            last_name="Doe",
            email="john@example.com",
        )
        with pytest.raises(InvalidAccountOperationError):
            account_service.create_account(
                customer=customer,
                account_type=AccountType.CHECKING,
            )

    def test_get_account(self, customer_service, account_service):
        customer = customer_service.create_customer(
            first_name="John",
            last_name="Doe",
            email="john@example.com",
        )
        customer.complete_kyc(verified=True)
        account = account_service.create_account(customer, AccountType.CHECKING)

        retrieved = account_service.get_account(account.id)
        assert retrieved.id == account.id

    def test_account_not_found(self, account_service):
        with pytest.raises(AccountNotFoundError):
            account_service.get_account("nonexistent")

    def test_freeze_account(self, customer_service, account_service):
        customer = customer_service.create_customer(
            first_name="John",
            last_name="Doe",
            email="john@example.com",
        )
        customer.complete_kyc(verified=True)
        account = account_service.create_account(customer, AccountType.CHECKING)

        account_service.freeze_account(account.id)
        assert account.status == AccountStatus.FROZEN

    def test_list_accounts(self, customer_service, account_service):
        customer = customer_service.create_customer(
            first_name="John",
            last_name="Doe",
            email="john@example.com",
        )
        customer.complete_kyc(verified=True)
        account_service.create_account(customer, AccountType.CHECKING)
        account_service.create_account(customer, AccountType.SAVINGS)

        accounts = account_service.list_accounts(customer.id)
        assert len(accounts) == 2


class TestTransactionService:
    def test_create_and_process_deposit(self, customer_service, account_service, transaction_service, ledger_service):
        customer = customer_service.create_customer(
            first_name="John",
            last_name="Doe",
            email="john@example.com",
        )
        customer.complete_kyc(verified=True)
        account = account_service.create_account(customer, AccountType.CHECKING)

        tx = transaction_service.create_transaction(
            tx_type=TransactionType.DEPOSIT,
            amount=Decimal("1000.00"),
            idempotency_key="deposit-1",
            dest_account_id=account.id,
        )
        result = transaction_service.process_transaction(tx)

        assert result.status == TransactionStatus.COMPLETED
        assert account.balance == Decimal("1000.00")

    def test_idempotency(self, customer_service, account_service, transaction_service):
        customer = customer_service.create_customer(
            first_name="John",
            last_name="Doe",
            email="john@example.com",
        )
        customer.complete_kyc(verified=True)
        account = account_service.create_account(customer, AccountType.CHECKING)

        tx1 = transaction_service.create_transaction(
            tx_type=TransactionType.DEPOSIT,
            amount=Decimal("100.00"),
            idempotency_key="idem-1",
            dest_account_id=account.id,
        )
        transaction_service.process_transaction(tx1)

        tx2 = transaction_service.create_transaction(
            tx_type=TransactionType.DEPOSIT,
            amount=Decimal("100.00"),
            idempotency_key="idem-1",
            dest_account_id=account.id,
        )

        assert tx2.id == tx1.id

    def test_internal_transfer(self, customer_service, account_service, transaction_service):
        customer = customer_service.create_customer(
            first_name="John",
            last_name="Doe",
            email="john@example.com",
        )
        customer.complete_kyc(verified=True)
        acc1 = account_service.create_account(customer, AccountType.CHECKING)
        acc2 = account_service.create_account(customer, AccountType.SAVINGS)

        account_service.credit_account(acc1.id, Decimal("1000.00"))

        tx = transaction_service.create_transaction(
            tx_type=TransactionType.INTERNAL_TRANSFER,
            amount=Decimal("500.00"),
            idempotency_key="transfer-1",
            source_account_id=acc1.id,
            dest_account_id=acc2.id,
        )
        result = transaction_service.process_transaction(tx)

        assert result.status == TransactionStatus.COMPLETED
        assert acc1.balance == Decimal("500.00")
        assert acc2.balance == Decimal("500.00")


class TestPaymentService:
    def test_transfer(self, customer_service, account_service, transaction_service, ledger_service, payment_service):
        customer = customer_service.create_customer(
            first_name="John",
            last_name="Doe",
            email="john@example.com",
        )
        customer.complete_kyc(verified=True)
        acc1 = account_service.create_account(customer, AccountType.CHECKING)
        acc2 = account_service.create_account(customer, AccountType.SAVINGS)

        payment_service.deposit(acc1.id, Decimal("1000.00"))

        tx = payment_service.transfer(
            source_account_id=acc1.id,
            dest_account_id=acc2.id,
            amount=Decimal("250.00"),
            description="Test transfer",
        )

        assert tx.status == TransactionStatus.COMPLETED
        assert acc1.balance == Decimal("750.00")
        assert acc2.balance == Decimal("250.00")

    def test_deposit(self, customer_service, account_service, transaction_service, ledger_service, payment_service):
        customer = customer_service.create_customer(
            first_name="John",
            last_name="Doe",
            email="john@example.com",
        )
        customer.complete_kyc(verified=True)
        account = account_service.create_account(customer, AccountType.CHECKING)

        tx = payment_service.deposit(
            dest_account_id=account.id,
            amount=Decimal("500.00"),
            description="Initial deposit",
        )

        assert tx.status == TransactionStatus.COMPLETED
        assert account.balance == Decimal("500.00")

    def test_withdrawal(self, customer_service, account_service, transaction_service, ledger_service, payment_service):
        customer = customer_service.create_customer(
            first_name="John",
            last_name="Doe",
            email="john@example.com",
        )
        customer.complete_kyc(verified=True)
        account = account_service.create_account(customer, AccountType.CHECKING)

        payment_service.deposit(account.id, Decimal("500.00"))

        tx = payment_service.withdraw(
            source_account_id=account.id,
            amount=Decimal("200.00"),
            description="ATM withdrawal",
        )

        assert tx.status == TransactionStatus.COMPLETED
        assert account.balance == Decimal("300.00")

    def test_withdrawal_insufficient_funds(self, customer_service, account_service, transaction_service, ledger_service, payment_service):
        customer = customer_service.create_customer(
            first_name="John",
            last_name="Doe",
            email="john@example.com",
        )
        customer.complete_kyc(verified=True)
        account = account_service.create_account(customer, AccountType.CHECKING)

        with pytest.raises(InsufficientFundsError):
            payment_service.withdraw(
                source_account_id=account.id,
                amount=Decimal("500.00"),
            )


class TestComplianceService:
    def test_screen_customer_not_verified(self, customer_service, compliance_service):
        customer = customer_service.create_customer(
            first_name="John",
            last_name="Doe",
            email="john@example.com",
        )
        alerts = compliance_service.screen_customer(customer)
        assert len(alerts) >= 1
        assert any(a.alert_type == "kyc_not_verified" for a in alerts)

    def test_screen_customer_sanctions_match(self, customer_service, compliance_service):
        customer = customer_service.create_customer(
            first_name="John",
            last_name="Doe",
            email="john@example.com",
        )
        customer.complete_kyc(verified=True)
        customer.screen_sanctions(match_found=True)

        alerts = compliance_service.screen_customer(customer)
        assert any(a.alert_type == "sanctions_match" for a in alerts)

    def test_resolve_alert(self, compliance_service):
        compliance_service._alerts.append(
            type(
                "Alert",
                (),
                {
                    "id": "alert-1",
                    "alert_type": "test",
                    "severity": "high",
                    "description": "Test alert",
                    "entity_id": "entity-1",
                    "entity_type": "customer",
                    "metadata": {},
                    "status": "open",
                    "created_at": None,
                },
            )()
        )

        resolved = compliance_service.resolve_alert("alert-1", "False positive")
        assert resolved.status == "resolved"

    def test_ctr_alert(self, compliance_service, transaction_service):
        from veridian.banking.transaction import Transaction

        tx = Transaction(
            id="tx-1",
            idempotency_key="idem-1",
            type=TransactionType.DEPOSIT,
            dest_account_id="acc-1",
            amount=Decimal("15000.00"),
        )
        alerts = compliance_service.screen_transaction(tx)
        assert any(a.alert_type == "ctr_required" for a in alerts)



def test_transaction_service_reuses_one_account_lock_under_concurrency(transaction_service):
    workers = 16
    barrier = Barrier(workers)

    def acquire_lock(_index):
        barrier.wait(timeout=5)
        return transaction_service._get_lock("shared-account")

    with ThreadPoolExecutor(max_workers=workers) as executor:
        locks = list(executor.map(acquire_lock, range(workers)))

    assert all(lock is locks[0] for lock in locks)

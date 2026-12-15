"""Tests for banking domain models."""

from datetime import datetime, timezone
from decimal import Decimal

import pytest

from veridian.banking.account import (
    Account,
    AccountClosedError,
    AccountFrozenError,
    DailyWithdrawalLimitError,
    InsufficientFundsError,
    InvalidAccountOperationError,
)
from veridian.banking.customer import Customer, KYCStatus, RiskRating
from veridian.banking.enums import AccountStatus, AccountType, EntryType, TransactionStatus, TransactionType
from veridian.banking.ledger import LedgerChain, LedgerEntry
from veridian.banking.transaction import InvalidTransactionError, Transaction


class TestAccount:
    def test_create_account(self):
        account = Account(
            id="test-id",
            customer_id="cust-1",
            account_number="1234567890",
            type=AccountType.CHECKING,
            status=AccountStatus.ACTIVE,
        )
        assert account.balance == Decimal("0.00")
        assert account.available_balance == Decimal("0.00")
        assert account.status == AccountStatus.ACTIVE

    def test_generate_account_number(self):
        number = Account.generate_account_number()
        assert len(number) == 10
        assert number.isdigit()

    def test_credit(self):
        account = Account(
            id="test-id",
            customer_id="cust-1",
            account_number="1234567890",
            type=AccountType.CHECKING,
            status=AccountStatus.ACTIVE,
        )
        account.credit(Decimal("100.00"))
        assert account.balance == Decimal("100.00")
        assert account.available_balance == Decimal("100.00")

    def test_debit(self):
        account = Account(
            id="test-id",
            customer_id="cust-1",
            account_number="1234567890",
            type=AccountType.CHECKING,
            status=AccountStatus.ACTIVE,
        )
        account.credit(Decimal("100.00"))
        account.debit(Decimal("50.00"))
        assert account.balance == Decimal("50.00")
        assert account.available_balance == Decimal("50.00")

    def test_debit_enforces_remaining_daily_withdrawal_limit(self):
        account = Account(
            id="test-id",
            customer_id="cust-1",
            account_number="1234567890",
            type=AccountType.CHECKING,
            status=AccountStatus.ACTIVE,
            balance=Decimal("100.00"),
            available_balance=Decimal("100.00"),
            daily_withdrawal_limit=Decimal("75.00"),
            daily_withdrawn=Decimal("20.00"),
        )
        with pytest.raises(DailyWithdrawalLimitError, match="Daily withdrawal limit exceeded"):
            account.debit(Decimal("56.00"))
        assert account.balance == Decimal("100.00")
        assert account.available_balance == Decimal("100.00")
        assert account.daily_withdrawn == Decimal("20.00")

    def test_debit_allows_exact_remaining_daily_limit(self):
        account = Account(
            id="test-id",
            customer_id="cust-1",
            account_number="1234567890",
            type=AccountType.CHECKING,
            status=AccountStatus.ACTIVE,
            balance=Decimal("100.00"),
            available_balance=Decimal("100.00"),
            daily_withdrawal_limit=Decimal("75.00"),
            daily_withdrawn=Decimal("20.00"),
        )
        account.debit(Decimal("55.00"))
        assert account.balance == Decimal("45.00")
        assert account.daily_withdrawn == Decimal("75.00")

    def test_debit_insufficient_funds(self):
        account = Account(
            id="test-id",
            customer_id="cust-1",
            account_number="1234567890",
            type=AccountType.CHECKING,
            status=AccountStatus.ACTIVE,
        )
        with pytest.raises(InsufficientFundsError):
            account.debit(Decimal("50.00"))

    def test_debit_with_overdraft(self):
        account = Account(
            id="test-id",
            customer_id="cust-1",
            account_number="1234567890",
            type=AccountType.CHECKING,
            status=AccountStatus.ACTIVE,
            overdraft_limit=Decimal("500.00"),
        )
        account.debit(Decimal("100.00"))
        assert account.balance == Decimal("-100.00")

    def test_frozen_account_rejects_debit(self):
        account = Account(
            id="test-id",
            customer_id="cust-1",
            account_number="1234567890",
            type=AccountType.CHECKING,
            status=AccountStatus.FROZEN,
        )
        with pytest.raises(AccountFrozenError):
            account.debit(Decimal("10.00"))

    def test_frozen_account_rejects_credit(self):
        account = Account(
            id="test-id",
            customer_id="cust-1",
            account_number="1234567890",
            type=AccountType.CHECKING,
            status=AccountStatus.FROZEN,
        )
        with pytest.raises(AccountFrozenError):
            account.credit(Decimal("10.00"))

    def test_freeze_and_unfreeze(self):
        account = Account(
            id="test-id",
            customer_id="cust-1",
            account_number="1234567890",
            type=AccountType.CHECKING,
            status=AccountStatus.ACTIVE,
        )
        account.freeze("suspicious activity")
        assert account.status == AccountStatus.FROZEN
        assert account.frozen_at is not None

        account.unfreeze()
        assert account.status == AccountStatus.ACTIVE
        assert account.frozen_at is None

    def test_close_account_with_balance(self):
        account = Account(
            id="test-id",
            customer_id="cust-1",
            account_number="1234567890",
            type=AccountType.CHECKING,
            status=AccountStatus.ACTIVE,
        )
        account.credit(Decimal("100.00"))
        with pytest.raises(InvalidAccountOperationError):
            account.close()

    def test_close_account_zero_balance(self):
        account = Account(
            id="test-id",
            customer_id="cust-1",
            account_number="1234567890",
            type=AccountType.CHECKING,
            status=AccountStatus.ACTIVE,
        )
        account.close()
        assert account.status == AccountStatus.CLOSED
        assert account.closed_at is not None

    def test_closed_account_rejects_operations(self):
        account = Account(
            id="test-id",
            customer_id="cust-1",
            account_number="1234567890",
            type=AccountType.CHECKING,
            status=AccountStatus.CLOSED,
            closed_at=datetime.now(timezone.utc),
        )
        with pytest.raises(AccountClosedError):
            account.credit(Decimal("10.00"))

    def test_apply_interest(self):
        account = Account(
            id="test-id",
            customer_id="cust-1",
            account_number="1234567890",
            type=AccountType.SAVINGS,
            status=AccountStatus.ACTIVE,
            interest_rate=Decimal("5.00"),
        )
        account.credit(Decimal("1000.00"))
        interest = account.apply_interest()
        assert interest == Decimal("50.00")
        assert account.balance == Decimal("1050.00")

    @pytest.mark.parametrize(
        "amount",
        [Decimal("NaN"), Decimal("Infinity"), Decimal("-Infinity")],
    )
    def test_credit_and_debit_reject_non_finite_amounts(self, amount):
        account = Account(
            id="test-id",
            customer_id="cust-1",
            account_number="1234567890",
            type=AccountType.CHECKING,
            status=AccountStatus.ACTIVE,
        )
        with pytest.raises(InvalidAccountOperationError, match="finite decimal"):
            account.credit(amount)
        with pytest.raises(InvalidAccountOperationError, match="finite decimal"):
            account.debit(amount)
        assert account.balance == Decimal("0.00")
        assert account.available_balance == Decimal("0.00")

    @pytest.mark.parametrize(
        "limit,withdrawn",
        [
            (Decimal("-1.00"), Decimal("0.00")),
            (Decimal("10.00"), Decimal("-1.00")),
            (Decimal("NaN"), Decimal("0.00")),
            (Decimal("10.00"), Decimal("Infinity")),
        ],
    )
    def test_debit_rejects_corrupt_daily_limit_state(self, limit, withdrawn):
        account = Account(
            id="test-id",
            customer_id="cust-1",
            account_number="1234567890",
            type=AccountType.CHECKING,
            status=AccountStatus.ACTIVE,
            balance=Decimal("100.00"),
            available_balance=Decimal("100.00"),
            daily_withdrawal_limit=limit,
            daily_withdrawn=withdrawn,
        )
        with pytest.raises(InvalidAccountOperationError, match="Daily withdrawal limit state"):
            account.debit(Decimal("1.00"))
        assert account.balance == Decimal("100.00")
        assert account.daily_withdrawn == withdrawn

    def test_invalid_amount(self):
        account = Account(
            id="test-id",
            customer_id="cust-1",
            account_number="1234567890",
            type=AccountType.CHECKING,
            status=AccountStatus.ACTIVE,
        )
        with pytest.raises(InvalidAccountOperationError):
            account.credit(Decimal("-10.00"))

    def test_to_dict(self):
        account = Account(
            id="test-id",
            customer_id="cust-1",
            account_number="1234567890",
            type=AccountType.CHECKING,
            status=AccountStatus.ACTIVE,
        )
        d = account.to_dict()
        assert d["id"] == "test-id"
        assert d["type"] == "checking"
        assert d["status"] == "active"


class TestCustomer:
    def test_create_customer(self):
        customer = Customer(
            id="cust-1",
            first_name="John",
            last_name="Doe",
            email="john@example.com",
        )
        assert customer.kyc_status == KYCStatus.NOT_STARTED
        assert customer.risk_rating == RiskRating.LOW

    def test_validate_customer(self):
        customer = Customer(
            id="cust-1",
            first_name="John",
            last_name="Doe",
            email="john@example.com",
        )
        customer.validate()

    def test_invalid_email(self):
        customer = Customer(
            id="cust-1",
            first_name="John",
            last_name="Doe",
            email="invalid",
        )
        with pytest.raises(Exception):
            customer.validate()

    def test_complete_kyc(self):
        customer = Customer(
            id="cust-1",
            first_name="John",
            last_name="Doe",
            email="john@example.com",
        )
        customer.complete_kyc(verified=True)
        assert customer.kyc_status == KYCStatus.VERIFIED
        assert customer.is_kyc_verified()

    def test_can_open_account(self):
        customer = Customer(
            id="cust-1",
            first_name="John",
            last_name="Doe",
            email="john@example.com",
        )
        assert not customer.can_open_account()

        customer.complete_kyc(verified=True)
        assert customer.can_open_account()

    def test_sanctions_screening(self):
        customer = Customer(
            id="cust-1",
            first_name="John",
            last_name="Doe",
            email="john@example.com",
        )
        customer.screen_sanctions(match_found=True)
        assert customer.sanctions_screened
        assert customer.sanctions_match
        assert customer.risk_rating == RiskRating.CRITICAL

    def test_requires_edd(self):
        customer = Customer(
            id="cust-1",
            first_name="John",
            last_name="Doe",
            email="john@example.com",
        )
        customer.pep_status = True
        assert customer.requires_enhanced_due_diligence()

    def test_update_risk_rating(self):
        customer = Customer(
            id="cust-1",
            first_name="John",
            last_name="Doe",
            email="john@example.com",
        )
        customer.update_risk_rating(0.85)
        assert customer.risk_rating == RiskRating.CRITICAL
        assert customer.risk_score == 0.85


class TestLedger:
    def test_create_entry(self):
        entry = LedgerEntry(
            id="entry-1",
            transaction_id="tx-1",
            account_id="acc-1",
            entry_type=EntryType.CREDIT,
            amount=Decimal("100.00"),
            currency="USD",
            balance_before=Decimal("0.00"),
            balance_after=Decimal("100.00"),
        )
        entry.seal("0" * 64)
        assert entry.hash != ""
        assert entry.previous_hash == "0" * 64

    def test_verify_entry(self):
        entry = LedgerEntry(
            id="entry-1",
            transaction_id="tx-1",
            account_id="acc-1",
            entry_type=EntryType.CREDIT,
            amount=Decimal("100.00"),
            currency="USD",
            balance_before=Decimal("0.00"),
            balance_after=Decimal("100.00"),
        )
        entry.seal("0" * 64)
        assert entry.verify()

    def test_chain_integrity(self):
        chain = LedgerChain()

        entry1 = LedgerEntry(
            id="e1",
            transaction_id="tx-1",
            account_id="acc-1",
            entry_type=EntryType.CREDIT,
            amount=Decimal("100.00"),
            currency="USD",
            balance_before=Decimal("0.00"),
            balance_after=Decimal("100.00"),
        )
        chain.append(entry1)

        entry2 = LedgerEntry(
            id="e2",
            transaction_id="tx-2",
            account_id="acc-1",
            entry_type=EntryType.DEBIT,
            amount=Decimal("50.00"),
            currency="USD",
            balance_before=Decimal("100.00"),
            balance_after=Decimal("50.00"),
        )
        chain.append(entry2)

        assert chain.verify_integrity()

    def test_double_entry_rejects_transaction_with_no_ledger_entries(self):
        chain = LedgerChain()
        assert chain.verify_double_entry("missing-transaction") is False

    def test_double_entry_rejects_one_sided_transaction(self):
        chain = LedgerChain()
        chain.append(LedgerEntry(
            id="debit-only",
            transaction_id="one-sided",
            account_id="account-a",
            entry_type=EntryType.DEBIT,
            amount=Decimal("10.00"),
            currency="USD",
            balance_before=Decimal("20.00"),
            balance_after=Decimal("10.00"),
        ))
        assert chain.verify_double_entry("one-sided") is False

    def test_double_entry_rejects_cross_currency_numeric_offset(self):
        chain = LedgerChain()
        chain.append(LedgerEntry(
            id="debit-usd",
            transaction_id="cross-currency",
            account_id="account-a",
            entry_type=EntryType.DEBIT,
            amount=Decimal("10.00"),
            currency="USD",
            balance_before=Decimal("20.00"),
            balance_after=Decimal("10.00"),
        ))
        chain.append(LedgerEntry(
            id="credit-eur",
            transaction_id="cross-currency",
            account_id="account-b",
            entry_type=EntryType.CREDIT,
            amount=Decimal("10.00"),
            currency="EUR",
            balance_before=Decimal("0.00"),
            balance_after=Decimal("10.00"),
        ))
        assert chain.verify_double_entry("cross-currency") is False

    def test_double_entry_accepts_balanced_legs_per_currency(self):
        chain = LedgerChain()
        chain.append(LedgerEntry(
            id="debit-usd",
            transaction_id="balanced",
            account_id="account-a",
            entry_type=EntryType.DEBIT,
            amount=Decimal("10.00"),
            currency="USD",
            balance_before=Decimal("20.00"),
            balance_after=Decimal("10.00"),
        ))
        chain.append(LedgerEntry(
            id="credit-usd",
            transaction_id="balanced",
            account_id="account-b",
            entry_type=EntryType.CREDIT,
            amount=Decimal("10.00"),
            currency="USD",
            balance_before=Decimal("0.00"),
            balance_after=Decimal("10.00"),
        ))
        assert chain.verify_double_entry("balanced") is True

    def test_v2_hash_binds_all_material_ledger_fields(self):
        entry = LedgerEntry(
            id="entry-v2",
            tenant_id="tenant-a",
            transaction_id="tx-v2",
            account_id="account-v2",
            entry_type=EntryType.CREDIT,
            amount=Decimal("12.50"),
            currency="USD",
            balance_before=Decimal("2.50"),
            balance_after=Decimal("15.00"),
            description="deposit",
            metadata={"source": "api", "details": {"trace": "abc"}},
            hash_version=2,
        )
        entry.seal("0" * 64)
        assert entry.verify()

        mutations = {
            "id": "tampered-id",
            "tenant_id": "tenant-b",
            "transaction_id": "tampered-tx",
            "account_id": "tampered-account",
            "entry_type": EntryType.DEBIT,
            "amount": Decimal("12.51"),
            "currency": "EUR",
            "balance_before": Decimal("2.49"),
            "balance_after": Decimal("15.01"),
            "description": "changed description",
            "metadata": {"source": "api", "details": {"trace": "changed"}},
            "previous_hash": "f" * 64,
            "hash_version": 1,
        }
        for field, value in mutations.items():
            tampered = LedgerEntry(
                id=entry.id,
                tenant_id=entry.tenant_id,
                transaction_id=entry.transaction_id,
                account_id=entry.account_id,
                entry_type=entry.entry_type,
                amount=entry.amount,
                currency=entry.currency,
                balance_before=entry.balance_before,
                balance_after=entry.balance_after,
                timestamp=entry.timestamp,
                hash=entry.hash,
                previous_hash=entry.previous_hash,
                description=entry.description,
                metadata=entry.metadata.copy(),
                hash_version=entry.hash_version,
            )
            setattr(tampered, field, value)
            assert not tampered.verify(), f"tampering with {field} must invalidate the hash"

    def test_v1_hash_contract_remains_verifiable(self):
        entry = LedgerEntry(
            id="legacy-entry",
            transaction_id="legacy-tx",
            account_id="legacy-account",
            entry_type=EntryType.CREDIT,
            amount=Decimal("3.00"),
            currency="USD",
            balance_before=Decimal("0.00"),
            balance_after=Decimal("3.00"),
            hash_version=1,
        )
        entry.seal("0" * 64)
        assert entry.verify()
        assert entry.hash_version == 1

    def test_get_balance(self):
        chain = LedgerChain()

        chain.append(
            LedgerEntry(
                id="e1",
                transaction_id="tx-1",
                account_id="acc-1",
                entry_type=EntryType.CREDIT,
                amount=Decimal("100.00"),
                currency="USD",
                balance_before=Decimal("0.00"),
                balance_after=Decimal("100.00"),
            )
        )
        chain.append(
            LedgerEntry(
                id="e2",
                transaction_id="tx-2",
                account_id="acc-1",
                entry_type=EntryType.DEBIT,
                amount=Decimal("30.00"),
                currency="USD",
                balance_before=Decimal("100.00"),
                balance_after=Decimal("70.00"),
            )
        )

        assert chain.get_account_balance("acc-1") == Decimal("70.00")


class TestTransaction:
    def test_create_transaction(self):
        tx = Transaction(
            id="tx-1",
            idempotency_key="idem-1",
            type=TransactionType.TRANSFER,
            source_account_id="acc-1",
            dest_account_id="acc-2",
            amount=Decimal("100.00"),
        )
        tx.validate()
        assert tx.status == TransactionStatus.PENDING

    def test_complete_transaction(self):
        tx = Transaction(
            id="tx-1",
            idempotency_key="idem-1",
            type=TransactionType.TRANSFER,
            source_account_id="acc-1",
            dest_account_id="acc-2",
            amount=Decimal("100.00"),
        )
        tx.complete()
        assert tx.status == TransactionStatus.COMPLETED
        assert tx.completed_at is not None

    def test_fail_transaction(self):
        tx = Transaction(
            id="tx-1",
            idempotency_key="idem-1",
            type=TransactionType.TRANSFER,
            source_account_id="acc-1",
            dest_account_id="acc-2",
            amount=Decimal("100.00"),
        )
        tx.fail("insufficient funds")
        assert tx.status == TransactionStatus.FAILED
        assert tx.failed_at is not None

    def test_invalid_amount(self):
        with pytest.raises(InvalidTransactionError):
            Transaction(
                id="tx-1",
                idempotency_key="idem-1",
                type=TransactionType.TRANSFER,
                source_account_id="acc-1",
                dest_account_id="acc-2",
                amount=Decimal("-100.00"),
            ).validate()

    def test_flag_fraud(self):
        tx = Transaction(
            id="tx-1",
            idempotency_key="idem-1",
            type=TransactionType.TRANSFER,
            source_account_id="acc-1",
            dest_account_id="acc-2",
            amount=Decimal("100.00"),
        )
        tx.flag_fraud(score=0.95, decision="block", reason="high risk")
        assert tx.status == TransactionStatus.FLAGGED_FRAUD
        assert tx.fraud_score == 0.95

    def test_reverse_completed_transaction(self):
        tx = Transaction(
            id="tx-1",
            idempotency_key="idem-1",
            type=TransactionType.TRANSFER,
            source_account_id="acc-1",
            dest_account_id="acc-2",
            amount=Decimal("100.00"),
        )
        tx.complete()
        tx.reverse("tx-reversal")
        assert tx.status == TransactionStatus.REVERSED
        assert tx.reversal_transaction_id == "tx-reversal"

    def test_cannot_reverse_pending(self):
        tx = Transaction(
            id="tx-1",
            idempotency_key="idem-1",
            type=TransactionType.TRANSFER,
            source_account_id="acc-1",
            dest_account_id="acc-2",
            amount=Decimal("100.00"),
        )
        with pytest.raises(InvalidTransactionError):
            tx.reverse("tx-reversal")

    def test_generate_reference(self):
        ref = Transaction.generate_reference()
        assert ref.startswith("TXN-")
        assert len(ref) > 10

    @pytest.mark.parametrize('amount', [Decimal('NaN'), Decimal('Infinity'), Decimal('-Infinity')])
    def test_non_finite_amount_is_rejected(self, amount):
        transaction = Transaction(
            id='tx-non-finite',
            idempotency_key='idem-non-finite',
            type=TransactionType.TRANSFER,
            source_account_id='acc-1',
            dest_account_id='acc-2',
            amount=amount,
        )
        with pytest.raises(InvalidTransactionError, match='finite'):
            transaction.validate()

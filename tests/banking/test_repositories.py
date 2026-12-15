"""Repository layer tests using SQLite in-memory database.

Covers: CustomerRepository, AccountRepository, TransactionRepository,
         LedgerRepository, AuditRepository, DisputeRepository, UnitOfWork.
"""

from __future__ import annotations

import hashlib
from datetime import datetime, timezone
from decimal import Decimal

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from veridian.banking.account import Account
from veridian.banking.customer import Address, Customer
from veridian.banking.enums import (
    AccountStatus,
    AccountType,
    EntryType,
    TransactionStatus,
    TransactionType,
)
from veridian.banking.ledger import LedgerEntry
from veridian.banking.repositories import (
    AccountRepository,
    AuditRepository,
    CustomerRepository,
    DisputeRepository,
    LedgerRepository,
    TransactionRepository,
    UnitOfWork,
)
from veridian.banking.repositories.models import Base
from veridian.banking.transaction import Transaction

# ---------------------------------------------------------------------------
# Shared fixtures
# ---------------------------------------------------------------------------


@pytest.fixture(scope="function")
def engine():
    eng = create_engine("sqlite:///:memory:", echo=False)
    Base.metadata.create_all(eng)
    yield eng
    Base.metadata.drop_all(eng)


@pytest.fixture(scope="function")
def session(engine):
    Session = sessionmaker(bind=engine, expire_on_commit=False)
    sess = Session()
    yield sess
    sess.close()


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _make_customer(email: str = "alice@example.com") -> Customer:
    return Customer(
        id="cust-1",
        external_id="ext-1",
        first_name="Alice",
        last_name="Smith",
        email=email,
        phone="555-1234",
        date_of_birth="1990-01-01",
        nationality="US",
        address=Address(street="1 Main St", city="Springfield", country="US"),
        created_at=_now(),
        updated_at=_now(),
    )


def _make_account(customer_id: str = "cust-1", acc_id: str = "acc-1") -> Account:
    return Account(
        id=acc_id,
        customer_id=customer_id,
        account_number="1234567890",
        type=AccountType.CHECKING,
        status=AccountStatus.ACTIVE,
        balance=Decimal("0.00"),
        available_balance=Decimal("0.00"),
        currency="USD",
        overdraft_limit=Decimal("0.00"),
        daily_withdrawal_limit=Decimal("10000.00"),
        daily_withdrawn=Decimal("0.00"),
        monthly_withdrawn=Decimal("0.00"),
        interest_rate=Decimal("0.0000"),
        created_at=_now(),
        updated_at=_now(),
    )


def _make_transaction(tx_id: str = "tx-1", idem_key: str = "idem-1") -> Transaction:
    return Transaction(
        id=tx_id,
        idempotency_key=idem_key,
        type=TransactionType.DEPOSIT,
        status=TransactionStatus.COMPLETED,
        dest_account_id="acc-1",
        amount=Decimal("100.00"),
        currency="USD",
        created_at=_now(),
    )


def _make_ledger_entry(
    entry_id: str = "le-1",
    tx_id: str = "tx-1",
    acc_id: str = "acc-1",
    prev_hash: str = "0" * 64,
) -> LedgerEntry:
    payload = f"{prev_hash}{entry_id}"
    h = hashlib.sha256(payload.encode()).hexdigest()
    return LedgerEntry(
        id=entry_id,
        transaction_id=tx_id,
        account_id=acc_id,
        entry_type=EntryType.CREDIT,
        amount=Decimal("100.00"),
        currency="USD",
        balance_before=Decimal("0.00"),
        balance_after=Decimal("100.00"),
        timestamp=_now(),
        hash=h,
        previous_hash=prev_hash,
        description="deposit",
    )


# ---------------------------------------------------------------------------
# CustomerRepository
# ---------------------------------------------------------------------------


class TestCustomerRepository:
    def test_add_and_get_by_id(self, session):
        repo = CustomerRepository(session)
        c = _make_customer()
        repo.add(c)
        session.commit()

        result = repo.get_by_id("cust-1")
        assert result is not None
        assert result.email == "alice@example.com"
        assert result.first_name == "Alice"

    def test_get_by_id_not_found(self, session):
        repo = CustomerRepository(session)
        assert repo.get_by_id("nonexistent") is None

    def test_get_by_email(self, session):
        repo = CustomerRepository(session)
        c = _make_customer()
        repo.add(c)
        session.commit()

        result = repo.get_by_email("alice@example.com")
        assert result is not None
        assert result.id == "cust-1"

    def test_get_by_email_not_found(self, session):
        repo = CustomerRepository(session)
        assert repo.get_by_email("nobody@example.com") is None

    def test_list(self, session):
        repo = CustomerRepository(session)
        c1 = _make_customer("a@example.com")
        c1.id = "cust-1"
        c2 = Customer(
            id="cust-2",
            external_id="ext-2",
            first_name="Bob",
            last_name="Jones",
            email="b@example.com",
            address=Address(street="2 Oak Ave", city="Shelbyville", country="US"),
            created_at=_now(),
            updated_at=_now(),
        )
        repo.add(c1)
        repo.add(c2)
        session.commit()

        customers = repo.list(limit=10)
        assert len(customers) == 2

    def test_list_pagination(self, session):
        repo = CustomerRepository(session)
        for i in range(5):
            c = Customer(
                id=f"cust-{i}",
                external_id=f"ext-{i}",
                first_name="User",
                last_name=str(i),
                email=f"user{i}@example.com",
                address=Address(street="1 St", city="City", country="US"),
                created_at=_now(),
                updated_at=_now(),
            )
            repo.add(c)
        session.commit()

        page1 = repo.list(limit=2, offset=0)
        page2 = repo.list(limit=2, offset=2)
        assert len(page1) == 2
        assert len(page2) == 2

    def test_update(self, session):
        repo = CustomerRepository(session)
        c = _make_customer()
        repo.add(c)
        session.commit()

        c.first_name = "Alicia"
        c.updated_at = _now()
        repo.update(c)
        session.commit()

        result = repo.get_by_id("cust-1")
        assert result is not None
        assert result.first_name == "Alicia"

    def test_count(self, session):
        repo = CustomerRepository(session)
        assert repo.count() == 0
        repo.add(_make_customer())
        session.commit()
        assert repo.count() == 1


# ---------------------------------------------------------------------------
# AccountRepository
# ---------------------------------------------------------------------------


class TestAccountRepository:
    def _setup(self, session):
        """Pre-populate a customer so FK constraints pass."""
        crep = CustomerRepository(session)
        crep.add(_make_customer())
        session.commit()

    def test_add_and_get_by_id(self, session):
        self._setup(session)
        repo = AccountRepository(session)
        acc = _make_account()
        repo.add(acc)
        session.commit()

        result = repo.get_by_id("acc-1")
        assert result is not None
        assert result.account_number == "1234567890"

    def test_get_by_id_not_found(self, session):
        repo = AccountRepository(session)
        assert repo.get_by_id("nope") is None

    def test_get_by_number(self, session):
        self._setup(session)
        repo = AccountRepository(session)
        repo.add(_make_account())
        session.commit()

        result = repo.get_by_number("1234567890")
        assert result is not None
        assert result.id == "acc-1"

    def test_get_by_number_not_found(self, session):
        repo = AccountRepository(session)
        assert repo.get_by_number("0000000000") is None

    def test_list_by_customer(self, session):
        self._setup(session)
        repo = AccountRepository(session)

        acc1 = _make_account(acc_id="acc-1")
        acc1.account_number = "1111111111"
        acc2 = _make_account(acc_id="acc-2")
        acc2.account_number = "2222222222"
        repo.add(acc1)
        repo.add(acc2)
        session.commit()

        results = repo.list_by_customer("cust-1")
        assert len(results) == 2

    def test_update(self, session):
        self._setup(session)
        repo = AccountRepository(session)
        acc = _make_account()
        repo.add(acc)
        session.commit()

        acc.balance = Decimal("500.00")
        acc.available_balance = Decimal("500.00")
        acc.updated_at = _now()
        repo.update(acc)
        session.commit()

        result = repo.get_by_id("acc-1")
        assert result is not None
        assert result.balance == Decimal("500.00")

    def test_list_by_status(self, session):
        self._setup(session)
        repo = AccountRepository(session)
        repo.add(_make_account())
        session.commit()

        active = repo.list_by_status(AccountStatus.ACTIVE)
        assert len(active) == 1
        frozen = repo.list_by_status(AccountStatus.FROZEN)
        assert len(frozen) == 0

    def test_count(self, session):
        self._setup(session)
        repo = AccountRepository(session)
        assert repo.count() == 0
        repo.add(_make_account())
        session.commit()
        assert repo.count() == 1

    def test_count_by_status(self, session):
        self._setup(session)
        repo = AccountRepository(session)
        repo.add(_make_account())
        session.commit()
        assert repo.count_by_status(AccountStatus.ACTIVE) == 1
        assert repo.count_by_status(AccountStatus.FROZEN) == 0


# ---------------------------------------------------------------------------
# TransactionRepository
# ---------------------------------------------------------------------------


class TestTransactionRepository:
    def _setup(self, session):
        crep = CustomerRepository(session)
        crep.add(_make_customer())
        arep = AccountRepository(session)
        arep.add(_make_account())
        session.commit()

    def test_add_and_get_by_id(self, session):
        self._setup(session)
        repo = TransactionRepository(session)
        tx = _make_transaction()
        repo.add(tx)
        session.commit()

        result = repo.get_by_id("tx-1")
        assert result is not None
        assert result.amount == Decimal("100.00")

    def test_get_by_id_not_found(self, session):
        repo = TransactionRepository(session)
        assert repo.get_by_id("none") is None

    def test_get_by_idempotency_key(self, session):
        self._setup(session)
        repo = TransactionRepository(session)
        repo.add(_make_transaction())
        session.commit()

        result = repo.get_by_idempotency_key("idem-1")
        assert result is not None
        assert result.id == "tx-1"

    def test_get_by_idempotency_key_not_found(self, session):
        repo = TransactionRepository(session)
        assert repo.get_by_idempotency_key("no-key") is None

    def test_list_by_account(self, session):
        self._setup(session)
        repo = TransactionRepository(session)
        repo.add(_make_transaction("tx-1", "idem-1"))
        repo.add(_make_transaction("tx-2", "idem-2"))
        session.commit()

        results = repo.list_by_account("acc-1", limit=10)
        assert len(results) == 2

    def test_list_by_status(self, session):
        self._setup(session)
        repo = TransactionRepository(session)
        repo.add(_make_transaction())
        session.commit()

        completed = repo.list_by_status(TransactionStatus.COMPLETED)
        assert len(completed) == 1
        pending = repo.list_by_status(TransactionStatus.PENDING)
        assert len(pending) == 0

    def test_list_by_date_range(self, session):
        from datetime import timedelta

        self._setup(session)
        repo = TransactionRepository(session)
        repo.add(_make_transaction())
        session.commit()

        now = _now()
        results = repo.list_by_date_range(
            from_date=now - timedelta(hours=1),
            to_date=now + timedelta(hours=1),
        )
        assert len(results) == 1

    def test_update(self, session):
        self._setup(session)
        repo = TransactionRepository(session)
        tx = _make_transaction()
        repo.add(tx)
        session.commit()

        tx.status = TransactionStatus.FAILED
        tx.failed_at = _now()
        repo.update(tx)
        session.commit()

        result = repo.get_by_id("tx-1")
        assert result is not None
        assert result.status == TransactionStatus.FAILED

    def test_count(self, session):
        self._setup(session)
        repo = TransactionRepository(session)
        assert repo.count() == 0
        repo.add(_make_transaction())
        session.commit()
        assert repo.count() == 1

    def test_count_by_status(self, session):
        self._setup(session)
        repo = TransactionRepository(session)
        repo.add(_make_transaction())
        session.commit()
        assert repo.count_by_status(TransactionStatus.COMPLETED) == 1

    def test_sum_amount_by_status(self, session):
        self._setup(session)
        repo = TransactionRepository(session)
        repo.add(_make_transaction("tx-1", "idem-1"))
        t2 = _make_transaction("tx-2", "idem-2")
        t2.amount = Decimal("200.00")
        repo.add(t2)
        session.commit()

        total = repo.sum_amount_by_status(TransactionStatus.COMPLETED)
        assert total == Decimal("300.00")

    def test_sum_amount_by_status_empty(self, session):
        repo = TransactionRepository(session)
        total = repo.sum_amount_by_status(TransactionStatus.PENDING)
        assert total == Decimal("0")


# ---------------------------------------------------------------------------
# LedgerRepository
# ---------------------------------------------------------------------------


class TestLedgerRepository:
    def _setup(self, session):
        crep = CustomerRepository(session)
        crep.add(_make_customer())
        arep = AccountRepository(session)
        arep.add(_make_account())
        trep = TransactionRepository(session)
        trep.add(_make_transaction())
        session.commit()

    def test_add_and_get_by_id(self, session):
        self._setup(session)
        repo = LedgerRepository(session)
        entry = _make_ledger_entry()
        repo.add(entry)
        session.commit()

        result = repo.get_by_id("le-1")
        assert result is not None
        assert result.amount == Decimal("100.00")

    def test_get_by_id_not_found(self, session):
        repo = LedgerRepository(session)
        assert repo.get_by_id("nope") is None

    def test_get_by_account(self, session):
        self._setup(session)
        repo = LedgerRepository(session)
        repo.add(_make_ledger_entry())
        session.commit()

        results = repo.get_by_account("acc-1")
        assert len(results) == 1

    def test_get_by_transaction(self, session):
        self._setup(session)
        repo = LedgerRepository(session)
        repo.add(_make_ledger_entry())
        session.commit()

        results = repo.get_by_transaction("tx-1")
        assert len(results) == 1

    def test_get_by_date_range(self, session):
        from datetime import timedelta

        self._setup(session)
        repo = LedgerRepository(session)
        repo.add(_make_ledger_entry())
        session.commit()

        now = _now()
        results = repo.get_by_date_range(
            account_id="acc-1",
            from_date=now - timedelta(hours=1),
            to_date=now + timedelta(hours=1),
        )
        assert len(results) == 1

    def test_get_latest_entry(self, session):
        self._setup(session)
        repo = LedgerRepository(session)
        repo.add(_make_ledger_entry())
        session.commit()

        entry = repo.get_latest_entry("acc-1")
        assert entry is not None

    def test_get_latest_entry_none(self, session):
        repo = LedgerRepository(session)
        assert repo.get_latest_entry("acc-999") is None

    def test_get_head_hash_no_entries(self, session):
        repo = LedgerRepository(session)
        assert repo.get_head_hash("acc-1") == "0" * 64

    def test_get_head_hash_with_entry(self, session):
        self._setup(session)
        repo = LedgerRepository(session)
        entry = _make_ledger_entry()
        repo.add(entry)
        session.commit()

        head = repo.get_head_hash("acc-1")
        assert head == entry.hash

    def test_count(self, session):
        self._setup(session)
        repo = LedgerRepository(session)
        assert repo.count() == 0
        repo.add(_make_ledger_entry())
        session.commit()
        assert repo.count() == 1

    def test_count_by_account(self, session):
        self._setup(session)
        repo = LedgerRepository(session)
        repo.add(_make_ledger_entry())
        session.commit()
        assert repo.count_by_account("acc-1") == 1
        assert repo.count_by_account("acc-999") == 0


# ---------------------------------------------------------------------------
# AuditRepository
# ---------------------------------------------------------------------------


class TestAuditRepository:
    def test_add_and_get_by_entity(self, session):
        repo = AuditRepository(session)
        repo.add(
            entity_type="customer",
            entity_id="cust-1",
            action="create",
            user_id="user-1",
        )
        session.commit()

        results = repo.get_by_entity("customer", "cust-1")
        assert len(results) == 1
        assert results[0].action == "create"

    def test_get_by_action(self, session):
        repo = AuditRepository(session)
        repo.add(entity_type="customer", entity_id="cust-1", action="update")
        session.commit()

        results = repo.get_by_action("update")
        assert len(results) == 1

    def test_get_by_user(self, session):
        repo = AuditRepository(session)
        repo.add(entity_type="account", entity_id="acc-1", action="freeze", user_id="user-42")
        session.commit()

        results = repo.get_by_user("user-42")
        assert len(results) == 1
        assert results[0].user_id == "user-42"

    def test_get_by_date_range(self, session):
        from datetime import timedelta

        repo = AuditRepository(session)
        repo.add(entity_type="tx", entity_id="tx-1", action="process")
        session.commit()

        now = _now()
        results = repo.get_by_date_range(
            from_date=now - timedelta(hours=1),
            to_date=now + timedelta(hours=1),
        )
        assert len(results) == 1

    def test_get_head_hash_empty(self, session):
        repo = AuditRepository(session)
        h = repo.get_head_hash()
        assert h == "0" * 64

    def test_get_head_hash_with_entry(self, session):
        repo = AuditRepository(session)
        entry = repo.add(entity_type="customer", entity_id="cust-1", action="create")
        session.commit()

        head = repo.get_head_hash()
        assert head == entry.hash

    def test_verify_integrity_empty(self, session):
        repo = AuditRepository(session)
        assert repo.verify_integrity() is True

    def test_verify_integrity_valid(self, session):
        repo = AuditRepository(session)
        repo.add(entity_type="customer", entity_id="cust-1", action="create")
        repo.add(entity_type="customer", entity_id="cust-1", action="update")
        session.commit()

        assert repo.verify_integrity() is True

    def test_verify_integrity_detects_v2_payload_tampering(self, session):
        repo = AuditRepository(session)
        entry = repo.add(
            entity_type="customer",
            entity_id="cust-1",
            action="create",
            user_id="user-1",
            previous_state={"status": "pending"},
            new_state={"status": "active"},
            tenant_id="tenant-a",
        )
        session.commit()
        assert repo.verify_integrity() is True

        entry.new_state = {"status": "admin"}
        session.commit()
        assert repo.verify_integrity() is False

    def test_verify_integrity_detects_hash_tampering(self, session):
        repo = AuditRepository(session)
        entry = repo.add(entity_type="account", entity_id="acc-1", action="freeze")
        session.commit()
        entry.hash = "0" * 64
        session.commit()
        assert repo.verify_integrity() is False

    def test_add_rejects_invalid_tenant_identifiers(self, session):
        repo = AuditRepository(session)
        for tenant_id in ("", " ", "../tenant", "tenant/a", "x" * 129):
            with pytest.raises(ValueError, match="tenant_id"):
                repo.add(
                    entity_type="customer",
                    entity_id="cust-1",
                    action="create",
                    tenant_id=tenant_id,
                )
        assert repo.count() == 0

    def test_verify_integrity_detects_tenant_identity_tampering(self, session):
        repo = AuditRepository(session)
        entry = repo.add(
            entity_type="customer",
            entity_id="cust-1",
            action="create",
            tenant_id="tenant-a",
        )
        session.commit()
        assert repo.verify_integrity() is True
        entry.tenant_id = "tenant-b"
        session.commit()
        assert repo.verify_integrity() is False

    def test_verify_integrity_rejects_unknown_hash_versions(self, session):
        repo = AuditRepository(session)
        entry = repo.add(entity_type="customer", entity_id="cust-1", action="create")
        session.commit()
        entry.hash_version = 3
        session.commit()
        assert repo.verify_integrity() is False

    def test_count(self, session):
        repo = AuditRepository(session)
        assert repo.count() == 0
        repo.add(entity_type="customer", entity_id="c-1", action="create")
        session.commit()
        assert repo.count() == 1

    def test_multiple_entities(self, session):
        repo = AuditRepository(session)
        repo.add(entity_type="customer", entity_id="cust-1", action="create")
        repo.add(entity_type="account", entity_id="acc-1", action="create")
        repo.add(entity_type="customer", entity_id="cust-1", action="update")
        session.commit()

        customer_logs = repo.get_by_entity("customer", "cust-1")
        assert len(customer_logs) == 2
        account_logs = repo.get_by_entity("account", "acc-1")
        assert len(account_logs) == 1


# ---------------------------------------------------------------------------
# DisputeRepository
# ---------------------------------------------------------------------------


class TestDisputeRepository:
    def _setup(self, session):
        crep = CustomerRepository(session)
        crep.add(_make_customer())
        arep = AccountRepository(session)
        arep.add(_make_account())
        trep = TransactionRepository(session)
        trep.add(_make_transaction())
        session.commit()

    def test_add_and_get_by_id(self, session):
        self._setup(session)
        repo = DisputeRepository(session)
        _dispute = repo.add(
            dispute_id="disp-1",
            transaction_id="tx-1",
            customer_id="cust-1",
            dispute_type="unauthorized",
            amount=Decimal("100.00"),
            currency="USD",
            reason="I did not make this transaction",
        )
        session.commit()

        result = repo.get_by_id("disp-1")
        assert result is not None
        assert result.status == "submitted"

    def test_get_by_id_not_found(self, session):
        repo = DisputeRepository(session)
        assert repo.get_by_id("nope") is None

    def test_list_by_customer(self, session):
        self._setup(session)
        repo = DisputeRepository(session)
        repo.add(
            dispute_id="disp-1",
            transaction_id="tx-1",
            customer_id="cust-1",
            dispute_type="unauthorized",
            amount=Decimal("100.00"),
            currency="USD",
            reason="reason",
        )
        session.commit()

        results = repo.list_by_customer("cust-1")
        assert len(results) == 1

    def test_list_by_status(self, session):
        self._setup(session)
        repo = DisputeRepository(session)
        repo.add(
            dispute_id="disp-1",
            transaction_id="tx-1",
            customer_id="cust-1",
            dispute_type="unauthorized",
            amount=Decimal("100.00"),
            currency="USD",
            reason="reason",
        )
        session.commit()

        submitted = repo.list_by_status("submitted")
        assert len(submitted) == 1
        resolved = repo.list_by_status("resolved")
        assert len(resolved) == 0

    def test_update_status(self, session):
        self._setup(session)
        repo = DisputeRepository(session)
        repo.add(
            dispute_id="disp-1",
            transaction_id="tx-1",
            customer_id="cust-1",
            dispute_type="unauthorized",
            amount=Decimal("100.00"),
            currency="USD",
            reason="reason",
        )
        session.commit()

        updated = repo.update_status("disp-1", "resolved", resolution="False positive")
        assert updated is not None
        assert updated.status == "resolved"
        assert updated.resolved_at is not None

    def test_update_status_closed(self, session):
        self._setup(session)
        repo = DisputeRepository(session)
        repo.add(
            dispute_id="disp-1",
            transaction_id="tx-1",
            customer_id="cust-1",
            dispute_type="unauthorized",
            amount=Decimal("100.00"),
            currency="USD",
            reason="reason",
        )
        session.commit()

        updated = repo.update_status("disp-1", "closed", resolved_by="agent-99")
        assert updated is not None
        assert updated.status == "closed"

    def test_update_status_not_found(self, session):
        repo = DisputeRepository(session)
        result = repo.update_status("nope", "resolved")
        assert result is None

    def test_count(self, session):
        self._setup(session)
        repo = DisputeRepository(session)
        assert repo.count() == 0
        repo.add(
            dispute_id="disp-1",
            transaction_id="tx-1",
            customer_id="cust-1",
            dispute_type="unauthorized",
            amount=Decimal("50.00"),
            currency="USD",
            reason="reason",
        )
        session.commit()
        assert repo.count() == 1

    def test_count_by_status(self, session):
        self._setup(session)
        repo = DisputeRepository(session)
        repo.add(
            dispute_id="disp-1",
            transaction_id="tx-1",
            customer_id="cust-1",
            dispute_type="unauthorized",
            amount=Decimal("50.00"),
            currency="USD",
            reason="reason",
        )
        session.commit()
        assert repo.count_by_status("submitted") == 1
        assert repo.count_by_status("resolved") == 0


# ---------------------------------------------------------------------------
# UnitOfWork
# ---------------------------------------------------------------------------


class TestUnitOfWork:
    def test_create_and_drop_tables(self):
        uow = UnitOfWork("sqlite:///:memory:")
        uow.create_tables()
        uow.drop_tables()

    def test_begin_commit(self):
        uow = UnitOfWork("sqlite:///:memory:")
        uow.create_tables()

        with uow.begin() as u:
            _audit = u.audit.add(entity_type="test", entity_id="e-1", action="create")

    def test_session_outside_context_raises(self):
        uow = UnitOfWork("sqlite:///:memory:")
        with pytest.raises(RuntimeError):
            _ = uow.session

    def test_repositories_available_in_context(self):
        uow = UnitOfWork("sqlite:///:memory:")
        uow.create_tables()

        with uow.begin() as u:
            assert u.customers is not None
            assert u.accounts is not None
            assert u.transactions is not None
            assert u.ledger is not None
            assert u.audit is not None
            assert u.disputes is not None

    def test_rollback_on_exception(self):
        uow = UnitOfWork("sqlite:///:memory:")
        uow.create_tables()

        with pytest.raises(ValueError):
            with uow.begin() as u:
                u.audit.add(entity_type="test", entity_id="e-1", action="create")
                raise ValueError("forced rollback")

    def test_explicit_commit_and_rollback(self):
        uow = UnitOfWork("sqlite:///:memory:")
        uow.create_tables()

        with uow.begin() as u:
            u.commit()
            u.rollback()
            u.flush()

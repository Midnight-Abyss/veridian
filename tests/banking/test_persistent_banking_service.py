"""Atomic persistence and tenant-isolation tests for PersistentBankingService."""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal
from threading import Barrier

import pytest

from veridian.banking.account import Account, AccountNotFoundError, InsufficientFundsError
from veridian.banking.customer import Customer
from veridian.banking.enums import AccountStatus, AccountType, EntryType, TransactionStatus
from veridian.banking.repositories import AccountRepository, UnitOfWork
from veridian.banking.services.persistent_banking_service import PersistentBankingService
from veridian.banking.transaction import IdempotencyConflictError, InvalidTransactionError


@pytest.fixture()
def service():
    uow = UnitOfWork("sqlite:///:memory:")
    uow.create_tables()
    instance = PersistentBankingService(uow)
    yield instance
    uow._engine.dispose()


def seed_pair(service: PersistentBankingService, tenant_id: str, suffix: str, balance: str = "100.00") -> tuple[str, str]:
    customer = Customer(
        id=f"customer-{suffix}",
        tenant_id=tenant_id,
        first_name="Test",
        last_name="Customer",
        email=f"{suffix}@example.test",
    )
    service.save_customer(customer)

    source = Account(
        id=f"source-{suffix}",
        tenant_id=tenant_id,
        customer_id=customer.id,
        account_number=f"{(int(suffix, 16) * 2) % 10**10:010d}",
        type=AccountType.CHECKING,
        status=AccountStatus.ACTIVE,
        balance=Decimal(balance),
        available_balance=Decimal(balance),
        currency="USD",
    )
    destination = Account(
        id=f"destination-{suffix}",
        tenant_id=tenant_id,
        customer_id=customer.id,
        account_number=f"{(int(suffix, 16) * 2 + 1) % 10**10:010d}",
        type=AccountType.SAVINGS,
        status=AccountStatus.ACTIVE,
        currency="USD",
    )
    service.save_account(source)
    service.save_account(destination)
    return source.id, destination.id


def test_transfer_commits_balances_transaction_and_both_ledger_legs(service):
    source_id, destination_id = seed_pair(service, "tenant-a", "a1")
    transaction = service.transfer(
        "tenant-a", "transfer-001", source_id, destination_id, Decimal("25.00")
    )

    assert transaction.status == TransactionStatus.COMPLETED
    assert service.get_account("tenant-a", source_id).balance == Decimal("75.00")
    assert service.get_account("tenant-a", destination_id).balance == Decimal("25.00")

    entries = service.list_transaction_entries("tenant-a", transaction.id)
    assert len(entries) == 2
    assert {entry.entry_type for entry in entries} == {EntryType.DEBIT, EntryType.CREDIT}
    assert sum(entry.amount for entry in entries if entry.entry_type == EntryType.DEBIT) == Decimal("25.00")
    assert sum(entry.amount for entry in entries if entry.entry_type == EntryType.CREDIT) == Decimal("25.00")
    assert all(entry.verify() for entry in entries)
    assert all(entry.hash_version == 2 for entry in entries)
    assert all(entry.timestamp.tzinfo is not None for entry in entries)


def test_transfer_rejects_same_source_and_destination_account(service):
    source_id, _ = seed_pair(service, "tenant-a", "a8")
    with pytest.raises(InvalidTransactionError, match="Distinct source and destination accounts are required"):
        service.transfer("tenant-a", "self-transfer", source_id, source_id, Decimal("10.00"))

    assert service.get_account("tenant-a", source_id).balance == Decimal("100.00")
    with service._uow.begin() as uow:
        assert uow.transactions.get_by_idempotency_key_for_tenant("tenant-a", "self-transfer") is None
        assert uow.ledger.get_by_account_for_tenant("tenant-a", source_id) == []


def test_idempotent_replay_does_not_debit_twice(service):
    source_id, destination_id = seed_pair(service, "tenant-a", "a2")
    first = service.transfer("tenant-a", "same-key", source_id, destination_id, Decimal("30.00"))
    replay = service.transfer("tenant-a", "same-key", source_id, destination_id, Decimal("30.00"))

    assert replay.id == first.id
    assert service.get_account("tenant-a", source_id).balance == Decimal("70.00")
    assert len(service.list_transaction_entries("tenant-a", first.id)) == 2


def test_idempotency_key_cannot_be_reused_for_different_transfer(service):
    source_id, destination_id = seed_pair(service, "tenant-a", "a3")
    _, other_destination_id = seed_pair(service, "tenant-a", "a4")
    service.transfer("tenant-a", "same-key", source_id, destination_id, Decimal("10.00"))

    with pytest.raises(IdempotencyConflictError):
        service.transfer("tenant-a", "same-key", source_id, other_destination_id, Decimal("10.00"))


def test_failed_transfer_rolls_back_all_persisted_state(service):
    source_id, destination_id = seed_pair(service, "tenant-a", "a5", balance="5.00")

    with pytest.raises(InsufficientFundsError):
        service.transfer("tenant-a", "too-large", source_id, destination_id, Decimal("50.00"))

    assert service.get_account("tenant-a", source_id).balance == Decimal("5.00")
    assert service.get_account("tenant-a", destination_id).balance == Decimal("0.00")
    with service._uow.begin() as uow:
        assert uow.transactions.get_by_idempotency_key_for_tenant("tenant-a", "too-large") is None


def test_tenant_scoped_accounts_and_idempotency_are_independent(service):
    source_a, destination_a = seed_pair(service, "tenant-a", "a6")
    source_b, destination_b = seed_pair(service, "tenant-b", "b6")

    transaction_a = service.transfer("tenant-a", "shared-key", source_a, destination_a, Decimal("10.00"))
    transaction_b = service.transfer("tenant-b", "shared-key", source_b, destination_b, Decimal("10.00"))

    assert transaction_a.id != transaction_b.id
    assert transaction_a.tenant_id == "tenant-a"
    assert transaction_b.tenant_id == "tenant-b"
    with pytest.raises(AccountNotFoundError):
        service.get_account("tenant-a", source_b)


def test_partial_database_update_failure_rolls_back_transaction_and_ledger(service, monkeypatch):
    source_id, destination_id = seed_pair(service, "tenant-a", "a7")
    original_update = AccountRepository.update_for_tenant
    calls = 0

    def fail_after_second_update(repository, tenant_id, account):
        nonlocal calls
        calls += 1
        result = original_update(repository, tenant_id, account)
        if calls == 2:
            raise RuntimeError("simulated persistence failure after account updates")
        return result

    monkeypatch.setattr(AccountRepository, "update_for_tenant", fail_after_second_update)
    with pytest.raises(RuntimeError, match="simulated persistence failure"):
        service.transfer("tenant-a", "rollback-key", source_id, destination_id, Decimal("20.00"))

    assert service.get_account("tenant-a", source_id).balance == Decimal("100.00")
    assert service.get_account("tenant-a", destination_id).balance == Decimal("0.00")
    with service._uow.begin() as uow:
        assert uow.transactions.get_by_idempotency_key_for_tenant("tenant-a", "rollback-key") is None
        assert uow.ledger.get_by_account_for_tenant("tenant-a", source_id) == []
        assert uow.ledger.get_by_account_for_tenant("tenant-a", destination_id) == []


def test_shared_unit_of_work_uses_distinct_sessions_per_thread():
    uow = UnitOfWork("sqlite:///:memory:")
    barrier = Barrier(2)

    def open_context():
        with uow.begin() as active:
            session = active.session
            barrier.wait(timeout=5)
            return session

    with ThreadPoolExecutor(max_workers=2) as executor:
        sessions = list(executor.map(lambda _: open_context(), range(2)))

    assert sessions[0] is not sessions[1]

@pytest.mark.parametrize('amount', [Decimal('NaN'), Decimal('Infinity'), Decimal('-Infinity')])
def test_transfer_rejects_non_finite_amounts_before_any_mutation(service, amount):
    source_id, destination_id = seed_pair(service, 'tenant-a', 'af')
    with pytest.raises(InvalidTransactionError, match='finite'):
        service.transfer('tenant-a', 'non-finite', source_id, destination_id, amount)
    assert service.get_account('tenant-a', source_id).balance == Decimal('100.00')
    assert service.get_account('tenant-a', destination_id).balance == Decimal('0.00')
    with service._uow.begin() as uow:
        assert uow.transactions.get_by_idempotency_key_for_tenant('tenant-a', 'non-finite') is None


@pytest.mark.parametrize("amount", [1.0, 1, "1.00", None])
def test_transfer_rejects_non_decimal_amounts_before_any_mutation(service, amount):
    source_id, destination_id = seed_pair(service, "tenant-a", "ad")
    with pytest.raises(InvalidTransactionError, match="must be a Decimal"):
        service.transfer("tenant-a", "non-decimal", source_id, destination_id, amount)
    assert service.get_account("tenant-a", source_id).balance == Decimal("100.00")
    assert service.get_account("tenant-a", destination_id).balance == Decimal("0.00")
    with service._uow.begin() as uow:
        assert uow.transactions.get_by_idempotency_key_for_tenant("tenant-a", "non-decimal") is None


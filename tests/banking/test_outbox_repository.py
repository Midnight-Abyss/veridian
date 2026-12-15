"""Transactional outbox persistence and worker-lease contract tests."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from decimal import Decimal

import pytest
from sqlalchemy import select

from veridian.banking.account import Account
from veridian.banking.customer import Customer
from veridian.banking.enums import AccountStatus, AccountType
from veridian.banking.repositories import UnitOfWork
from veridian.banking.repositories.outbox_repository import OutboxEventModel, OutboxRepository
from veridian.banking.services.persistent_banking_service import PersistentBankingService


@pytest.fixture()
def banking():
    uow = UnitOfWork("sqlite:///:memory:")
    uow.create_tables()
    service = PersistentBankingService(uow)

    customer = Customer(
        id="outbox-customer",
        tenant_id="tenant-a",
        first_name="Outbox",
        last_name="Tester",
        email="outbox@example.test",
    )
    service.save_customer(customer)
    service.save_account(Account(
        id="outbox-source",
        tenant_id="tenant-a",
        customer_id=customer.id,
        account_number="9100000001",
        type=AccountType.CHECKING,
        status=AccountStatus.ACTIVE,
        balance=Decimal("100.00"),
        available_balance=Decimal("100.00"),
        currency="USD",
    ))
    service.save_account(Account(
        id="outbox-destination",
        tenant_id="tenant-a",
        customer_id=customer.id,
        account_number="9100000002",
        type=AccountType.SAVINGS,
        status=AccountStatus.ACTIVE,
        currency="USD",
    ))
    yield uow, service
    uow._engine.dispose()


def _transfer(service: PersistentBankingService, key: str = "outbox-transfer"):
    return service.transfer(
        "tenant-a",
        key,
        "outbox-source",
        "outbox-destination",
        Decimal("12.50"),
    )


def test_completed_transfer_and_outbox_event_commit_together_and_replay_once(banking):
    uow, service = banking
    transaction = _transfer(service)
    replay = _transfer(service)

    assert replay.id == transaction.id
    with uow.begin(tenant_id="tenant-a") as active:
        events = list(active.session.scalars(
            select(OutboxEventModel).where(OutboxEventModel.tenant_id == "tenant-a")
        ))
        assert len(events) == 1
        assert events[0].event_type == "transfer.completed"
        assert events[0].aggregate_id == transaction.id
        assert events[0].payload["transaction_id"] == transaction.id
        assert events[0].payload["amount"] == "12.50"
        assert events[0].status == "pending"
        assert events[0].attempt_count == 0


def test_outbox_insert_failure_rolls_back_transfer_and_ledger(banking, monkeypatch):
    uow, service = banking

    def fail_enqueue(*_args, **_kwargs):
        raise RuntimeError("simulated outbox persistence failure")

    monkeypatch.setattr(OutboxRepository, "enqueue", fail_enqueue)
    with pytest.raises(RuntimeError, match="outbox persistence failure"):
        _transfer(service, "rollback-outbox")

    assert service.get_account("tenant-a", "outbox-source").balance == Decimal("100.00")
    assert service.get_account("tenant-a", "outbox-destination").balance == Decimal("0.00")
    with uow.begin(tenant_id="tenant-a") as active:
        assert active.transactions.get_by_idempotency_key_for_tenant(
            "tenant-a", "rollback-outbox"
        ) is None
        assert list(active.session.scalars(select(OutboxEventModel))) == []


def test_claim_is_tenant_scoped_and_delivery_requires_lease_owner(banking):
    uow, service = banking
    transaction = _transfer(service)

    with uow.begin(tenant_id="tenant-a") as active:
        claimed = active.outbox.claim_batch("tenant-a", "worker-a")
        assert len(claimed) == 1
        event_id = claimed[0].id
        assert claimed[0].aggregate_id == transaction.id
        assert active.outbox.claim_batch("tenant-b", "worker-b") == []

    with uow.begin(tenant_id="tenant-a") as active:
        assert active.outbox.mark_delivered("tenant-a", event_id, "worker-b") is False
        assert active.outbox.mark_delivered("tenant-a", event_id, "worker-a") is True

    with uow.begin(tenant_id="tenant-a") as active:
        event = active.session.get(OutboxEventModel, event_id)
        assert event.status == "delivered"
        assert event.delivered_at is not None
        assert event.locked_by is None


def test_failed_delivery_retries_then_dead_letters(banking):
    uow, service = banking
    _transfer(service)

    with uow.begin(tenant_id="tenant-a") as active:
        event = active.outbox.claim_batch("tenant-a", "worker-a")[0]
        event_id = event.id
        assert active.outbox.mark_failed(
            "tenant-a", event_id, "worker-a", "temporary failure",
            retry_delay_seconds=60, max_attempts=2,
        ) == "pending"

    with uow.begin(tenant_id="tenant-a") as active:
        assert active.outbox.claim_batch("tenant-a", "worker-b") == []
        event = active.session.get(OutboxEventModel, event_id)
        event.available_at = datetime.now(timezone.utc) - timedelta(seconds=1)

    with uow.begin(tenant_id="tenant-a") as active:
        event = active.outbox.claim_batch("tenant-a", "worker-b")[0]
        assert event.attempt_count == 2
        assert active.outbox.mark_failed(
            "tenant-a", event_id, "worker-b", "permanent failure",
            retry_delay_seconds=60, max_attempts=2,
        ) == "dead"

    with uow.begin(tenant_id="tenant-a") as active:
        event = active.session.get(OutboxEventModel, event_id)
        assert event.status == "dead"
        assert event.last_error == "permanent failure"
        assert active.outbox.claim_batch("tenant-a", "worker-c") == []


@pytest.mark.parametrize("limit", [0, -1, 251])
def test_claim_rejects_unbounded_or_empty_batch_sizes(banking, limit):
    uow, _ = banking
    with uow.begin(tenant_id="tenant-a") as active:
        with pytest.raises(ValueError, match="batch limit"):
            active.outbox.claim_batch("tenant-a", "worker", limit=limit)

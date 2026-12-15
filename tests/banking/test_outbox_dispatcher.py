"""Laboratory tests for outbox dispatch lifecycle and failure boundaries."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

from sqlalchemy import select

from veridian.banking.repositories.outbox_repository import OutboxEventModel
from veridian.banking.services.outbox_dispatcher import OutboxDispatcher
from veridian.banking.repositories.unit_of_work import UnitOfWork


def _uow_with_event():
    uow = UnitOfWork("sqlite:///:memory:")
    uow.create_tables()
    with uow.begin(tenant_id="tenant-lab") as active:
        active.outbox.enqueue(
            "tenant-lab", "lab.event", "aggregate-1", "dedupe-1", {"value": 7}
        )
    return uow


def _event(uow):
    with uow.begin(tenant_id="tenant-lab") as active:
        return active.session.scalar(select(OutboxEventModel))


def test_dispatcher_delivers_and_acknowledges_outside_claim_transaction():
    uow = _uow_with_event()
    received = []
    dispatcher = OutboxDispatcher(
        uow, {"lab.event": received.append}, worker_id="lab-worker"
    )

    result = dispatcher.dispatch_batch("tenant-lab")

    assert result == {"claimed": 1, "delivered": 1, "retried": 0, "dead": 0, "unhandled": 0}
    assert received[0]["id"] == _event(uow).id
    assert received[0]["payload"] == {"value": 7}
    assert _event(uow).status == "delivered"
    uow._engine.dispose()


def test_dispatcher_records_handler_failure_for_retry():
    uow = _uow_with_event()

    def fail(_event):
        raise OSError("simulated downstream outage")

    dispatcher = OutboxDispatcher(
        uow, {"lab.event": fail}, worker_id="lab-worker",
        retry_delay_seconds=30, max_attempts=3,
    )
    result = dispatcher.dispatch_batch("tenant-lab")

    assert result["retried"] == 1
    event = _event(uow)
    assert event.status == "pending"
    assert event.last_error == "OSError: simulated downstream outage"
    assert event.locked_by is None
    uow._engine.dispose()


def test_dispatcher_dead_letters_after_bounded_attempts():
    uow = _uow_with_event()
    with uow.begin(tenant_id="tenant-lab") as active:
        event = active.session.scalar(select(OutboxEventModel))
        event.attempt_count = 2
        event.available_at = datetime.now(timezone.utc) - timedelta(seconds=1)

    dispatcher = OutboxDispatcher(
        uow, {"lab.event": lambda _event: (_ for _ in ()).throw(RuntimeError("terminal"))},
        worker_id="lab-worker", max_attempts=3,
    )
    result = dispatcher.dispatch_batch("tenant-lab")

    assert result["dead"] == 1
    assert _event(uow).status == "dead"
    uow._engine.dispose()


def test_dispatcher_unhandled_event_fails_closed_into_retry_state():
    uow = _uow_with_event()
    dispatcher = OutboxDispatcher(uow, {"other.event": lambda _event: None}, worker_id="lab-worker")

    result = dispatcher.dispatch_batch("tenant-lab")

    assert result["unhandled"] == 1
    assert result["retried"] == 1
    assert _event(uow).status == "pending"
    uow._engine.dispose()

"""Laboratory tests for outbox dispatch lifecycle and failure boundaries."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from threading import Event

from sqlalchemy import select

from veridian.banking.repositories.outbox_repository import OutboxEventModel
from veridian.banking.repositories.unit_of_work import UnitOfWork
from veridian.banking.services.outbox_dispatcher import OutboxDispatcher, OutboxWorker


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


def test_dispatcher_crash_after_handler_is_at_least_once_and_reuses_event_id():
    inner = _uow_with_event()
    delivered_ids = []

    class CrashBeforeAck:
        def __init__(self, delegate):
            self.delegate = delegate
            self.calls = 0

        def begin(self, **kwargs):
            self.calls += 1
            if self.calls == 2:
                raise RuntimeError("simulated process crash before acknowledgement")
            return self.delegate.begin(**kwargs)

    crashing = OutboxDispatcher(
        CrashBeforeAck(inner), {"lab.event": lambda event: delivered_ids.append(event["id"])},
        worker_id="worker-before-crash", lease_seconds=5,
    )
    try:
        crashing.dispatch_batch("tenant-lab")
        raise AssertionError("simulated crash should interrupt acknowledgement")
    except RuntimeError as exc:
        assert "before acknowledgement" in str(exc)

    stranded = _event(inner)
    assert stranded.status == "processing"
    assert len(delivered_ids) == 1

    with inner.begin(tenant_id="tenant-lab") as active:
        stranded = active.session.scalar(select(OutboxEventModel))
        stranded.locked_at = datetime.now(timezone.utc) - timedelta(seconds=10)

    recovered = OutboxDispatcher(
        inner, {"lab.event": lambda event: delivered_ids.append(event["id"])},
        worker_id="worker-after-restart", lease_seconds=5,
    )
    result = recovered.dispatch_batch("tenant-lab")

    assert result["delivered"] == 1
    assert len(delivered_ids) == 2
    assert delivered_ids[0] == delivered_ids[1]
    assert _event(inner).status == "delivered"
    inner._engine.dispose()


def test_dispatcher_bounds_and_sanitizes_persisted_handler_error():
    uow = _uow_with_event()

    def fail(_event):
        raise RuntimeError("downstream\n" + "x" * 5000)

    dispatcher = OutboxDispatcher(
        uow, {"lab.event": fail}, worker_id="lab-worker",
    )
    result = dispatcher.dispatch_batch("tenant-lab")

    assert result["retried"] == 1
    error = _event(uow).last_error
    assert len(error) <= 1024
    assert "\n" not in error
    assert error.startswith("RuntimeError: downstream ")
    uow._engine.dispose()


def test_managed_worker_start_stop_is_cooperative_and_idempotent():
    uow = _uow_with_event()
    polled = Event()

    def tenants():
        polled.set()
        return []

    worker = OutboxWorker(
        OutboxDispatcher(uow, {"lab.event": lambda _event: None}, worker_id="managed-lab"),
        tenants,
        poll_interval_seconds=0.05,
    )
    try:
        assert worker.is_running is False
        worker.start()
        assert polled.wait(2)
        assert worker.is_running is True
        try:
            worker.start()
            raise AssertionError("duplicate worker start should be rejected")
        except RuntimeError as exc:
            assert "already running" in str(exc)
        assert worker.stop(timeout=2) is True
        assert worker.is_running is False
        assert worker.stop(timeout=0) is True
    finally:
        worker.stop(timeout=2)
        uow._engine.dispose()


def test_managed_worker_dispatches_only_explicit_deduplicated_tenants():
    uow = _uow_with_event()
    received = []
    dispatcher = OutboxDispatcher(
        uow, {"lab.event": received.append}, worker_id="managed-once"
    )
    worker = OutboxWorker(
        dispatcher, lambda: ["tenant-lab", "tenant-lab"],
        poll_interval_seconds=0.05,
    )
    try:
        result = worker.run_once()
        assert list(result) == ["tenant-lab"]
        assert result["tenant-lab"]["delivered"] == 1
        assert len(received) == 1
    finally:
        uow._engine.dispose()


def test_managed_worker_rejects_invalid_tenant_provider_output():
    uow = _uow_with_event()
    worker = OutboxWorker(
        OutboxDispatcher(uow, {"lab.event": lambda _event: None}),
        lambda: ["tenant-lab", ""],
    )
    try:
        try:
            worker.run_once()
            raise AssertionError("invalid tenant must be rejected")
        except ValueError as exc:
            assert "invalid tenant" in str(exc)
    finally:
        uow._engine.dispose()


def test_managed_worker_stop_reports_timeout_then_joins_after_handler_finishes(tmp_path):
    # A file-backed SQLite database is required because the worker uses a
    # separate thread; sqlite:///:memory: would create a different DB per thread.
    uow = UnitOfWork(f"sqlite:///{tmp_path / 'worker.db'}")
    uow.create_tables()
    with uow.begin(tenant_id="tenant-lab") as active:
        active.outbox.enqueue(
            "tenant-lab", "lab.event", "aggregate-1", "dedupe-1", {"value": 7}
        )
    handler_started = Event()
    release_handler = Event()

    def blocked_handler(_event):
        handler_started.set()
        assert release_handler.wait(2)

    worker = OutboxWorker(
        OutboxDispatcher(uow, {"lab.event": blocked_handler}, worker_id="managed-blocked"),
        lambda: ["tenant-lab"],
        poll_interval_seconds=0.05,
    )
    try:
        worker.start()
        assert handler_started.wait(2)
        assert worker.stop(timeout=0.01) is False
        assert worker.is_running is True
        release_handler.set()
        assert worker.stop(timeout=2) is True
        assert worker.is_running is False
    finally:
        release_handler.set()
        worker.stop(timeout=2)
        uow._engine.dispose()


def test_managed_worker_recovers_after_transient_tenant_provider_error():
    uow = _uow_with_event()
    recovered = Event()
    attempts = 0

    def tenants():
        nonlocal attempts
        attempts += 1
        if attempts == 1:
            raise OSError("temporary tenant registry outage")
        recovered.set()
        return []

    worker = OutboxWorker(
        OutboxDispatcher(uow, {"lab.event": lambda _event: None}, worker_id="managed-recovery"),
        tenants,
        poll_interval_seconds=0.05,
    )
    try:
        worker.start()
        assert recovered.wait(2)
        assert worker.stop(timeout=2) is True
        assert worker.last_error is None
        assert worker.last_result == {}
    finally:
        worker.stop(timeout=2)
        uow._engine.dispose()

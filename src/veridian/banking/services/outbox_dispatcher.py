"""Synchronous, at-least-once dispatcher for the persistent transactional outbox.

Handlers must be idempotent on event_id: a process can fail after the external
side effect succeeds but before the delivery acknowledgement commits.
"""
from __future__ import annotations

from collections.abc import Callable, Mapping
from typing import TYPE_CHECKING, Any
from uuid import uuid4

if TYPE_CHECKING:
    from veridian.banking.repositories.unit_of_work import UnitOfWork


EventHandler = Callable[[dict[str, Any]], None]
MAX_OUTBOX_ERROR_CHARS = 1024


def _bounded_error(exc: Exception) -> str:
    """Bound persisted handler errors and remove control characters from log text."""
    try:
        message = str(exc)
    except Exception:
        message = "<unprintable exception>"
    safe_message = "".join(character if character.isprintable() else " " for character in message)
    return f"{type(exc).__name__[:80]}: {safe_message}"[:MAX_OUTBOX_ERROR_CHARS]


class OutboxDispatcher:
    """Claim in a short transaction, deliver outside it, then acknowledge."""

    def __init__(
        self,
        uow: UnitOfWork,
        handlers: Mapping[str, EventHandler],
        *,
        worker_id: str | None = None,
        batch_size: int = 25,
        lease_seconds: int = 60,
        retry_delay_seconds: int = 30,
        max_attempts: int = 8,
    ) -> None:
        if not handlers or any(not isinstance(key, str) or not key for key in handlers):
            raise ValueError("At least one named outbox event handler is required")
        if not 1 <= batch_size <= 250:
            raise ValueError("batch_size must be between 1 and 250")
        if not 5 <= lease_seconds <= 3600:
            raise ValueError("lease_seconds must be between 5 and 3600")
        if not 1 <= retry_delay_seconds <= 86400:
            raise ValueError("retry_delay_seconds must be between 1 and 86400")
        if not 1 <= max_attempts <= 100:
            raise ValueError("max_attempts must be between 1 and 100")
        self._uow = uow
        self._handlers = dict(handlers)
        self.worker_id = worker_id or f"outbox-{uuid4()}"
        if not isinstance(self.worker_id, str) or not self.worker_id.strip() or len(self.worker_id) > 128:
            raise ValueError("worker_id must contain 1 to 128 characters")
        self.batch_size = batch_size
        self.lease_seconds = lease_seconds
        self.retry_delay_seconds = retry_delay_seconds
        self.max_attempts = max_attempts

    def dispatch_batch(self, tenant_id: str) -> dict[str, int]:
        """Deliver one claimed batch. A handler receives a stable event_id for dedupe."""
        if not isinstance(tenant_id, str) or not tenant_id.strip() or len(tenant_id) > 128:
            raise ValueError("A valid tenant_id is required")

        # Copy scalar data before closing the claim transaction. No DB session is
        # held open while user code or a network-facing handler runs.
        with self._uow.begin(tenant_id=tenant_id) as active:
            claimed = active.outbox.claim_batch(
                tenant_id, self.worker_id, self.batch_size, self.lease_seconds
            )
            batch: list[dict[str, Any]] = [
                {
                    "id": event.id,
                    "tenant_id": event.tenant_id,
                    "event_type": event.event_type,
                    "aggregate_id": event.aggregate_id,
                    "dedupe_key": event.dedupe_key,
                    "payload": dict(event.payload),
                    "attempt_count": event.attempt_count,
                }
                for event in claimed
            ]

        result = {"claimed": len(batch), "delivered": 0, "retried": 0, "dead": 0, "unhandled": 0}
        for event in batch:
            handler = self._handlers.get(event["event_type"])
            if handler is None:
                error = f"No handler registered for event type: {event['event_type']}"
                result["unhandled"] += 1
                status = self._record_failure(tenant_id, event["id"], error)
                result["dead" if status == "dead" else "retried"] += 1
                continue
            try:
                handler(event)
            except Exception as exc:
                status = self._record_failure(tenant_id, event["id"], _bounded_error(exc))
                result["dead" if status == "dead" else "retried"] += 1
                continue

            with self._uow.begin(tenant_id=tenant_id) as active:
                acknowledged = active.outbox.mark_delivered(
                    tenant_id, event["id"], self.worker_id
                )
            if acknowledged:
                result["delivered"] += 1
            else:
                # Lease loss means another worker may retry. Do not claim success.
                result["retried"] += 1
        return result

    def _record_failure(self, tenant_id: str, event_id: str, error: str) -> str | None:
        with self._uow.begin(tenant_id=tenant_id) as active:
            return active.outbox.mark_failed(
                tenant_id,
                event_id,
                self.worker_id,
                error,
                retry_delay_seconds=self.retry_delay_seconds,
                max_attempts=self.max_attempts,
            )

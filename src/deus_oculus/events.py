"""Event streaming abstraction for Deus Oculus.

Provides a pluggable event bus for broadcasting decision events,
audit events, and system state changes to external consumers.

Backends:
- InMemoryEventBus: for testing and single-process dev
- (Future) KafkaEventBus, NATSEventBus: for production streaming
"""

from __future__ import annotations

import json
import logging
import threading
import time
from abc import ABC, abstractmethod
from collections import defaultdict, deque
from collections.abc import Callable
from dataclasses import dataclass, field
from enum import Enum
from typing import Any

logger = logging.getLogger(__name__)


class EventTopic(Enum):
    """Well-known event topics for the platform."""

    DECISION_CREATED = "decision.created"
    DECISION_BLOCKED = "decision.blocked"
    DECISION_REVIEWED = "decision.reviewed"
    AUDIT_RECORDED = "audit.recorded"
    RULE_TRIGGERED = "rule.triggered"
    SYSTEM_HEALTH = "system.health"


@dataclass(frozen=True)
class StreamEvent:
    """An event published to the event bus."""

    topic: str
    key: str  # partition key (tenant_id or transaction_id)
    payload: dict[str, Any]
    timestamp: float = field(default_factory=time.time)
    source: str = "deus-oculus"

    def to_json(self) -> str:
        return json.dumps(
            {
                "topic": self.topic,
                "key": self.key,
                "payload": self.payload,
                "timestamp": self.timestamp,
                "source": self.source,
            },
            sort_keys=True,
        )


EventHandler = Callable[[StreamEvent], None]


class EventBus(ABC):
    """Abstract event bus interface."""

    @abstractmethod
    def publish(self, event: StreamEvent) -> None:
        """Publish an event to the bus."""

    @abstractmethod
    def subscribe(self, topic: str, handler: EventHandler) -> None:
        """Register a handler for a topic."""

    @abstractmethod
    def close(self) -> None:
        """Shutdown the bus cleanly."""


class InMemoryEventBus(EventBus):
    """In-process event bus for testing and development.

    Handles are called synchronously on the publishing thread.
    Stores recent events for inspection.
    """

    def __init__(self, max_history: int = 1000) -> None:
        self._handlers: dict[str, list[EventHandler]] = defaultdict(list)
        self._history: deque[StreamEvent] = deque(maxlen=max_history)
        self._lock = threading.Lock()
        self._closed = False

    def publish(self, event: StreamEvent) -> None:
        if self._closed:
            raise RuntimeError("event bus is closed")
        with self._lock:
            self._history.append(event)
            handlers = list(self._handlers.get(event.topic, []))
        for handler in handlers:
            try:
                handler(event)
            except Exception:
                logger.exception(
                    "event_handler_error",
                    extra={
                        "topic": event.topic,
                        "key": event.key,
                    },
                )

    def subscribe(self, topic: str, handler: EventHandler) -> None:
        with self._lock:
            self._handlers[topic].append(handler)

    def close(self) -> None:
        self._closed = True

    def get_history(self, topic: str | None = None, limit: int = 50) -> list[StreamEvent]:
        """Return recent events, optionally filtered by topic."""
        with self._lock:
            events = list(self._history)
        if topic:
            events = [e for e in events if e.topic == topic]
        return events[-limit:]


class AsyncEventBus(EventBus):
    """Wraps any EventBus to make publish calls non-blocking.

    Uses a background thread with a bounded queue for backpressure.
    """

    def __init__(self, inner: EventBus, queue_size: int = 10_000) -> None:
        self._inner = inner
        self._queue: deque[StreamEvent] = deque(maxlen=queue_size)
        self._lock = threading.Lock()
        self._event = threading.Event()
        self._closed = False
        self._worker = threading.Thread(target=self._drain, daemon=True)
        self._worker.start()

    def publish(self, event: StreamEvent) -> None:
        if self._closed:
            raise RuntimeError("async event bus is closed")
        with self._lock:
            self._queue.append(event)
        self._event.set()

    def subscribe(self, topic: str, handler: EventHandler) -> None:
        self._inner.subscribe(topic, handler)

    def close(self) -> None:
        self._closed = True
        self._event.set()
        self._worker.join(timeout=5.0)
        self._inner.close()

    def _drain(self) -> None:
        while not self._closed:
            self._event.wait(timeout=1.0)
            self._event.clear()
            while True:
                with self._lock:
                    if not self._queue:
                        break
                    event = self._queue.popleft()
                try:
                    self._inner.publish(event)
                except Exception:
                    logger.exception(
                        "async_publish_error",
                        extra={
                            "topic": event.topic,
                            "key": event.key,
                        },
                    )


# -------------------------------------------------------------------
# Decision event helpers
# -------------------------------------------------------------------


def decision_event(
    tenant_id: str,
    transaction_id: str,
    final_decision: str,
    result: dict[str, Any],
) -> StreamEvent:
    """Create a StreamEvent from a decision result."""
    topic_map = {
        "block": EventTopic.DECISION_BLOCKED.value,
        "review": EventTopic.DECISION_REVIEWED.value,
    }
    topic = topic_map.get(final_decision, EventTopic.DECISION_CREATED.value)

    return StreamEvent(
        topic=topic,
        key=tenant_id,
        payload={
            "tenant_id": tenant_id,
            "transaction_id": transaction_id,
            "final_decision": final_decision,
            "deterministic_decision": result.get("deterministicDecision", ""),
            "artifact_hash": result.get("audit", {}).get("artifactHash", ""),
            "rule_analysis": result.get("ruleAnalysis"),
        },
    )

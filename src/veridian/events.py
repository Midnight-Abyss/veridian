"""Event streaming abstraction for Veridian.

Provides a pluggable event bus for broadcasting decision events,
audit events, and system state changes to external consumers.

Backends:
- InMemoryEventBus: for testing and single-process development
- (Future) durable Kafka/NATS adapters for production streaming
"""

from __future__ import annotations

import copy
import json
import logging
import queue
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
    key: str
    payload: dict[str, Any]
    timestamp: float = field(default_factory=time.time)
    source: str = "veridian"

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

    Handlers are called synchronously on the publishing thread.
    Recent history is retained as defensive copies.
    """

    def __init__(self, max_history: int = 1000) -> None:
        if max_history < 0:
            raise ValueError("max_history must be non-negative")
        self._handlers: dict[str, list[EventHandler]] = defaultdict(list)
        self._history: deque[StreamEvent] = deque(maxlen=max_history)
        self._lock = threading.Lock()
        self._closed = False

    def publish(self, event: StreamEvent) -> None:
        with self._lock:
            if self._closed:
                raise RuntimeError("event bus is closed")
            self._history.append(copy.deepcopy(event))
            handlers = list(self._handlers.get(event.topic, []))
        for handler in handlers:
            try:
                handler(copy.deepcopy(event))
            except Exception:
                logger.exception(
                    "event_handler_error",
                    extra={"topic": event.topic, "key": event.key},
                )

    def subscribe(self, topic: str, handler: EventHandler) -> None:
        with self._lock:
            if self._closed:
                raise RuntimeError("event bus is closed")
            self._handlers[topic].append(handler)

    def close(self) -> None:
        with self._lock:
            self._closed = True

    def get_history(self, topic: str | None = None, limit: int = 50) -> list[StreamEvent]:
        """Return defensive copies of recent events, optionally filtered by topic."""
        if limit < 0:
            raise ValueError("limit must be non-negative")
        with self._lock:
            events = list(self._history)
        if topic:
            events = [event for event in events if event.topic == topic]
        return copy.deepcopy(events[-limit:] if limit else [])


class AsyncEventBus(EventBus):
    """Wraps an EventBus with a bounded, non-blocking publish queue.

    Queue saturation is explicit: publish raises BufferError rather than
    silently evicting an older event. close() stops new publications and
    drains already accepted events before closing the inner bus.
    """

    def __init__(self, inner: EventBus, queue_size: int = 10_000) -> None:
        if queue_size < 1:
            raise ValueError("queue_size must be at least 1")
        self._inner = inner
        self._queue: queue.Queue[StreamEvent | object] = queue.Queue(
            maxsize=queue_size + 1
        )
        self._queue_size = queue_size
        self._sentinel = object()
        self._lock = threading.Lock()
        self._closed = False
        self._inner_closed = False
        self._worker = threading.Thread(target=self._drain, daemon=True)
        self._worker.start()

    def publish(self, event: StreamEvent) -> None:
        with self._lock:
            if self._closed:
                raise RuntimeError("async event bus is closed")
            if self._queue.qsize() >= self._queue_size:
                raise BufferError("async event queue is full")
            self._queue.put_nowait(copy.deepcopy(event))

    def subscribe(self, topic: str, handler: EventHandler) -> None:
        with self._lock:
            if self._closed:
                raise RuntimeError("async event bus is closed")
            self._inner.subscribe(topic, handler)

    def close(self) -> None:
        with self._lock:
            if not self._closed:
                self._closed = True
                # One queue slot is reserved for the shutdown sentinel.
                self._queue.put_nowait(self._sentinel)
        self._worker.join(timeout=5.0)
        if self._worker.is_alive():
            raise TimeoutError("async event bus worker did not stop within 5 seconds")
        with self._lock:
            if not self._inner_closed:
                self._inner.close()
                self._inner_closed = True

    def _drain(self) -> None:
        while True:
            item = self._queue.get()
            try:
                if item is self._sentinel:
                    return
                assert isinstance(item, StreamEvent)
                try:
                    self._inner.publish(item)
                except Exception:
                    logger.exception(
                        "async_publish_error",
                        extra={"topic": item.topic, "key": item.key},
                    )
            finally:
                self._queue.task_done()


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

"""Tests for the event streaming bus."""

from __future__ import annotations

import threading

import pytest

from veridian.events import (
    AsyncEventBus,
    EventTopic,
    InMemoryEventBus,
    StreamEvent,
    decision_event,
)


def _make_event(topic: str = EventTopic.DECISION_CREATED.value) -> StreamEvent:
    return StreamEvent(
        topic=topic,
        key="test-tenant",
        payload={"transaction_id": "txn-001", "decision": "block"},
    )


class TestInMemoryEventBus:
    def test_publish_and_history(self):
        bus = InMemoryEventBus()
        bus.publish(_make_event())
        history = bus.get_history()
        assert len(history) == 1
        assert history[0].key == "test-tenant"

    def test_subscribe_receives_event(self):
        bus = InMemoryEventBus()
        received = []
        bus.subscribe(EventTopic.DECISION_CREATED.value, lambda event: received.append(event))
        bus.publish(_make_event())
        assert len(received) == 1

    def test_topic_filtering(self):
        bus = InMemoryEventBus()
        received = []
        bus.subscribe(EventTopic.DECISION_BLOCKED.value, lambda event: received.append(event))
        bus.publish(_make_event(EventTopic.DECISION_CREATED.value))
        assert len(received) == 0

    def test_history_filter_by_topic(self):
        bus = InMemoryEventBus()
        bus.publish(_make_event(EventTopic.DECISION_CREATED.value))
        bus.publish(_make_event(EventTopic.DECISION_BLOCKED.value))
        bus.publish(_make_event(EventTopic.DECISION_CREATED.value))
        assert len(bus.get_history(EventTopic.DECISION_BLOCKED.value)) == 1
        assert len(bus.get_history(EventTopic.DECISION_CREATED.value)) == 2

    def test_close_prevents_publish_and_subscribe(self):
        bus = InMemoryEventBus()
        bus.close()
        with pytest.raises(RuntimeError, match="closed"):
            bus.publish(_make_event())
        with pytest.raises(RuntimeError, match="closed"):
            bus.subscribe("topic", lambda event: None)

    def test_handler_exception_does_not_crash(self):
        bus = InMemoryEventBus()
        bus.subscribe(EventTopic.DECISION_CREATED.value, lambda event: 1 / 0)
        bus.publish(_make_event())
        assert len(bus.get_history()) == 1

    def test_history_isolated_from_input_and_reader_mutation(self):
        bus = InMemoryEventBus()
        event = _make_event()
        bus.publish(event)
        event.payload["decision"] = "allow"
        first_read = bus.get_history()
        assert first_read[0].payload["decision"] == "block"
        first_read[0].payload["decision"] = "review"
        assert bus.get_history()[0].payload["decision"] == "block"

    def test_negative_history_limit_rejected(self):
        with pytest.raises(ValueError, match="limit"):
            InMemoryEventBus().get_history(limit=-1)


class TestAsyncEventBus:
    def test_async_publish_and_close_drain(self):
        inner = InMemoryEventBus()
        entered = threading.Event()
        release = threading.Event()
        received = []

        def blocking_handler(event):
            entered.set()
            assert release.wait(timeout=2)
            received.append(event)

        inner.subscribe(EventTopic.DECISION_CREATED.value, blocking_handler)
        bus = AsyncEventBus(inner, queue_size=2)
        bus.publish(_make_event())
        assert entered.wait(timeout=1)
        bus.publish(_make_event())
        closer = threading.Thread(target=bus.close)
        closer.start()
        release.set()
        closer.join(timeout=2)
        assert not closer.is_alive()
        assert len(received) == 2
        assert len(inner.get_history()) == 2

    def test_queue_saturation_is_explicit(self):
        inner = InMemoryEventBus()
        entered = threading.Event()
        release = threading.Event()

        def blocking_handler(event):
            entered.set()
            assert release.wait(timeout=2)

        inner.subscribe(EventTopic.DECISION_CREATED.value, blocking_handler)
        bus = AsyncEventBus(inner, queue_size=1)
        bus.publish(_make_event())
        assert entered.wait(timeout=1)
        bus.publish(_make_event())
        with pytest.raises(BufferError, match="full"):
            bus.publish(_make_event())
        release.set()
        bus.close()
        assert len(inner.get_history()) == 2

    def test_publish_after_close_rejected(self):
        bus = AsyncEventBus(InMemoryEventBus())
        bus.close()
        with pytest.raises(RuntimeError, match="closed"):
            bus.publish(_make_event())

    def test_invalid_queue_size_rejected(self):
        with pytest.raises(ValueError, match="queue_size"):
            AsyncEventBus(InMemoryEventBus(), queue_size=0)


class TestDecisionEventHelper:
    def test_block_creates_blocked_topic(self):
        event = decision_event(
            "t1",
            "txn-1",
            "block",
            {
                "deterministicDecision": "block",
                "audit": {"artifactHash": "h1"},
            },
        )
        assert event.topic == EventTopic.DECISION_BLOCKED.value

    def test_review_creates_reviewed_topic(self):
        event = decision_event(
            "t1",
            "txn-1",
            "review",
            {
                "deterministicDecision": "review",
                "audit": {"artifactHash": "h1"},
            },
        )
        assert event.topic == EventTopic.DECISION_REVIEWED.value

    def test_allow_creates_generic_topic(self):
        event = decision_event(
            "t1",
            "txn-1",
            "allow",
            {
                "deterministicDecision": "allow",
                "audit": {"artifactHash": "h1"},
            },
        )
        assert event.topic == EventTopic.DECISION_CREATED.value

    def test_event_serialization(self):
        event = decision_event(
            "t1",
            "txn-1",
            "block",
            {
                "deterministicDecision": "block",
                "audit": {"artifactHash": "h1"},
            },
        )
        data = event.to_json()
        assert "decision.blocked" in data

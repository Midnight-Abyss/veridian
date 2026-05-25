"""Tests for the event streaming bus."""

from __future__ import annotations

import time

from deus_oculus.events import (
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
        bus.subscribe(EventTopic.DECISION_CREATED.value, lambda e: received.append(e))
        bus.publish(_make_event())
        assert len(received) == 1

    def test_topic_filtering(self):
        bus = InMemoryEventBus()
        received = []
        bus.subscribe(EventTopic.DECISION_BLOCKED.value, lambda e: received.append(e))
        bus.publish(_make_event(EventTopic.DECISION_CREATED.value))
        assert len(received) == 0

    def test_history_filter_by_topic(self):
        bus = InMemoryEventBus()
        bus.publish(_make_event(EventTopic.DECISION_CREATED.value))
        bus.publish(_make_event(EventTopic.DECISION_BLOCKED.value))
        bus.publish(_make_event(EventTopic.DECISION_CREATED.value))
        assert len(bus.get_history(EventTopic.DECISION_BLOCKED.value)) == 1
        assert len(bus.get_history(EventTopic.DECISION_CREATED.value)) == 2

    def test_close_prevents_publish(self):
        bus = InMemoryEventBus()
        bus.close()
        try:
            bus.publish(_make_event())
            assert False, "should have raised"
        except RuntimeError:
            pass

    def test_handler_exception_does_not_crash(self):
        bus = InMemoryEventBus()
        bus.subscribe(EventTopic.DECISION_CREATED.value, lambda e: 1 / 0)  # type: ignore[arg-type]
        bus.publish(_make_event())  # should not raise
        assert len(bus.get_history()) == 1


class TestAsyncEventBus:
    def test_async_publish(self):
        inner = InMemoryEventBus()
        bus = AsyncEventBus(inner, queue_size=100)
        bus.publish(_make_event())
        time.sleep(0.3)  # let the worker drain
        assert len(inner.get_history()) == 1
        bus.close()

    def test_async_subscribe(self):
        inner = InMemoryEventBus()
        received = []
        inner.subscribe(EventTopic.DECISION_CREATED.value, lambda e: received.append(e))
        bus = AsyncEventBus(inner)
        bus.publish(_make_event())
        time.sleep(0.3)
        assert len(received) == 1
        bus.close()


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

"""Tests for the webhook dispatch system."""

from __future__ import annotations

import json
from unittest.mock import patch, MagicMock

from deus_oculus.webhooks import (
    DecisionEvent,
    PayloadFormatter,
    WebhookConfig,
    WebhookDispatcher,
    WebhookFormat,
    WebhookRegistry,
)


def _event(decision: str = "block") -> DecisionEvent:
    return DecisionEvent(
        tenant_id="test-tenant",
        transaction_id="txn-001",
        deterministic_decision="review",
        final_decision=decision,
        artifact_hash="abc123",
        composite_score=0.85,
        triggered_rules=["velocity-24h", "amount-anomaly"],
        reasons=["high velocity", "large amount"],
        timestamp="2026-04-08T12:00:00Z",
    )


class TestPayloadFormatter:
    def test_generic_format(self):
        payload = PayloadFormatter.format(_event(), WebhookFormat.GENERIC_JSON)
        assert payload["event_type"] == "fraud_decision"
        assert payload["decision"] == "block"
        assert payload["transaction_id"] == "txn-001"

    def test_jira_format(self):
        payload = PayloadFormatter.format(_event(), WebhookFormat.JIRA)
        assert "fields" in payload
        assert "BLOCK" in payload["fields"]["summary"]
        assert payload["fields"]["priority"]["name"] == "High"

    def test_jira_review_priority(self):
        payload = PayloadFormatter.format(_event("review"), WebhookFormat.JIRA)
        assert payload["fields"]["priority"]["name"] == "Medium"

    def test_servicenow_format(self):
        payload = PayloadFormatter.format(_event(), WebhookFormat.SERVICENOW)
        assert "short_description" in payload
        assert payload["urgency"] == "1"
        assert payload["category"] == "Fraud"


class TestWebhookDispatcher:
    def test_should_dispatch_block(self):
        config = WebhookConfig(url="https://example.com/hook")
        d = WebhookDispatcher(config)
        assert d.should_dispatch(_event("block")) is True

    def test_should_not_dispatch_allow(self):
        config = WebhookConfig(url="https://example.com/hook")
        d = WebhookDispatcher(config)
        assert d.should_dispatch(_event("allow")) is False

    def test_custom_event_filter(self):
        config = WebhookConfig(url="https://example.com/hook", events={"block"})
        d = WebhookDispatcher(config)
        assert d.should_dispatch(_event("review")) is False
        assert d.should_dispatch(_event("block")) is True


class TestWebhookRegistry:
    def test_register_and_notify(self):
        registry = WebhookRegistry()
        config = WebhookConfig(url="https://example.com/hook")
        registry.register(config)
        assert len(registry._dispatchers) == 1

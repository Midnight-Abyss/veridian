"""Tests for the webhook dispatch system."""

from __future__ import annotations

import socket
import threading

import pytest

import veridian.webhooks as webhook_module
from veridian.webhooks import (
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


class TestWebhookConfiguration:
    @pytest.mark.parametrize(
        "url",
        [
            "http://hooks.example.com/alerts",
            "https://user:password@hooks.example.com/alerts",
            "https://hooks.example.com/alerts#fragment",
            "https://hooks.example.com:99999/alerts",
            "https://hooks.example.com:/alerts",
            "https://hooks.example.com:0/alerts",
        ],
    )
    def test_rejects_unsafe_or_malformed_urls(self, url):
        with pytest.raises(ValueError):
            WebhookConfig(url=url)

    @pytest.mark.parametrize(
        "kwargs",
        [
            {"timeout_seconds": 0},
            {"timeout_seconds": float("inf")},
            {"max_retries": 0},
            {"max_retries": 11},
            {"max_concurrency": 0},
            {"max_concurrency": 33},
            {"retry_backoff_seconds": -1},
            {"retry_backoff_seconds": float("nan")},
            {"events": set()},
            {"events": {"block", "delete"}},
            {"headers": {"Content-Length": "0"}},
            {"headers": {"X-Test": "ok\r\nInjected: yes"}},
        ],
    )
    def test_rejects_invalid_delivery_policy(self, kwargs):
        with pytest.raises(ValueError):
            WebhookConfig(url="https://hooks.example.com/alerts", **kwargs)

    def test_configuration_collections_are_immutable_copies(self):
        events = {"block"}
        headers = {"Authorization": "Bearer test"}
        config = WebhookConfig(
            url="https://hooks.example.com/alerts",
            events=events,
            headers=headers,
        )
        events.add("review")
        headers["Authorization"] = "Bearer changed"
        assert config.events == frozenset({"block"})
        assert config.headers["Authorization"] == "Bearer test"
        with pytest.raises(TypeError):
            config.headers["X-New"] = "value"

    def test_redirect_handler_refuses_redirects(self):
        from veridian.webhooks import _NoRedirectHandler

        assert _NoRedirectHandler().redirect_request(
            None, None, 302, "Found", {}, "https://other.example/"
        ) is None


def test_dispatch_bounds_concurrency_and_snapshots_mutable_event_fields(monkeypatch):
    dispatcher = WebhookDispatcher(
        WebhookConfig(url="https://hooks.example.com/alerts", max_concurrency=1)
    )
    started = threading.Event()
    release = threading.Event()
    finished = threading.Event()
    received: list[DecisionEvent] = []

    def blocked_delivery(event: DecisionEvent) -> None:
        received.append(event)
        started.set()
        release.wait(timeout=2)
        finished.set()

    monkeypatch.setattr(dispatcher, "_send_with_retry", blocked_delivery)
    event = _event()
    dispatcher.dispatch(event)
    assert started.wait(timeout=1)
    event.reasons.append("mutated after dispatch")
    with pytest.raises(RuntimeError, match="capacity exhausted"):
        dispatcher.dispatch(_event())
    release.set()
    assert finished.wait(timeout=1)
    assert dispatcher._slots.acquire(timeout=1)
    dispatcher._slots.release()
    assert received[0].reasons == ["high velocity", "large amount"]


def test_webhook_dns_resolution_rejects_private_and_mixed_address_sets(monkeypatch):
    public_record = (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("8.8.8.8", 443))
    private_record = (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("127.0.0.1", 443))

    monkeypatch.setattr(webhook_module.socket, "getaddrinfo", lambda *_args, **_kwargs: [public_record])
    assert webhook_module._resolve_public_webhook_ip("https://hooks.example.test/path") == (
        "hooks.example.test", 443, "8.8.8.8"
    )

    monkeypatch.setattr(
        webhook_module.socket,
        "getaddrinfo",
        lambda *_args, **_kwargs: [public_record, private_record],
    )
    with pytest.raises(ValueError, match="non-public"):
        webhook_module._resolve_public_webhook_ip("https://hooks.example.test/path")


def test_webhook_literal_private_ip_is_rejected_without_dns(monkeypatch):
    def unexpected_dns(*_args, **_kwargs):
        raise AssertionError("IP literals must not trigger DNS")

    monkeypatch.setattr(webhook_module.socket, "getaddrinfo", unexpected_dns)
    with pytest.raises(ValueError, match="non-public"):
        webhook_module._resolve_public_webhook_ip("https://127.0.0.1/hook")


def test_pinned_https_connection_uses_ip_for_socket_and_hostname_for_tls(monkeypatch):
    class FakeSocket:
        closed = False

        def close(self):
            self.closed = True

    class FakeTLSContext:
        def __init__(self):
            self.server_hostname = None

        def wrap_socket(self, raw_socket, *, server_hostname):
            self.server_hostname = server_hostname
            return raw_socket

    raw_socket = FakeSocket()
    tls_context = FakeTLSContext()
    connected_to = []
    monkeypatch.setattr(
        webhook_module.socket,
        "create_connection",
        lambda address, *_args, **_kwargs: connected_to.append(address) or raw_socket,
    )

    connection = webhook_module._PinnedHTTPSConnection(
        "hooks.example.test", "8.8.8.8", timeout=1
    )
    connection._tls_context = tls_context
    connection.connect()

    assert connected_to == [("8.8.8.8", 443)]
    assert tls_context.server_hostname == "hooks.example.test"
    assert connection.sock is raw_socket


def test_webhook_dns_resolution_rejects_reserved_nat64_transition_addresses(monkeypatch):
    nat64_record = (
        socket.AF_INET6,
        socket.SOCK_STREAM,
        6,
        "",
        ("64:ff9b::7f00:1", 443, 0, 0),
    )
    monkeypatch.setattr(
        webhook_module.socket,
        "getaddrinfo",
        lambda *_args, **_kwargs: [nat64_record],
    )
    with pytest.raises(ValueError, match="non-public"):
        webhook_module._resolve_public_webhook_ip("https://hooks.example.test/path")

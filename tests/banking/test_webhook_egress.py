"""Security tests for banking webhook egress policy."""

import pytest

import veridian.banking.events.event_bus as event_bus
from veridian.banking.events.event_bus import BankingEvent, BankingEventType, WebhookDispatcher


@pytest.mark.parametrize(
    "url",
    [
        "http://hooks.example.test/path",
        "https://user:pass@hooks.example.test/path",
        "https://hooks.example.test:/path",
        "https://hooks.example.test:0/path",
        "https://hooks.example.test/path#fragment",
    ],
)
def test_banking_webhook_registration_rejects_unsafe_authorities(url):
    dispatcher = WebhookDispatcher()
    with pytest.raises(ValueError):
        dispatcher.register_endpoint(url, [BankingEventType.TRANSFER_COMPLETED])


def test_banking_webhook_dispatch_fails_closed_on_non_public_dns(monkeypatch):
    dispatcher = WebhookDispatcher()
    dispatcher.register_endpoint(
        "https://hooks.example.test/path",
        [BankingEventType.TRANSFER_COMPLETED],
    )

    def reject_private(_url):
        raise ValueError("webhook endpoint resolves to a non-public address")

    def unexpected_opener(*_args, **_kwargs):
        raise AssertionError("network opener must not be created for a private DNS answer")

    monkeypatch.setattr(event_bus, "_resolve_public_webhook_ip", reject_private)
    monkeypatch.setattr(event_bus, "build_opener", unexpected_opener)

    event = BankingEvent(
        BankingEventType.TRANSFER_COMPLETED,
        "transfer-001",
        {"amount": 100},
        tenant_id="tenant-lab",
    )
    results = dispatcher.dispatch(event)

    assert len(results) == 1
    assert results[0]["status"] == "failed"
    assert results[0]["error_type"] == "ValueError"
    assert results[0]["endpoint"] == "hooks.example.test"


def test_banking_webhook_uses_pinned_https_handler_and_disables_proxies(monkeypatch):
    captured = {}

    class FakeResponse:
        status = 204

        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return None

    class FakeOpener:
        def open(self, request, timeout):
            captured["request"] = request
            captured["timeout"] = timeout
            return FakeResponse()

    def fake_build_opener(*handlers):
        captured["handlers"] = handlers
        return FakeOpener()

    monkeypatch.setattr(
        event_bus,
        "_resolve_public_webhook_ip",
        lambda _url: ("hooks.example.test", 443, "8.8.8.8"),
    )
    monkeypatch.setattr(event_bus, "build_opener", fake_build_opener)

    dispatcher = WebhookDispatcher()
    dispatcher.register_endpoint(
        "https://hooks.example.test/path",
        [BankingEventType.TRANSFER_COMPLETED],
    )
    event = BankingEvent(
        BankingEventType.TRANSFER_COMPLETED,
        "transfer-002",
        {"amount": 200},
        tenant_id="tenant-lab",
    )

    result = dispatcher.dispatch(event)[0]

    assert result["status"] == "delivered"
    assert result["response_code"] == 204
    assert captured["timeout"] == 10
    assert any(isinstance(handler, event_bus._PinnedHTTPSHandler) for handler in captured["handlers"])
    assert any(isinstance(handler, event_bus.ProxyHandler) for handler in captured["handlers"])
    assert captured["request"].get_method() == "POST"

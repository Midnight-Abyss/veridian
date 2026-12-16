"""Event bus for async banking event notifications."""

from __future__ import annotations

import contextlib
import json
import threading
from datetime import datetime, timezone
from enum import Enum
from typing import TYPE_CHECKING
from urllib.parse import urlsplit
from urllib.request import ProxyHandler, Request, build_opener

from veridian.webhooks import _NoRedirectHandler, _PinnedHTTPSHandler, _resolve_public_webhook_ip

if TYPE_CHECKING:
    from collections.abc import Callable


class BankingEventType(str, Enum):
    ACCOUNT_CREATED = "account.created"
    ACCOUNT_FROZEN = "account.frozen"
    ACCOUNT_UNFROZEN = "account.unfrozen"
    ACCOUNT_CLOSED = "account.closed"
    TRANSACTION_CREATED = "transaction.created"
    TRANSACTION_COMPLETED = "transaction.completed"
    TRANSACTION_FAILED = "transaction.failed"
    TRANSACTION_FLAGGED = "transaction.flagged"
    TRANSACTION_REVERSED = "transaction.reversed"
    DEPOSIT_RECEIVED = "deposit.received"
    WITHDRAWAL_MADE = "withdrawal.made"
    TRANSFER_COMPLETED = "transfer.completed"
    COMPLIANCE_ALERT = "compliance.alert"
    DISPUTE_SUBMITTED = "dispute.submitted"
    DISPUTE_RESOLVED = "dispute.resolved"
    KYC_VERIFIED = "kyc.verified"
    SANCTIONS_MATCH = "sanctions.match"


class BankingEvent:
    def __init__(
        self,
        event_type: BankingEventType,
        entity_id: str,
        data: dict,
        tenant_id: str | None = None,
    ) -> None:
        self.id = f"evt_{datetime.now(timezone.utc).strftime('%Y%m%d%H%M%S')}_{entity_id[:8]}"
        self.type = event_type
        self.entity_id = entity_id
        self.data = data
        self.tenant_id = tenant_id
        self.timestamp = datetime.now(timezone.utc)

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "type": self.type.value,
            "entity_id": self.entity_id,
            "data": self.data,
            "tenant_id": self.tenant_id,
            "timestamp": self.timestamp.isoformat(),
        }

    def to_json(self) -> str:
        return json.dumps(self.to_dict())


class EventBus:
    def __init__(self) -> None:
        self._handlers: dict[BankingEventType, list[Callable]] = {}
        self._global_handlers: list[Callable] = []
        self._lock = threading.Lock()
        self._event_history: list[BankingEvent] = []

    def subscribe(self, event_type: BankingEventType, handler: Callable) -> None:
        with self._lock:
            if event_type not in self._handlers:
                self._handlers[event_type] = []
            self._handlers[event_type].append(handler)

    def subscribe_global(self, handler: Callable) -> None:
        with self._lock:
            self._global_handlers.append(handler)

    def publish(self, event: BankingEvent) -> None:
        self._event_history.append(event)

        handlers_to_call = []
        with self._lock:
            handlers_to_call.extend(self._handlers.get(event.type, []))
            handlers_to_call.extend(self._global_handlers)

        for handler in handlers_to_call:
            with contextlib.suppress(Exception):
                handler(event)

    def get_events(
        self,
        event_type: BankingEventType | None = None,
        entity_id: str | None = None,
        limit: int = 100,
    ) -> list[BankingEvent]:
        events = self._event_history

        if event_type:
            events = [e for e in events if e.type == event_type]
        if entity_id:
            events = [e for e in events if e.entity_id == entity_id]

        return events[-limit:]

    @property
    def total_events(self) -> int:
        return len(self._event_history)


class WebhookDispatcher:
    def __init__(self) -> None:
        self._endpoints: list[dict] = []
        self._delivery_log: list[dict] = []

    def register_endpoint(self, url: str, events: list[BankingEventType], secret: str | None = None) -> None:
        parsed = urlsplit(url)
        if (
            parsed.scheme.lower() != "https"
            or not parsed.hostname
            or parsed.username is not None
            or parsed.password is not None
            or parsed.fragment
            or parsed.netloc.endswith(":")
        ):
            raise ValueError("banking webhook URL must be HTTPS without credentials or fragments")
        try:
            port = parsed.port
        except ValueError as exc:
            raise ValueError("banking webhook URL has an invalid port") from exc
        if port is not None and not 1 <= port <= 65535:
            raise ValueError("banking webhook URL port is out of range")
        if not isinstance(events, list) or not events:
            raise ValueError("banking webhook events must be a non-empty list")
        if secret is not None and not isinstance(secret, str):
            raise ValueError("banking webhook secret must be text")
        self._endpoints.append(
            {
                "url": url,
                "events": list(events),
                "secret": secret,
                "active": True,
            }
        )

    def dispatch(self, event: BankingEvent) -> list[dict]:
        results = []

        for endpoint in self._endpoints:
            if not endpoint["active"]:
                continue

            if event.type in endpoint["events"]:
                result = {
                    "endpoint": urlsplit(endpoint["url"]).hostname,
                    "event_id": event.id,
                    "status": "pending",
                    "timestamp": datetime.now(timezone.utc).isoformat(),
                }

                try:
                    payload = event.to_json().encode()
                    _hostname, _port, pinned_ip = _resolve_public_webhook_ip(endpoint["url"])
                    opener = build_opener(
                        ProxyHandler({}),
                        _NoRedirectHandler(),
                        _PinnedHTTPSHandler(pinned_ip),
                    )
                    req = Request(
                        endpoint["url"],
                        data=payload,
                        headers={"Content-Type": "application/json"},
                    )

                    if endpoint["secret"]:
                        import hashlib
                        import hmac

                        signature = hmac.new(
                            endpoint["secret"].encode(),
                            payload,
                            hashlib.sha256,
                        ).hexdigest()
                        req.add_header("X-Banking-Signature", signature)

                    with opener.open(req, timeout=10) as response:
                        result["status"] = "delivered"
                        result["response_code"] = response.status
                except Exception as exc:
                    result["status"] = "failed"
                    result["error_type"] = type(exc).__name__

                self._delivery_log.append(result)
                results.append(result)

        return results

    def get_delivery_log(self, limit: int = 100) -> list[dict]:
        return self._delivery_log[-limit:]

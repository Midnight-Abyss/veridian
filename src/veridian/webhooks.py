"""Case management webhook integration for Veridian.

Forwards blocked or review-escalated decisions to external ticketing
systems (Jira, ServiceNow, generic webhook) for human investigation.

Usage:
    dispatcher = WebhookDispatcher(config=WebhookConfig(
        url="https://hooks.example.com/fraud-alerts",
        events={"block", "review"},
    ))
    dispatcher.dispatch(decision_event)
"""

from __future__ import annotations

import http.client
import ipaddress
import json
import logging
import math
import re
import socket
import ssl
import threading
import time
from dataclasses import dataclass, field, replace
from enum import Enum
from types import MappingProxyType
from typing import Any
from urllib.error import URLError
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, HTTPSHandler, ProxyHandler, Request, build_opener

logger = logging.getLogger(__name__)


class WebhookFormat(Enum):
    """Payload format for outbound webhooks."""

    GENERIC_JSON = "generic"
    JIRA = "jira"
    SERVICENOW = "servicenow"
    PAGERDUTY = "pagerduty"
    OPSGENIE = "opsgenie"


@dataclass(frozen=True)
class WebhookConfig:
    """Configuration for a case management webhook endpoint."""

    url: str
    events: set[str] = field(default_factory=lambda: {"block", "review"})
    format: WebhookFormat = WebhookFormat.GENERIC_JSON
    secret: str = ""
    timeout_seconds: float = 10.0
    max_retries: int = 3
    retry_backoff_seconds: float = 1.0
    max_concurrency: int = 4
    headers: dict[str, str] = field(default_factory=dict)

    def __post_init__(self) -> None:
        parsed = urlsplit(self.url)
        if (
            parsed.scheme.lower() != "https"
            or not parsed.hostname
            or parsed.username is not None
            or parsed.password is not None
            or parsed.fragment
            or parsed.netloc.endswith(":")
        ):
            raise ValueError("webhook URL must be an HTTPS URL without credentials or fragment")
        try:
            if parsed.port is not None and not 1 <= parsed.port <= 65535:
                raise ValueError("webhook URL port is out of range")
        except ValueError as exc:
            raise ValueError("webhook URL has an invalid port") from exc
        if not isinstance(self.timeout_seconds, (int, float)) or isinstance(self.timeout_seconds, bool):
            raise ValueError("webhook timeout must be numeric")
        if not math.isfinite(self.timeout_seconds) or not 0.1 <= self.timeout_seconds <= 60:
            raise ValueError("webhook timeout must be between 0.1 and 60 seconds")
        if isinstance(self.max_retries, bool) or not isinstance(self.max_retries, int):
            raise ValueError("webhook max_retries must be an integer")
        if not 1 <= self.max_retries <= 10:
            raise ValueError("webhook max_retries must be between 1 and 10")
        if isinstance(self.max_concurrency, bool) or not isinstance(self.max_concurrency, int):
            raise ValueError("webhook max_concurrency must be an integer")
        if not 1 <= self.max_concurrency <= 32:
            raise ValueError("webhook max_concurrency must be between 1 and 32")
        if (
            not isinstance(self.retry_backoff_seconds, (int, float))
            or isinstance(self.retry_backoff_seconds, bool)
            or not math.isfinite(self.retry_backoff_seconds)
            or not 0 <= self.retry_backoff_seconds <= 60
        ):
            raise ValueError("webhook retry backoff must be between 0 and 60 seconds")
        events = frozenset(self.events)
        if not events or not events.issubset({"block", "review"}):
            raise ValueError("webhook events must be a non-empty subset of block/review")
        object.__setattr__(self, "events", events)
        reserved = {"content-type", "content-length", "host", "transfer-encoding",
                    "user-agent", "x-webhook-signature"}
        copied_headers: dict[str, str] = {}
        for name, value in self.headers.items():
            if (
                not isinstance(name, str)
                or not re.fullmatch(r"[!#$%&'*+.^_|~0-9A-Za-z-]+", name)
                or name.lower() in reserved
                or not isinstance(value, str)
                or "\r" in value
                or "\n" in value
                or len(value) > 8192
            ):
                raise ValueError("webhook contains an invalid or reserved header")
            copied_headers[name] = value
        object.__setattr__(self, "headers", MappingProxyType(copied_headers))



def _resolve_public_webhook_ip(url: str) -> tuple[str, int, str]:
    """Resolve once per attempt and return a public IP pinned for the TLS socket."""
    parsed = urlsplit(url)
    hostname = parsed.hostname
    if (
        not hostname
        or parsed.scheme.lower() != "https"
        or parsed.username is not None
        or parsed.password is not None
        or parsed.fragment
        or parsed.netloc.endswith(":")
    ):
        raise ValueError("webhook endpoint must be HTTPS without credentials or fragments")
    port = parsed.port if parsed.port is not None else 443
    if not 1 <= port <= 65535:
        raise ValueError("webhook endpoint port is out of range")
    try:
        literal = ipaddress.ip_address(hostname)
        addresses = [literal]
    except ValueError:
        records = socket.getaddrinfo(hostname, port, type=socket.SOCK_STREAM)
        addresses = []
        for record in records:
            socket_address = record[4][0]
            if not isinstance(socket_address, str):
                raise ValueError("webhook DNS returned an invalid socket address")
            address = ipaddress.ip_address(socket_address.split("%", 1)[0])
            if address not in addresses:
                addresses.append(address)
    if not addresses:
        raise ValueError("webhook hostname did not resolve to an address")
    if any(not address.is_global or address.is_reserved for address in addresses):
        raise ValueError("webhook endpoint resolves to a non-public address")
    return hostname, port, addresses[0].compressed


class _PinnedHTTPSConnection(http.client.HTTPSConnection):
    """Preserve TLS hostname validation while connecting to a vetted IP."""

    def __init__(self, host: str, pinned_ip: str, **kwargs: Any) -> None:
        context = kwargs.pop("context", None)
        self._tls_context = context if context is not None else ssl.create_default_context()
        super().__init__(host, context=self._tls_context, **kwargs)
        self._pinned_ip = pinned_ip

    def connect(self) -> None:
        if getattr(self, "_tunnel_host", None):
            raise OSError("webhook proxy tunneling is disabled")
        raw_socket = socket.create_connection(
            (self._pinned_ip, self.port), self.timeout, getattr(self, "source_address", None)
        )
        try:
            self.sock = self._tls_context.wrap_socket(raw_socket, server_hostname=self.host)
        except BaseException:
            raw_socket.close()
            raise


class _PinnedHTTPSHandler(HTTPSHandler):
    """HTTPS handler that never performs a second DNS lookup at connect time."""

    def __init__(self, pinned_ip: str) -> None:
        context = ssl.create_default_context()
        super().__init__(context=context, check_hostname=context.check_hostname)
        self._tls_context = context
        self._pinned_ip = pinned_ip

    def https_open(self, request: Request):
        return self.do_open(
            lambda host, **kwargs: _PinnedHTTPSConnection(host, self._pinned_ip, **kwargs),
            request,
            context=self._tls_context,
            check_hostname=self._tls_context.check_hostname,
        )


class _NoRedirectHandler(HTTPRedirectHandler):
    """Prevent configured webhook endpoints from redirecting delivery elsewhere."""

    def redirect_request(
        self, req: Request, fp: Any, code: int, msg: str, headers: Any, newurl: str
    ) -> None:
        return None


@dataclass
class DecisionEvent:
    """Represents a decision that may trigger a case management alert."""

    tenant_id: str
    transaction_id: str
    deterministic_decision: str
    final_decision: str
    artifact_hash: str
    composite_score: float = 0.0
    triggered_rules: list[str] = field(default_factory=list)
    reasons: list[str] = field(default_factory=list)
    timestamp: str = ""


class PayloadFormatter:
    """Formats decision events into webhook-specific payloads."""

    @staticmethod
    def format(event: DecisionEvent, fmt: WebhookFormat) -> dict[str, Any]:
        if fmt == WebhookFormat.JIRA:
            return PayloadFormatter._jira_payload(event)
        if fmt == WebhookFormat.SERVICENOW:
            return PayloadFormatter._servicenow_payload(event)
        if fmt == WebhookFormat.PAGERDUTY:
            return PayloadFormatter._pagerduty_payload(event)
        if fmt == WebhookFormat.OPSGENIE:
            return PayloadFormatter._opsgenie_payload(event)
        return PayloadFormatter._generic_payload(event)

    @staticmethod
    def _generic_payload(event: DecisionEvent) -> dict[str, Any]:
        return {
            "event_type": "fraud_decision",
            "source": "veridian",
            "tenant_id": event.tenant_id,
            "transaction_id": event.transaction_id,
            "decision": event.final_decision,
            "deterministic_decision": event.deterministic_decision,
            "composite_score": event.composite_score,
            "triggered_rules": event.triggered_rules,
            "reasons": event.reasons,
            "artifact_hash": event.artifact_hash,
            "timestamp": event.timestamp,
        }

    @staticmethod
    def _jira_payload(event: DecisionEvent) -> dict[str, Any]:
        summary = f"[{event.final_decision.upper()}] Fraud alert — txn {event.transaction_id} (tenant: {event.tenant_id})"
        description = (
            f"*Decision:* {event.final_decision}\n"
            f"*Deterministic Decision:* {event.deterministic_decision}\n"
            f"*Composite Score:* {event.composite_score}\n"
            f"*Triggered Rules:* {', '.join(event.triggered_rules) or 'none'}\n"
            f"*Reasons:* {'; '.join(event.reasons) or 'none'}\n"
            f"*Artifact Hash:* {event.artifact_hash}\n"
            f"*Timestamp:* {event.timestamp}"
        )
        return {
            "fields": {
                "project": {"key": "FRAUD"},
                "summary": summary,
                "description": description,
                "issuetype": {"name": "Bug"},
                "priority": {"name": "High" if event.final_decision == "block" else "Medium"},
                "labels": ["veridian", "auto-generated", event.final_decision],
            }
        }

    @staticmethod
    def _servicenow_payload(event: DecisionEvent) -> dict[str, Any]:
        return {
            "short_description": (f"Fraud alert: {event.final_decision} on txn {event.transaction_id}"),
            "description": (
                f"Tenant: {event.tenant_id}\n"
                f"Decision: {event.final_decision}\n"
                f"Score: {event.composite_score}\n"
                f"Rules: {', '.join(event.triggered_rules)}\n"
                f"Reasons: {'; '.join(event.reasons)}\n"
                f"Hash: {event.artifact_hash}"
            ),
            "urgency": "1" if event.final_decision == "block" else "2",
            "impact": "2",
            "category": "Fraud",
            "subcategory": "Transaction Alert",
            "caller_id": "veridian",
            "correlation_id": event.transaction_id,
        }

    @staticmethod
    def _pagerduty_payload(event: DecisionEvent) -> dict[str, Any]:
        """Format an Events API v2 payload for PagerDuty."""
        severity = "critical" if event.final_decision == "block" else "warning"
        return {
            "routing_key": "",  # To be populated by routing config/headers
            "event_action": "trigger",
            "dedup_key": f"do-fraud-{event.transaction_id}",
            "payload": {
                "summary": f"Fraud {event.final_decision.upper()}: Txn {event.transaction_id}",
                "timestamp": event.timestamp,
                "severity": severity,
                "source": "veridian-production",
                "custom_details": {
                    "tenant_id": event.tenant_id,
                    "score": event.composite_score,
                    "reasons": event.reasons,
                    "pqc_hash": event.artifact_hash,
                },
            },
        }

    @staticmethod
    def _opsgenie_payload(event: DecisionEvent) -> dict[str, Any]:
        """Format an alert payload for OpsGenie."""
        priority = "P1" if event.final_decision == "block" else "P3"
        return {
            "message": f"[{event.final_decision.upper()}] High-Confidence Fraud Alert",
            "alias": f"txn-{event.transaction_id}",
            "description": f"Tenant: {event.tenant_id} | Score: {event.composite_score} | Reasons: {event.reasons}",
            "priority": priority,
            "entity": "veridian-engine",
            "details": {
                "transaction_id": event.transaction_id,
                "triggered_rules": event.triggered_rules,
                "pqc_hash": event.artifact_hash,
            },
        }


class WebhookDispatcher:
    """Dispatches decision events to configured webhook endpoints.

    Sends webhooks asynchronously in a background thread to avoid
    blocking the decision pipeline. Failed deliveries are retried
    with exponential backoff.
    """

    def __init__(self, config: WebhookConfig) -> None:
        self.config = config
        self._slots = threading.BoundedSemaphore(config.max_concurrency)

    def should_dispatch(self, event: DecisionEvent) -> bool:
        """Check if this event matches the configured trigger conditions."""
        return event.final_decision in self.config.events

    def dispatch(self, event: DecisionEvent) -> None:
        """Start a bounded asynchronous delivery or reject overload explicitly."""
        if not self.should_dispatch(event):
            return
        if not self._slots.acquire(blocking=False):
            raise RuntimeError("webhook delivery capacity exhausted")
        snapshot = replace(
            event,
            triggered_rules=list(event.triggered_rules),
            reasons=list(event.reasons),
        )
        thread = threading.Thread(
            target=self._send_with_slot,
            args=(snapshot,),
            daemon=True,
        )
        try:
            thread.start()
        except Exception:
            self._slots.release()
            raise

    def _send_with_slot(self, event: DecisionEvent) -> None:
        try:
            self._send_with_retry(event)
        finally:
            self._slots.release()

    def _send_with_retry(self, event: DecisionEvent) -> None:
        payload = PayloadFormatter.format(event, self.config.format)
        body = json.dumps(payload, sort_keys=True).encode("utf-8")

        headers = {
            "Content-Type": "application/json",
            "User-Agent": "veridian-webhook/1.0",
            **self.config.headers,
        }
        if self.config.secret:
            import hashlib
            import hmac

            signature = hmac.new(self.config.secret.encode(), body, hashlib.sha256).hexdigest()
            headers["X-Webhook-Signature"] = f"sha256={signature}"

        for attempt in range(self.config.max_retries):
            try:
                _hostname, _port, pinned_ip = _resolve_public_webhook_ip(self.config.url)
                opener = build_opener(
                    ProxyHandler({}),
                    _NoRedirectHandler(),
                    _PinnedHTTPSHandler(pinned_ip),
                )
                req = Request(
                    self.config.url,
                    data=body,
                    headers=headers,
                    method="POST",
                )
                with opener.open(req, timeout=self.config.timeout_seconds) as resp:  # nosec B310 — URL is operator-registered and DNS-pinned to a public IP
                    status = resp.status
                if 200 <= status < 300:
                    logger.info(
                        "webhook_delivered",
                        extra={
                            "transaction_id": event.transaction_id,
                            "attempt": attempt + 1,
                            "status": status,
                        },
                    )
                    return
            except (URLError, OSError, ValueError) as exc:
                logger.warning(
                    "webhook_delivery_failed",
                    extra={
                        "transaction_id": event.transaction_id,
                        "attempt": attempt + 1,
                        "error_type": type(exc).__name__,
                    },
                )
            if attempt < self.config.max_retries - 1:
                backoff = self.config.retry_backoff_seconds * (2**attempt)
                time.sleep(backoff)

        logger.error(
            "webhook_delivery_exhausted",
            extra={
                "hostname": urlsplit(self.config.url).hostname,
                "transaction_id": event.transaction_id,
                "max_retries": self.config.max_retries,
            },
        )


class WebhookRegistry:
    """Manages multiple webhook endpoints for fan-out delivery."""

    def __init__(self) -> None:
        self._dispatchers: list[WebhookDispatcher] = []
        self._lock = threading.Lock()

    def register(self, config: WebhookConfig) -> None:
        dispatcher = WebhookDispatcher(config)
        with self._lock:
            self._dispatchers.append(dispatcher)

    def notify(self, event: DecisionEvent) -> None:
        """Send the event to a stable snapshot of registered webhooks."""
        with self._lock:
            dispatchers = tuple(self._dispatchers)
        for dispatcher in dispatchers:
            dispatcher.dispatch(event)

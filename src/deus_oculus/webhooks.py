"""Case management webhook integration for Deus Oculus.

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

import json
import logging
import threading
import time
from dataclasses import dataclass, field
from enum import Enum
from typing import Any
from urllib.request import Request, urlopen
from urllib.error import URLError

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
    headers: dict[str, str] = field(default_factory=dict)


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
            "source": "deus-oculus",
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
        summary = (
            f"[{event.final_decision.upper()}] Fraud alert — "
            f"txn {event.transaction_id} (tenant: {event.tenant_id})"
        )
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
                "labels": ["deus-oculus", "auto-generated", event.final_decision],
            }
        }

    @staticmethod
    def _servicenow_payload(event: DecisionEvent) -> dict[str, Any]:
        return {
            "short_description": (
                f"Fraud alert: {event.final_decision} on txn {event.transaction_id}"
            ),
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
            "caller_id": "deus-oculus",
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
                "source": "deus-oculus-production",
                "custom_details": {
                    "tenant_id": event.tenant_id,
                    "score": event.composite_score,
                    "reasons": event.reasons,
                    "pqc_hash": event.artifact_hash,
                }
            }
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
            "entity": "deus-oculus-engine",
            "details": {
                "transaction_id": event.transaction_id,
                "triggered_rules": event.triggered_rules,
                "pqc_hash": event.artifact_hash,
            }
        }


class WebhookDispatcher:
    """Dispatches decision events to configured webhook endpoints.

    Sends webhooks asynchronously in a background thread to avoid
    blocking the decision pipeline. Failed deliveries are retried
    with exponential backoff.
    """

    def __init__(self, config: WebhookConfig) -> None:
        self.config = config
        self._queue: list[DecisionEvent] = []
        self._lock = threading.Lock()

    def should_dispatch(self, event: DecisionEvent) -> bool:
        """Check if this event matches the configured trigger conditions."""
        return event.final_decision in self.config.events

    def dispatch(self, event: DecisionEvent) -> None:
        """Queue and send the event asynchronously."""
        if not self.should_dispatch(event):
            return
        thread = threading.Thread(
            target=self._send_with_retry,
            args=(event,),
            daemon=True,
        )
        thread.start()

    def _send_with_retry(self, event: DecisionEvent) -> None:
        payload = PayloadFormatter.format(event, self.config.format)
        body = json.dumps(payload, sort_keys=True).encode("utf-8")

        headers = {
            "Content-Type": "application/json",
            "User-Agent": "deus-oculus-webhook/1.0",
            **self.config.headers,
        }
        if self.config.secret:
            import hashlib
            import hmac
            signature = hmac.new(
                self.config.secret.encode(), body, hashlib.sha256
            ).hexdigest()
            headers["X-Webhook-Signature"] = f"sha256={signature}"

        for attempt in range(self.config.max_retries):
            try:
                req = Request(
                    self.config.url,
                    data=body,
                    headers=headers,
                    method="POST",
                )
                with urlopen(req, timeout=self.config.timeout_seconds) as resp:
                    status = resp.status
                if 200 <= status < 300:
                    logger.info(
                        "webhook_delivered",
                        extra={
                            "url": self.config.url,
                            "transaction_id": event.transaction_id,
                            "attempt": attempt + 1,
                            "status": status,
                        },
                    )
                    return
            except (URLError, OSError) as exc:
                logger.warning(
                    "webhook_delivery_failed",
                    extra={
                        "url": self.config.url,
                        "transaction_id": event.transaction_id,
                        "attempt": attempt + 1,
                        "error": str(exc),
                    },
                )
            if attempt < self.config.max_retries - 1:
                backoff = self.config.retry_backoff_seconds * (2 ** attempt)
                time.sleep(backoff)

        logger.error(
            "webhook_delivery_exhausted",
            extra={
                "url": self.config.url,
                "transaction_id": event.transaction_id,
                "max_retries": self.config.max_retries,
            },
        )


class WebhookRegistry:
    """Manages multiple webhook endpoints for fan-out delivery."""

    def __init__(self) -> None:
        self._dispatchers: list[WebhookDispatcher] = []

    def register(self, config: WebhookConfig) -> None:
        self._dispatchers.append(WebhookDispatcher(config))

    def notify(self, event: DecisionEvent) -> None:
        """Send the event to all registered webhooks."""
        for dispatcher in self._dispatchers:
            dispatcher.dispatch(event)

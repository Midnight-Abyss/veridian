"""Cross-Institution Threat Intelligence Federation Protocol.

Provides mechanisms to share high-confidence threat signals (e.g., malicious
IPs, flagged identities) with peer nodes without exposing raw PII, using
salted SHA-3/SHAKE hashing protocols.
"""

from __future__ import annotations

import hashlib
import json
import logging
import time
from dataclasses import asdict, dataclass
from enum import Enum
from typing import TYPE_CHECKING, Any

from .pqc import HashAlgorithm, QuantumResistantHasher

if TYPE_CHECKING:
    from .defense import ThreatEvent

logger = logging.getLogger(__name__)


class SignalSeverity(Enum):
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"
    CRITICAL = "critical"


@dataclass
class FederatedSignal:
    """Anonymized intelligence signal for cross-institution sharing."""

    signal_id: str
    timestamp: str
    threat_type: str
    severity: SignalSeverity
    hashed_indicators: list[str]  # e.g., hashed IPs, hashed account IDs
    origin_institution: str
    ttl_seconds: int = 86400

    def to_dict(self) -> dict[str, Any]:
        d = asdict(self)
        d["severity"] = self.severity.value
        return d


class FederationAdapter:
    """Manages secure egress and ingress of threat signals."""

    def __init__(self, institution_id: str, salt: str = ""):
        self.institution_id = institution_id
        self.salt = salt.encode() if salt else b"deus-oculus-default-salt"
        self._outbound_queue: list[FederatedSignal] = []

    def _anonymize(self, raw_value: str) -> str:
        """One-way quantum-resistant hash of an indicator + salt."""
        data = self.salt + raw_value.encode("utf-8")
        return QuantumResistantHasher.hash(data, HashAlgorithm.SHA3_256)

    def export_event(self, event: ThreatEvent, severity: SignalSeverity) -> FederatedSignal | None:
        """Convert an internal threat event into a shareable signal."""
        # Only share HIGH/CRITICAL by default to reduce noise
        if severity not in (SignalSeverity.HIGH, SignalSeverity.CRITICAL):
            return None

        indicators = []
        if event.source_ip:
            indicators.append(self._anonymize(event.source_ip))
        if event.tenant_id:
            indicators.append(self._anonymize(f"tenant:{event.tenant_id}"))

        signal = FederatedSignal(
            signal_id=f"fsig-{hashlib.sha256(str(time.time()).encode()).hexdigest()[:12]}",
            timestamp=time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
            threat_type=event.event_type.value,
            severity=severity,
            hashed_indicators=indicators,
            origin_institution=self.institution_id,
        )
        self._outbound_queue.append(signal)
        return signal

    def get_pending_exports(self) -> list[FederatedSignal]:
        """Retrieve and clear pending outbound signals."""
        batch = self._outbound_queue[:]
        self._outbound_queue.clear()
        return batch

    def ingest_signals(self, payload: str | list[dict[str, Any]]) -> int:
        """Ingest JSON array of federated signals from a peer.

        Returns the number of valid signals ingested.
        (In production, these would feed back into the DefenseOrchestrator).
        """
        if isinstance(payload, str):
            try:
                data = json.loads(payload)
            except json.JSONDecodeError:
                return 0
        else:
            data = payload

        if not isinstance(data, list):
            return 0

        valid_count = 0
        for item in data:
            try:
                if "signal_id" in item and "hashed_indicators" in item:
                    # Verify basic schema
                    valid_count += 1
                    logger.info(
                        "ingested_federated_signal", extra={"signal_id": item["signal_id"], "source": item.get("origin_institution")}
                    )
            except Exception:
                continue

        return valid_count

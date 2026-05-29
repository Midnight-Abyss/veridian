"""Incident response and security monitoring system."""

from __future__ import annotations

import hashlib
from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum


class IncidentSeverity(str, Enum):
    CRITICAL = "critical"
    HIGH = "high"
    MEDIUM = "medium"
    LOW = "low"
    INFO = "info"


class IncidentStatus(str, Enum):
    DETECTED = "detected"
    TRIAGED = "triaged"
    CONTAINED = "contained"
    ERADICATED = "eradicated"
    RESOLVED = "resolved"
    RECOVERED = "recovered"
    CLOSED = "closed"


class IncidentType(str, Enum):
    UNAUTHORIZED_ACCESS = "unauthorized_access"
    DATA_BREACH = "data_breach"
    MALWARE = "malware"
    DOS_ATTACK = "dos_attack"
    INSIDER_THREAT = "insider_threat"
    FRAUD = "fraud"
    SYSTEM_FAILURE = "system_failure"
    CONFIGURATION_ERROR = "configuration_error"
    POLICY_VIOLATION = "policy_violation"
    SUSPICIOUS_TRANSACTION = "suspicious_transaction"


@dataclass
class SecurityIncident:
    id: str
    type: IncidentType
    severity: IncidentSeverity
    status: IncidentStatus = IncidentStatus.DETECTED
    title: str = ""
    description: str = ""
    detected_at: datetime = field(default_factory=lambda: datetime.now(timezone.utc))
    triaged_at: datetime | None = None
    contained_at: datetime | None = None
    resolved_at: datetime | None = None
    closed_at: datetime | None = None
    detected_by: str = ""
    assigned_to: str = ""
    affected_systems: list = field(default_factory=list)
    affected_accounts: list = field(default_factory=list)
    affected_transactions: list = field(default_factory=list)
    indicators_of_compromise: list = field(default_factory=list)
    actions_taken: list = field(default_factory=list)
    root_cause: str = ""
    lessons_learned: str = ""
    notification_sent: bool = False
    regulatory_reported: bool = False
    metadata: dict = field(default_factory=dict)


class IncidentResponseService:
    def __init__(self) -> None:
        self._incidents: dict[str, SecurityIncident] = {}
        self._timeline: list[dict] = []

    def create_incident(
        self,
        incident_type: IncidentType,
        severity: IncidentSeverity,
        title: str,
        description: str = "",
        detected_by: str = "system",
        affected_systems: list | None = None,
        indicators: list | None = None,
    ) -> SecurityIncident:
        incident_id = f"INC-{datetime.now(timezone.utc).strftime('%Y%m%d')}-{hashlib.sha256(f'{title}{datetime.now(timezone.utc).isoformat()}'.encode()).hexdigest()[:8]}"

        incident = SecurityIncident(
            id=incident_id,
            type=incident_type,
            severity=severity,
            title=title,
            description=description,
            detected_by=detected_by,
            affected_systems=affected_systems or [],
            indicators_of_compromise=indicators or [],
        )

        self._incidents[incident_id] = incident
        self._add_timeline(incident_id, "detected", f"Incident detected: {title}")

        return incident

    def triage_incident(self, incident_id: str, assigned_to: str) -> SecurityIncident:
        incident = self._get_incident(incident_id)
        incident.status = IncidentStatus.TRIAGED
        incident.assigned_to = assigned_to
        incident.triaged_at = datetime.now(timezone.utc)
        self._add_timeline(incident_id, "triaged", f"Assigned to {assigned_to}")
        return incident

    def contain_incident(self, incident_id: str, actions: list[str]) -> SecurityIncident:
        incident = self._get_incident(incident_id)
        incident.status = IncidentStatus.CONTAINED
        incident.contained_at = datetime.now(timezone.utc)
        incident.actions_taken.extend(actions)
        self._add_timeline(incident_id, "contained", f"Contained: {', '.join(actions)}")
        return incident

    def resolve_incident(
        self,
        incident_id: str,
        root_cause: str,
        lessons_learned: str = "",
    ) -> SecurityIncident:
        incident = self._get_incident(incident_id)
        incident.status = IncidentStatus.RESOLVED
        incident.resolved_at = datetime.now(timezone.utc)
        incident.root_cause = root_cause
        incident.lessons_learned = lessons_learned
        self._add_timeline(incident_id, "resolved", f"Root cause: {root_cause}")
        return incident

    def close_incident(self, incident_id: str) -> SecurityIncident:
        incident = self._get_incident(incident_id)
        incident.status = IncidentStatus.CLOSED
        incident.closed_at = datetime.now(timezone.utc)
        self._add_timeline(incident_id, "closed", "Incident closed")
        return incident

    def add_action(self, incident_id: str, action: str) -> None:
        incident = self._get_incident(incident_id)
        incident.actions_taken.append(action)
        self._add_timeline(incident_id, "action", action)

    def notify_regulators(self, incident_id: str) -> None:
        incident = self._get_incident(incident_id)
        incident.regulatory_reported = True
        incident.notification_sent = True
        self._add_timeline(incident_id, "notification", "Regulatory notification sent")

    def get_incident(self, incident_id: str) -> SecurityIncident:
        return self._get_incident(incident_id)

    def list_incidents(
        self,
        status: IncidentStatus | None = None,
        severity: IncidentSeverity | None = None,
        limit: int = 100,
    ) -> list[SecurityIncident]:
        incidents = list(self._incidents.values())

        if status:
            incidents = [i for i in incidents if i.status == status]
        if severity:
            incidents = [i for i in incidents if i.severity == severity]

        incidents.sort(key=lambda x: x.detected_at, reverse=True)
        return incidents[:limit]

    def get_timeline(self, incident_id: str) -> list[dict]:
        return [t for t in self._timeline if t["incident_id"] == incident_id]

    def get_metrics(self) -> dict:
        incidents = list(self._incidents.values())

        mttd = 0
        mttr = 0
        resolved_count = 0

        for i in incidents:
            if i.triaged_at:
                mttd += (i.triaged_at - i.detected_at).total_seconds()  # type: ignore[assignment]
                resolved_count += 1
            if i.resolved_at:
                mttr += (i.resolved_at - i.detected_at).total_seconds()  # type: ignore[assignment]

        return {
            "total_incidents": len(incidents),
            "open_incidents": sum(1 for i in incidents if i.status not in (IncidentStatus.CLOSED, IncidentStatus.RESOLVED)),
            "critical_incidents": sum(1 for i in incidents if i.severity == IncidentSeverity.CRITICAL),
            "mean_time_to_detect_seconds": mttd / resolved_count if resolved_count > 0 else 0,
            "mean_time_to_resolve_seconds": mttr / resolved_count if resolved_count > 0 else 0,
            "regulatory_notifications": sum(1 for i in incidents if i.regulatory_reported),
        }

    def _get_incident(self, incident_id: str) -> SecurityIncident:
        if incident_id not in self._incidents:
            raise ValueError(f"Incident {incident_id} not found")
        return self._incidents[incident_id]

    def _add_timeline(self, incident_id: str, event: str, details: str) -> None:
        self._timeline.append(
            {
                "incident_id": incident_id,
                "event": event,
                "details": details,
                "timestamp": datetime.now(timezone.utc).isoformat(),
            }
        )


class SecurityMonitoringService:
    def __init__(self) -> None:
        self._alerts: list[dict] = []
        self._rules: list[dict] = []
        self._metrics: dict[str, int] = {}

    def add_rule(
        self,
        rule_id: str,
        name: str,
        condition: str,
        severity: IncidentSeverity,
        incident_type: IncidentType,
        enabled: bool = True,
    ) -> None:
        self._rules.append(
            {
                "id": rule_id,
                "name": name,
                "condition": condition,
                "severity": severity.value,
                "incident_type": incident_type.value,
                "enabled": enabled,
                "triggered_count": 0,
            }
        )

    def evaluate_event(self, event: dict) -> SecurityIncident | None:
        for rule in self._rules:
            if not rule["enabled"]:
                continue

            if self._check_condition(rule["condition"], event):
                rule["triggered_count"] += 1

                incident = SecurityIncident(
                    id=f"ALERT-{datetime.now(timezone.utc).strftime('%Y%m%d%H%M%S')}-{rule['id']}",
                    type=IncidentType(rule["incident_type"]),
                    severity=IncidentSeverity(rule["severity"]),
                    title=f"Rule triggered: {rule['name']}",
                    description=f"Condition '{rule['condition']}' matched event",
                    detected_by="monitoring",
                    metadata={"rule_id": rule["id"], "event": event},
                )

                self._alerts.append(
                    {
                        "rule_id": rule["id"],
                        "incident_id": incident.id,
                        "timestamp": datetime.now(timezone.utc).isoformat(),
                        "event": event,
                    }
                )

                self._metrics[rule["id"]] = self._metrics.get(rule["id"], 0) + 1

                return incident

        return None

    def _check_condition(self, condition: str, event: dict) -> bool:
        if condition == "failed_login_threshold":
            return event.get("failed_logins", 0) >= 5  # type: ignore[no-any-return]
        elif condition == "large_transaction":
            return event.get("amount", 0) >= 10000  # type: ignore[no-any-return]
        elif condition == "unusual_hours":
            hour = event.get("hour", 12)
            return hour < 6 or hour > 22  # type: ignore[no-any-return]
        elif condition == "geo_anomaly":
            return event.get("geo_mismatch", False)  # type: ignore[no-any-return]
        elif condition == "velocity_anomaly":
            return event.get("transaction_count", 0) > 10  # type: ignore[no-any-return]
        elif condition == "account_takeover":
            return event.get("device_change", False) and event.get("location_change", False)  # type: ignore[no-any-return]
        elif condition == "data_exfiltration":
            return event.get("data_volume_mb", 0) > 100  # type: ignore[no-any-return]
        elif condition == "privilege_escalation":
            return event.get("privilege_change", False)  # type: ignore[no-any-return]
        else:
            return False

    def get_alerts(self, limit: int = 100) -> list[dict]:
        return self._alerts[-limit:]

    def get_rules(self) -> list[dict]:
        return self._rules

    def get_metrics(self) -> dict:
        return {
            "total_rules": len(self._rules),
            "active_rules": sum(1 for r in self._rules if r["enabled"]),
            "total_alerts": len(self._alerts),
            "rule_metrics": self._metrics,
        }

"""Self-Repairing Adaptive Defense Framework for Deus Oculus.

Implements an autonomous security system that:
1. Tracks attack patterns (failed auth, rate limit hits, injection attempts)
2. Learns from attack vectors and auto-mutates defense parameters
3. Pivots attacker intelligence into defense strengthening
4. Self-heals degraded security posture
5. Maintains a threat memory that decays over time

Architecture:
    ┌────────────────────────────────────────────────────────┐
    │                 DefenseOrchestrator                     │
    │  ┌──────────────┐  ┌──────────────┐  ┌─────────────┐  │
    │  │ThreatTracker │──│AttackPivot   │──│DefenseMutator│  │
    │  │(pattern      │  │Engine        │  │(auto-adjust  │  │
    │  │ detection)   │  │(learn+pivot) │  │ parameters)  │  │
    │  └──────┬───────┘  └──────┬───────┘  └──────┬──────┘  │
    │         └─────────────────┼──────────────────┘         │
    │                    ┌──────┴───────┐                     │
    │                    │PostureScorer │                     │
    │                    │(health score)│                     │
    │                    └──────────────┘                     │
    └────────────────────────────────────────────────────────┘

Usage:
    from deus_oculus.defense import DefenseOrchestrator

    defense = DefenseOrchestrator()
    defense.record_event(ThreatEvent(
        event_type=ThreatType.AUTH_FAILURE,
        source_ip="10.0.0.1",
        tenant_id="tenant-a",
    ))

    # Auto-mutate defenses based on accumulated intelligence
    mutations = defense.evaluate_and_mutate()
    posture = defense.security_posture()
"""

from __future__ import annotations

import hashlib
import threading
import time
from dataclasses import dataclass, field
from enum import Enum
from typing import Any

# ---------------------------------------------------------------------------
# Threat Taxonomy
# ---------------------------------------------------------------------------


class ThreatType(Enum):
    """Categorized threat event types."""

    AUTH_FAILURE = "auth_failure"
    AUTH_BRUTE_FORCE = "auth_brute_force"
    RATE_LIMIT_HIT = "rate_limit_hit"
    PAYLOAD_INJECTION = "payload_injection"
    PATH_TRAVERSAL = "path_traversal"
    SCHEMA_VIOLATION = "schema_violation"
    REPLAY_ATTACK = "replay_attack"
    TENANT_ESCALATION = "tenant_escalation"
    MALFORMED_JWT = "malformed_jwt"
    SUSPICIOUS_VELOCITY = "suspicious_velocity"
    UNKNOWN = "unknown"


class SeverityLevel(Enum):
    """Threat severity classification."""

    LOW = 1
    MEDIUM = 2
    HIGH = 3
    CRITICAL = 4

    @classmethod
    def for_threat(cls, threat_type: ThreatType) -> SeverityLevel:
        severity_map = {
            ThreatType.SCHEMA_VIOLATION: cls.LOW,
            ThreatType.RATE_LIMIT_HIT: cls.LOW,
            ThreatType.AUTH_FAILURE: cls.MEDIUM,
            ThreatType.MALFORMED_JWT: cls.MEDIUM,
            ThreatType.PAYLOAD_INJECTION: cls.HIGH,
            ThreatType.PATH_TRAVERSAL: cls.HIGH,
            ThreatType.SUSPICIOUS_VELOCITY: cls.HIGH,
            ThreatType.REPLAY_ATTACK: cls.HIGH,
            ThreatType.AUTH_BRUTE_FORCE: cls.CRITICAL,
            ThreatType.TENANT_ESCALATION: cls.CRITICAL,
        }
        return severity_map.get(threat_type, cls.MEDIUM)


class DefenseAction(Enum):
    """Actions the defense system can take."""

    TIGHTEN_RATE_LIMIT = "tighten_rate_limit"
    BLOCK_SOURCE_IP = "block_source_ip"
    REQUIRE_STRONGER_AUTH = "require_stronger_auth"
    INCREASE_LOGGING = "increase_logging"
    ENABLE_DEEP_INSPECTION = "enable_deep_inspection"
    QUARANTINE_TENANT = "quarantine_tenant"
    ROTATE_KEYS = "rotate_keys"
    ESCALATE_ALERT = "escalate_alert"
    DECAY_THREAT = "decay_threat"


# ---------------------------------------------------------------------------
# Data Structures
# ---------------------------------------------------------------------------


@dataclass
class ThreatEvent:
    """A single observed threat event."""

    event_type: ThreatType
    source_ip: str = ""
    tenant_id: str = ""
    details: dict[str, Any] = field(default_factory=dict)
    timestamp: float = field(default_factory=time.time)
    severity: SeverityLevel = SeverityLevel.MEDIUM

    def __post_init__(self) -> None:
        if self.severity == SeverityLevel.MEDIUM:
            self.severity = SeverityLevel.for_threat(self.event_type)


@dataclass
class AttackPattern:
    """Detected attack pattern from aggregated threat events."""

    pattern_id: str
    threat_type: ThreatType
    source_fingerprint: str  # Hashed source identifier
    frequency: int  # Events in window
    velocity: float  # Events per minute
    first_seen: float
    last_seen: float
    severity: SeverityLevel
    is_active: bool = True

    @property
    def duration_seconds(self) -> float:
        return max(0.1, self.last_seen - self.first_seen)

    @property
    def threat_score(self) -> float:
        """Composite threat score 0.0-1.0."""
        freq_component = min(1.0, self.frequency / 50)
        velocity_component = min(1.0, self.velocity / 10)
        severity_component = self.severity.value / 4.0
        recency = max(0, 1.0 - (time.time() - self.last_seen) / 3600)
        return min(1.0, (freq_component * 0.25 + velocity_component * 0.30 + severity_component * 0.30 + recency * 0.15))


@dataclass
class DefenseMutation:
    """A defensive parameter change triggered by threat intelligence."""

    action: DefenseAction
    reason: str
    pattern_id: str
    parameters: dict[str, Any] = field(default_factory=dict)
    applied_at: float = field(default_factory=time.time)
    expires_at: float = 0.0  # 0 = permanent
    reverted: bool = False


@dataclass
class SecurityPosture:
    """Overall security posture assessment."""

    score: float  # 0.0 (compromised) - 1.0 (hardened)
    grade: str  # A+ through F
    active_threats: int
    active_patterns: int
    active_mutations: int
    blocked_sources: int
    recommendations: list[str]
    timestamp: float = field(default_factory=time.time)

    def to_dict(self) -> dict[str, Any]:
        return {
            "score": round(self.score, 3),
            "grade": self.grade,
            "activeThreats": self.active_threats,
            "activePatterns": self.active_patterns,
            "activeMutations": self.active_mutations,
            "blockedSources": self.blocked_sources,
            "recommendations": self.recommendations,
            "timestamp": self.timestamp,
        }


# ---------------------------------------------------------------------------
# Threat Tracker
# ---------------------------------------------------------------------------


class ThreatTracker:
    """Tracks and aggregates threat events into attack patterns.

    Uses a sliding window to detect burst patterns and sustained attacks.
    Threat memory decays over time — old patterns lose relevance.
    """

    def __init__(self, window_seconds: float = 300.0, decay_hours: float = 24.0) -> None:
        self._events: list[ThreatEvent] = []
        self._patterns: dict[str, AttackPattern] = {}
        self._lock = threading.Lock()
        self._window = window_seconds
        self._decay_seconds = decay_hours * 3600

    def record(self, event: ThreatEvent) -> AttackPattern | None:
        """Record a threat event and detect emerging patterns."""
        with self._lock:
            self._events.append(event)
            self._prune_old_events()
            return self._detect_pattern(event)

    def _prune_old_events(self) -> None:
        cutoff = time.time() - self._decay_seconds
        self._events = [e for e in self._events if e.timestamp > cutoff]

    def _source_fingerprint(self, event: ThreatEvent) -> str:
        raw = f"{event.source_ip}:{event.tenant_id}:{event.event_type.value}"
        return hashlib.sha256(raw.encode()).hexdigest()[:16]

    def _detect_pattern(self, event: ThreatEvent) -> AttackPattern | None:
        fp = self._source_fingerprint(event)
        now = time.time()
        window_start = now - self._window

        # Count events from this source in the window
        window_events = [e for e in self._events if self._source_fingerprint(e) == fp and e.timestamp > window_start]

        frequency = len(window_events)
        if frequency < 3:
            return None  # Not enough to form a pattern

        first_ts = min(e.timestamp for e in window_events)
        duration = max(1.0, now - first_ts)
        velocity = frequency / (duration / 60.0)

        pattern_id = f"pat-{fp}-{event.event_type.value}"
        pattern = AttackPattern(
            pattern_id=pattern_id,
            threat_type=event.event_type,
            source_fingerprint=fp,
            frequency=frequency,
            velocity=velocity,
            first_seen=first_ts,
            last_seen=now,
            severity=event.severity,
            is_active=True,
        )
        self._patterns[pattern_id] = pattern
        return pattern

    @property
    def active_patterns(self) -> list[AttackPattern]:
        with self._lock:
            self._decay_patterns()
            return [p for p in self._patterns.values() if p.is_active]

    def _decay_patterns(self) -> None:
        now = time.time()
        for pattern in self._patterns.values():
            if now - pattern.last_seen > self._decay_seconds:
                pattern.is_active = False

    @property
    def event_count(self) -> int:
        with self._lock:
            return len(self._events)


# ---------------------------------------------------------------------------
# Attack Pivot Engine
# ---------------------------------------------------------------------------


class AttackPivotEngine:
    """Converts attack patterns into defensive intelligence.

    The pivot engine analyzes attack vectors and determines what
    defensive mutations should be applied to harden the system.
    Each attack vector is "pivoted" — turned from a vulnerability
    into a strength by specifically targeting defenses against
    that exact attack type.
    """

    def pivot(self, pattern: AttackPattern) -> list[DefenseMutation]:
        """Generate defense mutations from an attack pattern."""
        mutations: list[DefenseMutation] = []
        score = pattern.threat_score

        # --- Rate limit tightening ---
        if pattern.threat_type in (ThreatType.RATE_LIMIT_HIT, ThreatType.SUSPICIOUS_VELOCITY):
            reduction_factor = max(0.25, 1.0 - score)
            mutations.append(
                DefenseMutation(
                    action=DefenseAction.TIGHTEN_RATE_LIMIT,
                    reason=f"Velocity attack detected ({pattern.velocity:.1f}/min) from {pattern.source_fingerprint}",
                    pattern_id=pattern.pattern_id,
                    parameters={"reduction_factor": reduction_factor, "source": pattern.source_fingerprint},
                    expires_at=time.time() + 3600,  # 1 hour
                )
            )

        # --- Source blocking ---
        if score > 0.7 and pattern.threat_type in (
            ThreatType.AUTH_BRUTE_FORCE,
            ThreatType.TENANT_ESCALATION,
            ThreatType.PATH_TRAVERSAL,
            ThreatType.PAYLOAD_INJECTION,
        ):
            mutations.append(
                DefenseMutation(
                    action=DefenseAction.BLOCK_SOURCE_IP,
                    reason=f"High-severity attack pattern: {pattern.threat_type.value} (score={score:.2f})",
                    pattern_id=pattern.pattern_id,
                    parameters={"source": pattern.source_fingerprint, "duration_seconds": 7200},
                    expires_at=time.time() + 7200,  # 2 hours
                )
            )

        # --- Auth strengthening ---
        if pattern.threat_type in (ThreatType.AUTH_FAILURE, ThreatType.MALFORMED_JWT, ThreatType.AUTH_BRUTE_FORCE):
            mutations.append(
                DefenseMutation(
                    action=DefenseAction.REQUIRE_STRONGER_AUTH,
                    reason=f"Auth attack pattern: {pattern.frequency} failures in {pattern.duration_seconds:.0f}s",
                    pattern_id=pattern.pattern_id,
                    parameters={
                        "require_recent_jwt": True,
                        "max_jwt_age_seconds": max(60, int(300 * (1 - score))),
                    },
                    expires_at=time.time() + 1800,  # 30 min
                )
            )

        # --- Deep inspection ---
        if pattern.threat_type in (ThreatType.PAYLOAD_INJECTION, ThreatType.SCHEMA_VIOLATION):
            mutations.append(
                DefenseMutation(
                    action=DefenseAction.ENABLE_DEEP_INSPECTION,
                    reason=f"Injection attempt detected ({pattern.frequency} events)",
                    pattern_id=pattern.pattern_id,
                    parameters={"inspect_mode": "strict", "log_full_payloads": True},
                    expires_at=time.time() + 3600,
                )
            )

        # --- Tenant quarantine ---
        if pattern.threat_type == ThreatType.TENANT_ESCALATION and score > 0.8:
            mutations.append(
                DefenseMutation(
                    action=DefenseAction.QUARANTINE_TENANT,
                    reason=f"Tenant escalation attempt (score={score:.2f})",
                    pattern_id=pattern.pattern_id,
                    parameters={"quarantine_mode": "read_only"},
                    expires_at=time.time() + 3600,
                )
            )

        # --- Key rotation ---
        if pattern.threat_type == ThreatType.REPLAY_ATTACK and score > 0.5:
            mutations.append(
                DefenseMutation(
                    action=DefenseAction.ROTATE_KEYS,
                    reason="Replay attack detected — rotating signing keys",
                    pattern_id=pattern.pattern_id,
                    parameters={"rotate_jwt": True, "rotate_api_keys": True},
                )
            )

        # --- Alert escalation ---
        if pattern.severity in (SeverityLevel.HIGH, SeverityLevel.CRITICAL) and score > 0.6:
            mutations.append(
                DefenseMutation(
                    action=DefenseAction.ESCALATE_ALERT,
                    reason=f"High-severity pattern requires human review: {pattern.threat_type.value}",
                    pattern_id=pattern.pattern_id,
                    parameters={"channels": ["pagerduty", "slack"], "priority": pattern.severity.value},
                )
            )

        return mutations


# ---------------------------------------------------------------------------
# Defense Mutator
# ---------------------------------------------------------------------------


class DefenseMutator:
    """Applies and tracks defensive parameter mutations.

    Mutations are time-bound and auto-revert when their expiry passes.
    The mutator maintains a history of all mutations for audit.
    """

    def __init__(self) -> None:
        self._active_mutations: list[DefenseMutation] = []
        self._history: list[DefenseMutation] = []
        self._blocked_sources: set[str] = set()
        self._rate_limit_overrides: dict[str, float] = {}
        self._lock = threading.Lock()

    def apply(self, mutation: DefenseMutation) -> None:
        """Apply a defense mutation."""
        with self._lock:
            self._active_mutations.append(mutation)
            self._history.append(mutation)
            self._execute_mutation(mutation)

    def _execute_mutation(self, mutation: DefenseMutation) -> None:
        if mutation.action == DefenseAction.BLOCK_SOURCE_IP:
            source = mutation.parameters.get("source", "")
            if source:
                self._blocked_sources.add(source)

        if mutation.action == DefenseAction.TIGHTEN_RATE_LIMIT:
            source = mutation.parameters.get("source", "")
            factor = mutation.parameters.get("reduction_factor", 0.5)
            self._rate_limit_overrides[source] = factor

    def revert_expired(self) -> list[DefenseMutation]:
        """Revert mutations past their expiry. Return reverted list."""
        now = time.time()
        reverted = []
        with self._lock:
            still_active = []
            for m in self._active_mutations:
                if m.expires_at > 0 and now >= m.expires_at and not m.reverted:
                    m.reverted = True
                    self._undo_mutation(m)
                    reverted.append(m)
                elif not m.reverted:
                    still_active.append(m)
            self._active_mutations = still_active
        return reverted

    def _undo_mutation(self, mutation: DefenseMutation) -> None:
        if mutation.action == DefenseAction.BLOCK_SOURCE_IP:
            source = mutation.parameters.get("source", "")
            self._blocked_sources.discard(source)
        if mutation.action == DefenseAction.TIGHTEN_RATE_LIMIT:
            source = mutation.parameters.get("source", "")
            self._rate_limit_overrides.pop(source, None)

    def is_blocked(self, source_fingerprint: str) -> bool:
        with self._lock:
            return source_fingerprint in self._blocked_sources

    def rate_limit_factor(self, source_fingerprint: str) -> float:
        """Return rate limit multiplier for a source (1.0 = normal)."""
        with self._lock:
            return self._rate_limit_overrides.get(source_fingerprint, 1.0)

    @property
    def active_count(self) -> int:
        with self._lock:
            return len(self._active_mutations)

    @property
    def blocked_count(self) -> int:
        with self._lock:
            return len(self._blocked_sources)


# ---------------------------------------------------------------------------
# Posture Scorer
# ---------------------------------------------------------------------------


class PostureScorer:
    """Computes overall security posture from threat intelligence."""

    GRADE_THRESHOLDS = [  # noqa: RUF012
        (0.95, "A+"),
        (0.90, "A"),
        (0.85, "A-"),
        (0.80, "B+"),
        (0.75, "B"),
        (0.70, "B-"),
        (0.60, "C"),
        (0.50, "D"),
        (0.0, "F"),
    ]

    def score(
        self,
        active_patterns: list[AttackPattern],
        active_mutations: int,
        blocked_sources: int,
    ) -> SecurityPosture:
        # Base score starts at 1.0 (perfect)
        base_score = 1.0

        # Deduct for active threats
        if active_patterns:
            max_threat = max(p.threat_score for p in active_patterns)
            threat_deduction = max_threat * 0.3
            pattern_deduction = min(0.2, len(active_patterns) * 0.03)
            base_score -= threat_deduction + pattern_deduction

        # Bonus for active defenses (shows the system is responding)
        if active_mutations > 0:
            defense_bonus = min(0.05, active_mutations * 0.01)
            base_score += defense_bonus

        score = max(0.0, min(1.0, base_score))
        grade = self._compute_grade(score)
        recommendations = self._recommendations(active_patterns, score)

        return SecurityPosture(
            score=score,
            grade=grade,
            active_threats=sum(1 for p in active_patterns if p.threat_score > 0.3),
            active_patterns=len(active_patterns),
            active_mutations=active_mutations,
            blocked_sources=blocked_sources,
            recommendations=recommendations,
        )

    def _compute_grade(self, score: float) -> str:
        for threshold, grade in self.GRADE_THRESHOLDS:
            if score >= threshold:
                return grade
        return "F"

    def _recommendations(self, patterns: list[AttackPattern], score: float) -> list[str]:
        recs = []
        if score < 0.7:
            recs.append("CRITICAL: Security posture degraded — review active attack patterns immediately")
        threat_types = {p.threat_type for p in patterns if p.is_active}
        if ThreatType.AUTH_BRUTE_FORCE in threat_types:
            recs.append("Enable account lockout or CAPTCHA for repeated auth failures")
        if ThreatType.PAYLOAD_INJECTION in threat_types:
            recs.append("Review input sanitization rules and enable WAF if not active")
        if ThreatType.TENANT_ESCALATION in threat_types:
            recs.append("Audit tenant isolation boundaries and review RBAC configuration")
        if ThreatType.REPLAY_ATTACK in threat_types:
            recs.append("Implement nonce-based request deduplication")
        if not recs:
            recs.append("No immediate action required — defense posture is healthy")
        return recs


# ---------------------------------------------------------------------------
# Defense Orchestrator (Main Entry Point)
# ---------------------------------------------------------------------------


class DefenseOrchestrator:
    """Self-repairing adaptive defense system.

    Combines threat tracking, attack pivoting, defense mutation,
    and posture scoring into a single autonomous security engine.

    The system continuously learns from attack patterns and
    auto-mutates its defensive parameters. When attacks subside,
    temporary mutations auto-expire and the system returns to
    baseline — a self-repairing cycle.
    """

    def __init__(
        self,
        window_seconds: float = 300.0,
        decay_hours: float = 24.0,
    ) -> None:
        self.tracker = ThreatTracker(window_seconds, decay_hours)
        self.pivot_engine = AttackPivotEngine()
        self.mutator = DefenseMutator()
        self.scorer = PostureScorer()

    def record_event(self, event: ThreatEvent) -> list[DefenseMutation]:
        """Record a security event and auto-generate defenses if a pattern emerges."""
        pattern = self.tracker.record(event)
        if pattern is None:
            return []

        mutations = self.pivot_engine.pivot(pattern)
        for m in mutations:
            self.mutator.apply(m)
        return mutations

    def evaluate_and_mutate(self) -> list[DefenseMutation]:
        """Re-evaluate all active patterns and apply new mutations."""
        all_mutations: list[DefenseMutation] = []
        for pattern in self.tracker.active_patterns:
            mutations = self.pivot_engine.pivot(pattern)
            for m in mutations:
                self.mutator.apply(m)
            all_mutations.extend(mutations)

        # Also revert expired mutations (self-repair)
        self.mutator.revert_expired()
        return all_mutations

    def security_posture(self) -> SecurityPosture:
        """Compute the current security posture score."""
        return self.scorer.score(
            active_patterns=self.tracker.active_patterns,
            active_mutations=self.mutator.active_count,
            blocked_sources=self.mutator.blocked_count,
        )

    def is_source_blocked(self, source_ip: str, tenant_id: str = "") -> bool:
        """Check if a source is currently blocked by adaptive defenses."""
        raw = f"{source_ip}:{tenant_id}:"
        fp = hashlib.sha256(raw.encode()).hexdigest()[:16]
        return self.mutator.is_blocked(fp)

    def self_heal(self) -> int:
        """Trigger self-healing — revert expired mutations and decay old threats."""
        reverted = self.mutator.revert_expired()
        return len(reverted)

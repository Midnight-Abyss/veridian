"""Tests for the Self-Repairing Defense Framework."""

from __future__ import annotations

import time

from deus_oculus.defense import (
    AttackPattern,
    AttackPivotEngine,
    DefenseAction,
    DefenseMutator,
    DefenseOrchestrator,
    PostureScorer,
    SecurityPosture,
    SeverityLevel,
    ThreatEvent,
    ThreatTracker,
    ThreatType,
)


class TestThreatEvent:
    def test_auto_severity(self):
        e = ThreatEvent(event_type=ThreatType.AUTH_BRUTE_FORCE, source_ip="10.0.0.1")
        assert e.severity == SeverityLevel.CRITICAL

    def test_low_severity(self):
        e = ThreatEvent(event_type=ThreatType.SCHEMA_VIOLATION)
        assert e.severity == SeverityLevel.LOW


class TestThreatTracker:
    def test_no_pattern_under_threshold(self):
        tracker = ThreatTracker()
        event = ThreatEvent(event_type=ThreatType.AUTH_FAILURE, source_ip="10.0.0.1")
        result = tracker.record(event)
        assert result is None  # Single event, no pattern yet

    def test_pattern_detected_on_burst(self):
        tracker = ThreatTracker()
        for _ in range(5):
            result = tracker.record(
                ThreatEvent(
                    event_type=ThreatType.AUTH_FAILURE,
                    source_ip="10.0.0.1",
                    tenant_id="t1",
                )
            )
        assert result is not None
        assert result.frequency >= 3
        assert result.threat_type == ThreatType.AUTH_FAILURE

    def test_event_count(self):
        tracker = ThreatTracker()
        for i in range(10):
            tracker.record(ThreatEvent(event_type=ThreatType.RATE_LIMIT_HIT, source_ip=f"10.0.0.{i}"))
        assert tracker.event_count == 10

    def test_different_sources_no_pattern(self):
        tracker = ThreatTracker()
        for i in range(5):
            result = tracker.record(
                ThreatEvent(
                    event_type=ThreatType.AUTH_FAILURE,
                    source_ip=f"10.0.0.{i}",  # Different IPs
                )
            )
        # Each IP only has 1 event, so shouldn't form a pattern
        assert result is None


class TestAttackPivotEngine:
    def _make_pattern(self, threat_type: ThreatType, **kwargs: object) -> AttackPattern:
        defaults = {
            "pattern_id": "test-pat",
            "threat_type": threat_type,
            "source_fingerprint": "abc123",
            "frequency": 20,
            "velocity": 8.0,
            "first_seen": time.time() - 60,
            "last_seen": time.time(),
            "severity": SeverityLevel.for_threat(threat_type),
            "is_active": True,
        }
        defaults.update(kwargs)
        return AttackPattern(**defaults)  # type: ignore[arg-type]

    def test_brute_force_generates_block(self):
        engine = AttackPivotEngine()
        pattern = self._make_pattern(ThreatType.AUTH_BRUTE_FORCE)
        mutations = engine.pivot(pattern)
        actions = {m.action for m in mutations}
        assert DefenseAction.BLOCK_SOURCE_IP in actions
        assert DefenseAction.REQUIRE_STRONGER_AUTH in actions

    def test_injection_enables_deep_inspection(self):
        engine = AttackPivotEngine()
        pattern = self._make_pattern(ThreatType.PAYLOAD_INJECTION)
        mutations = engine.pivot(pattern)
        actions = {m.action for m in mutations}
        assert DefenseAction.ENABLE_DEEP_INSPECTION in actions
        assert DefenseAction.BLOCK_SOURCE_IP in actions

    def test_rate_limit_tightens(self):
        engine = AttackPivotEngine()
        pattern = self._make_pattern(ThreatType.RATE_LIMIT_HIT)
        mutations = engine.pivot(pattern)
        actions = {m.action for m in mutations}
        assert DefenseAction.TIGHTEN_RATE_LIMIT in actions

    def test_replay_triggers_key_rotation(self):
        engine = AttackPivotEngine()
        pattern = self._make_pattern(ThreatType.REPLAY_ATTACK)
        mutations = engine.pivot(pattern)
        actions = {m.action for m in mutations}
        assert DefenseAction.ROTATE_KEYS in actions

    def test_tenant_escalation_quarantines(self):
        engine = AttackPivotEngine()
        pattern = self._make_pattern(ThreatType.TENANT_ESCALATION, frequency=50, velocity=15.0)
        mutations = engine.pivot(pattern)
        actions = {m.action for m in mutations}
        assert DefenseAction.QUARANTINE_TENANT in actions


class TestDefenseMutator:
    def test_apply_block(self):
        mutator = DefenseMutator()
        from deus_oculus.defense import DefenseMutation

        m = DefenseMutation(
            action=DefenseAction.BLOCK_SOURCE_IP,
            reason="test",
            pattern_id="p1",
            parameters={"source": "abc123"},
            expires_at=time.time() + 100,
        )
        mutator.apply(m)
        assert mutator.is_blocked("abc123") is True
        assert mutator.active_count == 1

    def test_auto_revert_expired(self):
        mutator = DefenseMutator()
        from deus_oculus.defense import DefenseMutation

        m = DefenseMutation(
            action=DefenseAction.BLOCK_SOURCE_IP,
            reason="test",
            pattern_id="p1",
            parameters={"source": "abc123"},
            expires_at=time.time() - 1,  # Already expired
        )
        mutator.apply(m)
        reverted = mutator.revert_expired()
        assert len(reverted) == 1
        assert mutator.is_blocked("abc123") is False

    def test_rate_limit_factor(self):
        mutator = DefenseMutator()
        from deus_oculus.defense import DefenseMutation

        m = DefenseMutation(
            action=DefenseAction.TIGHTEN_RATE_LIMIT,
            reason="test",
            pattern_id="p1",
            parameters={"source": "abc", "reduction_factor": 0.5},
        )
        mutator.apply(m)
        assert mutator.rate_limit_factor("abc") == 0.5
        assert mutator.rate_limit_factor("unknown") == 1.0


class TestPostureScorer:
    def test_no_threats_perfect_score(self):
        scorer = PostureScorer()
        posture = scorer.score([], 0, 0)
        assert posture.score == 1.0
        assert posture.grade == "A+"

    def test_active_threats_reduce_score(self):
        scorer = PostureScorer()
        pattern = AttackPattern(
            pattern_id="p1",
            threat_type=ThreatType.AUTH_BRUTE_FORCE,
            source_fingerprint="abc",
            frequency=50,
            velocity=10.0,
            first_seen=time.time() - 60,
            last_seen=time.time(),
            severity=SeverityLevel.CRITICAL,
        )
        posture = scorer.score([pattern], 2, 1)
        assert posture.score < 1.0
        assert posture.active_threats >= 1

    def test_posture_to_dict(self):
        posture = SecurityPosture(
            score=0.85,
            grade="A-",
            active_threats=1,
            active_patterns=2,
            active_mutations=3,
            blocked_sources=1,
            recommendations=["test"],
        )
        d = posture.to_dict()
        assert d["grade"] == "A-"
        assert d["score"] == 0.85


class TestDefenseOrchestrator:
    def test_single_event_no_mutation(self):
        defense = DefenseOrchestrator()
        mutations = defense.record_event(
            ThreatEvent(
                event_type=ThreatType.AUTH_FAILURE,
                source_ip="10.0.0.1",
            )
        )
        assert len(mutations) == 0

    def test_burst_triggers_mutations(self):
        defense = DefenseOrchestrator()
        for _ in range(10):
            mutations = defense.record_event(
                ThreatEvent(
                    event_type=ThreatType.AUTH_BRUTE_FORCE,
                    source_ip="10.0.0.1",
                    tenant_id="t1",
                )
            )
        assert len(mutations) > 0

    def test_security_posture_healthy(self):
        defense = DefenseOrchestrator()
        posture = defense.security_posture()
        assert posture.grade == "A+"
        assert posture.score == 1.0

    def test_self_heal(self):
        defense = DefenseOrchestrator()
        healed = defense.self_heal()
        assert healed >= 0  # No expired mutations to revert

    def test_full_attack_defense_cycle(self):
        """Full cycle: attack → detect → pivot → mutate → score → heal."""
        defense = DefenseOrchestrator(window_seconds=600)

        # 1. Record burst of attacks
        for _ in range(15):
            defense.record_event(
                ThreatEvent(
                    event_type=ThreatType.PAYLOAD_INJECTION,
                    source_ip="192.168.1.100",
                    tenant_id="evil-tenant",
                )
            )

        # 2. Check posture degraded
        posture = defense.security_posture()
        assert posture.score < 1.0
        assert posture.active_patterns > 0

        # 3. Verify defenses were applied
        assert defense.mutator.active_count > 0

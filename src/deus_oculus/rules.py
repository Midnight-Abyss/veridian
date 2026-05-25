"""Rule processor framework for Deus Oculus.

Provides a pluggable rule engine with built-in fraud detection rules
and typology aggregation, replacing the trivial score threshold.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Any


@dataclass(frozen=True)
class RuleSignal:
    """Output from a single rule evaluation."""

    rule_id: str
    triggered: bool
    weight: float = 1.0
    reason: str = ""


@dataclass(frozen=True)
class TypologyScore:
    """Aggregated score for a typology composed of multiple rules."""

    name: str
    score: float
    triggered_rules: list[str] = field(default_factory=list)


class BaseRule(ABC):
    """Abstract base for all fraud detection rules."""

    @property
    @abstractmethod
    def rule_id(self) -> str:
        """Unique identifier for this rule."""

    @property
    def default_weight(self) -> float:
        return 1.0

    @abstractmethod
    def evaluate(self, envelope: dict[str, Any]) -> RuleSignal:
        """Evaluate the rule against a transaction envelope."""


class VelocityRule(BaseRule):
    """Detects high transaction velocity patterns.

    Triggers when the transaction frequency indicator exceeds a threshold,
    suggesting potential automated or fraudulent activity.
    """

    @property
    def rule_id(self) -> str:
        return "velocity-24h"

    def evaluate(self, envelope: dict[str, Any]) -> RuleSignal:
        signals = envelope.get("ruleSignals", [])
        for signal in signals:
            if signal.get("ruleId") == self.rule_id:
                return RuleSignal(
                    rule_id=self.rule_id,
                    triggered=bool(signal.get("triggered", False)),
                    weight=float(signal.get("weight", self.default_weight)),
                    reason="high transaction velocity detected" if signal.get("triggered") else "",
                )
        return RuleSignal(rule_id=self.rule_id, triggered=False, weight=0.0)


class AmountThresholdRule(BaseRule):
    """Flags transactions with anomalous amounts.

    Works with the deterministic score as a proxy for amount anomaly
    detection. Scores >= 0.75 indicate suspicious amount patterns.
    """

    @property
    def rule_id(self) -> str:
        return "amount-anomaly"

    @property
    def default_weight(self) -> float:
        return 0.8

    def evaluate(self, envelope: dict[str, Any]) -> RuleSignal:
        score = float(envelope.get("deterministicScore", 0))
        triggered = score >= 0.75
        return RuleSignal(
            rule_id=self.rule_id,
            triggered=triggered,
            weight=self.default_weight if triggered else 0.0,
            reason="transaction amount exceeds anomaly threshold" if triggered else "",
        )


class GeographicAnomalyRule(BaseRule):
    """Detects geographic inconsistencies in transaction patterns.

    Examines typology signals for geographic anomaly indicators.
    """

    @property
    def rule_id(self) -> str:
        return "geo-anomaly"

    @property
    def default_weight(self) -> float:
        return 0.7

    def evaluate(self, envelope: dict[str, Any]) -> RuleSignal:
        typologies = envelope.get("typologies", [])
        for typo in typologies:
            if typo.get("name") in ("geographic", "geo-anomaly", "location"):
                score = float(typo.get("score", 0))
                triggered = score >= 0.6
                return RuleSignal(
                    rule_id=self.rule_id,
                    triggered=triggered,
                    weight=self.default_weight if triggered else 0.0,
                    reason="geographic anomaly detected" if triggered else "",
                )
        return RuleSignal(rule_id=self.rule_id, triggered=False, weight=0.0)


class TimePatternRule(BaseRule):
    """Identifies unusual temporal transaction patterns.

    Flags transactions occurring during atypical hours or with
    irregular timing intervals.
    """

    @property
    def rule_id(self) -> str:
        return "time-pattern"

    @property
    def default_weight(self) -> float:
        return 0.5

    def evaluate(self, envelope: dict[str, Any]) -> RuleSignal:
        typologies = envelope.get("typologies", [])
        for typo in typologies:
            if typo.get("name") in ("time-pattern", "temporal", "timing"):
                score = float(typo.get("score", 0))
                triggered = score >= 0.7
                return RuleSignal(
                    rule_id=self.rule_id,
                    triggered=triggered,
                    weight=self.default_weight if triggered else 0.0,
                    reason="unusual temporal pattern detected" if triggered else "",
                )
        return RuleSignal(rule_id=self.rule_id, triggered=False, weight=0.0)


class IdentityMismatchRule(BaseRule):
    """Detects identity-related inconsistencies.

    Checks for signals indicating identity mismatches between
    the originator and beneficiary profiles.
    """

    @property
    def rule_id(self) -> str:
        return "identity-mismatch"

    @property
    def default_weight(self) -> float:
        return 0.9

    def evaluate(self, envelope: dict[str, Any]) -> RuleSignal:
        signals = envelope.get("ruleSignals", [])
        for signal in signals:
            if signal.get("ruleId") in ("identity-mismatch", "id-mismatch"):
                return RuleSignal(
                    rule_id=self.rule_id,
                    triggered=bool(signal.get("triggered", False)),
                    weight=float(signal.get("weight", self.default_weight)),
                    reason="identity mismatch detected" if signal.get("triggered") else "",
                )
        return RuleSignal(rule_id=self.rule_id, triggered=False, weight=0.0)


# -------------------------------------------------------------------
# Typology aggregation
# -------------------------------------------------------------------

TYPOLOGY_RULE_MAP: dict[str, list[str]] = {
    "velocity": ["velocity-24h", "time-pattern"],
    "amount-anomaly": ["amount-anomaly"],
    "geographic": ["geo-anomaly"],
    "identity": ["identity-mismatch"],
}


class TypologyAggregator:
    """Computes composite typology scores from individual rule signals."""

    def __init__(self, typology_map: dict[str, list[str]] | None = None) -> None:
        self.typology_map = typology_map or TYPOLOGY_RULE_MAP

    def aggregate(self, signals: list[RuleSignal]) -> list[TypologyScore]:
        """Aggregate rule signals into typology scores."""
        signal_lookup = {s.rule_id: s for s in signals}
        scores: list[TypologyScore] = []

        for typo_name, rule_ids in self.typology_map.items():
            triggered_rules: list[str] = []
            total_weight = 0.0
            triggered_weight = 0.0

            for rule_id in rule_ids:
                signal = signal_lookup.get(rule_id)
                if signal is None:
                    continue
                total_weight += signal.weight
                if signal.triggered:
                    triggered_weight += signal.weight
                    triggered_rules.append(rule_id)

            score = triggered_weight / total_weight if total_weight > 0 else 0.0
            scores.append(
                TypologyScore(
                    name=typo_name,
                    score=round(score, 4),
                    triggered_rules=triggered_rules,
                )
            )

        return scores


# -------------------------------------------------------------------
# Rule engine orchestrator
# -------------------------------------------------------------------

DEFAULT_RULES: list[BaseRule] = [
    VelocityRule(),
    AmountThresholdRule(),
    GeographicAnomalyRule(),
    TimePatternRule(),
    IdentityMismatchRule(),
]


class RuleEngine:
    """Orchestrates rule evaluation and typology aggregation.

    Usage:
        engine = RuleEngine()
        result = engine.evaluate(envelope)
        print(result.composite_score, result.triggered_rules)
    """

    def __init__(
        self,
        rules: list[BaseRule] | None = None,
        aggregator: TypologyAggregator | None = None,
    ) -> None:
        self.rules = rules or list(DEFAULT_RULES)
        self.aggregator = aggregator or TypologyAggregator()

    @dataclass
    class Result:
        """Output of rule engine evaluation."""

        signals: list[RuleSignal]
        typology_scores: list[TypologyScore]
        composite_score: float
        triggered_rules: list[str]
        reasons: list[str]

    def evaluate(self, envelope: dict[str, Any]) -> Result:
        """Run all rules against the envelope and aggregate into typologies."""
        signals = [rule.evaluate(envelope) for rule in self.rules]
        typology_scores = self.aggregator.aggregate(signals)

        triggered = [s for s in signals if s.triggered]
        triggered_rules = [s.rule_id for s in triggered]
        reasons = [s.reason for s in triggered if s.reason]

        # Composite score: weighted average of typology scores
        total_weight = sum(ts.score for ts in typology_scores)
        n_typologies = len(typology_scores) or 1
        composite = min(1.0, total_weight / n_typologies)

        # Blend with the provided deterministic score
        det_score = float(envelope.get("deterministicScore", 0))
        blended = 0.6 * det_score + 0.4 * composite

        return self.Result(
            signals=signals,
            typology_scores=typology_scores,
            composite_score=round(blended, 4),
            triggered_rules=triggered_rules,
            reasons=reasons,
        )

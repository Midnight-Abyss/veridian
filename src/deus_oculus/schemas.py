"""Pydantic schemas for Deus Oculus AI input/output validation.

Enforces strict contracts on what the AI layer receives and returns,
making the risk factor scale unambiguous and safe for downstream systems.
"""

from __future__ import annotations

from enum import Enum
from typing import Annotated

from pydantic import BaseModel, Field, field_validator


class AIMode(str, Enum):
    offline = "offline"
    shadow = "shadow"
    advisory = "advisory"
    gated = "gated"


class AIOutput(BaseModel):
    """Validated AI model response.

    Enforces that every AI layer response carries a bounded numerical
    risk score AND a non-empty string justification.  Downstream systems
    must never parse raw unvalidated AI text.
    """

    risk_score: Annotated[float, Field(ge=0.0, le=1.0, alias="riskScore")]
    justification: Annotated[str, Field(min_length=5, max_length=1000, alias="justification")]
    mode: AIMode = AIMode.advisory
    few_shot_version: str = Field(default="v1", alias="fewShotVersion")

    model_config = {"populate_by_name": True}

    @field_validator("justification")
    @classmethod
    def justification_not_placeholder(cls, v: str) -> str:
        forbidden = {"n/a", "none", "null", "undefined", "unknown", "placeholder"}
        if v.strip().lower() in forbidden:
            raise ValueError("justification must not be a placeholder value")
        return v.strip()

    @field_validator("risk_score")
    @classmethod
    def score_is_finite(cls, v: float) -> float:
        import math

        if not math.isfinite(v):
            raise ValueError("riskScore must be a finite number")
        return round(v, 6)


class FewShotExample(BaseModel):
    """A single labelled transaction example for few-shot prompting."""

    label: str = Field(pattern=r"^(fraudulent|legitimate)$")
    transaction_id: str = Field(min_length=1, alias="transactionId")
    amount_usd: float = Field(ge=0.0, alias="amountUsd")
    monthly_average_usd: float = Field(ge=0.0, alias="monthlyAverageUsd")
    anomaly_description: str = Field(min_length=5, alias="anomalyDescription")

    model_config = {"populate_by_name": True}


class AIRequest(BaseModel):
    """Structured AI reasoning request with few-shot context.

    Passed to the AI layer instead of raw JSON, ensuring consistent
    prompt structure and few-shot examples.
    """

    transaction_id: str = Field(min_length=1, alias="transactionId")
    deterministic_score: Annotated[float, Field(ge=0.0, le=1.0, alias="deterministicScore")]
    deterministic_decision: str = Field(alias="deterministicDecision")
    triggered_rules: list[str] = Field(default_factory=list, alias="triggeredRules")
    typology_scores: list[dict] = Field(default_factory=list, alias="typologyScores")
    few_shot_examples: list[FewShotExample] = Field(default_factory=list, alias="fewShotExamples")

    model_config = {"populate_by_name": True}

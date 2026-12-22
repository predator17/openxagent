"""Critic output contract — CriticOutput with frozen rubric weights (ADR-0017).

Defines the Quality Critic's structured output including the seven-dimension
rubric, weighted-average validation, quality-band classification, and
revision suggestions consumed by the Supervisor routing engine.

References:
    - PRD §Quality Critic Rubric
    - Doc #7 §10
    - ATs: AT-065..AT-078
"""

from __future__ import annotations

from typing import Literal

from pydantic import Field, ValidationInfo, field_validator, model_validator

from pred17ator.models.base import (
    Citation,
    CoercedStrList,
    QualityBand,
    StrictModel,
    TraceMetadata,
    VersionedModel,
)

# ---------------------------------------------------------------------------
# Dimension name literal — must cover all seven rubric dimensions.
# ---------------------------------------------------------------------------
_RubricDimension = Literal[
    "engagement_potential",
    "clarity_readability",
    "emotional_resonance",
    "trend_mood_alignment",
    "factual_accuracy",
    "platform_optimization",
    "visual_synergy",
]

_FROZEN_WEIGHTS: dict[str, float] = {
    "engagement_potential": 0.25,
    "clarity_readability": 0.20,
    "emotional_resonance": 0.20,
    "trend_mood_alignment": 0.15,
    "factual_accuracy": 0.10,
    "platform_optimization": 0.05,
    "visual_synergy": 0.05,
}


class RubricScore(StrictModel):
    """Single dimension of the seven-dimension critic rubric (Doc #7 §10).

    Attributes:
        dimension: The rubric axis being scored.
        weight: Normalised weight (0..1); all seven weights should sum to 1.0.
        score: Raw dimension score (0..100).
        rationale: Human-readable justification.
        evidence: Optional citations backing the score.
    """

    dimension: _RubricDimension
    weight: float = Field(ge=0.0, le=1.0)
    score: float = Field(ge=0.0, le=100.0)
    rationale: str = Field(min_length=10, max_length=600)
    evidence: list[Citation] = Field(default_factory=list)


class CriticOutput(VersionedModel):
    """Structured output of the Quality Critic agent (Doc #7 §10).

    Invariants:
        * Exactly seven ``RubricScore`` entries (one per dimension).
        * ``weighted_average`` matches the rubric math within ±0.5 tolerance.
        * ``quality_band`` is derived from ``overall_score`` thresholds.

    Attributes:
        iteration: Refinement cycle counter (0-based).
        overall_score: Unweighted aggregate score (0..100).
        weighted_average: Weighted sum of rubric scores (validated).
        delta_vs_previous: Change from previous iteration, if any.
        rubric: Exactly seven dimension scores.
        rubric_failures: Dimensions that fell below pass thresholds.
        revise_suggestions: Actionable feedback for the Writer/Editor.
        factual_accuracy_pct: Percentage of verifiable claims confirmed.
        re_invoke_researcher: Whether the Supervisor should re-invoke the
            Researcher to fill factual gaps.
        quality_band: Traffic-light classification (red / amber / green).
        trace: Observability metadata for Langfuse correlation.
    """

    iteration: int = Field(ge=0, default=0)
    overall_score: float = Field(ge=0.0, le=100.0)
    delta_vs_previous: float | None = None
    delta_summary: str | None = None
    rubric: list[RubricScore] = Field(min_length=7, max_length=7)
    weighted_average: float = Field(ge=0.0, le=100.0)
    rubric_failures: CoercedStrList = Field(default_factory=list)
    revise_suggestions: CoercedStrList = Field(default_factory=list)
    factual_accuracy_pct: float = Field(ge=0.0, le=100.0, default=100.0)
    re_invoke_researcher: bool = False
    quality_band: QualityBand = "amber"
    trace: TraceMetadata = Field(default_factory=TraceMetadata.unset)

    @field_validator("weighted_average")
    @classmethod
    def _matches_rubric_math(cls, v: float, info: ValidationInfo) -> float:
        """Ensure ``weighted_average`` matches the weighted rubric sum.

        Tolerance of ±0.5 accounts for floating-point rounding differences
        between agent-generated values and the exact sum.
        """
        rubric = info.data.get("rubric", [])
        expected = sum(r.weight * r.score for r in rubric)
        if abs(v - expected) > 0.5:
            detail = (
                f"weighted_average ({v}) diverges from "
                f"rubric weighted sum ({expected}) by more than ±0.5"
            )
            raise ValueError(detail)
        return v

    @model_validator(mode="after")
    def _frozen_rubric_invariants(self) -> CriticOutput:
        """Enforce frozen weights and unique dimensions (Doc #7 §10.1)."""
        seen: set[str] = set()
        for entry in self.rubric:
            if entry.dimension in seen:
                raise ValueError(f"duplicate rubric dimension: {entry.dimension}")
            seen.add(entry.dimension)
            expected_w = _FROZEN_WEIGHTS.get(entry.dimension)
            if expected_w is not None and abs(entry.weight - expected_w) > 1e-6:
                raise ValueError(
                    f"dimension '{entry.dimension}' weight must be {expected_w}, got {entry.weight}"
                )
        weight_sum = sum(r.weight for r in self.rubric)
        if abs(weight_sum - 1.0) > 1e-6:
            raise ValueError(f"rubric weights must sum to 1.0, got {weight_sum}")
        return self

"""Tests for CriticOutput and RubricScore.

References:
    - Doc #7 §10 (CriticOutput, RubricScore)
    - Doc #9 CT-critic-001 (frozen rubric weights)
    - PRD §Quality Critic Rubric
"""

from __future__ import annotations

from uuid import UUID

from pydantic import ValidationError
import pytest

from pred17ator.models.base import CostBreakdown, TraceMetadata
from pred17ator.models.critic import CriticOutput, RubricScore

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

_FROZEN_DIMENSIONS = [
    "engagement_potential",
    "clarity_readability",
    "emotional_resonance",
    "trend_mood_alignment",
    "factual_accuracy",
    "platform_optimization",
    "visual_synergy",
]
_FROZEN_WEIGHTS = [0.25, 0.20, 0.20, 0.15, 0.10, 0.05, 0.05]


def _make_rubric() -> list[RubricScore]:
    return [
        RubricScore(dimension=d, weight=w, score=80.0, rationale="x" * 20, evidence=[])  # type: ignore[arg-type]
        for d, w in zip(_FROZEN_DIMENSIONS, _FROZEN_WEIGHTS, strict=True)
    ]


def _trace() -> TraceMetadata:
    return TraceMetadata(
        run_id=UUID("00000000-0000-0000-0000-000000000001"),
        node_name="critic",
        iteration=1,
        cost=CostBreakdown(llm_usd=0.01, total_usd=0.01),
        latency_ms=500,
    )


# ---------------------------------------------------------------------------
# RubricScore
# ---------------------------------------------------------------------------


class TestRubricScore:
    def test_construction(self) -> None:
        rs = RubricScore(
            dimension="engagement_potential",
            weight=0.25,
            score=85.0,
            rationale="Good engagement potential overall",
        )
        assert rs.dimension == "engagement_potential"
        assert rs.weight == 0.25
        assert rs.score == 85.0

    @pytest.mark.parametrize("dim", _FROZEN_DIMENSIONS)
    def test_dimension_seven_values(self, dim: str) -> None:
        rs = RubricScore(dimension=dim, weight=0.1, score=50.0, rationale="x" * 20)  # type: ignore[arg-type]
        assert rs.dimension == dim

    def test_invalid_dimension_rejected(self) -> None:
        with pytest.raises(ValidationError, match="literal"):
            RubricScore(
                dimension="invalid_dim",  # type: ignore[arg-type]
                weight=0.1,
                score=50.0,
                rationale="x" * 20,
            )

    def test_weight_upper_bound(self) -> None:
        with pytest.raises(ValidationError, match="less than or equal to 1"):
            RubricScore(
                dimension="engagement_potential",
                weight=1.1,
                score=50.0,
                rationale="x" * 20,
            )

    def test_weight_lower_bound(self) -> None:
        with pytest.raises(ValidationError, match="greater than or equal to 0"):
            RubricScore(
                dimension="engagement_potential",
                weight=-0.1,
                score=50.0,
                rationale="x" * 20,
            )

    def test_score_upper_bound(self) -> None:
        with pytest.raises(ValidationError, match="less than or equal to 100"):
            RubricScore(
                dimension="engagement_potential",
                weight=0.25,
                score=101.0,
                rationale="x" * 20,
            )

    def test_score_lower_bound(self) -> None:
        with pytest.raises(ValidationError, match="greater than or equal to 0"):
            RubricScore(
                dimension="engagement_potential",
                weight=0.25,
                score=-1.0,
                rationale="x" * 20,
            )

    def test_rationale_min_length(self) -> None:
        with pytest.raises(ValidationError, match="at least 10"):
            RubricScore(
                dimension="engagement_potential",
                weight=0.25,
                score=50.0,
                rationale="short",
            )

    def test_rationale_at_min_10_ok(self) -> None:
        rs = RubricScore(
            dimension="engagement_potential",
            weight=0.25,
            score=50.0,
            rationale="x" * 10,
        )
        assert len(rs.rationale) == 10

    def test_rationale_max_length(self) -> None:
        with pytest.raises(ValidationError, match="at most 600"):
            RubricScore(
                dimension="engagement_potential",
                weight=0.25,
                score=50.0,
                rationale="x" * 601,
            )

    def test_evidence_default_empty(self) -> None:
        rs = RubricScore(
            dimension="engagement_potential",
            weight=0.25,
            score=50.0,
            rationale="x" * 20,
        )
        assert rs.evidence == []

    def test_extra_rejected(self) -> None:
        with pytest.raises(ValidationError, match="Extra inputs"):
            RubricScore(
                dimension="engagement_potential",
                weight=0.25,
                score=50.0,
                rationale="x" * 20,
                extra=True,  # type: ignore[call-arg]
            )

    def test_rubric_score_zero_ok(self) -> None:
        rs = RubricScore(
            dimension="engagement_potential",
            weight=0.25,
            score=0.0,
            rationale="x" * 20,
        )
        assert rs.score == 0.0

    def test_rubric_score_hundred_ok(self) -> None:
        rs = RubricScore(
            dimension="engagement_potential",
            weight=0.25,
            score=100.0,
            rationale="x" * 20,
        )
        assert rs.score == 100.0


# ---------------------------------------------------------------------------
# CriticOutput
# ---------------------------------------------------------------------------


class TestCriticOutput:
    def test_rubric_weights_frozen_ct_critic_001(self) -> None:
        """CT-critic-001: model rejects rubric with wrong frozen weights."""
        rubric = list(_make_rubric())
        # Replace engagement_potential weight (should be 0.25) with 0.50
        rubric[0] = RubricScore(
            dimension="engagement_potential",
            weight=0.50,
            score=80.0,
            rationale="x" * 20,
        )
        wa = sum(r.weight * r.score for r in rubric)
        with pytest.raises(ValidationError, match="weight must be"):
            CriticOutput(
                iteration=1,
                overall_score=80.0,
                weighted_average=wa,
                rubric=rubric,
                factual_accuracy_pct=90.0,
                quality_band="green",
                trace=_trace(),
            )

    def test_rubric_weights_sum_to_one(self) -> None:
        """Valid rubric with frozen weights passes validation."""
        rubric = _make_rubric()
        wa = sum(r.weight * r.score for r in rubric)
        co = CriticOutput(
            iteration=1,
            overall_score=80.0,
            weighted_average=wa,
            rubric=rubric,
            factual_accuracy_pct=90.0,
            quality_band="green",
            trace=_trace(),
        )
        assert co.weighted_average == wa

    def test_duplicate_dimensions_rejected(self) -> None:
        """Rubric with duplicate dimensions is rejected."""
        dup = [
            RubricScore(
                dimension="engagement_potential",
                weight=0.25,
                score=80.0,
                rationale="x" * 20,
            ),
            RubricScore(
                dimension="engagement_potential",
                weight=0.25,
                score=70.0,
                rationale="y" * 20,
            ),
        ]
        rest = [
            RubricScore(
                dimension=d,  # type: ignore[arg-type]
                weight=w,
                score=50.0,
                rationale="z" * 20,
            )
            for d, w in zip(_FROZEN_DIMENSIONS[2:], _FROZEN_WEIGHTS[2:], strict=True)
        ]
        entries = dup + rest
        wa = sum(r.weight * r.score for r in entries)
        with pytest.raises(ValidationError, match="duplicate rubric dimension"):
            CriticOutput(
                iteration=1,
                overall_score=80.0,
                weighted_average=wa,
                rubric=entries,
                factual_accuracy_pct=90.0,
                quality_band="green",
                trace=_trace(),
            )

    def test_rubric_below_seven_rejected(self) -> None:
        with pytest.raises(ValidationError, match="at least 7"):
            CriticOutput(
                iteration=1,
                overall_score=80.0,
                weighted_average=80.0,
                rubric=_make_rubric()[:6],
                factual_accuracy_pct=90.0,
                quality_band="green",
                trace=_trace(),
            )

    def test_rubric_max_seven(self) -> None:
        rubric = _make_rubric()
        extra = RubricScore(
            dimension="engagement_potential",
            weight=0.1,
            score=50.0,
            rationale="x" * 20,
        )
        with pytest.raises(ValidationError, match="at most 7"):
            CriticOutput(
                iteration=1,
                overall_score=80.0,
                weighted_average=80.0,
                rubric=[*rubric, extra],
                factual_accuracy_pct=90.0,
                quality_band="green",
                trace=_trace(),
            )

    def test_weighted_average_math_validator(self) -> None:
        rubric = _make_rubric()
        expected = sum(r.weight * r.score for r in rubric)
        co = CriticOutput(
            iteration=1,
            overall_score=80.0,
            weighted_average=expected,
            rubric=rubric,
            factual_accuracy_pct=90.0,
            quality_band="green",
            trace=_trace(),
        )
        assert co.weighted_average == expected

    def test_weighted_average_mismatch_rejected(self) -> None:
        rubric = _make_rubric()
        expected = sum(r.weight * r.score for r in rubric)
        with pytest.raises(ValidationError, match="diverges from"):
            CriticOutput(
                iteration=1,
                overall_score=80.0,
                weighted_average=expected + 10.0,
                rubric=rubric,
                factual_accuracy_pct=90.0,
                quality_band="green",
                trace=_trace(),
            )

    def test_weighted_average_tolerance_at_exact_boundary(self) -> None:
        """±0.5 tolerance: exact boundary is accepted, 0.01 beyond is rejected."""
        rubric = _make_rubric()
        expected = sum(r.weight * r.score for r in rubric)
        co = CriticOutput(
            iteration=1,
            overall_score=80.0,
            weighted_average=expected + 0.5,
            rubric=rubric,
            factual_accuracy_pct=90.0,
            quality_band="green",
            trace=_trace(),
        )
        assert co.weighted_average == expected + 0.5

    def test_weighted_average_tolerance_just_beyond_rejected(self) -> None:
        rubric = _make_rubric()
        expected = sum(r.weight * r.score for r in rubric)
        with pytest.raises(ValidationError, match="diverges from"):
            CriticOutput(
                iteration=1,
                overall_score=80.0,
                weighted_average=expected + 0.51,
                rubric=rubric,
                factual_accuracy_pct=90.0,
                quality_band="green",
                trace=_trace(),
            )

    def test_weighted_average_tolerance_negative_boundary(self) -> None:
        """±0.5 tolerance: negative boundary (expected - 0.5) is accepted."""
        rubric = _make_rubric()
        expected = sum(r.weight * r.score for r in rubric)
        co = CriticOutput(
            iteration=1,
            overall_score=80.0,
            weighted_average=expected - 0.5,
            rubric=rubric,
            factual_accuracy_pct=90.0,
            quality_band="green",
            trace=_trace(),
        )
        assert co.weighted_average == expected - 0.5

    def test_weighted_average_tolerance_negative_beyond_rejected(self) -> None:
        """±0.5 tolerance: 0.01 past negative boundary (expected - 0.51) is rejected."""
        rubric = _make_rubric()
        expected = sum(r.weight * r.score for r in rubric)
        with pytest.raises(ValidationError, match="diverges"):
            CriticOutput(
                iteration=1,
                overall_score=80.0,
                weighted_average=expected - 0.51,
                rubric=rubric,
                factual_accuracy_pct=90.0,
                quality_band="green",
                trace=_trace(),
            )

    @pytest.mark.parametrize("band", ["red", "amber", "green"])
    def test_quality_band_values(self, band: str) -> None:
        rubric = _make_rubric()
        wa = sum(r.weight * r.score for r in rubric)
        co = CriticOutput(
            iteration=1,
            overall_score=80.0,
            weighted_average=wa,
            rubric=rubric,
            factual_accuracy_pct=90.0,
            quality_band=band,  # type: ignore[arg-type]
            trace=_trace(),
        )
        assert co.quality_band == band

    def test_quality_band_invalid_rejected(self) -> None:
        rubric = _make_rubric()
        wa = sum(r.weight * r.score for r in rubric)
        with pytest.raises(ValidationError, match="literal"):
            CriticOutput(
                iteration=1,
                overall_score=80.0,
                weighted_average=wa,
                rubric=rubric,
                factual_accuracy_pct=90.0,
                quality_band="blue",  # type: ignore[arg-type]
                trace=_trace(),
            )

    def test_overall_score_upper_bound(self) -> None:
        rubric = _make_rubric()
        wa = sum(r.weight * r.score for r in rubric)
        with pytest.raises(ValidationError, match="less than or equal to 100"):
            CriticOutput(
                iteration=1,
                overall_score=101.0,
                weighted_average=wa,
                rubric=rubric,
                factual_accuracy_pct=90.0,
                quality_band="green",
                trace=_trace(),
            )

    def test_overall_score_lower_bound(self) -> None:
        rubric = _make_rubric()
        wa = sum(r.weight * r.score for r in rubric)
        with pytest.raises(ValidationError, match="greater than or equal to 0"):
            CriticOutput(
                iteration=1,
                overall_score=-1.0,
                weighted_average=wa,
                rubric=rubric,
                factual_accuracy_pct=90.0,
                quality_band="green",
                trace=_trace(),
            )

    def test_factual_accuracy_pct_upper_bound(self) -> None:
        rubric = _make_rubric()
        wa = sum(r.weight * r.score for r in rubric)
        with pytest.raises(ValidationError, match="less than or equal to 100"):
            CriticOutput(
                iteration=1,
                overall_score=80.0,
                weighted_average=wa,
                rubric=rubric,
                factual_accuracy_pct=101.0,
                quality_band="green",
                trace=_trace(),
            )

    def test_factual_accuracy_pct_lower_bound(self) -> None:
        rubric = _make_rubric()
        wa = sum(r.weight * r.score for r in rubric)
        with pytest.raises(ValidationError, match="greater than or equal to 0"):
            CriticOutput(
                iteration=1,
                overall_score=80.0,
                weighted_average=wa,
                rubric=rubric,
                factual_accuracy_pct=-1.0,
                quality_band="green",
                trace=_trace(),
            )

    def test_overall_score_zero_ok(self) -> None:
        """overall_score=0.0 is accepted at the lower boundary."""
        rubric = _make_rubric()
        wa = sum(r.weight * r.score for r in rubric)
        co = CriticOutput(
            iteration=1,
            overall_score=0.0,
            weighted_average=wa,
            rubric=rubric,
            factual_accuracy_pct=90.0,
            quality_band="green",
            trace=_trace(),
        )
        assert co.overall_score == 0.0

    def test_overall_score_hundred_ok(self) -> None:
        """overall_score=100.0 is accepted at the upper boundary."""
        rubric = _make_rubric()
        wa = sum(r.weight * r.score for r in rubric)
        co = CriticOutput(
            iteration=1,
            overall_score=100.0,
            weighted_average=wa,
            rubric=rubric,
            factual_accuracy_pct=90.0,
            quality_band="green",
            trace=_trace(),
        )
        assert co.overall_score == 100.0

    def test_factual_accuracy_zero_ok(self) -> None:
        """factual_accuracy_pct=0.0 is accepted at the lower boundary."""
        rubric = _make_rubric()
        wa = sum(r.weight * r.score for r in rubric)
        co = CriticOutput(
            iteration=1,
            overall_score=80.0,
            weighted_average=wa,
            rubric=rubric,
            factual_accuracy_pct=0.0,
            quality_band="green",
            trace=_trace(),
        )
        assert co.factual_accuracy_pct == 0.0

    def test_factual_accuracy_hundred_ok(self) -> None:
        """factual_accuracy_pct=100.0 is accepted at the upper boundary."""
        rubric = _make_rubric()
        wa = sum(r.weight * r.score for r in rubric)
        co = CriticOutput(
            iteration=1,
            overall_score=80.0,
            weighted_average=wa,
            rubric=rubric,
            factual_accuracy_pct=100.0,
            quality_band="green",
            trace=_trace(),
        )
        assert co.factual_accuracy_pct == 100.0

    def test_iteration_zero_ok(self) -> None:
        """iteration=0 is accepted at the lower boundary."""
        rubric = _make_rubric()
        wa = sum(r.weight * r.score for r in rubric)
        co = CriticOutput(
            iteration=0,
            overall_score=80.0,
            weighted_average=wa,
            rubric=rubric,
            factual_accuracy_pct=90.0,
            quality_band="green",
            trace=_trace(),
        )
        assert co.iteration == 0

    def test_defaults(self) -> None:
        rubric = _make_rubric()
        wa = sum(r.weight * r.score for r in rubric)
        co = CriticOutput(
            iteration=1,
            overall_score=80.0,
            weighted_average=wa,
            rubric=rubric,
            factual_accuracy_pct=90.0,
            quality_band="green",
            trace=_trace(),
        )
        assert co.delta_vs_previous is None
        assert co.rubric_failures == []
        assert co.revise_suggestions == []
        assert co.re_invoke_researcher is False

    def test_versioned_model_defaults(self) -> None:
        rubric = _make_rubric()
        wa = sum(r.weight * r.score for r in rubric)
        co = CriticOutput(
            iteration=1,
            overall_score=80.0,
            weighted_average=wa,
            rubric=rubric,
            factual_accuracy_pct=90.0,
            quality_band="green",
            trace=_trace(),
        )
        assert co.schema_version == "1.0"
        assert co.correlation_id is not None

    def test_json_roundtrip(self) -> None:
        rubric = _make_rubric()
        wa = sum(r.weight * r.score for r in rubric)
        co = CriticOutput(
            iteration=2,
            overall_score=85.0,
            weighted_average=wa,
            delta_vs_previous=5.0,
            rubric=rubric,
            factual_accuracy_pct=95.0,
            quality_band="green",
            trace=_trace(),
        )
        json_str = co.model_dump_json()
        restored = CriticOutput.model_validate_json(json_str)
        assert restored.overall_score == co.overall_score
        assert restored.weighted_average == co.weighted_average
        assert restored.quality_band == co.quality_band
        assert restored.iteration == co.iteration
        assert restored.factual_accuracy_pct == co.factual_accuracy_pct
        assert restored.delta_vs_previous == co.delta_vs_previous
        assert len(restored.rubric) == 7
        assert restored.re_invoke_researcher is False
        assert restored.schema_version == "1.0"

    def test_delta_summary_default_none(self) -> None:
        """delta_summary defaults to None (backward-compatible)."""
        rubric = _make_rubric()
        wa = sum(r.weight * r.score for r in rubric)
        co = CriticOutput(
            iteration=1,
            overall_score=80.0,
            weighted_average=wa,
            rubric=rubric,
            factual_accuracy_pct=90.0,
            quality_band="green",
            trace=_trace(),
        )
        assert co.delta_summary is None

    def test_delta_summary_accepts_string(self) -> None:
        """delta_summary accepts a string value."""
        rubric = _make_rubric()
        wa = sum(r.weight * r.score for r in rubric)
        co = CriticOutput(
            iteration=1,
            overall_score=80.0,
            weighted_average=wa,
            rubric=rubric,
            factual_accuracy_pct=90.0,
            quality_band="green",
            trace=_trace(),
            delta_summary="Engagement improved by 5 points.",
        )
        assert co.delta_summary == "Engagement improved by 5 points."

    def test_delta_summary_rejects_non_string(self) -> None:
        """delta_summary rejects non-string values."""
        rubric = _make_rubric()
        wa = sum(r.weight * r.score for r in rubric)
        with pytest.raises(ValidationError):
            CriticOutput(
                iteration=1,
                overall_score=80.0,
                weighted_average=wa,
                rubric=rubric,
                factual_accuracy_pct=90.0,
                quality_band="green",
                trace=_trace(),
                delta_summary=42,  # type: ignore[arg-type]
            )

    def test_delta_summary_in_json_roundtrip(self) -> None:
        """delta_summary survives JSON roundtrip."""
        rubric = _make_rubric()
        wa = sum(r.weight * r.score for r in rubric)
        co = CriticOutput(
            iteration=2,
            overall_score=85.0,
            weighted_average=wa,
            delta_vs_previous=5.0,
            rubric=rubric,
            factual_accuracy_pct=95.0,
            quality_band="green",
            trace=_trace(),
            delta_summary="Significant improvement in clarity.",
        )
        json_str = co.model_dump_json()
        restored = CriticOutput.model_validate_json(json_str)
        assert restored.delta_summary == "Significant improvement in clarity."

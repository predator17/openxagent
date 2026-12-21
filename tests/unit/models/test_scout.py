"""Tests for ScoutOutput, TrendSignal, and TopicProposal.

References:
    - Doc #7 §13 (TrendSignal, ScoutOutput, TopicProposal)
"""

from __future__ import annotations

from datetime import UTC, datetime
from uuid import UUID

from pydantic import ValidationError
import pytest

from pred17ator.models.base import Citation, CostBreakdown, TraceMetadata
from pred17ator.models.scout import (
    ScoutOutput,
    TopicProposal,
    TrendSignal,
)

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _utc_now() -> datetime:
    return datetime.now(UTC)


def _trace(node: str = "scout") -> TraceMetadata:
    return TraceMetadata(
        run_id=UUID("00000000-0000-0000-0000-000000000001"),
        node_name=node,
        iteration=1,
        cost=CostBreakdown(llm_usd=0.005, total_usd=0.005),
        latency_ms=200,
    )


def _citation() -> Citation:
    return Citation(
        url="https://example.com",
        title="Example",
        accessed_at=_utc_now(),
        snippet="A test snippet",
        source_type="web",
    )


def _make_signal(**overrides: object) -> TrendSignal:
    defaults = {
        "keyword": "AI",
        "platform": "web",
        "virality_score": 0.8,
        "sentiment_score": 0.5,
        "sample_posts": ["Post 1"],
        "captured_at": _utc_now(),
    }
    defaults.update(overrides)
    return TrendSignal(**defaults)


# ---------------------------------------------------------------------------
# TrendSignal
# ---------------------------------------------------------------------------


class TestTrendSignal:
    @pytest.mark.parametrize("platform", ["x", "web", "rss"])
    def test_platform_union_three_values(self, platform: str) -> None:
        ts = _make_signal(platform=platform)
        assert ts.platform == platform

    def test_legacy_platforms_rejected(self) -> None:
        for bad in ("medium", "wechat"):
            with pytest.raises(ValidationError, match="literal"):
                _make_signal(platform=bad)

    def test_invalid_platform_rejected(self) -> None:
        with pytest.raises(ValidationError, match="literal"):
            _make_signal(platform="instagram")

    def test_virality_score_upper_bound(self) -> None:
        with pytest.raises(ValidationError, match="less than or equal to 1"):
            _make_signal(virality_score=1.5)

    def test_virality_score_lower_bound(self) -> None:
        with pytest.raises(ValidationError, match="greater than or equal to 0"):
            _make_signal(virality_score=-0.1)

    def test_sentiment_score_lower_bound(self) -> None:
        ts = _make_signal(sentiment_score=-1.0)
        assert ts.sentiment_score == -1.0

    def test_sentiment_score_upper_bound(self) -> None:
        ts = _make_signal(sentiment_score=1.0)
        assert ts.sentiment_score == 1.0

    def test_sentiment_score_below_lower_rejected(self) -> None:
        with pytest.raises(ValidationError, match="greater than or equal to"):
            _make_signal(sentiment_score=-1.1)

    def test_sentiment_score_above_upper_rejected(self) -> None:
        with pytest.raises(ValidationError, match="less than or equal to"):
            _make_signal(sentiment_score=1.1)

    def test_sample_posts_max_length(self) -> None:
        with pytest.raises(ValidationError, match="at most 10"):
            _make_signal(sample_posts=[f"Post {i}" for i in range(11)])

    def test_sample_posts_at_max_ok(self) -> None:
        ts = _make_signal(sample_posts=[f"Post {i}" for i in range(10)])
        assert len(ts.sample_posts) == 10

    def test_captured_at_naive_rejected(self) -> None:
        with pytest.raises(ValidationError, match="timezone"):
            _make_signal(
                captured_at=datetime(2026, 1, 1, 12, 0, 0),  # noqa: DTZ001
            )

    def test_extra_rejected(self) -> None:
        with pytest.raises(ValidationError, match="Extra inputs"):
            _make_signal(extra=True)

    def test_keyword_empty_rejected(self) -> None:
        with pytest.raises(ValidationError, match="at least 1"):
            _make_signal(keyword="")

    def test_virality_score_zero_ok(self) -> None:
        ts = _make_signal(virality_score=0.0)
        assert ts.virality_score == 0.0

    def test_virality_score_one_ok(self) -> None:
        ts = _make_signal(virality_score=1.0)
        assert ts.virality_score == 1.0

    def test_sample_posts_empty_ok(self) -> None:
        ts = _make_signal(sample_posts=[])
        assert ts.sample_posts == []

    def test_keyword_whitespace_strip(self) -> None:
        ts = _make_signal(keyword="  AI  ")
        assert ts.keyword == "AI"


# ---------------------------------------------------------------------------
# ScoutOutput
# ---------------------------------------------------------------------------


class TestScoutOutput:
    def test_signals_empty_allowed(self) -> None:
        # Audit F-47: min_length=0 — zero signals is an honest degraded
        # result (tool/LLM outage), not a validation error.
        so = ScoutOutput(
            signals=[],
            trace=_trace(),
        )
        assert so.signals == []

    def test_construction(self) -> None:
        so = ScoutOutput(
            signals=[_make_signal()],
            trace=_trace(),
        )
        assert len(so.signals) == 1
        assert so.sanitized is True

    def test_scout_output_multiple_signals(self) -> None:
        so = ScoutOutput(
            signals=[
                _make_signal(keyword="AI"),
                _make_signal(keyword="Blockchain"),
            ],
            trace=_trace(),
        )
        assert len(so.signals) == 2

    def test_sanitized_default_true(self) -> None:
        so = ScoutOutput(
            signals=[_make_signal()],
            trace=_trace(),
        )
        assert so.sanitized is True

    def test_sanitized_false_ok(self) -> None:
        so = ScoutOutput(
            signals=[_make_signal()],
            trace=_trace(),
            sanitized=False,
        )
        assert so.sanitized is False

    def test_extra_rejected(self) -> None:
        with pytest.raises(ValidationError, match="Extra inputs"):
            ScoutOutput(
                signals=[_make_signal()],
                trace=_trace(),
                extra=True,  # type: ignore[call-arg]
            )

    def test_json_roundtrip(self) -> None:
        so = ScoutOutput(
            signals=[
                TrendSignal(
                    keyword="AI",
                    platform="web",
                    virality_score=0.8,
                    sentiment_score=0.5,
                    sample_posts=["Post 1"],
                    captured_at=datetime(2026, 3, 1, 12, 0, 0, tzinfo=UTC),
                ),
            ],
            trace=_trace(),
        )
        json_str = so.model_dump_json()
        restored = ScoutOutput.model_validate_json(json_str)
        assert restored.signals[0].keyword == "AI"
        assert restored.signals[0].platform == "web"
        assert restored.sanitized is True
        assert restored.schema_version == "1.0"


# ---------------------------------------------------------------------------
# TopicProposal
# ---------------------------------------------------------------------------


class TestTopicProposal:
    def test_citations_min_length_1(self) -> None:
        with pytest.raises(ValidationError, match="at least 1"):
            TopicProposal(
                title="AI Trends",
                angle="Technical deep dive",
                target_platform="x",
                rationale="High engagement potential",
                virality_score=0.7,
                mood_alignment=0.5,
                projected_engagement=1000.0,
                citations=[],
                trace=_trace("topic"),
            )

    def test_virality_score_upper_bound(self) -> None:
        with pytest.raises(ValidationError, match="less than or equal to 1"):
            TopicProposal(
                title="Test",
                angle="Angle",
                target_platform="x",
                rationale="Rationale",
                virality_score=1.5,
                mood_alignment=0.5,
                projected_engagement=100.0,
                citations=[_citation()],
                trace=_trace("topic"),
            )

    def test_virality_score_lower_bound(self) -> None:
        with pytest.raises(ValidationError, match="greater than or equal to 0"):
            TopicProposal(
                title="Test",
                angle="Angle",
                target_platform="x",
                rationale="Rationale",
                virality_score=-0.1,
                mood_alignment=0.5,
                projected_engagement=100.0,
                citations=[_citation()],
                trace=_trace("topic"),
            )

    def test_mood_alignment_lower_bound(self) -> None:
        tp = TopicProposal(
            title="Test",
            angle="Angle",
            target_platform="x",
            rationale="Rationale",
            virality_score=0.5,
            mood_alignment=-1.0,
            projected_engagement=100.0,
            citations=[_citation()],
            trace=_trace("topic"),
        )
        assert tp.mood_alignment == -1.0

    def test_mood_alignment_upper_bound(self) -> None:
        tp = TopicProposal(
            title="Test",
            angle="Angle",
            target_platform="x",
            rationale="Rationale",
            virality_score=0.5,
            mood_alignment=1.0,
            projected_engagement=100.0,
            citations=[_citation()],
            trace=_trace("topic"),
        )
        assert tp.mood_alignment == 1.0

    def test_mood_alignment_below_lower_rejected(self) -> None:
        with pytest.raises(ValidationError, match="greater than or equal to"):
            TopicProposal(
                title="Test",
                angle="Angle",
                target_platform="x",
                rationale="Rationale",
                virality_score=0.5,
                mood_alignment=-1.1,
                projected_engagement=100.0,
                citations=[_citation()],
                trace=_trace("topic"),
            )

    def test_projected_engagement_non_negative(self) -> None:
        with pytest.raises(ValidationError, match="greater than or equal to 0"):
            TopicProposal(
                title="Test",
                angle="Angle",
                target_platform="x",
                rationale="Rationale",
                virality_score=0.5,
                mood_alignment=0.0,
                projected_engagement=-10.0,
                citations=[_citation()],
                trace=_trace("topic"),
            )

    def test_projected_engagement_zero_ok(self) -> None:
        tp = TopicProposal(
            title="Test",
            angle="Angle",
            target_platform="x",
            rationale="Rationale",
            virality_score=0.5,
            mood_alignment=0.0,
            projected_engagement=0.0,
            citations=[_citation()],
            trace=_trace("topic"),
        )
        assert tp.projected_engagement == 0.0

    def test_target_platform_invalid_rejected(self) -> None:
        with pytest.raises(ValidationError, match="literal"):
            TopicProposal(
                title="Test",
                angle="Angle",
                target_platform="instagram",
                rationale="Rationale",
                virality_score=0.5,
                mood_alignment=0.0,
                projected_engagement=100.0,
                citations=[_citation()],
                trace=_trace("topic"),
            )

    def test_construction(self) -> None:
        tp = TopicProposal(
            title="AI Trends 2026",
            angle="Deep analysis",
            target_platform="x",
            rationale="Timely topic",
            virality_score=0.8,
            mood_alignment=0.6,
            projected_engagement=5000.0,
            citations=[_citation()],
            trace=_trace("topic"),
        )
        assert tp.title == "AI Trends 2026"
        assert tp.target_platform == "x"

    def test_title_empty_rejected(self) -> None:
        with pytest.raises(ValidationError, match="at least 1"):
            TopicProposal(
                title="",
                angle="Angle",
                target_platform="x",
                rationale="Reason",
                virality_score=0.5,
                mood_alignment=0.0,
                projected_engagement=100.0,
                citations=[_citation()],
                trace=_trace("topic"),
            )

    def test_angle_empty_rejected(self) -> None:
        with pytest.raises(ValidationError, match="at least 1"):
            TopicProposal(
                title="Test",
                angle="",
                target_platform="x",
                rationale="Reason",
                virality_score=0.5,
                mood_alignment=0.0,
                projected_engagement=100.0,
                citations=[_citation()],
                trace=_trace("topic"),
            )

    def test_rationale_empty_rejected(self) -> None:
        with pytest.raises(ValidationError, match="at least 1"):
            TopicProposal(
                title="Test",
                angle="Angle",
                target_platform="x",
                rationale="",
                virality_score=0.5,
                mood_alignment=0.0,
                projected_engagement=100.0,
                citations=[_citation()],
                trace=_trace("topic"),
            )

    def test_versioned_model_defaults(self) -> None:
        tp = TopicProposal(
            title="Test",
            angle="Angle",
            target_platform="x",
            rationale="Reason",
            virality_score=0.5,
            mood_alignment=0.0,
            projected_engagement=100.0,
            citations=[_citation()],
            trace=_trace("topic"),
        )
        assert tp.schema_version == "1.0"
        assert tp.correlation_id is not None

    def test_json_roundtrip(self) -> None:
        tp = TopicProposal(
            title="Test",
            angle="Angle",
            target_platform="x",
            rationale="Reason",
            virality_score=0.5,
            mood_alignment=0.0,
            projected_engagement=100.0,
            citations=[_citation()],
            trace=_trace("topic"),
        )
        json_str = tp.model_dump_json()
        restored = TopicProposal.model_validate_json(json_str)
        assert restored.title == tp.title
        assert restored.target_platform == tp.target_platform
        assert restored.virality_score == tp.virality_score
        assert len(restored.citations) == 1
        assert restored.schema_version == "1.0"

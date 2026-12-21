"""Tests for EngagementMetrics and AnalyticsReport.

References:
    - Doc #7 §16 (EngagementMetrics, AnalyticsReport)
"""

from __future__ import annotations

from datetime import UTC, datetime
from uuid import UUID

from pydantic import ValidationError
import pytest

from pred17ator.models.analyst import (
    AnalyticsReport,
    EngagementMetrics,
)
from pred17ator.models.base import CostBreakdown, TraceMetadata
from pred17ator.models.publisher import PublishReceipt

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _utc_now() -> datetime:
    return datetime.now(UTC)


def _trace() -> TraceMetadata:
    return TraceMetadata(
        run_id=UUID("00000000-0000-0000-0000-000000000001"),
        node_name="analyst",
        iteration=1,
        cost=CostBreakdown(llm_usd=0.01, total_usd=0.01),
        latency_ms=300,
    )


def _make_metrics(**overrides: object) -> EngagementMetrics:
    defaults = {
        "platform": "x",
        "impressions": 1000,
        "likes": 50,
        "comments": 10,
        "shares": 5,
        "captured_at": _utc_now(),
    }
    defaults.update(overrides)
    return EngagementMetrics(**defaults)


def _make_receipt() -> PublishReceipt:
    return PublishReceipt(
        platform="x",
        external_id="ext-1",
        status="published",
        cost_usd=0.01,
        latency_ms=100,
        idempotency_key="key-1",
        trace=TraceMetadata(
            run_id=UUID("00000000-0000-0000-0000-000000000002"),
            node_name="publisher",
            iteration=1,
            cost=CostBreakdown(llm_usd=0.01, total_usd=0.01),
            latency_ms=200,
        ),
    )


# ---------------------------------------------------------------------------
# EngagementMetrics
# ---------------------------------------------------------------------------


class TestEngagementMetrics:
    def test_construction(self) -> None:
        m = _make_metrics()
        assert m.platform == "x"
        assert m.impressions == 1000

    def test_impressions_non_negative(self) -> None:
        with pytest.raises(ValidationError, match="greater than or equal to 0"):
            _make_metrics(impressions=-1)

    def test_likes_non_negative(self) -> None:
        with pytest.raises(ValidationError, match="greater than or equal to 0"):
            _make_metrics(likes=-1)

    def test_comments_non_negative(self) -> None:
        with pytest.raises(ValidationError, match="greater than or equal to 0"):
            _make_metrics(comments=-1)

    def test_shares_non_negative(self) -> None:
        with pytest.raises(ValidationError, match="greater than or equal to 0"):
            _make_metrics(shares=-1)

    def test_saves_optional(self) -> None:
        m = _make_metrics()
        assert m.saves is None

    def test_saves_non_negative(self) -> None:
        with pytest.raises(ValidationError, match="greater than or equal to 0"):
            _make_metrics(saves=-1)

    def test_watch_time_optional(self) -> None:
        m = _make_metrics()
        assert m.watch_time_s is None

    def test_watch_time_non_negative(self) -> None:
        with pytest.raises(ValidationError, match="greater than or equal to 0"):
            _make_metrics(watch_time_s=-1.0)

    def test_platform_invalid_rejected(self) -> None:
        with pytest.raises(ValidationError, match="literal"):
            _make_metrics(platform="instagram")

    def test_captured_at_naive_rejected(self) -> None:
        with pytest.raises(ValidationError, match="timezone"):
            _make_metrics(
                captured_at=datetime(2026, 1, 1, 12, 0, 0),  # noqa: DTZ001
            )

    def test_legacy_platforms_rejected(self) -> None:
        for bad in ("medium", "wechat"):
            with pytest.raises(ValidationError, match="literal"):
                _make_metrics(platform=bad)

    def test_platform_x_ok(self) -> None:
        m = _make_metrics(platform="x")
        assert m.platform == "x"

    def test_extra_rejected(self) -> None:
        with pytest.raises(ValidationError, match="Extra inputs"):
            _make_metrics(extra=True)

    def test_json_roundtrip(self) -> None:
        m = _make_metrics()
        json_str = m.model_dump_json()
        restored = EngagementMetrics.model_validate_json(json_str)
        assert restored.impressions == m.impressions
        assert restored.likes == m.likes
        assert restored.platform == m.platform


# ---------------------------------------------------------------------------
# AnalyticsReport
# ---------------------------------------------------------------------------


class TestAnalyticsReport:
    def test_construction(self) -> None:
        ar = AnalyticsReport(
            content_id="content-123",
            publish_receipts=[_make_receipt()],
            metrics=[_make_metrics()],
            delta_vs_baseline={"likes": 10.5},
            trace=_trace(),
        )
        assert ar.content_id == "content-123"

    def test_delta_vs_baseline_dict(self) -> None:
        ar = AnalyticsReport(
            content_id="content-123",
            publish_receipts=[_make_receipt()],
            metrics=[_make_metrics()],
            delta_vs_baseline={"impressions": 500.0, "likes": 25.0},
            trace=_trace(),
        )
        assert ar.delta_vs_baseline["likes"] == 25.0

    def test_learnings_default_empty(self) -> None:
        ar = AnalyticsReport(
            content_id="c-1",
            publish_receipts=[_make_receipt()],
            metrics=[_make_metrics()],
            delta_vs_baseline={},
            trace=_trace(),
        )
        assert ar.learnings == []

    def test_feedback_for_critic_calibration_default_false(self) -> None:
        ar = AnalyticsReport(
            content_id="c-1",
            publish_receipts=[_make_receipt()],
            metrics=[_make_metrics()],
            delta_vs_baseline={},
            trace=_trace(),
        )
        assert ar.feedback_for_critic_calibration is False

    def test_versioned_model_defaults(self) -> None:
        ar = AnalyticsReport(
            content_id="c-1",
            publish_receipts=[_make_receipt()],
            metrics=[_make_metrics()],
            delta_vs_baseline={},
            trace=_trace(),
        )
        assert ar.schema_version == "1.0"
        assert ar.correlation_id is not None

    def test_metrics_empty_list_ok(self) -> None:
        ar = AnalyticsReport(
            content_id="c-1",
            publish_receipts=[_make_receipt()],
            metrics=[],
            delta_vs_baseline={},
            trace=_trace(),
        )
        assert ar.metrics == []

    def test_publish_receipts_empty_list_ok(self) -> None:
        ar = AnalyticsReport(
            content_id="c-1",
            publish_receipts=[],
            metrics=[_make_metrics()],
            delta_vs_baseline={},
            trace=_trace(),
        )
        assert ar.publish_receipts == []

    def test_extra_rejected(self) -> None:
        with pytest.raises(ValidationError, match="Extra inputs"):
            AnalyticsReport(
                content_id="c-1",
                publish_receipts=[_make_receipt()],
                metrics=[_make_metrics()],
                delta_vs_baseline={},
                trace=_trace(),
                extra=True,  # type: ignore[call-arg]
            )

    def test_json_roundtrip(self) -> None:
        m = _make_metrics()
        ar = AnalyticsReport(
            content_id="content-456",
            publish_receipts=[_make_receipt()],
            metrics=[m],
            delta_vs_baseline={"shares": 5.0},
            learnings=["Lesson 1"],
            feedback_for_critic_calibration=True,
            trace=_trace(),
        )
        json_str = ar.model_dump_json()
        restored = AnalyticsReport.model_validate_json(json_str)
        assert restored.content_id == "content-456"
        assert restored.learnings == ["Lesson 1"]
        assert restored.delta_vs_baseline == {"shares": 5.0}
        assert restored.feedback_for_critic_calibration is True
        assert len(restored.publish_receipts) == 1
        assert restored.publish_receipts[0].status == "published"
        assert restored.schema_version == "1.0"
        assert restored.metrics[0].impressions == m.impressions

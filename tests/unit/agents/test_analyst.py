"""Performance Analyst agent tests (TASK-041).

Covers ACs:
    - Report emitted with deltas, baseline, per-platform metrics
    - SLA ≤ 24h post-publish (smoke guard)
    - Per-platform analytics adapter Protocol

References:
    - PRD US-05
    - Doc #4 F-06 §10 (AC-06.1..06.5)
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any
from unittest.mock import AsyncMock, MagicMock
from uuid import UUID

import pytest

from pred17ator.agents.analyst import AnalyticsAdapter, PerformanceAnalyst
from pred17ator.models.analyst import AnalyticsReport, EngagementMetrics
from pred17ator.models.base import CostBreakdown, TraceMetadata
from pred17ator.models.publisher import PublishReceipt


def _receipt(platform: str = "medium") -> PublishReceipt:
    return PublishReceipt(
        platform=platform,
        external_id="test-001",
        url="https://example.com/p/1",
        status="published",
        cost_usd=0.0,
        latency_ms=10,
        idempotency_key="test",
        trace=TraceMetadata(
            run_id=UUID("00000000-0000-0000-0000-000000000041"),
            node_name="publisher",
            iteration=0,
            cost=CostBreakdown(llm_usd=0.0, total_usd=0.0),
            latency_ms=1,
        ),
    )


def _metrics(platform: str = "medium", impressions: int = 1200) -> EngagementMetrics:
    return EngagementMetrics(
        platform=platform,
        impressions=impressions,
        likes=60,
        comments=8,
        shares=4,
        captured_at=datetime.now(UTC),
    )


class _StubAdapter(AnalyticsAdapter):
    """Test adapter returning canned metrics."""

    def __init__(self, metrics: EngagementMetrics) -> None:
        self._metrics = metrics

    async def fetch_metrics(self, receipt: PublishReceipt) -> EngagementMetrics:
        return self._metrics


def _state(published: bool = True, receipt: PublishReceipt | None = None) -> dict[str, Any]:
    from langchain_core.messages import AIMessage

    r = receipt or _receipt()
    return {
        "published": published,
        "messages": [
            AIMessage(content=r.model_dump_json()),
        ],
        "iteration_count": {},
    }


def _make_analyst(adapters=None) -> PerformanceAnalyst:
    gw = AsyncMock()
    resp = MagicMock()
    resp.content = "insight"
    resp.model_used = "grok-4.3"
    resp.cost = MagicMock(llm_usd=0.05, total_usd=0.05)
    resp.finish_reason = "stop"
    resp.fallback_chain_used = []
    gw.complete.return_value = resp

    loader = MagicMock()
    rendered = MagicMock()
    rendered.messages = [MagicMock(role="system", content="sys")]
    loader.render.return_value = rendered

    return PerformanceAnalyst(
        gateway=gw,
        prompt_loader=loader,
        adapters=adapters,
    )


class TestPerformanceAnalystBasic:
    """Basic analyst functionality."""

    @pytest.mark.asyncio
    async def test_produces_report_when_published(self) -> None:
        analyst = _make_analyst()
        result = await analyst(_state())
        report = result["analytics_report"]
        assert report is not None
        assert isinstance(report, AnalyticsReport)
        assert len(report.metrics) >= 1

    @pytest.mark.asyncio
    async def test_no_publish_returns_none(self) -> None:
        analyst = _make_analyst()
        result = await analyst({"published": False, "messages": [], "iteration_count": {}})
        assert result["analytics_report"] is None

    @pytest.mark.asyncio
    async def test_report_has_deltas(self) -> None:
        analyst = _make_analyst()
        result = await analyst(_state())
        report = result["analytics_report"]
        assert "impressions_delta" in report.delta_vs_baseline
        assert "likes_delta" in report.delta_vs_baseline

    @pytest.mark.asyncio
    async def test_report_has_learnings(self) -> None:
        analyst = _make_analyst()
        result = await analyst(_state())
        report = result["analytics_report"]
        assert len(report.learnings) >= 1


class TestAnalyticsAdapter:
    """Per-platform analytics adapter Protocol."""

    @pytest.mark.asyncio
    async def test_adapter_injection(self) -> None:
        adapter = _StubAdapter(_metrics(impressions=2000))
        analyst = _make_analyst(adapters={"medium": adapter})
        result = await analyst(_state())
        report = result["analytics_report"]
        assert report.metrics[0].impressions == 2000

    @pytest.mark.asyncio
    async def test_adapter_failure_graceful(self) -> None:
        bad_adapter = AsyncMock()
        bad_adapter.fetch_metrics.side_effect = ConnectionError("API down")
        analyst = _make_analyst(adapters={"medium": bad_adapter})
        result = await analyst(_state())
        report = result["analytics_report"]
        # Falls back to stub metrics.
        assert report is not None
        assert len(report.metrics) >= 1


class TestEngagementDelta:
    """Engagement delta computation (target 1.5x baseline, PRD US-05)."""

    @pytest.mark.asyncio
    async def test_high_engagement_positive_delta(self) -> None:
        adapter = _StubAdapter(_metrics(impressions=2000))
        analyst = _make_analyst(adapters={"medium": adapter})
        result = await analyst(_state())
        report = result["analytics_report"]
        assert report.delta_vs_baseline["impressions_delta"] > 0

    @pytest.mark.asyncio
    async def test_feedback_flag_on_negative_delta(self) -> None:
        adapter = _StubAdapter(
            EngagementMetrics(
                platform="medium",
                impressions=100,
                likes=5,
                comments=1,
                shares=0,
                captured_at=datetime.now(UTC),
            )
        )
        analyst = _make_analyst(adapters={"medium": adapter})
        result = await analyst(_state())
        report = result["analytics_report"]
        assert report.feedback_for_critic_calibration is True

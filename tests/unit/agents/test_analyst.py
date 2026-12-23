"""Performance Analyst agent tests -- honest X analytics (Audit C-12).

Verifies:
- Zero fabricated receipts (`analyst-stub` eliminated).
- Zero fabricated metrics (`1000/50/10/5` eliminated) and zero fabricated `$0.05` cost.
- Real X `AnalyticsAdapter` metrics produce honest `engagement_rate` and totals.
- Unconfigured/failing adapters return honest empty metrics + unavailable notice.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import TYPE_CHECKING
from unittest.mock import AsyncMock, MagicMock
from uuid import UUID

from langchain_core.messages import AIMessage, BaseMessage
import pytest

from pred17ator.agents.analyst import AnalyticsAdapter, PerformanceAnalyst
from pred17ator.models.analyst import AnalyticsReport, EngagementMetrics
from pred17ator.models.base import CostBreakdown, TraceMetadata
from pred17ator.models.publisher import PublisherOutput, PublishReceipt

if TYPE_CHECKING:
    from pred17ator.graph.state import GraphState


def _receipt() -> PublishReceipt:
    return PublishReceipt(
        platform="x",
        external_id="x-tweet-001",
        url="https://x.com/i/web/status/x-tweet-001",
        status="published",
        cost_usd=0.0,
        latency_ms=42,
        idempotency_key="camp-1:publisher.x:1",
        trace=TraceMetadata(
            run_id=UUID("00000000-0000-0000-0000-000000000041"),
            node_name="publisher",
            iteration=0,
            cost=CostBreakdown(llm_usd=0.0, total_usd=0.0),
            latency_ms=42,
        ),
    )


def _metrics(impressions: int = 2000, likes: int = 120) -> EngagementMetrics:
    return EngagementMetrics(
        platform="x",
        impressions=impressions,
        likes=likes,
        comments=15,
        shares=25,
        captured_at=datetime.now(UTC),
    )


class _LiveXAdapter(AnalyticsAdapter):
    def __init__(self, metrics: EngagementMetrics) -> None:
        self._metrics = metrics

    async def fetch_metrics(self, receipt: PublishReceipt) -> EngagementMetrics:
        return self._metrics


def _state(*, published: bool = True, include_receipt: bool = True) -> GraphState:
    msgs: list[BaseMessage] = []
    if include_receipt:
        po = PublisherOutput(receipts=[_receipt()], all_succeeded=True)
        msgs.append(AIMessage(content=po.model_dump_json()))
    return {
        "published": published,
        "messages": msgs,
        "iteration_count": {},
    }


def _make_analyst(adapters: dict[str, AnalyticsAdapter] | None = None) -> PerformanceAnalyst:
    gw = AsyncMock()
    loader = MagicMock()
    return PerformanceAnalyst(gateway=gw, prompt_loader=loader, adapters=adapters)


class TestPerformanceAnalystHonestyC12:
    @pytest.mark.asyncio
    async def test_no_adapter_returns_honest_empty_metrics_and_zero_cost(self) -> None:
        """Audit C-12: no live adapter -> metrics=[], cost=$0.00, honest note (no fake 1000/50)."""
        analyst = _make_analyst()
        result = await analyst(_state())
        report = result["analytics_report"]
        assert isinstance(report, AnalyticsReport)
        assert report.metrics == []
        assert report.delta_vs_baseline == {}
        assert report.trace.cost.total_usd == 0.0
        assert "unavailable" in report.learnings[0].lower()

    @pytest.mark.asyncio
    async def test_no_publish_or_no_receipt_returns_none_never_fabricates_stub(self) -> None:
        """Audit C-12: never invents a fake analyst-stub receipt."""
        analyst = _make_analyst()
        r1 = await analyst(_state(published=False))
        assert r1["analytics_report"] is None
        r2 = await analyst(_state(published=True, include_receipt=False))
        assert r2["analytics_report"] is None

    @pytest.mark.asyncio
    async def test_live_x_adapter_reports_real_metrics(self) -> None:
        adapter = _LiveXAdapter(_metrics(impressions=2000, likes=120))
        analyst = _make_analyst(adapters={"x": adapter})
        result = await analyst(_state())
        report = result["analytics_report"]
        assert isinstance(report, AnalyticsReport)
        assert len(report.metrics) == 1
        assert report.metrics[0].impressions == 2000
        assert report.delta_vs_baseline["impressions"] == 2000.0
        assert report.delta_vs_baseline["engagement_rate"] == pytest.approx(
            (120 + 15 + 25) / 2000, abs=1e-4
        )
        assert report.trace.cost.total_usd == 0.0

    @pytest.mark.asyncio
    async def test_adapter_failure_degrades_honestly_without_fake_numbers(self) -> None:
        bad_adapter = AsyncMock()
        bad_adapter.fetch_metrics.side_effect = ConnectionError("X API down")
        analyst = _make_analyst(adapters={"x": bad_adapter})
        result = await analyst(_state())
        report = result["analytics_report"]
        assert isinstance(report, AnalyticsReport)
        assert report.metrics == []
        assert report.delta_vs_baseline == {}

    @pytest.mark.asyncio
    async def test_analyst_triggers_memory_writeback_when_receipts_and_store_present(self) -> None:
        """Verify PerformanceAnalyst invokes closed-loop memory writeback on live receipts."""
        memory_store = MagicMock()
        analyst = PerformanceAnalyst(
            gateway=MagicMock(),
            prompt_loader=MagicMock(),
            memory_store=memory_store,
            adapters={"x": _LiveXAdapter(_metrics(impressions=2000, likes=120))},
        )
        out = await analyst(_state(published=True, include_receipt=True))
        report = out["analytics_report"]
        assert report is not None
        assert len(report.metrics) == 1
        assert report.metrics[0].impressions == 2000
        assert memory_store.upsert.call_count == 1
        upsert_arg = memory_store.upsert.call_args.args[0]
        assert upsert_arg.field == "performance_metrics"
        assert upsert_arg.pii_redacted is True

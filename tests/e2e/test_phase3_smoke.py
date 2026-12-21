"""Phase-3 E2E smoke tests (X-only closed-loop analytics + memory writeback)."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import TYPE_CHECKING
from unittest.mock import AsyncMock, MagicMock
from uuid import UUID, uuid4

from langchain_core.messages import AIMessage
import pytest

from pred17ator.agents.analyst import AnalyticsAdapter, PerformanceAnalyst
from pred17ator.memory.writeback import writeback_to_memory
from pred17ator.models.analyst import AnalyticsReport, EngagementMetrics
from pred17ator.models.base import CostBreakdown, TraceMetadata
from pred17ator.models.publisher import PublisherOutput, PublishReceipt

if TYPE_CHECKING:
    from pred17ator.graph.state import GraphState

pytestmark = pytest.mark.e2e


class _FakeXAnalyticsAdapter(AnalyticsAdapter):
    """Deterministic X analytics adapter for offline E2E smoke tests."""

    async def fetch_metrics(self, receipt: PublishReceipt) -> EngagementMetrics:
        _ = receipt
        return EngagementMetrics(
            platform="x",
            impressions=1450,
            likes=82,
            comments=11,
            shares=14,
            captured_at=datetime.now(UTC),
        )


class TestPhase3ClosedLoop:
    """Phase-3 closed-loop smoke tests (X-only)."""

    @pytest.mark.asyncio
    async def test_analytics_report_produced(self) -> None:
        """US-05: analytics report is produced after X publish with live adapter."""
        gw = AsyncMock()
        resp = MagicMock()
        resp.content = "insight"
        resp.model_used = "google/gemini-4-neon"
        resp.cost = MagicMock(llm_usd=0.0, total_usd=0.0)
        resp.finish_reason = "stop"
        resp.fallback_chain_used = []
        gw.complete.return_value = resp

        loader = MagicMock()
        rendered = MagicMock()
        rendered.messages = [MagicMock(role="system", content="sys")]
        loader.render.return_value = rendered

        analyst = PerformanceAnalyst(
            gateway=gw,
            prompt_loader=loader,
            adapters={"x": _FakeXAnalyticsAdapter()},
        )
        receipt = PublishReceipt(
            platform="x",
            external_id="e2e-x-048",
            status="published",
            cost_usd=0.0,
            latency_ms=1,
            idempotency_key="test",
            trace=TraceMetadata(
                run_id=uuid4(),
                node_name="publisher",
                iteration=0,
                cost=CostBreakdown(llm_usd=0.0, total_usd=0.0),
                latency_ms=1,
            ),
        )
        pub_out = PublisherOutput(receipts=[receipt], all_succeeded=True)
        state: GraphState = {
            "published": True,
            "messages": [AIMessage(content=pub_out.model_dump_json())],
            "iteration_count": {},
        }
        result = await analyst(state)
        report = result.get("analytics_report")
        assert report is not None
        assert len(report.metrics) == 1
        assert report.metrics[0].platform == "x"

    @pytest.mark.asyncio
    async def test_memory_writeback_persists(self) -> None:
        """Closed-loop: X analytics deltas are written to Memory."""
        trace = TraceMetadata(
            run_id=UUID("00000000-0000-0000-0000-000000000048"),
            node_name="analyst",
            iteration=0,
            cost=CostBreakdown(llm_usd=0.0, total_usd=0.0),
            latency_ms=1,
        )
        report = AnalyticsReport(
            content_id="e2e-048-wb",
            publish_receipts=[
                PublishReceipt(
                    platform="x",
                    external_id="e2e-048-wb",
                    status="published",
                    cost_usd=0.0,
                    latency_ms=1,
                    idempotency_key="test",
                    trace=trace,
                )
            ],
            metrics=[
                EngagementMetrics(
                    platform="x",
                    impressions=1000,
                    likes=50,
                    comments=5,
                    shares=2,
                    captured_at=datetime.now(UTC),
                )
            ],
            delta_vs_baseline={"impressions_delta": 0.25},
            learnings=["positive X engagement"],
            trace=trace,
        )
        store = MagicMock()
        store.upsert = MagicMock()
        event = await writeback_to_memory(report, store)
        assert store.upsert.called
        assert event.content_id == "e2e-048-wb"

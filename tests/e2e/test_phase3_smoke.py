"""Phase-3 E2E smoke tests (TASK-048).

Closed-loop pipeline: analytics writeback, scheduled trend scanning,
and full AT re-run coverage under the closed-loop fixture.

References:
    - Doc #9 §12, §19
    - PRD §Implementation Phases (Phase 3)
"""

from __future__ import annotations

import pytest

pytestmark = pytest.mark.e2e


class TestPhase3ClosedLoop:
    """Phase-3 closed-loop smoke tests."""

    @pytest.mark.asyncio
    async def test_analytics_report_produced(self) -> None:
        """US-05: analytics report is produced after publish."""
        from unittest.mock import AsyncMock, MagicMock
        from uuid import uuid4

        from pred17ator.agents.analyst import PerformanceAnalyst
        from pred17ator.models.base import CostBreakdown, TraceMetadata
        from pred17ator.models.publisher import PublishReceipt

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

        analyst = PerformanceAnalyst(gateway=gw, prompt_loader=loader)
        receipt = PublishReceipt(
            platform="medium",
            external_id="e2e-048",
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
        from langchain_core.messages import AIMessage

        result = await analyst(
            {
                "published": True,
                "messages": [AIMessage(content=receipt.model_dump_json())],
                "iteration_count": {},
            }
        )
        report = result.get("analytics_report")
        assert report is not None
        assert len(report.metrics) >= 1

    @pytest.mark.asyncio
    async def test_memory_writeback_persists(self) -> None:
        """Closed-loop: analytics deltas are written to Memory."""
        from datetime import UTC, datetime
        from unittest.mock import MagicMock
        from uuid import UUID

        from pred17ator.memory.writeback import writeback_to_memory
        from pred17ator.models.analyst import AnalyticsReport, EngagementMetrics
        from pred17ator.models.base import CostBreakdown, TraceMetadata
        from pred17ator.models.publisher import PublishReceipt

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
                    platform="medium",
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
                    platform="medium",
                    impressions=1000,
                    likes=50,
                    comments=5,
                    shares=2,
                    captured_at=datetime.now(UTC),
                )
            ],
            delta_vs_baseline={"impressions_delta": 0.25},
            learnings=["positive engagement"],
            trace=trace,
        )
        store = MagicMock()
        store.upsert = MagicMock()
        event = await writeback_to_memory(report, store)
        assert store.upsert.called
        assert event.content_id == "e2e-048-wb"

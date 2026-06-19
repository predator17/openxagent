"""Closed-loop memory writeback tests (TASK-042).

Covers ACs:
    - PerformanceReport deltas persisted to Memory
    - Subsequent runs can query prior performance
    - Typed MemoryFeedbackEvent
    - PII-redacted before write (BR-06)

References:
    - HLD §8
    - PRD §Memory Layer
    - BR-06
"""

from __future__ import annotations

from datetime import UTC, datetime
from unittest.mock import MagicMock
from uuid import UUID

import pytest

from pred17ator.memory.writeback import (
    MemoryFeedbackEvent,
    extract_feedback_event,
    writeback_to_memory,
)
from pred17ator.models.analyst import AnalyticsReport, EngagementMetrics
from pred17ator.models.base import CostBreakdown, TraceMetadata
from pred17ator.models.publisher import PublishReceipt


def _trace() -> TraceMetadata:
    return TraceMetadata(
        run_id=UUID("00000000-0000-0000-0000-000000000042"),
        node_name="analyst",
        iteration=0,
        cost=CostBreakdown(llm_usd=0.05, total_usd=0.05),
        latency_ms=1,
    )


def _report(delta: float = 0.5) -> AnalyticsReport:
    receipt = PublishReceipt(
        platform="medium",
        external_id="test-042",
        status="published",
        cost_usd=0.0,
        latency_ms=1,
        idempotency_key="test",
        trace=_trace(),
    )
    metrics = EngagementMetrics(
        platform="medium",
        impressions=1200,
        likes=60,
        comments=8,
        shares=4,
        captured_at=datetime.now(UTC),
    )
    return AnalyticsReport(
        content_id="test-042",
        publish_receipts=[receipt],
        metrics=[metrics],
        delta_vs_baseline={"impressions_delta": delta, "likes_delta": delta},
        learnings=["Good engagement"],
        feedback_for_critic_calibration=delta < 0,
        trace=_trace(),
    )


class TestMemoryFeedbackEvent:
    """Typed MemoryFeedbackEvent (refactor AC)."""

    def test_extract_from_report(self) -> None:
        event = extract_feedback_event(_report(0.5))
        assert isinstance(event, MemoryFeedbackEvent)
        assert event.content_id == "test-042"
        assert event.engagement_delta == pytest.approx(0.5)
        assert event.platform == "medium"

    def test_to_memory_payload(self) -> None:
        event = extract_feedback_event(_report())
        payload = event.to_memory_payload()
        assert "content_id" in payload
        assert "engagement_delta" in payload
        assert isinstance(payload["engagement_delta"], float)

    def test_pii_safe_payload(self) -> None:
        """BR-06: payload contains no PII fields."""
        event = extract_feedback_event(_report())
        payload = event.to_memory_payload()
        forbidden = {"email", "phone", "ssn", "address", "name", "user_id"}
        assert not (set(payload.keys()) & forbidden)

    def test_negative_delta_sets_calibration_flag(self) -> None:
        event = extract_feedback_event(_report(-0.2))
        assert event.critic_calibration_flag is True


class TestWritebackToMemory:
    """Memory writeback integration."""

    @pytest.mark.asyncio
    async def test_writeback_succeeds(self) -> None:
        store = MagicMock()
        store.upsert = MagicMock()
        event = await writeback_to_memory(_report(), store)
        assert store.upsert.called
        assert event.content_id == "test-042"

    @pytest.mark.asyncio
    async def test_writeback_graceful_on_failure(self) -> None:
        store = MagicMock()
        store.upsert.side_effect = RuntimeError("DB down")
        event = await writeback_to_memory(_report(), store)
        # Should not raise; event still returned.
        assert event.content_id == "test-042"

    @pytest.mark.asyncio
    async def test_writeback_uses_performance_metrics_field(self) -> None:
        store = MagicMock()
        store.upsert = MagicMock()
        await writeback_to_memory(_report(), store)
        call_args = (
            store.upsert.call_args[0][0]
            if store.upsert.call_args[0]
            else store.upsert.call_args[1]["input"]
        )
        assert call_args.field == "performance_metrics"

"""Closed-loop memory writeback tests (TASK-042 — X-only + real ChromaStore + PII)."""

from __future__ import annotations

from datetime import UTC, datetime
from unittest.mock import MagicMock
from uuid import UUID

import pytest

from openxagent.memory.chroma_store import ChromaStore
from openxagent.memory.writeback import (
    MemoryFeedbackEvent,
    extract_feedback_event,
    writeback_to_memory,
)
from openxagent.models.analyst import AnalyticsReport, EngagementMetrics
from openxagent.models.base import CostBreakdown, TraceMetadata
from openxagent.models.publisher import PublishReceipt
from openxagent.models.tools import MemoryQueryInput


def _trace() -> TraceMetadata:
    return TraceMetadata(
        run_id=UUID("00000000-0000-0000-0000-000000000042"),
        node_name="analyst",
        iteration=0,
        cost=CostBreakdown(llm_usd=0.05, total_usd=0.05),
        latency_ms=1,
    )


def _report(
    delta: float = 0.5,
    learnings: list[str] | None = None,
) -> AnalyticsReport:
    receipt = PublishReceipt(
        platform="x",
        external_id="test-042",
        status="published",
        cost_usd=0.0,
        latency_ms=1,
        idempotency_key="test",
        trace=_trace(),
    )
    metrics = EngagementMetrics(
        platform="x",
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
        learnings=learnings if learnings is not None else ["Good engagement on X hooks"],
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
        assert event.platform == "x"

    def test_to_memory_payload_includes_non_empty_text(self) -> None:
        event = extract_feedback_event(_report())
        payload = event.to_memory_payload()
        assert "text" in payload
        assert isinstance(payload["text"], str) and payload["text"].strip()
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
    """Memory writeback integration with mock AND real ChromaStore."""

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
        assert event.content_id == "test-042"

    @pytest.mark.asyncio
    async def test_writeback_uses_performance_metrics_field(self) -> None:
        store = MagicMock()
        store.upsert = MagicMock()
        await writeback_to_memory(_report(), store)
        call_args = store.upsert.call_args[0][0]
        assert call_args.field == "performance_metrics"
        assert call_args.payload["text"]

    @pytest.mark.asyncio
    async def test_writeback_persists_to_real_chroma_store_and_redacts_pii(
        self, tmp_path: object
    ) -> None:
        """Regression test: writeback MUST persist in real ChromaStore AND redact PII."""
        from pathlib import Path

        store = ChromaStore(persist_directory=str(Path(str(tmp_path)) / "chroma"))
        report = _report(
            delta=0.42,
            learnings=["Thread by alice@example.com drove +42% X impressions"],
        )
        event = await writeback_to_memory(report, store)
        assert "alice@example.com" not in event.learnings[0]
        assert "[REDACTED:EMAIL]" in event.learnings[0]

        queried = store.query(
            MemoryQueryInput(
                field="performance_metrics",
                query="impressions X thread",
                k=5,
            )
        )
        assert len(queried.items) == 1
        doc_text = queried.items[0]["document"]
        assert "alice@example.com" not in doc_text
        assert "[REDACTED:EMAIL]" in doc_text

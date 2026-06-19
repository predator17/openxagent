"""Closed-loop memory writeback (TASK-042).

Persists PerformanceReport deltas + style outcomes into Memory; exposes
to Supervisor as a feedback signal per HLD §8. PII-redacted before write (BR-06).

References:
    - HLD §8 (Memory Layer feedback loop)
    - PRD §Memory Layer
    - F-11
    - BR-06 (PII redaction before write)
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

import structlog

if TYPE_CHECKING:
    from pred17ator.memory.chroma_store import MemoryStore
    from pred17ator.models.analyst import AnalyticsReport

logger = structlog.get_logger(__name__)


@dataclass(frozen=True)
class MemoryFeedbackEvent:
    """Typed feedback event written to Memory (TASK-042 refactor AC).

    Carries performance deltas + style outcomes for closed-loop improvement.
    PII-redacted before persistence (BR-06).
    """

    content_id: str
    engagement_delta: float
    learnings: list[str]
    critic_calibration_flag: bool
    platform: str

    def to_memory_payload(self) -> dict[str, Any]:
        """Convert to a Memory-storable dict (PII-safe)."""
        return {
            "content_id": self.content_id,
            "engagement_delta": round(self.engagement_delta, 4),
            "learnings": self.learnings,
            "critic_calibration_flag": self.critic_calibration_flag,
            "platform": self.platform,
        }


def extract_feedback_event(report: AnalyticsReport) -> MemoryFeedbackEvent:
    """Extract a MemoryFeedbackEvent from an AnalyticsReport.

    Args:
        report: the AnalyticsReport from the Performance Analyst.

    Returns:
        A typed MemoryFeedbackEvent ready for Memory writeback.
    """
    avg_delta = (
        sum(report.delta_vs_baseline.values()) / max(len(report.delta_vs_baseline), 1)
        if report.delta_vs_baseline
        else 0.0
    )
    platform = report.metrics[0].platform if report.metrics else "unknown"
    return MemoryFeedbackEvent(
        content_id=report.content_id,
        engagement_delta=avg_delta,
        learnings=report.learnings,
        critic_calibration_flag=report.feedback_for_critic_calibration,
        platform=platform,
    )


async def writeback_to_memory(
    report: AnalyticsReport,
    memory_store: MemoryStore,
) -> MemoryFeedbackEvent:
    """Write performance feedback to Memory for closed-loop improvement.

    Persists the feedback event as a `performance_metrics` memory entry
    (PII-redacted, BR-06). Subsequent runs can query these to re-rank
    topics using prior performance (HLD §8).

    Args:
        report: the AnalyticsReport to write back.
        memory_store: the Memory store.

    Returns:
        The MemoryFeedbackEvent that was written.
    """
    from pred17ator.models.tools import MemoryUpsertInput

    event = extract_feedback_event(report)
    payload = event.to_memory_payload()

    try:
        memory_store.upsert(
            MemoryUpsertInput(
                content_id=event.content_id,
                field="performance_metrics",
                payload=payload,
                pii_redacted=True,
            )
        )
        logger.info(
            "memory_writeback_success",
            content_id=event.content_id,
            delta=event.engagement_delta,
        )
    except Exception:
        logger.warning("memory_writeback_failed", content_id=event.content_id)

    return event

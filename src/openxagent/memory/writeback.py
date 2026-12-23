"""Closed-loop memory writeback (TASK-042).

Persists PerformanceReport deltas + style outcomes into Memory; exposes
to Supervisor as a feedback signal per HLD §8. Runs real PII redaction
via ``MemoryPIIRedactor`` before writing and includes a non-empty ``text``
field so ``ChromaStore.upsert()`` actually indexes every feedback entry.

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

from openxagent.memory.pii import MemoryPIIRedactor

if TYPE_CHECKING:
    from openxagent.memory.chroma_store import MemoryStore
    from openxagent.models.analyst import AnalyticsReport

logger = structlog.get_logger(__name__)

_writeback_redactor = MemoryPIIRedactor(gateway=None)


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
        """Convert to a Memory-storable dict with required ``text`` field."""
        delta_rounded = round(self.engagement_delta, 4)
        summary_body = "; ".join(self.learnings) if self.learnings else "no learnings recorded"
        text = (
            f"platform={self.platform} content_id={self.content_id} "
            f"engagement_delta={delta_rounded:+.4f} learnings: {summary_body}"
        )
        return {
            "text": text,
            "content_id": self.content_id,
            "engagement_delta": delta_rounded,
            "learnings": list(self.learnings),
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
        learnings=list(report.learnings),
        critic_calibration_flag=report.feedback_for_critic_calibration,
        platform=platform,
    )


async def writeback_to_memory(
    report: AnalyticsReport,
    memory_store: MemoryStore,
    *,
    redactor: MemoryPIIRedactor | None = None,
) -> MemoryFeedbackEvent:
    """Redact PII and write performance feedback to Memory for closed-loop learning.

    Persists the feedback event as a ``performance_metrics`` memory entry
    after running real PII redaction (BR-06) and ensuring the payload carries
    a non-empty ``text`` field so ``ChromaStore.upsert()`` persists it.

    Args:
        report: the AnalyticsReport to write back.
        memory_store: the Memory store.
        redactor: optional ``MemoryPIIRedactor`` override (defaults to
            module-level regex+NER redactor).

    Returns:
        The PII-redacted MemoryFeedbackEvent that was written.
    """
    from openxagent.models.tools import MemoryUpsertInput

    active_redactor = redactor or _writeback_redactor
    raw_event = extract_feedback_event(report)
    redacted_learnings = [
        active_redactor.redact(item, field="performance_metrics") for item in raw_event.learnings
    ]
    event = MemoryFeedbackEvent(
        content_id=raw_event.content_id,
        engagement_delta=raw_event.engagement_delta,
        learnings=redacted_learnings,
        critic_calibration_flag=raw_event.critic_calibration_flag,
        platform=raw_event.platform,
    )
    payload = event.to_memory_payload()
    payload["text"] = active_redactor.redact(payload["text"], field="performance_metrics")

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

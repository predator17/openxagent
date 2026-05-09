"""Performance analytics — EngagementMetrics, AnalyticsReport.

References:
    - Doc #7 §17 (EngagementMetrics, AnalyticsReport)
    - PRD §Performance Analyst
"""

from __future__ import annotations

from pydantic import Field

from pred17ator.models.base import (
    ContentId,
    Platform,
    StrictModel,
    TraceMetadata,
    UTCDatetime,
    VersionedModel,
)
from pred17ator.models.publisher import PublishReceipt


class EngagementMetrics(StrictModel):
    """Snapshot of platform-specific engagement data."""

    platform: Platform
    impressions: int = Field(ge=0)
    likes: int = Field(ge=0)
    comments: int = Field(ge=0)
    shares: int = Field(ge=0)
    saves: int | None = Field(ge=0, default=None)
    watch_time_s: float | None = Field(ge=0.0, default=None)
    captured_at: UTCDatetime


class AnalyticsReport(VersionedModel):
    """Aggregated performance report for a single content piece."""

    content_id: ContentId
    publish_receipts: list[PublishReceipt]
    metrics: list[EngagementMetrics]
    delta_vs_baseline: dict[str, float]
    learnings: list[str] = Field(default_factory=list)
    feedback_for_critic_calibration: bool = False
    trace: TraceMetadata

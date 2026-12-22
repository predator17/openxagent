"""Trend Scout and Topic Selector output models (X-only)."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Literal

from pydantic import Field

from pred17ator.models.base import (
    Citation,
    CoercedStrList,
    Platform,
    StrictModel,
    TraceMetadata,
    UTCDatetime,
    VersionedModel,
)

_ExtendedPlatform = Platform | Literal["web", "rss"]


class TrendSignal(StrictModel):
    """A single trending signal captured by the Scout agent."""

    keyword: str = Field(min_length=1)
    platform: _ExtendedPlatform = "x"
    virality_score: float = Field(ge=0.0, le=1.0)
    sentiment_score: float = Field(ge=-1.0, le=1.0)
    sample_posts: CoercedStrList = Field(default_factory=list, max_length=10)
    captured_at: UTCDatetime = Field(default_factory=lambda: datetime.now(UTC))


class ScoutOutput(VersionedModel):
    """Envelope emitted by the Trend & Mood Scout node."""

    signals: list[TrendSignal] = Field(default_factory=list, min_length=0)
    sanitized: bool = True
    trace: TraceMetadata = Field(default_factory=TraceMetadata.unset)


class TopicProposal(VersionedModel):
    """A ranked X topic proposal produced by the Topic Selector node."""

    title: str = Field(min_length=1)
    angle: str = Field(min_length=1)
    target_platform: Platform = "x"
    rationale: str = Field(min_length=1)
    virality_score: float = Field(ge=0.0, le=1.0)
    mood_alignment: float = Field(ge=-1.0, le=1.0)
    projected_engagement: float = Field(ge=0.0)
    citations: list[Citation] = Field(min_length=1)
    trace: TraceMetadata = Field(default_factory=TraceMetadata.unset)

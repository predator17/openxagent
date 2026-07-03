"""Trend Scout and Topic Selector output models.

Defines the data contracts produced by the Trend & Mood Scout agent
and consumed by the Topic Selector agent within the pred17ator pipeline.

References:
    - Doc #7 §13 — Scout & Topic Selector interfaces
    - PRD §Trend Scout / Topic Selector
"""

from __future__ import annotations

from typing import Literal

from pydantic import Field

from pred17ator.models.base import (
    Citation,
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
    platform: _ExtendedPlatform
    virality_score: float = Field(ge=0.0, le=1.0)
    sentiment_score: float = Field(ge=-1.0, le=1.0)
    sample_posts: list[str] = Field(max_length=10)
    captured_at: UTCDatetime


class ScoutOutput(VersionedModel):
    """Envelope emitted by the Trend & Mood Scout node.

    Contains zero or more :class:`TrendSignal` entries and mandatory
    trace metadata (empty = honest degraded output, audit F-47).
    """

    # Audit F-47: min_length=0 — an honest degraded result (zero signals
    # on tool/LLM outage) must be representable; the topic selector owns
    # the no-signals branch.
    signals: list[TrendSignal] = Field(min_length=0)
    sanitized: bool = True
    trace: TraceMetadata


class TopicProposal(VersionedModel):
    """A ranked topic proposal produced by the Topic Selector node."""

    title: str = Field(min_length=1)
    angle: str = Field(min_length=1)
    target_platform: Platform
    rationale: str = Field(min_length=1)
    virality_score: float = Field(ge=0.0, le=1.0)
    mood_alignment: float = Field(ge=-1.0, le=1.0)
    projected_engagement: float = Field(ge=0.0)
    citations: list[Citation] = Field(min_length=1)
    trace: TraceMetadata

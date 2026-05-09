"""Research contracts — ResearchClaim and ResearchBrief (Doc #7 §13).

References:
    - Doc #7 §13 (Discovery & research contracts)
    - PRD §Researcher
"""

from __future__ import annotations

from uuid import UUID

from pydantic import Field

from pred17ator.models.base import (
    Citation,
    StrictModel,
    TraceMetadata,
    VersionedModel,
)


class ResearchClaim(StrictModel):
    """A single verified factual claim produced by the Researcher."""

    claim: str = Field(min_length=1)
    citations: list[Citation] = Field(min_length=1)
    confidence: float = Field(ge=0.0, le=1.0)


class ResearchBrief(VersionedModel):
    """Structured output of the Researcher node (Doc #7 §13.2).

    Aggregates verified claims, open questions, and style hints for
    the Writer node to consume via GraphState.
    """

    topic_id: UUID
    summary: str = Field(max_length=4_000)
    key_facts: list[ResearchClaim] = Field(min_length=3)
    open_questions: list[str] = Field(default_factory=list)
    style_tone_hints: list[str] = Field(default_factory=list)
    trace: TraceMetadata

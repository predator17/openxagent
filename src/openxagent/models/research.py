"""Research contracts — ResearchClaim and ResearchBrief (Doc #7 §13)."""

from __future__ import annotations

from uuid import UUID, uuid4

from pydantic import Field

from openxagent.models.base import (
    Citation,
    CoercedStrList,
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
    """Structured output of the Researcher node (Doc #7 §13.2)."""

    topic_id: UUID = Field(default_factory=uuid4)
    summary: str = Field(max_length=4_000)
    key_facts: list[ResearchClaim] = Field(min_length=3)
    open_questions: CoercedStrList = Field(default_factory=list)
    style_tone_hints: CoercedStrList = Field(default_factory=list)
    trace: TraceMetadata = Field(default_factory=TraceMetadata.unset)

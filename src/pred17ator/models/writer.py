"""Writer output contract — X-only content artifact and auto-derived word_count.

Defines ``WriterOutput`` and ``XThreadAdaptation`` for X (Twitter) posts and threads.

References:
    - PRD §Data Models
    - Doc #7 §9
    - ATs: AT-011..AT-025
"""

from __future__ import annotations

from typing import Literal

from pydantic import Field, field_validator, model_validator

from pred17ator.models.base import (
    Citation,
    CoercedStrList,
    LangCode,
    StrictModel,
    TraceMetadata,
    VersionedModel,
)

_X_POST_CHAR_LIMIT = 280


class XThreadAdaptation(StrictModel):
    """X (Twitter) post or thread payload."""

    thread_posts: CoercedStrList = Field(min_length=1, max_length=25)
    media_attachments: CoercedStrList = Field(default_factory=list)
    hashtags: CoercedStrList = Field(default_factory=list)
    mode: Literal["thread", "single"] = "thread"

    @field_validator("thread_posts")
    @classmethod
    def _within_x_limit(cls, v: list[str]) -> list[str]:
        limit = _X_POST_CHAR_LIMIT
        for i, post in enumerate(v):
            if not post:
                raise ValueError(f"post #{i} must not be empty")
            if len(post) > limit:
                raise ValueError(f"post #{i} exceeds {limit} chars ({len(post)})")
        return v


class WriterOutput(VersionedModel):
    """Writer agent output — X-native content artifact."""

    draft_markdown: str
    x_thread: XThreadAdaptation
    confidence_score: float = Field(ge=0.0, le=1.0)
    sources: CoercedStrList = Field(default_factory=list)
    citations: list[Citation] = Field(default_factory=list)
    word_count: int | None = Field(default=None, ge=0)
    primary_language: LangCode = "en"
    trace: TraceMetadata = Field(default_factory=TraceMetadata.unset)

    @model_validator(mode="after")
    def _derive_word_count(self) -> WriterOutput:
        if self.word_count is None and self.draft_markdown:
            object.__setattr__(self, "word_count", len(self.draft_markdown.split()))
        elif self.word_count is None:
            object.__setattr__(self, "word_count", 0)
        return self

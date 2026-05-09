"""Writer output contract — platform adaptations and auto-derived word_count.

Defines the WriterOutput model along with platform-specific adaptation models
for Medium, WeChat, and X (Twitter) per the contract specifications.

References:
    - PRD §Data Models
    - Doc #7 §9
    - ATs: AT-011..AT-025
"""

from __future__ import annotations

from pydantic import Field, field_validator, model_validator

from pred17ator.models.base import (
    Citation,
    LangCode,
    StrictModel,
    TraceMetadata,
    VersionedModel,
)

_X_POST_CHAR_LIMIT = 280


class MediumAdaptation(StrictModel):
    """Platform adaptation payload for Medium publications."""

    title: str
    subtitle: str
    tags: list[str] = Field(min_length=1, max_length=5)
    canonical_url: str | None = None


class WeChatAdaptation(StrictModel):
    """Platform adaptation payload for WeChat articles."""

    title: str
    summary: str
    wechat_friendly_hooks: list[str] = Field(min_length=1, max_length=5)
    censorship_safe: bool


class XThreadAdaptation(StrictModel):
    """Platform adaptation payload for X (Twitter) threads."""

    thread_posts: list[str] = Field(min_length=1, max_length=25)
    media_attachments: list[str] = Field(default_factory=list)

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
    """Writer agent output — primary content artifact with multi-platform adaptations."""

    draft_markdown: str
    medium: MediumAdaptation
    wechat: WeChatAdaptation
    x_thread: XThreadAdaptation
    confidence_score: float = Field(ge=0.0, le=1.0)
    sources: list[str]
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

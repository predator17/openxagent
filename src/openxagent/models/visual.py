"""Visual Artist output contracts — VisualAsset and VisualOutput.

Supports OpenRouter & Direct Google Gemini API — Nano Banana 3 (images),
Gemini Omni 1.2 Flash (video), and explicit offline fallback adapters without
hardcoded legacy provider locks.

References:
    - PRD §Visual Artist
    - Doc #7 §14
    - ATs: AT-058..AT-072
"""

from __future__ import annotations

from typing import Literal
from uuid import UUID

from pydantic import Field, ValidationInfo, field_validator, model_validator

from openxagent.models.base import StrictModel, TraceMetadata, VersionedModel


class VisualAsset(StrictModel):
    """A single visual asset produced by the Visual Artist agent (Doc #7 §14)."""

    asset_id: UUID
    kind: Literal["image", "video"]
    uri: str
    mime_type: Literal["image/png", "image/webp", "image/jpeg", "image/svg+xml", "video/mp4"]
    width_px: int | None = Field(ge=1, default=None)
    height_px: int | None = Field(ge=1, default=None)
    duration_s: float | None = Field(ge=0.0, default=None)
    prompt: str
    reference_image_ids: list[UUID] = Field(default_factory=list)
    style_keywords: list[str] = Field(default_factory=list)
    clip_similarity: float = Field(ge=0.0, le=1.0, default=1.0)
    vlm_secondary_score: float | None = Field(ge=0.0, le=1.0, default=None)
    provider: str = Field(min_length=1)
    cost_usd: float = Field(ge=0.0)
    attached_tweet_index: int | None = Field(ge=0, default=None)
    resolution: str | None = None
    aspect_ratio: str | None = None
    fps: int | None = Field(ge=1, default=None)
    has_audio: bool | None = None
    output_format: str | None = None
    seed: int | None = None

    @model_validator(mode="after")
    def _kind_dimensions(self) -> VisualAsset:
        """Enforce kind-specific dimension and MIME requirements."""
        if self.kind == "video":
            if self.duration_s is None:
                raise ValueError("video assets MUST set duration_s")
            if not self.mime_type.startswith("video/"):
                mt = self.mime_type
                raise ValueError(f"video mime must be video/*, got {mt}")
        if self.kind == "image":
            if self.width_px is None or self.height_px is None:
                raise ValueError("image assets MUST set width_px and height_px")
            if not self.mime_type.startswith("image/"):
                mt = self.mime_type
                raise ValueError(f"image mime must be image/*, got {mt}")
        return self


class VisualOutput(VersionedModel):
    """Aggregated output of the Visual Artist node (Doc #7 §14)."""

    assets: list[VisualAsset] = Field(min_length=1)
    avg_clip_similarity: float = Field(ge=0.0, le=1.0)
    style_consistency_passed: bool
    fallback_used: bool = False
    clip_threshold: float = Field(ge=0.0, le=1.0, default=0.85)
    trace: TraceMetadata

    @field_validator("style_consistency_passed")
    @classmethod
    def _matches_threshold(cls, v: bool, info: ValidationInfo) -> bool:
        """Ensure style_consistency_passed reflects the CLIP threshold when scored."""
        avg = info.data.get("avg_clip_similarity")
        assets = info.data.get("assets") or []
        has_refs = any(getattr(a, "reference_image_ids", None) for a in assets)
        if avg is not None and has_refs and v != (avg >= 0.85):
            raise ValueError(
                "style_consistency_passed inconsistent with avg_clip_similarity >= 0.85"
            )
        return v

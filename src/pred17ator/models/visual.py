"""Visual Artist output contracts — VisualAsset and VisualOutput.

References:
    - PRD §Visual Artist
    - Doc #7 §14
    - ATs: AT-058..AT-072
"""

from __future__ import annotations

from typing import Literal
from uuid import UUID

from pydantic import Field, ValidationInfo, field_validator, model_validator

from pred17ator.models.base import StrictModel, TraceMetadata, VersionedModel


class VisualAsset(StrictModel):
    """A single visual asset produced by the Visual Artist agent (Doc #7 §14)."""

    asset_id: UUID
    kind: Literal["image", "video"]
    uri: str
    mime_type: Literal["image/png", "image/webp", "image/jpeg", "video/mp4"]
    width_px: int | None = Field(ge=1, default=None)
    height_px: int | None = Field(ge=1, default=None)
    duration_s: float | None = Field(ge=0.0, default=None)
    prompt: str
    reference_image_ids: list[UUID] = Field(default_factory=list)
    style_keywords: list[str] = Field(default_factory=list)
    clip_similarity: float = Field(ge=0.0, le=1.0)
    vlm_secondary_score: float | None = Field(ge=0.0, le=1.0, default=None)
    provider: Literal["grok-imagine", "minimax-video"]
    cost_usd: float = Field(ge=0.0)

    @model_validator(mode="after")
    def _kind_dimensions(self) -> VisualAsset:
        """Enforce kind-specific dimension requirements."""
        if self.kind == "video" and self.duration_s is None:
            raise ValueError("video assets MUST set duration_s")
        if self.kind == "image" and (self.width_px is None or self.height_px is None):
            raise ValueError("image assets MUST set width_px and height_px")
        return self


class VisualOutput(VersionedModel):
    """Aggregated output of the Visual Artist node (Doc #7 §14)."""

    assets: list[VisualAsset] = Field(min_length=1)
    avg_clip_similarity: float = Field(ge=0.0, le=1.0)
    style_consistency_passed: bool
    fallback_used: bool = False
    trace: TraceMetadata

    @field_validator("style_consistency_passed")
    @classmethod
    def _matches_threshold(cls, v: bool, info: ValidationInfo) -> bool:
        """Ensure style_consistency_passed reflects the CLIP threshold."""
        avg_clip = info.data.get("avg_clip_similarity", 0.0)
        expected = avg_clip >= 0.85
        if v != expected:
            raise ValueError(
                "style_consistency_passed inconsistent with avg_clip_similarity >= 0.85"
            )
        return v

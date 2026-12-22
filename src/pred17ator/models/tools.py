"""Tool protocol, I/O models, and envelope contracts.

Defines the Tool protocol, ToolEnvelope, ToolSpec, all tool I/O models
from Doc #7 §18-19, and the make_idempotency_key helper from §21.1.

References:
    - Doc #7 §18 (Tool Protocol — Universal Interface)
    - Doc #7 §19 (Tool Signature Catalog)
    - Doc #7 §21 (Idempotency Keys)
    - Doc #6 §17 (MCP / Tool & External Integration Standards)
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, ClassVar, Generic, Literal, Protocol, TypeVar, runtime_checkable

from pydantic import Field, model_validator

from pred17ator.models.base import (
    ContentId,
    CostBreakdown,
    LangCode,
    Platform,
    StrictModel,
    UTCDatetime,
)
from pred17ator.models.errors import ErrorEnvelope
from pred17ator.models.publisher import PublishReceipt, PublishRequest
from pred17ator.models.safety import SafetyOutput
from pred17ator.models.visual import VisualAsset

# ---------------------------------------------------------------------------
# Generic type variables
# ---------------------------------------------------------------------------

In_ = TypeVar("In_", bound=StrictModel)
Out_ = TypeVar("Out_", bound=StrictModel)

# ---------------------------------------------------------------------------
# ToolEnvelope — wraps every tool result (Doc #7 §18)
# ---------------------------------------------------------------------------


class ToolEnvelope(StrictModel, Generic[Out_]):
    """Wraps every tool result for trace + retry safety.

    Invariants:
      * ok and error are mutually exclusive.
      * ok=True requires a non-None value.
      * attempts >= 1.
      * latency_ms >= 0.
    """

    ok: bool
    value: Out_ | None = None
    error: ErrorEnvelope | None = None
    attempts: int = Field(ge=1, default=1)
    cost: CostBreakdown
    latency_ms: int = Field(ge=0)
    idempotency_key: str
    tool_name: str
    tool_version: str  # SemVer

    @model_validator(mode="after")
    def _ok_xor_error(self) -> ToolEnvelope[Out_]:
        """Enforce ok/error mutual exclusivity."""
        if self.ok == (self.error is not None):
            raise ValueError("ok and error are mutually exclusive")
        if self.ok and self.value is None:
            raise ValueError("ok=True requires value")
        return self


# ---------------------------------------------------------------------------
# Tool Protocol (Doc #7 §18, Doc #6 §17)
# ---------------------------------------------------------------------------


@runtime_checkable
class Tool(Protocol, Generic[In_, Out_]):
    """Universal tool protocol — every external side-effect implements this."""

    name: ClassVar[str]
    version: ClassVar[str]
    input_model: ClassVar[type[In_]]
    output_model: ClassVar[type[Out_]]
    is_idempotent: ClassVar[bool]
    idempotency_key_template: ClassVar[str]

    async def __call__(
        self,
        payload: In_,
        *,
        idempotency_key: str,
    ) -> ToolEnvelope[Out_]:
        """Execute the tool with validated input and return an envelope."""
        ...


# ---------------------------------------------------------------------------
# ToolSpec — lightweight descriptor returned by list_tools()
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class ToolSpec:
    """Lightweight descriptor for a registered tool."""

    name: str
    version: str
    allowed_for: list[str] = field(default_factory=list)
    is_idempotent: bool = False


# ---------------------------------------------------------------------------
# make_idempotency_key — Doc #7 §21.1
# ---------------------------------------------------------------------------


def make_idempotency_key(thread_id: str, stage: str, iteration: int) -> str:
    """Generate a canonical idempotency key per Pipeline Spec §19."""
    return f"{thread_id}:{stage}:{iteration}"


# ---------------------------------------------------------------------------
# I/O Models — Doc #7 §19
# ---------------------------------------------------------------------------

# --- §19.1 X (Twitter) Search ---


class XSearchInput(StrictModel):
    """Input for X (Twitter) search tool (Doc #7 §19.1)."""

    query: str = Field(min_length=1, max_length=512)
    mode: Literal["keyword", "semantic"] = "semantic"
    max_results: int = Field(ge=1, le=100, default=25)
    since: UTCDatetime | None = None


class XSearchHit(StrictModel):
    """A single search result from X (Doc #7 §19.1)."""

    post_id: str
    author_handle: str  # PII-redacted at storage time
    text: str
    likes: int = Field(ge=0)
    reposts: int = Field(ge=0)
    captured_at: UTCDatetime


class XSearchOutput(StrictModel):
    """Output of X search tool (Doc #7 §19.1)."""

    hits: list[XSearchHit]
    rate_limit_remaining: int


# --- §19.2 Image & Video Generation (Nano Banana 3 / Gemini Omni 1.2 Flash) ---

ImageAspectRatio = Literal[
    "1:1",
    "16:9",
    "9:16",
    "4:5",
    "3:4",
    "4:3",
    "3:2",
    "2:3",
    "21:9",
    "5:4",
    "1:4",
    "4:1",
    "1:8",
    "8:1",
]
ImageBackground = Literal["auto", "opaque", "transparent"]
ImageOutputFormat = Literal["png", "jpeg", "webp"]
VideoAspectRatio = Literal["16:9", "9:16", "1:1", "4:3", "3:4", "21:9"]
VideoResolution = Literal["360p", "480p", "720p", "1080p", "4K"]
VideoFps = Literal[24, 30, 60]


class ImageGenInput(StrictModel):
    """Input for image/video generation adapters (cold-start compatible)."""

    prompt: str
    reference_image_uris: list[str] = Field(default_factory=list, max_length=14)
    style_keywords: list[str] = Field(default_factory=list)
    aspect_ratio: ImageAspectRatio = "16:9"
    kind: Literal["image", "video"] = "image"
    duration_s: float | None = Field(ge=1.0, le=30.0, default=None)
    resolution: str = "1K"
    background: ImageBackground | None = None
    output_format: ImageOutputFormat = "png"
    output_quality: int = Field(default=92, ge=50, le=100)
    style_preset: str | None = None
    negative_prompt: str | None = None
    seed: int | None = None
    generate_audio: bool | None = None
    audio_prompt: str | None = None
    fps: VideoFps = 24
    camera_motion: str | None = None
    person_generation: str | None = None


class VideoGenInput(StrictModel):
    """Dedicated typed input for video generation adapters."""

    prompt: str
    reference_image_uris: list[str] = Field(default_factory=list, max_length=14)
    style_keywords: list[str] = Field(default_factory=list)
    kind: Literal["video"] = "video"
    aspect_ratio: VideoAspectRatio = "16:9"
    resolution: VideoResolution = "720p"
    duration_s: float = Field(default=4.0, ge=3.0, le=30.0)
    generate_audio: bool = True
    audio_prompt: str | None = None
    fps: VideoFps = 24
    camera_motion: str | None = None
    negative_prompt: str | None = None
    seed: int | None = None
    person_generation: str | None = None


class ImageGenOutput(StrictModel):
    """Output of image/video generation adapters."""

    asset: VisualAsset


# Backward-compatible aliases during migration.
GrokImagineInput = ImageGenInput
GrokImagineOutput = ImageGenOutput


# --- §19.3 Publisher adapters ---


class PublisherInput(StrictModel):
    """Input for publisher adapters (Doc #7 §19.3)."""

    request: PublishRequest


class PublisherOutputEnvelope(StrictModel):
    """Output envelope for publisher adapters (Doc #7 §19.3)."""

    receipt: PublishReceipt


# --- §19.4 Content Safety Moderation ---


class SafetyModerationInput(StrictModel):
    """Input for content safety moderation (Doc #7 §19.4)."""

    text: str
    images: list[str] = Field(default_factory=list)  # asset URIs
    target_platform: Platform = "x"
    language: LangCode = "en"


class SafetyModerationOutput(StrictModel):
    """Output of content safety moderation (Doc #7 §19.4)."""

    output: SafetyOutput


# --- §19.5 CLIP Similarity Checker ---


class ClipSimilarityInput(StrictModel):
    """Input for CLIP similarity checker (Doc #7 §19.5)."""

    candidate_uri: str
    reference_uris: list[str] = Field(min_length=1, max_length=10)


class ClipSimilarityOutput(StrictModel):
    """Output of CLIP similarity checker (Doc #7 §19.5)."""

    cosine_avg: float = Field(ge=0.0, le=1.0)
    cosine_per_ref: list[float]
    passed: bool  # cosine_avg >= 0.85


# --- §19.6 Memory Layer (Chroma) ---

_MEMORY_FIELD_LITERAL = Literal[
    "draft_text",
    "visual_references",
    "performance_metrics",
    "user_feedback_history",
    "style_keywords",
]


class MemoryUpsertInput(StrictModel):
    """Input for memory upsert (Doc #7 §19.6)."""

    content_id: ContentId
    field: _MEMORY_FIELD_LITERAL
    payload: dict[str, Any]
    pii_redacted: bool


class MemoryQueryInput(StrictModel):
    """Input for memory query (Doc #7 §19.6)."""

    field: _MEMORY_FIELD_LITERAL
    query: str
    k: int = Field(ge=1, le=50, default=5)


class MemoryQueryOutput(StrictModel):
    """Output of memory query (Doc #7 §19.6)."""

    items: list[dict[str, Any]]
    distances: list[float]

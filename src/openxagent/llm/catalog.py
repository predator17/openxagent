"""Live cached provider model catalog service (OpenRouter + Direct Gemini API).

Queries free ($0.00) read-only metadata endpoints:
    * OpenRouter: ``/api/v1/models``, ``/api/v1/images/models``, ``/api/v1/videos/models``
    * Direct Google Gemini API: ``/v1beta/models?pageSize=1000`` (via ``x-goog-api-key``)

Results are cached in-memory with a configurable TTL (default 5 minutes) and
fall back seamlessly to rich curated offline catalogs when running offline or
when credentials are absent. Also provides ``resolve_effective_thinking_level``
to safely resolve ``"max"`` and clamp requested thinking levels per provider
and model.
"""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime
import os
import time
from typing import TYPE_CHECKING, Any, Literal

import httpx
from pydantic import BaseModel, ConfigDict, Field
import structlog

from openxagent.settings import LLMProvider, ThinkingLevel  # noqa: TC001

if TYPE_CHECKING:
    from collections.abc import Sequence

logger = structlog.get_logger(__name__)

OPENROUTER_MODELS_URL = "https://openrouter.ai/api/v1/models"
OPENROUTER_IMAGE_MODELS_URL = "https://openrouter.ai/api/v1/images/models"
OPENROUTER_VIDEO_MODELS_URL = "https://openrouter.ai/api/v1/videos/models"
GEMINI_MODELS_URL = "https://generativelanguage.googleapis.com/v1beta/models"

DEFAULT_OPENROUTER_REASONING = "google/gemini-4-neon"
DEFAULT_OPENROUTER_IMAGE = "google/gemini-nano-banana-3"
DEFAULT_OPENROUTER_VIDEO = "google/gemini-omni-1.2-flash"

DEFAULT_GEMINI_REASONING = "gemini-4-neon"
DEFAULT_GEMINI_IMAGE = "gemini-nano-banana-3"
DEFAULT_GEMINI_VIDEO = "gemini-omni-1.2-flash"

THINKING_LEVELS: list[str] = ["minimal", "low", "medium", "high", "xhigh", "max"]
_EFFORT_ORDER: tuple[str, ...] = ("none", "minimal", "low", "medium", "high", "xhigh", "max")
_EFFORT_RANK: dict[str, int] = {lvl: idx for idx, lvl in enumerate(_EFFORT_ORDER)}

# All 14 aspect ratios natively supported by Google Nano Banana 3.
_NB3_ASPECT_RATIOS: tuple[str, ...] = (
    "16:9",
    "1:1",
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
)
_DEFAULT_IMAGE_OUTPUT_FORMATS: tuple[str, ...] = ("png", "jpeg", "webp")
_BG_SUPPORTED_VALUES: tuple[str, ...] = ("auto", "opaque", "transparent")
_VIDEO_AUDIO_TOGGLE_TOKENS: tuple[str, ...] = (
    "veo-3.1",
    "veo-3",
    "seedance",
    "happywan",
    "grok-imagine-video",
)

# Verified supported reasoning efforts by canonical bare model ID.
_KNOWN_SUPPORTED_EFFORTS: dict[str, tuple[str, ...]] = {
    "gemini-4-neon": ("low", "medium", "high", "xhigh"),
    "gemini-4-hydrogen": ("low", "medium", "high", "xhigh"),
    "gemini-4-helium": ("minimal", "low", "medium", "high", "xhigh"),
    "gemini-helium": ("minimal", "low", "medium", "high", "xhigh"),
    "gemini-4-carbon": ("low", "medium", "high"),
    "gemini-4-argon": ("low", "medium", "high"),
    "gemini-3.8-flash": ("low", "medium", "high"),
    "gemini-3.7-flash": ("low", "medium", "high"),
    "gemini-3.6-flash": ("minimal", "low", "medium", "high"),
    "gemini-3.5-flash": ("minimal", "low", "medium", "high"),
    "gemini-3.5-flash-lite": ("minimal", "low", "medium", "high"),
    "gemini-3.1-pro-preview": ("low", "medium", "high"),
    "gemini-3.1-pro-preview-customtools": ("low", "medium", "high"),
    "gemini-3.1-flash-lite": ("none", "minimal", "low", "medium", "high"),
    "gemini-3.1-flash-lite-preview": ("none", "minimal", "low", "medium", "high"),
    "gemini-3-flash-preview": ("none", "minimal", "low", "medium", "high"),
    "gemini-2.5-pro": ("minimal", "low", "medium", "high"),
    "gemini-2.5-flash": ("none", "minimal", "low", "medium", "high"),
    "gemini-2.5-flash-lite": ("none", "minimal", "low", "medium", "high"),
    "claude-opus-5.6": ("low", "medium", "high", "xhigh", "max"),
    "claude-sonnet-5.6": ("low", "medium", "high", "xhigh", "max"),
}

# Verified per-1M USD token pricing for Direct Gemini API models.
_GEMINI_TOKEN_PRICING_PER_1M: dict[str, tuple[float, float]] = {
    "gemini-4-neon": (3.00, 15.00),
    "gemini-4-hydrogen": (1.50, 7.50),
    "gemini-4-helium": (1.50, 7.50),
    "gemini-helium": (1.50, 7.50),
    "gemini-4-carbon": (4.00, 20.00),
    "gemini-4-argon": (4.00, 20.00),
    "gemini-3.8-flash": (0.825, 4.125),
    "gemini-3.7-flash": (0.75, 3.75),
    "gemini-3.6-flash": (0.75, 3.75),
    "gemini-3.5-flash": (1.50, 9.00),
    "gemini-3.5-flash-lite": (0.30, 2.50),
    "gemini-3.1-pro-preview": (2.00, 12.00),
    "gemini-3.1-flash-lite": (0.25, 1.50),
    "gemini-3-flash-preview": (0.50, 3.00),
    "gemini-2.5-pro": (1.25, 10.00),
    "gemini-2.5-flash": (0.30, 2.50),
    "gemini-2.5-flash-lite": (0.10, 0.40),
}

# Models on Direct Gemini API that LiteLLM 1.114.2 explicitly permits xhigh for.
_DIRECT_GEMINI_XHIGH_MODELS: frozenset[str] = frozenset(
    {"gemini-4-neon", "gemini-4-hydrogen"},
)


class _CatalogModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class CatalogModelItem(_CatalogModel):
    """Normalized model descriptor for GUI dynamic model pickers."""

    id: str
    name: str
    provider: LLMProvider
    modality: Literal["reasoning", "image", "video"]
    description: str = ""
    created: int | None = None
    context_length: int | None = None
    max_output_tokens: int | None = None
    input_cost_per_1m: float | None = None
    output_cost_per_1m: float | None = None
    pricing_summary: str = ""
    supports_reasoning: bool = False
    supported_efforts: list[str] = Field(default_factory=list)
    max_effort: str | None = None
    supported_resolutions: list[str] = Field(default_factory=list)
    supported_aspect_ratios: list[str] = Field(default_factory=list)
    supported_durations: list[int] = Field(default_factory=list)
    supported_backgrounds: list[str] = Field(default_factory=list)
    supported_output_formats: list[str] = Field(
        default_factory=lambda: list(_DEFAULT_IMAGE_OUTPUT_FORMATS)
    )
    supported_fps: list[int] = Field(default_factory=lambda: [24])
    has_native_audio: bool = False
    supports_audio_toggle: bool = False
    supports_seed: bool = False
    supports_negative_prompt: bool = False
    recommended: bool = False


class CatalogDefaults(_CatalogModel):
    """Default model slugs and thinking level for a provider."""

    reasoning: str
    image: str
    video: str
    thinking_level: ThinkingLevel = "max"


class ProviderModelCatalog(_CatalogModel):
    """Complete model catalog response for a single provider."""

    provider: LLMProvider
    fetched_at: str
    from_cache: bool = False
    live: bool = False
    defaults: CatalogDefaults
    thinking_levels: list[str] = Field(default_factory=lambda: list(THINKING_LEVELS))
    reasoning: list[CatalogModelItem] = Field(default_factory=list)
    image: list[CatalogModelItem] = Field(default_factory=list)
    video: list[CatalogModelItem] = Field(default_factory=list)


def strip_model_prefixes(model_id: str) -> str:
    """Return bare model slug without ``openrouter/``, ``gemini/``, or ``google/``."""
    bare = model_id.strip()
    for prefix in ("openrouter/", "gemini/", "google/", "models/"):
        bare = bare.removeprefix(prefix)
    if ":" in bare:
        bare = bare.split(":", 1)[0]
    return bare


def highest_effort(efforts: Sequence[str]) -> str | None:
    """Return the highest-rank effort string from *efforts*, or ``None``."""
    valid = [e.lower() for e in efforts if e.lower() in _EFFORT_RANK]
    if not valid:
        return None
    return max(valid, key=lambda e: _EFFORT_RANK[e])


def known_supported_efforts(
    model_id: str,
    *,
    provider: LLMProvider = "openrouter",
) -> tuple[str, ...]:
    """Return known supported thinking efforts for *model_id* on *provider*."""
    bare = strip_model_prefixes(model_id)
    if bare in _KNOWN_SUPPORTED_EFFORTS:
        efforts = _KNOWN_SUPPORTED_EFFORTS[bare]
        if provider == "gemini" and bare not in _DIRECT_GEMINI_XHIGH_MODELS:
            efforts = tuple(e for e in efforts if e not in {"xhigh", "max"})
        return efforts

    if "/" in bare:
        slug_tail = bare.split("/", 1)[-1]
        if slug_tail in _KNOWN_SUPPORTED_EFFORTS:
            return _KNOWN_SUPPORTED_EFFORTS[slug_tail]

    if provider == "gemini":
        if bare in _DIRECT_GEMINI_XHIGH_MODELS:
            return ("low", "medium", "high", "xhigh")
        return ("minimal", "low", "medium", "high")

    if any(tok in model_id.lower() for tok in ("claude-opus-5", "claude-sonnet-5", "intellect-4")):
        return ("low", "medium", "high", "xhigh", "max")
    return ("low", "medium", "high", "xhigh")


def resolve_effective_thinking_level(
    model_id: str,
    requested: str | None,
    *,
    provider: LLMProvider = "openrouter",
    supported_efforts: Sequence[str] | None = None,
) -> str | None:
    """Resolve *requested* thinking level cleanly to a provider-accepted level.

    * ``"max"`` maps dynamically to the model's highest supported effort
      (e.g. ``"xhigh"`` for ``gemini-4-neon`` / ``gemini-4-hydrogen``,
      ``"high"`` for ``gemini-4-carbon`` / ``gemini-3*``, and ``"max"`` on
      OpenRouter models that explicitly declare ``"max"``).
    * Any effort unsupported by *model_id* on *provider* clamps cleanly down
      to the nearest supported lower tier (or lowest supported tier if
      reasoning is mandatory) so neither OpenRouter nor LiteLLM rejects it.
    """
    if requested is None:
        return None
    req = requested.strip().lower()
    if req not in _EFFORT_RANK:
        return None

    efforts = (
        tuple(e.lower() for e in supported_efforts if e.lower() in _EFFORT_RANK)
        if supported_efforts
        else known_supported_efforts(model_id, provider=provider)
    )
    if provider == "gemini":
        bare = strip_model_prefixes(model_id)
        blocked = {"max"} if bare in _DIRECT_GEMINI_XHIGH_MODELS else {"xhigh", "max"}
        efforts = tuple(e for e in efforts if e not in blocked)

    result: str | None
    if not efforts:
        result = "high" if req in {"xhigh", "max"} else req
    elif req == "max":
        result = highest_effort(efforts)
    elif req in efforts:
        result = req
    else:
        target_rank = _EFFORT_RANK[req]
        lower_or_equal = [e for e in efforts if _EFFORT_RANK[e] <= target_rank]
        if lower_or_equal:
            result = max(lower_or_equal, key=lambda e: _EFFORT_RANK[e])
        else:
            result = min(efforts, key=lambda e: _EFFORT_RANK[e])
    return result


def _utc_now_iso() -> str:
    return datetime.now(UTC).isoformat()


def _safe_float(value: object) -> float | None:
    if value is None or isinstance(value, bool):
        return None
    try:
        num = float(str(value))
    except ValueError, TypeError:
        return None
    return num if num >= 0.0 else None


def _fmt_price_per_1m(in_1m: float | None, out_1m: float | None) -> str:
    if in_1m is None and out_1m is None:
        return ""
    if (in_1m or 0.0) == 0.0 and (out_1m or 0.0) == 0.0:
        return "Free"
    in_s = f"${in_1m:.2f}" if in_1m is not None else "?"
    out_s = f"${out_1m:.2f}" if out_1m is not None else "?"
    return f"{in_s}/{out_s} /1M"


def _curated_openrouter_catalog() -> ProviderModelCatalog:
    """Rich verified offline fallback catalog for OpenRouter."""
    reasoning = [
        CatalogModelItem(
            id=DEFAULT_OPENROUTER_REASONING,
            name="Google: Gemini 4 Neon",
            provider="openrouter",
            modality="reasoning",
            description="Default frontier reasoning model for writing and agent workflows.",
            context_length=1_048_576,
            max_output_tokens=65_536,
            input_cost_per_1m=3.00,
            output_cost_per_1m=15.00,
            pricing_summary="$3.00/$15.00 /1M",
            supports_reasoning=True,
            supported_efforts=["xhigh", "high", "medium", "low"],
            max_effort="xhigh",
            recommended=True,
        ),
        CatalogModelItem(
            id="google/gemini-4-hydrogen",
            name="Google: Gemini 4 Hydrogen",
            provider="openrouter",
            modality="reasoning",
            description="Fast, economical Gemini 4 reasoning model supporting xhigh depth.",
            context_length=1_048_576,
            max_output_tokens=65_536,
            input_cost_per_1m=1.50,
            output_cost_per_1m=7.50,
            pricing_summary="$1.50/$7.50 /1M",
            supports_reasoning=True,
            supported_efforts=["xhigh", "high", "medium", "low"],
            max_effort="xhigh",
        ),
        CatalogModelItem(
            id="google/gemini-4-carbon",
            name="Google: Gemini 4 Carbon",
            provider="openrouter",
            modality="reasoning",
            description="High-precision Gemini 4 reasoning model.",
            context_length=1_048_576,
            max_output_tokens=32_768,
            input_cost_per_1m=4.00,
            output_cost_per_1m=20.00,
            pricing_summary="$4.00/$20.00 /1M",
            supports_reasoning=True,
            supported_efforts=["high", "medium", "low"],
            max_effort="high",
        ),
        CatalogModelItem(
            id="google/gemini-helium",
            name="Google: Gemini Helium",
            provider="openrouter",
            modality="reasoning",
            description="Low-latency Gemini 4 family model with minimal-to-xhigh reasoning.",
            context_length=1_048_576,
            max_output_tokens=65_536,
            input_cost_per_1m=1.50,
            output_cost_per_1m=7.50,
            pricing_summary="$1.50/$7.50 /1M",
            supports_reasoning=True,
            supported_efforts=["xhigh", "high", "medium", "low", "minimal"],
            max_effort="xhigh",
        ),
        CatalogModelItem(
            id="anthropic/claude-opus-5.6",
            name="Anthropic: Claude Opus 5.6",
            provider="openrouter",
            modality="reasoning",
            description="Anthropic flagship model supporting max reasoning effort on OpenRouter.",
            context_length=1_000_000,
            max_output_tokens=65_536,
            supports_reasoning=True,
            supported_efforts=["max", "xhigh", "high", "medium", "low"],
            max_effort="max",
        ),
        CatalogModelItem(
            id="anthropic/claude-sonnet-5.6",
            name="Anthropic: Claude Sonnet 5.6",
            provider="openrouter",
            modality="reasoning",
            description="Balanced Anthropic reasoning model supporting max effort.",
            context_length=1_000_000,
            max_output_tokens=65_536,
            supports_reasoning=True,
            supported_efforts=["max", "xhigh", "high", "medium", "low"],
            max_effort="max",
        ),
    ]
    images = [
        CatalogModelItem(
            id=DEFAULT_OPENROUTER_IMAGE,
            name="Google: Nano Banana 3",
            provider="openrouter",
            modality="image",
            description="Latest Google native raster image generator (1K-8K, transparent PNG).",
            pricing_summary="~$0.025 / 1K",
            supported_resolutions=["1K", "2K", "4K", "8K"],
            supported_aspect_ratios=list(_NB3_ASPECT_RATIOS),
            supported_backgrounds=list(_BG_SUPPORTED_VALUES),
            supported_output_formats=list(_DEFAULT_IMAGE_OUTPUT_FORMATS),
            supports_seed=False,
            supports_negative_prompt=False,
            recommended=True,
        ),
        CatalogModelItem(
            id="google/gemini-nano-banana-2.1",
            name="Google: Nano Banana 2.1",
            provider="openrouter",
            modality="image",
            description="High-speed Google image model (1K-4K).",
            pricing_summary="~$0.025 / 1K",
            supported_resolutions=["1K", "2K", "4K"],
            supported_aspect_ratios=["16:9", "1:1", "9:16", "4:5", "3:4", "4:3"],
            supported_backgrounds=[],
            supported_output_formats=list(_DEFAULT_IMAGE_OUTPUT_FORMATS),
            supports_seed=False,
            supports_negative_prompt=False,
        ),
        CatalogModelItem(
            id="google/gemini-3.1-flash-image",
            name="Google: Nano Banana 2 (Gemini 3.1 Flash Image)",
            provider="openrouter",
            modality="image",
            description="Fast Flash image generation model.",
            pricing_summary="~$0.02 / 1K",
            supported_resolutions=["512", "1K", "2K", "4K"],
            supported_aspect_ratios=["16:9", "1:1", "9:16", "4:5"],
            supported_backgrounds=[],
            supported_output_formats=list(_DEFAULT_IMAGE_OUTPUT_FORMATS),
            supports_seed=False,
            supports_negative_prompt=False,
        ),
    ]
    videos = [
        CatalogModelItem(
            id=DEFAULT_OPENROUTER_VIDEO,
            name="Google: Gemini Omni 1.2 Flash",
            provider="openrouter",
            modality="video",
            description="Latest Google native multimodal video model (3-15s, native audio).",
            pricing_summary="$0.07/s (720p w/ audio)",
            supported_resolutions=["360p", "720p", "1080p", "4K"],
            supported_aspect_ratios=["16:9", "9:16"],
            supported_durations=list(range(3, 16)),
            supported_output_formats=["mp4"],
            supported_fps=[24],
            has_native_audio=True,
            supports_audio_toggle=False,
            supports_seed=True,
            supports_negative_prompt=False,
            recommended=True,
        ),
        CatalogModelItem(
            id="google/gemini-omni-1.1-flash",
            name="Google: Gemini Omni 1.1 Flash",
            provider="openrouter",
            modality="video",
            description="Google native multimodal video model (3-10s, native audio).",
            pricing_summary="$0.07/s (720p w/ audio)",
            supported_resolutions=["360p", "720p", "1080p", "4K"],
            supported_aspect_ratios=["16:9", "9:16"],
            supported_durations=list(range(3, 11)),
            supported_output_formats=["mp4"],
            supported_fps=[24],
            has_native_audio=True,
            supports_audio_toggle=False,
            supports_seed=True,
            supports_negative_prompt=False,
        ),
        CatalogModelItem(
            id="google/veo-3.1-fast",
            name="Google: Veo 3.1 Fast",
            provider="openrouter",
            modality="video",
            description="Google Veo 3.1 Fast (4/6/8s, optional audio).",
            pricing_summary="$0.08/s (720p silent)",
            supported_resolutions=["720p", "1080p", "4K"],
            supported_aspect_ratios=["16:9", "9:16"],
            supported_durations=[4, 6, 8],
            supported_output_formats=["mp4"],
            supported_fps=[24],
            has_native_audio=True,
            supports_audio_toggle=True,
            supports_seed=True,
            supports_negative_prompt=True,
        ),
        CatalogModelItem(
            id="google/veo-3.1-lite",
            name="Google: Veo 3.1 Lite",
            provider="openrouter",
            modality="video",
            description="Budget Google Veo 3.1 Lite (4/6/8s, optional audio).",
            pricing_summary="$0.03/s (720p silent)",
            supported_resolutions=["720p", "1080p"],
            supported_aspect_ratios=["16:9", "9:16"],
            supported_durations=[4, 6, 8],
            supported_output_formats=["mp4"],
            supported_fps=[24],
            has_native_audio=True,
            supports_audio_toggle=True,
            supports_seed=True,
            supports_negative_prompt=True,
        ),
    ]
    return ProviderModelCatalog(
        provider="openrouter",
        fetched_at=_utc_now_iso(),
        from_cache=False,
        live=False,
        defaults=CatalogDefaults(
            reasoning=DEFAULT_OPENROUTER_REASONING,
            image=DEFAULT_OPENROUTER_IMAGE,
            video=DEFAULT_OPENROUTER_VIDEO,
            thinking_level="max",
        ),
        reasoning=reasoning,
        image=images,
        video=videos,
    )


def _curated_gemini_catalog() -> ProviderModelCatalog:
    """Rich verified offline fallback catalog for Direct Google Gemini API."""
    reasoning = [
        CatalogModelItem(
            id=DEFAULT_GEMINI_REASONING,
            name="Gemini 4 Neon",
            provider="gemini",
            modality="reasoning",
            description="Direct Google Gemini API flagship reasoning model (xhigh max).",
            context_length=1_048_576,
            max_output_tokens=65_536,
            input_cost_per_1m=3.00,
            output_cost_per_1m=15.00,
            pricing_summary="$3.00/$15.00 /1M",
            supports_reasoning=True,
            supported_efforts=["xhigh", "high", "medium", "low"],
            max_effort="xhigh",
            recommended=True,
        ),
        CatalogModelItem(
            id="gemini-4-hydrogen",
            name="Gemini 4 Hydrogen",
            provider="gemini",
            modality="reasoning",
            description="Direct Gemini 4 fast reasoning model supporting xhigh.",
            context_length=1_048_576,
            max_output_tokens=65_536,
            input_cost_per_1m=1.50,
            output_cost_per_1m=7.50,
            pricing_summary="$1.50/$7.50 /1M",
            supports_reasoning=True,
            supported_efforts=["xhigh", "high", "medium", "low"],
            max_effort="xhigh",
        ),
        CatalogModelItem(
            id="gemini-4-carbon",
            name="Gemini 4 Carbon",
            provider="gemini",
            modality="reasoning",
            description="Direct Gemini 4 Carbon reasoning model.",
            context_length=1_048_576,
            max_output_tokens=32_768,
            input_cost_per_1m=4.00,
            output_cost_per_1m=20.00,
            pricing_summary="$4.00/$20.00 /1M",
            supports_reasoning=True,
            supported_efforts=["high", "medium", "low"],
            max_effort="high",
        ),
        CatalogModelItem(
            id="gemini-4-helium",
            name="Gemini 4 Helium",
            provider="gemini",
            modality="reasoning",
            description="Direct Gemini 4 Helium low-latency reasoning model.",
            context_length=1_048_576,
            max_output_tokens=65_536,
            input_cost_per_1m=1.50,
            output_cost_per_1m=7.50,
            pricing_summary="$1.50/$7.50 /1M",
            supports_reasoning=True,
            supported_efforts=["high", "medium", "low", "minimal"],
            max_effort="high",
        ),
        CatalogModelItem(
            id="gemini-3.8-flash",
            name="Gemini 3.8 Flash",
            provider="gemini",
            modality="reasoning",
            description="Direct Gemini 3.8 Flash multimodal model.",
            context_length=1_048_576,
            max_output_tokens=65_536,
            input_cost_per_1m=0.825,
            output_cost_per_1m=4.125,
            pricing_summary="$0.83/$4.13 /1M",
            supports_reasoning=True,
            supported_efforts=["high", "medium", "low"],
            max_effort="high",
        ),
    ]
    images = [
        CatalogModelItem(
            id=DEFAULT_GEMINI_IMAGE,
            name="Nano Banana 3",
            provider="gemini",
            modality="image",
            description="Direct Gemini API native image generation (1K-8K, transparent PNG).",
            context_length=131_072,
            max_output_tokens=65_536,
            pricing_summary="~$0.025 / 1K",
            supported_resolutions=["1K", "2K", "4K", "8K"],
            supported_aspect_ratios=list(_NB3_ASPECT_RATIOS),
            supported_backgrounds=list(_BG_SUPPORTED_VALUES),
            supported_output_formats=list(_DEFAULT_IMAGE_OUTPUT_FORMATS),
            supports_seed=False,
            supports_negative_prompt=False,
            recommended=True,
        ),
        CatalogModelItem(
            id="gemini-nano-banana-2.1",
            name="Nano Banana 2.1",
            provider="gemini",
            modality="image",
            description="Direct Gemini Nano Banana 2.1 image generation.",
            context_length=65_536,
            max_output_tokens=65_536,
            pricing_summary="~$0.025 / 1K",
            supported_resolutions=["1K", "2K", "4K"],
            supported_aspect_ratios=["16:9", "1:1", "9:16", "4:5", "3:4", "4:3"],
            supported_backgrounds=[],
            supported_output_formats=list(_DEFAULT_IMAGE_OUTPUT_FORMATS),
            supports_seed=False,
            supports_negative_prompt=False,
        ),
        CatalogModelItem(
            id="gemini-3.1-flash-image",
            name="Nano Banana 2",
            provider="gemini",
            modality="image",
            description="Direct Gemini 3.1 Flash Image model.",
            context_length=65_536,
            max_output_tokens=65_536,
            pricing_summary="~$0.02 / 1K",
            supported_resolutions=["512", "1K", "2K", "4K"],
            supported_aspect_ratios=["16:9", "1:1", "9:16", "4:5"],
            supported_backgrounds=[],
            supported_output_formats=list(_DEFAULT_IMAGE_OUTPUT_FORMATS),
            supports_seed=False,
            supports_negative_prompt=False,
        ),
    ]
    videos = [
        CatalogModelItem(
            id=DEFAULT_GEMINI_VIDEO,
            name="Gemini Omni 1.2 Flash",
            provider="gemini",
            modality="video",
            description="Direct Gemini Interactions API native video model (3-15s, native audio).",
            context_length=131_072,
            max_output_tokens=65_536,
            pricing_summary="$0.07/s (720p w/ audio)",
            supported_resolutions=["360p", "720p", "1080p", "4K"],
            supported_aspect_ratios=["16:9", "9:16"],
            supported_durations=list(range(3, 16)),
            supported_output_formats=["mp4"],
            supported_fps=[24],
            has_native_audio=True,
            supports_audio_toggle=False,
            supports_seed=False,
            supports_negative_prompt=False,
            recommended=True,
        ),
        CatalogModelItem(
            id="gemini-omni-1.1-flash",
            name="Gemini Omni 1.1 Flash",
            provider="gemini",
            modality="video",
            description="Direct Gemini Omni 1.1 Flash video model (3-10s, native audio).",
            context_length=131_072,
            max_output_tokens=65_536,
            pricing_summary="$0.07/s (720p w/ audio)",
            supported_resolutions=["360p", "720p", "1080p", "4K"],
            supported_aspect_ratios=["16:9", "9:16"],
            supported_durations=list(range(3, 11)),
            supported_output_formats=["mp4"],
            supported_fps=[24],
            has_native_audio=True,
            supports_audio_toggle=False,
            supports_seed=False,
            supports_negative_prompt=False,
        ),
    ]
    return ProviderModelCatalog(
        provider="gemini",
        fetched_at=_utc_now_iso(),
        from_cache=False,
        live=False,
        defaults=CatalogDefaults(
            reasoning=DEFAULT_GEMINI_REASONING,
            image=DEFAULT_GEMINI_IMAGE,
            video=DEFAULT_GEMINI_VIDEO,
            thinking_level="max",
        ),
        reasoning=reasoning,
        image=images,
        video=videos,
    )


def _parse_openrouter_reasoning(items: list[dict[str, Any]]) -> list[CatalogModelItem]:
    out: list[CatalogModelItem] = []
    for raw in items:
        mid = str(raw.get("id") or "").strip()
        if not mid or ":batch" in mid:
            continue
        arch = raw.get("architecture") or {}
        out_mods = arch.get("output_modalities") or []
        if out_mods and "text" not in out_mods:
            continue

        pricing = raw.get("pricing") or {}
        p_in = _safe_float(pricing.get("prompt"))
        p_out = _safe_float(pricing.get("completion"))
        in_1m = round(p_in * 1_000_000, 4) if p_in is not None else None
        out_1m = round(p_out * 1_000_000, 4) if p_out is not None else None

        reasoning_meta = raw.get("reasoning") or {}
        supported_params = raw.get("supported_parameters") or []
        raw_efforts = reasoning_meta.get("supported_efforts") or []
        efforts = [str(e).lower() for e in raw_efforts if str(e).lower() in _EFFORT_RANK]
        supports_reasoning = bool(efforts or "reasoning" in supported_params)
        top_provider = raw.get("top_provider") or {}
        max_out_raw = top_provider.get("max_completion_tokens")
        max_out = int(max_out_raw) if isinstance(max_out_raw, int) and max_out_raw > 0 else None
        ctx_raw = raw.get("context_length")
        ctx = int(ctx_raw) if isinstance(ctx_raw, int) and ctx_raw > 0 else None
        created_raw = raw.get("created")
        created = int(created_raw) if isinstance(created_raw, int) else None

        out.append(
            CatalogModelItem(
                id=mid,
                name=str(raw.get("name") or mid),
                provider="openrouter",
                modality="reasoning",
                description=str(raw.get("description") or "")[:240],
                created=created,
                context_length=ctx,
                max_output_tokens=max_out,
                input_cost_per_1m=in_1m,
                output_cost_per_1m=out_1m,
                pricing_summary=_fmt_price_per_1m(in_1m, out_1m),
                supports_reasoning=supports_reasoning,
                supported_efforts=efforts,
                max_effort=highest_effort(efforts),
                recommended=(mid == DEFAULT_OPENROUTER_REASONING),
            )
        )

    out.sort(
        key=lambda m: (
            0 if m.recommended else 1,
            0 if m.supports_reasoning else 1,
            -(m.created or 0),
            m.id,
        )
    )
    return out


def _extract_param_values(spec: object) -> list[str]:
    """Extract string enum values from an OpenRouter parameter descriptor."""
    if isinstance(spec, dict):
        vals = spec.get("values")
        if isinstance(vals, list):
            return [str(v) for v in vals if str(v).strip()]
    if isinstance(spec, list):
        return [str(v) for v in spec if str(v).strip()]
    return []


def _collect_video_param_names(raw: dict[str, Any]) -> set[str]:
    """Collect declared parameter and passthrough names from a video model record."""
    names: set[str] = set()
    sp = raw.get("supported_parameters")
    if isinstance(sp, dict):
        names.update(str(k) for k, v in sp.items() if v)
    elif isinstance(sp, list):
        names.update(str(k) for k in sp if k)

    out_mods = raw.get("output_modalities")
    if isinstance(out_mods, list):
        for entry in out_mods:
            if not isinstance(entry, dict):
                continue
            mod_sp = entry.get("supported_parameters")
            if isinstance(mod_sp, dict):
                names.update(str(k) for k, v in mod_sp.items() if v)
            elif isinstance(mod_sp, list):
                names.update(str(k) for k in mod_sp if k)

    passthrough = raw.get("allowed_passthrough_parameters")
    if isinstance(passthrough, list):
        names.update(str(k) for k in passthrough if k)
    return names


def _parse_openrouter_images(items: list[dict[str, Any]]) -> list[CatalogModelItem]:
    out: list[CatalogModelItem] = []
    for raw in items:
        mid = str(raw.get("id") or "").strip()
        if not mid or ":batch" in mid:
            continue
        sp = raw.get("supported_parameters")
        sp_dict = sp if isinstance(sp, dict) else {}
        res_vals = _extract_param_values(sp_dict.get("resolution"))
        ar_vals = _extract_param_values(sp_dict.get("aspect_ratio"))
        bg_spec = sp_dict.get("background")
        bg_vals = _extract_param_values(bg_spec)
        if not bg_vals and bg_spec is True:
            bg_vals = list(_BG_SUPPORTED_VALUES)
        fmt_vals = [v.lower() for v in _extract_param_values(sp_dict.get("output_format"))]
        out_formats = list(_DEFAULT_IMAGE_OUTPUT_FORMATS)
        for fmt in fmt_vals:
            norm = "jpeg" if fmt == "jpg" else fmt
            if norm not in out_formats:
                out_formats.append(norm)
        passthrough = raw.get("allowed_passthrough_parameters") or []
        passthrough_lower = {str(p).lower() for p in passthrough if p}
        supports_seed = bool(sp_dict.get("seed"))
        supports_neg = bool(sp_dict.get("negative_prompt")) or bool(
            passthrough_lower & {"negative_prompt", "negativeprompt"}
        )
        created_raw = raw.get("created")
        created = int(created_raw) if isinstance(created_raw, int) else None
        out.append(
            CatalogModelItem(
                id=mid,
                name=str(raw.get("name") or mid),
                provider="openrouter",
                modality="image",
                description=str(raw.get("description") or "")[:240],
                created=created,
                pricing_summary="~$0.025 / 1K" if "nano-banana" in mid else "",
                supported_resolutions=res_vals,
                supported_aspect_ratios=ar_vals,
                supported_backgrounds=bg_vals,
                supported_output_formats=out_formats,
                supports_seed=supports_seed,
                supports_negative_prompt=supports_neg,
                recommended=(mid == DEFAULT_OPENROUTER_IMAGE),
            )
        )
    out.sort(key=lambda m: (0 if m.recommended else 1, -(m.created or 0), m.id))
    return out


def _parse_openrouter_videos(items: list[dict[str, Any]]) -> list[CatalogModelItem]:
    out: list[CatalogModelItem] = []
    for raw in items:
        mid = str(raw.get("id") or "").strip()
        if not mid:
            continue
        lower_mid = mid.lower()
        res_vals = [str(v) for v in (raw.get("supported_resolutions") or [])]
        ar_vals = [str(v) for v in (raw.get("supported_aspect_ratios") or [])]
        dur_vals: list[int] = []
        for raw_d in raw.get("supported_durations") or []:
            if isinstance(raw_d, bool):
                continue
            try:
                parsed_d = int(raw_d)
            except TypeError, ValueError:
                continue
            if parsed_d > 0:
                dur_vals.append(parsed_d)
        skus = raw.get("pricing_skus") or {}
        rate_720 = (
            _safe_float(skus.get("duration_seconds_with_audio_720p"))
            or _safe_float(skus.get("duration_seconds_without_audio_720p"))
            or _safe_float(skus.get("duration_seconds_with_audio"))
            or _safe_float(skus.get("duration_seconds_without_audio"))
        )
        param_names = _collect_video_param_names(raw)
        param_names_lower = {p.lower() for p in param_names}
        is_omni = "gemini-omni" in lower_mid
        has_audio = bool(raw.get("generate_audio")) or "generate_audio" in param_names_lower
        supports_audio_toggle = (not is_omni) and (
            "generate_audio" in param_names_lower
            or any(tok in lower_mid for tok in _VIDEO_AUDIO_TOGGLE_TOKENS)
        )
        supports_seed = (
            bool(raw.get("seed"))
            or "seed" in param_names_lower
            or is_omni
            or "veo-3.1" in lower_mid
        )
        supports_neg = bool(param_names_lower & {"negative_prompt", "negativeprompt"}) or (
            "veo-3.1" in lower_mid
        )
        price_summary = (
            f"${rate_720:.3f}/s" + (" (w/ audio)" if has_audio and "omni" in lower_mid else "")
            if rate_720 is not None
            else ""
        )
        created_raw = raw.get("created")
        created = int(created_raw) if isinstance(created_raw, int) else None
        out.append(
            CatalogModelItem(
                id=mid,
                name=str(raw.get("name") or mid),
                provider="openrouter",
                modality="video",
                description=str(raw.get("description") or "")[:240],
                created=created,
                pricing_summary=price_summary,
                supported_resolutions=res_vals,
                supported_aspect_ratios=ar_vals,
                supported_durations=sorted(dur_vals),
                supported_output_formats=["mp4"],
                supported_fps=[24],
                has_native_audio=has_audio,
                supports_audio_toggle=supports_audio_toggle,
                supports_seed=supports_seed,
                supports_negative_prompt=supports_neg,
                recommended=(mid == DEFAULT_OPENROUTER_VIDEO),
            )
        )
    out.sort(key=lambda m: (0 if m.recommended else 1, -(m.created or 0), m.id))
    return out


def _parse_gemini_models(
    items: list[dict[str, Any]],
) -> tuple[list[CatalogModelItem], list[CatalogModelItem], list[CatalogModelItem]]:
    reasoning: list[CatalogModelItem] = []
    images: list[CatalogModelItem] = []
    videos: list[CatalogModelItem] = []

    skip_tokens = (
        "tts",
        "transcribe",
        "embedding",
        "live",
        "lyria",
        "robotics",
        "computer-use",
        "decision",
        "genie",
        "antigravity",
        "deep-research",
        "aqa",
        "gemma",
    )

    for raw in items:
        full_name = str(raw.get("name") or "").strip()
        bare = full_name.removeprefix("models/")
        if not bare:
            continue
        methods = raw.get("supportedGenerationMethods") or []
        if "generateContent" not in methods:
            continue
        lower = bare.lower()
        if any(tok in lower for tok in skip_tokens):
            continue

        display = str(raw.get("displayName") or bare)
        desc = str(raw.get("description") or "")[:240]
        in_lim = raw.get("inputTokenLimit")
        out_lim = raw.get("outputTokenLimit")
        ctx = int(in_lim) if isinstance(in_lim, int) and in_lim > 0 else None
        max_out = int(out_lim) if isinstance(out_lim, int) and out_lim > 0 else None

        if "nano-banana" in lower or "-image" in lower:
            is_nb3 = "nano-banana-3" in lower
            res = ["1K", "2K", "4K", "8K"] if is_nb3 else ["1K", "2K", "4K"]
            ratios = (
                list(_NB3_ASPECT_RATIOS) if is_nb3 else ["16:9", "1:1", "9:16", "4:5", "3:4", "4:3"]
            )
            images.append(
                CatalogModelItem(
                    id=bare,
                    name=display,
                    provider="gemini",
                    modality="image",
                    description=desc,
                    context_length=ctx,
                    max_output_tokens=max_out,
                    pricing_summary="~$0.025 / 1K",
                    supported_resolutions=res,
                    supported_aspect_ratios=ratios,
                    supported_backgrounds=list(_BG_SUPPORTED_VALUES) if is_nb3 else [],
                    supported_output_formats=list(_DEFAULT_IMAGE_OUTPUT_FORMATS),
                    supports_seed=False,
                    supports_negative_prompt=False,
                    recommended=(bare == DEFAULT_GEMINI_IMAGE),
                )
            )
            continue

        if "omni" in lower:
            max_dur = 15 if "1.2" in lower else 10
            videos.append(
                CatalogModelItem(
                    id=bare,
                    name=display,
                    provider="gemini",
                    modality="video",
                    description=desc,
                    context_length=ctx,
                    max_output_tokens=max_out,
                    pricing_summary="$0.07/s (720p w/ audio)",
                    supported_resolutions=["360p", "720p", "1080p", "4K"],
                    supported_aspect_ratios=["16:9", "9:16"],
                    supported_durations=list(range(3, max_dur + 1)),
                    supported_output_formats=["mp4"],
                    supported_fps=[24],
                    has_native_audio=True,
                    supports_audio_toggle=False,
                    supports_seed=False,
                    supports_negative_prompt=False,
                    recommended=(bare == DEFAULT_GEMINI_VIDEO),
                )
            )
            continue

        if lower.startswith("gemini-"):
            efforts = list(known_supported_efforts(bare, provider="gemini"))
            in_1m, out_1m = _GEMINI_TOKEN_PRICING_PER_1M.get(bare, (None, None))
            reasoning.append(
                CatalogModelItem(
                    id=bare,
                    name=display,
                    provider="gemini",
                    modality="reasoning",
                    description=desc,
                    context_length=ctx,
                    max_output_tokens=max_out,
                    input_cost_per_1m=in_1m,
                    output_cost_per_1m=out_1m,
                    pricing_summary=_fmt_price_per_1m(in_1m, out_1m),
                    supports_reasoning=bool(raw.get("thinking", True)),
                    supported_efforts=efforts,
                    max_effort=highest_effort(efforts),
                    recommended=(bare == DEFAULT_GEMINI_REASONING),
                )
            )

    def _gemini_rank(item: CatalogModelItem) -> tuple[int, int, str]:
        rec = 0 if item.recommended else 1
        gen = 0 if "gemini-4" in item.id else (1 if "gemini-3" in item.id else 2)
        return (rec, gen, item.id)

    reasoning.sort(key=_gemini_rank)
    images.sort(key=lambda m: (0 if m.recommended else 1, m.id))
    videos.sort(key=lambda m: (0 if m.recommended else 1, m.id))
    return reasoning, images, videos


class ModelCatalogService:
    """Async cached catalog fetcher for OpenRouter and Direct Google Gemini API."""

    def __init__(
        self,
        *,
        ttl_seconds: float = 300.0,
        client: httpx.AsyncClient | None = None,
        gemini_api_key: str | None = None,
        openrouter_api_key: str | None = None,
        timeout_s: float = 15.0,
    ) -> None:
        """Initialise the model catalog service."""
        self._ttl_seconds = max(1.0, float(ttl_seconds))
        self._client = client
        self._gemini_api_key = gemini_api_key
        self._openrouter_api_key = openrouter_api_key
        self._timeout_s = timeout_s
        self._cache: dict[LLMProvider, tuple[float, ProviderModelCatalog]] = {}

    def clear_cache(self) -> None:
        """Evict all cached provider catalogs."""
        self._cache.clear()

    def _resolve_gemini_key(self) -> str | None:
        for raw in (
            self._gemini_api_key or "",
            os.environ.get("OPENXAGENT_GEMINI_API_KEY", ""),  # noqa: TID251
            os.environ.get("PRED17_GEMINI_API_KEY", ""),  # noqa: TID251
            os.environ.get("GEMINI_API_KEY", ""),  # noqa: TID251
            os.environ.get("GOOGLE_API_KEY", ""),  # noqa: TID251
        ):
            val = raw.strip()
            if val:
                return val
        return None

    async def get_catalog(
        self,
        provider: LLMProvider = "openrouter",
        *,
        refresh: bool = False,
    ) -> ProviderModelCatalog:
        """Return live (cached) or offline fallback model catalog for *provider*."""
        now = time.monotonic()
        if not refresh and provider in self._cache:
            cached_at, catalog = self._cache[provider]
            if (now - cached_at) < self._ttl_seconds:
                return catalog.model_copy(update={"from_cache": True})

        if provider == "gemini":
            catalog = await self._fetch_gemini_catalog()
        else:
            catalog = await self._fetch_openrouter_catalog()

        self._cache[provider] = (now, catalog)
        return catalog

    async def _fetch_openrouter_catalog(self) -> ProviderModelCatalog:
        owns_client = self._client is None
        client = self._client or httpx.AsyncClient(
            timeout=httpx.Timeout(self._timeout_s),
            follow_redirects=False,
        )
        headers: dict[str, str] = {}
        or_key = (
            self._openrouter_api_key
            or os.environ.get("OPENXAGENT_OPENROUTER_API_KEY", "")  # noqa: TID251
            or os.environ.get("PRED17_OPENROUTER_API_KEY", "")  # noqa: TID251
            or os.environ.get("OPENROUTER_API_KEY", "")  # noqa: TID251
        ).strip()
        if or_key:
            headers["Authorization"] = f"Bearer {or_key}"

        try:
            r_text, r_img, r_vid = await asyncio.gather(
                client.get(OPENROUTER_MODELS_URL, headers=headers),
                client.get(OPENROUTER_IMAGE_MODELS_URL, headers=headers),
                client.get(OPENROUTER_VIDEO_MODELS_URL, headers=headers),
            )
            r_text.raise_for_status()
            r_img.raise_for_status()
            r_vid.raise_for_status()
            text_data = (r_text.json() or {}).get("data") or []
            img_data = (r_img.json() or {}).get("data") or []
            vid_data = (r_vid.json() or {}).get("data") or []
            reasoning = _parse_openrouter_reasoning(text_data)
            images = _parse_openrouter_images(img_data)
            videos = _parse_openrouter_videos(vid_data)
            if not reasoning and not images and not videos:
                return _curated_openrouter_catalog()
            return ProviderModelCatalog(
                provider="openrouter",
                fetched_at=_utc_now_iso(),
                from_cache=False,
                live=True,
                defaults=CatalogDefaults(
                    reasoning=DEFAULT_OPENROUTER_REASONING,
                    image=DEFAULT_OPENROUTER_IMAGE,
                    video=DEFAULT_OPENROUTER_VIDEO,
                    thinking_level="max",
                ),
                reasoning=reasoning,
                image=images,
                video=videos,
            )
        except Exception as exc:
            logger.debug("openrouter_catalog_fallback", error=str(exc))
            return _curated_openrouter_catalog()
        finally:
            if owns_client:
                await client.aclose()

    async def _fetch_gemini_catalog(self) -> ProviderModelCatalog:
        api_key = self._resolve_gemini_key()
        if not api_key:
            return _curated_gemini_catalog()

        owns_client = self._client is None
        client = self._client or httpx.AsyncClient(
            timeout=httpx.Timeout(self._timeout_s),
            follow_redirects=False,
        )
        try:
            all_models: list[dict[str, Any]] = []
            page_token = ""  # nosec B105
            for _ in range(5):
                params: dict[str, str] = {"pageSize": "1000"}
                if page_token:
                    params["pageToken"] = page_token
                resp = await client.get(
                    GEMINI_MODELS_URL,
                    headers={"x-goog-api-key": api_key},
                    params=params,
                )
                resp.raise_for_status()
                body = resp.json() or {}
                all_models.extend(body.get("models") or [])
                page_token = str(body.get("nextPageToken") or "")
                if not page_token:
                    break

            reasoning, images, videos = _parse_gemini_models(all_models)
            if not reasoning and not images and not videos:
                return _curated_gemini_catalog()
            return ProviderModelCatalog(
                provider="gemini",
                fetched_at=_utc_now_iso(),
                from_cache=False,
                live=True,
                defaults=CatalogDefaults(
                    reasoning=DEFAULT_GEMINI_REASONING,
                    image=DEFAULT_GEMINI_IMAGE,
                    video=DEFAULT_GEMINI_VIDEO,
                    thinking_level="max",
                ),
                reasoning=reasoning,
                image=images,
                video=videos,
            )
        except Exception as exc:
            logger.debug("gemini_catalog_fallback", error=str(exc))
            return _curated_gemini_catalog()
        finally:
            if owns_client:
                await client.aclose()

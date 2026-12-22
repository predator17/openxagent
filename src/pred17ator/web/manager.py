"""Async campaign orchestration, durable SQLite state, and backend service wiring."""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator, Awaitable, Callable, Mapping
from contextlib import suppress
from datetime import UTC, datetime
import hmac
import importlib
import inspect
import json
import math
import os
from pathlib import Path
import platform
import re
import secrets
import time
from typing import TYPE_CHECKING, Protocol, cast
from uuid import UUID, uuid4

import aiosqlite
from langgraph.types import Command
import structlog

if TYPE_CHECKING:
    import httpx

    from pred17ator.graph.state import GraphState
    from pred17ator.llm.gateway import LLMGateway

from pred17ator.config.models import CostConfig
from pred17ator.models.activity import ActivityEvent, ActivityKind, activity_scope
from pred17ator.models.base import TraceMetadata
from pred17ator.models.errors import BudgetExceededError
from pred17ator.models.publisher import PublishReceipt, PublishRequest
from pred17ator.models.safety import SafetyFlag, SafetyOutput
from pred17ator.models.tools import PublisherInput
from pred17ator.models.user import HumanCheckpointDecision, UserFeedback
from pred17ator.models.visual import VisualAsset, VisualOutput
from pred17ator.models.writer import WriterOutput, XThreadAdaptation
from pred17ator.observability.cost import CostTracker
from pred17ator.tools.notifications import generate_hmac_token, verify_hmac_token
from pred17ator.tools.publishing.x_oauth import (
    DEFAULT_X_OAUTH2_SCOPES,
    DEFAULT_X_OAUTH2_SCOPES_NO_MEDIA,
    XOAuth2TokenRecord,
    XOAuthConfigurationError as XOAuthConfigurationError,  # noqa: PLC0414
    XTokenStore,
    _resolve_http_proxy,
    build_authorize_url,
    exchange_code_for_tokens,
    generate_pkce_pair,
    get_oauth2_client_credentials,
    has_x_write_credentials,
    missing_oauth1_env_vars,
    resolve_x_oauth2_redirect_uri,
    resolve_x_token_store_path,
    validate_loopback_redirect_uri,
    verify_x_credentials,
)
from pred17ator.web.schemas import (
    DEFAULT_BUDGET_CAP_USD,
    DEFAULT_GROK_X_SEARCH_MODEL,
    DEFAULT_IMAGE_MODEL,
    DEFAULT_PROVIDER,
    DEFAULT_REASONING_MODEL,
    DEFAULT_THINKING_LEVEL,
    DEFAULT_VIDEO_DURATION_S,
    DEFAULT_VIDEO_MODEL,
    DEFAULT_VIDEO_RESOLUTION,
    RESUMABLE_STATUSES,
    THINKING_LEVELS,
    X_POST_CHAR_LIMIT,
    ActivityLogItem,
    ActivityStreamEvent,
    BudgetCallItem,
    BudgetResponse,
    CampaignConfig,
    CampaignCostDetail,
    CampaignDetail,
    CampaignListResponse,
    CampaignStatus,
    CampaignSummary,
    CatalogDefaultsInfo,
    CatalogModelItem,
    CitationItem,
    CreateCampaignRequest,
    CreateCampaignResponse,
    CriticDetail,
    DeleteCampaignResponse,
    DraftHistoryItem,
    DraftSource,
    EventType,
    HealthResponse,
    HmacDecisionResponse,
    InterruptDetail,
    InterruptKind,
    MediaAssetItem,
    ModelsInfo,
    PatchThreadRequest,
    PipelineEventItem,
    PolishRequest,
    ProviderModelsResponse,
    ProviderName,
    ProvidersStatusInfo,
    ProviderStatusInfo,
    PublishCampaignRequest,
    PublishReceiptItem,
    RegenerateMediaRequest,
    RegenerateMediaResponse,
    ResumeCampaignRequest,
    ReviewRequest,
    RubricDimensionItem,
    SafetyDetail,
    SafetyFlagItem,
    ScoutSignalItem,
    SelectTopicRequest,
    StreamFrame,
    ThinkingLevel,
    TopicAlternativeItem,
    XAuthHost,
    XAuthMode,
    XConnectionStatusResponse,
    XOAuthDisconnectResponse,
    XOAuthStartResponse,
    XSaveCredentialsRequest,
    XSearchBackendStatus,
    XThreadDetail,
    XVerifyResponse,
    default_models_for_provider,
    utc_now_iso,
)

logger = structlog.get_logger(__name__)

_DEFAULT_IMAGE_ESTIMATE_USD = 0.025
_IMAGE_RESOLUTION_ESTIMATE_USD: dict[str, float] = {
    "512": 0.015,
    "0.5K": 0.015,
    "1K": 0.025,
    "2K": 0.050,
    "4K": 0.080,
    "8K": 0.160,
}
_DEFAULT_VIDEO_ESTIMATE_USD = 0.278
_DEFAULT_POLISH_ESTIMATE_USD = 0.005
_OMNI_PER_SECOND_USD: dict[str, float] = {
    "360p": 0.023172,
    "480p": 0.040000,
    "720p": 0.069504,
    "1080p": 0.104256,
    "4K": 0.208512,
}
_NB3_ASPECT_RATIOS: list[str] = [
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
]
_COST_EPSILON = 1e-9
_ON_DEMAND_SAFETY_ALLOWANCE_USD = 0.15
_MIN_SAFETY_DESC_LEN = 5
_REVIEWABLE_STATUSES: frozenset[str] = (
    frozenset({"awaiting_review", "approved"}) | RESUMABLE_STATUSES
)
_TITLE_PREVIEW_LEN = 72
_MAX_STORED_EVENTS = 500
_MAX_ACTIVITY_LOG_ITEMS = 150
_MAX_LIVE_THINKING_CHARS = 24_000
_WS_QUEUE_MAXSIZE = 512
_X_OAUTH_STATE_TTL_S = 600.0
_X_OAUTH_MAX_PENDING = 64
_DEFAULT_X_CALLBACK_PRESETS: tuple[str, ...] = (
    "http://127.0.0.1:8000/api/x/oauth/callback",
    "http://localhost:8000/api/x/oauth/callback",
)
_INTERRUPTED_RESTART_MSG = "Interrupted by server restart — ready to resume from last checkpoint"
_REPO_ROOT = Path(__file__).resolve().parents[3]
_CREATE_CAMPAIGNS_TABLE_SQL = """
CREATE TABLE IF NOT EXISTS campaigns (
    thread_id TEXT PRIMARY KEY,
    demand TEXT NOT NULL,
    mode TEXT NOT NULL DEFAULT 'thread',
    status TEXT NOT NULL DEFAULT 'running',
    active_node TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    payload_json TEXT NOT NULL
);
"""


# ---------------------------------------------------------------------------
# Domain exceptions (mapped cleanly to HTTP statuses in routes.py)
# ---------------------------------------------------------------------------


class CampaignNotFoundError(Exception):
    """Raised when a requested campaign thread_id does not exist."""


class CampaignConflictError(Exception):
    """Raised when an operation is invalid for the campaign's current state."""


class CampaignValidationError(Exception):
    """Raised when user input violates domain rules (e.g. >280 chars on X)."""


class HmacVerificationError(Exception):
    """Raised when an HMAC approval/rejection signature is missing or invalid."""


class CampaignBudgetError(Exception):
    """Raised when the global or campaign OpenRouter budget cap is reached."""


class MediaGenerationError(Exception):
    """Raised when image or video generation fails upstream."""


class PublishExecutionError(Exception):
    """Raised when publishing to X fails or credentials are unconfigured."""

    def __init__(self, message: str, *, code: str = "publish_failed") -> None:
        """Initialise with a human-readable message and machine error code."""
        super().__init__(message)
        self.code = code


# ---------------------------------------------------------------------------
# Protocols for clean offline dependency injection
# ---------------------------------------------------------------------------


class CompiledGraphProtocol(Protocol):
    """Minimal LangGraph CompiledStateGraph interface consumed by CampaignManager."""

    def astream(
        self,
        input_data: object,
        config: dict[str, object] | None = None,
        *,
        stream_mode: str = "updates",
    ) -> AsyncIterator[dict[str, object]]:
        """Stream state updates and interrupt markers for a thread."""
        ...

    async def aget_state(self, config: dict[str, object]) -> object:
        """Return the latest LangGraph StateSnapshot for a thread."""
        ...


class ModelCatalogProtocol(Protocol):
    """Minimal catalog service interface consumed by ``CampaignManager``."""

    async def get_catalog(
        self,
        provider: ProviderName = "openrouter",
        *,
        refresh: bool = False,
    ) -> object:
        """Fetch reasoning, image, and video model entries for ``provider``."""
        ...


GraphFactory = Callable[
    [str, CampaignConfig, object],
    CompiledGraphProtocol | Awaitable[CompiledGraphProtocol],
]
PolishFn = Callable[[list[str], str, int | None, str], Awaitable[list[str]]]
MediaGeneratorFn = Callable[[RegenerateMediaRequest, str, Path], Awaitable[MediaAssetItem]]
XPublishFn = Callable[[CampaignDetail, bool, str], Awaitable[PublishReceiptItem]]
SafetyEvaluatorFn = Callable[[CampaignDetail], Awaitable[SafetyDetail | SafetyOutput]]
EnvStatusFn = Callable[[], tuple[bool, bool] | tuple[bool, bool, bool]]


# ---------------------------------------------------------------------------
# Helper utilities
# ---------------------------------------------------------------------------


def _build_x_callback_presets(configured_callback_url: str) -> list[str]:
    """Return deduplicated OAuth callback presets starting with *configured_callback_url*."""
    presets: list[str] = []
    for candidate in (configured_callback_url, *_DEFAULT_X_CALLBACK_PRESETS):
        cleaned = candidate.strip()
        if cleaned and cleaned not in presets:
            presets.append(cleaned)
    return presets


def _resolve_openrouter_key() -> str | None:
    """Resolve OpenRouter API key from environment without logging its value."""
    key = (os.getenv("PRED17_OPENROUTER_API_KEY") or os.getenv("OPENROUTER_API_KEY") or "").strip()
    return key or None


def _resolve_gemini_key() -> str | None:
    """Resolve Direct Google Gemini API key from environment without logging its value."""
    key = (
        os.getenv("PRED17_GEMINI_API_KEY")
        or os.getenv("GEMINI_API_KEY")
        or os.getenv("GOOGLE_API_KEY")
        or ""
    ).strip()
    return key or None


def _resolve_provider_api_key(provider: ProviderName) -> str | None:
    """Return the configured API key for ``provider``."""
    return _resolve_gemini_key() if provider == "gemini" else _resolve_openrouter_key()


def _default_env_status() -> tuple[bool, bool, bool]:
    """Detect OpenRouter, Direct Gemini, and X write credentials without reading secrets."""
    openrouter_ok = _resolve_openrouter_key() is not None
    gemini_ok = _resolve_gemini_key() is not None
    x_ok = has_x_write_credentials()
    return openrouter_ok, gemini_ok, x_ok


def _unpack_env_status(
    raw: tuple[bool, bool] | tuple[bool, bool, bool],
) -> tuple[bool, bool, bool]:
    """Normalize 2-tuple ``(openrouter, x)`` or 3-tuple ``(openrouter, gemini, x)``."""
    if len(raw) == 2:  # noqa: PLR2004
        openrouter_ok, x_ok = raw
        return openrouter_ok, False, x_ok
    return raw


def _estimate_video_usd(resolution: str | None, duration_s: int | None) -> float:
    """Estimate Google Omni 1.2 Flash clip cost from resolution and duration."""
    res = resolution or DEFAULT_VIDEO_RESOLUTION
    dur = duration_s if duration_s is not None else DEFAULT_VIDEO_DURATION_S
    rate = _OMNI_PER_SECOND_USD.get(res, _OMNI_PER_SECOND_USD[DEFAULT_VIDEO_RESOLUTION])
    return round(rate * max(3, min(30, dur)), 6)


def _curated_fallback_catalog(provider: ProviderName) -> ProviderModelsResponse:
    """Return curated offline model defaults when live provider metadata is unavailable."""
    def_reasoning, def_image, def_video = default_models_for_provider(provider)
    prefix = "" if provider == "gemini" else "google/"
    reasoning = [
        CatalogModelItem(
            id=f"{prefix}gemini-4-neon",
            name="Gemini 4 Neon",
            provider=provider,
            modality="reasoning",
            description="Google flagship reasoning model for X threads, critic, and safety.",
            context_length=1_048_576,
            max_output_tokens=65_536,
            input_cost_per_1m=3.0,
            output_cost_per_1m=15.0,
            pricing_summary="$3.00 / $15.00 per 1M",
            supports_reasoning=True,
            supported_efforts=["xhigh", "high", "medium", "low"],
            max_effort="xhigh",
            recommended=True,
        ),
        CatalogModelItem(
            id=f"{prefix}gemini-4-hydrogen",
            name="Gemini 4 Hydrogen",
            provider=provider,
            modality="reasoning",
            description="Fast high-efficiency Gemini 4 reasoning model.",
            context_length=1_048_576,
            max_output_tokens=65_536,
            input_cost_per_1m=1.5,
            output_cost_per_1m=7.5,
            pricing_summary="$1.50 / $7.50 per 1M",
            supports_reasoning=True,
            supported_efforts=["xhigh", "high", "medium", "low"],
            max_effort="xhigh",
            recommended=False,
        ),
        CatalogModelItem(
            id=f"{prefix}gemini-4-carbon",
            name="Gemini 4 Carbon",
            provider=provider,
            modality="reasoning",
            description="High-precision Gemini 4 reasoning model.",
            context_length=1_048_576,
            max_output_tokens=32_768,
            input_cost_per_1m=4.0,
            output_cost_per_1m=20.0,
            pricing_summary="$4.00 / $20.00 per 1M",
            supports_reasoning=True,
            supported_efforts=["high", "medium", "low"],
            max_effort="high",
            recommended=False,
        ),
    ]
    image = [
        CatalogModelItem(
            id=f"{prefix}gemini-nano-banana-3",
            name="Nano Banana 3",
            provider=provider,
            modality="image",
            description="Latest Google raster image generation model (1K-8K).",
            pricing_summary="~$0.025 / 1K image",
            supported_resolutions=["1K", "2K", "4K", "8K"],
            supported_aspect_ratios=list(_NB3_ASPECT_RATIOS),
            supported_backgrounds=["auto", "opaque", "transparent"],
            supported_output_formats=["png", "jpeg", "webp"],
            supports_seed=False,
            supports_negative_prompt=False,
            recommended=True,
        ),
    ]
    video = [
        CatalogModelItem(
            id=f"{prefix}gemini-omni-1.2-flash",
            name="Google Omni 1.2 Flash",
            provider=provider,
            modality="video",
            description="Latest Google Omni multimodal video model with native synchronized audio.",
            pricing_summary="$0.070/s @ 720p (~$0.28 / 4s)",
            supported_resolutions=["360p", "720p", "1080p", "4K"],
            supported_aspect_ratios=["16:9", "9:16"],
            supported_durations=list(range(3, 16)),
            supported_output_formats=["mp4"],
            supported_fps=[24],
            has_native_audio=True,
            supports_audio_toggle=False,
            supports_seed=(provider == "openrouter"),
            supports_negative_prompt=False,
            recommended=True,
        ),
    ]
    return ProviderModelsResponse(
        provider=provider,
        fetched_at=utc_now_iso(),
        from_cache=False,
        live=False,
        defaults=CatalogDefaultsInfo(
            reasoning=def_reasoning,
            image=def_image,
            video=def_video,
            thinking_level=DEFAULT_THINKING_LEVEL,
        ),
        thinking_levels=list(THINKING_LEVELS),
        reasoning=reasoning,
        image=image,
        video=video,
    )


def _coerce_catalog_item(
    raw: object,
    provider: ProviderName,
    modality: str,
) -> CatalogModelItem | None:
    """Convert an arbitrary catalog entry object/dict into ``CatalogModelItem``."""
    data = _to_plain_dict(raw)
    if data is None or not data.get("id"):
        return None
    norm_modality = (
        "image" if modality == "image" else ("video" if modality == "video" else "reasoning")
    )
    raw_durs = data.get("supported_durations")
    durations = (
        [int(d) for d in raw_durs if isinstance(d, int | float)]
        if isinstance(raw_durs, list)
        else []
    )
    created_raw = data.get("created")
    ctx_raw = data.get("context_length")
    out_raw = data.get("max_output_tokens")
    in_cost_raw = data.get("input_cost_per_1m")
    out_cost_raw = data.get("output_cost_per_1m")
    max_eff_raw = data.get("max_effort")
    raw_fps = data.get("supported_fps")
    supported_fps = (
        [int(f) for f in raw_fps if isinstance(f, int | float) and int(f) > 0]
        if isinstance(raw_fps, list)
        else [24]
    )
    if not supported_fps:
        supported_fps = [24]
    raw_formats = _as_str_list(data.get("supported_output_formats"))
    if not raw_formats:
        raw_formats = ["mp4"] if norm_modality == "video" else ["png", "jpeg", "webp"]
    return CatalogModelItem(
        id=str(data["id"]),
        name=str(data.get("name") or data["id"]),
        provider=provider,
        modality=norm_modality,
        description=str(data.get("description") or ""),
        created=_as_int(created_raw) if created_raw is not None else None,
        context_length=_as_int(ctx_raw) if ctx_raw is not None else None,
        max_output_tokens=_as_int(out_raw) if out_raw is not None else None,
        input_cost_per_1m=_as_float(in_cost_raw) if in_cost_raw is not None else None,
        output_cost_per_1m=_as_float(out_cost_raw) if out_cost_raw is not None else None,
        pricing_summary=str(data.get("pricing_summary") or ""),
        supports_reasoning=bool(data.get("supports_reasoning", norm_modality == "reasoning")),
        supported_efforts=_as_str_list(data.get("supported_efforts")),
        max_effort=str(max_eff_raw) if max_eff_raw is not None else None,
        supported_resolutions=_as_str_list(data.get("supported_resolutions")),
        supported_aspect_ratios=_as_str_list(data.get("supported_aspect_ratios")),
        supported_durations=durations,
        supported_backgrounds=_as_str_list(data.get("supported_backgrounds")),
        supported_output_formats=raw_formats,
        supported_fps=supported_fps,
        has_native_audio=bool(data.get("has_native_audio", False)),
        supports_audio_toggle=bool(data.get("supports_audio_toggle", False)),
        supports_seed=bool(data.get("supports_seed", False)),
        supports_negative_prompt=bool(data.get("supports_negative_prompt", False)),
        recommended=bool(data.get("recommended", False)),
    )


def _coerce_catalog_response(
    raw: object,
    provider: ProviderName,
) -> ProviderModelsResponse:
    """Convert ``ProviderModelCatalog`` or plain mapping into ``ProviderModelsResponse``."""
    if isinstance(raw, ProviderModelsResponse):
        return raw
    data = _to_plain_dict(raw)
    if data is None:
        return _curated_fallback_catalog(provider)
    def_reasoning, def_image, def_video = default_models_for_provider(provider)
    raw_defaults = _to_plain_dict(data.get("defaults")) or {}
    raw_tl = str(raw_defaults.get("thinking_level") or DEFAULT_THINKING_LEVEL)
    norm_tl: ThinkingLevel = raw_tl if raw_tl in THINKING_LEVELS else DEFAULT_THINKING_LEVEL
    defaults = CatalogDefaultsInfo(
        reasoning=str(raw_defaults.get("reasoning") or def_reasoning),
        image=str(raw_defaults.get("image") or def_image),
        video=str(raw_defaults.get("video") or def_video),
        thinking_level=norm_tl,
    )
    raw_levels = data.get("thinking_levels")
    parsed_levels: list[ThinkingLevel] = []
    if isinstance(raw_levels, list):
        for lvl in raw_levels:
            s_lvl = str(lvl)
            if s_lvl in THINKING_LEVELS:
                parsed_levels.append(s_lvl)
    if not parsed_levels:
        parsed_levels = list(THINKING_LEVELS)

    def _convert_list(key: str) -> list[CatalogModelItem]:
        entries = data.get(key)
        if not isinstance(entries, list):
            return []
        return [
            item
            for entry in entries
            if (item := _coerce_catalog_item(entry, provider, key)) is not None
        ]

    return ProviderModelsResponse(
        provider=provider,
        fetched_at=str(data.get("fetched_at") or utc_now_iso()),
        from_cache=bool(data.get("from_cache", False)),
        live=bool(data.get("live", False)),
        defaults=defaults,
        thinking_levels=parsed_levels,
        reasoning=_convert_list("reasoning"),
        image=_convert_list("image"),
        video=_convert_list("video"),
    )


def _build_default_cost_tracker(db_path: Path | None, global_cap_usd: float) -> CostTracker:
    """Create a persistent CostTracker compatible with both Wave 1 and Wave 2 signatures."""
    cost_cfg = CostConfig(
        per_run_cap_usd=global_cap_usd,
        warn_pct=0.80,
        expected_per_run_min_usd=0.05,
        expected_per_run_max_usd=global_cap_usd,
    )
    params = inspect.signature(CostTracker.__init__).parameters
    kwargs: dict[str, object] = {}
    if "db_path" in params and db_path is not None:
        kwargs["db_path"] = db_path
    if "global_cap_usd" in params:
        kwargs["global_cap_usd"] = global_cap_usd
    return CostTracker(config=cost_cfg, **kwargs)  # type: ignore[arg-type]


def _check_tracker_budget(
    tracker: CostTracker,
    thread_id: str,
    estimated_usd: float = 0.0,
) -> None:
    """Invoke ``check_budget`` with optional ``estimated_usd`` when supported."""
    params = inspect.signature(tracker.check_budget).parameters
    if "estimated_usd" in params:
        tracker.check_budget(thread_id, estimated_usd=estimated_usd)
    else:
        tracker.check_budget(thread_id)


def _record_tracker_call(
    tracker: CostTracker,
    *,
    thread_id: str,
    agent: str,
    cost_usd: float,
    model: str = "",
    modality: str = "text",
) -> None:
    """Record a call on ``CostTracker`` passing Wave-2 metadata when accepted."""
    params = inspect.signature(tracker.record_call).parameters
    kwargs: dict[str, object] = {}
    if "model" in params:
        kwargs["model"] = model
    if "modality" in params:
        kwargs["modality"] = modality
    tracker.record_call(thread_id, agent, cost_usd, **kwargs)  # type: ignore[arg-type]


def _render_thread_markdown(posts: list[str]) -> str:
    """Format X thread posts into clean readable Markdown."""
    if not posts:
        return ""
    if len(posts) == 1:
        return posts[0]
    sections = [f"### Post {idx + 1}/{len(posts)}\n\n{body}" for idx, body in enumerate(posts)]
    return "\n\n---\n\n".join(sections)


def _media_url_from_uri(uri: str, kind: str) -> tuple[str, str]:
    """Derive ``(/api/media/{subdir}/{filename}, filename)`` from a local asset URI."""
    raw = uri.removeprefix("file://")
    filename = Path(raw).name or f"{uuid4().hex}.{'mp4' if kind == 'video' else 'png'}"
    subdir = "videos" if kind == "video" else "images"
    return f"/api/media/{subdir}/{filename}", filename


def _to_plain_dict(obj: object) -> dict[str, object] | None:
    """Convert a Pydantic model or Mapping into a plain dict, or return None."""
    if isinstance(obj, Mapping):
        return {str(k): v for k, v in obj.items()}
    model_dump = getattr(obj, "model_dump", None)
    if callable(model_dump):
        dumped = model_dump(mode="json")
        if isinstance(dumped, dict):
            return cast("dict[str, object]", dumped)
    return None


def _as_float(val: object, default: float = 0.0) -> float:
    """Coerce numeric-like value to float safely."""
    if isinstance(val, int | float):
        return float(val)
    if isinstance(val, str):
        with suppress(ValueError):
            return float(val)
    return default


def _as_int(val: object, default: int = 0) -> int:
    """Coerce numeric-like value to int safely."""
    if isinstance(val, bool):
        return int(val)
    if isinstance(val, int):
        return val
    if isinstance(val, float):
        return int(val)
    if isinstance(val, str):
        with suppress(ValueError):
            return int(val)
    return default


def _as_str_list(val: object) -> list[str]:
    """Coerce an iterable of values to ``list[str]``."""
    if isinstance(val, list):
        return [str(item) for item in val]
    return []


def _parse_topic_item(raw: object, index: int) -> TopicAlternativeItem | None:
    """Parse a TopicProposal model or dict into ``TopicAlternativeItem``."""
    data = _to_plain_dict(raw)
    if data is None or not data.get("title"):
        return None
    raw_cites = data.get("citations")
    citations: list[CitationItem] = []
    if isinstance(raw_cites, list):
        for entry in raw_cites:
            cite_dict = _to_plain_dict(entry)
            if cite_dict is not None:
                citations.append(
                    CitationItem(
                        url=str(cite_dict.get("url", "")),
                        title=str(cite_dict.get("title", "")),
                        snippet=str(cite_dict.get("snippet", "")),
                        source_type=str(cite_dict.get("source_type", "web")),
                    )
                )
    return TopicAlternativeItem(
        index=index,
        title=str(data.get("title", "")),
        angle=str(data.get("angle", "")),
        rationale=str(data.get("rationale", "")),
        virality_score=max(0.0, min(1.0, _as_float(data.get("virality_score")))),
        mood_alignment=max(-1.0, min(1.0, _as_float(data.get("mood_alignment")))),
        projected_engagement=max(0.0, _as_float(data.get("projected_engagement"))),
        citations=citations,
    )


def _parse_scout_signals(raw_signals: object) -> list[ScoutSignalItem]:
    """Parse Scout signal dicts/models into ``list[ScoutSignalItem]``."""
    if not isinstance(raw_signals, list):
        return []
    parsed: list[ScoutSignalItem] = []
    for entry in raw_signals:
        data = _to_plain_dict(entry)
        if data is None or not data.get("keyword"):
            continue
        captured = data.get("captured_at")
        parsed.append(
            ScoutSignalItem(
                keyword=str(data["keyword"]),
                platform=str(data.get("platform", "x")),
                virality_score=max(0.0, min(1.0, _as_float(data.get("virality_score")))),
                sentiment_score=max(-1.0, min(1.0, _as_float(data.get("sentiment_score")))),
                sample_posts=_as_str_list(data.get("sample_posts")),
                captured_at=str(captured) if captured is not None else None,
            )
        )
    return parsed


def _parse_critic(raw: object) -> CriticDetail | None:
    """Parse a CriticOutput model or dict into ``CriticDetail``."""
    data = _to_plain_dict(raw)
    if data is None or "overall_score" not in data:
        return None
    rubric_items: list[RubricDimensionItem] = []
    raw_rubric = data.get("rubric")
    if isinstance(raw_rubric, list):
        for entry in raw_rubric:
            rdict = _to_plain_dict(entry)
            if rdict is None:
                continue
            rubric_items.append(
                RubricDimensionItem(
                    dimension=str(rdict.get("dimension", "")),
                    weight=max(0.0, min(1.0, _as_float(rdict.get("weight")))),
                    score=max(0.0, min(100.0, _as_float(rdict.get("score")))),
                    rationale=str(rdict.get("rationale", "")),
                )
            )
    delta_raw = data.get("delta_vs_previous")
    return CriticDetail(
        iteration=max(0, _as_int(data.get("iteration"))),
        overall_score=max(0.0, min(100.0, _as_float(data.get("overall_score")))),
        weighted_average=max(
            0.0,
            min(100.0, _as_float(data.get("weighted_average", data.get("overall_score")))),
        ),
        quality_band=str(data.get("quality_band", "amber")),
        delta_vs_previous=_as_float(delta_raw) if delta_raw is not None else None,
        rubric=rubric_items,
        rubric_failures=_as_str_list(data.get("rubric_failures")),
        revise_suggestions=_as_str_list(data.get("revise_suggestions")),
        factual_accuracy_pct=max(0.0, min(100.0, _as_float(data.get("factual_accuracy_pct")))),
    )


def _parse_safety(raw: object) -> SafetyDetail | None:
    """Parse a SafetyOutput model or dict into ``SafetyDetail``."""
    data = _to_plain_dict(raw)
    if data is None or "passed" not in data:
        return None
    flags: list[SafetyFlagItem] = []
    raw_flags = data.get("flags")
    if isinstance(raw_flags, list):
        for entry in raw_flags:
            fdict = _to_plain_dict(entry)
            if fdict is None:
                continue
            rule_raw = fdict.get("rule_id")
            flags.append(
                SafetyFlagItem(
                    category=str(fdict.get("category", "policy_risk")),
                    severity=str(fdict.get("severity", "medium")),
                    description=str(fdict.get("description", "")),
                    source_text_snippet=str(fdict.get("source_text_snippet", "")),
                    rule_id=str(rule_raw) if rule_raw is not None else None,
                    confidence=max(0.0, min(1.0, _as_float(fdict.get("confidence"), 1.0))),
                )
            )
    return SafetyDetail(
        passed=bool(data.get("passed", False)),
        risk_score=max(0.0, min(1.0, _as_float(data.get("risk_score")))),
        recommended_action=str(data.get("recommended_action", "approve")),
        flags=flags,
    )


def _parse_media_assets(raw_visual: object) -> list[MediaAssetItem]:
    """Parse a VisualOutput model/dict or list of VisualAssets into ``list[MediaAssetItem]``."""
    raw_list: list[object] = []
    if isinstance(raw_visual, list):
        raw_list = raw_visual
    else:
        vdict = _to_plain_dict(raw_visual)
        if vdict is not None and isinstance(vdict.get("assets"), list):
            raw_list = cast("list[object]", vdict["assets"])
    items: list[MediaAssetItem] = []
    for entry in raw_list:
        adict = _to_plain_dict(entry)
        if adict is None:
            continue
        kind_str = str(adict.get("kind", "image"))
        kind = "video" if kind_str == "video" else "image"
        uri = str(adict.get("uri", adict.get("url", "")))
        url, filename = _media_url_from_uri(uri, kind)
        width_raw = adict.get("width_px")
        height_raw = adict.get("height_px")
        dur_raw = adict.get("duration_s")
        att_raw = adict.get("attached_tweet_index")
        fps_raw = adict.get("fps")
        has_audio_raw = adict.get("has_audio")
        seed_raw = adict.get("seed")
        items.append(
            MediaAssetItem(
                asset_id=str(adict.get("asset_id") or uuid4()),
                kind=kind,
                url=url,
                filename=filename,
                mime_type=str(
                    adict.get("mime_type", "video/mp4" if kind == "video" else "image/png")
                ),
                width_px=_as_int(width_raw) if width_raw is not None else None,
                height_px=_as_int(height_raw) if height_raw is not None else None,
                duration_s=_as_float(dur_raw) if dur_raw is not None else None,
                prompt=str(adict.get("prompt", "")),
                style=str(adict["style"]) if adict.get("style") is not None else None,
                resolution=(
                    str(adict["resolution"]) if adict.get("resolution") is not None else None
                ),
                aspect_ratio=(
                    str(adict["aspect_ratio"]) if adict.get("aspect_ratio") is not None else None
                ),
                fps=_as_int(fps_raw) if fps_raw is not None else None,
                has_audio=bool(has_audio_raw) if has_audio_raw is not None else None,
                output_format=(
                    str(adict["output_format"]) if adict.get("output_format") is not None else None
                ),
                seed=_as_int(seed_raw) if seed_raw is not None else None,
                provider=str(adict.get("provider", DEFAULT_IMAGE_MODEL)),
                cost_usd=max(0.0, _as_float(adict.get("cost_usd"))),
                attached_tweet_index=_as_int(att_raw) if att_raw is not None else None,
            )
        )
    return items


def _parse_publish_receipt(
    raw: object,
    *,
    default_dry_run: bool = True,
) -> PublishReceiptItem | None:
    """Parse a PublishReceipt or PublisherOutput dict/model into ``PublishReceiptItem``."""
    data = _to_plain_dict(raw)
    if data is None:
        return None
    if "receipts" in data and isinstance(data["receipts"], list) and data["receipts"]:
        nested = _to_plain_dict(data["receipts"][0])
        if nested is None:
            return None
        data = nested
    if "external_id" not in data and "status" not in data:
        return None
    err_raw = data.get("error")
    err_msg: str | None = None
    if isinstance(err_raw, Mapping):
        err_msg = str(err_raw.get("message", ""))
    elif err_raw is not None:
        err_msg = str(err_raw)
    status = str(data.get("status", "dry_run_ok"))
    url_raw = data.get("url")
    url_str = str(url_raw) if url_raw is not None else None
    tweet_urls = _as_str_list(data.get("tweet_urls"))
    if not tweet_urls and url_str:
        tweet_urls = [url_str]
    return PublishReceiptItem(
        platform="x",
        external_id=str(data.get("external_id", "")),
        url=url_str,
        status=status,
        dry_run=bool(data.get("dry_run", status == "dry_run_ok" or default_dry_run)),
        idempotency_key=str(data.get("idempotency_key", "")),
        published_at=str(data.get("published_at") or utc_now_iso()),
        tweet_urls=tweet_urls,
        error=err_msg,
    )


def _infer_last_completed_node(events: list[PipelineEventItem]) -> str | None:
    """Return the most recent non-supervisor ``node_end`` node from ``events``."""
    for event in reversed(events):
        if event.type == "node_end" and event.node and event.node != "supervisor":
            return event.node
    return None


def _extract_hashtags(posts: list[str]) -> list[str]:
    """Extract unique hashtags in order of appearance across X posts."""
    seen: set[str] = set()
    tags: list[str] = []
    for post in posts:
        for match in re.findall(r"#([A-Za-z0-9_]+)", post):
            tag = f"#{match}"
            if tag.lower() not in seen:
                seen.add(tag.lower())
                tags.append(tag)
    return tags


def _build_topic_decision_payload(req: SelectTopicRequest) -> object:
    """Construct ``TopicSelectionDecision`` if available in models, else a dict."""
    import pred17ator.models.user as user_models  # noqa: PLC0415

    cls = getattr(user_models, "TopicSelectionDecision", None)
    if cls is not None:
        return cls(
            selected_index=req.index,
            custom_title=req.custom_title,
            custom_angle=req.custom_angle,
        )
    return {
        "selected_index": req.index,
        "custom_title": req.custom_title,
        "custom_angle": req.custom_angle,
    }


def _build_human_decision(
    *,
    approved: bool,
    hmac_token: str,
    feedback_text: str | None = None,
    sentiment: str = "approve",
    edited_posts: list[str] | None = None,
) -> HumanCheckpointDecision:
    """Construct ``HumanCheckpointDecision`` compatible with Wave-2 ``edited_posts``."""
    now = datetime.now(UTC)
    feedback: UserFeedback | None = None
    if not approved or feedback_text:
        if sentiment == "revise":
            sent_literal = "revise"
        elif sentiment == "reject":
            sent_literal = "reject"
        else:
            sent_literal = "approve"
        feedback = UserFeedback(
            free_text=feedback_text or ("Rejected by reviewer" if not approved else "Approved"),
            sentiment=sent_literal,
            received_at=now,
        )
    kwargs: dict[str, object] = {
        "approved": approved,
        "feedback": feedback,
        "channel": "ui",
        "hmac_token": hmac_token,
    }
    if edited_posts is not None and "edited_posts" in HumanCheckpointDecision.model_fields:
        kwargs["edited_posts"] = edited_posts
    return HumanCheckpointDecision.model_validate(kwargs)


def _build_writer_output_for_publish(campaign: CampaignDetail) -> WriterOutput:
    """Construct a valid ``WriterOutput`` from the campaign's current X thread."""
    posts = campaign.x_thread.posts if campaign.x_thread is not None else []
    media_uris = [m.url for m in campaign.media]
    x_thread_kwargs: dict[str, object] = {
        "thread_posts": posts,
        "media_attachments": media_uris,
    }
    if "hashtags" in XThreadAdaptation.model_fields and campaign.x_thread is not None:
        x_thread_kwargs["hashtags"] = list(campaign.x_thread.hashtags)
    if "mode" in XThreadAdaptation.model_fields:
        x_thread_kwargs["mode"] = campaign.mode
    x_thread = XThreadAdaptation.model_validate(x_thread_kwargs)

    writer_kwargs: dict[str, object] = {
        "draft_markdown": campaign.draft_markdown or _render_thread_markdown(posts),
        "x_thread": x_thread,
        "confidence_score": 0.9,
        "sources": [
            c.url
            for c in (campaign.selected_topic.citations if campaign.selected_topic else [])
            if c.url
        ],
    }
    return WriterOutput.model_validate(writer_kwargs)


def _build_safety_output_for_publish(safety: SafetyDetail) -> SafetyOutput:
    """Construct a valid ``SafetyOutput`` from ``SafetyDetail``."""
    flags = [
        SafetyFlag.model_validate(
            {
                "category": item.category,
                "severity": item.severity,
                "description": (
                    item.description
                    if len(item.description) >= _MIN_SAFETY_DESC_LEN
                    else f"{item.description} flag"
                ),
                "source_text_snippet": item.source_text_snippet[:400],
                "rule_id": item.rule_id,
                "confidence": item.confidence,
            }
        )
        for item in safety.flags
    ]
    kwargs: dict[str, object] = {
        "passed": safety.passed,
        "risk_score": safety.risk_score,
        "flags": flags,
        "recommended_action": safety.recommended_action,
    }
    return SafetyOutput.model_validate(kwargs)


def _safety_allows_publish(safety: SafetyDetail | None) -> bool:
    """Return True only when safety passed and did not recommend blocking."""
    return safety is not None and safety.passed and safety.recommended_action != "block"


def _safety_explicitly_failed(safety: SafetyDetail | None) -> bool:
    """Return True when a safety verdict exists and failed or recommended blocking."""
    return safety is not None and (not safety.passed or safety.recommended_action == "block")


def _fail_closed_safety_detail(description: str) -> SafetyDetail:
    """Build a fail-closed blocked ``SafetyDetail`` for unparseable safety payloads."""
    return SafetyDetail(
        passed=False,
        risk_score=1.0,
        recommended_action="block",
        flags=[
            SafetyFlagItem(
                category="policy_risk",
                severity="high",
                description=description,
                source_text_snippet="",
                rule_id="safety_fail_closed",
                confidence=1.0,
            )
        ],
    )


def _build_visual_output_for_publish(
    media: list[MediaAssetItem],
    drafts_dir: Path,
) -> VisualOutput | None:
    """Construct a valid ``VisualOutput`` referencing local media paths if present."""
    if not media:
        return None
    assets: list[VisualAsset] = []
    for item in media:
        subdir = "videos" if item.kind == "video" else "images"
        local_path = drafts_dir / subdir / item.filename
        try:
            asset_uuid = UUID(item.asset_id)
        except ValueError:
            asset_uuid = uuid4()
        mime = item.mime_type
        asset_kwargs: dict[str, object] = {
            "asset_id": asset_uuid,
            "kind": item.kind,
            "uri": str(local_path),
            "mime_type": mime,
            "width_px": item.width_px or (1280 if item.kind == "image" else None),
            "height_px": item.height_px or (720 if item.kind == "image" else None),
            "duration_s": item.duration_s if item.kind == "video" else None,
            "prompt": item.prompt,
            "clip_similarity": 1.0,
            "provider": item.provider,
            "cost_usd": item.cost_usd,
        }
        if "attached_tweet_index" in VisualAsset.model_fields:
            asset_kwargs["attached_tweet_index"] = item.attached_tweet_index
        try:
            assets.append(VisualAsset.model_validate(asset_kwargs))
        except Exception:
            logger.debug("skip_incompatible_visual_asset_for_publish", asset_id=item.asset_id)
    if not assets:
        return None
    return VisualOutput(
        assets=assets,
        avg_clip_similarity=1.0,
        style_consistency_passed=True,
        trace=TraceMetadata.unset(),
    )


# ---------------------------------------------------------------------------
# CampaignManager
# ---------------------------------------------------------------------------


class CampaignManager:
    """Orchestrates async LangGraph campaigns, SQLite persistence, cost tracking, and SSE/WS.

    All external backends (LangGraph factory, polish LLM, image/video adapters, X publisher,
    on-demand safety evaluator, HMAC signer/verifier, CostTracker) are injectable for
    deterministic offline testing.
    """

    def __init__(
        self,
        *,
        campaigns_db_path: Path | str = Path("campaigns.sqlite"),
        checkpoints_db_path: Path | str = Path("checkpoints.sqlite"),
        cost_ledger_db_path: Path | str | None = Path("cost_ledger.sqlite"),
        drafts_dir: Path = Path("drafts"),
        global_budget_cap_usd: float = DEFAULT_BUDGET_CAP_USD,
        cost_tracker: CostTracker | None = None,
        graph_factory: GraphFactory | None = None,
        polish_fn: PolishFn | None = None,
        image_generator: MediaGeneratorFn | None = None,
        video_generator: MediaGeneratorFn | None = None,
        x_publish_fn: XPublishFn | None = None,
        safety_evaluator: SafetyEvaluatorFn | None = None,
        hmac_generator: Callable[[str], str] | None = None,
        hmac_verifier: Callable[[str, str | None], bool] | None = None,
        env_status_fn: EnvStatusFn | None = None,
        catalog_service: ModelCatalogProtocol | None = None,
        x_token_store_path: Path | str | None = None,
        x_token_store: XTokenStore | None = None,
        x_http_client: httpx.AsyncClient | None = None,
    ) -> None:
        """Initialise the manager without performing disk I/O until ``startup()``."""
        self._campaigns_db_path = str(campaigns_db_path)
        self._checkpoints_db_path = str(checkpoints_db_path)
        self._cost_ledger_db_path = (
            Path(cost_ledger_db_path) if cost_ledger_db_path is not None else None
        )
        self.drafts_dir = Path(drafts_dir)
        self._global_budget_cap_usd = global_budget_cap_usd

        self._injected_cost_tracker = cost_tracker
        self._cost_tracker: CostTracker | None = cost_tracker
        self._graph_factory = graph_factory
        self._polish_fn = polish_fn
        self._image_generator = image_generator
        self._video_generator = video_generator
        self._x_publish_fn = x_publish_fn
        self._safety_evaluator = safety_evaluator
        self._generate_hmac = hmac_generator or generate_hmac_token
        self._verify_hmac = hmac_verifier or verify_hmac_token
        self._custom_env_status_fn = env_status_fn is not None
        self._env_status_fn = env_status_fn or _default_env_status
        self._catalog_service: ModelCatalogProtocol | None = catalog_service

        if x_token_store is not None:
            self._x_token_store = x_token_store
        elif x_token_store_path is not None:
            self._x_token_store = XTokenStore(x_token_store_path)
        elif self._campaigns_db_path == ":memory:":
            self._x_token_store = XTokenStore(":memory:")
        elif self._campaigns_db_path != "campaigns.sqlite":
            self._x_token_store = XTokenStore(
                Path(self._campaigns_db_path).parent / "x_tokens.sqlite"
            )
        else:
            self._x_token_store = XTokenStore(resolve_x_token_store_path())
        self._x_http_client: httpx.AsyncClient | None = x_http_client
        self._x_pending_oauth: dict[str, tuple[str, str, float]] = {}
        self._x_verified_profile: tuple[XAuthMode, str | None, str | None, str | None] | None = None

        self._db: aiosqlite.Connection | None = None
        self._db_lock = asyncio.Lock()
        self._started = False
        self._checkpointer: object | None = None
        self._checkpointer_cm: object | None = None
        self._checkpointer_init_task: asyncio.Task[object] | None = None

        self._campaigns: dict[str, CampaignDetail] = {}
        self._graphs: dict[str, CompiledGraphProtocol] = {}
        self._tasks: dict[str, asyncio.Task[None]] = {}
        self._subscribers: dict[str, set[asyncio.Queue[StreamFrame]]] = {}
        self._thinking_node: dict[str, str | None] = {}

    @property
    def cost_tracker(self) -> CostTracker:
        """Return the shared persistent CostTracker, lazily creating it if needed."""
        if self._cost_tracker is None:
            self._cost_tracker = _build_default_cost_tracker(
                self._cost_ledger_db_path,
                self._global_budget_cap_usd,
            )
        return self._cost_tracker

    def _recover_campaign_row(self, payload_json: str) -> tuple[CampaignDetail | None, bool]:
        """Deserialise and recover a persisted SQLite campaign row on startup."""
        try:
            detail = CampaignDetail.model_validate_json(payload_json)
        except Exception:
            logger.warning("corrupt_campaign_row_skipped")
            return None, False

        changed = False
        if detail.last_completed_node is None:
            inferred = _infer_last_completed_node(detail.pipeline_events)
            if inferred is not None:
                detail.last_completed_node = inferred
                changed = True

        if detail.status == "running" and detail.thread_id not in self._tasks:
            if detail.interrupt is not None:
                detail.status = (
                    "awaiting_topic"
                    if detail.interrupt.kind == "topic_selection"
                    else "awaiting_review"
                )
            else:
                detail.status = "interrupted"
                detail.error = detail.error or _INTERRUPTED_RESTART_MSG
                detail.active_node = None
            changed = True

        detail.resumable = detail.status in RESUMABLE_STATUSES
        return detail, changed

    async def startup(self) -> None:
        """Open SQLite campaign storage, restore persisted history, and prepare checkpointer."""
        async with self._db_lock:
            if self._started:
                return
            if self._campaigns_db_path != ":memory:":
                Path(self._campaigns_db_path).parent.mkdir(parents=True, exist_ok=True)
            self._db = await aiosqlite.connect(self._campaigns_db_path)
            if self._campaigns_db_path != ":memory:":
                await self._db.execute("PRAGMA journal_mode=WAL;")
            await self._db.execute("PRAGMA busy_timeout=5000;")
            await self._db.execute(_CREATE_CAMPAIGNS_TABLE_SQL)
            await self._db.commit()

            # Ensure cost tracker is initialised and sync any persisted global cap.
            tracker = self.cost_tracker
            get_global_cap = getattr(tracker, "get_global_cap", None)
            if callable(get_global_cap):
                hydrated_cap = _as_float(get_global_cap(), self._global_budget_cap_usd)
                if hydrated_cap > 0.0:
                    self._global_budget_cap_usd = hydrated_cap

            # Restore durable campaigns from SQLite.
            async with self._db.execute(
                "SELECT payload_json FROM campaigns ORDER BY created_at DESC"
            ) as cursor:
                rows = await cursor.fetchall()
            dirty_rows: list[CampaignDetail] = []
            for (payload_json,) in rows:
                detail, changed = self._recover_campaign_row(payload_json)
                if detail is None:
                    continue
                self._campaigns[detail.thread_id] = detail
                if changed:
                    dirty_rows.append(detail)
            for detail in dirty_rows:
                detail.updated_at = utc_now_iso()
                await self._db.execute(
                    """
                    UPDATE campaigns
                    SET status = ?, active_node = ?, updated_at = ?, payload_json = ?
                    WHERE thread_id = ?
                    """,
                    (
                        detail.status,
                        detail.active_node,
                        detail.updated_at,
                        detail.model_dump_json(),
                        detail.thread_id,
                    ),
                )
            if dirty_rows:
                await self._db.commit()
            self._started = True

    async def shutdown(self) -> None:
        """Cancel active background tasks and cleanly close SQLite connections."""
        tasks = list(self._tasks.values())
        for task in tasks:
            task.cancel()
        for task in tasks:
            with suppress(asyncio.CancelledError, Exception):
                await task
        self._tasks.clear()
        self._graphs.clear()
        self._subscribers.clear()
        self._thinking_node.clear()
        self._x_pending_oauth.clear()
        self._x_token_store.close()

        if self._checkpointer_init_task is not None:
            with suppress(asyncio.CancelledError, Exception):
                self._checkpointer = await self._checkpointer_init_task
            self._checkpointer_init_task = None

        if self._checkpointer_cm is not None:
            aexit = getattr(self._checkpointer_cm, "__aexit__", None)
            if callable(aexit):
                with suppress(Exception):
                    await cast("Awaitable[object]", aexit(None, None, None))
            self._checkpointer_cm = None
        elif self._checkpointer is not None:
            conn = getattr(self._checkpointer, "conn", None)
            close_fn = getattr(conn, "close", None)
            if callable(close_fn):
                res = close_fn()
                if inspect.isawaitable(res):
                    with suppress(Exception):
                        await res
        self._checkpointer = None

        async with self._db_lock:
            if self._db is not None:
                await self._db.close()
                self._db = None
            self._started = False

    async def _ensure_started(self) -> None:
        """Ensure startup has run before serving any request."""
        if not self._started:
            await self.startup()

    async def _persist_campaign(self, campaign: CampaignDetail) -> None:
        """Persist the latest campaign snapshot into SQLite."""
        campaign.resumable = campaign.status in RESUMABLE_STATUSES
        campaign.updated_at = utc_now_iso()
        self._campaigns[campaign.thread_id] = campaign
        payload = campaign.model_dump_json()
        async with self._db_lock:
            if self._db is None:
                return
            await self._db.execute(
                """
                INSERT INTO campaigns (
                    thread_id, demand, mode, status, active_node,
                    created_at, updated_at, payload_json
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(thread_id) DO UPDATE SET
                    demand=excluded.demand,
                    mode=excluded.mode,
                    status=excluded.status,
                    active_node=excluded.active_node,
                    updated_at=excluded.updated_at,
                    payload_json=excluded.payload_json
                """,
                (
                    campaign.thread_id,
                    campaign.demand,
                    campaign.mode,
                    campaign.status,
                    campaign.active_node,
                    campaign.created_at,
                    campaign.updated_at,
                    payload,
                ),
            )
            await self._db.commit()

    def _broadcast_frame(self, thread_id: str, frame: StreamFrame) -> None:
        """Deliver a WebSocket frame to every active subscriber queue for ``thread_id``."""
        for queue in list(self._subscribers.get(thread_id, ())):
            with suppress(asyncio.QueueFull):
                queue.put_nowait(frame)

    def _emit_event(
        self,
        campaign: CampaignDetail,
        event_type: EventType,
        *,
        node: str | None = None,
        message: str = "",
        data: dict[str, object] | None = None,
    ) -> PipelineEventItem:
        """Record a pipeline event on the campaign and fan it out to WS subscribers."""
        event = PipelineEventItem(
            type=event_type,
            node=node,
            message=message,
            timestamp=utc_now_iso(),
            data=data or {},
        )
        campaign.pipeline_events.append(event)
        if len(campaign.pipeline_events) > _MAX_STORED_EVENTS:
            campaign.pipeline_events = campaign.pipeline_events[-_MAX_STORED_EVENTS:]
        self._broadcast_frame(campaign.thread_id, event)
        return event

    def _handle_activity_event(self, campaign: CampaignDetail, event: ActivityEvent) -> None:
        """Project a live ``ActivityEvent`` onto ``campaign`` and fan it out over WS."""
        node = event.node or campaign.active_node
        meta: dict[str, object] = dict(event.meta)
        if meta.get("x_search_degraded"):
            campaign.x_search_degraded = True

        if event.kind == "thinking_delta":
            prev_node = self._thinking_node.get(campaign.thread_id)
            if node is not None and prev_node is not None and prev_node != node:
                campaign.live_thinking = ""
            if node is not None:
                self._thinking_node[campaign.thread_id] = node
            if event.delta:
                combined = campaign.live_thinking + event.delta
                if len(combined) > _MAX_LIVE_THINKING_CHARS:
                    combined = combined[-_MAX_LIVE_THINKING_CHARS:]
                campaign.live_thinking = combined
            frame = ActivityStreamEvent(
                type="thinking_delta",
                node=node,
                title=event.title,
                detail=event.detail,
                delta=event.delta,
                message=event.title,
                meta=meta,
                data={
                    "delta": event.delta,
                    "title": event.title,
                    "detail": event.detail,
                    "meta": meta,
                },
                timestamp=event.timestamp,
            )
            self._broadcast_frame(campaign.thread_id, frame)
            return

        if event.kind == "token_delta":
            frame = ActivityStreamEvent(
                type="token_delta",
                node=node,
                title=event.title,
                detail=event.detail,
                delta=event.delta,
                message=event.title,
                meta=meta,
                data={
                    "delta": event.delta,
                    "title": event.title,
                    "detail": event.detail,
                    "meta": meta,
                },
                timestamp=event.timestamp,
            )
            self._broadcast_frame(campaign.thread_id, frame)
            return

        log_item = ActivityLogItem(
            kind=event.kind,
            node=node,
            title=event.title,
            detail=event.detail,
            meta=meta,
            timestamp=event.timestamp,
        )
        campaign.activity_log.append(log_item)
        if len(campaign.activity_log) > _MAX_ACTIVITY_LOG_ITEMS:
            campaign.activity_log = campaign.activity_log[-_MAX_ACTIVITY_LOG_ITEMS:]

        frame = ActivityStreamEvent(
            type=event.kind,
            node=node,
            title=event.title,
            detail=event.detail,
            delta="",
            message=event.title,
            meta=meta,
            data={
                "title": event.title,
                "detail": event.detail,
                "meta": meta,
                "x_search_degraded": campaign.x_search_degraded,
            },
            timestamp=event.timestamp,
        )
        self._broadcast_frame(campaign.thread_id, frame)

        if event.kind == "llm_done":
            with suppress(Exception):
                if self._refresh_campaign_cost(campaign):
                    self._emit_cost_tick(campaign)

    def _make_activity_callback(self, campaign: CampaignDetail) -> Callable[[ActivityEvent], None]:
        """Return a listener callback binding incoming ``ActivityEvent``s to ``campaign``."""

        def _on_activity(event: ActivityEvent) -> None:
            self._handle_activity_event(campaign, event)

        return _on_activity

    def _record_activity(
        self,
        campaign: CampaignDetail,
        kind: ActivityKind,
        title: str,
        *,
        node: str | None = None,
        detail: str = "",
        meta: dict[str, object] | None = None,
    ) -> None:
        """Create and broadcast an ``ActivityEvent`` directly from ``CampaignManager``."""
        event = ActivityEvent(
            kind=kind,
            node=node,
            title=title,
            detail=detail,
            meta=dict(meta) if meta else {},
            timestamp=utc_now_iso(),
        )
        self._handle_activity_event(campaign, event)

    def subscribe(self, thread_id: str) -> asyncio.Queue[StreamFrame]:
        """Subscribe a WebSocket client to live pipeline and activity events for ``thread_id``."""
        if thread_id not in self._campaigns:
            msg = f"Campaign '{thread_id}' not found"
            raise CampaignNotFoundError(msg)
        queue: asyncio.Queue[StreamFrame] = asyncio.Queue(maxsize=_WS_QUEUE_MAXSIZE)
        self._subscribers.setdefault(thread_id, set()).add(queue)
        return queue

    def unsubscribe(self, thread_id: str, queue: asyncio.Queue[StreamFrame]) -> None:
        """Unsubscribe a WebSocket client queue."""
        subs = self._subscribers.get(thread_id)
        if subs is not None:
            subs.discard(queue)
            if not subs:
                self._subscribers.pop(thread_id, None)

    def _refresh_campaign_cost(self, campaign: CampaignDetail) -> bool:
        """Synchronise ``campaign.cost`` from the shared CostTracker.

        Returns True when total spend changed since the previous sync.
        """
        tracker = self.cost_tracker
        prev_total = campaign.cost.total_usd
        total_usd = tracker.total_usd(campaign.thread_id)
        budget_snap = tracker.get_budget(campaign.thread_id)
        call_count = budget_snap.call_count if budget_snap is not None else 0
        by_modality: dict[str, float] = {}

        list_calls_fn = getattr(tracker, "list_calls", None)
        if callable(list_calls_fn):
            raw_calls = list_calls_fn(thread_id=campaign.thread_id, limit=500)
            if isinstance(raw_calls, list):
                call_count = max(call_count, len(raw_calls))
                computed_total = 0.0
                for call in raw_calls:
                    cdict = _to_plain_dict(call)
                    if cdict is None:
                        continue
                    mod = str(cdict.get("modality") or "text")
                    cost_val = _as_float(cdict.get("cost_usd"))
                    by_modality[mod] = round(by_modality.get(mod, 0.0) + cost_val, 6)
                    computed_total += cost_val
                total_usd = max(total_usd, computed_total)

        get_summary_fn = getattr(tracker, "get_summary", None)
        if not by_modality and callable(get_summary_fn):
            summary = _to_plain_dict(get_summary_fn(campaign.thread_id))
            if summary is not None and isinstance(summary.get("by_modality"), Mapping):
                for key, val in cast("Mapping[str, object]", summary["by_modality"]).items():
                    by_modality[str(key)] = round(_as_float(val), 6)

        campaign.cost = CampaignCostDetail(
            total_usd=round(total_usd, 6),
            cap_usd=campaign.config.budget_cap_usd,
            call_count=call_count,
            by_modality=by_modality,
        )
        return abs(campaign.cost.total_usd - prev_total) > _COST_EPSILON

    def _global_spend_and_cap(self) -> tuple[float, float]:
        """Return ``(global_spend_usd, global_cap_usd)`` from the shared CostTracker."""
        tracker = self.cost_tracker
        get_global_spend = getattr(tracker, "get_global_spend", None)
        get_global_cap = getattr(tracker, "get_global_cap", None)
        if callable(get_global_spend):
            spend = _as_float(get_global_spend())
        else:
            spend = sum(c.cost.total_usd for c in self._campaigns.values())
        if callable(get_global_cap):
            cap = _as_float(get_global_cap(), self._global_budget_cap_usd)
        else:
            cap = self._global_budget_cap_usd
        return round(spend, 6), round(cap, 6)

    def _set_tracker_global_cap(self, cap_usd: float) -> float:
        """Persist and apply a new global budget cap on the shared CostTracker."""
        new_cap = round(float(cap_usd), 6)
        tracker = self.cost_tracker
        set_fn = getattr(tracker, "set_global_cap", None)
        if callable(set_fn):
            new_cap = float(set_fn(new_cap))
        elif hasattr(tracker, "_global_cap_usd"):
            tracker._global_cap_usd = new_cap
        self._global_budget_cap_usd = new_cap
        return new_cap

    def _set_tracker_thread_cap(self, thread_id: str, cap_usd: float) -> float:
        """Persist and apply a per-campaign budget cap on the shared CostTracker."""
        new_cap = round(float(cap_usd), 6)
        tracker = self.cost_tracker
        set_fn = getattr(tracker, "set_thread_cap", None)
        if callable(set_fn):
            return float(set_fn(thread_id, new_cap))
        campaigns_map = getattr(tracker, "_campaigns", None)
        if isinstance(campaigns_map, dict) and thread_id in campaigns_map:
            campaigns_map[thread_id].cap_usd = new_cap
        return new_cap

    async def update_global_budget_cap(self, global_cap_usd: float) -> BudgetResponse:
        """Update and persist the studio global budget cap in USD."""
        await self._ensure_started()
        if not math.isfinite(global_cap_usd) or global_cap_usd <= 0.0:
            msg = f"global_cap_usd must be finite and positive, got {global_cap_usd!r}"
            raise CampaignValidationError(msg)
        self._set_tracker_global_cap(global_cap_usd)
        return await self.get_budget()

    def set_catalog_service(self, service: ModelCatalogProtocol) -> None:
        """Inject or replace the ``ModelCatalogService`` (used by ``create_app`` DI)."""
        self._catalog_service = service

    def _get_or_create_catalog_service(self) -> ModelCatalogProtocol | None:
        """Return the injected or lazily constructed ``ModelCatalogService``."""
        if self._catalog_service is not None:
            return self._catalog_service
        try:
            mod = importlib.import_module("pred17ator.llm.catalog")
            cls = getattr(mod, "ModelCatalogService", None)
            if cls is not None:
                self._catalog_service = cast("ModelCatalogProtocol", cls())
                return self._catalog_service
        except Exception:
            logger.debug("model_catalog_service_unavailable_falling_back")
        return None

    async def get_provider_models(
        self,
        *,
        provider: ProviderName = DEFAULT_PROVIDER,
        refresh: bool = False,
    ) -> ProviderModelsResponse:
        """Fetch live or cached reasoning, image, and video models for ``provider``."""
        await self._ensure_started()
        service = self._get_or_create_catalog_service()
        if service is None:
            return _curated_fallback_catalog(provider)
        try:
            raw = await service.get_catalog(provider=provider, refresh=refresh)
        except Exception:
            logger.warning("provider_catalog_fetch_failed", provider=provider)
            return _curated_fallback_catalog(provider)
        return _coerce_catalog_response(raw, provider)

    def _summarize(self, campaign: CampaignDetail) -> CampaignSummary:
        """Build a compact ``CampaignSummary`` for the sidebar list."""
        title = (
            campaign.selected_topic.title
            if campaign.selected_topic is not None and campaign.selected_topic.title
            else campaign.demand[:_TITLE_PREVIEW_LEN]
        )
        tweet_count = len(campaign.x_thread.posts) if campaign.x_thread is not None else 0
        return CampaignSummary(
            thread_id=campaign.thread_id,
            demand=campaign.demand,
            title=title,
            mode=campaign.mode,
            status=campaign.status,
            active_node=campaign.active_node,
            last_completed_node=campaign.last_completed_node,
            resumable=campaign.status in RESUMABLE_STATUSES,
            x_search_degraded=campaign.x_search_degraded,
            provider=campaign.provider,
            thinking_level=campaign.thinking_level,
            tweet_count=tweet_count,
            media_count=len(campaign.media),
            critic_score=campaign.critic.overall_score if campaign.critic is not None else None,
            cost_usd=campaign.cost.total_usd,
            created_at=campaign.created_at,
            updated_at=campaign.updated_at,
        )

    # -----------------------------------------------------------------------
    # Public API operations
    # -----------------------------------------------------------------------

    async def get_health(self) -> HealthResponse:
        """Return runtime version, default models/thinking level, and credential readiness."""
        await self._ensure_started()
        openrouter_ok, gemini_ok, x_ok = _unpack_env_status(self._env_status_fn())
        if not self._custom_env_status_fn:
            x_ok = has_x_write_credentials(self._x_token_store)
        default_provider: ProviderName = DEFAULT_PROVIDER
        default_thinking: ThinkingLevel = DEFAULT_THINKING_LEVEL
        configured_x_backend = "auto"
        grok_x_model = DEFAULT_GROK_X_SEARCH_MODEL
        x_bearer_ok = bool(
            (os.getenv("PRED17_X_BEARER_TOKEN") or os.getenv("X_BEARER_TOKEN") or "").strip()
        )
        with suppress(Exception):
            settings_mod = importlib.import_module("pred17ator.settings")
            settings = settings_mod.get_settings()
            raw_prov = str(getattr(settings, "llm_provider", DEFAULT_PROVIDER))
            if raw_prov in {"openrouter", "gemini"}:
                default_provider = cast("ProviderName", raw_prov)
            raw_think = str(getattr(settings, "thinking_level", DEFAULT_THINKING_LEVEL))
            if raw_think in THINKING_LEVELS:
                default_thinking = raw_think
            configured_x_backend = (
                str(getattr(settings, "x_search_backend", "auto")).strip().lower() or "auto"
            )
            grok_x_model = (
                str(getattr(settings, "grok_x_search_model", DEFAULT_GROK_X_SEARCH_MODEL)).strip()
                or DEFAULT_GROK_X_SEARCH_MODEL
            )
            if str(getattr(settings, "x_bearer_token", "") or "").strip():
                x_bearer_ok = True

        active_x_backend: XSearchBackendStatus
        if configured_x_backend == "grok":
            active_x_backend = "grok" if openrouter_ok else "none"
        elif configured_x_backend == "x_api":
            active_x_backend = "x_api" if x_bearer_ok else "none"
        else:
            active_x_backend = "grok" if openrouter_ok else ("x_api" if x_bearer_ok else "none")

        return HealthResponse(
            status="ok",
            python=platform.python_version(),
            default_provider=default_provider,
            default_thinking_level=default_thinking,
            models=ModelsInfo(
                reasoning=DEFAULT_REASONING_MODEL,
                image=DEFAULT_IMAGE_MODEL,
                video=DEFAULT_VIDEO_MODEL,
            ),
            providers=ProvidersStatusInfo(
                openrouter=ProviderStatusInfo(configured=openrouter_ok),
                gemini=ProviderStatusInfo(configured=gemini_ok),
            ),
            openrouter_configured=openrouter_ok,
            gemini_configured=gemini_ok,
            x_configured=x_ok,
            x_search_backend=active_x_backend,
            grok_x_search_model=grok_x_model,
        )

    def _prune_pending_x_oauth(self) -> None:
        """Drop expired OAuth 2.0 PKCE pending states."""
        now = time.monotonic()
        expired = [
            st
            for st, (_v, _r, created) in self._x_pending_oauth.items()
            if (now - created) > _X_OAUTH_STATE_TTL_S
        ]
        for st in expired:
            self._x_pending_oauth.pop(st, None)

    async def get_x_status(self) -> XConnectionStatusResponse:
        """Return current X User-Context publishing readiness and OAuth setup metadata."""
        await self._ensure_started()
        client_id, _ = get_oauth2_client_credentials()
        oauth2_client_configured = bool(client_id)
        missing_oauth1 = missing_oauth1_env_vars()
        env_oauth1_configured = not missing_oauth1
        callback_url = resolve_x_oauth2_redirect_uri()

        stored_oauth2 = self._x_token_store.load()
        stored_oauth1 = self._x_token_store.load_oauth1()
        has_stored_oauth2 = stored_oauth2 is not None and bool(stored_oauth2.access_token.strip())
        has_stored_oauth1 = stored_oauth1 is not None and stored_oauth1.is_complete
        oauth1_configured = has_stored_oauth1 or env_oauth1_configured
        stored_in_db = has_stored_oauth2 or has_stored_oauth1

        env_oauth2 = (
            os.getenv("PRED17_X_OAUTH2_ACCESS_TOKEN") or os.getenv("X_OAUTH2_ACCESS_TOKEN") or ""
        ).strip()

        connected = False
        auth_mode: XAuthMode = "none"
        username: str | None = None
        name: str | None = None
        user_id: str | None = None

        if has_stored_oauth2 and stored_oauth2 is not None:
            connected = True
            auth_mode = "oauth2"
            username = stored_oauth2.username
            name = stored_oauth2.name
            user_id = stored_oauth2.user_id
        elif env_oauth2:
            connected = True
            auth_mode = "oauth2"
            if self._x_verified_profile and self._x_verified_profile[0] == "oauth2":
                _, user_id, username, name = self._x_verified_profile
        elif has_stored_oauth1 and stored_oauth1 is not None:
            connected = True
            auth_mode = "oauth1"
            username = stored_oauth1.username
            name = stored_oauth1.name
            user_id = stored_oauth1.user_id
            if (
                not username
                and self._x_verified_profile
                and self._x_verified_profile[0] == "oauth1"
            ):
                _, user_id, username, name = self._x_verified_profile
        elif env_oauth1_configured:
            connected = True
            auth_mode = "oauth1"
            if self._x_verified_profile and self._x_verified_profile[0] == "oauth1":
                _, user_id, username, name = self._x_verified_profile

        missing_vars: list[str] = []
        if not oauth2_client_configured:
            missing_vars.append("PRED17_X_OAUTH2_CLIENT_ID")
        if not has_stored_oauth1:
            missing_vars.extend(missing_oauth1)

        proxy_active = _resolve_http_proxy() is not None
        callback_presets = _build_x_callback_presets(callback_url)

        return XConnectionStatusResponse(
            connected=connected,
            auth_mode=auth_mode,
            username=username,
            name=name,
            user_id=user_id,
            oauth2_client_configured=oauth2_client_configured,
            oauth1_configured=oauth1_configured,
            stored_in_db=stored_in_db,
            callback_url=callback_url,
            missing_env_vars=missing_vars,
            proxy_active=proxy_active,
            callback_presets=callback_presets,
        )

    async def save_x_credentials(
        self,
        req: XSaveCredentialsRequest,
    ) -> XConnectionStatusResponse:
        """Validate, optionally live-verify, and persist X credentials in ``x_tokens.sqlite``."""
        await self._ensure_started()
        if req.mode == "oauth1":
            await self._save_oauth1_credentials(req)
        else:
            await self._save_oauth2_token_credentials(req)
        return await self.get_x_status()

    async def _save_oauth1_credentials(self, req: XSaveCredentialsRequest) -> None:
        """Validate, live-verify, and store OAuth 1.0a 4-key User-Context credentials."""
        api_key = req.api_key.strip()
        api_secret = req.api_secret.strip()
        access_token = req.access_token.strip()
        access_token_secret = req.access_token_secret.strip()
        missing_fields = [
            field_name
            for field_name, val in (
                ("api_key", api_key),
                ("api_secret", api_secret),
                ("access_token", access_token),
                ("access_token_secret", access_token_secret),
            )
            if not val
        ]
        if missing_fields:
            msg = f"Missing required OAuth 1.0a credential field(s): {', '.join(missing_fields)}."
            raise XOAuthConfigurationError(msg)

        user_id: str | None = None
        username: str | None = None
        name: str | None = None
        if req.verify:
            verified = await verify_x_credentials(
                api_key=api_key,
                api_secret=api_secret,
                access_token=access_token,
                access_token_secret=access_token_secret,
                http_client=self._x_http_client,
            )
            if not verified.ok:
                err_msg = verified.error or "X OAuth 1.0a credential verification failed."
                logger.warning("x_credentials_verify_failed", mode="oauth1", error=err_msg)
                raise XOAuthConfigurationError(err_msg)
            user_id, username, name = verified.user_id, verified.username, verified.name

        self._x_token_store.clear_oauth2()
        saved = self._x_token_store.save_oauth1(
            api_key=api_key,
            api_secret=api_secret,
            access_token=access_token,
            access_token_secret=access_token_secret,
            user_id=user_id,
            username=username,
            name=name,
        )
        self._x_verified_profile = (
            ("oauth1", saved.user_id, saved.username, saved.name) if req.verify else None
        )
        logger.info(
            "x_credentials_saved",
            mode="oauth1",
            username=saved.username,
            verified=req.verify,
        )

    async def _save_oauth2_token_credentials(self, req: XSaveCredentialsRequest) -> None:
        """Validate, live-verify, and store a direct OAuth 2.0 User-Context access token."""
        oauth2_access = req.oauth2_access_token.strip()
        oauth2_refresh = req.oauth2_refresh_token.strip()
        if not oauth2_access:
            msg = "Missing required OAuth 2.0 credential field: oauth2_access_token."
            raise XOAuthConfigurationError(msg)

        user_id: str | None = None
        username: str | None = None
        name: str | None = None
        if req.verify:
            verified = await verify_x_credentials(
                oauth2_access_token=oauth2_access,
                http_client=self._x_http_client,
            )
            if not verified.ok:
                err_msg = verified.error or "X OAuth 2.0 token verification failed."
                logger.warning("x_credentials_verify_failed", mode="oauth2_token", error=err_msg)
                raise XOAuthConfigurationError(err_msg)
            user_id, username, name = verified.user_id, verified.username, verified.name

        self._x_token_store.clear_oauth1()
        saved = self._x_token_store.save(
            access_token=oauth2_access,
            refresh_token=oauth2_refresh,
            user_id=user_id,
            username=username,
            name=name,
        )
        self._x_verified_profile = (
            ("oauth2", saved.user_id, saved.username, saved.name) if req.verify else None
        )
        logger.info(
            "x_credentials_saved",
            mode="oauth2_token",
            username=saved.username,
            verified=req.verify,
        )

    async def verify_x_connection(self) -> XVerifyResponse:
        """Verify live X User-Context credentials against ``GET /2/users/me``."""
        await self._ensure_started()
        res = await verify_x_credentials(
            token_store=self._x_token_store,
            http_client=self._x_http_client,
        )
        if res.ok:
            self._x_verified_profile = (res.auth_mode, res.user_id, res.username, res.name)
        return XVerifyResponse(
            ok=res.ok,
            auth_mode=res.auth_mode,
            username=res.username,
            name=res.name,
            user_id=res.user_id,
            error=res.error,
        )

    async def start_x_oauth(
        self,
        *,
        redirect_uri: str | None = None,
        include_media_scope: bool = True,
        auth_host: XAuthHost = "x.com",
    ) -> XOAuthStartResponse:
        """Start an X OAuth 2.0 PKCE browser authorization flow."""
        await self._ensure_started()
        client_id, _ = get_oauth2_client_credentials()
        if not client_id:
            msg = (
                "X OAuth 2.0 is not configured: set PRED17_X_OAUTH2_CLIENT_ID in .env "
                "and register the callback URL in the X Developer Portal."
            )
            raise XOAuthConfigurationError(msg)

        configured_redirect = resolve_x_oauth2_redirect_uri()
        resolved_redirect = (
            validate_loopback_redirect_uri(redirect_uri, allowed_configured=configured_redirect)
            if redirect_uri is not None and redirect_uri.strip()
            else configured_redirect
        )
        scopes = (
            DEFAULT_X_OAUTH2_SCOPES if include_media_scope else DEFAULT_X_OAUTH2_SCOPES_NO_MEDIA
        )

        self._prune_pending_x_oauth()
        if len(self._x_pending_oauth) >= _X_OAUTH_MAX_PENDING:
            oldest = next(iter(self._x_pending_oauth))
            self._x_pending_oauth.pop(oldest, None)

        code_verifier, code_challenge = generate_pkce_pair()
        state = secrets.token_urlsafe(24)
        self._x_pending_oauth[state] = (code_verifier, resolved_redirect, time.monotonic())
        authorize_url = build_authorize_url(
            client_id=client_id,
            redirect_uri=resolved_redirect,
            state=state,
            code_challenge=code_challenge,
            scopes=scopes,
            auth_host=auth_host,
        )
        logger.info(
            "x_oauth_start",
            redirect_uri=resolved_redirect,
            include_media_scope=include_media_scope,
            auth_host=auth_host,
            proxy_active=_resolve_http_proxy() is not None,
        )
        return XOAuthStartResponse(
            authorize_url=authorize_url,
            state=state,
            redirect_uri=resolved_redirect,
            scopes=scopes,
        )

    async def complete_x_oauth_callback(
        self,
        *,
        code: str,
        state: str,
    ) -> XOAuth2TokenRecord:
        """Exchange PKCE code, fetch ``@username``, and persist OAuth 2.0 tokens."""
        await self._ensure_started()
        self._prune_pending_x_oauth()
        pending = self._x_pending_oauth.pop(state, None)
        if pending is None:
            msg = "Invalid or expired OAuth state parameter. Please click 'Connect with X' again."
            logger.warning("x_oauth_callback_failed", error=msg)
            raise XOAuthConfigurationError(msg)

        code_verifier, redirect_uri, _ = pending
        client_id, client_secret = get_oauth2_client_credentials()
        if not client_id:
            msg = "PRED17_X_OAUTH2_CLIENT_ID is not configured."
            logger.warning("x_oauth_callback_failed", error=msg)
            raise XOAuthConfigurationError(msg)

        try:
            record = await exchange_code_for_tokens(
                code=code,
                code_verifier=code_verifier,
                redirect_uri=redirect_uri,
                client_id=client_id,
                client_secret=client_secret,
                http_client=self._x_http_client,
            )
        except Exception as exc:
            logger.warning("x_oauth_callback_failed", error=str(exc))
            raise

        verified = await verify_x_credentials(
            oauth2_access_token=record.access_token,
            http_client=self._x_http_client,
        )
        enriched = XOAuth2TokenRecord(
            access_token=record.access_token,
            refresh_token=record.refresh_token,
            expires_at=record.expires_at,
            scope=record.scope,
            user_id=verified.user_id if verified.ok else None,
            username=verified.username if verified.ok else None,
            name=verified.name if verified.ok else None,
            updated_at=record.updated_at,
        )
        saved = self._x_token_store.save(enriched)
        if verified.ok:
            self._x_verified_profile = ("oauth2", saved.user_id, saved.username, saved.name)
        logger.info("x_oauth_connected", username=saved.username, scope=saved.scope)
        return saved

    async def disconnect_x(self) -> XOAuthDisconnectResponse:
        """Clear stored X OAuth 2.0 and OAuth 1.0a User-Context credentials."""
        await self._ensure_started()
        self._x_token_store.clear()
        self._x_verified_profile = None
        logger.info("x_credentials_disconnected")
        return XOAuthDisconnectResponse(disconnected=True)

    async def list_campaigns(self) -> CampaignListResponse:
        """Return all persisted campaigns ordered newest first plus global budget totals."""
        await self._ensure_started()
        ordered = sorted(
            self._campaigns.values(),
            key=lambda c: c.created_at,
            reverse=True,
        )
        for camp in ordered:
            self._refresh_campaign_cost(camp)
        global_spend, global_cap = self._global_spend_and_cap()
        return CampaignListResponse(
            campaigns=[self._summarize(c) for c in ordered],
            global_spend_usd=global_spend,
            global_cap_usd=global_cap,
        )

    async def get_campaign(self, thread_id: str) -> CampaignDetail:
        """Return the full ``CampaignDetail`` for ``thread_id``."""
        await self._ensure_started()
        campaign = self._campaigns.get(thread_id)
        if campaign is None:
            msg = f"Campaign '{thread_id}' not found"
            raise CampaignNotFoundError(msg)
        campaign.resumable = campaign.status in RESUMABLE_STATUSES
        self._refresh_campaign_cost(campaign)
        return campaign.model_copy(deep=True)

    @staticmethod
    def _build_initial_graph_state(campaign: CampaignDetail) -> dict[str, object]:
        """Build the initial ``GraphState`` dictionary from a campaign's brief & config."""
        config = campaign.config
        return {
            "thread_id": campaign.thread_id,
            "user_demand": campaign.demand,
            "post_mode": config.mode,
            "llm_provider": config.provider,
            "reasoning_model": config.reasoning_model,
            "image_model": config.image_model,
            "video_model": config.video_model,
            "thinking_level": config.thinking_level,
            "messages": [],
            "iteration_count": {
                "editor_critic": 0,
                "researcher": 0,
                "human_editor": 0,
                "safety": 0,
            },
            "pause_for_topic_selection": config.pause_for_topic,
            "generate_images": config.generate_images,
            "generate_video": config.generate_video,
            "image_count": config.image_count,
            "safety_agent_enabled": True,
            "dry_run": True,
        }

    async def create_campaign(self, req: CreateCampaignRequest) -> CreateCampaignResponse:
        """Create a campaign record, enforce pre-flight budget, and start async execution."""
        await self._ensure_started()
        thread_id = f"camp_{uuid4().hex[:12]}"
        try:
            _check_tracker_budget(self.cost_tracker, thread_id, estimated_usd=0.0)
        except BudgetExceededError as exc:
            msg = f"Global budget cap reached: {exc}"
            raise CampaignBudgetError(msg) from exc

        now = utc_now_iso()
        def_reasoning, def_image, def_video = default_models_for_provider(req.provider)
        reasoning_model = (req.reasoning_model or "").strip() or def_reasoning
        image_model = (req.image_model or "").strip() or def_image
        video_model = (req.video_model or "").strip() or def_video

        config = CampaignConfig(
            mode=req.mode,
            pause_for_topic=req.pause_for_topic,
            generate_images=req.generate_images,
            generate_video=req.generate_video,
            image_count=req.image_count,
            image_resolution=req.image_resolution,
            image_aspect_ratio=req.image_aspect_ratio,
            image_background=req.image_background,
            image_output_format=req.image_output_format,
            image_output_quality=req.image_output_quality,
            image_style_preset=req.image_style_preset,
            image_negative_prompt=req.image_negative_prompt,
            image_seed=req.image_seed,
            budget_cap_usd=min(req.budget_cap_usd, self._global_budget_cap_usd),
            provider=req.provider,
            reasoning_model=reasoning_model,
            image_model=image_model,
            video_model=video_model,
            thinking_level=req.thinking_level,
            video_resolution=req.video_resolution,
            video_aspect_ratio=req.video_aspect_ratio,
            video_duration_s=req.video_duration_s,
            video_generate_audio=req.video_generate_audio,
            video_audio_prompt=req.video_audio_prompt,
            video_fps=req.video_fps,
            video_camera_motion=req.video_camera_motion,
            video_negative_prompt=req.video_negative_prompt,
            video_seed=req.video_seed,
        )
        self._set_tracker_thread_cap(thread_id, config.budget_cap_usd)
        campaign = CampaignDetail(
            thread_id=thread_id,
            demand=req.demand.strip(),
            mode=req.mode,
            status="running",
            active_node="guard",
            provider=config.provider,
            reasoning_model=config.reasoning_model,
            image_model=config.image_model,
            video_model=config.video_model,
            thinking_level=config.thinking_level,
            created_at=now,
            updated_at=now,
            config=config,
            cost=CampaignCostDetail(cap_usd=config.budget_cap_usd),
        )
        self._emit_event(
            campaign,
            "node_start",
            node="guard",
            message="Campaign started",
            data={
                "mode": req.mode,
                "pause_for_topic": req.pause_for_topic,
                "provider": config.provider,
                "thinking_level": config.thinking_level,
            },
        )
        await self._persist_campaign(campaign)

        initial_state = self._build_initial_graph_state(campaign)
        self._thinking_node[thread_id] = "guard"
        self._spawn_pipeline_task(thread_id, initial_state)
        return CreateCampaignResponse(thread_id=thread_id, status=campaign.status)

    @staticmethod
    def _media_config_from_campaign(campaign: CampaignDetail) -> dict[str, object]:
        """Extract all image and video generation parameters from ``campaign.config``."""
        cfg = campaign.config
        return {
            "image_resolution": cfg.image_resolution,
            "image_aspect_ratio": cfg.image_aspect_ratio,
            "image_background": cfg.image_background,
            "image_output_format": cfg.image_output_format,
            "image_output_quality": cfg.image_output_quality,
            "image_style_preset": cfg.image_style_preset,
            "image_negative_prompt": cfg.image_negative_prompt,
            "image_seed": cfg.image_seed,
            "video_resolution": cfg.video_resolution,
            "video_aspect_ratio": cfg.video_aspect_ratio,
            "video_duration_s": cfg.video_duration_s,
            "video_generate_audio": cfg.video_generate_audio,
            "video_audio_prompt": cfg.video_audio_prompt,
            "video_fps": cfg.video_fps,
            "video_camera_motion": cfg.video_camera_motion,
            "video_negative_prompt": cfg.video_negative_prompt,
            "video_seed": cfg.video_seed,
        }

    @staticmethod
    def _apply_resume_media_overrides(
        campaign: CampaignDetail,
        req: ResumeCampaignRequest,
        overrides: dict[str, object],
    ) -> bool:
        """Apply optional image/video parameter overrides from ``ResumeCampaignRequest``."""
        media_fields = (
            "generate_images",
            "generate_video",
            "image_count",
            "image_resolution",
            "image_aspect_ratio",
            "image_background",
            "image_output_format",
            "image_output_quality",
            "image_style_preset",
            "image_negative_prompt",
            "image_seed",
            "video_resolution",
            "video_aspect_ratio",
            "video_duration_s",
            "video_generate_audio",
            "video_audio_prompt",
            "video_fps",
            "video_camera_motion",
            "video_negative_prompt",
            "video_seed",
        )
        graph_state_keys = {"generate_images", "generate_video", "image_count"}
        changed = False
        for field_name in media_fields:
            val = getattr(req, field_name)
            if val is not None:
                setattr(campaign.config, field_name, val)
                changed = True
                if field_name in graph_state_keys:
                    overrides[field_name] = val
        return changed

    def _apply_resume_budget_overrides(
        self,
        campaign: CampaignDetail,
        req: ResumeCampaignRequest,
    ) -> bool:
        """Apply and persist global & per-thread budget cap overrides before pre-flight."""
        cap_changed = False
        if req.global_cap_usd is not None:
            self._set_tracker_global_cap(req.global_cap_usd)
            cap_changed = True

        if req.budget_cap_usd is not None:
            new_cap = float(req.budget_cap_usd)
            campaign.config.budget_cap_usd = new_cap
            campaign.cost.cap_usd = new_cap
            self._set_tracker_thread_cap(campaign.thread_id, new_cap)
            cap_changed = True

        # If global spend has hit/exceeded the global ceiling and the user raised
        # budget_cap_usd (or passed global_cap_usd), auto-extend the global cap cleanly
        # so resuming a campaign is never permanently locked behind historical spend.
        if req.budget_cap_usd is not None or req.global_cap_usd is not None:
            global_spend, global_cap = self._global_spend_and_cap()
            if global_spend >= global_cap - _COST_EPSILON:
                new_thread_cap = campaign.config.budget_cap_usd
                needed_global = max(
                    self._global_budget_cap_usd,
                    global_cap,
                    global_spend + max(new_thread_cap - campaign.cost.total_usd, 1.0),
                )
                self._set_tracker_global_cap(round(needed_global, 2))
                cap_changed = True
        return cap_changed

    def _apply_resume_overrides(
        self,
        campaign: CampaignDetail,
        req: ResumeCampaignRequest,
    ) -> dict[str, object]:
        """Apply optional resume config overrides and return changed LangGraph state keys."""
        overrides: dict[str, object] = {}
        provider_changed = req.provider is not None and req.provider != campaign.provider
        new_provider: ProviderName = req.provider or campaign.provider
        def_reasoning, def_image, def_video = default_models_for_provider(new_provider)

        if provider_changed:
            campaign.provider = new_provider
            campaign.config.provider = new_provider
            overrides["llm_provider"] = new_provider

        req_reasoning = (req.reasoning_model or "").strip()
        if req_reasoning:
            campaign.reasoning_model = req_reasoning
            campaign.config.reasoning_model = req_reasoning
            overrides["reasoning_model"] = req_reasoning
        elif provider_changed:
            campaign.reasoning_model = def_reasoning
            campaign.config.reasoning_model = def_reasoning
            overrides["reasoning_model"] = def_reasoning

        req_image = (req.image_model or "").strip()
        if req_image:
            campaign.image_model = req_image
            campaign.config.image_model = req_image
            overrides["image_model"] = req_image
        elif provider_changed:
            campaign.image_model = def_image
            campaign.config.image_model = def_image
            overrides["image_model"] = def_image

        req_video = (req.video_model or "").strip()
        if req_video:
            campaign.video_model = req_video
            campaign.config.video_model = req_video
            overrides["video_model"] = req_video
        elif provider_changed:
            campaign.video_model = def_video
            campaign.config.video_model = def_video
            overrides["video_model"] = def_video

        if req.thinking_level is not None:
            campaign.thinking_level = req.thinking_level
            campaign.config.thinking_level = req.thinking_level
            overrides["thinking_level"] = req.thinking_level

        media_changed = self._apply_resume_media_overrides(campaign, req, overrides)
        cap_changed = self._apply_resume_budget_overrides(campaign, req)

        if overrides or media_changed or cap_changed:
            # Rebuild graph with updated provider/model/thinking/media/cap on same checkpointer.
            self._graphs.pop(campaign.thread_id, None)
        return overrides

    @staticmethod
    def _extract_snapshot_interrupts(snapshot: object) -> list[object]:
        """Extract any pending LangGraph interrupt items from a ``StateSnapshot``."""
        if snapshot is None:
            return []
        tasks = getattr(snapshot, "tasks", None)
        if not isinstance(tasks, tuple | list):
            return []
        found: list[object] = []
        for task_item in tasks:
            intr = getattr(task_item, "interrupts", None)
            if not intr:
                continue
            if isinstance(intr, tuple | list):
                found.extend(intr)
            else:
                found.append(intr)
        return found

    @staticmethod
    def _extract_snapshot_next_nodes(snapshot: object) -> list[str]:
        """Extract pending ``next`` node names from a LangGraph ``StateSnapshot``."""
        if snapshot is None:
            return []
        raw_next = getattr(snapshot, "next", None)
        if isinstance(raw_next, tuple | list):
            return [str(node) for node in raw_next if node]
        return []

    def _hydrate_from_snapshot_values(
        self,
        campaign: CampaignDetail,
        snapshot: object,
    ) -> None:
        """Backfill missing campaign artefacts from saved checkpoint ``snapshot.values``."""
        values = getattr(snapshot, "values", None)
        if not isinstance(values, Mapping):
            return
        plain = cast("Mapping[str, object]", values)
        self._project_discovery_delta(campaign, plain)
        self._project_content_delta(campaign, campaign.last_completed_node or "writer", plain)
        self._project_review_delta(campaign, plain)

    async def _resume_from_snapshot(
        self,
        campaign: CampaignDetail,
        graph: CompiledGraphProtocol,
        config: dict[str, object],
        snapshot: object | None,
        state_overrides: dict[str, object],
    ) -> CampaignDetail:
        """Dispatch checkpoint resume across Case A (interrupt), Case B (next), or Case C."""
        thread_id = campaign.thread_id

        # Case A: Saved checkpoint paused at topic_checkpoint / human_checkpoint interrupt.
        pending_interrupts = self._extract_snapshot_interrupts(snapshot)
        if pending_interrupts:
            campaign.error = None
            self._hydrate_from_snapshot_values(campaign, snapshot)
            self._handle_interrupt_chunk(campaign, pending_interrupts)
            is_topic = (
                campaign.interrupt is not None and campaign.interrupt.kind == "topic_selection"
            )
            label = "topic selection" if is_topic else "human review"
            self._record_activity(
                campaign,
                "activity",
                f"Restored waiting checkpoint ({label})",
                node=campaign.active_node,
                meta={"resume_mode": "interrupt_restore", "status": campaign.status},
            )
            await self._persist_campaign(campaign)
            return campaign.model_copy(deep=True)

        # Case B: Saved checkpoint mid-pipeline with pending next node(s) -> astream(None, config).
        next_nodes = self._extract_snapshot_next_nodes(snapshot)
        if next_nodes:
            next_node = next_nodes[0]
            if state_overrides:
                aupdate = getattr(graph, "aupdate_state", None)
                if callable(aupdate):
                    with suppress(Exception):
                        await cast("Awaitable[object]", aupdate(config, state_overrides))
            campaign.error = None
            campaign.interrupt = None
            campaign.status = "running"
            campaign.resumable = False
            campaign.active_node = next_node
            campaign.live_thinking = ""
            self._thinking_node[thread_id] = next_node
            self._record_activity(
                campaign,
                "activity",
                f"Resuming from checkpoint (next: {next_node})",
                node=next_node,
                detail=f"Last completed: {campaign.last_completed_node or 'start'}",
                meta={"resume_mode": "checkpoint", "next_node": next_node},
            )
            self._emit_event(
                campaign,
                "node_start",
                node=next_node,
                message=f"Resuming from checkpoint (next: {next_node})",
                data={"resume_mode": "checkpoint", "next_node": next_node},
            )
            await self._persist_campaign(campaign)
            self._spawn_pipeline_task(thread_id, None)
            return campaign.model_copy(deep=True)

        # Case C: No usable checkpoint (e.g. failed before node 1) -> restart cleanly.
        campaign.error = None
        campaign.interrupt = None
        campaign.status = "running"
        campaign.resumable = False
        campaign.active_node = "guard"
        campaign.live_thinking = ""
        self._thinking_node[thread_id] = "guard"
        self._record_activity(
            campaign,
            "activity",
            "Restarting campaign from saved brief (no checkpoint)",
            node="guard",
            meta={"resume_mode": "restart"},
        )
        self._emit_event(
            campaign,
            "node_start",
            node="guard",
            message="Restarting campaign from start",
            data={"resume_mode": "restart"},
        )
        await self._persist_campaign(campaign)
        self._spawn_pipeline_task(thread_id, self._build_initial_graph_state(campaign))
        return campaign.model_copy(deep=True)

    async def resume_campaign(
        self,
        thread_id: str,
        req: ResumeCampaignRequest | None = None,
    ) -> CampaignDetail:
        """Resume any interrupted, failed, or capped campaign from its saved checkpoint."""
        await self._ensure_started()
        campaign = self._require_campaign(thread_id)
        resume_req = req or ResumeCampaignRequest()

        if campaign.status == "running":
            msg = f"Campaign '{thread_id}' is already running"
            raise CampaignConflictError(msg)
        if campaign.status in {"awaiting_topic", "awaiting_review"}:
            return await self.get_campaign(thread_id)
        if campaign.status not in RESUMABLE_STATUSES:
            msg = f"Campaign '{thread_id}' is not resumable (status={campaign.status})"
            raise CampaignConflictError(msg)

        prior_status = campaign.status
        self._refresh_campaign_cost(campaign)
        state_overrides = self._apply_resume_overrides(campaign, resume_req)

        # Ensure any finishing prior pipeline task flushes its SQLite checkpoint cleanly.
        prev_task = self._tasks.get(thread_id)
        if prev_task is not None and not prev_task.done():
            with suppress(asyncio.CancelledError, Exception):
                await asyncio.wait_for(asyncio.shield(prev_task), timeout=2.0)

        graph = await self._get_or_create_graph(campaign)
        config: dict[str, object] = {"configurable": {"thread_id": thread_id}}
        snapshot: object | None = None
        with suppress(Exception):
            snapshot = await graph.aget_state(config)

        # Case A (restoring a waiting topic/review interrupt) incurs $0.00 cost — skip pre-flight!
        if not self._extract_snapshot_interrupts(snapshot):
            self._refresh_campaign_cost(campaign)
            try:
                _check_tracker_budget(self.cost_tracker, thread_id, estimated_usd=0.0)
            except BudgetExceededError as exc:
                msg = f"Budget cap exceeded before resume: {exc}"
                raise CampaignBudgetError(msg) from exc
            if (
                prior_status == "capped"
                and campaign.cost.total_usd >= campaign.config.budget_cap_usd - _COST_EPSILON
            ):
                msg = (
                    f"Campaign budget cap (${campaign.config.budget_cap_usd:.2f}) reached "
                    f"(spent ${campaign.cost.total_usd:.4f}); raise budget_cap_usd to resume"
                )
                raise CampaignBudgetError(msg)

        return await self._resume_from_snapshot(campaign, graph, config, snapshot, state_overrides)

    async def select_topic(
        self,
        thread_id: str,
        req: SelectTopicRequest,
    ) -> CampaignDetail:
        """Select a proposed topic angle and resume the LangGraph ``topic_checkpoint``."""
        await self._ensure_started()
        campaign = self._require_campaign(thread_id)
        if campaign.status != "awaiting_topic":
            msg = f"Campaign '{thread_id}' is not awaiting topic (status={campaign.status})"
            raise CampaignConflictError(msg)

        selected: TopicAlternativeItem | None = None
        if campaign.topic_alternatives:
            if req.index >= len(campaign.topic_alternatives):
                msg = (
                    f"Topic index {req.index} out of range "
                    f"(0..{len(campaign.topic_alternatives) - 1})"
                )
                raise CampaignValidationError(msg)
            chosen = campaign.topic_alternatives[req.index]
            selected = chosen.model_copy(
                update={
                    "title": req.custom_title or chosen.title,
                    "angle": req.custom_angle or chosen.angle,
                }
            )
        elif req.custom_title:
            selected = TopicAlternativeItem(
                index=req.index,
                title=req.custom_title,
                angle=req.custom_angle or req.custom_title,
            )
        else:
            msg = "No topic alternatives available and no custom_title provided"
            raise CampaignValidationError(msg)

        campaign.selected_topic = selected
        campaign.status = "running"
        campaign.resumable = False
        campaign.interrupt = None
        campaign.active_node = "researcher"
        campaign.live_thinking = ""
        self._thinking_node[thread_id] = "researcher"
        self._emit_event(
            campaign,
            "state_update",
            node="topic_checkpoint",
            message=f"Selected angle: {selected.title}",
            data={"selected_topic": selected.model_dump(mode="json")},
        )
        await self._persist_campaign(campaign)

        decision = _build_topic_decision_payload(req)
        self._spawn_pipeline_task(thread_id, Command(resume=decision))
        return campaign.model_copy(deep=True)

    async def patch_thread(
        self,
        thread_id: str,
        req: PatchThreadRequest,
    ) -> CampaignDetail:
        """Persist inline user tweet edits and tweet-to-media attachments."""
        await self._ensure_started()
        campaign = self._require_campaign(thread_id)

        cleaned_posts = list(req.posts)
        prev_thread = campaign.x_thread or XThreadDetail()
        attachments = (
            dict(req.attachments) if req.attachments is not None else dict(prev_thread.attachments)
        )

        if req.attachments is not None:
            asset_to_tweet: dict[str, int] = {}
            for tweet_idx, asset_ids in req.attachments.items():
                for aid in asset_ids:
                    asset_to_tweet[aid] = tweet_idx
            for asset in campaign.media:
                asset.attached_tweet_index = asset_to_tweet.get(asset.asset_id)

        campaign.x_thread = XThreadDetail(
            posts=cleaned_posts,
            hashtags=_extract_hashtags(cleaned_posts) or prev_thread.hashtags,
            estimated_impressions=prev_thread.estimated_impressions,
            attachments=attachments,
        )
        campaign.draft_markdown = _render_thread_markdown(cleaned_posts)
        self._append_draft_history(
            campaign,
            cleaned_posts,
            campaign.draft_markdown,
            source="user_edit",
            note="Inline composer edit",
        )
        self._emit_event(
            campaign,
            "state_update",
            node="editor",
            message="Saved inline thread edits",
            data={"tweet_count": len(cleaned_posts)},
        )
        await self._persist_campaign(campaign)
        return campaign.model_copy(deep=True)

    async def polish_thread(
        self,
        thread_id: str,
        req: PolishRequest,
    ) -> CampaignDetail:
        """Run Gemini Neon AI polish on the entire thread or a single tweet."""
        await self._ensure_started()
        campaign = self._require_campaign(thread_id)
        if campaign.x_thread is None or not campaign.x_thread.posts:
            msg = f"Campaign '{thread_id}' has no X thread draft to polish yet"
            raise CampaignConflictError(msg)

        posts = list(campaign.x_thread.posts)
        if req.tweet_index is not None and req.tweet_index >= len(posts):
            msg = f"tweet_index {req.tweet_index} out of range (0..{len(posts) - 1})"
            raise CampaignValidationError(msg)

        try:
            _check_tracker_budget(
                self.cost_tracker,
                thread_id,
                estimated_usd=_DEFAULT_POLISH_ESTIMATE_USD,
            )
        except BudgetExceededError as exc:
            campaign.status = "capped"
            campaign.error = str(exc)
            await self._persist_campaign(campaign)
            msg = f"Budget cap exceeded before polish: {exc}"
            raise CampaignBudgetError(msg) from exc

        try:
            with activity_scope(self._make_activity_callback(campaign), node="editor"):
                if self._polish_fn is not None:
                    polished_posts = await self._polish_fn(
                        posts,
                        req.instruction,
                        req.tweet_index,
                        thread_id,
                    )
                else:
                    polished_posts = await self._default_polish(
                        campaign,
                        posts,
                        req,
                    )
        except BudgetExceededError as exc:
            campaign.status = "capped"
            campaign.error = str(exc)
            await self._persist_campaign(campaign)
            msg = f"Budget cap exceeded during polish: {exc}"
            raise CampaignBudgetError(msg) from exc

        if not polished_posts:
            msg = "Polish returned an empty thread"
            raise CampaignValidationError(msg)

        campaign.x_thread = campaign.x_thread.model_copy(
            update={
                "posts": polished_posts,
                "hashtags": _extract_hashtags(polished_posts) or campaign.x_thread.hashtags,
            }
        )
        campaign.draft_markdown = _render_thread_markdown(polished_posts)
        self._append_draft_history(
            campaign,
            polished_posts,
            campaign.draft_markdown,
            source="polish",
            note=req.instruction,
        )
        if self._refresh_campaign_cost(campaign):
            self._emit_cost_tick(campaign)
        self._emit_event(
            campaign,
            "state_update",
            node="editor",
            message=f"Polished draft: {req.instruction}",
            data={"tweet_index": req.tweet_index, "version": len(campaign.draft_history)},
        )
        await self._persist_campaign(campaign)
        return campaign.model_copy(deep=True)

    async def regenerate_media(
        self,
        thread_id: str,
        req: RegenerateMediaRequest,
    ) -> RegenerateMediaResponse:
        """Generate or regenerate a Nano Banana 3 image or Google Omni 1.2 Flash video asset."""
        await self._ensure_started()
        campaign = self._require_campaign(thread_id)
        if req.kind == "video":
            vid_res = req.video_resolution or req.resolution or campaign.config.video_resolution
            vid_dur = (
                req.video_duration_s
                if req.video_duration_s is not None
                else (
                    req.duration_s
                    if req.duration_s is not None
                    else campaign.config.video_duration_s
                )
            )
            estimate = _estimate_video_usd(vid_res, vid_dur)
        else:
            img_res = req.image_resolution or req.resolution or campaign.config.image_resolution
            estimate = _IMAGE_RESOLUTION_ESTIMATE_USD.get(img_res, _DEFAULT_IMAGE_ESTIMATE_USD)
        try:
            _check_tracker_budget(self.cost_tracker, thread_id, estimated_usd=estimate)
        except BudgetExceededError as exc:
            campaign.status = "capped"
            campaign.error = str(exc)
            await self._persist_campaign(campaign)
            msg = f"Budget cap exceeded before media generation: {exc}"
            raise CampaignBudgetError(msg) from exc

        asset = await self._invoke_media_generator(campaign, req)
        asset = self._upsert_media_asset(campaign, req, asset)

        self._sync_media_attachments_to_thread(campaign)
        if self._refresh_campaign_cost(campaign):
            self._emit_cost_tick(campaign)
        self._emit_event(
            campaign,
            "state_update",
            node="visual",
            message=f"Generated {req.kind} asset",
            data={"asset_id": asset.asset_id, "kind": asset.kind, "url": asset.url},
        )
        await self._persist_campaign(campaign)
        return RegenerateMediaResponse(
            asset=asset,
            media=list(campaign.media),
            cost=campaign.cost,
        )

    async def _invoke_media_generator(
        self,
        campaign: CampaignDetail,
        req: RegenerateMediaRequest,
    ) -> MediaAssetItem:
        """Dispatch to the image or video generator while translating budget/upstream errors."""
        thread_id = campaign.thread_id
        try:
            with activity_scope(self._make_activity_callback(campaign), node="visual"):
                if req.kind == "image":
                    if self._image_generator is not None:
                        return await self._image_generator(req, thread_id, self.drafts_dir)
                    return await self._default_generate_image(campaign, req)
                if self._video_generator is not None:
                    return await self._video_generator(req, thread_id, self.drafts_dir)
                return await self._default_generate_video(campaign, req)
        except BudgetExceededError as exc:
            campaign.status = "capped"
            campaign.error = str(exc)
            await self._persist_campaign(campaign)
            msg = f"Budget cap exceeded during media generation: {exc}"
            raise CampaignBudgetError(msg) from exc
        except MediaGenerationError:
            raise
        except Exception as exc:
            msg = f"Media generation failed: {exc}"
            raise MediaGenerationError(msg) from exc

    @staticmethod
    def _upsert_media_asset(
        campaign: CampaignDetail,
        req: RegenerateMediaRequest,
        asset: MediaAssetItem,
    ) -> MediaAssetItem:
        """Replace an existing campaign media item by ``asset_id`` or append a new one."""
        req_style = req.style or req.style_preset or req.image_style_preset or asset.style
        req_ratio = (
            (req.image_aspect_ratio if req.kind == "image" else req.video_aspect_ratio)
            or (req.aspect_ratio if "aspect_ratio" in req.model_fields_set else None)
            or asset.aspect_ratio
            or req.aspect_ratio
        )
        req_res = (
            (req.image_resolution if req.kind == "image" else req.video_resolution)
            or req.resolution
            or asset.resolution
        )
        req_fmt = req.image_output_format or req.output_format or asset.output_format
        req_fps = req.video_fps or req.fps or asset.fps
        req_audio = (
            asset.has_audio
            if asset.has_audio is not None
            else (
                req.video_generate_audio
                if req.video_generate_audio is not None
                else req.generate_audio
            )
        )
        req_seed = (
            asset.seed
            if asset.seed is not None
            else (
                (req.image_seed if req.kind == "image" else req.video_seed)
                if (req.image_seed if req.kind == "image" else req.video_seed) is not None
                else req.seed
            )
        )
        meta_updates: dict[str, object] = {
            "style": req_style,
            "aspect_ratio": req_ratio,
            "resolution": req_res,
            "output_format": req_fmt,
            "fps": req_fps,
            "has_audio": req_audio,
            "seed": req_seed,
        }
        if req.asset_id is not None:
            for idx, existing in enumerate(campaign.media):
                if existing.asset_id == req.asset_id:
                    target_tweet = (
                        req.attached_tweet_index
                        if req.attached_tweet_index is not None
                        else existing.attached_tweet_index
                    )
                    updated = asset.model_copy(
                        update={
                            "asset_id": req.asset_id,
                            "attached_tweet_index": target_tweet,
                            **meta_updates,
                        }
                    )
                    campaign.media[idx] = updated
                    return updated

        appended = asset.model_copy(
            update={
                "attached_tweet_index": (
                    req.attached_tweet_index
                    if req.attached_tweet_index is not None
                    else asset.attached_tweet_index
                ),
                **meta_updates,
            }
        )
        campaign.media.append(appended)
        return appended

    def _ensure_on_demand_safety_allowance(self, campaign: CampaignDetail) -> None:
        """Grant a small per-thread allowance for on-demand safety when under global cap."""
        self._refresh_campaign_cost(campaign)
        global_spend, global_cap = self._global_spend_and_cap()
        if global_spend >= global_cap - _COST_EPSILON:
            return
        tracker_budget = self.cost_tracker.get_budget(campaign.thread_id)
        current_cap = (
            tracker_budget.cap_usd if tracker_budget is not None else campaign.config.budget_cap_usd
        )
        needed_cap = round(campaign.cost.total_usd + _ON_DEMAND_SAFETY_ALLOWANCE_USD, 6)
        if current_cap < needed_cap - _COST_EPSILON:
            new_cap = self._set_tracker_thread_cap(campaign.thread_id, needed_cap)
            campaign.config.budget_cap_usd = max(campaign.config.budget_cap_usd, new_cap)
            campaign.cost.cap_usd = campaign.config.budget_cap_usd

    async def _default_on_demand_safety(self, campaign: CampaignDetail) -> SafetyDetail:
        """Execute real ``SafetyAgent`` with a low-thinking gateway for pre-publish checks."""
        from pred17ator.agents.safety import SafetyAgent  # noqa: PLC0415
        from pred17ator.config.loader import get_config  # noqa: PLC0415
        from pred17ator.config.models import ModelsConfig  # noqa: PLC0415
        from pred17ator.llm.prompts import PromptLoader  # noqa: PLC0415
        from pred17ator.safety.injection_guard import InjectionGuard  # noqa: PLC0415

        gateway = self._build_llm_gateway(
            thread_id=campaign.thread_id,
            provider=campaign.provider,
            model_override=campaign.reasoning_model,
            thinking_level="low",
        )
        prompt_loader = PromptLoader(
            root=_REPO_ROOT / "prompts" / "v1.0",
            lockfile=_REPO_ROOT / "config" / "prompts.lock.yaml",
        )
        guard = InjectionGuard()
        cfg = get_config("models")
        models_config = cfg if isinstance(cfg, ModelsConfig) else None
        agent = SafetyAgent(
            gateway=gateway,
            prompt_loader=prompt_loader,
            injection_guard=guard,
            models_config=models_config,
        )
        writer_output = _build_writer_output_for_publish(campaign)
        state = cast(
            "GraphState",
            {
                "thread_id": campaign.thread_id,
                "current_draft": writer_output,
                "iteration_count": {"safety": 0},
            },
        )
        result = await agent(state)
        parsed = _parse_safety(result.get("safety_report"))
        return parsed or _fail_closed_safety_detail(
            "SafetyAgent returned an unparseable report; failing closed."
        )

    async def _run_on_demand_safety(self, campaign: CampaignDetail) -> SafetyDetail:
        """Run fail-closed on-demand safety evaluation wrapped in ``activity_scope``."""
        self._ensure_on_demand_safety_allowance(campaign)
        with activity_scope(self._make_activity_callback(campaign), node="safety"):
            if self._safety_evaluator is not None:
                raw = await self._safety_evaluator(campaign)
                if isinstance(raw, SafetyDetail):
                    return raw
                parsed = _parse_safety(raw)
                return parsed or _fail_closed_safety_detail(
                    "Safety evaluator returned an unparseable result; failing closed."
                )
            return await self._default_on_demand_safety(campaign)

    async def _ensure_safety_passed_for_approval(
        self,
        campaign: CampaignDetail,
        *,
        posts_changed: bool,
    ) -> None:
        """Ensure the campaign passed safety (running on-demand safety when required)."""
        needs_on_demand = campaign.safety is None or (
            not _safety_allows_publish(campaign.safety)
            and (posts_changed or self._safety_evaluator is not None)
        )
        if needs_on_demand:
            try:
                campaign.safety = await self._run_on_demand_safety(campaign)
            except BudgetExceededError as exc:
                self._refresh_campaign_cost(campaign)
                await self._persist_campaign(campaign)
                msg = f"Budget cap exceeded before safety verification: {exc}"
                raise CampaignBudgetError(msg) from exc

            campaign.last_completed_node = "safety"
            if self._refresh_campaign_cost(campaign):
                self._emit_cost_tick(campaign)
            self._emit_event(
                campaign,
                "state_update",
                node="safety",
                message=(
                    "On-demand safety check passed"
                    if _safety_allows_publish(campaign.safety)
                    else "On-demand safety check blocked draft"
                ),
                data={
                    "passed": campaign.safety.passed,
                    "risk_score": campaign.safety.risk_score,
                    "recommended_action": campaign.safety.recommended_action,
                },
            )
            await self._persist_campaign(campaign)

        if not _safety_allows_publish(campaign.safety):
            campaign.human_approved = False
            await self._persist_campaign(campaign)
            msg = "Draft failed safety checks and cannot be approved for publishing"
            raise CampaignConflictError(msg)

    async def _submit_revise_review(
        self,
        campaign: CampaignDetail,
        req: ReviewRequest,
    ) -> CampaignDetail:
        """Resume an active ``awaiting_review`` checkpoint with a revision request."""
        thread_id = campaign.thread_id
        if campaign.status != "awaiting_review":
            msg = (
                f"Campaign '{thread_id}' is not awaiting review for revision "
                f"(status={campaign.status})"
            )
            raise CampaignConflictError(msg)

        if req.edited_posts is not None:
            await self.patch_thread(thread_id, PatchThreadRequest(posts=req.edited_posts))
            campaign = self._require_campaign(thread_id)

        idempotency_key = (
            campaign.interrupt.idempotency_key
            if campaign.interrupt is not None
            else f"{thread_id}:human:{len(campaign.draft_history)}"
        )
        hmac_token = self._generate_hmac(idempotency_key)
        feedback_text = req.feedback or "Please revise the draft based on review."
        decision_obj = _build_human_decision(
            approved=False,
            hmac_token=hmac_token,
            feedback_text=feedback_text,
            sentiment="revise",
            edited_posts=req.edited_posts,
        )
        campaign.human_approved = False
        campaign.status = "running"
        campaign.resumable = False
        campaign.interrupt = None
        campaign.active_node = "editor"
        campaign.live_thinking = ""
        self._thinking_node[thread_id] = "editor"
        self._emit_event(
            campaign,
            "state_update",
            node="human",
            message="Revision requested",
            data={"decision": "revise", "feedback": feedback_text},
        )
        await self._persist_campaign(campaign)
        self._spawn_pipeline_task(thread_id, Command(resume=decision_obj))
        return campaign.model_copy(deep=True)

    async def _submit_approve_review(
        self,
        campaign: CampaignDetail,
        req: ReviewRequest,
    ) -> CampaignDetail:
        """Verify safety on demand (when missing/failed) and approve the X draft."""
        thread_id = campaign.thread_id
        if campaign.status not in _REVIEWABLE_STATUSES:
            msg = f"Campaign '{thread_id}' is not awaiting review (status={campaign.status})"
            raise CampaignConflictError(msg)
        if campaign.x_thread is None or not campaign.x_thread.posts:
            msg = f"Campaign '{thread_id}' has no generated X draft posts to approve"
            raise CampaignConflictError(msg)

        posts_changed = req.edited_posts is not None and list(req.edited_posts) != list(
            campaign.x_thread.posts
        )
        if req.edited_posts is not None:
            await self.patch_thread(thread_id, PatchThreadRequest(posts=req.edited_posts))
            campaign = self._require_campaign(thread_id)

        await self._ensure_safety_passed_for_approval(campaign, posts_changed=posts_changed)

        idempotency_key = (
            campaign.interrupt.idempotency_key
            if campaign.interrupt is not None
            else f"{thread_id}:human:{len(campaign.draft_history)}"
        )
        hmac_token = self._generate_hmac(idempotency_key)
        has_human_interrupt = (
            campaign.status == "awaiting_review"
            and campaign.interrupt is not None
            and campaign.interrupt.kind == "human_review"
        )
        if has_human_interrupt:
            decision_obj = _build_human_decision(
                approved=True,
                hmac_token=hmac_token,
                feedback_text=None,
                sentiment="approve",
                edited_posts=req.edited_posts,
            )
            await self._resume_human_terminal(
                campaign,
                decision_obj,
                approved=True,
                note="Approved by reviewer",
            )
            return campaign.model_copy(deep=True)

        campaign.human_approved = True
        campaign.status = "approved"
        campaign.resumable = False
        campaign.error = None
        campaign.interrupt = None
        campaign.active_node = None
        campaign.last_completed_node = "human"
        self._emit_event(
            campaign,
            "state_update",
            node="human",
            message="Approved by reviewer (safety verified)",
            data={"decision": "approve", "human_approved": True, "status": "approved"},
        )
        self._record_activity(
            campaign,
            "activity",
            "Draft approved by reviewer (safety verified)",
            node="human",
            meta={"decision": "approve", "human_approved": True, "status": "approved"},
        )
        await self._persist_campaign(campaign)
        return campaign.model_copy(deep=True)

    async def _submit_reject_review(
        self,
        campaign: CampaignDetail,
        req: ReviewRequest,
    ) -> CampaignDetail:
        """Reject a draft from ``awaiting_review``, ``approved``, or paused states."""
        thread_id = campaign.thread_id
        if campaign.status not in _REVIEWABLE_STATUSES:
            msg = f"Campaign '{thread_id}' is not awaiting review (status={campaign.status})"
            raise CampaignConflictError(msg)

        if req.edited_posts is not None:
            await self.patch_thread(thread_id, PatchThreadRequest(posts=req.edited_posts))
            campaign = self._require_campaign(thread_id)

        idempotency_key = (
            campaign.interrupt.idempotency_key
            if campaign.interrupt is not None
            else f"{thread_id}:human:{len(campaign.draft_history)}"
        )
        hmac_token = self._generate_hmac(idempotency_key)
        reject_text = req.feedback or "Rejected by reviewer"
        has_human_interrupt = (
            campaign.status == "awaiting_review"
            and campaign.interrupt is not None
            and campaign.interrupt.kind == "human_review"
        )
        if has_human_interrupt:
            decision_obj = _build_human_decision(
                approved=False,
                hmac_token=hmac_token,
                feedback_text=reject_text,
                sentiment="reject",
            )
            await self._resume_human_terminal(
                campaign,
                decision_obj,
                approved=False,
                note=reject_text,
            )
            return campaign.model_copy(deep=True)

        campaign.human_approved = False
        campaign.status = "failed"
        campaign.resumable = True
        campaign.active_node = None
        campaign.interrupt = None
        campaign.last_completed_node = "human"
        campaign.error = reject_text
        self._emit_event(
            campaign,
            "state_update",
            node="human",
            message=reject_text,
            data={"decision": "reject", "human_approved": False, "status": "failed"},
        )
        await self._persist_campaign(campaign)
        return campaign.model_copy(deep=True)

    async def submit_review(
        self,
        thread_id: str,
        req: ReviewRequest,
    ) -> CampaignDetail:
        """Process approve/revise/reject review decision with safety gate & HMAC signing."""
        await self._ensure_started()
        campaign = self._require_campaign(thread_id)
        if req.decision == "revise":
            return await self._submit_revise_review(campaign, req)
        if req.decision == "approve":
            return await self._submit_approve_review(campaign, req)
        return await self._submit_reject_review(campaign, req)

    async def handle_hmac_decision(
        self,
        thread_id: str,
        decision: str,
        key: str,
        token: str,
    ) -> HmacDecisionResponse:
        """Verify an HMAC deep-link token and resume the LangGraph human checkpoint."""
        await self._ensure_started()
        if not self._verify_hmac(key, token):
            msg = "Invalid or tampered HMAC token"
            raise HmacVerificationError(msg)

        campaign = self._require_campaign(thread_id)
        if (
            campaign.interrupt is not None
            and campaign.interrupt.kind == "human_review"
            and campaign.interrupt.idempotency_key
            and not hmac.compare_digest(campaign.interrupt.idempotency_key, key)
        ):
            msg = "HMAC idempotency key does not match the active review checkpoint"
            raise HmacVerificationError(msg)

        if decision == "approve":
            decision_obj = _build_human_decision(
                approved=True,
                hmac_token=token,
                sentiment="approve",
            )
            await self._resume_human_terminal(
                campaign,
                decision_obj,
                approved=True,
                note="Approved via signed HMAC link",
            )
            return HmacDecisionResponse(
                thread_id=thread_id,
                decision="approve",
                status=campaign.status,
                idempotency_key=key,
            )

        decision_obj = _build_human_decision(
            approved=False,
            hmac_token=token,
            feedback_text="Rejected via signed HMAC link",
            sentiment="reject",
        )
        await self._resume_human_terminal(
            campaign,
            decision_obj,
            approved=False,
            note="Rejected via signed HMAC link",
        )
        return HmacDecisionResponse(
            thread_id=thread_id,
            decision="reject",
            status=campaign.status,
            idempotency_key=key,
        )

    async def publish_campaign(
        self,
        thread_id: str,
        req: PublishCampaignRequest,
    ) -> CampaignDetail:
        """Publish (or Dry-Run verify) an approved, safety-passed X thread."""
        await self._ensure_started()
        campaign = self._require_campaign(thread_id)

        # Gate 1: Explicit safety failure blocks publishing immediately.
        if _safety_explicitly_failed(campaign.safety):
            msg = "Campaign failed or has not passed safety checks; publishing blocked"
            raise CampaignConflictError(msg)

        # Gate 2: Human approval required (BR-01).
        if not campaign.human_approved:
            msg = "Campaign must be human-approved before publishing to X"
            raise CampaignConflictError(msg)

        # Gate 3: Safety pass required (fail-closed when safety has never run).
        if not _safety_allows_publish(campaign.safety):
            msg = "Campaign failed or has not passed safety checks; publishing blocked"
            raise CampaignConflictError(msg)

        # Gate 3: X thread content & <= 280 char limit per post.
        if campaign.x_thread is None or not campaign.x_thread.posts:
            msg = "Campaign has no X posts to publish"
            raise CampaignValidationError(msg)
        for idx, post in enumerate(campaign.x_thread.posts):
            if not post.strip():
                msg = f"Post #{idx + 1} is empty"
                raise CampaignValidationError(msg)
            if len(post) > X_POST_CHAR_LIMIT:
                msg = f"Post #{idx + 1} exceeds {X_POST_CHAR_LIMIT} chars ({len(post)})"
                raise CampaignValidationError(msg)

        # Separate idempotency keys for dry_run vs live so dry-run checks never block live post,
        # while live publish retries remain strictly deduplicated by SideEffectLedger (BR-11).
        version = max(1, len(campaign.draft_history))
        idempotency_key = (
            f"{thread_id}:publisher.x:dry_run:{version}"
            if req.dry_run
            else f"{thread_id}:publisher.x:live"
        )

        if self._x_publish_fn is not None:
            receipt = await self._x_publish_fn(campaign, req.dry_run, idempotency_key)
        else:
            receipt = await self._default_publish_x(campaign, req.dry_run, idempotency_key)

        campaign.publish_receipt = receipt
        if not req.dry_run and receipt.status == "published":
            campaign.status = "published"
            campaign.active_node = None
            self._emit_event(
                campaign,
                "done",
                node="publisher",
                message="Published to X",
                data={"status": "published", "url": receipt.url, "tweet_urls": receipt.tweet_urls},
            )
        else:
            self._emit_event(
                campaign,
                "state_update",
                node="publisher",
                message=(
                    "X dry-run verification succeeded"
                    if req.dry_run
                    else f"X publish status: {receipt.status}"
                ),
                data={"receipt": receipt.model_dump(mode="json")},
            )
        await self._persist_campaign(campaign)
        return campaign.model_copy(deep=True)

    async def delete_campaign(self, thread_id: str) -> DeleteCampaignResponse:
        """Cancel any active task and delete the campaign record from SQLite."""
        await self._ensure_started()
        if thread_id not in self._campaigns:
            msg = f"Campaign '{thread_id}' not found"
            raise CampaignNotFoundError(msg)

        task = self._tasks.pop(thread_id, None)
        if task is not None:
            task.cancel()
            with suppress(asyncio.CancelledError, Exception):
                await task

        self._campaigns.pop(thread_id, None)
        self._graphs.pop(thread_id, None)
        self._subscribers.pop(thread_id, None)
        self._thinking_node.pop(thread_id, None)

        async with self._db_lock:
            if self._db is not None:
                await self._db.execute(
                    "DELETE FROM campaigns WHERE thread_id = ?",
                    (thread_id,),
                )
                await self._db.commit()

        return DeleteCampaignResponse(deleted=True, thread_id=thread_id)

    async def get_budget(self) -> BudgetResponse:
        """Return cumulative global spend, cap, modality/model breakdowns, and call history."""
        await self._ensure_started()
        tracker = self.cost_tracker
        global_spend, global_cap = self._global_spend_and_cap()
        by_modality: dict[str, float] = {}
        by_model: dict[str, float] = {}
        calls: list[BudgetCallItem] = []

        list_calls_fn = getattr(tracker, "list_calls", None)
        if callable(list_calls_fn):
            raw_calls = list_calls_fn(thread_id=None, limit=200)
            if isinstance(raw_calls, list):
                for idx, entry in enumerate(raw_calls):
                    cdict = _to_plain_dict(entry)
                    if cdict is None:
                        continue
                    cost_val = max(0.0, _as_float(cdict.get("cost_usd")))
                    mod = str(cdict.get("modality") or "text")
                    model_name = str(cdict.get("model") or DEFAULT_REASONING_MODEL)
                    by_modality[mod] = round(by_modality.get(mod, 0.0) + cost_val, 6)
                    by_model[model_name] = round(by_model.get(model_name, 0.0) + cost_val, 6)
                    calls.append(
                        BudgetCallItem(
                            id=str(cdict.get("id", idx + 1)),
                            thread_id=str(cdict.get("thread_id", "")),
                            agent=str(cdict.get("agent", "")),
                            model=model_name,
                            modality=mod,
                            cost_usd=round(cost_val, 6),
                            prompt_tokens=max(0, _as_int(cdict.get("prompt_tokens"))),
                            completion_tokens=max(0, _as_int(cdict.get("completion_tokens"))),
                            latency_ms=max(0, _as_int(cdict.get("latency_ms"))),
                            status=str(cdict.get("status", "ok")),
                            created_at=str(cdict.get("created_at") or cdict.get("timestamp") or ""),
                        )
                    )
        return BudgetResponse(
            global_spend_usd=global_spend,
            global_cap_usd=global_cap,
            by_modality=by_modality,
            by_model=by_model,
            calls=calls,
        )

    # -----------------------------------------------------------------------
    # Internal pipeline runner & state projection
    # -----------------------------------------------------------------------

    def _require_campaign(self, thread_id: str) -> CampaignDetail:
        """Look up a campaign in memory or raise ``CampaignNotFoundError``."""
        campaign = self._campaigns.get(thread_id)
        if campaign is None:
            msg = f"Campaign '{thread_id}' not found"
            raise CampaignNotFoundError(msg)
        return campaign

    def _spawn_pipeline_task(self, thread_id: str, graph_input: object) -> None:
        """Start or replace the background asyncio task executing ``thread_id``."""
        existing = self._tasks.get(thread_id)
        if existing is not None and not existing.done():
            existing.cancel()
        task = asyncio.create_task(
            self._run_pipeline_step(thread_id, graph_input),
            name=f"pred17-campaign-{thread_id}",
        )
        self._tasks[thread_id] = task

    async def _resume_human_terminal(
        self,
        campaign: CampaignDetail,
        decision: HumanCheckpointDecision,
        *,
        approved: bool,
        note: str,
    ) -> None:
        """Resume a terminal human review decision (approve or reject) synchronously."""
        thread_id = campaign.thread_id
        campaign.human_approved = approved
        campaign.interrupt = None
        campaign.active_node = "human"

        # If a live LangGraph instance is active with a pending interrupt, resume it now.
        graph = await self._get_or_create_graph(campaign)
        has_interrupt = await self._graph_has_pending_interrupt(graph, thread_id)
        if has_interrupt:
            await self._run_pipeline_step(thread_id, Command(resume=decision))
            # Ensure approved/rejected final status matches studio semantics.
            if approved and campaign.status not in {"published", "capped", "failed"}:
                campaign.status = "approved"
                campaign.human_approved = True
            elif not approved and campaign.status != "capped":
                campaign.status = "failed"
                campaign.human_approved = False
                campaign.error = note
            await self._persist_campaign(campaign)
            return

        if approved:
            campaign.status = "approved"
            campaign.active_node = None
            self._emit_event(
                campaign,
                "state_update",
                node="human",
                message=note,
                data={"human_approved": True, "status": "approved"},
            )
        else:
            campaign.status = "failed"
            campaign.active_node = None
            campaign.error = note
            self._emit_event(
                campaign,
                "done",
                node="human",
                message=note,
                data={"human_approved": False, "status": "failed"},
            )
        await self._persist_campaign(campaign)

    async def _graph_has_pending_interrupt(
        self,
        graph: CompiledGraphProtocol | None,
        thread_id: str,
    ) -> bool:
        """Check whether LangGraph's checkpointer currently holds an interrupt for ``thread_id``."""
        if graph is None:
            return False
        try:
            snapshot = await graph.aget_state({"configurable": {"thread_id": thread_id}})
        except Exception:
            return False
        next_nodes = getattr(snapshot, "next", None)
        if next_nodes:
            return True
        tasks = getattr(snapshot, "tasks", None)
        if isinstance(tasks, tuple | list):
            for task_item in tasks:
                if getattr(task_item, "interrupts", None):
                    return True
        return False

    async def _process_node_chunk(
        self,
        campaign: CampaignDetail,
        node_str: str,
        delta: object,
    ) -> None:
        """Apply one streamed node delta, recording ``node_end`` before routing ``node_start``."""
        campaign.active_node = node_str
        next_node: str | None = None
        if isinstance(delta, Mapping):
            next_node = self._apply_graph_delta(
                campaign,
                node_str,
                cast("Mapping[str, object]", delta),
            )
        if node_str != "supervisor":
            campaign.last_completed_node = node_str
        self._emit_event(
            campaign,
            "node_end",
            node=node_str,
            message=f"Completed {node_str}",
            data={
                "status": campaign.status,
                "last_completed_node": campaign.last_completed_node,
            },
        )
        if self._refresh_campaign_cost(campaign):
            self._emit_cost_tick(campaign)
        if next_node is not None and next_node != "end":
            campaign.active_node = next_node
            campaign.live_thinking = ""
            self._thinking_node[campaign.thread_id] = next_node
            self._emit_event(
                campaign,
                "node_start",
                node=next_node,
                message=f"Routing to {next_node}",
            )
        await self._persist_campaign(campaign)

    async def _run_pipeline_step(self, thread_id: str, graph_input: object) -> None:
        """Stream LangGraph node updates until completion, interrupt, budget cap, or error."""
        campaign = self._campaigns.get(thread_id)
        if campaign is None:
            return
        try:
            with activity_scope(
                self._make_activity_callback(campaign),
                node=campaign.active_node,
            ):
                graph = await self._get_or_create_graph(campaign)
                config: dict[str, object] = {"configurable": {"thread_id": thread_id}}
                interrupted = False
                pending_interrupt_chunk: object | None = None

                async for chunk in graph.astream(graph_input, config=config, stream_mode="updates"):
                    if "__interrupt__" in chunk:
                        pending_interrupt_chunk = chunk["__interrupt__"]
                        continue

                    for node_name, delta in chunk.items():
                        await self._process_node_chunk(campaign, str(node_name), delta)

                # Expose waiting interrupt status only after astream() finishes flushing SQLite.
                if pending_interrupt_chunk is not None:
                    interrupted = self._handle_interrupt_chunk(campaign, pending_interrupt_chunk)

                # Double-check LangGraph snapshot for interrupts if stream finished cleanly.
                if not interrupted:
                    interrupted = await self._inspect_snapshot_interrupt(campaign, graph, config)

                if not interrupted:
                    self._finalize_completed_campaign(campaign)
                await self._persist_campaign(campaign)
        except asyncio.CancelledError:
            raise
        except BudgetExceededError as exc:
            campaign.status = "capped"
            campaign.resumable = True
            campaign.active_node = None
            campaign.error = str(exc)
            self._refresh_campaign_cost(campaign)
            self._emit_event(
                campaign,
                "error",
                message=str(exc),
                data={"code": "budget.exceeded", "status": "capped"},
            )
            self._emit_event(campaign, "done", message="Campaign capped", data={"status": "capped"})
            await self._persist_campaign(campaign)
        except Exception as exc:
            logger.exception("campaign_pipeline_failed", thread_id=thread_id, error=str(exc))
            campaign.status = "failed"
            campaign.resumable = True
            campaign.active_node = None
            campaign.error = str(exc)
            self._emit_event(
                campaign,
                "error",
                message=str(exc),
                data={"status": "failed"},
            )
            self._emit_event(campaign, "done", message="Campaign failed", data={"status": "failed"})
            await self._persist_campaign(campaign)

    def _emit_cost_tick(self, campaign: CampaignDetail) -> None:
        """Emit a ``cost_tick`` WebSocket event with updated campaign and global spend."""
        global_spend, global_cap = self._global_spend_and_cap()
        self._emit_event(
            campaign,
            "cost_tick",
            message=f"Spend ${campaign.cost.total_usd:.4f}",
            data={
                "total_usd": campaign.cost.total_usd,
                "cap_usd": campaign.cost.cap_usd,
                "global_spend_usd": global_spend,
                "global_cap_usd": global_cap,
            },
        )

    def _handle_interrupt_chunk(self, campaign: CampaignDetail, raw_interrupts: object) -> bool:
        """Translate a LangGraph ``__interrupt__`` tuple into campaign interrupt state."""
        items = raw_interrupts if isinstance(raw_interrupts, tuple | list) else [raw_interrupts]
        if not items:
            return False
        first = items[0]
        raw_val = getattr(first, "value", first)
        payload = _to_plain_dict(raw_val) or {}

        raw_kind = str(payload.get("kind", ""))
        if raw_kind == "topic_selection" or "alternatives" in payload:
            kind: InterruptKind = "topic_selection"
            new_status: CampaignStatus = "awaiting_topic"
            raw_alts = payload.get("alternatives")
            if isinstance(raw_alts, list) and raw_alts:
                parsed_alts = [
                    item
                    for idx, alt in enumerate(raw_alts)
                    if (item := _parse_topic_item(alt, idx)) is not None
                ]
                if parsed_alts:
                    campaign.topic_alternatives = parsed_alts
        else:
            kind = "human_review"
            new_status = "awaiting_review"

        ikey = str(
            payload.get("idempotency_key")
            or f"{campaign.thread_id}:{kind}:{len(campaign.draft_history)}"
        )
        campaign.status = new_status
        campaign.resumable = new_status in RESUMABLE_STATUSES
        campaign.active_node = "topic_checkpoint" if kind == "topic_selection" else "human"
        campaign.interrupt = InterruptDetail(kind=kind, idempotency_key=ikey, payload=payload)
        self._emit_event(
            campaign,
            "interrupt",
            node=campaign.active_node,
            message=(
                "Awaiting topic angle selection"
                if kind == "topic_selection"
                else "Awaiting human review"
            ),
            data={"kind": kind, "idempotency_key": ikey, "status": new_status},
        )
        return True

    async def _inspect_snapshot_interrupt(
        self,
        campaign: CampaignDetail,
        graph: CompiledGraphProtocol,
        config: dict[str, object],
    ) -> bool:
        """Inspect ``aget_state`` for any pending interrupt not surfaced as a stream chunk."""
        try:
            snapshot = await graph.aget_state(config)
        except Exception:
            return False
        tasks = getattr(snapshot, "tasks", None)
        if isinstance(tasks, tuple | list):
            for task_item in tasks:
                intr = getattr(task_item, "interrupts", None)
                if intr:
                    return self._handle_interrupt_chunk(campaign, intr)
        return False

    def _finalize_completed_campaign(self, campaign: CampaignDetail) -> None:
        """Set final campaign status and emit ``done`` when LangGraph finishes without interrupt."""
        campaign.active_node = None
        campaign.interrupt = None
        if campaign.publish_receipt is not None and campaign.publish_receipt.status == "published":
            campaign.status = "published"
        elif campaign.human_approved:
            campaign.status = "approved"
        elif campaign.status == "running":
            campaign.status = "awaiting_review" if campaign.x_thread is not None else "failed"
        campaign.resumable = campaign.status in RESUMABLE_STATUSES
        self._emit_event(
            campaign,
            "done",
            message=f"Pipeline finished ({campaign.status})",
            data={"status": campaign.status},
        )

    def _apply_graph_delta(
        self,
        campaign: CampaignDetail,
        node_name: str,
        delta: Mapping[str, object],
    ) -> str | None:
        """Project a LangGraph node's state delta onto ``CampaignDetail``.

        Returns the next routed node name when ``routing_decision`` names a
        non-terminal target, so the caller records ``node_end`` strictly before
        emitting ``node_start`` for the next node.
        """
        raw_messages = delta.get("messages")
        if isinstance(raw_messages, list):
            self._project_messages(campaign, node_name, raw_messages)

        self._project_discovery_delta(campaign, delta)
        self._project_content_delta(campaign, node_name, delta)
        return self._project_review_delta(campaign, delta)

    def _project_discovery_delta(
        self,
        campaign: CampaignDetail,
        delta: Mapping[str, object],
    ) -> None:
        """Project Scout and TopicSelector state keys onto ``campaign``."""
        if "scout_signals" in delta:
            signals = _parse_scout_signals(delta["scout_signals"])
            if signals:
                campaign.scout_signals = signals

        raw_alts = delta.get("topic_alternatives")
        if isinstance(raw_alts, list):
            alts = [
                item
                for idx, entry in enumerate(raw_alts)
                if (item := _parse_topic_item(entry, idx)) is not None
            ]
            if alts:
                campaign.topic_alternatives = alts

        if delta.get("topic_proposal") is not None:
            parsed_topic = _parse_topic_item(delta["topic_proposal"], 0)
            if parsed_topic is not None:
                campaign.selected_topic = parsed_topic
                if not campaign.topic_alternatives:
                    campaign.topic_alternatives = [parsed_topic]

    def _project_content_delta(
        self,
        campaign: CampaignDetail,
        node_name: str,
        delta: Mapping[str, object],
    ) -> None:
        """Project Writer, Editor, and VisualArtist outputs onto ``campaign``."""
        if delta.get("current_draft") is not None:
            self._project_draft(campaign, delta["current_draft"], node_name)

        if delta.get("visual_assets") is not None:
            assets = _parse_media_assets(delta["visual_assets"])
            if assets:
                campaign.media = assets
                self._sync_media_attachments_to_thread(campaign)

    def _project_review_delta(
        self,
        campaign: CampaignDetail,
        delta: Mapping[str, object],
    ) -> str | None:
        """Project Critic, Safety, Human, Publisher, and Supervisor outputs onto ``campaign``."""
        raw_critics = delta.get("critic_history")
        if isinstance(raw_critics, list) and raw_critics:
            parsed_critic = _parse_critic(raw_critics[-1])
            if parsed_critic is not None:
                campaign.critic = parsed_critic

        if delta.get("safety_report") is not None:
            parsed_safety = _parse_safety(delta["safety_report"])
            if parsed_safety is not None:
                campaign.safety = parsed_safety

        if delta.get("human_approved") is not None:
            campaign.human_approved = bool(delta["human_approved"])

        if delta.get("publish_receipt") is not None:
            parsed_receipt = _parse_publish_receipt(delta["publish_receipt"])
            if parsed_receipt is not None:
                campaign.publish_receipt = parsed_receipt

        if delta.get("published") is True and campaign.publish_receipt is None:
            campaign.status = "published"

        routing = _to_plain_dict(delta.get("routing_decision"))
        if routing is not None and routing.get("next_node"):
            next_node = str(routing["next_node"])
            if next_node != "end":
                return next_node
        return None

    def _project_messages(
        self,
        campaign: CampaignDetail,
        node_name: str,
        messages: list[object],
    ) -> None:
        """Extract Scout signals, Topic alternatives, or Publisher receipts from AIMessages."""
        for msg in messages:
            additional = getattr(msg, "additional_kwargs", None)
            if isinstance(additional, Mapping) and isinstance(additional.get("alternatives"), list):
                alts = [
                    item
                    for idx, alt in enumerate(cast("list[object]", additional["alternatives"]))
                    if (item := _parse_topic_item(alt, idx)) is not None
                ]
                if alts:
                    campaign.topic_alternatives = alts

            content = getattr(msg, "content", None)
            if not isinstance(content, str) or not content.strip().startswith("{"):
                continue
            try:
                parsed = json.loads(content)
            except json.JSONDecodeError:
                continue
            if not isinstance(parsed, dict):
                continue
            if node_name == "scout" or "signals" in parsed:
                signals = _parse_scout_signals(parsed.get("signals"))
                if signals:
                    campaign.scout_signals = signals
            if node_name == "publisher" or "receipts" in parsed:
                receipt = _parse_publish_receipt(parsed)
                if receipt is not None:
                    campaign.publish_receipt = receipt

    def _project_draft(
        self,
        campaign: CampaignDetail,
        raw_draft: object,
        node_name: str,
    ) -> None:
        """Project ``WriterOutput`` into ``campaign.x_thread`` and ``draft_history``."""
        ddict = _to_plain_dict(raw_draft)
        if ddict is None:
            return
        x_dict = _to_plain_dict(ddict.get("x_thread")) or {}
        posts = _as_str_list(x_dict.get("thread_posts") or x_dict.get("posts"))
        draft_md = str(ddict.get("draft_markdown") or _render_thread_markdown(posts))
        if not posts and draft_md:
            posts = [draft_md[:X_POST_CHAR_LIMIT]]
        hashtags = _as_str_list(x_dict.get("hashtags")) or _extract_hashtags(posts)
        est_raw = x_dict.get("estimated_impressions")
        prev_attachments = campaign.x_thread.attachments if campaign.x_thread is not None else {}
        campaign.x_thread = XThreadDetail(
            posts=posts,
            hashtags=hashtags,
            estimated_impressions=_as_int(est_raw) if est_raw is not None else None,
            attachments=dict(prev_attachments),
        )
        campaign.draft_markdown = draft_md
        source: DraftSource = "revise" if node_name == "editor" else "pipeline"
        self._append_draft_history(campaign, posts, draft_md, source=source)

    def _append_draft_history(
        self,
        campaign: CampaignDetail,
        posts: list[str],
        draft_markdown: str,
        *,
        source: DraftSource,
        note: str | None = None,
    ) -> None:
        """Append a version snapshot to ``campaign.draft_history`` if content changed."""
        if campaign.draft_history and campaign.draft_history[-1].posts == posts:
            return
        campaign.draft_history.append(
            DraftHistoryItem(
                version=len(campaign.draft_history) + 1,
                posts=list(posts),
                draft_markdown=draft_markdown,
                source=source,
                note=note,
                created_at=utc_now_iso(),
            )
        )

    def _sync_media_attachments_to_thread(self, campaign: CampaignDetail) -> None:
        """Sync ``MediaAssetItem.attached_tweet_index`` onto ``campaign.x_thread.attachments``."""
        if campaign.x_thread is None:
            return
        attachments: dict[int, list[str]] = {}
        for asset in campaign.media:
            if asset.attached_tweet_index is not None:
                attachments.setdefault(asset.attached_tweet_index, []).append(asset.asset_id)
        campaign.x_thread = campaign.x_thread.model_copy(update={"attachments": attachments})

    # -----------------------------------------------------------------------
    # Default production integrations (used when DI overrides are not given)
    # -----------------------------------------------------------------------

    async def _open_checkpointer(self) -> object:
        """Open the shared ``AsyncSqliteSaver`` checkpointer."""
        import pred17ator.graph.checkpointer as cp_mod  # noqa: PLC0415

        async_factory = getattr(cp_mod, "create_async_sqlite_checkpointer", None)
        if callable(async_factory):
            saver = async_factory(self._checkpoints_db_path)
            if inspect.isawaitable(saver):
                saver = await saver
            self._checkpointer = saver
            return self._checkpointer

        from langgraph.checkpoint.sqlite.aio import AsyncSqliteSaver  # noqa: PLC0415

        if self._checkpoints_db_path != ":memory:":
            Path(self._checkpoints_db_path).parent.mkdir(parents=True, exist_ok=True)
        cm = AsyncSqliteSaver.from_conn_string(self._checkpoints_db_path)
        self._checkpointer_cm = cm
        self._checkpointer = await cm.__aenter__()
        return self._checkpointer

    async def _get_or_create_checkpointer(self) -> object:
        """Initialise the shared AsyncSqliteSaver checkpointer on demand without leaking."""
        if self._checkpointer is not None:
            return self._checkpointer
        if self._checkpointer_init_task is None or self._checkpointer_init_task.done():
            self._checkpointer_init_task = asyncio.create_task(self._open_checkpointer())
        self._checkpointer = await asyncio.shield(self._checkpointer_init_task)
        return self._checkpointer

    async def _get_or_create_graph(self, campaign: CampaignDetail) -> CompiledGraphProtocol:
        """Return or construct the compiled LangGraph for ``campaign.thread_id``."""
        cached = self._graphs.get(campaign.thread_id)
        if cached is not None:
            return cached

        checkpointer = await self._get_or_create_checkpointer()
        if self._graph_factory is not None:
            built = self._graph_factory(campaign.thread_id, campaign.config, checkpointer)
            graph = await built if inspect.isawaitable(built) else built
        else:
            graph = self._build_default_graph(campaign, checkpointer)
        self._graphs[campaign.thread_id] = graph
        return graph

    def _build_default_graph(
        self,
        campaign: CampaignDetail,
        checkpointer: object,
    ) -> CompiledGraphProtocol:
        """Wire the real X-only LangGraph pipeline with shared CostTracker & AsyncSqliteSaver."""
        from functools import partial  # noqa: PLC0415

        from pred17ator.agents import (  # noqa: PLC0415
            Critic,
            Editor,
            Publisher,
            Researcher,
            Scout,
            Supervisor,
            TopicSelector,
            Writer,
        )
        from pred17ator.agents._rule_engine import _RuleEngine  # noqa: PLC0415
        from pred17ator.config.loader import get_config  # noqa: PLC0415
        from pred17ator.config.models import ModelsConfig  # noqa: PLC0415
        from pred17ator.graph.builder import build_graph  # noqa: PLC0415
        import pred17ator.graph.interrupts as intr_mod  # noqa: PLC0415
        from pred17ator.llm.prompts import PromptLoader  # noqa: PLC0415
        from pred17ator.memory.chroma_store import ChromaStore  # noqa: PLC0415
        from pred17ator.safety.injection_guard import InjectionGuard  # noqa: PLC0415
        from pred17ator.tools.notifications import ChannelRegistry  # noqa: PLC0415
        from pred17ator.tools.registry import ToolRegistry  # noqa: PLC0415
        from pred17ator.tools.search.x_search import XSearchTool  # noqa: PLC0415

        gateway = self._build_llm_gateway(
            thread_id=campaign.thread_id,
            provider=campaign.provider,
            model_override=campaign.reasoning_model,
            thinking_level=campaign.thinking_level,
        )

        prompt_loader = PromptLoader(
            root=_REPO_ROOT / "prompts" / "v1.0",
            lockfile=_REPO_ROOT / "config" / "prompts.lock.yaml",
        )
        guard = InjectionGuard()
        memory = ChromaStore()
        tools = ToolRegistry()
        with suppress(Exception):
            tools.register(self._build_x_search_tool(XSearchTool, campaign.thread_id))  # type: ignore[arg-type]
        self._register_media_tools(tools, campaign)

        cfg = get_config("models")
        models_config = cfg if isinstance(cfg, ModelsConfig) else None
        rule_engine = _RuleEngine(_REPO_ROOT / "config" / "routing-v1.0.yaml")
        supervisor = self._build_supervisor(Supervisor, rule_engine, models_config, campaign)

        build_kwargs: dict[str, object] = {
            "supervisor": supervisor,
            "scout": Scout(
                gateway=gateway,
                injection_guard=guard,
                tool_registry=tools,
                prompt_loader=prompt_loader,
                models_config=models_config,
            ),
            "topic_selector": TopicSelector(
                gateway=gateway,
                prompt_loader=prompt_loader,
                models_config=models_config,
            ),
            "researcher": Researcher(
                gateway=gateway,
                memory_store=memory,
                tool_registry=tools,
                prompt_loader=prompt_loader,
                injection_guard=guard,
                models_config=models_config,
            ),
            "writer": Writer(
                gateway=gateway,
                memory_store=memory,
                prompt_loader=prompt_loader,
                injection_guard=guard,
                models_config=models_config,
            ),
            "editor": Editor(
                gateway=gateway,
                prompt_loader=prompt_loader,
                injection_guard=guard,
                models_config=models_config,
            ),
            "critic": Critic(
                gateway=gateway,
                prompt_loader=prompt_loader,
                models_config=models_config,
            ),
            "publisher": Publisher(
                prompt_loader=prompt_loader,
                models_config=models_config,
                thread_id=campaign.thread_id,
            ),
            "guard": guard,
            "human_checkpoint_fn": partial(
                intr_mod.human_checkpoint,
                channel_registry=ChannelRegistry([]),
                platform="x",
            ),
            "checkpointer": checkpointer,
        }
        self._attach_optional_graph_nodes(
            build_graph=build_graph,
            build_kwargs=build_kwargs,
            gateway=gateway,
            memory=memory,
            guard=guard,
            tools=tools,
            prompt_loader=prompt_loader,
            models_config=models_config,
            intr_mod=intr_mod,
            media_config=self._media_config_from_campaign(campaign),
        )
        compiled = build_graph(**build_kwargs)  # type: ignore[arg-type]
        return cast("CompiledGraphProtocol", compiled)

    def _build_x_search_tool(self, tool_cls: type[object], thread_id: str) -> object:
        """Construct ``XSearchTool`` wired with Grok 4.7 settings and shared CostTracker."""
        x_backend = "auto"
        grok_model = DEFAULT_GROK_X_SEARCH_MODEL
        with suppress(Exception):
            settings_mod = importlib.import_module("pred17ator.settings")
            settings = settings_mod.get_settings()
            x_backend = str(getattr(settings, "x_search_backend", "auto") or "auto")
            grok_model = (
                str(getattr(settings, "grok_x_search_model", DEFAULT_GROK_X_SEARCH_MODEL) or "")
                or DEFAULT_GROK_X_SEARCH_MODEL
            )
        params = inspect.signature(tool_cls.__init__).parameters
        kwargs: dict[str, object] = {}
        if "cost_tracker" in params:
            kwargs["cost_tracker"] = self.cost_tracker
        if "thread_id" in params:
            kwargs["thread_id"] = thread_id
        if "backend" in params:
            kwargs["backend"] = x_backend
        if "grok_model" in params:
            kwargs["grok_model"] = grok_model
        if "openrouter_api_key" in params:
            kwargs["openrouter_api_key"] = _resolve_openrouter_key()
        return tool_cls(**kwargs)

    def _build_supervisor(
        self,
        supervisor_cls: type[object],
        rule_engine: object,
        models_config: object,
        campaign: CampaignDetail,
    ) -> object:
        """Construct the Supervisor with shared CostTracker, thread_id & campaign cap."""
        sup_kwargs: dict[str, object] = {"rule_engine": rule_engine, "gateway": None}
        sup_params = inspect.signature(supervisor_cls.__init__).parameters
        if "cost_tracker" in sup_params:
            sup_kwargs["cost_tracker"] = self.cost_tracker
        if "thread_id" in sup_params:
            sup_kwargs["thread_id"] = campaign.thread_id
        if "cost_cap_usd" in sup_params:
            sup_kwargs["cost_cap_usd"] = campaign.config.budget_cap_usd
        if "models_config" in sup_params:
            sup_kwargs["models_config"] = models_config
        return supervisor_cls(**sup_kwargs)

    @staticmethod
    def _attach_optional_graph_nodes(
        *,
        build_graph: object,
        build_kwargs: dict[str, object],
        gateway: object,
        memory: object,
        guard: object,
        tools: object,
        prompt_loader: object,
        models_config: object,
        intr_mod: object,
        media_config: dict[str, object] | None = None,
    ) -> None:
        """Wire Wave-2 visual, safety, and topic_checkpoint nodes when accepted by build_graph."""
        from pred17ator.agents.safety import SafetyAgent  # noqa: PLC0415
        from pred17ator.agents.visual_artist import VisualArtist  # noqa: PLC0415

        build_params = inspect.signature(build_graph).parameters  # type: ignore[arg-type]
        if "visual_artist" in build_params:
            va_kwargs: dict[str, object] = {
                "gateway": gateway,
                "memory_store": memory,
                "tool_registry": tools,
                "prompt_loader": prompt_loader,
                "injection_guard": guard,
                "models_config": models_config,
            }
            if (
                media_config is not None
                and "media_config" in inspect.signature(VisualArtist.__init__).parameters
            ):
                va_kwargs["media_config"] = media_config
            build_kwargs["visual_artist"] = VisualArtist(**va_kwargs)  # type: ignore[arg-type]
        if "safety" in build_params or "safety_agent" in build_params:
            safety_key = "safety" if "safety" in build_params else "safety_agent"
            build_kwargs[safety_key] = SafetyAgent(
                gateway=gateway,  # type: ignore[arg-type]
                prompt_loader=prompt_loader,  # type: ignore[arg-type]
                injection_guard=guard,  # type: ignore[arg-type]
                memory_store=memory,  # type: ignore[arg-type]
                models_config=models_config,  # type: ignore[arg-type]
            )
        topic_cp_fn = getattr(intr_mod, "topic_checkpoint", None)
        if "topic_checkpoint_fn" in build_params and callable(topic_cp_fn):
            build_kwargs["topic_checkpoint_fn"] = topic_cp_fn

    def _build_llm_gateway(
        self,
        *,
        thread_id: str,
        provider: ProviderName,
        model_override: str | None,
        thinking_level: ThinkingLevel,
    ) -> LLMGateway:
        """Construct an ``LLMGateway`` wired with provider, model override, and thinking level."""
        from pred17ator.llm.gateway import LLMGateway  # noqa: PLC0415

        params = inspect.signature(LLMGateway.__init__).parameters
        accepts_any = any(p.kind == inspect.Parameter.VAR_KEYWORD for p in params.values())
        kwargs: dict[str, object] = {}
        if accepts_any or "cost_tracker" in params:
            kwargs["cost_tracker"] = self.cost_tracker
        if accepts_any or "thread_id" in params:
            kwargs["thread_id"] = thread_id
        if accepts_any or "provider" in params:
            kwargs["provider"] = provider
        if (accepts_any or "model_override" in params) and model_override:
            kwargs["model_override"] = model_override
        if accepts_any or "thinking_level" in params:
            kwargs["thinking_level"] = thinking_level
        if accepts_any or "api_key" in params:
            api_key = _resolve_provider_api_key(provider)
            if api_key:
                kwargs["api_key"] = api_key
        gateway = LLMGateway(**kwargs)  # type: ignore[arg-type]
        gateway.cost_tracker = self.cost_tracker
        gateway.thread_id = thread_id
        return gateway

    def _register_media_tools(self, tools: object, campaign: CampaignDetail) -> None:
        """Register OpenRouter and Direct Gemini image & video adapters on ToolRegistry."""
        register = getattr(tools, "register", None)
        if not callable(register):
            return
        specs: tuple[tuple[str, str, str, ProviderName, str], ...] = (
            (
                "pred17ator.tools.images.openrouter_image",
                "OpenRouterImageAdapter",
                "images",
                "openrouter",
                campaign.image_model,
            ),
            (
                "pred17ator.tools.videos.openrouter_video",
                "OpenRouterVideoAdapter",
                "videos",
                "openrouter",
                campaign.video_model,
            ),
            (
                "pred17ator.tools.images.gemini_image",
                "GeminiImageAdapter",
                "images",
                "gemini",
                campaign.image_model,
            ),
            (
                "pred17ator.tools.videos.gemini_video",
                "GeminiVideoAdapter",
                "videos",
                "gemini",
                campaign.video_model,
            ),
        )
        for mod_name, cls_name, subdir, adapter_provider, chosen_model in specs:
            try:
                module = importlib.import_module(mod_name)
                adapter_cls = getattr(module, cls_name)
                params = inspect.signature(adapter_cls.__init__).parameters
                kwargs: dict[str, object] = {}
                if "api_key" in params:
                    kwargs["api_key"] = _resolve_provider_api_key(adapter_provider)
                if "model" in params and chosen_model and campaign.provider == adapter_provider:
                    kwargs["model"] = chosen_model
                if "cost_tracker" in params:
                    kwargs["cost_tracker"] = self.cost_tracker
                if "thread_id" in params:
                    kwargs["thread_id"] = campaign.thread_id
                if "output_dir" in params:
                    kwargs["output_dir"] = self.drafts_dir / subdir
                register(adapter_cls(**kwargs))
            except Exception:
                logger.debug("media_adapter_not_registered", adapter=cls_name)

    async def _default_polish(
        self,
        campaign: CampaignDetail,
        posts: list[str],
        req: PolishRequest,
    ) -> list[str]:
        """Invoke the campaign's reasoning model via LLMGateway to polish an X thread."""
        from pred17ator.llm._gateway_types import LLMRequest  # noqa: PLC0415

        provider = req.provider or campaign.provider
        def_reasoning, _, _ = default_models_for_provider(provider)
        model_id = (req.reasoning_model or "").strip() or campaign.reasoning_model or def_reasoning
        thinking_level: ThinkingLevel = req.thinking_level or campaign.thinking_level
        tweet_index = req.tweet_index

        gateway = self._build_llm_gateway(
            thread_id=campaign.thread_id,
            provider=provider,
            model_override=model_id,
            thinking_level=thinking_level,
        )

        if tweet_index is not None:
            system_prompt = (
                "You are an expert X (Twitter) copy editor. Rewrite ONLY the target tweet "
                f"so it is <= {X_POST_CHAR_LIMIT} characters, crisp, and follows the user's "
                'instruction. Respond ONLY with JSON: {"post": "<rewritten tweet>"}.'
            )
            user_prompt = (
                f"Instruction: {req.instruction}\n"
                f"Target tweet index: {tweet_index}\n"
                f"Full thread JSON: {json.dumps(posts)}"
            )
        else:
            system_prompt = (
                "You are an expert X (Twitter) copy editor. Polish the entire X thread per the "
                f"user's instruction. Keep every post <= {X_POST_CHAR_LIMIT} characters. "
                'Respond ONLY with JSON: {"posts": ["tweet 1", "tweet 2", ...]}.'
            )
            user_prompt = f"Instruction: {req.instruction}\nThread JSON: {json.dumps(posts)}"

        req_kwargs: dict[str, object] = {
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
            "model_id": model_id,
            "temperature": 0.4,
            "max_tokens": 4096,
            "tags": ["web_polish"],
        }
        if "provider" in LLMRequest.model_fields:
            req_kwargs["provider"] = provider
        if "reasoning_effort" in LLMRequest.model_fields:
            req_kwargs["reasoning_effort"] = thinking_level
        with activity_scope(self._make_activity_callback(campaign), node="editor"):
            response = await gateway.complete(LLMRequest.model_validate(req_kwargs))

        raw_content = response.content
        if isinstance(raw_content, dict):
            parsed: object = raw_content
        else:
            text = str(raw_content).strip()
            match = re.search(r"\{.*\}", text, flags=re.DOTALL)
            parsed = json.loads(match.group(0) if match else text)

        if not isinstance(parsed, dict):
            msg = "Polish model did not return a JSON object"
            raise CampaignValidationError(msg)

        if tweet_index is not None:
            new_tweet = str(parsed.get("post", "")).strip()
            if not new_tweet:
                msg = "Polish model returned an empty tweet"
                raise CampaignValidationError(msg)
            updated = list(posts)
            updated[tweet_index] = new_tweet[:X_POST_CHAR_LIMIT]
            return updated

        raw_posts = parsed.get("posts")
        if not isinstance(raw_posts, list) or not raw_posts:
            msg = "Polish model did not return a non-empty 'posts' list"
            raise CampaignValidationError(msg)
        return [str(p).strip()[:X_POST_CHAR_LIMIT] for p in raw_posts if str(p).strip()]

    def _instantiate_media_adapter(
        self,
        *,
        mod_name: str,
        cls_name: str,
        provider: ProviderName,
        model_id: str,
        subdir: str,
        thread_id: str,
    ) -> object:
        """Dynamically import and instantiate an image or video provider adapter."""
        module = importlib.import_module(mod_name)
        adapter_cls = getattr(module, cls_name)
        init_params = inspect.signature(adapter_cls.__init__).parameters
        accepts_any = any(p.kind == inspect.Parameter.VAR_KEYWORD for p in init_params.values())
        init_kwargs: dict[str, object] = {}
        if accepts_any or "api_key" in init_params:
            init_kwargs["api_key"] = _resolve_provider_api_key(provider)
        if (accepts_any or "model" in init_params) and model_id:
            init_kwargs["model"] = model_id
        if accepts_any or "cost_tracker" in init_params:
            init_kwargs["cost_tracker"] = self.cost_tracker
        if accepts_any or "thread_id" in init_params:
            init_kwargs["thread_id"] = thread_id
        if accepts_any or "output_dir" in init_params:
            init_kwargs["output_dir"] = self.drafts_dir / subdir
        return adapter_cls(**init_kwargs)

    async def _default_generate_image(
        self,
        campaign: CampaignDetail,
        req: RegenerateMediaRequest,
    ) -> MediaAssetItem:
        """Invoke ``OpenRouterImageAdapter`` or ``GeminiImageAdapter`` (Nano Banana 3)."""
        thread_id = campaign.thread_id
        cfg = campaign.config
        provider = req.provider or campaign.provider
        _, def_image, _ = default_models_for_provider(provider)
        model_id = (req.model or req.image_model or "").strip() or campaign.image_model or def_image
        aspect_ratio = (
            req.image_aspect_ratio
            or (req.aspect_ratio if "aspect_ratio" in req.model_fields_set else None)
            or cfg.image_aspect_ratio
        )
        resolution = req.image_resolution or req.resolution or cfg.image_resolution
        background = req.image_background or req.background or cfg.image_background
        output_format = req.image_output_format or req.output_format or cfg.image_output_format
        output_quality = (
            req.image_output_quality
            if req.image_output_quality is not None
            else (
                req.output_quality if req.output_quality is not None else cfg.image_output_quality
            )
        )
        style_preset = (
            req.image_style_preset or req.style_preset or req.style or cfg.image_style_preset
        )
        negative_prompt = (
            req.image_negative_prompt or req.negative_prompt or cfg.image_negative_prompt
        )
        seed = (
            req.image_seed
            if req.image_seed is not None
            else (req.seed if req.seed is not None else cfg.image_seed)
        )
        mod_name, cls_name = (
            ("pred17ator.tools.images.gemini_image", "GeminiImageAdapter")
            if provider == "gemini"
            else ("pred17ator.tools.images.openrouter_image", "OpenRouterImageAdapter")
        )
        adapter = self._instantiate_media_adapter(
            mod_name=mod_name,
            cls_name=cls_name,
            provider=provider,
            model_id=model_id,
            subdir="images",
            thread_id=thread_id,
        )
        prompt = f"{req.prompt}. Visual style: {req.style}." if req.style else req.prompt
        gen_fn = getattr(adapter, "generate_image", None)
        with activity_scope(self._make_activity_callback(campaign), node="visual"):
            if callable(gen_fn):
                gen_params = inspect.signature(gen_fn).parameters
                optional_kwargs: tuple[tuple[str, object], ...] = (
                    ("aspect_ratio", aspect_ratio),
                    ("resolution", resolution),
                    ("background", background),
                    ("output_format", output_format),
                    ("output_quality", output_quality),
                    ("style_preset", style_preset if not req.style else None),
                    ("negative_prompt", negative_prompt),
                    ("seed", seed),
                    ("thread_id", thread_id),
                )
                gen_kwargs: dict[str, object] = {
                    "prompt": prompt,
                    **{k: v for k, v in optional_kwargs if k in gen_params},
                }
                if "style_keywords" in gen_params and style_preset:
                    gen_kwargs["style_keywords"] = [style_preset]
                asset_obj = await cast("Awaitable[object]", gen_fn(**gen_kwargs))
            else:
                from pred17ator.models.tools import ImageGenInput  # noqa: PLC0415

                payload = ImageGenInput.model_validate(
                    {
                        "prompt": prompt,
                        "kind": "image",
                        "aspect_ratio": aspect_ratio,
                        "resolution": resolution,
                        "background": background,
                        "output_format": output_format,
                        "output_quality": output_quality,
                        "style_preset": style_preset if not req.style else None,
                        "negative_prompt": negative_prompt,
                        "seed": seed,
                        "style_keywords": [style_preset] if style_preset else [],
                    }
                )
                call_adapter = cast("Callable[..., Awaitable[object]]", adapter)
                env = await call_adapter(
                    payload, idempotency_key=f"{thread_id}:img:{uuid4().hex[:8]}"
                )
                if not getattr(env, "ok", False) or getattr(env, "value", None) is None:
                    err_obj = getattr(env, "error", None)
                    err_msg = getattr(err_obj, "message", None) or "Image generation failed"
                    raise MediaGenerationError(str(err_msg))
                asset_obj = getattr(env.value, "asset", None)  # type: ignore[attr-defined]

        parsed = _parse_media_assets([asset_obj])
        if not parsed:
            msg = f"{cls_name} returned an unparseable asset"
            raise MediaGenerationError(msg)
        return parsed[0]

    async def _default_generate_video(
        self,
        campaign: CampaignDetail,
        req: RegenerateMediaRequest,
    ) -> MediaAssetItem:
        """Invoke ``OpenRouterVideoAdapter`` or ``GeminiVideoAdapter`` (Omni 1.2 Flash)."""
        thread_id = campaign.thread_id
        cfg = campaign.config
        provider = req.provider or campaign.provider
        _, _, def_video = default_models_for_provider(provider)
        model_id = (req.model or req.video_model or "").strip() or campaign.video_model or def_video
        resolution = req.video_resolution or req.resolution or cfg.video_resolution
        aspect_ratio = (
            req.video_aspect_ratio
            or (req.aspect_ratio if "aspect_ratio" in req.model_fields_set else None)
            or cfg.video_aspect_ratio
        )
        duration_s = (
            req.video_duration_s
            if req.video_duration_s is not None
            else (
                req.duration_s
                if req.duration_s is not None
                else (cfg.video_duration_s or DEFAULT_VIDEO_DURATION_S)
            )
        )
        generate_audio = (
            req.video_generate_audio
            if req.video_generate_audio is not None
            else (
                req.generate_audio if req.generate_audio is not None else cfg.video_generate_audio
            )
        )
        audio_prompt = req.video_audio_prompt or req.audio_prompt or cfg.video_audio_prompt
        fps = (
            req.video_fps
            if req.video_fps is not None
            else (req.fps if req.fps is not None else cfg.video_fps)
        )
        camera_motion = req.video_camera_motion or req.camera_motion or cfg.video_camera_motion
        negative_prompt = (
            req.video_negative_prompt or req.negative_prompt or cfg.video_negative_prompt
        )
        seed = (
            req.video_seed
            if req.video_seed is not None
            else (req.seed if req.seed is not None else cfg.video_seed)
        )
        mod_name, cls_name = (
            ("pred17ator.tools.videos.gemini_video", "GeminiVideoAdapter")
            if provider == "gemini"
            else ("pred17ator.tools.videos.openrouter_video", "OpenRouterVideoAdapter")
        )
        adapter = self._instantiate_media_adapter(
            mod_name=mod_name,
            cls_name=cls_name,
            provider=provider,
            model_id=model_id,
            subdir="videos",
            thread_id=thread_id,
        )
        prompt = f"{req.prompt}. Visual style: {req.style}." if req.style else req.prompt
        gen_fn = getattr(adapter, "generate_video", None)
        with activity_scope(self._make_activity_callback(campaign), node="visual"):
            if callable(gen_fn):
                gen_params = inspect.signature(gen_fn).parameters
                optional_kwargs: tuple[tuple[str, object], ...] = (
                    ("duration_s", duration_s),
                    ("resolution", resolution),
                    ("aspect_ratio", aspect_ratio),
                    ("generate_audio", generate_audio),
                    ("audio_prompt", audio_prompt),
                    ("fps", fps),
                    ("camera_motion", camera_motion),
                    ("negative_prompt", negative_prompt),
                    ("seed", seed),
                    ("person_generation", req.person_generation),
                    ("thread_id", thread_id),
                )
                gen_kwargs: dict[str, object] = {
                    "prompt": prompt,
                    **{k: v for k, v in optional_kwargs if k in gen_params},
                }
                if "style_keywords" in gen_params and req.style:
                    gen_kwargs["style_keywords"] = [req.style]
                asset_obj = await cast("Awaitable[object]", gen_fn(**gen_kwargs))
            else:
                from pred17ator.models.tools import ImageGenInput  # noqa: PLC0415

                payload = ImageGenInput.model_validate(
                    {
                        "prompt": prompt,
                        "kind": "video",
                        "aspect_ratio": aspect_ratio,
                        "duration_s": float(duration_s),
                        "resolution": resolution,
                        "generate_audio": generate_audio,
                        "audio_prompt": audio_prompt,
                        "fps": fps,
                        "camera_motion": camera_motion,
                        "negative_prompt": negative_prompt,
                        "seed": seed,
                        "person_generation": req.person_generation,
                        "style_keywords": [req.style] if req.style else [],
                    }
                )
                call_adapter = cast("Callable[..., Awaitable[object]]", adapter)
                env = await call_adapter(
                    payload, idempotency_key=f"{thread_id}:vid:{uuid4().hex[:8]}"
                )
                if not getattr(env, "ok", False) or getattr(env, "value", None) is None:
                    err_obj = getattr(env, "error", None)
                    err_msg = getattr(err_obj, "message", None) or "Video generation failed"
                    raise MediaGenerationError(str(err_msg))
                asset_obj = getattr(env.value, "asset", None)  # type: ignore[attr-defined]

        parsed = _parse_media_assets([asset_obj])
        if not parsed:
            msg = f"{cls_name} returned an unparseable asset"
            raise MediaGenerationError(msg)
        return parsed[0]

    async def _default_publish_x(
        self,
        campaign: CampaignDetail,
        dry_run: bool,
        idempotency_key: str,
    ) -> PublishReceiptItem:
        """Invoke real ``XPublisher`` + ``SideEffectLedger``."""
        import pred17ator.tools.publishing.x as x_mod  # noqa: PLC0415

        x_pub_cls = x_mod.XPublisher
        creds_err_cls = getattr(x_mod, "CredentialsMissingError", None)

        writer_output = _build_writer_output_for_publish(campaign)
        assert campaign.safety is not None  # noqa: S101 — verified by caller gate
        safety_output = _build_safety_output_for_publish(campaign.safety)
        visual_output = _build_visual_output_for_publish(campaign.media, self.drafts_dir)

        request = PublishRequest(
            platform="x",
            draft=writer_output,
            visuals=visual_output,
            safety=safety_output,
            idempotency_key=idempotency_key,
            dry_run=dry_run,
        )
        payload = PublisherInput(request=request)

        pub_kwargs: dict[str, object] = {}
        if isinstance(x_pub_cls, type):
            init_params = inspect.signature(x_pub_cls.__init__).parameters
            if "allow_stub" in init_params:
                pub_kwargs["allow_stub"] = False
            if "token_store" in init_params:
                pub_kwargs["token_store"] = self._x_token_store
            if "http_client" in init_params and self._x_http_client is not None:
                pub_kwargs["http_client"] = self._x_http_client
        publisher = x_pub_cls(**pub_kwargs)  # type: ignore[arg-type]

        try:
            with activity_scope(self._make_activity_callback(campaign), node="publisher"):
                envelope = await publisher(payload, idempotency_key=idempotency_key)
        except Exception as exc:
            if creds_err_cls is not None and isinstance(exc, creds_err_cls):
                msg = (
                    "X API credentials are not configured. "
                    "Connect your X account via OAuth 2.0, set PRED17_X_* keys, or use Dry-Run."
                )
                raise PublishExecutionError(msg, code="credentials_missing") from exc
            msg = f"X publish failed: {exc}"
            raise PublishExecutionError(msg) from exc

        if not envelope.ok or envelope.value is None:
            err_msg = (
                envelope.error.message if envelope.error is not None else "X publish call failed"
            )
            err_code = envelope.error.code if envelope.error is not None else "publish_failed"
            if "credential" in err_msg.lower() or "auth" in err_code.lower():
                raise PublishExecutionError(err_msg, code="credentials_missing")
            raise PublishExecutionError(err_msg, code=err_code)

        receipt_obj: PublishReceipt = envelope.value.receipt
        parsed = _parse_publish_receipt(receipt_obj, default_dry_run=dry_run)
        if parsed is None:
            msg = "XPublisher returned an invalid receipt"
            raise PublishExecutionError(msg)
        pub_tweet_urls = getattr(publisher, "last_tweet_urls", None)
        if not dry_run and isinstance(pub_tweet_urls, list) and pub_tweet_urls:
            parsed.tweet_urls = [str(u) for u in pub_tweet_urls if isinstance(u, str) and u.strip()]
        return parsed

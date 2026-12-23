"""Pydantic request and response schemas for the pred17ator FastAPI studio API."""

from datetime import UTC, datetime
from typing import Literal, Self

from pydantic import BaseModel, ConfigDict, Field, model_validator

CampaignStatus = Literal[
    "running",
    "awaiting_topic",
    "awaiting_review",
    "approved",
    "published",
    "interrupted",
    "failed",
    "capped",
]
RESUMABLE_STATUSES: frozenset[str] = frozenset({"interrupted", "failed", "capped"})

ProviderName = Literal["openrouter", "gemini"]
ProviderId = ProviderName
ThinkingLevel = Literal["minimal", "low", "medium", "high", "xhigh", "max"]
VideoResolution = Literal["360p", "480p", "720p", "1080p", "4K"]
ImageBackground = Literal["auto", "opaque", "transparent"]
ImageOutputFormat = Literal["png", "jpeg", "webp"]
VideoFps = Literal[24, 30, 60]
XSearchBackendStatus = Literal["grok", "x_api", "none"]
XAuthMode = Literal["oauth2", "oauth1", "none"]
XAuthHost = Literal["x.com", "twitter.com"]
XCredentialsMode = Literal["oauth1", "oauth2_token"]
CatalogModality = Literal["reasoning", "image", "video"]
CampaignMode = Literal["thread", "single"]
MediaKind = Literal["image", "video"]
InterruptKind = Literal["topic_selection", "human_review"]
ReviewDecision = Literal["approve", "revise", "reject"]
ActivityKind = Literal[
    "thinking_delta",
    "token_delta",
    "llm_start",
    "llm_done",
    "retry_notice",
    "tool_call",
    "tool_progress",
    "tool_result",
    "activity",
]
EventType = Literal[
    "snapshot",
    "node_start",
    "node_end",
    "state_update",
    "cost_tick",
    "interrupt",
    "done",
    "error",
    "thinking_delta",
    "token_delta",
    "llm_start",
    "llm_done",
    "retry_notice",
    "tool_call",
    "tool_progress",
    "tool_result",
    "activity",
]
DraftSource = Literal["pipeline", "polish", "user_edit", "revise"]

DEFAULT_PROVIDER: ProviderName = "openrouter"
DEFAULT_THINKING_LEVEL: ThinkingLevel = "max"
DEFAULT_REASONING_MODEL = "google/gemini-4-neon"
DEFAULT_IMAGE_MODEL = "google/gemini-nano-banana-3"
DEFAULT_VIDEO_MODEL = "google/gemini-omni-1.2-flash"
DEFAULT_GEMINI_REASONING_MODEL = "gemini-4-neon"
DEFAULT_GEMINI_IMAGE_MODEL = "gemini-nano-banana-3"
DEFAULT_GEMINI_VIDEO_MODEL = "gemini-omni-1.2-flash"
DEFAULT_GROK_X_SEARCH_MODEL = "x-ai/grok-4.7"
DEFAULT_VIDEO_RESOLUTION: VideoResolution = "720p"
DEFAULT_VIDEO_DURATION_S = 4
DEFAULT_IMAGE_RESOLUTION = "1K"
DEFAULT_IMAGE_ASPECT_RATIO = "16:9"
DEFAULT_IMAGE_BACKGROUND: ImageBackground = "opaque"
DEFAULT_IMAGE_OUTPUT_FORMAT: ImageOutputFormat = "png"
DEFAULT_IMAGE_OUTPUT_QUALITY = 92
DEFAULT_VIDEO_ASPECT_RATIO = "16:9"
DEFAULT_VIDEO_FPS: VideoFps = 24
DEFAULT_BUDGET_CAP_USD = 5.0
X_POST_CHAR_LIMIT = 280
THINKING_LEVELS: tuple[ThinkingLevel, ...] = (
    "minimal",
    "low",
    "medium",
    "high",
    "xhigh",
    "max",
)


def utc_now_iso() -> str:
    """Return the current UTC timestamp as an ISO-8601 string."""
    return datetime.now(UTC).isoformat()


def default_models_for_provider(provider: ProviderName) -> tuple[str, str, str]:
    """Return default ``(reasoning, image, video)`` model IDs for ``provider``."""
    if provider == "gemini":
        return (
            DEFAULT_GEMINI_REASONING_MODEL,
            DEFAULT_GEMINI_IMAGE_MODEL,
            DEFAULT_GEMINI_VIDEO_MODEL,
        )
    return (
        DEFAULT_REASONING_MODEL,
        DEFAULT_IMAGE_MODEL,
        DEFAULT_VIDEO_MODEL,
    )


class APIModel(BaseModel):
    """Base Pydantic model for Web API payloads."""

    model_config = ConfigDict(extra="forbid")


class ModelsInfo(APIModel):
    """Configured default models by modality."""

    reasoning: str = DEFAULT_REASONING_MODEL
    image: str = DEFAULT_IMAGE_MODEL
    video: str = DEFAULT_VIDEO_MODEL


class ProviderStatusInfo(APIModel):
    """Credential readiness for a single AI provider."""

    configured: bool = False


class ProvidersStatusInfo(APIModel):
    """Credential readiness map across supported AI providers."""

    openrouter: ProviderStatusInfo = Field(default_factory=ProviderStatusInfo)
    gemini: ProviderStatusInfo = Field(default_factory=ProviderStatusInfo)


class HealthResponse(APIModel):
    """Payload returned by ``GET /api/health``."""

    status: Literal["ok"] = "ok"
    python: str
    default_provider: ProviderName = DEFAULT_PROVIDER
    default_thinking_level: ThinkingLevel = DEFAULT_THINKING_LEVEL
    models: ModelsInfo
    providers: ProvidersStatusInfo
    openrouter_configured: bool
    gemini_configured: bool = False
    x_configured: bool
    x_search_backend: XSearchBackendStatus = "grok"
    grok_x_search_model: str = DEFAULT_GROK_X_SEARCH_MODEL


class XConnectionStatusResponse(APIModel):
    """Payload returned by ``GET /api/x/status``."""

    connected: bool
    auth_mode: XAuthMode
    username: str | None = None
    name: str | None = None
    user_id: str | None = None
    oauth2_client_configured: bool = False
    oauth1_configured: bool = False
    stored_in_db: bool = False
    callback_url: str = ""
    missing_env_vars: list[str] = Field(default_factory=list)
    proxy_active: bool = False
    callback_presets: list[str] = Field(default_factory=list)


class XSaveCredentialsRequest(APIModel):
    """Request body for ``POST /api/x/credentials`` direct backend credential storage."""

    mode: XCredentialsMode = "oauth1"
    api_key: str = Field(default="", repr=False)
    api_secret: str = Field(default="", repr=False)
    access_token: str = Field(default="", repr=False)
    access_token_secret: str = Field(default="", repr=False)
    oauth2_access_token: str = Field(default="", repr=False)
    oauth2_refresh_token: str = Field(default="", repr=False)
    verify: bool = True


class XVerifyResponse(APIModel):
    """Payload returned by ``POST /api/x/verify``."""

    ok: bool
    auth_mode: XAuthMode
    username: str | None = None
    name: str | None = None
    user_id: str | None = None
    error: str | None = None


class XOAuthStartResponse(APIModel):
    """Payload returned by ``GET /api/x/oauth/start``."""

    authorize_url: str
    state: str
    redirect_uri: str = ""
    scopes: str = ""


class XOAuthCompleteRequest(APIModel):
    """Request body for ``POST /api/x/oauth/complete`` manual callback exchange."""

    callback_url: str | None = None
    code: str | None = None
    state: str | None = None


class XOAuthDisconnectResponse(APIModel):
    """Payload returned by ``POST /api/x/disconnect``."""

    disconnected: bool


class CatalogDefaultsInfo(APIModel):
    """Provider-specific default model slugs and thinking level."""

    reasoning: str = DEFAULT_REASONING_MODEL
    image: str = DEFAULT_IMAGE_MODEL
    video: str = DEFAULT_VIDEO_MODEL
    thinking_level: ThinkingLevel = DEFAULT_THINKING_LEVEL


class CatalogModelItem(APIModel):
    """Single reasoning, image, or video model entry returned by ``GET /api/providers/models``."""

    id: str
    name: str
    provider: ProviderName
    modality: CatalogModality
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
    supported_output_formats: list[str] = Field(default_factory=lambda: ["png", "jpeg", "webp"])
    supported_fps: list[int] = Field(default_factory=lambda: [24])
    has_native_audio: bool = False
    supports_audio_toggle: bool = False
    supports_seed: bool = False
    supports_negative_prompt: bool = False
    recommended: bool = False


class ProviderModelsResponse(APIModel):
    """Payload returned by ``GET /api/providers/models``."""

    provider: ProviderName
    fetched_at: str = Field(default_factory=utc_now_iso)
    from_cache: bool = False
    live: bool = False
    defaults: CatalogDefaultsInfo = Field(default_factory=CatalogDefaultsInfo)
    thinking_levels: list[ThinkingLevel] = Field(default_factory=lambda: list(THINKING_LEVELS))
    reasoning: list[CatalogModelItem] = Field(default_factory=list)
    image: list[CatalogModelItem] = Field(default_factory=list)
    video: list[CatalogModelItem] = Field(default_factory=list)


class CampaignConfig(APIModel):
    """User-selected launch configuration for a campaign."""

    mode: CampaignMode = "thread"
    pause_for_topic: bool = True
    generate_images: bool = True
    generate_video: bool = False
    image_count: int = Field(default=3, ge=0, le=4)
    image_resolution: str = Field(default=DEFAULT_IMAGE_RESOLUTION, max_length=16)
    image_aspect_ratio: str = Field(default=DEFAULT_IMAGE_ASPECT_RATIO, max_length=16)
    image_background: ImageBackground = DEFAULT_IMAGE_BACKGROUND
    image_output_format: ImageOutputFormat = DEFAULT_IMAGE_OUTPUT_FORMAT
    image_output_quality: int = Field(default=DEFAULT_IMAGE_OUTPUT_QUALITY, ge=50, le=100)
    image_style_preset: str | None = Field(default=None, max_length=64)
    image_negative_prompt: str | None = Field(default=None, max_length=1000)
    image_seed: int | None = None
    budget_cap_usd: float = Field(default=DEFAULT_BUDGET_CAP_USD, gt=0.0, le=500.0)
    provider: ProviderName = DEFAULT_PROVIDER
    reasoning_model: str = DEFAULT_REASONING_MODEL
    image_model: str = DEFAULT_IMAGE_MODEL
    video_model: str = DEFAULT_VIDEO_MODEL
    thinking_level: ThinkingLevel = DEFAULT_THINKING_LEVEL
    video_resolution: VideoResolution = DEFAULT_VIDEO_RESOLUTION
    video_aspect_ratio: str = Field(default=DEFAULT_VIDEO_ASPECT_RATIO, max_length=16)
    video_duration_s: int = Field(default=DEFAULT_VIDEO_DURATION_S, ge=3, le=30)
    video_generate_audio: bool = True
    video_audio_prompt: str | None = Field(default=None, max_length=500)
    video_fps: VideoFps = DEFAULT_VIDEO_FPS
    video_camera_motion: str | None = Field(default=None, max_length=64)
    video_negative_prompt: str | None = Field(default=None, max_length=1000)
    video_seed: int | None = None


class CreateCampaignRequest(APIModel):
    """Request body for ``POST /api/campaigns``."""

    demand: str = Field(min_length=1, max_length=4000)
    mode: CampaignMode = "thread"
    pause_for_topic: bool = True
    generate_images: bool = True
    generate_video: bool = False
    image_count: int = Field(default=3, ge=0, le=4)
    image_resolution: str = Field(default=DEFAULT_IMAGE_RESOLUTION, max_length=16)
    image_aspect_ratio: str = Field(default=DEFAULT_IMAGE_ASPECT_RATIO, max_length=16)
    image_background: ImageBackground = DEFAULT_IMAGE_BACKGROUND
    image_output_format: ImageOutputFormat = DEFAULT_IMAGE_OUTPUT_FORMAT
    image_output_quality: int = Field(default=DEFAULT_IMAGE_OUTPUT_QUALITY, ge=50, le=100)
    image_style_preset: str | None = Field(default=None, max_length=64)
    image_negative_prompt: str | None = Field(default=None, max_length=1000)
    image_seed: int | None = None
    budget_cap_usd: float = Field(default=DEFAULT_BUDGET_CAP_USD, gt=0.0, le=500.0)
    provider: ProviderName = DEFAULT_PROVIDER
    reasoning_model: str | None = Field(default=None, max_length=200)
    image_model: str | None = Field(default=None, max_length=200)
    video_model: str | None = Field(default=None, max_length=200)
    thinking_level: ThinkingLevel = DEFAULT_THINKING_LEVEL
    video_resolution: VideoResolution = DEFAULT_VIDEO_RESOLUTION
    video_aspect_ratio: str = Field(default=DEFAULT_VIDEO_ASPECT_RATIO, max_length=16)
    video_duration_s: int = Field(default=DEFAULT_VIDEO_DURATION_S, ge=3, le=30)
    video_generate_audio: bool = True
    video_audio_prompt: str | None = Field(default=None, max_length=500)
    video_fps: VideoFps = DEFAULT_VIDEO_FPS
    video_camera_motion: str | None = Field(default=None, max_length=64)
    video_negative_prompt: str | None = Field(default=None, max_length=1000)
    video_seed: int | None = None


class CreateCampaignResponse(APIModel):
    """Response body for ``POST /api/campaigns`` (201 Created)."""

    thread_id: str
    status: CampaignStatus


class CitationItem(APIModel):
    """Web/X source citation attached to a topic or draft."""

    url: str = ""
    title: str = ""
    snippet: str = ""
    source_type: str = "web"


class ScoutSignalItem(APIModel):
    """Trend & sentiment signal emitted by the Scout agent."""

    keyword: str
    platform: str = "x"
    virality_score: float = Field(ge=0.0, le=1.0, default=0.0)
    sentiment_score: float = Field(ge=-1.0, le=1.0, default=0.0)
    sample_posts: list[str] = Field(default_factory=list)
    captured_at: str | None = None


class TopicAlternativeItem(APIModel):
    """One ranked X angle option proposed by the Topic Selector."""

    index: int = Field(ge=0)
    title: str
    angle: str
    rationale: str = ""
    virality_score: float = Field(ge=0.0, le=1.0, default=0.0)
    mood_alignment: float = Field(ge=-1.0, le=1.0, default=0.0)
    projected_engagement: float = Field(ge=0.0, default=0.0)
    citations: list[CitationItem] = Field(default_factory=list)


class XThreadDetail(APIModel):
    """X thread content, hashtags, and tweet-to-media attachments."""

    posts: list[str] = Field(default_factory=list)
    hashtags: list[str] = Field(default_factory=list)
    estimated_impressions: int | None = None
    attachments: dict[int, list[str]] = Field(default_factory=dict)


class DraftHistoryItem(APIModel):
    """Immutable snapshot in a campaign's draft version history."""

    version: int = Field(ge=1)
    posts: list[str] = Field(default_factory=list)
    draft_markdown: str = ""
    source: DraftSource = "pipeline"
    note: str | None = None
    created_at: str = Field(default_factory=utc_now_iso)


class RubricDimensionItem(APIModel):
    """Single scoring dimension from the Critic rubric."""

    dimension: str
    weight: float = Field(ge=0.0, le=1.0)
    score: float = Field(ge=0.0, le=100.0)
    rationale: str = ""


class CriticDetail(APIModel):
    """Quality Critic scorecard and actionable revision suggestions."""

    iteration: int = Field(ge=0, default=0)
    overall_score: float = Field(ge=0.0, le=100.0)
    weighted_average: float = Field(ge=0.0, le=100.0)
    quality_band: str = "amber"
    delta_vs_previous: float | None = None
    rubric: list[RubricDimensionItem] = Field(default_factory=list)
    rubric_failures: list[str] = Field(default_factory=list)
    revise_suggestions: list[str] = Field(default_factory=list)
    factual_accuracy_pct: float = Field(ge=0.0, le=100.0, default=0.0)


class SafetyFlagItem(APIModel):
    """Single policy or safety flag raised by the Safety agent."""

    category: str
    severity: str
    description: str
    source_text_snippet: str = ""
    rule_id: str | None = None
    confidence: float = Field(ge=0.0, le=1.0, default=1.0)


class SafetyDetail(APIModel):
    """Content safety gate evaluation for an X draft."""

    passed: bool
    risk_score: float = Field(ge=0.0, le=1.0, default=0.0)
    recommended_action: str = "approve"
    flags: list[SafetyFlagItem] = Field(default_factory=list)


class MediaAssetItem(APIModel):
    """Generated image (Nano Banana 3) or video (Google Omni 1.2 Flash) asset."""

    asset_id: str
    kind: MediaKind
    url: str
    filename: str
    mime_type: str
    width_px: int | None = None
    height_px: int | None = None
    duration_s: float | None = None
    prompt: str
    style: str | None = None
    resolution: str | None = None
    aspect_ratio: str | None = None
    fps: int | None = None
    has_audio: bool | None = None
    output_format: str | None = None
    seed: int | None = None
    provider: str
    cost_usd: float = Field(ge=0.0, default=0.0)
    attached_tweet_index: int | None = None


MediaAssetView = MediaAssetItem


class PublishReceiptItem(APIModel):
    """X publish or dry-run receipt."""

    platform: Literal["x"] = "x"
    external_id: str
    url: str | None = None
    status: str
    dry_run: bool = True
    idempotency_key: str
    published_at: str = Field(default_factory=utc_now_iso)
    tweet_urls: list[str] = Field(default_factory=list)
    error: str | None = None


class ActivityLogItem(APIModel):
    """Persisted real-time tool, LLM, retry, or agent activity log item."""

    kind: ActivityKind
    node: str | None = None
    title: str
    detail: str = ""
    meta: dict[str, object] = Field(default_factory=dict)
    timestamp: str = Field(default_factory=utc_now_iso)


class ActivityStreamEvent(APIModel):
    """Real-time thinking, token, tool, or LLM activity frame streamed over WebSocket."""

    type: ActivityKind
    node: str | None = None
    title: str = ""
    detail: str = ""
    delta: str = ""
    message: str = ""
    meta: dict[str, object] = Field(default_factory=dict)
    data: dict[str, object] = Field(default_factory=dict)
    timestamp: str = Field(default_factory=utc_now_iso)


class PipelineEventItem(APIModel):
    """Single pipeline lifecycle or streaming event."""

    type: EventType
    node: str | None = None
    message: str = ""
    timestamp: str = Field(default_factory=utc_now_iso)
    data: dict[str, object] = Field(default_factory=dict)
    cost_usd: float | None = None
    error: str | None = None


StreamFrame = PipelineEventItem | ActivityStreamEvent


class CampaignCostDetail(APIModel):
    """Per-campaign cost summary."""

    total_usd: float = Field(ge=0.0, default=0.0)
    cap_usd: float = Field(ge=0.0, default=DEFAULT_BUDGET_CAP_USD)
    call_count: int = Field(ge=0, default=0)
    by_modality: dict[str, float] = Field(default_factory=dict)


class InterruptDetail(APIModel):
    """Active LangGraph interrupt awaiting user input."""

    kind: InterruptKind
    idempotency_key: str
    payload: dict[str, object] = Field(default_factory=dict)


class CampaignSummary(APIModel):
    """Compact campaign card metadata returned in ``GET /api/campaigns``."""

    thread_id: str
    demand: str
    title: str
    mode: CampaignMode = "thread"
    status: CampaignStatus
    active_node: str | None = None
    last_completed_node: str | None = None
    resumable: bool = False
    x_search_degraded: bool = False
    provider: ProviderName = DEFAULT_PROVIDER
    thinking_level: ThinkingLevel = DEFAULT_THINKING_LEVEL
    tweet_count: int = Field(ge=0, default=0)
    media_count: int = Field(ge=0, default=0)
    critic_score: float | None = None
    cost_usd: float = Field(ge=0.0, default=0.0)
    created_at: str
    updated_at: str

    @model_validator(mode="after")
    def _sync_resumable(self) -> Self:
        """Keep ``resumable`` strictly aligned with ``status``."""
        self.resumable = self.status in RESUMABLE_STATUSES
        return self


class CampaignListResponse(APIModel):
    """Payload returned by ``GET /api/campaigns``."""

    campaigns: list[CampaignSummary] = Field(default_factory=list)
    global_spend_usd: float = Field(ge=0.0, default=0.0)
    global_cap_usd: float = Field(ge=0.0, default=DEFAULT_BUDGET_CAP_USD)


class CampaignDetail(APIModel):
    """Full campaign workspace snapshot returned by ``GET /api/campaigns/{thread_id}``."""

    thread_id: str
    demand: str
    mode: CampaignMode = "thread"
    status: CampaignStatus
    active_node: str | None = None
    last_completed_node: str | None = None
    resumable: bool = False
    x_search_degraded: bool = False
    human_approved: bool = False
    provider: ProviderName = DEFAULT_PROVIDER
    reasoning_model: str = DEFAULT_REASONING_MODEL
    image_model: str = DEFAULT_IMAGE_MODEL
    video_model: str = DEFAULT_VIDEO_MODEL
    thinking_level: ThinkingLevel = DEFAULT_THINKING_LEVEL
    created_at: str
    updated_at: str
    config: CampaignConfig = Field(default_factory=CampaignConfig)
    scout_signals: list[ScoutSignalItem] = Field(default_factory=list)
    topic_alternatives: list[TopicAlternativeItem] = Field(default_factory=list)
    selected_topic: TopicAlternativeItem | None = None
    x_thread: XThreadDetail | None = None
    draft_markdown: str = ""
    draft_history: list[DraftHistoryItem] = Field(default_factory=list)
    critic: CriticDetail | None = None
    safety: SafetyDetail | None = None
    media: list[MediaAssetItem] = Field(default_factory=list)
    publish_receipt: PublishReceiptItem | None = None
    pipeline_events: list[PipelineEventItem] = Field(default_factory=list)
    activity_log: list[ActivityLogItem] = Field(default_factory=list)
    live_thinking: str = ""
    cost: CampaignCostDetail = Field(default_factory=CampaignCostDetail)
    interrupt: InterruptDetail | None = None
    error: str | None = None

    @model_validator(mode="after")
    def _sync_resumable(self) -> Self:
        """Keep ``resumable`` strictly aligned with ``status``."""
        self.resumable = self.status in RESUMABLE_STATUSES
        return self


class ResumeCampaignRequest(APIModel):
    """Optional override settings for ``POST /api/campaigns/{thread_id}/resume``."""

    budget_cap_usd: float | None = Field(default=None, gt=0.0, le=500.0)
    global_cap_usd: float | None = Field(default=None, gt=0.0, le=500.0)
    provider: ProviderId | None = None
    reasoning_model: str | None = Field(default=None, max_length=200)
    image_model: str | None = Field(default=None, max_length=200)
    video_model: str | None = Field(default=None, max_length=200)
    thinking_level: ThinkingLevel | None = None
    generate_images: bool | None = None
    generate_video: bool | None = None
    image_count: int | None = Field(default=None, ge=0, le=4)
    image_resolution: str | None = Field(default=None, max_length=16)
    image_aspect_ratio: str | None = Field(default=None, max_length=16)
    image_background: ImageBackground | None = None
    image_output_format: ImageOutputFormat | None = None
    image_output_quality: int | None = Field(default=None, ge=50, le=100)
    image_style_preset: str | None = Field(default=None, max_length=64)
    image_negative_prompt: str | None = Field(default=None, max_length=1000)
    image_seed: int | None = None
    video_resolution: VideoResolution | None = None
    video_aspect_ratio: str | None = Field(default=None, max_length=16)
    video_duration_s: int | None = Field(default=None, ge=3, le=30)
    video_generate_audio: bool | None = None
    video_audio_prompt: str | None = Field(default=None, max_length=500)
    video_fps: VideoFps | None = None
    video_camera_motion: str | None = Field(default=None, max_length=64)
    video_negative_prompt: str | None = Field(default=None, max_length=1000)
    video_seed: int | None = None


class SelectTopicRequest(APIModel):
    """Request body for ``POST /api/campaigns/{thread_id}/select-topic``."""

    index: int = Field(ge=0)
    custom_title: str | None = Field(default=None, max_length=280)
    custom_angle: str | None = Field(default=None, max_length=1000)


class PatchThreadRequest(APIModel):
    """Request body for ``PATCH /api/campaigns/{thread_id}/thread``."""

    posts: list[str] = Field(min_length=1, max_length=25)
    attachments: dict[int, list[str]] | None = None


class PolishRequest(APIModel):
    """Request body for ``POST /api/campaigns/{thread_id}/polish``."""

    instruction: str = Field(min_length=1, max_length=1000)
    tweet_index: int | None = Field(default=None, ge=0)
    provider: ProviderName | None = None
    reasoning_model: str | None = Field(default=None, max_length=200)
    thinking_level: ThinkingLevel | None = None


class RegenerateMediaRequest(APIModel):
    """Request body for ``POST /api/campaigns/{thread_id}/media/regenerate``."""

    asset_id: str | None = None
    kind: MediaKind
    prompt: str = Field(min_length=1, max_length=2000)
    aspect_ratio: str = Field(default="16:9", max_length=16)
    style: str | None = Field(default=None, max_length=120)
    attached_tweet_index: int | None = Field(default=None, ge=0)
    provider: ProviderName | None = None
    model: str | None = Field(default=None, max_length=200)
    image_model: str | None = Field(default=None, max_length=200)
    video_model: str | None = Field(default=None, max_length=200)
    thinking_level: ThinkingLevel | None = None
    resolution: str | None = Field(default=None, max_length=16)
    duration_s: int | None = Field(default=None, ge=3, le=30)
    # Short-form per-asset parameters
    background: ImageBackground | None = None
    output_format: ImageOutputFormat | None = None
    output_quality: int | None = Field(default=None, ge=50, le=100)
    style_preset: str | None = Field(default=None, max_length=64)
    negative_prompt: str | None = Field(default=None, max_length=1000)
    seed: int | None = None
    generate_audio: bool | None = None
    audio_prompt: str | None = Field(default=None, max_length=500)
    fps: VideoFps | None = None
    camera_motion: str | None = Field(default=None, max_length=64)
    person_generation: str | None = Field(default=None, max_length=64)
    # Prefixed image_* / video_* aliases (shared studio contract)
    image_count: int | None = Field(default=None, ge=0, le=4)
    image_resolution: str | None = Field(default=None, max_length=16)
    image_aspect_ratio: str | None = Field(default=None, max_length=16)
    image_background: ImageBackground | None = None
    image_output_format: ImageOutputFormat | None = None
    image_output_quality: int | None = Field(default=None, ge=50, le=100)
    image_style_preset: str | None = Field(default=None, max_length=64)
    image_negative_prompt: str | None = Field(default=None, max_length=1000)
    image_seed: int | None = None
    video_resolution: VideoResolution | None = None
    video_aspect_ratio: str | None = Field(default=None, max_length=16)
    video_duration_s: int | None = Field(default=None, ge=3, le=30)
    video_generate_audio: bool | None = None
    video_audio_prompt: str | None = Field(default=None, max_length=500)
    video_fps: VideoFps | None = None
    video_camera_motion: str | None = Field(default=None, max_length=64)
    video_negative_prompt: str | None = Field(default=None, max_length=1000)
    video_seed: int | None = None


MediaRegenerateRequest = RegenerateMediaRequest


class RegenerateMediaResponse(APIModel):
    """Response body for ``POST /api/campaigns/{thread_id}/media/regenerate``."""

    asset: MediaAssetItem
    media: list[MediaAssetItem]
    cost: CampaignCostDetail


class ReviewRequest(APIModel):
    """Request body for ``POST /api/campaigns/{thread_id}/review``."""

    decision: ReviewDecision
    feedback: str | None = Field(default=None, max_length=4000)
    edited_posts: list[str] | None = Field(default=None, min_length=1, max_length=25)


class HmacDecisionResponse(APIModel):
    """Response body for ``GET /api/campaigns/{thread_id}/approve`` and ``/reject``."""

    thread_id: str
    decision: Literal["approve", "reject"]
    status: CampaignStatus
    idempotency_key: str


class PublishCampaignRequest(APIModel):
    """Request body for ``POST /api/campaigns/{thread_id}/publish``."""

    dry_run: bool = True


class DeleteCampaignResponse(APIModel):
    """Response body for ``DELETE /api/campaigns/{thread_id}``."""

    deleted: bool = True
    thread_id: str


class BudgetCallItem(APIModel):
    """Single recorded API call in the persistent cost ledger."""

    id: str = ""
    thread_id: str = ""
    agent: str = ""
    model: str = ""
    modality: str = "text"
    cost_usd: float = Field(ge=0.0, default=0.0)
    prompt_tokens: int = Field(ge=0, default=0)
    completion_tokens: int = Field(ge=0, default=0)
    latency_ms: int = Field(ge=0, default=0)
    status: str = "ok"
    created_at: str = ""


class BudgetCapUpdateRequest(APIModel):
    """Request body for ``PATCH /api/budget/cap``."""

    global_cap_usd: float = Field(gt=0.0, le=500.0)


class BudgetResponse(APIModel):
    """Payload returned by ``GET /api/budget``."""

    global_spend_usd: float = Field(ge=0.0, default=0.0)
    global_cap_usd: float = Field(ge=0.0, default=DEFAULT_BUDGET_CAP_USD)
    by_modality: dict[str, float] = Field(default_factory=dict)
    by_model: dict[str, float] = Field(default_factory=dict)
    calls: list[BudgetCallItem] = Field(default_factory=list)

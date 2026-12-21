"""Pydantic request and response schemas for the pred17ator FastAPI studio API."""

from datetime import UTC, datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

CampaignStatus = Literal[
    "running",
    "awaiting_topic",
    "awaiting_review",
    "approved",
    "published",
    "failed",
    "capped",
]

CampaignMode = Literal["thread", "single"]
MediaKind = Literal["image", "video"]
InterruptKind = Literal["topic_selection", "human_review"]
ReviewDecision = Literal["approve", "revise", "reject"]
EventType = Literal[
    "node_start",
    "node_end",
    "state_update",
    "cost_tick",
    "interrupt",
    "done",
    "error",
]
DraftSource = Literal["pipeline", "polish", "user_edit", "revise"]

DEFAULT_REASONING_MODEL = "google/gemini-4-neon"
DEFAULT_IMAGE_MODEL = "google/gemini-nano-banana-3"
DEFAULT_VIDEO_MODEL = "google/veo-3.1-lite"
DEFAULT_BUDGET_CAP_USD = 5.0
X_POST_CHAR_LIMIT = 280


def utc_now_iso() -> str:
    """Return the current UTC timestamp as an ISO-8601 string."""
    return datetime.now(UTC).isoformat()


class APIModel(BaseModel):
    """Base Pydantic model for Web API payloads."""

    model_config = ConfigDict(extra="forbid")


class ModelsInfo(APIModel):
    """Configured OpenRouter models by modality."""

    reasoning: str = DEFAULT_REASONING_MODEL
    image: str = DEFAULT_IMAGE_MODEL
    video: str = DEFAULT_VIDEO_MODEL


class HealthResponse(APIModel):
    """Payload returned by ``GET /api/health``."""

    status: Literal["ok"] = "ok"
    python: str
    models: ModelsInfo
    openrouter_configured: bool
    x_configured: bool


class CampaignConfig(APIModel):
    """User-selected launch configuration for a campaign."""

    mode: CampaignMode = "thread"
    pause_for_topic: bool = True
    generate_images: bool = True
    generate_video: bool = False
    image_count: int = Field(default=2, ge=0, le=4)
    budget_cap_usd: float = Field(default=DEFAULT_BUDGET_CAP_USD, gt=0.0, le=50.0)


class CreateCampaignRequest(APIModel):
    """Request body for ``POST /api/campaigns``."""

    demand: str = Field(min_length=1, max_length=4000)
    mode: CampaignMode = "thread"
    pause_for_topic: bool = True
    generate_images: bool = True
    generate_video: bool = False
    image_count: int = Field(default=2, ge=0, le=4)
    budget_cap_usd: float = Field(default=DEFAULT_BUDGET_CAP_USD, gt=0.0, le=50.0)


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
    """Generated image (Nano Banana 3) or video (Veo 3.1 Lite) asset."""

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
    aspect_ratio: str | None = None
    provider: str
    cost_usd: float = Field(ge=0.0, default=0.0)
    attached_tweet_index: int | None = None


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


class PipelineEventItem(APIModel):
    """Single pipeline lifecycle or streaming event."""

    type: EventType
    node: str | None = None
    message: str = ""
    timestamp: str = Field(default_factory=utc_now_iso)
    data: dict[str, object] = Field(default_factory=dict)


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
    tweet_count: int = Field(ge=0, default=0)
    media_count: int = Field(ge=0, default=0)
    critic_score: float | None = None
    cost_usd: float = Field(ge=0.0, default=0.0)
    created_at: str
    updated_at: str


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
    human_approved: bool = False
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
    cost: CampaignCostDetail = Field(default_factory=CampaignCostDetail)
    interrupt: InterruptDetail | None = None
    error: str | None = None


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


class RegenerateMediaRequest(APIModel):
    """Request body for ``POST /api/campaigns/{thread_id}/media/regenerate``."""

    asset_id: str | None = None
    kind: MediaKind
    prompt: str = Field(min_length=1, max_length=2000)
    aspect_ratio: str = Field(default="16:9", max_length=16)
    style: str | None = Field(default=None, max_length=120)
    attached_tweet_index: int | None = Field(default=None, ge=0)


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


class BudgetResponse(APIModel):
    """Payload returned by ``GET /api/budget``."""

    global_spend_usd: float = Field(ge=0.0, default=0.0)
    global_cap_usd: float = Field(ge=0.0, default=DEFAULT_BUDGET_CAP_USD)
    by_modality: dict[str, float] = Field(default_factory=dict)
    by_model: dict[str, float] = Field(default_factory=dict)
    calls: list[BudgetCallItem] = Field(default_factory=list)

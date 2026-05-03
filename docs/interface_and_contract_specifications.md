<!-- Doc version: 1.0 · Last updated: 2026-05-03 · Status: Implementation-ready (Phase 1) -->

### Introduction & Scope

This document defines every typed contract in the pred17ator multi-agent system. All inter-agent communication uses Pydantic v2 strict models. No agent may pass unstructured data to another agent.

Scope: All models needed for Phase 1 (text pipeline) are fully specified. Phase 2/3 models are defined with placeholder fields where visual or analytics details are not yet finalized.

### Design Principles

1. **Pydantic v2 strict mode** — all models use `model_config = ConfigDict(strict=True)`
2. **Immutable outputs** — agent outputs are never mutated after creation; new outputs replace old ones in GraphState
3. **Validation at edges** — every graph edge validates the output model before the next node processes it
4. **No bare dicts** — every structured value has a named Pydantic model
5. **UTC timestamps** — all `datetime` fields are timezone-aware UTC
6. **UUID identifiers** — all `*_id` fields are UUID4 strings

### Core State Contract

The `GraphState` is the authoritative shared state flowing through the LangGraph graph. It is a `TypedDict` (not a BaseModel) because LangGraph requires dict-based state with reducer annotations.

```python
from typing import Annotated, TypedDict
from operator import add
from langchain_core.messages import BaseMessage
from langgraph.graph.message import add_messages

class GraphState(TypedDict):
    # --- Conversation & user intent (checkpointed) ---
    messages: Annotated[list[BaseMessage], add_messages]
    user_demand: str | None

    # --- Current artefacts (checkpointed; overwritten per pass) ---
    topic_proposal: "TopicProposal | None"
    research_brief: "ResearchBrief | None"
    current_draft: "WriterOutput | None"
    visual_assets: "VisualOutput | None"
    safety_report: "SafetyOutput | None"

    # --- Append-only histories (checkpointed; reducer = list concat) ---
    critic_history: Annotated[list["CriticOutput"], add]
    feedback_history: Annotated[list["UserFeedback"], add]

    # --- Routing & cycle control (checkpointed) ---
    routing_decision: "RoutingDecision | None"
    iteration_count: dict[str, int]  # keys: "editor_critic", "researcher", "human_editor", "safety"
```

**Reducer rules:**
- `messages`, `critic_history`, `feedback_history` use append reducers (`add_messages` / `add`)
- All artefact fields are overwrite-on-write (latest value wins)
- `iteration_count` is overwrite-on-write but mutated only by the Supervisor (single writer to avoid races)
- `routing_decision` is overwrite-on-write, set by the Supervisor before each transition

**Persistence:** LangGraph SqliteSaver (MVP) / PostgresSaver (prod). Ephemeral fields (tool cache, prompt render buffer, in-flight LLM futures) are stored in a separate `EphemeralState` object outside the LangGraph checkpointer.

### Supporting Types

```python
from datetime import datetime, timezone
from pydantic import BaseModel, Field, ConfigDict
from typing import Literal, Optional
import uuid

def _utc_now() -> datetime:
    return datetime.now(timezone.utc)

def _uuid4() -> str:
    return str(uuid.uuid4())

class TrendSource(BaseModel):
    """A single trend data source reference."""
    model_config = ConfigDict(strict=True)
    source_name: str = Field(description="e.g. 'X (Twitter)', 'WeChat Hot Search', 'RSS Feed'")
    url: str | None = Field(default=None, description="Original URL if available")
    retrieved_at: datetime = Field(default_factory=_utc_now)
    relevance_score: float = Field(ge=0.0, le=1.0, description="Relevance to the proposed topic")

class Source(BaseModel):
    """A research source with citation metadata."""
    model_config = ConfigDict(strict=True)
    source_id: str = Field(default_factory=_uuid4)
    title: str
    url: str | None = None
    snippet: str = Field(description="Key excerpt from the source")
    credibility_score: float = Field(ge=0.0, le=1.0, default=0.8)

class Citation(BaseModel):
    """A factual claim with its source reference."""
    model_config = ConfigDict(strict=True)
    claim: str
    source_id: str
    verified: bool = Field(default=False, description="Whether the citation was verified by Researcher")

class DimensionScore(BaseModel):
    """Score for a single rubric dimension."""
    model_config = ConfigDict(strict=True)
    dimension: str
    score: float = Field(ge=0.0, le=100.0)
    passed: bool
    reasoning: str = Field(description="Brief explanation of the score")

class GeneratedImage(BaseModel):
    """A single generated image asset."""
    model_config = ConfigDict(strict=True)
    image_id: str = Field(default_factory=_uuid4)
    file_path: str | None = Field(default=None, description="Local file path")
    url: str | None = Field(default=None, description="Remote URL")
    prompt_used: str
    width: int | None = None
    height: int | None = None

class VideoAsset(BaseModel):
    """A generated video asset."""
    model_config = ConfigDict(strict=True)
    video_id: str = Field(default_factory=_uuid4)
    file_path: str | None = None
    url: str | None = None
    duration_seconds: float | None = None
    prompt_used: str

class TrendItem(BaseModel):
    """A single trend entry from the Scout."""
    model_config = ConfigDict(strict=True)
    keyword: str
    source: str
    momentum: float = Field(ge=0.0, le=1.0, description="Trend momentum score")
    sentiment: float = Field(ge=-1.0, le=1.0, description="Sentiment polarity")
    volume: int | None = Field(default=None, description="Mention volume if available")
    url: str | None = None
```

### Agent Output Models

#### TopicProposal (Topic Selector)

```python
class TopicProposal(BaseModel):
    """Output of the Topic Selector agent."""
    model_config = ConfigDict(strict=True)
    proposal_id: str = Field(default_factory=_uuid4)
    topics: list[TopicEntry] = Field(min_length=1, max_length=5, description="Ranked topic proposals")
    created_at: datetime = Field(default_factory=_utc_now)

class TopicEntry(BaseModel):
    """A single ranked topic proposal."""
    model_config = ConfigDict(strict=True)
    rank: int = Field(ge=1)
    topic_text: str
    platform: Literal["medium", "wechat", "x", "all"]
    trend_sources: list[TrendSource]
    virality_score: float = Field(ge=0.0, le=1.0)
    mood_score: float = Field(ge=0.0, le=1.0)
    engagement_proxy: float = Field(ge=0.0, description="Projected engagement relative to baseline")
    rationale: str = Field(description="Why this topic was selected and ranked")
```

#### ScoutOutput (Trend & Mood Scout)

```python
class ScoutOutput(BaseModel):
    """Output of the Trend & Mood Scout agent."""
    model_config = ConfigDict(strict=True)
    scout_id: str = Field(default_factory=_uuid4)
    trends: list[TrendItem] = Field(description="Current trending items across sources")
    mood_summary: str = Field(description="Natural-language summary of current public mood")
    data_freshness: datetime = Field(default_factory=_utc_now, description="Timestamp of freshest data point")
    source_coverage: dict[str, bool] = Field(
        description="Which sources were successfully queried: {source_name: reachable}"
    )
    created_at: datetime = Field(default_factory=_utc_now)
```

#### ResearchBrief (Researcher)

```python
class ResearchBrief(BaseModel):
    """Output of the Researcher agent."""
    model_config = ConfigDict(strict=True)
    brief_id: str = Field(default_factory=_uuid4)
    topic: str
    key_facts: list[str] = Field(description="Core facts gathered for the topic")
    sources: list[Source] = Field(description="All sources consulted")
    citations: list[Citation] = Field(description="Verified factual claims with source refs")
    relevant_memory_context: str = Field(
        description="Summary of relevant past content from Chroma memory"
    )
    knowledge_gaps: list[str] = Field(
        description="Topics where information was insufficient; may trigger re-research"
    )
    created_at: datetime = Field(default_factory=_utc_now)
```

#### WriterOutput (Writer)

```python
class MediumAdaptation(BaseModel):
    model_config = ConfigDict(strict=True)
    title: str
    subtitle: str
    tags: list[str] = Field(max_length=5)
    canonical_url: str | None = None

class WeChatAdaptation(BaseModel):
    model_config = ConfigDict(strict=True)
    title: str
    summary: str = Field(max_length=120, description="WeChat summary, 120 char max")
    wechat_friendly_hooks: list[str] = Field(description="Hooks tailored for WeChat reader behavior")
    censorship_safe: bool = Field(description="Whether the content passes WeChat policy checks")

class XThreadAdaptation(BaseModel):
    model_config = ConfigDict(strict=True)
    thread_posts: list[str] = Field(description="Individual posts in the thread, each ≤ 280 chars")
    media_attachments: list[str] = Field(description="URLs or paths to attached media")

class WriterOutput(BaseModel):
    """Output of the Writer agent."""
    model_config = ConfigDict(strict=True)
    draft_id: str = Field(default_factory=_uuid4)
    draft_markdown: str
    medium: MediumAdaptation
    wechat: WeChatAdaptation
    x_thread: XThreadAdaptation
    confidence_score: float = Field(ge=0.0, le=1.0)
    sources: list[str] = Field(description="Source URLs referenced in the draft")
    word_count: int | None = None
    created_at: datetime = Field(default_factory=_utc_now)
```

#### EditorOutput (Editor / Refiner)

```python
class EditorOutput(BaseModel):
    """Output of the Editor/Refiner agent."""
    model_config = ConfigDict(strict=True)
    edit_id: str = Field(default_factory=_uuid4)
    revised_draft_markdown: str
    changes_summary: str = Field(description="Human-readable summary of what changed")
    sections_modified: list[str] = Field(description="Section headings that were changed")
    edit_rationale: str = Field(description="Why these edits were made, referencing critic feedback")
    revision_number: int = Field(ge=1, description="Which revision pass this is")
    created_at: datetime = Field(default_factory=_utc_now)
```

#### CriticOutput (Quality Critic)

```python
class CriticOutput(BaseModel):
    """Output of the Quality Critic agent."""
    model_config = ConfigDict(strict=True)
    critic_id: str = Field(default_factory=_uuid4)
    overall_score: float = Field(ge=0.0, le=100.0)
    dimension_scores: list[DimensionScore] = Field(
        description="Scores for each of the 7 rubric dimensions"
    )
    passed: bool = Field(description="Whether the draft meets the overall quality threshold")
    improvement_suggestions: list[str] = Field(
        description="Specific, actionable suggestions for improvement"
    )
    factual_citations_checked: bool = Field(
        description="Whether all citations were verified against sources"
    )
    delta_from_previous: float | None = Field(
        default=None,
        description="Score improvement vs. previous CriticOutput (None if first pass)"
    )
    created_at: datetime = Field(default_factory=_utc_now)
```

#### VisualOutput (Visual Artist — Phase 2)

```python
class VisualOutput(BaseModel):
    """Output of the Visual Artist agent."""
    model_config = ConfigDict(strict=True)
    output_id: str = Field(default_factory=_uuid4)
    images: list[GeneratedImage] = Field(description="Generated image assets")
    video_asset: VideoAsset | None = Field(default=None, description="Generated video if applicable")
    style_consistency_score: float = Field(
        ge=0.0, le=1.0,
        description="CLIP cosine similarity vs. reference images (target ≥ 0.85)"
    )
    reference_images_used: list[str] = Field(description="IDs of reference images used for style")
    generation_params: dict[str, str] = Field(
        description="Model parameters: provider, model, style keywords"
    )
    created_at: datetime = Field(default_factory=_utc_now)
```

#### SafetyOutput (Content Safety Agent — Phase 2)

```python
class SafetyFlag(BaseModel):
    """A single safety concern flagged by the Content Safety Agent."""
    model_config = ConfigDict(strict=True)
    category: Literal["toxicity", "bias", "policy_risk", "misinformation", "wechat_policy"]
    severity: Literal["low", "medium", "high"]
    description: str
    source_text_snippet: str = Field(description="The text that triggered this flag")

class SafetyOutput(BaseModel):
    """Output of the Content Safety Agent."""
    model_config = ConfigDict(strict=True)
    safety_id: str = Field(default_factory=_uuid4)
    passed: bool
    risk_score: float = Field(ge=0.0, le=1.0, description="Overall risk score (threshold default 0.7)")
    flags: list[SafetyFlag]
    wechat_policy_safe: bool
    recommended_action: Literal["approve", "revise", "block"]
    moderation_model: str = Field(description="Which model performed the moderation check")
    created_at: datetime = Field(default_factory=_utc_now)
```

#### PublisherOutput (Publisher Agent)

```python
class PublisherOutput(BaseModel):
    """Output of the Publisher Agent."""
    model_config = ConfigDict(strict=True)
    publish_id: str = Field(default_factory=_uuid4)
    platform: Literal["medium", "wechat", "x"]
    published_url: str | None = Field(default=None, description="URL of published content (None if failed)")
    published_at: datetime | None = None
    platform_response: dict[str, str] = Field(
        description="Raw platform API response (status codes, IDs, etc.)"
    )
    status: Literal["published", "failed", "pending"]
    media_attachments_published: list[str] = Field(
        default_factory=list, description="URLs of published media assets"
    )
    error_message: str | None = Field(default=None, description="Error details if status is 'failed'")
```

#### AnalystOutput (Performance Analyst — Phase 3)

```python
class AnalystOutput(BaseModel):
    """Output of the Performance Analyst agent."""
    model_config = ConfigDict(strict=True)
    report_id: str = Field(default_factory=_uuid4)
    content_id: str
    engagement_metrics: dict[str, float] = Field(
        description="Platform-specific metrics: views, likes, shares, comments, click-through"
    )
    delta_vs_baseline: dict[str, float] = Field(
        description="Percentage change vs. historical baseline for each metric"
    )
    report_summary: str = Field(description="Natural-language performance summary")
    recommendations: list[str] = Field(
        description="Actionable recommendations for future content"
    )
    reporting_period_hours: int = Field(default=24, description="Hours since publish")
    created_at: datetime = Field(default_factory=_utc_now)
```

#### UserFeedback

```python
class UserFeedback(BaseModel):
    """A single piece of user feedback, stored in feedback_history."""
    model_config = ConfigDict(strict=True)
    feedback_id: str = Field(default_factory=_uuid4)
    feedback_text: str
    target_sections: list[str] = Field(
        default_factory=list,
        description="Section headings the feedback applies to (empty = entire draft)"
    )
    timestamp: datetime = Field(default_factory=_utc_now)
    feedback_type: Literal["revision_request", "approval", "rejection", "general"]
```

#### RoutingDecision (Supervisor)

```python
class RoutingDecision(BaseModel):
    """Supervisor's routing decision for the next graph transition."""
    model_config = ConfigDict(strict=True)
    next_node: Literal[
        "scout", "topic_selector", "researcher", "writer",
        "visual", "editor", "critic", "safety",
        "publisher", "analyst", "human", "end"
    ]
    reason: str
    max_iterations_remaining: int = Field(ge=0)
    re_invoke_nodes: list[str] = Field(
        default_factory=list,
        description="Nodes to re-invoke (e.g. ['researcher'] for fact-fix)"
    )
    rule_matched: str | None = Field(
        default=None,
        description="Which deterministic rule triggered this decision (None if LLM fallback)"
    )
    timestamp: datetime = Field(default_factory=_utc_now)
```

### Tool Interface Contracts

All tools are registered in `tools/registry.py` with typed input/output models.

```python
class ToolInput(BaseModel):
    """Base class for all tool inputs."""
    tool_name: str
    request_id: str = Field(default_factory=_uuid4)

class ToolOutput(BaseModel):
    """Base class for all tool outputs."""
    success: bool
    error: str | None = None
    latency_ms: int | None = None

# --- X (Twitter) Search ---

class XSearchInput(ToolInput):
    tool_name: str = "x_search"
    query: str
    search_type: Literal["keyword", "semantic"] = "keyword"
    max_results: int = Field(default=10, ge=1, le=100)
    time_range_hours: int = Field(default=24, ge=1)

class XSearchOutput(ToolOutput):
    results: list[dict[str, str]] = Field(
        description="List of tweets with fields: id, text, author, created_at, metrics"
    )
    rate_limit_remaining: int | None = None

# --- Grok Imagine ---

class GrokImagineInput(ToolInput):
    tool_name: str = "grok_imagine"
    prompt: str
    reference_images: list[str] = Field(
        default_factory=list, description="Paths or URLs to reference images for style"
    )
    style_keywords: list[str] = Field(default_factory=list)
    width: int = 1024
    height: int = 1024

class GrokImagineOutput(ToolOutput):
    image_url: str | None = None
    image_path: str | None = None

# --- Platform Publishing ---

class PublishInput(ToolInput):
    tool_name: str = "publish"
    platform: Literal["medium", "wechat", "x"]
    title: str
    content: str
    tags: list[str] = Field(default_factory=list)
    media_paths: list[str] = Field(default_factory=list)

class PublishOutput(ToolOutput):
    published_url: str | None = None
    platform_id: str | None = None

# --- Content Safety Moderation ---

class SafetyCheckInput(ToolInput):
    tool_name: str = "safety_check"
    text: str
    check_wechat_policy: bool = True
    language: Literal["en", "zh", "auto"] = "auto"

class SafetyCheckOutput(ToolOutput):
    risk_score: float = Field(ge=0.0, le=1.0)
    flags: list[SafetyFlag]
    wechat_policy_safe: bool

# --- CLIP Similarity ---

class CLIPCheckInput(ToolInput):
    tool_name: str = "clip_similarity"
    reference_image_path: str
    generated_image_path: str

class CLIPCheckOutput(ToolOutput):
    cosine_similarity: float = Field(ge=0.0, le=1.0)
    model_used: str = "sentence-transformers/all-MiniLM-L6-v2"
```

### Error & Diagnostic Models

```python
class ErrorPayload(BaseModel):
    """Standard error model for inter-agent communication."""
    model_config = ConfigDict(strict=True)
    error_id: str = Field(default_factory=_uuid4)
    source_agent: str
    error_type: Literal[
        "validation_error", "llm_timeout", "llm_rate_limit",
        "llm_invalid_output", "tool_failure", "memory_error",
        "publishing_error", "configuration_error"
    ]
    message: str
    retry_count: int = Field(default=0, ge=0)
    recoverable: bool = Field(description="Whether automatic retry is appropriate")
    context: dict[str, str] = Field(
        default_factory=dict, description="Additional context for debugging"
    )
    timestamp: datetime = Field(default_factory=_utc_now)
```

### Notification Payloads

```python
class NotificationPayload(BaseModel):
    """Payload for push notifications across channels."""
    model_config = ConfigDict(strict=True)
    notification_id: str = Field(default_factory=_uuid4)
    notification_type: Literal[
        "human_review_required", "human_review_reminder", "human_review_timeout",
        "publish_success", "publish_failure", "budget_warning",
        "system_error", "content_ready"
    ]
    title: str
    body: str
    thread_id: str = Field(description="LangGraph thread_id for deep link back to Streamlit")
    priority: Literal["low", "normal", "high", "urgent"] = "normal"
    actions: list[str] = Field(
        default_factory=list,
        description="Quick actions: ['approve', 'reject', 'review', 'dismiss']"
    )
    channels: list[Literal["telegram", "discord", "slack", "email"]] = Field(
        default_factory=lambda: ["telegram"]
    )
    timestamp: datetime = Field(default_factory=_utc_now)

class TelegramNotification(NotificationPayload):
    parse_mode: Literal["Markdown", "HTML"] = "Markdown"
    reply_markup: dict | None = Field(
        default=None, description="Inline keyboard for quick actions"
    )

class EmailNotification(NotificationPayload):
    subject: str
    html_body: str | None = None
```

### Memory Layer Interface

```python
class MemoryQuery(BaseModel):
    """Query against the Chroma vector store."""
    model_config = ConfigDict(strict=True)
    query_text: str
    collection: str = Field(default="pred17ator_v1")
    n_results: int = Field(default=5, ge=1, le=50)
    filter_metadata: dict[str, str] = Field(default_factory=dict)
    include: list[str] = Field(
        default_factory=lambda: ["documents", "metadatas", "distances"]
    )

class MemoryResult(BaseModel):
    """Result from a Chroma query."""
    model_config = ConfigDict(strict=True)
    documents: list[str]
    metadatas: list[dict[str, str]]
    distances: list[float]
    query_latency_ms: int | None = None
```

### Configuration Schema

The routing configuration lives in `config/routing-v1.0.yaml`:

```yaml
# config/routing-v1.0.yaml
version: "1.0"
updated_at: "2026-05-03"

# Default model for unspecified tasks
default_model: "x-ai/grok-4"

# Fallback chain (tried in order on failure)
fallback_chain:
  - "x-ai/grok-4"
  - "anthropic/claude-opus-4-7"
  - "zhipu/glm-4-plus"
  - "minimax/text-01"
  - "deepseek/deepseek-chat"

# Per-agent model assignments
agents:
  scout:
    primary: "x-ai/grok-4"
    temperature: 0.3
    max_tokens: 2000
  topic_selector:
    primary: "x-ai/grok-4"
    temperature: 0.5
    max_tokens: 1500
  researcher:
    primary: "x-ai/grok-4"
    temperature: 0.2
    max_tokens: 4000
  writer:
    primary: "x-ai/grok-4"
    temperature: 0.7
    max_tokens: 8000
    # Per-platform overrides
    wechat_override:
      primary: "zhipu/glm-4-plus"
      temperature: 0.7
  editor:
    primary: "x-ai/grok-4"
    temperature: 0.4
    max_tokens: 8000
  critic:
    primary: "anthropic/claude-opus-4-7"
    temperature: 0.1
    max_tokens: 3000
  safety:
    primary: "anthropic/claude-opus-4-7"
    temperature: 0.0
    max_tokens: 2000
  publisher:
    primary: "x-ai/grok-4"
    temperature: 0.2
    max_tokens: 1500
  analyst:
    primary: "x-ai/grok-4"
    temperature: 0.3
    max_tokens: 2000
  supervisor_llm_fallback:
    primary: "anthropic/claude-opus-4-7"
    temperature: 0.1
    max_tokens: 500

# Supervisor deterministic routing rules
routing_rules:
  - name: "initial_demand"
    condition: "user_demand is not None and topic_proposal is None"
    next_node: "scout"

  - name: "after_scout"
    condition: "topic_proposal is None and research_brief is None"
    next_node: "topic_selector"

  - name: "after_topic"
    condition: "topic_proposal is not None and research_brief is None"
    next_node: "researcher"

  - name: "after_research"
    condition: "research_brief is not None and current_draft is None"
    next_node: "writer"

  - name: "after_writer"
    condition: "current_draft is not None and iteration_count.get('editor_critic', 0) == 0"
    next_node: "editor"

  - name: "after_editor_to_critic"
    condition: "current_draft is not None and critic_history length increased"
    next_node: "critic"

  - name: "critic_pass"
    condition: "latest_critic.passed == True"
    next_node: "safety"

  - name: "critic_fail_retry"
    condition: "latest_critic.passed == False and iteration_count['editor_critic'] < 3"
    next_node: "editor"

  - name: "critic_fail_exhausted"
    condition: "latest_critic.passed == False and iteration_count['editor_critic'] >= 3"
    next_node: "human"

  - name: "safety_approve"
    condition: "safety_report.passed == True"
    next_node: "human"

  - name: "safety_revise"
    condition: "safety_report.recommended_action == 'revise' and iteration_count['safety'] < 2"
    next_node: "editor"

  - name: "safety_block"
    condition: "safety_report.recommended_action == 'block'"
    next_node: "human"

  - name: "human_approved"
    condition: "human_approved == True"
    next_node: "publisher"

  - name: "human_feedback"
    condition: "human_feedback is not None"
    next_node: "editor"

  - name: "after_publish"
    condition: "publisher_output.status == 'published'"
    next_node: "analyst"

  - name: "pipeline_complete"
    condition: "analyst_output is not None"
    next_node: "end"

# Budget and cost control
budget:
  per_campaign_max_usd: 20.0
  warning_threshold_pct: 80
  per_piece_target_usd: 12.0
```

### Versioning & Migration Strategy

**Schema versioning:**
- All model changes are backward-compatible (new fields have defaults)
- Breaking changes require a new collection name in Chroma (`pred17ator_v{N+1}`)
- Migration script: `scripts/migrate_schema.py` runs on startup, checks collection version

**Config versioning:**
- `config/routing-v{version}.yaml` with semantic versioning
- `CHANGELOG-config.md` required for every change
- Git-tracked; only secrets are gitignored

**Model contract testing:**
- Every Pydantic model has a corresponding unit test in `tests/unit/test_models.py`
- Contract tests validate that each agent's output satisfies the next agent's input schema
- VCR cassettes capture real LLM outputs for regression testing

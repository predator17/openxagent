<!-- Doc version: 2.4 · Last updated: 2026-12-22 · Status: Production-synced (Round 6 · Native Async X API v2 Publisher, OAuth 2.0 PKCE + OAuth 1.0a Auth, XTokenStore & /api/x/* Endpoints) · Owner: Lead Engineer / Architect · Source of truth: src/pred17ator/models/*.py + src/pred17ator/graph/{state,checkpointer}.py + src/pred17ator/llm/{_gateway_types,catalog,gateway}.py + src/pred17ator/tools/search/grok_x_search.py + src/pred17ator/tools/publishing/{x,x_oauth}.py + src/pred17ator/web/{routes,schemas,manager}.py -->
<!-- v2.4 changelog: Documented Round 6 native async httpx X API v2 publisher (/2/media/upload single-shot images + chunked INIT/APPEND/FINALIZE/STATUS MP4 videos, POST /2/tweets reply chaining, smart video/image separation), dual OAuth 2.0 PKCE + RFC 5849 OAuth 1.0a auth, lazy SQLite XTokenStore (0o600), and /api/x/{status,verify,oauth/start,oauth/callback,disconnect} FastAPI routes. -->

# Interface & Contract Specifications — `pred17ator`

> **Scope.** Document **#7** of the project inventory — the binding contract specification across every boundary of **`pred17ator` v0.2.0**: Pydantic v2 domain models (`src/pred17ator/models/`), LangGraph `GraphState` (`src/pred17ator/graph/state.py`), Tool Protocol & Registry (`src/pred17ator/tools/`), Dual-Provider `LLMGateway` & `ModelCatalogService` (`src/pred17ator/llm/`), and the Hybrid X Studio FastAPI REST + WebSocket API (`src/pred17ator/web/`).
>
> **Tooling baseline.** Python `3.14.11` (`>=3.14`) · Pydantic `>=2.10` · LangGraph `>=1.1,<2.0` · FastAPI `>=0.115` · `mypy --strict` · `ruff` (`py314`).

---

### 1. Document Map & Reading Order

| § | Section | Source Module(s) |
|---|---------|------------------|
| 2 | Conventions, Module Map & Versioning | `src/pred17ator/models/` |
| 3 | `StrictModel`, `VersionedModel`, `UTCDatetime` | `models/base.py` |
| 4 | Core Type Aliases, Literals & Enums | `models/base.py`, `models/enums.py` |
| 5 | `GraphState` (38 Fields) & `EphemeralState` | `graph/state.py` |
| 6 | State Reducers & BR-02 Enforcement | `graph/state.py`, `graph/reducers.py` |
| 7 | Shared Domain Models (`Citation`, `CostBreakdown`, `TraceMetadata`) | `models/base.py` |
| 8 | Agent I/O Contracts — Master Matrix | `agents/*.py` |
| 9 | `WriterOutput` & `XThreadAdaptation` | `models/writer.py` |
| 10 | `CriticOutput` & 7-Dimension Frozen Rubric | `models/critic.py` |
| 11 | `SafetyOutput`, `SafetyFlag` & Guardrail Verdicts | `models/safety.py`, `models/guardrails.py` |
| 12 | `RoutingDecision` (13-Value `NextNode`) & Cycle Bounds | `models/routing.py`, `graph/cycle_bounds.py` |
| 13 | `ScoutOutput`, `TopicProposal`, `ResearchBrief` | `models/scout.py`, `models/research.py` |
| 14 | `VisualAsset` & `VisualOutput` | `models/visual.py` |
| 15 | `PublishRequest`, `PublishReceipt`, `PublisherOutput` | `models/publisher.py` |
| 16 | `EngagementMetrics` & `AnalyticsReport` | `models/analyst.py` |
| 17 | `TopicSelectionDecision`, `UserFeedback`, `HumanCheckpointDecision` | `models/user.py` |
| 18 | Universal `Tool` Protocol, `ToolEnvelope` & `ToolRegistry` | `models/tools.py`, `tools/registry.py` |
| 19 | Tool Signature Catalog (X Search, Dual-Provider Media, CLIP, Safety, X Publish, Memory) | `models/tools.py`, `tools/` |
| 20 | Dual-Provider `LLMGateway` & `ModelCatalogService` Contracts | `llm/_gateway_types.py`, `llm/catalog.py`, `llm/gateway.py` |
| 20b | Hybrid X Studio FastAPI REST, Media Range & WebSocket API Contracts | `web/routes.py`, `web/schemas.py` |
| 21 | Idempotency Keys & Side-Effect Boundary | `models/tools.py`, `tools/idempotency.py` |
| 22 | `ErrorEnvelope`, `ERROR_CODES` & Exception Hierarchy | `models/errors.py` |
| 23 | Contract Verification & CI Gates | `tests/unit/models/`, `tests/unit/web/` |
| 24 | Compatibility & Schema Evolution Policy | — |
| 25 | Traceability Matrix | — |
| A–C | Appendices: Public Re-Exports (`models/__init__.py`), JSON Schema Introspection, Glossary | `models/__init__.py` |

---

### 2. Conventions, Module Map & Versioning

| Module | Responsibility | Imports Allowed |
|--------|----------------|-----------------|
| `src/pred17ator/models/base.py` | `StrictModel`, `VersionedModel`, `UTCDatetime`, type aliases, `Citation`, `CostBreakdown`, `TraceMetadata`, `evolve()` | stdlib, `pydantic` |
| `src/pred17ator/models/enums.py` | `PlatformEnum`, `PostMode`, `SafetyActionEnum`, `CampaignStatus` | stdlib |
| `src/pred17ator/models/*.py` | Domain output, tool, memory, guardrail, and error models | `models/base.py`, sibling model types |
| `src/pred17ator/graph/state.py` | **`GraphState` (38 fields)**, `EphemeralState`, `merge_state()` (lives in `graph/`, not `models/`) | `models/*`, `langgraph`, `langchain_core` |
| `src/pred17ator/llm/_gateway_types.py` & `catalog.py` | `LLMRequest`, `LLMResponse`, `ProviderModelCatalog`, `CatalogModelItem` | `models/*`, `settings`, `httpx` |
| `src/pred17ator/web/schemas.py` | FastAPI request/response `APIModel` contracts | stdlib, `pydantic` |

Every `VersionedModel` carries `schema_version: Literal["1.0"] = "1.0"`, timezone-aware UTC `created_at`, and `correlation_id: UUID`.

---

### 3. `StrictModel` & `VersionedModel` (`src/pred17ator/models/base.py`)

```python
class StrictModel(BaseModel):
    """Project-wide immutable Pydantic v2 base (src/pred17ator/models/base.py:90-114).

    Invariants:
      * extra="forbid"       — unknown fields raise ValidationError.
      * frozen=True          — immutable; updates use evolve(model, **kwargs).
      * strict=False         — permits safe JSON/LLM coercion (ISO str -> datetime,
                               UUID str -> UUID) while rejecting invalid types and unknown keys.
      * populate_by_name=True, validate_assignment=True, str_strip_whitespace=True, validate_default=True.
    """

    model_config = ConfigDict(
        extra="forbid",
        frozen=True,
        strict=False,
        populate_by_name=True,
        validate_assignment=True,
        ser_json_timedelta="iso8601",
        ser_json_bytes="base64",
        str_strip_whitespace=True,
        validate_default=True,
    )


class VersionedModel(StrictModel):
    schema_version: Literal["1.0"] = "1.0"
    created_at: UTCDatetime = Field(default_factory=lambda: datetime.now(UTC))
    correlation_id: UUID = Field(default_factory=uuid4)


def evolve[M: StrictModel](model: M, **kwargs: Any) -> M:
    return model.model_copy(update=kwargs)
```

> **Note on `strict=False`:** `models/base.py:107` deliberately configures `strict=False` so structured JSON emitted by OpenRouter / Direct Gemini LLMs and FastAPI payloads coerces ISO-8601 timestamps into `UTCDatetime` and UUID strings into `UUID` cleanly while preserving `extra="forbid"` and `frozen=True`.

---

### 4. Core Type Aliases, Literals & Enums (`models/base.py` & `models/enums.py`)

```python
# src/pred17ator/models/base.py (PEP 695 type statements — Python 3.14)
type ContentId = str
type ThreadId = str
type IterationKey = Literal["editor_critic", "researcher", "human_editor", "safety"]
type Platform = Literal["x"]
type Severity = Literal["low", "medium", "high"]
type SafetyAction = Literal["approve", "revise", "block"]
type NextNode = Literal[
    "scout",
    "topic",
    "topic_checkpoint",
    "researcher",
    "writer",
    "visual",
    "editor",
    "critic",
    "safety",
    "publisher",
    "analyst",
    "human",
    "end",
]  # 13 values
type ModelId = str
type LangCode = Literal["en", "zh-CN", "zh-TW"]
type QualityBand = Literal["red", "amber", "green"]

# CoercedStrList (models/base.py — D9 LLM-output resilience)
# Annotated[list[str], BeforeValidator(coerce_str_list)]
# Coerces None -> [], bare str -> [s], multi-line bullet/numbered strings -> split items,
# drops None elements inside lists, while strictly rejecting non-str items (dict/int)
# and preserving downstream Pydantic constraints (min_length, max_length, non-empty).
# Applied across all 11 LLM-output list[str] fields:
#   TrendSignal.sample_posts, ResearchBrief.{open_questions,style_tone_hints},
#   WriterOutput.sources, XThreadAdaptation.{thread_posts,media_attachments,hashtags},
#   CriticOutput.{rubric_failures,revise_suggestions}, SafetyOutput.moderation_models,
#   RoutingDecision.re_invoke_nodes.

# src/pred17ator/models/enums.py
class PlatformEnum(StrEnum):
    X = "x"

class PostMode(StrEnum):
    THREAD = "thread"
    SINGLE = "single"

class SafetyActionEnum(StrEnum):
    APPROVE = "approve"
    REVISE = "revise"
    BLOCK = "block"

class CampaignStatus(StrEnum):
    RUNNING = "running"
    AWAITING_TOPIC = "awaiting_topic"
    AWAITING_REVIEW = "awaiting_review"
    APPROVED = "approved"
    PUBLISHED = "published"
    FAILED = "failed"
    CAPPED = "capped"
```

---

### 5. `GraphState` (38 Fields) & `EphemeralState` (`src/pred17ator/graph/state.py`)

`GraphState` lives in **`src/pred17ator/graph/state.py`** and declares all **38** channels explicitly so LangGraph never drops state keys across checkpoints:

```python
class GraphState(TypedDict, total=False):
    # --- Group A: Conversation, run intent & dual-provider config (9 fields) ---
    messages: Annotated[list[BaseMessage], add_messages]
    user_demand: str | None
    thread_id: str | None
    post_mode: Literal["thread", "single"] | None
    llm_provider: Literal["openrouter", "gemini"] | None
    reasoning_model: str | None
    image_model: str | None
    video_model: str | None
    thinking_level: str | None

    # --- Group B: Current artefacts & run flags (24 fields; overwrite) ---
    topic_proposal: TopicProposal | None
    topic_alternatives: list[TopicProposal]
    selected_topic_index: int | None
    topic_confirmed: bool | None
    pause_for_topic_selection: bool | None
    research_brief: ResearchBrief | None
    current_draft: WriterOutput | None
    edited_thread_posts: list[str] | None
    visual_assets: VisualOutput | None
    visual_references: list[str]
    visual_attempted: bool | None
    generate_images: bool | None
    generate_video: bool | None
    image_count: int | None
    safety_report: SafetyOutput | None
    safety_agent_enabled: bool | None
    human_approved: bool | None
    revision_requested: bool | None
    last_notified_draft_hash: str | None
    dry_run: bool | None
    published: bool | None
    analytics_report: AnalyticsReport | None
    last_best_draft: WriterOutput | None
    phase3_enabled: bool | None

    # --- Group C: Append-only histories (3 fields; operator.add) ---
    critic_history: Annotated[list[CriticOutput], operator.add]
    feedback_history: Annotated[list[UserFeedback], operator.add]
    draft_history: Annotated[list[WriterOutput], operator.add]

    # --- Group D: Routing & cycle control (2 fields; BR-02 Supervisor-only) ---
    routing_decision: RoutingDecision | None
    iteration_count: IterationCounters  # dict[str, int]


class EphemeralState(TypedDict, total=False):
    """Non-checkpointed transient state — rebuilt on graph resume."""
    tool_cache: dict[str, object]
    prompt_render_buffer: dict[str, str]
```

---

### 6. State Reducers & BR-02 Enforcement

| Channel(s) | Reducer | Protected? |
|------------|---------|------------|
| `messages` | `langgraph.graph.message.add_messages` | No |
| `critic_history`, `feedback_history`, `draft_history` | `operator.add` | No |
| `routing_decision`, `iteration_count` | overwrite | **Yes — `_PROTECTED_FIELDS` (Supervisor-only, BR-02)** |
| Remaining 32 channels | overwrite | No |

`merge_state(prev, partial, caller=...)` and `graph/builder.py::_make_agent_node()` raise `RuntimeError` immediately if any non-`supervisor` caller writes `iteration_count` or `routing_decision`.

---

### 7. Shared Domain Models (`src/pred17ator/models/base.py`)

```python
class CostBreakdown(StrictModel):
    llm_usd: float = Field(ge=0)
    media_usd: float = Field(ge=0, default=0.0)
    tools_usd: float = Field(ge=0, default=0.0)
    total_usd: float = Field(ge=0)      # validated: abs(total_usd - sum) <= 1e-6
    model_id: ModelId | None = None

class TraceMetadata(StrictModel):
    run_id: UUID
    parent_run_id: UUID | None = None
    node_name: str
    iteration: int = Field(ge=0)
    cost: CostBreakdown
    latency_ms: int = Field(ge=0)
    # cls.unset() returns sentinel with node_name="unset"

class Citation(StrictModel):
    url: str
    title: str
    accessed_at: UTCDatetime = Field(default_factory=lambda: datetime.now(UTC))
    snippet: str = Field(default="", max_length=500)
    source_type: Literal["web", "x", "rss", "internal_memory"] = "x"
```

---

### 8. Agent I/O Contracts — Master Matrix

| Node | Reads | Returns (Partial `GraphState`) | Contract § |
|------|-------|--------------------------------|------------|
| `guard` | `user_demand` | `{user_demand}` | §11 |
| `supervisor` | all 38 channels | `{routing_decision, iteration_count, last_best_draft?, messages?}` | §12 |
| `scout` | `user_demand`, `messages` | `{messages}` (wraps `ScoutOutput`) | §13 |
| `topic` | scout signals, `messages` | `{topic_proposal, topic_alternatives, messages}` | §13 |
| `topic_checkpoint` | `topic_alternatives`, `topic_proposal` | `{selected_topic_index, topic_proposal, topic_confirmed, messages}` | §17 |
| `researcher` | `topic_proposal`, `current_draft?`, Memory | `{research_brief, messages}` | §13 |
| `writer` | `topic_proposal`, `research_brief`, `post_mode`, `feedback_history` | `{current_draft, messages}` | §9 |
| `visual` | `current_draft`, `llm_provider`, `image_model`, `video_model`, `image_count`, `generate_images`, `generate_video`, `visual_references` | `{visual_assets, visual_attempted, messages}` | §14 |
| `editor` | `current_draft`, `critic_history[-1]?`, `feedback_history[-1]?`, `edited_thread_posts?` | `{current_draft, draft_history, messages}` | §9 |
| `critic` | `current_draft`, `research_brief`, `visual_assets?` | `{critic_history, messages}` | §10 |
| `safety` | `current_draft`, `visual_assets?` | `{safety_report, messages}` | §11 |
| `human` | full state | `{human_approved, revision_requested, edited_thread_posts?, last_notified_draft_hash?, feedback_history, messages}` | §17 |
| `publisher` | `current_draft`, `visual_assets?`, `safety_report`, `dry_run` | `{published, messages}` (`PublishReceipt`) | §15 |
| `analyst` | `published`, `messages`, Memory | `{analytics_report, messages}` + ChromaDB upsert | §16 |

---

### 9. `WriterOutput` & `XThreadAdaptation` (`src/pred17ator/models/writer.py`)

```python
class XThreadAdaptation(StrictModel):
    thread_posts: list[str] = Field(min_length=1, max_length=25)  # each 1..280 chars
    media_attachments: list[str] = Field(default_factory=list)
    hashtags: list[str] = Field(default_factory=list)
    mode: Literal["thread", "single"] = "thread"

class WriterOutput(VersionedModel):
    draft_markdown: str
    x_thread: XThreadAdaptation
    confidence_score: float = Field(ge=0.0, le=1.0)
    sources: list[str] = Field(default_factory=list)
    citations: list[Citation] = Field(default_factory=list)
    word_count: int | None = Field(default=None, ge=0)  # auto-derived when None
    primary_language: LangCode = "en"
    trace: TraceMetadata = Field(default_factory=TraceMetadata.unset)
```

---

### 10. `CriticOutput` & 7-Dimension Frozen Rubric (`src/pred17ator/models/critic.py`)

```python
class RubricScore(StrictModel):
    dimension: Literal[
        "engagement_potential", "clarity_readability", "emotional_resonance",
        "trend_mood_alignment", "factual_accuracy",
        "platform_optimization", "visual_synergy",
    ]
    weight: float = Field(ge=0.0, le=1.0)
    score: float = Field(ge=0.0, le=100.0)
    rationale: str = Field(min_length=10, max_length=600)
    evidence: list[Citation] = Field(default_factory=list)

class CriticOutput(VersionedModel):
    iteration: int = Field(ge=0, default=0)
    overall_score: float = Field(ge=0.0, le=100.0)
    delta_vs_previous: float | None = None              # 5.0-point exit guard
    delta_summary: str | None = None
    rubric: list[RubricScore] = Field(min_length=7, max_length=7)
    weighted_average: float = Field(ge=0.0, le=100.0)   # validated within ±0.5
    rubric_failures: list[str] = Field(default_factory=list)
    revise_suggestions: list[str] = Field(default_factory=list)
    factual_accuracy_pct: float = Field(ge=0.0, le=100.0, default=100.0)
    re_invoke_researcher: bool = False
    quality_band: QualityBand = "amber"                 # green >= 85.0, amber 70..84.9, red < 70
    trace: TraceMetadata = Field(default_factory=TraceMetadata.unset)
```

Frozen weights (sum `= 1.0`, enforced by `_frozen_rubric_invariants` & `config/critic-rubric-v1.0.yaml`): `engagement_potential: 0.25`, `clarity_readability: 0.20`, `emotional_resonance: 0.20`, `trend_mood_alignment: 0.15`, `factual_accuracy: 0.10`, `platform_optimization: 0.05`, `visual_synergy: 0.05`.

---

### 11. `SafetyOutput`, `SafetyFlag` & Guardrail Verdicts (`models/safety.py` & `models/guardrails.py`)

```python
type SafetyCategory = Literal[
    "toxicity", "bias", "policy_risk", "misinformation",
    "x_policy", "pii_leak", "prompt_injection",
]

class SafetyFlag(StrictModel):
    category: SafetyCategory
    severity: Severity
    description: str = Field(min_length=5, max_length=600)
    source_text_snippet: str = Field(max_length=400)
    rule_id: str | None = None
    confidence: float = Field(ge=0.0, le=1.0, default=1.0)

class SafetyOutput(VersionedModel):
    passed: bool
    risk_score: float = Field(ge=0.0, le=1.0)
    flags: list[SafetyFlag] = Field(default_factory=list)
    recommended_action: SafetyAction
    risk_threshold: float = Field(ge=0.0, le=1.0, default=0.7)
    moderation_models: list[ModelId] = Field(default_factory=list)
    trace: TraceMetadata = Field(default_factory=TraceMetadata.unset)
    # Invariants: HIGH flag => block; passed=True => approve; passed=False => not approve

class InjectionVerdict(StrictModel):
    verdict: Literal["block", "allow", "sanitize"]
    score: float = Field(ge=0.0, le=1.0)
    categories: tuple[InjectionCategory, ...] = ()
    redacted_text: str = ""
```

---

### 12. `RoutingDecision` & Cycle Bounds (`src/pred17ator/models/routing.py`)

```python
class RoutingDecision(VersionedModel):
    next_node: NextNode                                 # 13 values incl. "topic_checkpoint"
    reason: str = Field(min_length=3, max_length=400)
    max_iterations_remaining: int = Field(ge=0)
    re_invoke_nodes: list[str] = Field(default_factory=list)  # subset of 6 work nodes
    rule_id: str | None = None
    fallback_to_llm: bool = False
    cost_so_far_usd: float = Field(ge=0.0, default=0.0)
    cost_cap_usd: float = Field(ge=0.0, default=5.0)    # validated: cost_so_far_usd <= cost_cap_usd
```

| `iteration_count` Key | Limit (`config/cycle-policy-v1.0.yaml`) | Exhaustion Target |
|-----------------------|-----------------------------------------|-------------------|
| `editor_critic` | `<= 3` (and `Δscore >= 5.0` pts) | `human` |
| `researcher` | `<= 2` | `human` (publish-blocked) |
| `human_editor` | `<= 5` | `end` (auto-pause) |
| `safety` | `<= 2` | `human` (force `block`) |

---

### 13. `ScoutOutput`, `TopicProposal` & `ResearchBrief` (`models/scout.py` & `models/research.py`)

```python
class TrendSignal(StrictModel):
    keyword: str = Field(min_length=1)
    platform: Platform | Literal["web", "rss"] = "x"
    virality_score: float = Field(ge=0.0, le=1.0)
    sentiment_score: float = Field(ge=-1.0, le=1.0)
    sample_posts: list[str] = Field(default_factory=list, max_length=10)
    captured_at: UTCDatetime = Field(default_factory=lambda: datetime.now(UTC))

class ScoutOutput(VersionedModel):
    signals: list[TrendSignal] = Field(default_factory=list, min_length=0)
    sanitized: bool = True
    trace: TraceMetadata = Field(default_factory=TraceMetadata.unset)

class TopicProposal(VersionedModel):
    title: str = Field(min_length=1)
    angle: str = Field(min_length=1)
    target_platform: Platform = "x"
    rationale: str = Field(min_length=1)
    virality_score: float = Field(ge=0.0, le=1.0)
    mood_alignment: float = Field(ge=-1.0, le=1.0)
    projected_engagement: float = Field(ge=0.0)
    citations: list[Citation] = Field(min_length=1)
    trace: TraceMetadata = Field(default_factory=TraceMetadata.unset)

class ResearchClaim(StrictModel):
    claim: str = Field(min_length=1)
    citations: list[Citation] = Field(min_length=1)
    confidence: float = Field(ge=0.0, le=1.0)

class ResearchBrief(VersionedModel):
    topic_id: UUID = Field(default_factory=uuid4)
    summary: str = Field(max_length=4_000)
    key_facts: list[ResearchClaim] = Field(min_length=3)
    open_questions: list[str] = Field(default_factory=list)
    style_tone_hints: list[str] = Field(default_factory=list)
    trace: TraceMetadata = Field(default_factory=TraceMetadata.unset)
```

---

### 14. `VisualAsset` & `VisualOutput` (`src/pred17ator/models/visual.py`)

```python
class VisualAsset(StrictModel):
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
    provider: str = Field(min_length=1)                 # e.g. "openrouter.image", "gemini.video", "llm.image_gen"
    cost_usd: float = Field(ge=0.0)
    attached_tweet_index: int | None = Field(ge=0, default=None)
    # Round 4 optional render-spec metadata (defaults None for backward-compatible checkpoints)
    resolution: str | None = None                       # e.g. "1K", "2K", "720p", "1080p"
    aspect_ratio: str | None = None                     # e.g. "16:9", "4:5", "9:16"
    fps: int | None = Field(ge=1, default=None)         # 24 | 30 | 60
    has_audio: bool | None = None                       # True | False
    output_format: str | None = None                    # "png" | "jpeg" | "webp" | "mp4"
    seed: int | None = None

class VisualOutput(VersionedModel):
    assets: list[VisualAsset] = Field(min_length=1)
    avg_clip_similarity: float = Field(ge=0.0, le=1.0)
    style_consistency_passed: bool
    fallback_used: bool = False
    clip_threshold: float = Field(ge=0.0, le=1.0, default=0.85)
    trace: TraceMetadata
```

---

### 15. X Publishing Contracts (`src/pred17ator/models/publisher.py`)

```python
class PublishRequest(StrictModel):
    platform: Platform = "x"
    draft: WriterOutput
    visuals: VisualOutput | None = None
    safety: SafetyOutput                                # validator enforces recommended_action == "approve"
    idempotency_key: str
    dry_run: bool = True

class PublishReceipt(VersionedModel):
    platform: Platform = "x"
    external_id: str
    url: str | None = None
    status: Literal["published", "dry_run_ok", "draft_saved", "scheduled", "failed"]
    error: ErrorEnvelope | None = None
    cost_usd: float = Field(ge=0.0)
    latency_ms: int = Field(ge=0)
    idempotency_key: str
    trace: TraceMetadata

class PublisherOutput(VersionedModel):
    receipts: list[PublishReceipt] = Field(min_length=1)
    all_succeeded: bool                                 # matches {"published", "dry_run_ok", "draft_saved", "scheduled"}
```

---

### 16. `AnalyticsReport` & `EngagementMetrics` (`src/pred17ator/models/analyst.py`)

```python
class EngagementMetrics(StrictModel):
    platform: Platform                                  # "x"
    impressions: int = Field(ge=0)
    likes: int = Field(ge=0)
    comments: int = Field(ge=0)
    shares: int = Field(ge=0)
    saves: int | None = Field(ge=0, default=None)
    watch_time_s: float | None = Field(ge=0.0, default=None)
    captured_at: UTCDatetime

class AnalyticsReport(VersionedModel):
    content_id: ContentId
    publish_receipts: list[PublishReceipt]
    metrics: list[EngagementMetrics]
    delta_vs_baseline: dict[str, float]
    learnings: list[str] = Field(default_factory=list)
    feedback_for_critic_calibration: bool = False
    trace: TraceMetadata
```

---

### 17. Human-in-the-Loop Contracts (`src/pred17ator/models/user.py`)

```python
class TopicSelectionDecision(VersionedModel):
    selected_index: int = Field(ge=0, default=0)
    custom_title: str | None = None
    custom_angle: str | None = None

class UserFeedback(VersionedModel):
    free_text: str = Field(min_length=1, max_length=4_000)
    section_targets: list[str] = Field(default_factory=list)
    sentiment: Literal["approve", "revise", "reject"]
    requested_re_invokes: list[str] = Field(default_factory=list)  # subset of writer/visual/editor/researcher
    is_pii_redacted: bool = True
    received_at: UTCDatetime

class HumanCheckpointDecision(VersionedModel):
    approved: bool
    feedback: UserFeedback | None = None                # required when approved=False
    edited_posts: list[str] | None = None               # inline Studio X edits (<= 280 chars)
    timeout_tier: Literal[0, 1, 2, 3] = 0
    auto_paused: bool = False                           # valid only at timeout_tier == 3
    channel: Literal["telegram", "discord", "slack", "email", "ui"] = "ui"
    hmac_token: str | None = None                       # constant-time HMAC-SHA256 verification
```

---

### 18. Universal `Tool` Protocol, `ToolEnvelope` & `ToolRegistry` (`models/tools.py` & `tools/registry.py`)

```python
class ToolEnvelope(StrictModel, Generic[Out_]):
    ok: bool
    value: Out_ | None = None
    error: ErrorEnvelope | None = None
    attempts: int = Field(ge=1, default=1)
    cost: CostBreakdown
    latency_ms: int = Field(ge=0)
    idempotency_key: str
    tool_name: str
    tool_version: str

@runtime_checkable
class Tool(Protocol, Generic[In_, Out_]):
    name: ClassVar[str]
    version: ClassVar[str]
    input_model: ClassVar[type[In_]]
    output_model: ClassVar[type[Out_]]
    is_idempotent: ClassVar[bool]
    idempotency_key_template: ClassVar[str]

    async def __call__(self, payload: In_, *, idempotency_key: str) -> ToolEnvelope[Out_]: ...
```

`ToolRegistry.resolve(name, version_spec="*", *, agent=None)` enforces BR-14 runtime whitelists and raises `ToolNotAllowedError` (`code="tool.not_allowed"`) on unregistered or unauthorized tool calls.

---

### 19. Tool Signature Catalog (`src/pred17ator/models/tools.py`)

| Tool Name(s) | Input Model | Output Model | Key Fields |
|--------------|-------------|--------------|------------|
| `x.search` (`GrokXSearchClient` / `XSearchTool`) | `XSearchInput` | `XSearchOutput` | `query` (1..512), `mode: "keyword"\|"semantic"`, `max_results` (1..100), `hits: list[XSearchHit]`. Default backend (`PRED17_X_SEARCH_BACKEND="auto"`) uses **`GrokXSearchClient`** (`x-ai/grok-4.7` via `POST https://openrouter.ai/api/v1/responses` with server tool `openrouter:web_search` `engine="native"` + `x_search`, `reasoning={"effort":"low"}`, `max_output_tokens=2000`, `max_tool_calls=2`), parsing JSON + `url_citation` annotations into `XSearchHit`, enforcing pre-flight `check_budget()`, and recording authoritative `usage.cost` (with automatic 401/403 failover from X API v2 to Grok). |
| `openrouter.image`, `gemini.image`, `llm.image_gen` | `ImageGenInput` | `ImageGenOutput` | `prompt`, `reference_image_uris` (max 14), `aspect_ratio` (all 14 Nano Banana 3 ratios: `1:1\|16:9\|9:16\|4:5\|3:4\|4:3\|3:2\|2:3\|21:9\|5:4\|1:4\|4:1\|1:8\|8:1`), `resolution` (`512\|1K\|2K\|4K\|8K`, default `"1K"`), `background` (`auto\|opaque\|transparent`), `output_format` (`png\|jpeg\|webp`, default `"png"`), `output_quality` (`50..100`, default `92`), `style_preset`, `negative_prompt`, `seed`, `kind="image"` -> `asset: VisualAsset` |
| `openrouter.video`, `gemini.video`, `ffmpeg.video` | `VideoGenInput` \| `ImageGenInput` | `ImageGenOutput` | `kind="video"`, `resolution` (`360p\|480p\|720p\|1080p\|4K`, default `"720p"`), `aspect_ratio` (`16:9\|9:16\|1:1\|4:3\|3:4\|21:9`), `duration_s` (`3..30s`, default `4.0`), `generate_audio` (`bool`, default `True`; omitted on Omni always-on audio, forwarded on Veo 3.1), `audio_prompt`, `fps` (`24\|30\|60`, default `24` w/ optional ffmpeg resample), `camera_motion`, `negative_prompt`, `seed`, `person_generation` -> `asset: VisualAsset` |
| `publisher.x` (`XPublisher`) | `PublisherInput` | `PublisherOutputEnvelope` | `request: PublishRequest` -> `receipt: PublishReceipt` (+ `last_tweet_urls`). Native async `httpx` X API v2: `POST /2/media/upload` (single-shot images + chunked `<4 MB` `INIT`/`APPEND`/`FINALIZE`/`STATUS` `.mp4` videos) & `POST /2/tweets` chained replies; `_assign_media_to_tweets` enforces `1 video OR 1–4 images` per tweet; authenticates via OAuth 2.0 PKCE (`XTokenStore` auto-refresh) → OAuth 1.0a HMAC-SHA1 (never App-Only bearer). |
| `safety.moderate` | `SafetyModerationInput` | `SafetyModerationOutput` | `text`, `images[]`, `target_platform="x"`, `language` -> `output: SafetyOutput` |
| `clip.similarity` | `ClipSimilarityInput` | `ClipSimilarityOutput` | `candidate_uri`, `reference_uris` (1..10) -> `cosine_avg`, `cosine_per_ref`, `passed` (`>= 0.85`) |
| `memory.upsert`, `memory.query` | `MemoryUpsertInput` / `MemoryQueryInput` | `MemoryQueryOutput` | `field ∈ {draft_text, visual_references, performance_metrics, user_feedback_history, style_keywords}`, `pii_redacted: bool` |

---

### 20. Dual-Provider `LLMGateway` & `ModelCatalogService` Contracts

#### 20.1 `LLMRequest`, `LLMResponse` & `LLMGateway` (`src/pred17ator/llm/_gateway_types.py`, `gateway.py`)

```python
LLMProvider = Literal["openrouter", "gemini"]
ReasoningEffort = Literal["none", "minimal", "low", "medium", "high", "xhigh", "max"]

class LLMRequest(StrictModel):
    messages: list[dict[str, str]] = Field(min_length=1)
    model_id: ModelId
    temperature: float = Field(ge=0.0, le=2.0, default=0.2)
    max_tokens: int = Field(ge=1, le=200_000, default=4096)
    timeout_s: float = Field(ge=1.0, default=60.0)
    tags: list[str] = Field(default_factory=list)
    response_schema_name: str | None = None
    seed: int | None = None
    reasoning_effort: ReasoningEffort | None = None     # None inherits LLMGateway.thinking_level ("max")
    provider: LLMProvider | None = None                 # None inherits LLMGateway.provider ("openrouter")

class LLMResponse(StrictModel):
    content: str | dict[str, Any]
    model_used: ModelId
    tool_calls: list[dict[str, Any]] = Field(default_factory=list)
    cost: CostBreakdown
    finish_reason: Literal["stop", "length", "tool_calls", "content_filter", "error"]
    fallback_chain_used: list[ModelId] = Field(default_factory=list)
```

`LLMGateway(config=None, *, cost_tracker=None, thread_id=None, provider="openrouter", model_override=None, thinking_level="max", api_key=None)` enforces:
1. Dynamic thinking-level resolution via `resolve_effective_thinking_level()` (`"max"` → `"xhigh"` on `gemini-4-neon`/`gemini-4-hydrogen`, `"high"` on `gemini-4-carbon`/`gemini-4-argon`/`gemini-3*`, `"max"` via `extra_body.reasoning.effort` on OpenRouter models declaring `"max"`).
2. Automatic `max_tokens >= 32_768` and `timeout_s >= 240.0` floor bumping for `xhigh`/`max` (`>= 16_384` / `>= 120.0s` for `high`, capped at `65_536`), plus truncation recovery in `_call_with_structured_retry` (maps `"max_tokens"`/`"MAX_TOKENS"` → `"length"`, expands `max_tokens` up to `65_536`, steps down `reasoning_effort` one tier, allows up to 2 truncation retries, and emits a crisp `retry_notice`).
3. Server-side `strip_thinking_tags()` prior to JSON extraction and Pydantic validation (`validate_structured_output()`).
4. Pre-flight global + per-thread budget check (`CostTracker.check_budget()`) and authoritative cost recording in `cost_ledger.sqlite` (with durable `budget_settings` table for runtime `set_global_cap()` / `set_thread_cap()` / `get_thread_cap()`).

#### 20.2 `ModelCatalogService` (`src/pred17ator/llm/catalog.py`)

```python
class CatalogModelItem(_CatalogModel):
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
    supported_output_formats: list[str] = Field(default_factory=lambda: ["png", "jpeg", "webp"])
    supported_fps: list[int] = Field(default_factory=lambda: [24])
    has_native_audio: bool = False
    supports_audio_toggle: bool = False
    supports_seed: bool = False
    supports_negative_prompt: bool = False
    recommended: bool = False

class ProviderModelCatalog(_CatalogModel):
    provider: LLMProvider
    fetched_at: str
    from_cache: bool = False
    live: bool = False
    defaults: CatalogDefaults                           # reasoning, image, video, thinking_level="max"
    thinking_levels: list[str]                          # ["minimal","low","medium","high","xhigh","max"]
    reasoning: list[CatalogModelItem]
    image: list[CatalogModelItem]
    video: list[CatalogModelItem]
```

---

### 20b. Hybrid X Studio FastAPI REST, Media & WebSocket API (`src/pred17ator/web/`)

All REST routes are mounted under `/api` (`src/pred17ator/web/routes.py`) with strict `APIModel` (`extra="forbid"`) payloads (`src/pred17ator/web/schemas.py`):

| Method & Path | Request Schema / Query | Response Schema | Status / Error Codes |
|---------------|------------------------|-----------------|----------------------|
| `GET /api/health` | — | `HealthResponse` (`python`, `default_provider`, `default_thinking_level`, `models`, `providers`, `*_configured`, `x_configured` [real OAuth 2.0 or 4-key OAuth 1.0a readiness], `x_search_backend`, `grok_x_search_model`) | `200` |
| `GET /api/x/status` | — | `XConnectionStatusResponse` (`connected`, `auth_mode`, `username`, `name`, `user_id`, `oauth2_client_configured`, `oauth1_configured`, `callback_url`, `missing_env_vars[]`) | `200` |
| `POST /api/x/verify` | — | `XVerifyResponse` (`ok`, `auth_mode`, `username`, `name`, `user_id`, `error` — live check via `GET https://api.x.com/2/users/me`) | `200` |
| `GET /api/x/oauth/start` | — | `XOAuthStartResponse` (`authorize_url`, `state` — generates PKCE S256 verifier/challenge & CSRF state) | `200`, `400` |
| `GET /api/x/oauth/callback` | `?code=...&state=...` (or `?error=...&error_description=...`) | `302 Found` redirect to `/?x_connected=1` (after exchanging PKCE code, fetching `/2/users/me`, and persisting tokens in `XTokenStore`) or `/?x_error=<reason>` | `302` |
| `POST /api/x/disconnect` | — | `XOAuthDisconnectResponse` (`disconnected: bool` — clears stored OAuth 2.0 tokens in `XTokenStore`) | `200` |
| `GET /api/providers/models` | `?provider=openrouter\|gemini&refresh=false` | `ProviderModelsResponse` (live/cached/curated reasoning, image, video lists + capability metadata + defaults) | `200`, `422` |
| `GET /api/budget` | — | `BudgetResponse` (`global_spend_usd`, `global_cap_usd`, `by_modality`, `by_model`, `calls[]`) | `200` |
| `PATCH /api/budget/cap` | `BudgetCapUpdateRequest` (`global_cap_usd: float`, `gt=0.0, le=500.0`) | `BudgetResponse` (updates & durably persists global cap in `cost_ledger.sqlite` `budget_settings`) | `200`, `422` |
| `GET /api/campaigns` | — | `CampaignListResponse` (`campaigns[]`, `global_spend_usd`, `global_cap_usd`) | `200` |
| `POST /api/campaigns` | `CreateCampaignRequest` (`demand`, `mode`, `pause_for_topic`, `generate_images`, `generate_video`, `image_count`, `image_resolution`, `image_aspect_ratio`, `image_background`, `image_output_format`, `image_output_quality`, `image_style_preset`, `image_negative_prompt`, `image_seed`, `budget_cap_usd`, `provider`, `reasoning_model`, `image_model`, `video_model`, `thinking_level="max"`, `video_resolution="720p"`, `video_aspect_ratio="16:9"`, `video_duration_s=4`, `video_generate_audio=True`, `video_audio_prompt`, `video_fps=24`, `video_camera_motion`, `video_negative_prompt`, `video_seed`) | `CreateCampaignResponse` (`thread_id`, `status`) | `201`, `402`, `422` |
| `GET /api/campaigns/{thread_id}` | — | `CampaignDetail` (complete workspace snapshot incl. `last_completed_node`, `resumable`, `x_search_degraded`, `activity_log`, `live_thinking`, full `CampaignConfig`, `MediaAssetItem` render specs) | `200`, `404` |
| `POST /api/campaigns/{thread_id}/resume` | `ResumeCampaignRequest` (`budget_cap_usd?`, `global_cap_usd?`, `provider?`, `reasoning_model?`, `image_model?`, `video_model?`, `thinking_level?`, optional `image_*` / `video_*` overrides; `{}` keeps saved config) | `CampaignDetail` (persists any cap override, resumes saved LangGraph checkpoint from exact `state.next`, restores waiting interrupt with `$0` cost, or restarts cleanly if pre-node-1) | `200`, `402`, `404`, `409`, `422` |
| `POST /api/campaigns/{thread_id}/select-topic` | `SelectTopicRequest` (`index`, `custom_title?`, `custom_angle?`) | `CampaignDetail` | `200`, `404`, `409`, `422` |
| `PATCH /api/campaigns/{thread_id}/thread` | `PatchThreadRequest` (`posts[]`, `attachments?`) | `CampaignDetail` | `200`, `404`, `422` |
| `POST /api/campaigns/{thread_id}/polish` | `PolishRequest` (`instruction`, `tweet_index?`, `provider?`, `reasoning_model?`, `thinking_level?`) | `CampaignDetail` | `200`, `402`, `404`, `422` |
| `POST /api/campaigns/{thread_id}/media/regenerate` | `RegenerateMediaRequest` (alias `MediaRegenerateRequest`: `asset_id?`, `kind`, `prompt`, `aspect_ratio`, `style?`, `attached_tweet_index?`, `provider?`, `model?`, `image_model?`, `video_model?`, `thinking_level?`, `resolution?`, `duration_s?`, plus short-form & prefixed `image_*`/`video_*` params: `background`, `output_format`, `output_quality`, `style_preset`, `negative_prompt`, `seed`, `generate_audio`, `audio_prompt`, `fps`, `camera_motion`, `person_generation`) | `RegenerateMediaResponse` (`asset`, `media[]`, `cost`) | `200`, `402`, `404`, `502` |
| `POST /api/campaigns/{thread_id}/review` | `ReviewRequest` (`decision: approve\|revise\|reject`, `feedback?`, `edited_posts?`) | `CampaignDetail` (supports `awaiting_review`, plus on-demand safety verification & `approve`/`reject` on `capped`/`interrupted`/`failed` drafts with existing tweets) | `200`, `402`, `403`, `404`, `409` |
| `GET /api/campaigns/{thread_id}/approve` & `/reject` | `?key=...&token=...` (HMAC-SHA256) | `HmacDecisionResponse` | `200`, `403`, `404`, `409` |
| `POST /api/campaigns/{thread_id}/publish` | `PublishCampaignRequest` (`dry_run: bool = True`) | `CampaignDetail` | `200`, `400`, `404`, `409`, `502` |
| `DELETE /api/campaigns/{thread_id}` | — | `DeleteCampaignResponse` (`deleted=True`, `thread_id`) | `200`, `404` |
| `GET /api/media/{kind}/{filename}` | `Range: bytes=start-end` (optional) | Binary stream (`200` / `206 Partial Content` / `416`) with `X-Content-Type-Options: nosniff` + `CSP: sandbox` (SVG) | `200`, `206`, `400`, `404`, `416` |
| `WS /api/campaigns/{thread_id}/stream` | WebSocket | JSON `StreamFrame` (`PipelineEventItem \| ActivityStreamEvent`): immediate `snapshot` on connect, lifecycle (`node_start \| node_end \| state_update \| cost_tick \| interrupt \| done \| error`), and live activity (`thinking_delta \| token_delta \| llm_start \| llm_done \| retry_notice \| tool_call \| tool_progress \| tool_result \| activity`) | Close `4404` if not found |

#### 20b.1 Universal Checkpoint Resume & Campaign State Extensions (`web/schemas.py`, `web/manager.py`)

```python
CampaignStatus = Literal[
    "running", "awaiting_topic", "awaiting_review", "approved",
    "published", "interrupted", "failed", "capped",
]
RESUMABLE_STATUSES: frozenset[str] = frozenset({"interrupted", "failed", "capped"})

class ResumeCampaignRequest(APIModel):
    budget_cap_usd: float | None = Field(default=None, gt=0.0, le=500.0)
    global_cap_usd: float | None = Field(default=None, gt=0.0, le=500.0)
    provider: ProviderName | None = None
    reasoning_model: str | None = Field(default=None, max_length=200)
    image_model: str | None = Field(default=None, max_length=200)
    video_model: str | None = Field(default=None, max_length=200)
    thinking_level: ThinkingLevel | None = None
    # Plus optional image_* and video_* parameter overrides

class BudgetCapUpdateRequest(APIModel):
    global_cap_usd: float = Field(gt=0.0, le=500.0)
```

- **Startup Recovery:** On `CampaignManager.startup()`, any row persisted as `status == "running"` without an active task is recovered as `status = "interrupted"` (`error = "Interrupted by server restart — ready to resume from last checkpoint"`), backfilling `last_completed_node` from `pipeline_events` if absent and setting `resumable = status in RESUMABLE_STATUSES`.
- **New Workspace Fields (`CampaignSummary` & `CampaignDetail`):**
  - `last_completed_node: str | None = None` — most recent completed non-supervisor node (`scout`, `topic`, `researcher`, `writer`, etc.).
  - `resumable: bool` — strictly synchronized with `status in RESUMABLE_STATUSES`.
  - `x_search_degraded: bool = False` — set `True` when `XSearchTool` trips its 401/403 auth circuit breaker.
  - `activity_log: list[ActivityLogItem]` *(on `CampaignDetail`, capped at 150 items, persisted in SQLite)* — durable record of tool calls, LLM invocations, retries, and agent activity.
  - `live_thinking: str = ""` *(on `CampaignDetail`, capped at 24,000 chars, cleared on next node start)* — current active node's streamed reasoning text.
- **Resume Execution Semantics (`POST /api/campaigns/{thread_id}/resume`):**
  - **Case A (Waiting Interrupt):** If `graph.aget_state(config)` shows a pending `topic_checkpoint` or `human_checkpoint` interrupt, restores `awaiting_topic` / `awaiting_review` with `$0.00` token spend.
  - **Case B (Mid-Pipeline Checkpoint):** If `state.next` has pending nodes (e.g., `('writer',)` after `researcher`), applies optional config overrides via `aupdate_state` and resumes with `graph.astream(None, config)` — skipping already completed nodes.
  - **Case C (Pre-Node-1 Failure):** Restarts cleanly from saved `demand` and `config`.
  - Returns `200` gracefully for `awaiting_topic`/`awaiting_review`, `409` for `running`/`approved`/`published`, `402` if still over budget cap, and `404` if missing.
- **Human Review & On-Demand Safety Verification (`POST /api/campaigns/{thread_id}/review`):**
  - `decision="revise"` applies exclusively to `awaiting_review` campaigns (resumes the LangGraph `human_review` interrupt into `editor`).
  - `decision="approve"` and `decision="reject"` support `awaiting_review`, `approved`, and resumable paused states (`capped`, `interrupted`, `failed`) whenever generated `x_thread.posts` exist (`409` if no posts exist or status is not reviewable).
  - On `approve`, if `campaign.safety` is `None` (or previously failed and `edited_posts` changed the thread), `CampaignManager` runs fail-closed on-demand safety verification via `SafetyAgent` (`thinking_level="low"`, granting up to a `$0.15` per-thread allowance when under the global studio cap; supports injectable `safety_evaluator` for offline tests), persists `SafetyDetail`, and raises `402` on global budget cap or `409` if blocked/unparseable. Passing verification marks `human_approved=True` and `status="approved"` (resuming the HMAC-signed `human_review` interrupt when `awaiting_review`), satisfying both publish gates (`POST /api/campaigns/{thread_id}/publish`).
- **Strict Msgpack Compatibility (`graph/checkpointer.py`):** Both `SqliteSaver` and `AsyncSqliteSaver` use `build_checkpoint_serializer()` (`JsonPlusSerializer(allowed_msgpack_modules=get_allowed_msgpack_modules())`) allowlisting all **53** public `pred17ator.models.*` Pydantic/Enum classes for zero-warning deserialization under `LANGGRAPH_STRICT_MSGPACK=true`.

#### 20b.2 Live Activity Bus & WebSocket Streaming Frames (`models/activity.py`, `web/schemas.py`)

```python
ActivityKind = Literal[
    "thinking_delta", "token_delta", "llm_start", "llm_done",
    "retry_notice", "tool_call", "tool_progress", "tool_result", "activity",
]

class ActivityEvent(BaseModel):  # frozen, extra="forbid" (pred17ator.models.activity)
    kind: ActivityKind
    node: str | None = None
    title: str
    detail: str = ""
    delta: str = ""
    meta: dict[str, Any] = Field(default_factory=dict)
    timestamp: str  # UTC ISO-8601

class ActivityLogItem(APIModel):
    kind: ActivityKind
    node: str | None = None
    title: str
    detail: str = ""
    meta: dict[str, object] = Field(default_factory=dict)
    timestamp: str

class ActivityStreamEvent(APIModel):
    type: ActivityKind
    node: str | None = None
    title: str = ""
    detail: str = ""
    delta: str = ""
    message: str = ""
    meta: dict[str, object] = Field(default_factory=dict)
    data: dict[str, object] = Field(default_factory=dict)
    timestamp: str
```

- **Context Propagation (`pred17ator.models.activity`):** `activity_scope(callback, *, node=None)` and `activity_node(node)` propagate an async-safe `ContextVar` listener across `LLMGateway`, `XSearchTool`, image/video adapters, and all 10 automated agents without introducing upward import dependencies (`import-linter` 2/2 kept). When an active listener is present, `LLMGateway` enables `stream=True` with `stream_options={"include_usage": True}`, emitting throttled `thinking_delta` and `token_delta` frames while preserving exact billing via final-chunk `usage.cost` / `_hidden_params["response_cost"]`.
- **WebSocket Initial `snapshot` Frame:** On connection to `WS /api/campaigns/{thread_id}/stream`, the server immediately transmits `{"type": "snapshot", "data": {"status", "active_node", "last_completed_node", "resumable", "x_search_degraded", "live_thinking", "activity_log", "cost", "cost_usd"}}` so browsers catch up instantaneously without HTTP polling.

#### 20b.3 X OAuth 2.0 PKCE, OAuth 1.0a, `XTokenStore` & Native Async X API v2 Publishing (`tools/publishing/{x_oauth,x}.py`, `web/schemas.py`)

```python
XAuthMode = Literal["oauth2", "oauth1", "none"]

class XConnectionStatusResponse(APIModel):
    connected: bool
    auth_mode: XAuthMode
    username: str | None = None
    name: str | None = None
    user_id: str | None = None
    oauth2_client_configured: bool = False
    oauth1_configured: bool = False
    callback_url: str = ""
    missing_env_vars: list[str] = Field(default_factory=list)

class XVerifyResponse(APIModel):
    ok: bool
    auth_mode: XAuthMode
    username: str | None = None
    name: str | None = None
    user_id: str | None = None
    error: str | None = None

class XOAuthStartResponse(APIModel):
    authorize_url: str
    state: str

class XOAuthDisconnectResponse(APIModel):
    disconnected: bool
```

- **`XTokenStore` (`tools/publishing/x_oauth.py`):** Lazy-creating SQLite store (`x_tokens.sqlite`, enforced `0o600` file mode on creation, table `x_oauth2_tokens` constrained to `id = 1`) storing `XOAuth2TokenRecord` (`access_token`, `refresh_token`, `expires_at`, `scope`, `user_id`, `username`, `name`, `updated_at`) with redacted `__repr__` so secret material is never printed in logs or tracebacks.
- **Credential Resolution Priority (`resolve_x_write_auth`):**
  1. Valid or auto-refreshable **OAuth 2.0 User-Context** token from `XTokenStore` or `PRED17_X_OAUTH2_ACCESS_TOKEN` (PKCE S256 scopes `tweet.read tweet.write users.read media.write offline.access`; refreshes automatically when within `120s` of expiry using `refresh_token` + `PRED17_X_OAUTH2_CLIENT_ID` and optional `PRED17_X_OAUTH2_CLIENT_SECRET`).
  2. **OAuth 1.0a 4-key User Context** (`PRED17_X_API_KEY`, `PRED17_X_API_SECRET`, `PRED17_X_ACCESS_TOKEN`, `PRED17_X_ACCESS_TOKEN_SECRET`, with unprefixed `X_*` fallbacks) signed via RFC 5849 HMAC-SHA1 `build_oauth1_header()` (excluding JSON and `multipart/form-data` bodies per RFC 5849 §3.4.1.3.1).
  3. **NEVER** falls back to App-Only `PRED17_X_BEARER_TOKEN` for live writes; missing write credentials raise `CredentialsMissingError` (`HTTP 400`, `code="credentials_missing"`).
- **Native Async X API v2 Publishing (`tools/publishing/x.py::XPublisher`):**
  - **Images (`image/png`, `image/jpeg`, `image/webp`, `image/gif`):** Single-shot `POST https://api.x.com/2/media/upload` (`multipart/form-data`, `media_category="tweet_image"`).
  - **Videos (`video/mp4`):** 4-phase chunked upload against `https://api.x.com/2/media/upload` — `INIT` (`media_category="tweet_video"`), `APPEND` (`2 MiB` segments strictly `< 4 MB`), `FINALIZE`, and `STATUS` polling until `processing_info.state == "succeeded"` (bounded by `180s` timeout).
  - **Smart Media/Tweet Separation (`_assign_media_to_tweets`):** Strictly enforces X's rule that each tweet attaches **either** `1` video **or** `1–4` images (never both), reassigning conflicting images to subsequent non-video tweets or dropping gracefully on single-tweet conflicts (skipping unsupported `image/svg+xml`).
  - **Thread Chaining & Telemetry:** Posts sequentially via `POST https://api.x.com/2/tweets` (`reply.in_reply_to_tweet_id` chaining + `media.media_ids`), emits live `activity_scope` progress events (`tool_call`/`tool_progress`/`tool_result`), maps HTTP `401`/`402`/`403`/`429` into actionable user errors, and records every published tweet URL into `XPublisher.last_tweet_urls` and `PublishReceiptItem.tweet_urls`.

**HTTP Exception Mapping (`web/routes.py::_raise_http`):**
- `CampaignNotFoundError` → `404` · `CampaignConflictError` → `409` · `CampaignValidationError` → `422` · `HmacVerificationError` → `403` · **`CampaignBudgetError` → `402 Payment Required`** · `MediaGenerationError` → `502` · `PublishExecutionError` → `400` (`credentials_missing`) or `502` · `XOAuthConfigurationError` → `400`.

---

### 21. Idempotency Keys & Side-Effect Boundary

```python
def make_idempotency_key(thread_id: str, stage: str, iteration: int) -> str:
    return f"{thread_id}:{stage}:{iteration}"
```

Persisted in `tools/idempotency.py` so checkpoint replay after crash or retry never issues duplicate X posts, duplicate media generation charges, or duplicate notifications.

---

### 22. `ErrorEnvelope`, `ERROR_CODES` & Exception Hierarchy (`src/pred17ator/models/errors.py`)

```python
class ErrorEnvelope(StrictModel):
    code: str
    message: str
    severity: Severity
    retryable: bool
    cause: ErrorEnvelope | None = None
    context: dict[str, Any] = Field(default_factory=dict)
    occurred_at: UTCDatetime

ERROR_CODES: frozenset[str] = frozenset({
    "tool.not_allowed",
    "tool.publisher.x.rate_limited",
    "tool.publisher.x.credentials_missing",
    "tool.publisher.auth_failed",
    "llm.timeout", "llm.context_too_long", "llm.rate_limited",
    "llm.fallback_exhausted", "llm.validation_failed", "llm.auth_failed",
    "llm.bad_request", "llm.provider_error",
    "safety.prompt_injection", "safety.pii_leak", "safety.toxicity", "safety.x_policy",
    "budget.exceeded", "cycle.exhausted",
    "human_gate.bypass", "human_gate.timeout", "human_gate.checkpoint_replay",
    "contract.version_mismatch", "contract.field_missing", "contract.validation_failed",
    "graph.phase_not_implemented",
})
```

**Exception Hierarchy (`Pred17atorError` root carrying `.envelope`):**
- `ContractViolation` → `HumanGateBypassError`
- `ToolError` → `ToolNotAllowedError`, `CredentialsMissingError`, `LLMError` → `RateLimitError`
- `SafetyBlockError` → `InjectionBlockedError` (carries `.verdict: InjectionVerdict`)
- `InjectionGuardUnhealthyError`, `CycleExhaustedError`, `BudgetExceededError`, `CheckpointReplayError`, `PhaseNotImplementedError`

---

### 23. Contract Verification & CI Gates

All contracts are verified offline in CI (`uv run pytest`) across:
- `tests/unit/models/test_*.py` (15 suites covering every model, validator, `StrictModel`, and `ERROR_CODES`).
- `tests/unit/graph/test_state.py`, `test_cycle_bounds.py`, `test_builder.py` (38-field `GraphState`, BR-02 single-writer enforcement, reducer invariants, 13-value `NextNode`).
- `tests/unit/web/test_web_api.py` & `tests/unit/web/test_x_oauth_routes.py` (all REST, `/api/x/*` OAuth PKCE & verify/disconnect, HMAC, Range media, WebSocket, and `GET /api/providers/models` schemas).
- `tests/unit/tools/test_openrouter_media.py`, `test_x_oauth.py`, `test_x_publisher.py` & `tests/unit/llm/test_gateway*.py` (Dual-Provider adapters, native async X API v2 image/chunked-video publishing & OAuth 2.0/1.0a signing, Thinking Level clamping, `<thinking>` stripping, `$5.00` cap).

---

### 24. Compatibility & Schema Evolution Policy

| Change Type | Allowed in MINOR? | Requirement |
|-------------|:-----------------:|-------------|
| Add optional field with default | Yes | Update unit tests + `models/__init__.py` |
| Widen `Literal` (additive value) | Yes | Verify downstream exhaustive handling |
| Remove/rename required field or narrow `Literal` | **No (MAJOR)** | ADR in `docs/10_architecture_decision_records.md` + migration plan |
| Modify `config/critic-rubric-v1.0.yaml` weights | **No (ADR)** | ADR + `tests/eval/test_critic_calibration.py` Spearman `ρ >= 0.70` |

---

### 25. Traceability Matrix

| Capability | Contract Section | Authoritative Code File |
|------------|------------------|-------------------------|
| 38-field `GraphState` + BR-02 | §5, §6 | `src/pred17ator/graph/state.py` |
| X-only `WriterOutput` (`<= 280` chars) | §9 | `src/pred17ator/models/writer.py` |
| 7-dim frozen `CriticOutput` (`>= 85.0`) | §10 | `src/pred17ator/models/critic.py` |
| Fail-closed X `SafetyOutput` (`x_policy`) | §11 | `src/pred17ator/models/safety.py` |
| 13-value `RoutingDecision` (`$5.00` cap) | §12 | `src/pred17ator/models/routing.py` |
| Dual-Provider `VisualAsset` (Nano Banana 3 / Omni 1.2 Flash) | §14, §19 | `src/pred17ator/models/visual.py`, `models/tools.py` |
| Dry-Run + Live Async X API v2 `PublishReceipt`, `XTokenStore` & `/api/x/*` OAuth 2.0 PKCE / 1.0a | §15, §19, §20b.3 | `src/pred17ator/models/publisher.py`, `tools/publishing/{x,x_oauth}.py`, `web/routes.py` |
| `TopicSelectionDecision` & HMAC `HumanCheckpointDecision` | §17 | `src/pred17ator/models/user.py` |
| Dual-Provider `LLMRequest` (`max` thinking) & `ModelCatalogService` | §20 | `src/pred17ator/llm/_gateway_types.py`, `llm/catalog.py` |
| Hybrid X Studio REST / Resume / Range / WebSocket API & Activity Bus | §20b | `src/pred17ator/web/{routes,schemas,manager}.py`, `models/activity.py` |

---

### Appendix A — Public Re-Exports (`src/pred17ator/models/__init__.py`)

`pred17ator.models` re-exports all public domain models, enums (`CampaignStatus`, `PlatformEnum`, `PostMode`, `SafetyActionEnum`), type aliases (`ContentId`, `ThreadId`, `IterationKey`, `Platform`, `Severity`, `SafetyAction`, `NextNode`, `ModelId`, `LangCode`, `QualityBand`), tool contracts (`Tool`, `ToolEnvelope`, `ToolSpec`, `ImageGenInput`, `ImageGenOutput`, `XSearchInput`, `XSearchOutput`, `ClipSimilarityInput`, `ClipSimilarityOutput`, `PublisherInput`, `PublisherOutputEnvelope`, `SafetyModerationInput`, `SafetyModerationOutput`, `MemoryUpsertInput`, `MemoryQueryInput`, `MemoryQueryOutput`, `make_idempotency_key`), guardrail verdicts, memory models, `ERROR_CODES`, and all `Pred17atorError` subclasses. `GraphState` and `EphemeralState` are imported from `pred17ator.graph.state`; `ToolRegistry` is imported from `pred17ator.tools.registry` (preserving `import-linter` layering).

### Appendix B — On-Demand JSON Schema Introspection

Pydantic v2 exposes JSON Schema directly on every `StrictModel` and FastAPI exposes the complete OpenAPI 3.1 schema at `/openapi.json`:

```bash
# Inspect JSON Schema for any domain model
uv run python -c "import json; from pred17ator.models import WriterOutput; print(json.dumps(WriterOutput.model_json_schema(), indent=2))"

# Inspect live OpenAPI schema for Hybrid X Studio REST API
curl -s http://127.0.0.1:8000/openapi.json | head -n 40
```

*(Memory export validation uses the committed schema at `schemas/memory_export.schema.json` loaded by `src/pred17ator/memory/backup.py`.)*

### Appendix C — Glossary Delta

- **`StrictModel`:** Frozen, `extra="forbid"`, `strict=False` Pydantic v2 base (`models/base.py:107`).
- **`APIModel`:** FastAPI `extra="forbid"` base (`web/schemas.py`).
- **`NextNode`:** 13-value `Literal` including `"topic_checkpoint"`.
- **`ProviderModelCatalog`:** Live/cached/curated reasoning, image, and video catalog returned by `ModelCatalogService` and `GET /api/providers/models`.

<!-- End of Document #7 — Interface & Contract Specifications v2.4 -->

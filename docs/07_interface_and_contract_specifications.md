<!-- Doc version: 1.2 · Last updated: 2026-05-06 · Status: Implementation-ready (Phase 1) · Owner: Lead Engineer / Architect · Source of truth: PRD v1.4 + HLD v1.2 + Pipeline Spec v1.1 + Feature Spec v1.1 + UI Spec v1.1 + Standards v1.2 -->
<!-- v1.2 changelog: LangGraph baseline upgraded from 0.6+ to **1.1+** (1.0 GA 2025-10-17 with a no-breaking-changes-until-2.0 commitment; latest stable 1.1.10 on 2026-04-27); see ADR-0029. -->
# Interface & Contract Specifications — pred17ator

> **Scope.** Document **#7** of the project inventory. This is the *binding contract layer* between every component of pred17ator: agents, tools, the LangGraph state, LLM gateway, persistence, UI, and external services. Every Pydantic model, reducer, tool signature, error code, and idempotency rule defined here is **normative** — code that violates these contracts MUST fail CI.
>
> **Fidelity rule.** All schemas are strictly grounded in the PRD v1.3 verbatim snippets (`GraphState`, `WriterOutput`, `SafetyOutput`, `RoutingDecision`). Where the PRD says "similar strict models exist for every node output", this document *defines* those models concretely while preserving every PRD-mandated field. On conflict: **PRD > HLD > Pipeline Spec > Feature Spec > this document**.
>
> **Audience.** Agent implementers, tool authors, prompt engineers consuming structured outputs, QA writing contract tests, and future AI coding agents that must round-trip every payload without information loss.
>
> **Tooling baseline.** Python 3.13 · Pydantic v2.10+ (2026 stable) · LangGraph 1.1+ (`langgraph>=1.1,<2.0`; the 2026 stable line) · LangChain Core 0.3+ · `mypy --strict` · `ruff` (see Doc #6).

---

### 1. Document Map & Reading Order

| § | Section | Question Answered |
|---|---------|-------------------|
| 2  | Conventions, Versioning & Compatibility | "How do contracts evolve safely?" |
| 3  | Pydantic v2 Base Configuration (`StrictModel`) | "What is the universal model contract?" |
| 4  | Core Type Aliases, Literals, Enums | "What are the shared primitive types?" |
| 5  | `GraphState` — Authoritative Schema | "What is the canonical state contract?" |
| 6  | State Reducers — Formal Semantics | "How do concurrent writes merge?" |
| 7  | Shared Domain Models | "Reusable building blocks (TopicProposal, UserFeedback, …)" |
| 8  | Agent I/O Contracts — Master Matrix | "What does each agent read & write?" |
| 9  | `WriterOutput` (verbatim) | "Writer contract" |
| 10 | `CriticOutput` & Quality Rubric | "Critic contract" |
| 11 | `SafetyOutput` (verbatim) | "Safety contract" |
| 12 | `RoutingDecision` (verbatim) & Supervisor I/O | "Supervisor contract" |
| 13 | `TopicProposal`, `ResearchBrief`, `ScoutOutput` | "Discovery & research contracts" |
| 14 | `VisualOutput` & Visual Asset Contract | "Visual Artist contract" |
| 15 | `PublisherOutput` & `PublishReceipt` | "Publishing contract" |
| 16 | `AnalyticsReport` & Performance Analyst | "Analytics contract" |
| 17 | `UserFeedback`, `HumanCheckpointDecision` | "Human-in-the-loop contract" |
| 18 | Tool Protocol — Universal Interface | "How tools are typed & invoked" |
| 19 | Tool Signature Catalog | "Concrete tool signatures" |
| 20 | LLM Gateway Contract & Fallback Chain | "How LLM calls are typed" |
| 21 | Idempotency Keys & Side-Effect Boundary | "How replays stay safe" |
| 22 | Error Format & Exception Hierarchy | "How failures are represented" |
| 23 | Validation Pipeline & CI Contract Tests | "How contracts are enforced" |
| 24 | Compatibility & Migration Policy | "How we evolve without breakage" |
| 25 | Traceability Matrix (PRD ↔ Schema ↔ Test) | "Where is each requirement bound?" |
| A  | Appendix A — Full schema dump (single import block) | — |
| B  | Appendix B — JSON Schema export commands | — |
| C  | Appendix C — Glossary delta | — |

---

### 2. Conventions, Versioning & Compatibility

#### 2.1 Normative keywords
"MUST", "MUST NOT", "SHOULD", "MAY" follow **RFC 2119**.

#### 2.2 Schema home & module map
All contracts live under `src/pred17ator/models/` (Doc #6 §5). Module boundaries:

| Module | Responsibility | Imports allowed |
|--------|----------------|------------------|
| `models/base.py` | `StrictModel`, shared mixins, type aliases, `Citation`, `CostBreakdown`, `TraceMetadata` | stdlib, pydantic |
| `models/state.py` | `GraphState` `TypedDict` + reducers | base, langgraph, langchain_core |
| `models/writer.py`, `models/critic.py`, … | One file per agent output | base + cross-model imports allowed only for nested fields |
| `models/tools.py` | Tool I/O envelopes, idempotency key model | base |
| `models/errors.py` | Exception hierarchy + `ErrorEnvelope` | base |
| `models/__init__.py` | Re-exports public names | all of the above |

#### 2.3 Versioning rules
- **Schema SemVer** is independent of code SemVer. Each agent output model carries a `schema_version: Literal["1.0"]` field (see §3).
- **Backwards compatibility tiers**:
  - **MAJOR** (breaking) — adding required field, removing/renaming field, narrowing a `Literal`. Requires ADR + dual-write window.
  - **MINOR** — adding optional field with safe default, widening `Literal` (additive value).
  - **PATCH** — docstring/example/JSON-Schema cosmetic only.
- **Frozen anchors** (NEVER change without PRD revision): `WriterOutput`, `SafetyOutput`, `RoutingDecision`, `GraphState` field names, `iteration_count` keys.
- **Deprecation**: mark with `Field(deprecated=True)` + `# DEPRECATED v{N+1}` comment; remove only after one MINOR cycle.

#### 2.4 Cross-document anchors
- PRD §Data Models & Schemas (lines 173–256) — verbatim source.
- HLD §6 GraphState/Pydantic Contracts — architectural rationale.
- Pipeline Spec §5 GraphState Lifecycle, §6 Reducers, §11 Tool I/O.
- Feature Spec F-01 … F-17 — behavioral requirements per field.
- Standards Doc #6 §10 (`StrictModel`), §17 (Tool Protocol).

---

### 3. Pydantic v2 Base Configuration (`StrictModel`)

All non-`TypedDict` contracts MUST inherit from `StrictModel`. This guarantees uniform strictness, JSON-Schema export, and trace-friendly error messages.

```python
# src/pred17ator/models/base.py
from __future__ import annotations

from datetime import UTC, datetime
from typing import Annotated, Any, Literal
from uuid import UUID, uuid4

from pydantic import BaseModel, ConfigDict, Field, AfterValidator, field_validator

def _ensure_utc(v: datetime) -> datetime:
    if v.tzinfo is None or v.utcoffset() is None:
        raise ValueError("MUST be timezone-aware (UTC)")
    return v.astimezone(UTC)

UTCDatetime = Annotated[
    datetime,
    Field(description="Timezone-aware UTC datetime (RFC 3339)"),
    AfterValidator(_ensure_utc),
]


class StrictModel(BaseModel):
    """Project-wide Pydantic v2 base.

    Invariants:
      * `extra="forbid"` — unknown fields raise `ValidationError`.
      * `frozen=True` — instances are immutable; updates use `.model_copy(update=...)`.
      * `strict=True` — no implicit type coercion (e.g., "1" is NOT a valid int).
      * `populate_by_name=True` — alias-aware deserialisation for external payloads.
      * `validate_assignment=True` — defensive (relevant for `model_copy`).
      * `json_schema_extra` advertises canonical examples for trace UIs.
    """

    model_config = ConfigDict(
        extra="forbid",
        frozen=True,
        strict=True,
        populate_by_name=True,
        validate_assignment=True,
        ser_json_timedelta="iso8601",
        ser_json_bytes="base64",
        str_strip_whitespace=True,
        validate_default=True,
    )


class VersionedModel(StrictModel):
    """Mixin for any agent output that crosses the LangGraph boundary.

    `schema_version` enables forward/backward replay (Pipeline Spec §7)."""

    schema_version: Literal["1.0"] = "1.0"
    created_at: UTCDatetime = Field(default_factory=lambda: datetime.now(UTC))
    correlation_id: UUID = Field(
        default_factory=uuid4,
        description="UUID4 for log correlation; equals the LangGraph run_id when emitted by an agent node.",
    )

    @field_validator("created_at")
    @classmethod
    def _must_be_utc(cls, v: datetime) -> datetime:
        if v.tzinfo is None or v.utcoffset() is None:
            raise ValueError("created_at MUST be timezone-aware (UTC)")
        return v.astimezone(UTC)
```

#### 3.1 Why `frozen=True`?
- Eliminates an entire class of "spooky action at a distance" bugs in LangGraph reducers (§6).
- Enables safe sharing across `asyncio` tasks during fan-out (Visual Artist parallel image gen, F-08).
- Makes structural equality cheap → idempotency-key dedup is stable (§21).

#### 3.2 Counter-argument considered
*Frozen models force `.model_copy(update=...)` everywhere — verbose.*
Mitigation: provide tiny helper `evolve(model, **kwargs)` in `models/base.py`; the cost is negligible and the safety win is critical for a multi-agent state graph.

---

### 4. Core Type Aliases, Literals, Enums

```python
# src/pred17ator/models/base.py (continued)
from typing import TypeAlias

# Identifiers ----------------------------------------------------------------
ContentId:     TypeAlias = str          # ULID; primary key in vector DB (PRD §Memory Layer)
ThreadId:      TypeAlias = str          # LangGraph thread / conversation id
IterationKey:  TypeAlias = Literal[
    "editor_critic", "researcher", "human_editor", "safety"
]  # PRD §Cycle Bounds — frozen anchor

# Domain enums ---------------------------------------------------------------
Platform:      TypeAlias = Literal["medium", "wechat", "x"]
Severity:      TypeAlias = Literal["low", "medium", "high"]
SafetyAction:  TypeAlias = Literal["approve", "revise", "block"]
NextNode:      TypeAlias = Literal[
    "scout", "topic",                                       # Phase 1+ early stages (PRD v1.4)
    "researcher", "writer", "visual", "editor", "critic",
    "safety", "publisher", "analyst", "human", "end",
]  # PRD v1.4 §Supervisor Design — frozen anchor

# Routing & cost -------------------------------------------------------------
ModelId:       TypeAlias = str          # OpenRouter slug, e.g. "anthropic/claude-opus-4-7"
LangCode:      TypeAlias = Literal["en", "zh-CN", "zh-TW"]

# Quality bands (UI hint only; do NOT gate routing on this — use raw scores) -
QualityBand:   TypeAlias = Literal["red", "amber", "green"]
```

> **Frozen-anchor rule.** Any change to `IterationKey` or `NextNode` requires a coordinated PRD update + Supervisor rule-engine bump (Doc #6 §16, ADR mandatory).

---

### 5. `GraphState` — Authoritative Schema

`GraphState` is a `TypedDict` (LangGraph requirement) — not a `BaseModel` — because reducers operate on raw dicts. It is reproduced verbatim from PRD lines 207–236 with one normative addition: **annotated reducers documented in §6**.

> **Anchor amendment (audit F-25/F-26).** Two channels were added to the frozen anchor in lockstep with `graph/state.py` and the CT-graphstate parity test: `last_best_draft` (EC-04d score-oscillation snapshot, Supervisor-written) and `phase3_enabled` (Phase-3 gate read by routing rule P3, which was previously read but undeclared — the gate could never be enabled). The anchor is now **16 fields**.

```python
# src/pred17ator/models/state.py
from __future__ import annotations

from operator import add
from typing import Annotated, TypedDict

from langchain_core.messages import BaseMessage
from langgraph.graph.message import add_messages

from pred17ator.models.critic   import CriticOutput
from pred17ator.models.research import ResearchBrief
from pred17ator.models.routing  import RoutingDecision
from pred17ator.models.safety   import SafetyOutput
from pred17ator.models.scout    import TopicProposal
from pred17ator.models.user     import UserFeedback
from pred17ator.models.visual   import VisualOutput
from pred17ator.models.writer   import WriterOutput


class GraphState(TypedDict, total=False):
    """LangGraph global state — frozen contract (PRD lines 207–236).

    Every key is OPTIONAL at construction time; reducers fill them stage by
    stage. Ephemeral fields (tool_cache, prompt_render_buffer, in-flight
    futures) are NEVER added here — they live in `EphemeralState` outside the
    checkpointer (PRD line 233-235; Pipeline Spec §5).
    """

    # --- Conversation & user intent (checkpointed) ---------------------------
    messages:        Annotated[list[BaseMessage], add_messages]
    user_demand:     str | None

    # --- Current artefacts (checkpointed; overwrite-on-write) ----------------
    topic_proposal:  TopicProposal  | None
    research_brief:  ResearchBrief  | None
    current_draft:   WriterOutput   | None
    visual_assets:   VisualOutput   | None
    safety_report:   SafetyOutput   | None
    human_approved:  bool           | None       # TASK-023: set by Human Checkpoint on approval (BR-01)
    published:       bool           | None       # TASK-024: set by Publisher on successful publish; activates rule P3
    last_best_draft: WriterOutput   | None       # EC-04d: best-scoring draft snapshot (Supervisor-written; audit F-25)
    phase3_enabled:  bool           | None       # Phase-3 gate read by routing rule P3 (audit F-26)

    # --- Append-only histories (checkpointed; reducer = list concat) --------
    critic_history:   Annotated[list[CriticOutput],  add]
    feedback_history: Annotated[list[UserFeedback],  add]
    draft_history:    Annotated[list[WriterOutput],  add]

    # --- Routing & cycle control (checkpointed; SUPERVISOR-ONLY writers) ----
    routing_decision: RoutingDecision | None
    iteration_count:  dict[str, int]   # keys ∈ IterationKey
```

#### 5.1 Read/Write matrix (mirrors HLD §4 — single source enforced here)

| Field | Reader nodes | Writer nodes | Reducer | Persisted |
|-------|--------------|--------------|---------|-----------|
| `messages` | All | Supervisor, Human, Editor | `add_messages` | yes |
| `user_demand` | Supervisor, Scout, Editor | Supervisor (on intake) | overwrite | yes |
| `topic_proposal` | Researcher, Writer, Critic | Topic Selector | overwrite | yes |
| `research_brief` | Writer, Critic | Researcher | overwrite | yes |
| `current_draft` | Critic, Visual, Editor, Safety, Publisher | Writer, Editor | overwrite | yes |
| `visual_assets` | Editor, Critic, Safety, Publisher | Visual Artist | overwrite | yes |
| `safety_report` | Human, Publisher | Safety Agent | overwrite | yes |
| `human_approved` | Supervisor (routing rules P4/P5) | Human Checkpoint | overwrite | yes |
| `published` | Supervisor (routing rule P3) | Publisher | overwrite | yes |
| `last_best_draft` | Human Checkpoint (UI), Publisher | **Supervisor only** (EC-04d oscillation snapshot) | overwrite | yes |
| `phase3_enabled` | Supervisor (routing rule P3) | Composition root (run config) | overwrite | yes |
| `critic_history` | Editor, Supervisor, UI | Critic (append-only) | `operator.add` | yes |
| `feedback_history` | Editor, Supervisor, Memory | Human Checkpoint | `operator.add` | yes |
| `draft_history` | Supervisor | Editor | `operator.add` | yes |
| `routing_decision` | Every conditional edge | **Supervisor only** | overwrite | yes |
| `iteration_count` | Supervisor (guard) | **Supervisor only** | overwrite | yes |

> **Single-writer invariant.** Any node other than the Supervisor that writes `routing_decision` or `iteration_count` MUST cause a `ContractViolation` failing CI (§23.4).

#### 5.2 `EphemeralState` (NOT checkpointed)

```python
# src/pred17ator/models/state.py (continued)
from asyncio import Future
from typing import MutableMapping

class EphemeralState(StrictModel):
    """Per-run scratch space; never serialized into the LangGraph checkpoint."""
    model_config = ConfigDict(extra="forbid", frozen=False, arbitrary_types_allowed=True)

    tool_cache:           MutableMapping[str, Any] = Field(default_factory=dict)
    prompt_render_buffer: MutableMapping[str, str] = Field(default_factory=dict)
    in_flight_futures:    MutableMapping[str, Future[Any]] = Field(default_factory=dict)
```

---

### 6. State Reducers — Formal Semantics

LangGraph applies the reducer associated with each `Annotated[..., reducer]` field whenever a node returns a partial state dict. Non-annotated fields use **last-writer-wins** (overwrite).

| Field | Reducer | Idempotent? | Order-sensitive? | Notes |
|-------|---------|-------------|------------------|-------|
| `messages` | `add_messages` | ✓ (deduped on `id`) | ✓ chronological | LangChain canonical; preserves tool/AI/User typing |
| `critic_history` | `operator.add` | ✗ | ✓ | Each `CriticOutput` carries `iteration` counter to detect duplicates |
| `feedback_history` | `operator.add` | ✗ | ✓ | Idempotency enforced upstream by Human node (§17) |
| `draft_history` | `operator.add` | ✗ | ✓ | Appended by Editor on each revision; used to derive `last_best_draft` |
| All others | overwrite | n/a | n/a | Single-writer per field (§5.1) |

#### 6.1 Concurrency safety

LangGraph's super-step model guarantees that concurrent node returns within the same super-step are merged via the registered reducer **deterministically** when reducers are associative and commutative. `operator.add` on lists is associative but NOT commutative — therefore parallel emissions to `critic_history` MUST NOT occur. The graph design (HLD §5) routes Critic strictly sequentially through the Editor↔Critic cycle, satisfying this constraint.

#### 6.2 Reducer test contract (CI gate)
For every annotated field, a contract test in `tests/contract/test_reducers.py` MUST verify:
1. Identity: `reducer(x, [])  == x` (for list reducers).
2. Associativity: `reducer(reducer(a,b),c) == reducer(a,reducer(b,c))`.
3. Type stability: `type(reducer(a,b)) is type(a)`.

---

### 7. Shared Domain Models

```python
# src/pred17ator/models/base.py (continued — shared agent infrastructure)
# Citation, CostBreakdown, TraceMetadata co-located in base.py with StrictModel.

class Citation(StrictModel):
    """Provenance unit — used by Researcher, Writer, Critic, Analyst."""
    url: str
    title: str
    accessed_at: UTCDatetime
    snippet: str = Field(max_length=500)
    source_type: Literal["web", "x", "wechat", "rss", "internal_memory"]

class CostBreakdown(StrictModel):
    """LiteLLM-tracked cost for a single agent invocation."""
    llm_usd:    float = Field(ge=0)
    media_usd:  float = Field(ge=0, default=0.0)
    tools_usd:  float = Field(ge=0, default=0.0)
    total_usd:  float = Field(ge=0)
    model_id:   ModelId | None = None

    @field_validator("total_usd")
    @classmethod
    def _matches_sum(cls, v, info):
        d = info.data
        expected = d.get("llm_usd",0) + d.get("media_usd",0) + d.get("tools_usd",0)
        if abs(v - expected) > 1e-6:
            raise ValueError(f"total_usd {v} ≠ Σ components {expected}")
        return v

class TraceMetadata(StrictModel):
    """Embedded into every agent output for Langfuse correlation (HLD §13)."""
    run_id:        UUID
    parent_run_id: UUID | None = None
    node_name:     str
    iteration:     int = Field(ge=0)
    cost:          CostBreakdown
    latency_ms:    int = Field(ge=0)
```

---

### 8. Agent I/O Contracts — Master Matrix

Every node is a pure function `f(state: GraphState) -> dict[str, Any]` whose return value is reducer-merged into `GraphState`. The matrix below is the *single point of truth* for who reads what and who returns what.

| Agent | Reads from `GraphState` | Returns (partial state) | Output model § |
|-------|-------------------------|-------------------------|----------------|
| Supervisor | all checkpointed fields | `{routing_decision, iteration_count, messages?}` | §12 |
| Trend & Mood Scout | `user_demand`, `messages` | `{messages}` (signal only) → ScoutOutput in tool layer | §13 |
| Topic Selector | Scout signals (via tool), `feedback_history` | `{topic_proposal, messages}` | §13 |
| Researcher | `topic_proposal`, `current_draft?` (gap-fill mode) | `{research_brief, messages}` | §13 |
| Writer | `topic_proposal`, `research_brief`, `feedback_history` | `{current_draft, messages}` | §9 |
| Visual Artist | `current_draft`, style refs (memory) | `{visual_assets, messages}` | §14 |
| Editor | `current_draft`, `critic_history[-1]?`, `feedback_history[-1]?` | `{current_draft, draft_history: [WriterOutput], messages}` | §9 |
| Quality Critic | `current_draft`, `visual_assets?`, `topic_proposal` | `{critic_history: [CriticOutput]}` (append) | §10 |
| Content Safety | `current_draft`, `visual_assets?` | `{safety_report, messages}` | §11 |
| Human Checkpoint | full state | `{feedback_history: [UserFeedback], human_approved: bool}` (append + overwrite) or interrupt | §17 |
| Publisher | `current_draft`, `visual_assets`, `safety_report` | `{messages}` + side-effect → `PublishReceipt` (out-of-band) | §15 |
| Performance Analyst | `PublishReceipt` (memory), platform APIs | `{messages}` + memory write | §16 |

> Nodes MUST NOT return keys absent from this matrix. CI validates via `tests/contract/test_node_returns.py`.

---

### 9. `WriterOutput` (Verbatim PRD Anchor)

Reproduced unmodified from PRD lines 176–202, then extended with non-breaking optional fields under `VersionedModel`.

```python
# src/pred17ator/models/writer.py
from pred17ator.models.base import StrictModel, VersionedModel
from pred17ator.models.base import Citation, TraceMetadata

class MediumAdaptation(StrictModel):
    title: str
    subtitle: str
    tags: list[str] = Field(min_length=1, max_length=5)
    canonical_url: str | None = None

class WeChatAdaptation(StrictModel):
    title: str
    summary: str
    wechat_friendly_hooks: list[str] = Field(min_length=1, max_length=5)
    censorship_safe: bool

class XThreadAdaptation(StrictModel):
    thread_posts: list[str] = Field(min_length=1, max_length=25)
    media_attachments: list[str] = Field(default_factory=list)

    @field_validator("thread_posts")
    @classmethod
    def _within_x_limit(cls, v):
        for i, post in enumerate(v):
            if not post:
                raise ValueError(f"X post #{i} must not be empty")
            if len(post) > 280:
                raise ValueError(f"X post #{i} exceeds 280 chars ({len(post)})")
        return v

class WriterOutput(VersionedModel):
    # PRD-frozen fields ---------------------------------------------------
    draft_markdown:   str
    medium:           MediumAdaptation
    wechat:           WeChatAdaptation
    x_thread:         XThreadAdaptation
    confidence_score: float = Field(ge=0.0, le=1.0)
    sources:          list[str]                  # raw URLs (PRD-shape)

    # Non-breaking additions (Phase 2+) -----------------------------------
    # All fields below are OPTIONAL at construction; PRD-shaped payloads
    # round-trip without modification (see CI test `test_prd_writer_output_roundtrip`).
    citations:         list[Citation] = Field(default_factory=list)   # structured form of `sources`
    word_count:        int | None     = Field(default=None, ge=0)    # auto-derived in `_derive_word_count` when None
    primary_language:  LangCode       = "en"
    trace:             TraceMetadata  = Field(default_factory=TraceMetadata.unset)

    @model_validator(mode="after")
    def _derive_word_count(self) -> WriterOutput:
        # If caller didn't supply a value (None sentinel), derive it.
        if self.word_count is None and self.draft_markdown:
            object.__setattr__(self, "word_count", len(self.draft_markdown.split()))
        elif self.word_count is None:
            object.__setattr__(self, "word_count", 0)
        return self
```

> **Frozen-anchor.** The six PRD-frozen fields MUST never be removed or renamed. The four additions are **strictly non-breaking**: every field has a default (or is auto-derived), so any payload that satisfies PRD v1.4 line 187–198 is also a valid `WriterOutput`. The `citations` list mirrors `sources` (structured) and is filled by the Writer when source metadata is available; both fields coexist for backwards compatibility. `TraceMetadata.unset()` returns a sentinel trace whose `node_name == "unset"`, picked up and replaced by the LangGraph node decorator before the value is checkpointed (see Doc #11 §10 trace lifecycle).

---

### 10. `CriticOutput` & Quality Rubric

The PRD specifies the rubric (lines 287–297) and target Spearman correlation ≥ 0.7. The contract below mechanises every weight.

```python
# src/pred17ator/models/critic.py
class RubricScore(StrictModel):
    dimension: Literal[
        "engagement_potential", "clarity_readability", "emotional_resonance",
        "trend_mood_alignment", "factual_accuracy",
        "platform_optimization", "visual_synergy",
    ]
    weight:  float = Field(ge=0.0, le=1.0)
    score:   float = Field(ge=0.0, le=100.0)
    rationale: str = Field(min_length=10, max_length=600)
    evidence:  list[Citation] = Field(default_factory=list)

class CriticOutput(VersionedModel):
    iteration:        int = Field(ge=0)              # mirrors iteration_count["editor_critic"]
    overall_score:    float = Field(ge=0.0, le=100.0)
    delta_vs_previous: float | None = None             # for ΔCritic ≥ 5% guard (PRD line 82)
    delta_summary:    str | None = None                # P-15 delta explanation (Doc #8 §13.8)
    rubric:           list[RubricScore] = Field(min_length=7, max_length=7)
    weighted_average: float = Field(ge=0.0, le=100.0)  # MUST equal Σ(weight·score)
    rubric_failures:  list[str] = Field(default_factory=list)
    revise_suggestions: list[str] = Field(default_factory=list)
    factual_accuracy_pct: float = Field(ge=0.0, le=100.0)  # gates Researcher re-invoke (PRD line 83)
    re_invoke_researcher: bool = False
    quality_band:     QualityBand   # red <70, amber 70-87, green ≥88
    trace:            TraceMetadata

    @field_validator("weighted_average")
    @classmethod
    def _matches_rubric_math(cls, v, info):
        rubric = info.data.get("rubric") or []
        if rubric:
            expected = sum(r.weight * r.score for r in rubric)
            if abs(v - expected) > 0.5:
                raise ValueError(f"weighted_average {v} ≠ Σ(weight·score) {expected:.2f}")
        return v
```

> **Field ordering note.** `rubric` MUST appear before `weighted_average` because `field_validator("weighted_average")` reads `info.data.get("rubric")`, which only contains fields validated earlier in the field order. If `rubric` were declared after `weighted_average`, the validator would always receive an empty list.

#### 10.1 Mandatory rubric weights (PRD §Quality Critic Rubric)

| Dimension | Weight |
|-----------|-------:|
| engagement_potential | 0.25 |
| clarity_readability  | 0.20 |
| emotional_resonance  | 0.20 |
| trend_mood_alignment | 0.15 |
| factual_accuracy     | 0.10 |
| platform_optimization | 0.05 |
| visual_synergy       | 0.05 |

> **Validator** in `CriticOutput.__model_validators__` MUST assert weights sum to 1.0 ± 1e-6 and exactly match the table above (CI test `test_critic_rubric_weights_frozen`).

---

### 11. `SafetyOutput` (Verbatim PRD Anchor)

Reproduced unmodified from PRD lines 244–256, augmented with non-breaking trace + Mandarin-specific fields demanded by the WeChat Policy Engine (PRD §WeChat Policy Engine).

```python
# src/pred17ator/models/safety.py
from pred17ator.models.base import StrictModel, VersionedModel
from pred17ator.models.base import TraceMetadata

class SafetyFlag(StrictModel):
    # PRD-frozen fields -------------------------------------------------
    category: Literal[
        "toxicity", "bias", "policy_risk", "misinformation",
        "wechat_policy", "pii_leak", "prompt_injection",
    ]
    severity: Severity                      # "low" | "medium" | "high"
    description: str = Field(min_length=5, max_length=600)
    source_text_snippet: str = Field(max_length=400)

    # Non-breaking additions --------------------------------------------
    rule_id: str | None = None              # YAML rule that fired (e.g. "wechat-cn-v1.4#R-017")
    confidence: float = Field(ge=0.0, le=1.0, default=1.0)

class SafetyOutput(VersionedModel):
    # PRD-frozen fields -------------------------------------------------
    passed: bool
    risk_score: float = Field(ge=0.0, le=1.0)         # threshold default 0.7 (PRD line 252)
    flags: list[SafetyFlag] = Field(default_factory=list)
    wechat_policy_safe: bool
    recommended_action: SafetyAction                  # "approve" | "revise" | "block"

    # Non-breaking additions --------------------------------------------
    # All have defaults so PRD-shaped payloads round-trip (CI: `test_safety_output_prd_anchor`).
    risk_threshold:        float            = Field(ge=0.0, le=1.0, default=0.7)
    moderation_models:     list[ModelId]    = Field(default_factory=list)
    cn_classifier_version: str | None       = None
    trace:                 TraceMetadata    = Field(default_factory=TraceMetadata.unset)

    @model_validator(mode="after")
    def _action_consistent(self) -> SafetyOutput:
        # Cross-field invariants (PRD: high severity ⇒ block; revise capped at 2 retries — see Cycle Bounds)
        high_sev = any(f.severity == "high" for f in self.flags)
        if high_sev and self.recommended_action != "block":
            raise ValueError("any HIGH severity flag MUST force recommended_action='block'")
        if self.passed and self.recommended_action != "approve":
            raise ValueError("passed=True implies recommended_action='approve'")
        if not self.passed and self.recommended_action == "approve":
            raise ValueError("passed=False forbids recommended_action='approve'")
        if not self.wechat_policy_safe and self.recommended_action == "approve":
            raise ValueError("wechat_policy_safe=False forbids 'approve'")
        return self
```

> **PRD anchor.** The five frozen fields (`passed`, `risk_score`, `flags`, `wechat_policy_safe`, `recommended_action`) are bit-for-bit those of PRD lines 250–256. The Cycle Bound `iteration_count["safety"] ≤ 2` (PRD line 85) is enforced by the **Supervisor** based on prior `safety_report` history, NOT by mutating `recommended_action` here.

---

### 12. `RoutingDecision` (Verbatim PRD Anchor) & Supervisor I/O

```python
# src/pred17ator/models/routing.py
from pred17ator.models.base import StrictModel, VersionedModel

class RoutingDecision(VersionedModel):
    # PRD-frozen fields (PRD lines 116–121) -----------------------------
    next_node: NextNode
    reason: str = Field(min_length=3, max_length=400)
    max_iterations_remaining: int = Field(ge=0)
    re_invoke_nodes: list[str] = Field(default_factory=list)

    # Non-breaking additions --------------------------------------------
    rule_id: str | None = None              # e.g. "routing-v1.2#R-014"
    fallback_to_llm: bool = False           # True iff deterministic engine returned ambiguous
    cost_so_far_usd: float = Field(ge=0.0, default=0.0)
    cost_cap_usd: float = Field(ge=0.0, default=20.0)   # PRD §NFR — hard cap

    @field_validator("re_invoke_nodes")
    @classmethod
    def _re_invoke_in_node_set(cls, v):
        # PRD v1.4: re-invokes target work-producing nodes only;
        # "scout"/"topic" are valid `next_node` values but not re-invocation targets.
        allowed = {"researcher", "writer", "visual", "editor", "critic", "safety"}
        bad = set(v) - allowed
        if bad:
            raise ValueError(f"re_invoke_nodes contains invalid nodes: {bad}")
        return v

    @model_validator(mode="after")
    def _cost_within_cap(self):
        if self.cost_so_far_usd > self.cost_cap_usd:
            raise ValueError(f"cost_so_far_usd ({self.cost_so_far_usd}) exceeds cost_cap_usd ({self.cost_cap_usd}) — budget exceeded")
        return self
```

#### 12.1 Supervisor I/O contract

```python
# src/pred17ator/agents/supervisor.py  (signature only)
def supervisor_node(state: GraphState) -> dict[str, Any]:
    """Returns:
      {
        "routing_decision": RoutingDecision,
        "iteration_count":  dict[IterationKey, int],   # full dict, never partial
        "messages":         list[BaseMessage],         # optional: status updates
      }
    Reads: every checkpointed field; writes ONLY the three keys above.
    """
```

#### 12.2 Cycle-bound enforcement (PRD §Cycle Bounds → contract form)

| `iteration_count` key | Bound | Exhaustion `next_node` |
|-----------------------|-------|------------------------|
| `editor_critic`       | ≤ 3   | `human` |
| `researcher`          | ≤ 2   | `human` (publish-blocked) |
| `human_editor`        | ≤ 5   | `end` (auto-pause) |
| `safety`              | ≤ 2   | `human` (force `block`) |

> Supervisor pseudocode + YAML rule grammar live in HLD §7. The contract here only fixes the field names and bounds.

---

### 13. Discovery & Research Contracts

#### 13.1 `ScoutOutput` & `TrendSignal`

```python
# src/pred17ator/models/scout.py
class TrendSignal(StrictModel):
    keyword: str = Field(min_length=1)
    platform: Platform | Literal["web", "rss"]
    virality_score:   float = Field(ge=0.0, le=1.0)
    sentiment_score:  float = Field(ge=-1.0, le=1.0)   # bipolar
    sample_posts:     list[str] = Field(max_length=10) # PII-redacted
    captured_at:      UTCDatetime

class ScoutOutput(VersionedModel):
    signals: list[TrendSignal] = Field(min_length=1)
    sanitized: bool = True            # set True only after Prompt-Injection guard pass (PRD line 152)
    trace: TraceMetadata

class TopicProposal(VersionedModel):
    title: str = Field(min_length=1)
    angle: str = Field(min_length=1)
    target_platform: Platform
    rationale: str = Field(min_length=1)
    virality_score:   float = Field(ge=0.0, le=1.0)
    mood_alignment:   float = Field(ge=-1.0, le=1.0)
    projected_engagement: float = Field(ge=0.0)        # proxy units; calibrated by Analyst
    citations: list[Citation] = Field(min_length=1)    # AT-001 demands trend source citations
    trace: TraceMetadata
```

> The Topic Selector returns **exactly one** `TopicProposal` to `GraphState.topic_proposal`; the **three ranked alternatives** demanded by US-01 / AT-001 are returned via the `messages` channel as a structured `AIMessage` carrying a `list[TopicProposal]` in its `additional_kwargs["alternatives"]` slot.

#### 13.2 `ResearchBrief`

```python
# src/pred17ator/models/research.py
class ResearchClaim(StrictModel):
    claim: str = Field(min_length=1)
    citations: list[Citation] = Field(min_length=1)   # PRD: 100% cited
    confidence: float = Field(ge=0.0, le=1.0)

class ResearchBrief(VersionedModel):
    topic_id:  UUID                                   # FK to TopicProposal.correlation_id
    summary:   str = Field(max_length=4_000)
    key_facts: list[ResearchClaim] = Field(min_length=3)
    open_questions: list[str] = Field(default_factory=list)
    style_tone_hints: list[str] = Field(default_factory=list)  # for Writer
    trace: TraceMetadata
```

> **Unverified-claim convention (TASK-018, 2026-05-15):** `ResearchClaim` has no `status` field. When a citation URL returns 404 or a claim cannot be verified, the Researcher sets `confidence=0.0` as the proxy for "unverified" (per Doc #8 §13.4: "Citation 404 → mark claim unverified"). The Critic detects unverified claims via `confidence < threshold`. Adding a dedicated `status` field would require a frozen-anchor bump (§8.3) and is deferred unless explicitly requested. The internal `CitationLedger` tracks verification status for debugging purposes.

---

### 14. `VisualOutput` & Visual Asset Contract

```python
# src/pred17ator/models/visual.py
class VisualAsset(StrictModel):
    asset_id:   UUID
    kind:       Literal["image", "video"]
    uri:        str                                   # local path or signed URL
    mime_type:  Literal["image/png", "image/webp", "image/jpeg", "video/mp4"]
    width_px:   int | None = Field(ge=1, default=None)
    height_px:  int | None = Field(ge=1, default=None)
    duration_s: float | None = Field(ge=0.0, default=None)  # video only
    prompt:     str
    reference_image_ids: list[UUID] = Field(default_factory=list)
    style_keywords: list[str] = Field(default_factory=list)
    clip_similarity: float = Field(ge=0.0, le=1.0)    # PRD CLIP threshold ≥ 0.85
    vlm_secondary_score: float | None = Field(ge=0.0, le=1.0, default=None)
    provider:   Literal["grok-imagine", "minimax-video"]
    cost_usd:   float = Field(ge=0.0)

    @model_validator(mode="after")
    def _kind_dimensions(self) -> VisualAsset:
        if self.kind == "video":
            if self.duration_s is None:
                raise ValueError("video assets MUST set duration_s")
            if not self.mime_type.startswith("video/"):
                raise ValueError(f"video assets MUST have video/* mime_type, got {self.mime_type}")
            if self.provider != "minimax-video":
                raise ValueError(f"video assets MUST use provider 'minimax-video', got '{self.provider}'")
        if self.kind == "image":
            if self.width_px is None or self.height_px is None:
                raise ValueError("image assets MUST set width_px and height_px")
            if not self.mime_type.startswith("image/"):
                raise ValueError(f"image assets MUST have image/* mime_type, got {self.mime_type}")
            if self.provider != "grok-imagine":
                raise ValueError(f"image assets MUST use provider 'grok-imagine', got '{self.provider}'")
        return self

class VisualOutput(VersionedModel):
    assets: list[VisualAsset] = Field(min_length=1)
    avg_clip_similarity: float = Field(ge=0.0, le=1.0)
    style_consistency_passed: bool                    # avg ≥ 0.85
    fallback_used: bool = False                       # True if MiniMax fallback engaged
    trace: TraceMetadata

    @field_validator("style_consistency_passed")
    @classmethod
    def _matches_threshold(cls, v, info):
        avg = info.data.get("avg_clip_similarity")
        if avg is not None and v != (avg >= 0.85):
            raise ValueError(f"style_consistency_passed must equal (avg_clip_similarity ≥ 0.85)")
        return v
```

---

### 15. Publishing Contract

```python
# src/pred17ator/models/publisher.py
class PublishRequest(StrictModel):
    """Input envelope a Publisher tool receives (NOT part of GraphState)."""
    platform: Platform
    draft: WriterOutput
    visuals: VisualOutput | None
    safety: SafetyOutput          # MUST have recommended_action == "approve"
    idempotency_key: str          # §21
    dry_run: bool = False         # CI / preview mode

    @model_validator(mode="after")
    def _safety_gate(self) -> PublishRequest:
        if self.safety.recommended_action != "approve":
            raise ValueError("PublishRequest forbidden when SafetyOutput.recommended_action != 'approve'")
        if self.platform == "wechat" and not self.safety.wechat_policy_safe:
            raise ValueError("WeChat publish requires wechat_policy_safe=True")
        return self

class PublishReceipt(VersionedModel):
    platform: Platform
    external_id: str                                  # e.g., medium post id, wechat draft id
    url: str | None = None                            # None for WeChat drafts (manual approval)
    status: Literal["published", "draft_saved", "scheduled", "failed"]
    error: ErrorEnvelope | None = None                # see §22
    cost_usd: float = Field(ge=0.0)
    latency_ms: int = Field(ge=0)
    idempotency_key: str
    trace: TraceMetadata

class PublisherOutput(VersionedModel):
    receipts: list[PublishReceipt] = Field(min_length=1)
    all_succeeded: bool

    @field_validator("all_succeeded")
    @classmethod
    def _matches_receipts(cls, v, info):
        receipts = info.data.get("receipts") or []
        actual = all(r.status in ("published", "draft_saved", "scheduled") for r in receipts)
        if v != actual:
            raise ValueError("all_succeeded inconsistent with receipts")
        return v
```

> **No-auto-publish invariant.** Publisher MUST be reachable in the graph only after the Human Checkpoint emits `approved=True` (HLD §10). The `safety_gate` validator above is a defence-in-depth — if a wiring bug routes around the human gate, validation still blocks publication.

---

### 16. `AnalyticsReport` & Performance Analyst Contract

```python
# src/pred17ator/models/analyst.py
class EngagementMetrics(StrictModel):
    platform: Platform
    impressions: int = Field(ge=0)
    likes:       int = Field(ge=0)
    comments:    int = Field(ge=0)
    shares:      int = Field(ge=0)
    saves:       int | None = Field(ge=0, default=None)
    watch_time_s: float | None = Field(ge=0.0, default=None)  # video
    captured_at: UTCDatetime

class AnalyticsReport(VersionedModel):
    content_id: ContentId
    publish_receipts: list[PublishReceipt]            # cross-platform
    metrics: list[EngagementMetrics]
    delta_vs_baseline: dict[str, float]               # e.g. {"impressions": 1.62, "likes": 1.41}
    learnings: list[str] = Field(default_factory=list)
    feedback_for_critic_calibration: bool = False     # triggers golden-set update
    trace: TraceMetadata
```

> The Analyst writes the report into the Memory Layer under `performance_metrics` (PRD §Memory Layer Schema). It does NOT mutate `GraphState` for past runs — closed-loop influence happens via memory retrieval on subsequent runs.

---

### 17. Human-in-the-Loop Contracts

```python
# src/pred17ator/models/user.py
class UserFeedback(VersionedModel):
    free_text: str = Field(min_length=1, max_length=4_000)
    section_targets: list[str] = Field(default_factory=list)   # e.g. ["section_2", "title"]
    sentiment: Literal["approve", "revise", "reject"]
    requested_re_invokes: list[str] = Field(default_factory=list)  # ⊆ {"writer","visual","editor","researcher"}
    is_pii_redacted: bool = True
    received_at: UTCDatetime

    @field_validator("requested_re_invokes")
    @classmethod
    def _re_invokes_subset(cls, v):
        allowed = {"writer", "visual", "editor", "researcher"}
        invalid = set(v) - allowed
        if invalid:
            raise ValueError(f"requested_re_invokes contains invalid nodes: {invalid}")
        return v

class HumanCheckpointDecision(VersionedModel):
    """Emitted by the Human Checkpoint node when a user resolves an interrupt."""
    approved: bool
    feedback: UserFeedback | None = None              # required iff approved == False
    timeout_tier: Literal[0, 1, 2, 3] = 0             # 0=none, 1=30min, 2=60min, 3=120min escalation
    auto_paused: bool = False                         # True after tier-3 timeout (PRD line 322)
    channel: Literal["telegram", "discord", "slack", "email", "ui"] = "ui"

    @model_validator(mode="after")
    def _consistency(self) -> HumanCheckpointDecision:
        if not self.approved and self.feedback is None:
            raise ValueError("approved=False requires feedback payload")
        if self.auto_paused and self.timeout_tier != 3:
            raise ValueError("auto_paused only valid at timeout_tier == 3")
        if self.approved and self.auto_paused:
            raise ValueError("approved=True and auto_paused=True are mutually exclusive")
        return self
```

> **No-auto-publish invariant** (re-stated): only `HumanCheckpointDecision(approved=True)` may unlock the Publisher edge. Auto-pause (`auto_paused=True`) routes to `next_node="end"` — never to Publisher.

---

### 18. Tool Protocol — Universal Interface

Every external side-effecting capability (LLM, web search, image generation, publisher, moderation, CLIP, memory) implements the `Tool` protocol. This is the *only* boundary at which network/disk side effects may occur.

```python
# src/pred17ator/models/tools.py
from typing import Generic, Protocol, TypeVar, runtime_checkable

In_  = TypeVar("In_",  bound=StrictModel)
Out_ = TypeVar("Out_", bound=StrictModel)

class ToolEnvelope(StrictModel, Generic[Out_]):
    """Wraps every tool result for trace + retry safety."""
    ok:      bool
    value:   Out_ | None = None
    error:   ErrorEnvelope | None = None
    attempts: int = Field(ge=1, default=1)
    cost:    CostBreakdown
    latency_ms: int = Field(ge=0)
    idempotency_key: str
    tool_name: str
    tool_version: str   # SemVer

    @model_validator(mode="after")
    def _ok_xor_error(self) -> "ToolEnvelope[Out_]":
        if self.ok == (self.error is not None):
            raise ValueError("ok and error are mutually exclusive")
        if self.ok and self.value is None:
            raise ValueError("ok=True requires value")
        return self


@runtime_checkable
class Tool(Protocol, Generic[In_, Out_]):
    name: str
    version: str          # SemVer
    input_model:  type[In_]
    output_model: type[Out_]
    is_idempotent: bool   # MUST be True for any tool that mutates external state

    async def __call__(self, payload: In_, *, idempotency_key: str) -> ToolEnvelope[Out_]: ...
```

#### 18.1 Universal tool invariants
1. **Typed**: `payload` and `value` MUST be `StrictModel` subclasses; raw dicts are forbidden at the call site.
2. **Idempotent on key**: when `is_idempotent=True`, two invocations with the same `idempotency_key` MUST yield equal `value` (or both fail with the same `ErrorEnvelope.code`).
3. **Bounded retries**: ≤ 3 attempts (PRD line 338), exponential backoff (250 ms · 2^n), surfaced via `ToolEnvelope.attempts`.
4. **Cost-attributed**: every call MUST populate `cost`; missing cost fails CI.
5. **Trace-injected**: tool runtime injects `run_id`, `parent_run_id`, model id into `cost.model_id`.
6. **No silent fallback**: if a fallback model/provider is used, the envelope sets `tool_version = "{name}/{provider_used}"`.

#### 18.2 Registry contract

```python
# src/pred17ator/tools/registry.py
class ToolRegistry(StrictModel):
    model_config = ConfigDict(frozen=False, arbitrary_types_allowed=True)
    _tools: dict[str, Tool] = {}

    def register(self, tool: Tool) -> None: ...
    def resolve(self, name: str, version_spec: str = "*") -> Tool: ...
    def list(self) -> list[tuple[str, str]]: ...   # [(name, version), ...]
```

> Only the registry may instantiate concrete tools at runtime. Direct imports of tool implementations from agent code are forbidden by the import-linter contract (Doc #6 §8).

---

### 19. Tool Signature Catalog

All signatures below are concrete Pydantic envelopes for `Tool[In_, Out_]`.

#### 19.1 X (Twitter) Search

```python
class XSearchInput(StrictModel):
    query: str = Field(min_length=1, max_length=512)
    mode: Literal["keyword", "semantic"] = "semantic"
    max_results: int = Field(ge=1, le=100, default=25)
    since: UTCDatetime | None = None

class XSearchHit(StrictModel):
    post_id: str
    author_handle: str   # PII-redacted at storage time
    text: str
    likes: int = Field(ge=0)
    reposts: int = Field(ge=0)
    captured_at: UTCDatetime

class XSearchOutput(StrictModel):
    hits: list[XSearchHit]
    rate_limit_remaining: int
```
- `name="x.search"`, `version="1.0"`, `is_idempotent=True` (read-only).

#### 19.2 Diffusion Model Adapter (reference-image driven; ADR-0035)

```python
class GrokImagineInput(StrictModel):
    prompt: str
    reference_image_uris: list[str] = Field(min_length=1, max_length=5)   # PRD US-03 (5 refs)
    style_keywords: list[str] = Field(default_factory=list)
    aspect_ratio: Literal["1:1","16:9","9:16","4:5"] = "1:1"
    kind: Literal["image", "video"] = "image"
    duration_s: float | None = Field(ge=1.0, le=30.0, default=None)

class GrokImagineOutput(StrictModel):
    asset: VisualAsset
```
- `name="grok.imagine"`, `version="1.0"`, `is_idempotent=True` (deterministic with seed; tools MUST pass a seed derived from `idempotency_key`).

#### 19.3 Publisher adapters (Medium / WeChat / X)

```python
class PublisherInput(StrictModel):
    request: PublishRequest

class PublisherOutputEnvelope(StrictModel):
    receipt: PublishReceipt
```
- Three concrete tools: `name ∈ {"publisher.medium","publisher.wechat","publisher.x"}`, `version="1.0"`, `is_idempotent=True` (key = `idempotency_key`; provider-side dedup MUST be respected).

#### 19.4 Content Safety Moderation

```python
class SafetyModerationInput(StrictModel):
    text: str
    images: list[str] = Field(default_factory=list)   # asset URIs
    target_platform: Platform
    language: LangCode = "en"

class SafetyModerationOutput(StrictModel):
    output: SafetyOutput
```
- `name="safety.moderate"`, `version="1.0"`, `is_idempotent=True` (deterministic with `idempotency_key`).

#### 19.5 CLIP Similarity Checker

```python
class ClipSimilarityInput(StrictModel):
    candidate_uri: str
    reference_uris: list[str] = Field(min_length=1, max_length=10)

class ClipSimilarityOutput(StrictModel):
    cosine_avg: float = Field(ge=0.0, le=1.0)
    cosine_per_ref: list[float]
    passed: bool                  # cosine_avg ≥ 0.85
```
- `name="clip.similarity"`, `version="1.0"`, `is_idempotent=True`.

#### 19.6 Memory Layer (Chroma)

```python
class MemoryUpsertInput(StrictModel):
    content_id: ContentId
    field: Literal[
        "draft_text","visual_references","performance_metrics",
        "user_feedback_history","style_keywords",
    ]
    payload: dict[str, Any]       # validated upstream against the field's schema
    pii_redacted: bool

class MemoryQueryInput(StrictModel):
    field: Literal[
        "draft_text","visual_references","performance_metrics",
        "user_feedback_history","style_keywords",
    ]
    query: str
    k: int = Field(ge=1, le=50, default=5)

class MemoryQueryOutput(StrictModel):
    items: list[dict[str, Any]]
    distances: list[float]
```
- `name ∈ {"memory.upsert","memory.query"}`, `version="1.0"`, `is_idempotent=True`. `MemoryUpsertInput` MUST set `pii_redacted=True` for `user_feedback_history` (PRD line 107).

---

### 20. LLM Gateway Contract & Fallback Chain

```python
# src/pred17ator/llm/gateway.py  (signature only)
class LLMRequest(StrictModel):
    messages: list[BaseMessage]
    model_id: ModelId                          # primary
    temperature: float = Field(ge=0.0, le=2.0, default=0.2)
    max_tokens: int = Field(ge=1, le=200_000)
    response_schema: type[StrictModel] | None = None   # structured-output mode
    seed: int | None = None
    timeout_s: float = Field(ge=1.0, default=60.0)
    tags: list[str] = Field(default_factory=list)      # LiteLLM cost attribution

class LLMResponse(StrictModel):
    content: str | dict[str, Any]              # dict iff response_schema set
    model_used: ModelId                        # may differ from request.model_id (fallback)
    tool_calls: list[dict[str, Any]] = Field(default_factory=list)
    cost: CostBreakdown
    finish_reason: Literal["stop","length","tool_calls","content_filter","error"]
    fallback_chain_used: list[ModelId] = Field(default_factory=list)
```

#### 20.1 Mandatory fallback order (PRD line 339, frozen)

`Grok-4 → Claude Opus → Zhipu GLM → MiniMax → DeepSeek`

> High-stakes agents (Critic, Safety, Supervisor) MUST set `model_id="anthropic/claude-opus-4-7"` as primary (PRD line 269); the fallback chain still applies on failure.

#### 20.2 Structured-output rule
When `response_schema` is set, the gateway MUST: (a) request native structured output for the model when supported, (b) validate the parsed object against `response_schema` *before* returning, and (c) on validation failure trigger one corrective re-prompt then escalate to fallback. Validation failures count toward the 3-retry budget.

---

### 21. Idempotency Keys & Side-Effect Boundary

#### 21.1 Canonical key template (Pipeline Spec §19, frozen)

```python
def make_idempotency_key(thread_id: str, stage: str, iteration: int) -> str:
    return f"{thread_id}:{stage}:{iteration}"
```

- `thread_id` — LangGraph thread (= conversation id).
- `stage` — node name (`writer`, `visual`, `publisher.medium`, …).
- `iteration` — `iteration_count[<related-cycle>]` at call time, or `0` for non-cyclic stages.

#### 21.2 Side-effect boundary
External writes (publishing, memory upsert, image generation, notifications) MUST be the **only** consumers of `idempotency_key`. Pure transformations (Writer, Editor, Critic) need not key — they are deterministic functions of state.

#### 21.3 Replay guarantees
- **At-most-once external writes** for any `(thread_id, stage, iteration)` triple.
- **Exactly-once observed** for the user when combined with provider-side dedup (Medium `idempotencyKey` header, WeChat draft id, X `client_request_id`).
- LangGraph checkpoint replay re-issues identical keys; tools MUST short-circuit on cached envelopes.

---

### 22. Error Format & Exception Hierarchy

```python
# src/pred17ator/models/errors.py
class ErrorEnvelope(StrictModel):
    code:    str            # stable, dotted (e.g., "tool.publisher.wechat.rate_limited")
    message: str            # human-readable, no PII
    severity: Severity
    retryable: bool
    cause:   "ErrorEnvelope | None" = None    # nested
    context: dict[str, Any] = Field(default_factory=dict)  # non-PII, JSON-safe
    occurred_at: UTCDatetime

ERROR_CODES: frozenset[str] = frozenset(
    {
        "tool.not_allowed",
        "tool.publisher.medium.rate_limited",
        "tool.publisher.wechat.rate_limited",
        "tool.publisher.x.rate_limited",
        "tool.publisher.wechat.censored",
        "tool.publisher.auth_failed",
        "llm.timeout",
        "llm.context_too_long",
        "llm.rate_limited",
        "llm.fallback_exhausted",
        "llm.validation_failed",
        "safety.prompt_injection",
        "safety.pii_leak",
        "safety.toxicity",
        "safety.wechat_policy",
        "budget.exceeded",
        "cycle.exhausted",
        "human_gate.bypass",
        "human_gate.timeout",
        "human_gate.checkpoint_replay",
        "contract.version_mismatch",
        "contract.field_missing",
        "contract.validation_failed",
    }
)

class Pred17atorError(Exception):
    """Root exception. Carries an ErrorEnvelope."""
    def __init__(self, envelope: ErrorEnvelope) -> None:
        super().__init__(envelope.message)
        self.envelope = envelope

class ContractViolation(Pred17atorError): ...     # Pydantic / reducer / single-writer breach
class ToolError(Pred17atorError): ...             # any Tool failure
class ToolNotAllowedError(ToolError): ...         # tool not in BR-14 whitelist
class LLMError(ToolError): ...
class RateLimitError(LLMError): ...
class SafetyBlockError(Pred17atorError): ...      # raised when safety='block' bypass attempted
class CycleExhaustedError(Pred17atorError): ...   # Cycle Bound exceeded (PRD §Cycle Bounds)
class BudgetExceededError(Pred17atorError): ...   # $20 hard cap (PRD §NFR)
class HumanGateBypassError(ContractViolation): ...# Publisher reached without approval
class CheckpointReplayError(Pred17atorError): ... # checkpoint deserialisation failure
```

#### 22.1 Error code namespace
`<layer>.<component>.<reason>` — e.g. `llm.openrouter.timeout`, `tool.clip.empty_reference`, `state.reducer.non_associative`. The full registry lives in `models/errors.py::ERROR_CODES` (frozen `set[str]`); new codes require a PR + CHANGELOG entry.

#### 22.2 User-facing surface
The UI never displays raw `ErrorEnvelope.code`; it maps to the Copy Deck (UI Spec Appendix B). Internal traces always carry the full envelope for triage.

---

### 23. Validation Pipeline & CI Contract Tests

#### 23.1 Layered validation
1. **Static** — `mypy --strict` + `ruff` enforce type & API hygiene (Doc #6 §10–11).
2. **Schema-time** — Pydantic `model_validator` runs on every construction.
3. **Reducer-time** — `tests/contract/test_reducers.py` (§6.2).
4. **Graph-time** — `tests/contract/test_node_returns.py` validates that each node's returned dict keys are a subset of the matrix in §8.
5. **Boundary-time** — `tests/contract/test_tool_envelopes.py` round-trips every Tool input/output through JSON.
6. **End-to-end** — frozen-LLM replay tests (PRD §Testing Strategy) against captured `messages` + `current_draft`.

#### 23.2 JSON-Schema export gate
CI runs `python -m pred17ator.models.export_jsonschema --out build/jsonschema/`. Diffs against the committed `docs/jsonschema/` MUST be intentional (CHANGELOG-schemas.md required); unintentional diffs fail CI.

#### 23.3 Frozen-anchor lock
A unit test loads PRD lines 116–121, 176–202, 207–236, 244–256 as raw text and asserts that the corresponding Python class field names + types are a superset, never a subset. Catches accidental rename/removal.

#### 23.4 Single-writer test
A graph-traversal test reads every node's return-dict literals (via AST) and asserts that only `supervisor_node` writes `routing_decision` or `iteration_count`.

---

### 24. Compatibility & Migration Policy

| Change Type | Allowed in MINOR? | Migration Required | Trigger CI Gate |
|-------------|:-----------------:|--------------------|------------------|
| Add optional field with default | ✅ | none | jsonschema diff (additive) |
| Widen `Literal` (additive value) | ✅ | none | jsonschema diff |
| Add new agent output model | ✅ | wire reducer + matrix entry | reducer + node-return tests |
| Rename / remove field | ❌ MAJOR | dual-write window ≥ 1 release | ADR + frozen-anchor test |
| Narrow `Literal` | ❌ MAJOR | replay all checkpointed runs | jsonschema breaking diff |
| Change reducer | ❌ MAJOR | re-checkpoint or migration script | reducer associativity test |
| Add new error code | ✅ MINOR | CHANGELOG-errors entry | error registry test |
| Bump tool version | depends | major iff input/output schema breaks | tool env test |

#### 24.1 Replay compatibility
`schema_version: Literal["1.0"]` will become `Literal["1.0","1.1",...]` upon any MINOR bump. Loaders MUST accept all listed versions; old checkpoints replay without rewriting.

---

### 25. Traceability Matrix (PRD ↔ Schema ↔ Test ↔ Feature)

| PRD anchor | Contract artefact (this doc) | Test ID | Feature/AT |
|------------|-------------------------------|---------|-----------|
| L116–121 `RoutingDecision` | §12 `RoutingDecision` | `test_routing_decision_frozen` | F-12 / AT-070 |
| L176–202 `WriterOutput` | §9 `WriterOutput` | `test_writer_output_frozen` | F-04 / AT-020 |
| L207–236 `GraphState` | §5 `GraphState` | `test_graphstate_keys_frozen` | All |
| L244–256 `SafetyOutput` | §11 `SafetyOutput` | `test_safety_output_frozen` | F-10 / AT-055 |
| L80–85 Cycle Bounds | §12.2 table | `test_cycle_bounds_enforced` | F-12 / AT-073 |
| L107 PII redaction | §19.6 `MemoryUpsertInput.pii_redacted` | `test_pii_required_for_feedback` | BR-12 / AT-090 |
| L130 CLIP ≥ 0.85 | §14 `VisualOutput.style_consistency_passed` | `test_clip_threshold` | F-08 / AT-040 |
| L141–144 Cost model + $20 cap | §12 `cost_cap_usd`, §22 `BudgetExceededError` | `test_budget_cap` | BR-15 / AT-095 |
| L269 Claude Opus high-stakes | §20 LLM Gateway | `test_high_stakes_primary_model` | F-09 / AT-050 |
| L322 30/60/120 escalation | §17 `HumanCheckpointDecision.timeout_tier` | `test_timeout_tiers` | F-11 / AT-065 |
| L338–342 fallback chain | §20.1 fallback order | `test_fallback_order_frozen` | BR-08 / AT-085 |
| L237–240 single-writer | §5.1 + §23.4 | `test_single_writer_supervisor` | BR-04 / AT-088 |
| L287–297 Critic rubric | §10.1 weight table | `test_critic_rubric_weights_frozen` | F-09 / AT-052 |
| Pipeline §19 idempotency | §21 key template | `test_idempotency_key_format` | BR-17 / AT-098 |

> **Coverage gate.** CI rejects a PR where any PRD frozen anchor (above) lacks both a schema artefact AND a test id.

---

### Appendix A — Single-Import Public API

```python
# src/pred17ator/models/__init__.py
from .base import StrictModel, VersionedModel, UTCDatetime, evolve
from .base import Citation, CostBreakdown, TraceMetadata
from .state import GraphState, EphemeralState
from .scout    import TrendSignal, ScoutOutput, TopicProposal
from .research import ResearchClaim, ResearchBrief
from .writer   import (
    MediumAdaptation, WeChatAdaptation, XThreadAdaptation, WriterOutput,
)
from .visual   import VisualAsset, VisualOutput
from .critic   import RubricScore, CriticOutput
from .safety   import SafetyFlag, SafetyOutput
from .routing  import RoutingDecision
from .publisher import PublishRequest, PublishReceipt, PublisherOutput
from .analyst  import EngagementMetrics, AnalyticsReport
from .user     import UserFeedback, HumanCheckpointDecision
from .tools  import Tool, ToolEnvelope
# NOTE: ToolRegistry is available via pred17ator.tools.ToolRegistry, not here in models,
# due to import-linter layering constraints (tools -> models dependency direction).
from .errors import (
    ErrorEnvelope, Pred17atorError, ContractViolation, ToolError,
    LLMError, RateLimitError, SafetyBlockError, CycleExhaustedError,
    BudgetExceededError, HumanGateBypassError, CheckpointReplayError,
)

__all__ = [...]   # full list mirrors the imports above
```

---

### Appendix B — JSON-Schema Export Commands

```bash
# Export every agent output + tool input/output to JSON Schema
uv run python -m pred17ator.models.export_jsonschema \
    --out docs/jsonschema/v1.0/ \
    --models all

# Diff against committed snapshots (used in CI)
uv run python -m pred17ator.models.diff_jsonschema \
    --old docs/jsonschema/v1.0/ \
    --new build/jsonschema/ \
    --fail-on breaking
```

The exporter relies on Pydantic's `model_json_schema(mode="serialization")`. Outputs land under `docs/jsonschema/v{N}/` and are committed; `CHANGELOG-schemas.md` tracks every change.

---

### Appendix C — Glossary Delta

| Term | Definition (this doc) |
|------|------------------------|
| **Frozen anchor** | A PRD-rooted field/model that may not change without a PRD revision and ADR. |
| **Single-writer invariant** | Only the Supervisor mutates `routing_decision` and `iteration_count`. |
| **Idempotency key** | `f"{thread_id}:{stage}:{iteration}"` — the sole de-dup contract for external side effects. |
| **`StrictModel`** | Frozen, strict, extra-forbidden Pydantic v2 base used by every contract. |
| **Tool envelope** | `ToolEnvelope[Out_]` wrapping every tool result with cost, attempts, idempotency, and error. |
| **Schema version** | `Literal["1.0"]` field carried by every `VersionedModel` for replay-safe deserialisation. |
| **Frozen-anchor test** | CI test that asserts PRD-verbatim field names/types remain a superset of the schemas. |

---

*End of Document #7 — Interface & Contract Specifications v1.0.*

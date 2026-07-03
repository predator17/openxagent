<!-- Doc version: 1.2 · Last updated: 2026-05-06 · Status: Implementation-ready (Phase 1) · Owner: Lead System Architect · Source of truth: docs/product_requirements_document.md v1.4 -->
<!-- v1.1 changelog: (a) retired the marketing label "LangGraph 2026" in favour of the precise version "LangGraph 0.6 (the 2026 release line)"; (b) clarified that the HUM→PUB edge in §5.2 is dispatched by the Supervisor (`next=publisher`) so the hub-and-spoke invariant holds bit-for-bit; (c) marked the Analyst edge as Phase 3 (dotted style); (d) added the no-video p50 latency budget (≤ 12 min) to the NFR driver table; (e) corrected the agent-count narrative to "eleven specialised agents + one Human Checkpoint interrupt"; (f) propagated the `next_node` Literal additions (`scout`, `topic`, `analyst`) into the §6 contract excerpt. -->
<!-- v1.2 changelog: LangGraph baseline upgraded from 0.6 (the 2026 release line) to **LangGraph 1.1** (1.0 GA 2025-10-17 with a no-breaking-changes-until-2.0 commitment; latest stable 1.1.10 on 2026-04-27). Affected: §1 narrative and §5 hub-and-spoke commentary. ADR-0001 amended by ADR-0029 (Doc #10). -->

# System Architecture Document (High-Level Design / HLD) — pred17ator

> **Scope.** This document is the High-Level Design (HLD) for **pred17ator**, the self-hosted multi-agent content-creation system specified in the Product Requirements Document (PRD v1.3, 2026-05-03). It is document **#2** of the project inventory and is the authoritative architectural reference for all downstream specifications (Data Pipeline, Interface & Contract Specs, Coding Standards, Deployment Runbook, Security Spec, Evaluation Plan).
>
> **Fidelity rule.** Every requirement, agent name, Pydantic model, Mermaid edge, Cycle Bound, NFR, and resilience pattern in this HLD is derived **verbatim** from the PRD. Where the HLD elaborates (e.g., deployment topology, package boundaries, runtime sequence diagrams), it does so **without contradicting** the PRD; if a future PRD revision conflicts with this HLD, the **PRD wins**.
>
> **Audience.** Senior engineers implementing Phase 1–3, future AI coding agents, security & SRE reviewers.

---

### 1. Executive Architecture Summary

pred17ator is a **stateful, cyclic, human-in-the-loop multi-agent graph** orchestrated by **LangGraph 1.1** (the 2026 stable line; v1.0 GA 2025-10-17, latest stable 1.1.10 on 2026-04-27; visualised in **LangGraph Studio**), running entirely on user-controlled infrastructure (Docker Compose on local workstation or VPS; optional Kubernetes for >50 daily runs). **Eleven specialised agents plus one Human Checkpoint interrupt** — **Supervisor, Trend & Mood Scout, Topic Selector, Researcher, Writer, Visual Artist, Editor/Refiner, Quality Critic, Content Safety Agent, Publisher, Performance Analyst**, with the Human Checkpoint realised as a LangGraph `interrupt()` node — collaborate over a single typed **`GraphState`** persisted by LangGraph's checkpointer (SqliteSaver in MVP, Postgres in production), with a **deterministic YAML-driven Supervisor** routing transitions and **bounded cycles** preventing runaway loops.

The system is **provider-pluggable** via OpenRouter (primary) + LiteLLM (fallback proxy), uses **Chroma** as MVP vector memory (Pinecone migration documented), generates visuals through **Grok Imagine** (MiniMax fallback), and publishes to **Medium / WeChat / X** behind strict Pydantic-validated tool adapters. Observability is delivered through **LangGraph tracing → self-hosted Langfuse** (PII-redacted, 10 % sampled).

**Architectural north stars** (derived directly from PRD §NFRs and §Risks):

1. **Determinism over cleverness** — routing rules in `config/routing-v1.0.yaml`; LLM only as fallback for ambiguous interrupts.
2. **Schema-first** — every inter-agent message is a Pydantic v2 model; no free-form strings cross node boundaries.
3. **Bounded cycles, single writer** — `iteration_count` is mutated **only** by the Supervisor.
4. **No silent failures** — every node wrapped in retry + circuit-breaker; Pydantic validation failure ⇒ fallback LLM ⇒ user notification.
5. **No auto-publish, ever** — Human Checkpoint is the only path to the Publisher.
6. **Cost & safety as first-class citizens** — LiteLLM budget caps + Content Safety Agent gate before Publisher.

### 2. Document Map & Cross-References

| § | Section | Maps to PRD § | Maps to Inventory Doc |
|---|---------|---------------|------------------------|
| 1 | Executive Architecture Summary | Executive Summary & Vision | — |
| 3 | Architectural Drivers | NFRs, Risks, KPIs | #4, #9 |
| 4 | Logical Architecture (Agents) | High-Level Architecture, Requirements-to-Agents Mapping | #4, #7 |
| 5 | LangGraph Topology & Mermaid | High-Level Architecture (Mermaid) | #3 |
| 6 | GraphState & Pydantic Contracts | Data Models & Schemas | #7 |
| 7 | Supervisor & Cycle Bounds | Supervisor Design, Cycle Bounds | #7, #10 |
| 8 | Memory Layer | Memory Layer – Full Specification | #3, #11 |
| 9 | Prompt & Tool Subsystems | Prompt Strategy, Agent Tool Registry | #8, #7 |
| 10 | Model Routing & LLM Gateway | Core Mechanisms, Tech Stack | #10 |
| 11 | Human Checkpoint & Notifications | Human Checkpoint, Resilience | #4, #11 |
| 12 | Content Safety & WeChat Policy | Content Safety Agent, WeChat Policy Engine | #12 |
| 13 | Evaluation Hooks | Evaluation Strategy | #13 |
| 14 | Observability | Observability, NFRs | #11, #13 |
| 15 | Resilience & Failure Modes | Error Handling & Resilience | #11 |
| 16 | Deployment Topology | Tech Stack, NFRs | #11 |
| 17 | Security Architecture | Security & Prompt-Injection Defense | #12 |
| 18 | Configuration & Versioning | Configuration Versioning | #6, #10 |
| 19 | Phased Delivery View | Implementation Phases | #4 |
| 20 | Open Architectural Questions | Open Questions | #10 |

---

### 3. Architectural Drivers

#### 3.1 Functional Drivers (the "Original 7")

| # | Requirement (PRD verbatim) | Primary Agent(s) | Architectural Implication |
|---|---------------------------|------------------|---------------------------|
| 1 | Topic Selection | Trend & Mood Scout + Topic Selector | Pluggable trend-source adapters; ranking node emits `TopicProposal` |
| 2 | Writing Stories/Articles | Researcher + Writer | RAG over Chroma + per-platform `WriterOutput` adaptations |
| 3 | Creating Images and Videos | Visual Artist | Reference-image-driven Grok Imagine tool; CLIP gate downstream |
| 4 | Refine Quality | Editor/Refiner ↔ Quality Critic | Bounded cycle; rubric-scored, LLM-as-Judge |
| 5 | Handle Demands & Feedback | Supervisor + Human Checkpoint | LangGraph `interrupt()`; natural-language router |
| 6 | Provide Feedback & Insights | Quality Critic + Performance Analyst | Structured rubric JSON + post-publish analytics pull |
| 7 | Track Trending & Public Moods | Trend & Mood Scout | Scheduled (cron) + on-demand listening jobs |

#### 3.2 Non-Functional Drivers (NFRs — authoritative from PRD §NFRs)

| Driver | Target | Architectural Mechanism |
|--------|--------|--------------------------|
| **Latency p50** | ≤ 45 min full cycle (committed; text + visuals + video); **≤ 12 min when no video is generated**; ≤ 8 min stretch (text + 3 images + 1 short video) | Async tool calls, parallel Visual Artist + Editor prefetch, LiteLLM streaming |
| **Supervisor decision latency p95** | ≤ 200 ms per routing decision (deterministic rule path) | YAML rule engine; LLM fallback only on ambiguity |
| **Throughput** | 5 concurrent sessions; 20 pieces/day/node | Per-thread LangGraph checkpointer; Postgres in prod for concurrent writes |
| **Availability** | 99.5 % | Docker Compose health-checks; LangGraph persistent checkpoints enable full subtree replay |
| **Cost cap** | $20/campaign hard cap; $6–12 average | LiteLLM budget tags, real-time dashboard, 80 % warning threshold |
| **Security** | API keys at rest encrypted; no persistent storage of user content outside user infra | Docker secrets / Doppler / Vault; Langfuse self-hosted; Pre-Supervisor injection guard |
| **Scalability** | Optional K8s for >50 runs/day | Stateless agent containers; state lives in checkpointer + Chroma/Postgres |
| **Observability** | 100 % audit trail; 10 % production sampling; PII-redacted | LangGraph trace → Langfuse with redaction middleware |
| **Maintainability** | No hard-coded strings | All prompts/rules/thresholds in Git-tracked YAML under `config/` and `prompts/` |

#### 3.3 KPI-Driven Constraints (PRD §Success Metrics)

- **Critic score ≥ 88/100** ⇒ Quality Critic must be calibrated (Spearman ρ ≥ 0.7 vs. human; see §13).
- **Style similarity ≥ 0.85 CLIP cosine** ⇒ independent VLM secondary scorer; generator self-eval **prohibited** (circularity).
- **Engagement lift 1.5×** ⇒ Performance Analyst closes the loop into Memory Layer.
- **NPS ≥ 70** ⇒ Human Checkpoint UX is high-touch (Telegram/Discord/Slack + email; <30 s notification SLA).

#### 3.4 Risk-Driven Constraints (top three from PRD §Risks)

- **WeChat AI-content policies (High)** → mandatory human approval for WeChat regardless of timeout; `wechat_policy_safe` Boolean produced by deterministic rule set + Mandarin moderation model.
- **Coordination/handoff failures (High)** → Pydantic v2 strict mode on every node; `RoutingDecision` model; `iteration_count` guard; LangGraph contract tests in CI.
- **Cost explosion (Medium-High)** → LiteLLM real-time tags, hard caps, fallback chain prefers cheaper model when cap approaches.

---

### 4. Logical Architecture — Agents & Responsibilities

The system is composed of **eleven** logical nodes plus four cross-cutting subsystems. Every agent is implemented as a **single LangGraph node function** with a strict Pydantic input/output contract; cross-cutting subsystems are libraries imported by nodes (not graph nodes themselves).

#### 4.1 Agent Catalogue

| # | Agent (Node) | Responsibility (PRD-anchored) | Input Contract | Output Contract | Default Model (PRD §Core Mechanisms / §Error Handling) | Phase |
|---|--------------|-------------------------------|----------------|-----------------|---------------------------------------------------------|-------|
| 0 | **Supervisor / Orchestrator** | Deterministic router; cycle guard; single writer of `iteration_count`; LLM fallback only for ambiguous interrupts | `GraphState` | `RoutingDecision` | Claude Opus (high-stakes) | 1 |
| 1 | **Trend & Mood Scout** | Continuous + on-demand listening across X / WeChat / Web; sentiment aggregation; output sanitised before downstream use | `user_demand` or schedule trigger | `TrendSignals` | Grok-4 + local NLP | 1 |
| 2 | **Topic Selector** | Ranks 3 topic proposals with virality + mood scores; cites trend sources | `TrendSignals` | `TopicProposal` | DeepSeek (cost-tier) | 1 |
| 3 | **Researcher** | RAG over Memory + web search; produces fully cited brief; re-invocable for fact fixes (≤2) | `TopicProposal` | `ResearchBrief` | Grok-4 | 1 |
| 4 | **Writer** | Generates `draft_markdown` + per-platform adaptations (Medium/WeChat/X); confidence score | `ResearchBrief`, `messages` | `WriterOutput` | Zhipu GLM-4-Plus (WeChat); Grok-4 (general) | 1 |
| 5 | **Visual Artist** | Reference-image-locked image/video generation via user-selectable diffusion model (default: Google Imagen 3); MiniMax fallback | `WriterOutput`, style refs from Memory | `VisualOutput` | User-selectable diffusion model; MiniMax fallback (ADR-0035) | 2 |
| 6 | **Editor / Refiner** | Applies Critic suggestions and Human feedback; partial-section regeneration (US-02) | `WriterOutput` + `CriticOutput` ∪ `UserFeedback` | `WriterOutput` (revised) | Grok-4 | 1 |
| 7 | **Quality Critic** | Rubric-based LLM-as-Judge + historical regression model; emits structured JSON | `WriterOutput`, `VisualOutput?` | `CriticOutput` | **Claude Opus** (high-stakes per PRD) | 1 |
| 8 | **Content Safety Agent** | Pre-Publisher gate; toxicity / bias / WeChat policy / misinformation flags | `WriterOutput`, `VisualOutput?` | `SafetyOutput` | **Claude Opus** + MiniMax safety + Zhipu GLM-5.1 (CN) | 2 |
| 9 | **Human Review Checkpoint** | LangGraph `interrupt()` + push notifications; no auto-publish | `SafetyOutput`, latest artefacts | `UserFeedback` or `Approval` | n/a (human) | 1 |
| 10 | **Publisher** | Adapter-driven publish to Medium / WeChat / X; rollback + Drafts on failure | Approved artefacts | `PublishReceipt` | n/a (tools) | 1 (single platform), 2 (multi) |
| 11 | **Performance Analyst** | Auto-pulls platform analytics; produces report; writes deltas to Memory | `PublishReceipt` | `PerformanceReport` | DeepSeek + platform APIs | 3 |

> **Cross-cutting subsystems** (libraries, not nodes): **Shared Memory Layer** (Chroma), **Prompt Library** (`prompts/`), **Tool Registry** (`tools/registry.py`), **LLM Gateway** (OpenRouter + LiteLLM), **Prompt-Injection Guard** (pre-Supervisor middleware), **Observability** (Langfuse exporter), **Checkpointer** (Sqlite/Postgres).

#### 4.2 Package & Module Boundaries (recommended layout, normative for §6 Coding Standards)

```text
pred17ator/
├── agents/                # one module per node; pure functions of (state) -> Partial[GraphState]
│   ├── supervisor.py
│   ├── scout.py
│   ├── topic_selector.py
│   ├── researcher.py
│   ├── writer.py
│   ├── visual_artist.py
│   ├── editor.py
│   ├── critic.py
│   ├── safety.py
│   ├── publisher.py
│   └── analyst.py
├── graph/
│   ├── state.py           # GraphState TypedDict + reducers
│   ├── builder.py         # StateGraph wiring (nodes + edges + conditional routing)
│   ├── checkpointer.py    # SqliteSaver (MVP) / Postgres (prod) factory
│   └── interrupts.py      # human-in-the-loop helpers
├── models/                # Pydantic v2 contracts (WriterOutput, CriticOutput, …)
├── tools/
│   ├── registry.py        # typed, mockable tool contracts
│   ├── x_search.py
│   ├── grok_imagine.py
│   ├── publishers/        # medium.py, wechat.py, x.py
│   ├── safety.py
│   └── clip_similarity.py
├── memory/
│   ├── chroma_store.py    # backend abstraction
│   ├── chunking.py        # RecursiveCharacterTextSplitter wrapper
│   ├── pii.py             # redaction
│   └── backup.py          # snapshot/restore + JSON export
├── prompts/               # Git-tracked YAML + Jinja2 templates (see §9)
├── config/                # routing-v*.yaml, models.yaml, safety-cn.yaml, thresholds.yaml
├── eval/                  # golden_dataset.json, style_calibration/, regression gates
├── observability/         # logging_config.py, redaction.py, langfuse_exporter.py, metrics.py
├── ui/                    # Streamlit chat + dashboard (MVP)
└── tests/                 # unit, contract (graph edges), integration (frozen LLM), e2e
```

#### 4.3 Agent Interaction Boundaries (allowed reads/writes on `GraphState`)

| Node | Reads | Writes (overwrite) | Appends |
|------|-------|--------------------|---------|
| Supervisor | all | `routing_decision`, `iteration_count` | `messages` |
| Scout | `user_demand`, `messages` | — | `messages` |
| Topic Selector | trend signals (ephemeral), `messages` | `topic_proposal` | `messages` |
| Researcher | `topic_proposal`, Memory | `research_brief` | `messages` |
| Writer | `research_brief`, `messages` | `current_draft` | `messages` |
| Visual Artist | `current_draft`, Memory (style refs) | `visual_assets` | `messages` |
| Editor | `current_draft`, last `CriticOutput`, last `UserFeedback` | `current_draft` | `messages` |
| Critic | `current_draft`, `visual_assets` | — | `critic_history`, `messages` |
| Safety | `current_draft`, `visual_assets` | `safety_report` | `messages` |
| Human Checkpoint | all | `human_approved` | `feedback_history`, `messages` |
| Publisher | approved artefacts | `published` | `messages` |
| Analyst | `PublishReceipt`, Memory | — (writes to Memory only) | `messages` |

> **Invariant.** No node other than the Supervisor mutates `iteration_count`. Pydantic models are **frozen** (`model_config = ConfigDict(frozen=True)`) for all artefact outputs to prevent accidental in-place mutation across nodes.

---

### 5. LangGraph Topology

#### 5.1 Authoritative Graph (PRD §High-Level Architecture, verbatim Mermaid)

```mermaid
graph TD
    User["User Demand / Chat"] --> Supervisor["Supervisor / Orchestrator"]
    Supervisor --> Scout["Trend & Mood Scout"]
    Scout --> Topic[Topic Selector]
    Topic --> Researcher[Researcher]
    Researcher --> Writer[Writer]
    Writer --> Visual[Visual Artist]
    Visual --> Editor["Editor / Refiner"]

    %% Iterative feedback loop between Editor and Critic
    Editor <--> Critic["Quality Critic"]

    Critic --> Safety["Content Safety Agent"]
    Safety --> Human{"Human Review Checkpoint"}
    Human -->|Feedback| Editor
    Human -->|Approved| Publisher["Publisher Agent"]
    Publisher --> Analyst["Performance Analyst"]
    Analyst --> Memory["Shared Memory Layer"]
    Memory --> Supervisor
    Supervisor -.->|"Crash / Re-route"| Checkpoint["LangGraph Persistent Checkpoint"]

    style Safety fill:#FF4444,stroke:#FF4444
```

> All cycles have explicit termination conditions — see §7 Cycle Bounds.

#### 5.2 Implementation View (LangGraph `StateGraph` wiring)

The PRD's logical Mermaid is realised as a `StateGraph` with **conditional edges driven by `RoutingDecision.next_node`**. The Supervisor is the sole router; all other nodes return state deltas and route back through the Supervisor (a hub-and-spoke pattern proven robust in LangGraph 1.x multi-agent practice).

```mermaid
flowchart TD
    START([__start__]) --> GUARD[Prompt-Injection Guard]
    GUARD --> SUP[Supervisor]
    SUP -- next=scout --> SCOUT[Scout] --> SUP
    SUP -- next=topic --> TOPIC[Topic Selector] --> SUP
    SUP -- next=researcher --> RES[Researcher] --> SUP
    SUP -- next=writer --> WR[Writer] --> SUP
    SUP -- next=visual --> VIS[Visual Artist] --> SUP
    SUP -- next=editor --> ED[Editor] --> SUP
    SUP -- next=critic --> CR[Critic] --> SUP
    SUP -- next=safety --> SAF[Safety] --> SUP
    SUP -- next=human --> HUM{{interrupt: Human Checkpoint}}
    HUM -- feedback --> SUP
    HUM -- approved --> SUP
    SUP -- next=publisher --> PUB[Publisher] --> SUP
    SUP -. "next=analyst (Phase 3)" .-> AN[Analyst] -.-> SUP
    SUP -- next=end --> END([__end__])

    classDef gate fill:#FF4444,stroke:#FF4444,color:#fff;
    classDef phase3 stroke-dasharray: 5 3,stroke:#888,color:#444;
    class SAF gate;
    class AN phase3;
```

**Why hub-and-spoke around the Supervisor?**

- It makes `iteration_count` accounting trivial (single writer, single decision point).
- It collapses the conditional-routing surface to one `add_conditional_edges(supervisor, route_fn)` call.
- It allows the Supervisor to apply policy uniformly: cost cap checks, safety pre-emption, replay-from-checkpoint, and re-invocation of upstream nodes (e.g., Researcher for fact fixes).
- Counter-argument considered: a **direct-edge** topology (Scout → Topic → … → Editor↔Critic → Safety → Human → Publisher) would mirror the PRD Mermaid 1:1 but moves `iteration_count` mutation to multiple sites and complicates dynamic re-invocation. **Decision:** keep the PRD Mermaid as the *logical* contract and implement it as a hub-and-spoke; the two are isomorphic on the happy path.

#### 5.3 Happy-Path Sequence (Phase 2 — text + visuals + multi-platform)

```mermaid
sequenceDiagram
    autonumber
    actor U as User
    participant G as Injection Guard
    participant S as Supervisor
    participant SC as Scout
    participant TS as Topic Selector
    participant R as Researcher
    participant W as Writer
    participant V as Visual Artist
    participant E as Editor
    participant C as Critic
    participant SF as Safety
    participant H as Human Checkpoint
    participant P as Publisher
    participant A as Analyst
    participant M as "Memory (Chroma)"

    U->>G: demand (chat / scheduled trigger)
    G->>S: sanitised demand
    S->>SC: route(scout)
    SC-->>S: TrendSignals
    S->>TS: route(topic)
    TS-->>S: TopicProposal
    S->>R: route(researcher)
    R->>M: RAG retrieve
    M-->>R: chunks + style refs
    R-->>S: ResearchBrief (cited)
    S->>W: route(writer)
    W-->>S: WriterOutput (medium/wechat/x)
    S->>V: route(visual)  %% Phase 2+
    V-->>S: VisualOutput (CLIP-checked)
    loop bounded ≤3, ΔCritic ≥ 5 pts (0–100 scale)
        S->>E: route(editor)
        E-->>S: WriterOutput (revised)
        S->>C: route(critic)
        C-->>S: CriticOutput (rubric JSON)
    end
    S->>SF: route(safety)
    SF-->>S: SafetyOutput
    alt safety.recommended_action == "block" or risk_score ≥ 0.7
        S->>H: interrupt(reason=blocked)
    else
        S->>H: interrupt(reason=approval)
    end
    H-->>S: UserFeedback or Approval
    alt approved
        S->>P: route(publisher)
        P-->>S: PublishReceipt
        S->>A: route(analyst)
        A->>M: write performance deltas
        A-->>S: PerformanceReport
        S-->>U: done
    else feedback
        S->>E: re-enter Editor (iteration_count["human_editor"]++)
    end
```

#### 5.4 Failure & Re-route Sequences

```mermaid
sequenceDiagram
    autonumber
    participant S as Supervisor
    participant N as Any Node
    participant CP as "Checkpointer (Sqlite/Postgres)"
    participant LL as LiteLLM
    participant U as User

    Note over N: Pydantic validation fails OR LLM error
    N--xS: ToolError / ValidationError
    S->>LL: retry with fallback model (≤3)
    alt success
        LL-->>S: valid output
    else exhausted
        S->>CP: persist last stable checkpoint
        S->>U: notify (Telegram/Discord/Slack/email)
        S->>S: route=human (auto-pause)
    end
```

```mermaid
sequenceDiagram
    autonumber
    participant S as "Supervisor (new process after crash)"
    participant CP as "Checkpointer"
    participant N as "Failed Subtree"

    S->>CP: load(thread_id) returns last GraphState
    S->>N: replay subtree from last stable node
    N-->>S: resumed outputs
    Note over S: ephemeral state rebuilt on resume — never checkpointed
```

---

### 6. State, Schemas & Contracts

#### 6.1 `GraphState` (authoritative — verbatim from PRD §Data Models & Schemas)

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
    topic_proposal: TopicProposal | None
    research_brief: ResearchBrief | None
    current_draft: WriterOutput | None
    visual_assets: VisualOutput | None
    safety_report: SafetyOutput | None
    human_approved: bool | None              # TASK-023: set by Human Checkpoint on approval (BR-01)
    published: bool | None                   # TASK-024: set by Publisher on successful publish; activates rule P3

    # --- Append-only histories (checkpointed; reducer = list concat) ---
    critic_history: Annotated[list["CriticOutput"], add]
    feedback_history: Annotated[list["UserFeedback"], add]
    draft_history: Annotated[list["WriterOutput"], add]

    # --- Routing & cycle control (checkpointed) ---
    routing_decision: "RoutingDecision | None"
    iteration_count: dict[str, int]   # keys: "editor_critic", "researcher", "human_editor", "safety"

    # --- Ephemeral (NOT checkpointed; rebuilt on resume) ---
    # tool_cache, prompt_render_buffer, in-flight LLM futures — stored in a separate
    # `EphemeralState` object outside the LangGraph checkpointer.
```

**Reducer rules (PRD-anchored):**

- `messages`, `critic_history`, `feedback_history`, `draft_history` → **append** reducers.
- All other fields → **overwrite-on-write**.
- `iteration_count` is overwrite-on-write but mutated **only by the Supervisor** to avoid races.
- Persistence: **SqliteSaver** (MVP) → **Postgres** (prod). Ephemeral fields are excluded from the checkpoint schema.

#### 6.2 Inter-Agent Pydantic Contracts (PRD-anchored, exhaustive list)

| Model | Producer | Consumers | Notes |
|-------|----------|-----------|-------|
| `TrendSignals` | Scout | Topic Selector | Includes per-source citations + sentiment vector; Scout output is **sanitised** before downstream use |
| `TopicProposal` | Topic Selector | Researcher | 3 ranked candidates with virality + mood scores |
| `ResearchBrief` | Researcher | Writer | Fully cited; `factual_accuracy` field consumed by Critic |
| `WriterOutput` | Writer / Editor | Visual, Critic, Safety, Publisher | See PRD §Data Models — strict; `medium`, `wechat`, `x_thread` adaptations |
| `MediumAdaptation` / `WeChatAdaptation` / `XThreadAdaptation` | Writer | Publisher | `WeChatAdaptation.censorship_safe: bool`; deterministic rule set producer |
| `VisualOutput` | Visual Artist | Critic, Safety, Publisher | Image/video URIs + CLIP score + reference-image IDs |
| `CriticOutput` | Quality Critic | Supervisor, Editor, Memory | Rubric JSON (7 dimensions, weighted per PRD) |
| `SafetyFlag` / `SafetyOutput` | Safety Agent | Supervisor, Human | `passed`, `risk_score`, `flags`, `wechat_policy_safe`, `recommended_action ∈ {approve, revise, block}` |
| `UserFeedback` | Human Checkpoint | Editor, Memory | Free-text + structured intent labels |
| `RoutingDecision` | Supervisor | LangGraph router | `next_node`, `reason`, `max_iterations_remaining`, `re_invoke_nodes` |
| `PublishReceipt` | Publisher | Analyst, Memory | Per-platform IDs, URLs, timestamps; failure → Drafts folder |
| `PerformanceReport` | Analyst | Memory, User | Engagement deltas vs. historical baseline (KPI 1.5×) |

> **Strict-mode policy.** All Pydantic v2 models use `ConfigDict(extra="forbid", frozen=True, strict=True)`. The `tools/registry.py` further validates tool I/O; mocks for tests are auto-generated from the same schemas.

#### 6.3 `WriterOutput` (PRD verbatim — example of strictness)

```python
from pydantic import BaseModel
class MediumAdaptation(BaseModel):
    title: str
    subtitle: str
    tags: list[str]
    canonical_url: str | None

class WeChatAdaptation(BaseModel):
    title: str
    summary: str
    wechat_friendly_hooks: list[str]
    censorship_safe: bool

class XThreadAdaptation(BaseModel):
    thread_posts: list[str]
    media_attachments: list[str]

class WriterOutput(BaseModel):
    draft_markdown: str
    medium: MediumAdaptation
    wechat: WeChatAdaptation
    x_thread: XThreadAdaptation
    confidence_score: float
    sources: list[str]
```

#### 6.4 `SafetyOutput` (PRD verbatim)

```python
class SafetyFlag(BaseModel):
    category: str  # e.g. "toxicity", "bias", "policy_risk", "misinformation"
    severity: Literal["low", "medium", "high"]
    description: str
    source_text_snippet: str

class SafetyOutput(BaseModel):
    passed: bool
    risk_score: float          # 0.0–1.0, threshold configurable (default 0.7)
    flags: list[SafetyFlag]
    wechat_policy_safe: bool
    recommended_action: Literal["approve", "revise", "block"]
```

#### 6.5 `RoutingDecision` (PRD verbatim — versioned in `config/routing-v1.0.yaml`)

```python
class RoutingDecision(BaseModel):
    next_node: Literal[
            "scout", "topic",                                       # Phase 1+ early stages (PRD v1.4)
            "researcher", "writer", "visual", "editor", "critic",
            "safety", "publisher", "analyst", "human", "end",
        ]
    reason: str
    max_iterations_remaining: int
    re_invoke_nodes: List[str] = []   # e.g., ["researcher"] for fact-fix
```

---

### 7. Supervisor Design & Cycle Bounds

#### 7.1 Deterministic Router (PRD §Supervisor Design)

The Supervisor is **deterministic by default**. It consults a versioned YAML rule engine (`config/routing-v1.0.yaml`) and reads three Memory inputs to evaluate rules: (1) **style guide**, (2) **past performance metrics**, (3) **user feedback history**. **Only ambiguous interrupts** (free-form user feedback that cannot be matched to a rule) fall through to an **LLM fallback** (Claude Opus, the high-stakes model designated by the PRD).

```mermaid
flowchart LR
    IN[GraphState + last node output] --> R{Match rule?}
    R -- yes --> D[RoutingDecision via YAML]
    R -- "no, ambiguous" --> L["LLM fallback (Claude Opus)"]
    L --> V["Validate against RoutingDecision schema"]
    V -- ok --> D
    V -- fail --> H["route=human auto-pause"]
    D --> G{"iteration_count guard<br/>max 3 per cycle"}
    G -- ok --> OUT["emit RoutingDecision"]
    G -- exhausted --> ESC["Escalation: human or block"]
```

**Routing-rule grammar (excerpt of `routing-v1.0.yaml`):**

```yaml
version: "1.0"
rules:
  - id: critic-low-then-editor
    when:
      last_node: critic
      critic.score: { lt: 88 }
      iteration_count.editor_critic: { lt: 3 }
      delta_critic_pct: { gte: 5 }
    then: { next_node: editor, reason: "score below target, ΔCritic ≥ 5%" }

  - id: critic-factual-fail-then-researcher
    when:
      last_node: critic
      critic.factual_accuracy_pct: { lt: 100 }
      iteration_count.researcher: { lt: 2 }
    then:
      next_node: researcher
      reason: "factual accuracy below 100%; re-invoke researcher"
      re_invoke_nodes: ["researcher"]

  - id: safety-revise-then-editor
    when:
      last_node: safety
      safety.recommended_action: { eq: "revise" }
      iteration_count.safety: { lt: 2 }
    then: { next_node: editor, reason: "safety requested revision" }

  - id: safety-block-or-exhausted-then-human
    when:
      any:
        - safety.recommended_action: { eq: "block" }
        - iteration_count.safety: { gte: 2 }
    then: { next_node: human, reason: "safety block or safety re-runs exhausted" }

  - id: approved-then-publisher
    when:
      last_node: human
      human.action: { eq: "approved" }
    then: { next_node: publisher, reason: "human approved" }

fallback:
  llm:
    model: anthropic/claude-opus-4-7
    schema: RoutingDecision
    temperature: 0
```

#### 7.2 Cycle Bounds (PRD §Cycle Bounds — normative, verbatim)

| Cycle | Trigger | Guard | Exhaustion Behavior |
|-------|---------|-------|---------------------|
| Editor ↔ Critic | Critic score < target OR rubric fail | `iteration_count["editor_critic"] ≤ 3` AND ΔCritic ≥ 5 % per pass | Escalate to Human Checkpoint with last-best draft + critique trail |
| Researcher re-invoke | Critic flags `factual_accuracy < 100%` OR Editor requests citation fix | `iteration_count["researcher"] ≤ 2` | Mark draft `publish-blocked`; surface to Human with missing-citations report |
| Human ↔ Editor | User feedback after checkpoint | `iteration_count["human_editor"] ≤ 5` (configurable) | Auto-pause; Supervisor notifies user; no auto-publish |
| Safety re-run | Safety `recommended_action == "revise"` | `iteration_count["safety"] ≤ 2` | Force `recommended_action = "block"`; route to Human |

**Implementation invariants:**

- `iteration_count` keys: `{"editor_critic", "researcher", "human_editor", "safety"}` — exactly the four PRD-defined cycles.
- All counters incremented **after** the corresponding node returns, **only by the Supervisor**.
- Counters are persisted in the checkpoint and survive crashes; they are reset on `__end__`.

#### 7.3 Supervisor Decision Algorithm (pseudocode)

```python
def supervisor(state: GraphState) -> dict:
    # 1. Update iteration counters based on last node
    counts = bump_counters(state)
    # 2. Evaluate YAML rules (deterministic)
    decision = rule_engine.evaluate(state, counts, memory_inputs())
    # 3. Fallback to Claude Opus only if no rule matched and last input was ambiguous
    if decision is None and last_user_message_is_ambiguous(state):
        decision = llm_fallback(state)  # validated against RoutingDecision schema
    # 4. Cycle-bound enforcement (single source of truth)
    decision = enforce_cycle_bounds(decision, counts)
    # 5. Cost-cap enforcement (LiteLLM real-time tag)
    decision = enforce_cost_cap(decision, state)
    # 6. Persist
    return {"routing_decision": decision, "iteration_count": counts,
            "messages": [SupervisorMessage(decision)]}
```

---

### 8. Shared Memory Layer

#### 8.1 Specification (PRD §Memory Layer – Full Specification)

| Aspect | Spec |
|--------|------|
| Backend (MVP) | **Chroma** (local) |
| Embedding model | `sentence-transformers/all-MiniLM-L6-v2`, **384 dims** |
| Chunking | LangChain **RecursiveCharacterTextSplitter**, max **512 tokens** per semantic paragraph |
| Retention | Feedback + style refs **indefinite**; old drafts auto-archived after **90 days** (configurable) |
| Schema migration | Versioned collection names `pred17ator_v{version}_{field}`; automated migration on startup |
| PII handling | Automatic redaction of `user_feedback_history` before storage (regex + Grok-4 moderation prompt) |
| Backup | Daily cron snapshot `./backups/chroma_YYYYMMDD.tar.gz`; one-command restore; weekly full JSON export `./backups/json/`; on-demand JSON export |
| Migration to Pinecone | Documented in `docs/migration-pinecone.md` (zero-downtime export/import via JSON dump) |

#### 8.2 Vector-DB Schema (PRD §Data Models — Memory Layer Schema)

| Field | Purpose | Notes |
|-------|---------|-------|
| `content_id` (key) | Stable identifier per piece | Primary key |
| `draft_text` | Chunked draft text | Per chunking spec above |
| `visual_references` | Image embeddings (CLIP) | Used by Visual Artist for style lock |
| `performance_metrics` | Engagement deltas per platform | Written by Analyst; consumed by Supervisor & Critic |
| `user_feedback_history` | PII-redacted feedback | Redaction enforced before write |
| `style_keywords` | Curator + auto-extracted keywords | Used in style lock prompt |

#### 8.3 Memory Subsystem Architecture

```mermaid
flowchart LR
    subgraph App[pred17ator process]
      A[Agents] -->|read RAG| API[memory.api]
      A -->|write| API
      API --> RD[Redactor]
      API --> CH[Chunker]
      RD --> EM["Embedder<br/>(MiniLM-L6-v2 384d)"]
      CH --> EM
      EM --> ST[Chroma client]
    end
    ST --> CDB[(Chroma persistent volume)]
    CDB -->|cron daily| BK[(./backups/chroma_*.tar.gz)]
    CDB -->|weekly| JS[(./backups/json/)]
    classDef ext fill:#222,color:#fff;
    class CDB,BK,JS ext;
```

**Degradation policy.** If Chroma is unavailable, agents fall back to an **in-memory cache** (read-only) and the Supervisor pauses *new* sessions; in-flight sessions continue with degraded RAG (PRD §Error Handling).

---

### 9. Prompt & Tool Subsystems

#### 9.1 Prompt Library (PRD §Prompt Strategy & Library)

- Directory: `/prompts/` — Git-tracked, **YAML + Jinja2** templates.
- Versioning: `prompts/v1.0/` with `CHANGELOG-prompts.md`.
- Loaded at runtime via `PromptLoader` in `llm/prompts.py` (Doc #8 §6); **no hard-coded strings** in code.
- Per-agent layout: `prompts/v1.0/<agent>/<purpose>.yaml` (e.g. `prompts/v1.0/writer/draft_medium.yaml`), with Jinja2 macros in `_macros/` and few-shot examples in `_examples/` (Doc #8 §3).
- Each prompt YAML carries metadata: `id`, `version`, `agent`, `mode`, `output_schema`, `model_route`, `variables` with sanitisation contract, `messages` with Jinja2 body, `allowed_tools` (Doc #8 §4).

#### 9.2 Tool Registry (PRD §Agent Tool Registry)

`tools/registry.py` declares typed contracts (Pydantic input/output, retry policy, mock implementation) for at least:

| Tool | Used By | I/O Contract |
|------|---------|--------------|
| X semantic / keyword search | Scout | `XSearchInput → XSearchResult` |
| User-selectable diffusion provider (reference-image payload; ADR-0035) | Visual Artist | `ImaginePayload → ImagineResult` |
| Medium / WeChat / X publisher adapters | Publisher | `PublishRequest → PublishReceipt` |
| Content Safety moderation | Safety Agent | `SafetyRequest → SafetyOutput` |
| CLIP similarity checker | Visual Artist, Critic | `ClipPair → ClipScore` |

> All tools are **Pydantic-validated and mockable**; tests use the registry's mock implementations to achieve frozen-LLM determinism (PRD §Testing Strategy — Integration tier).

#### 9.3 Prompt-Injection Guard (PRD §Security & Prompt-Injection Defense)

A **pre-Supervisor middleware node** that runs on every external input (chat message, scheduled trigger, scraped trend snippet). It composes:

1. **Input sanitisation** — regex blocklist + length caps.
2. **Guardrail LLM** — Llama-Guard-style prompt (or Claude Opus moderation).
3. **Tool-call allow-list** — only registry-declared tools may be invoked downstream.
4. **Scout output sanitisation** — Scout's external content is re-checked before being fed downstream.

---

### 10. Model Routing & LLM Gateway

#### 10.1 Gateway (PRD §Tech Stack)

- **Primary**: native `ChatOpenRouter` (single key, model switching by string).
- **Fallback proxy**: **LiteLLM** — provides cost tagging, fallback chains, budget caps, and provider-agnostic call surface.

```mermaid
flowchart LR
    AG[Agents] --> GW["Model Router<br/>(config/models.yaml)"]
    GW -->|primary| OR[OpenRouter]
    GW -->|"fallback proxy"| LL[LiteLLM]
    OR --> P1[Grok-4]
    OR --> P2["Claude Opus 4-7"]
    OR --> P3["Zhipu GLM-4-Plus / GLM-5.1"]
    OR --> P4[DeepSeek]
    OR --> P5[MiniMax]
    OR --> P6[Gemini]
    LL -.->|"cost tags"| DASH["LiteLLM Cost Dashboard"]
    LL -.->|tracing| LF[Langfuse]
```

#### 10.2 Model Routing Policy (PRD §Core Mechanisms — Model Routing & §Error Handling)

- All routing rules live in `config/models.yaml`, e.g.:
  - `we_chat_draft: "zhipu/glm-4-plus"`
  - `quality_critic: "anthropic/claude-opus-4-7"`
  - `safety_agent: "anthropic/claude-opus-4-7"`
  - `supervisor_fallback: "anthropic/claude-opus-4-7"`
- **High-stakes agents** (Critic, Safety, Supervisor) **prefer Claude Opus** as primary; cost-sensitive agents use the cost-efficient tier.
- **Fallback chain on rate limit / timeout** (PRD verbatim): `Grok-4 → Claude Opus → Zhipu GLM → MiniMax → DeepSeek` with OpenRouter native exponential backoff.
- Pydantic validation failure on agent output ⇒ retry on **DeepSeek** (cheap, fast), up to **3 attempts**, then escalate.
- **Anti-self-eval enforcement (Critic):** The Critic is a high-stakes quality gate and MUST NOT evaluate a draft produced by the same model. At runtime, if `ModelsConfig.agents["critic"].model == ModelsConfig.agents["writer"].model`, the Critic automatically falls back to the next model in its `fallback_chain` (e.g., Grok-4). This ensures true independence — the judge is never the same entity as the creator.

#### 10.3 Cost Model (PRD §NFRs & Cost Model)

| Component | Avg. Cost | Notes |
|-----------|-----------|-------|
| LLM calls (text) | $0.80 | Grok-4 + DeepSeek tiering |
| Images (3) | $1.20 | Grok Imagine |
| Video (1 short) | $4–8 | Grok Imagine / MiniMax fallback |
| **Total** | **$6–12** | Hard cap **$20 per campaign** enforced |

**Enforcement**: LiteLLM tags every call with `campaign_id`; the Supervisor checks live cost before each routing decision and pre-empts to `human` (auto-pause) at the hard cap.

---

### 11. Human Checkpoint & Notifications

#### 11.1 Mechanism (PRD §Core Mechanisms / §Human Checkpoint & Supervisor Resilience)

- **LangGraph `interrupt()`** is the only path between the Safety/Supervisor stage and the Publisher.
- **Notifications** (primary): Telegram, Discord, Slack — push within **<30 s** of checkpoint creation (US-04 acceptance).
- **Email** as fallback if all push channels fail.
- **Timeout escalation** (default): **30 / 60 / 120 min** → **auto-pause + repeated notifications**.
- **No auto-publish, ever.** WeChat drafts always require **explicit user approval** regardless of timeout.
- **Resume**: any thread can be resumed by replying to the notification or via the Streamlit dashboard; the Supervisor re-routes through the YAML rules with `iteration_count["human_editor"]` incremented.

#### 11.2 Checkpoint State Machine

```mermaid
stateDiagram-v2
    [*] --> AwaitingReview: interrupt()
    AwaitingReview --> Notified30: notify@T+0
    Notified30 --> Notified60: timeout 30min, re-notify
    Notified60 --> Notified120: timeout 60min, re-notify
    Notified120 --> Paused: timeout 120min, auto-pause
    AwaitingReview --> Approved: user approves
    AwaitingReview --> Feedback: user replies w/ changes
    Approved --> [*]: route=publisher
    Feedback --> [*]: route=editor (iteration_count.human_editor++)
    Paused --> AwaitingReview: user resumes
```

#### 11.3 UX Touchpoints (linked to PRD US-02 and US-04)

- Streamlit dashboard surfaces: side-by-side draft + visuals, Critic rubric breakdown, Safety flags, partial-section regeneration UX (US-02).
- Notification payload includes a deep link to the resume URL and a one-click **Approve** / **Reject** action.

---

### 12. Content Safety & WeChat Policy

#### 12.1 Content Safety Agent (PRD §Core Mechanisms — New Content Safety Agent)

- Position in graph: **after Critic, before Human Checkpoint** (red-styled node in PRD Mermaid).
- Implementation: **Grok-4 moderation prompt + MiniMax safety tools** (high-stakes preference: **Claude Opus** as primary per PRD §Error Handling).
- Output: `SafetyOutput` (verbatim §6.4) — `passed`, `risk_score` (default threshold **0.7**), `flags`, `wechat_policy_safe`, `recommended_action ∈ {approve, revise, block}`.
- High-risk content is **auto-rejected with user notification** (no auto-publish).

#### 12.2 WeChat Policy Engine (PRD §WeChat Policy Engine)

- Dedicated `WeChatAdaptation.wechat_policy_safe: bool` produced by the Safety Agent.
- Producer: **deterministic YAML rule set** + **Mandarin-specific moderation model** (Zhipu GLM-5.1 + a local CN toxicity classifier, model TBD per §20 Open Questions).
- Rule set is **versioned** under `config/wechat-policy-vX.Y.yaml` and reviewed **quarterly**.
- WeChat publishing path requires **explicit user approval** even if `wechat_policy_safe == true`.

#### 12.3 Decision Matrix (Safety → Routing)

| `safety.passed` | `risk_score` | `recommended_action` | `iteration_count["safety"]` | Supervisor next |
|-----------------|--------------|----------------------|------------------------------|-----------------|
| true | < 0.7 | `approve` | any | `human` (approval) |
| false | < 0.7 | `revise` | < 2 | `editor` |
| false | < 0.7 | `revise` | ≥ 2 | force `block` → `human` |
| false | ≥ 0.7 | `block` | any | `human` (blocked, with reasons) |

---

### 13. Evaluation Hooks (Architectural View)

> The full evaluation methodology lives in inventory doc #13 (Evaluation & Monitoring Plan). This section captures only the architectural hooks the HLD must expose.

#### 13.1 Quality Critic Rubric (PRD §Core Mechanisms — fully weighted)

| Dimension | Weight | Measurement | Target |
|-----------|--------|-------------|--------|
| Engagement Potential | 25 % | LLM judge + historical regression | ≥ 85 |
| Clarity & Readability | 20 % | Flesch-Kincaid + sentence variety | 60–75 |
| Emotional Resonance | 20 % | Sentiment arc analysis | Balanced positive curve |
| Trend/Mood Alignment | 15 % | Cosine similarity to current hot posts | ≥ 0.78 |
| Factual Accuracy | 10 % | Source citation check | 100 % cited |
| Platform Optimization | 5 % | Adaptation completeness | 100 % |
| Visual Synergy | 5 % | CLIP + prompt match (independent VLM secondary) | ≥ 0.85 |

#### 13.2 Calibration & Regression Gates (PRD §Evaluation Strategy)

- **Golden dataset**: `eval/golden_dataset.json` (50 human-labelled pieces).
- **Critic calibration**: Spearman ρ ≥ 0.7 vs. human ratings.
- **Regression gate**: on any model upgrade, the golden set is replayed; ρ < 0.7 ⇒ **block rollout + alert**.
- **Safety Agent**: precision/recall ≥ 0.95 on a 100-example red-team set.
- **Style Consistency Scorer** (authoritative): primary metric is **CLIP cosine ≥ 0.85** (calibrated); secondary is an **independent VLM** (local LLaVA or Grok-4 vision). **Generator self-evaluation is prohibited** (circularity). Calibration set + script: `eval/style_calibration/`.

#### 13.3 Architectural Hooks

```mermaid
flowchart LR
    CI[CI/CD pipeline] --> GS[Replay golden set]
    GS --> M1[Critic ρ vs. human]
    GS --> M2[Safety P/R]
    GS --> M3[CLIP threshold check]
    M1 -- "< 0.7" --> BLOCK["Block rollout + alert"]
    M2 -- "< 0.95" --> BLOCK
    M3 -- "< 0.85" --> BLOCK
    M1 -- ok --> OK["Promote model version"]
    M2 -- ok --> OK
    M3 -- ok --> OK
```

---

### 14. Observability

#### 14.1 Tracing & Telemetry (PRD §Observability / §NFRs)

- **LangGraph tracing** is enabled for every node and tool call.
- Traces are exported to a **self-hosted Langfuse** instance.
- **PII redaction** is applied **before** export (regex + Grok-4 moderation prompt; same redactor as Memory Layer).
- **Trace sampling**: **10 %** in production; 100 % in staging / dev.
- **Cost attribution** via LiteLLM tags (`campaign_id`, `agent`, `model`) propagated into every Langfuse trace.
- **Replay capability** from any LangGraph checkpoint — required for incident analysis and golden-set regression.

#### 14.2 Audit Log

Every Supervisor decision is appended to a structured audit log (JSONL on disk + Langfuse), capturing:

- `thread_id`, `campaign_id`, `timestamp`
- `last_node`, `routing_decision` (full Pydantic dump)
- `iteration_count` snapshot
- Cost-cap status, safety verdict, human action

#### 14.3 Dashboards

| Dashboard | Source | Purpose |
|-----------|--------|---------|
| LangGraph Studio | Local desktop | Live graph visualisation, step-through, edit while paused |
| Langfuse | Self-hosted | Per-trace deep dive, cost, latency, eval scores |
| LiteLLM cost dashboard | LiteLLM proxy | Real-time spend by `campaign_id`; 80 % budget alert; hard-cap enforcement |
| Streamlit | App | User-facing chat + draft preview + checkpoint actions |

---

### 15. Resilience & Failure Modes (PRD §Error Handling & Resilience)

#### 15.1 Failure-Mode → Recovery Mapping

| Failure Mode | Detection | Recovery Strategy | Owner |
|--------------|-----------|-------------------|-------|
| **Invalid agent output** (Pydantic validation fail) | Strict-mode `model_validate()` raises | Auto-retry with **fallback LLM (DeepSeek)** up to **3 times**; log full trace; notify user | Supervisor + node wrapper |
| **LLM rate limit / timeout** | OpenRouter / LiteLLM error code | Exponential backoff (OpenRouter native) + automatic fallback chain `Grok-4 → Claude Opus → Zhipu GLM → MiniMax → DeepSeek`; high-stakes agents prefer Claude Opus first | LLM Gateway |
| **Grok Imagine unavailable** | HTTP error / queue overflow | Fallback to **MiniMax video + cached reference images**; queue + retry every **60 s** | Visual Artist + tool registry |
| **Vector DB / Memory down** | Health-check fail | **Graceful degradation to in-memory cache**; alert user; pause new sessions until restored | Memory subsystem |
| **Human reviewer SLA timeout** | LangGraph interrupt timer | **30 / 60 / 120 min** escalation → **auto-pause + repeated notifications** (Telegram/Discord/Slack + email); WeChat always requires explicit approval | Human Checkpoint subsystem |
| **Publishing failure** (API error) | Publisher tool error | **Rollback draft, retry once**, then save to local **Drafts folder** with full error report | Publisher + tool registry |
| **Supervisor crash mid-workflow** | Process exit / heartbeat loss | **LangGraph persistent checkpointing** allows full subtree re-execution from last stable state | Checkpointer + Supervisor |
| **Cost cap reached** | LiteLLM real-time tag ≥ $20 | Pre-empt to `human` (auto-pause), notify user; user can raise cap or abort | Supervisor |
| **Prompt injection detected** | Pre-Supervisor guard | Reject input; log; notify user | Injection Guard |

#### 15.2 General Patterns

- **Every graph node** wrapped in **LangGraph retry + circuit-breaker**.
- **Every external tool** has a typed mock + a circuit-breaker in `tools/registry.py`.
- The **Supervisor can force partial re-execution** of any subtree by emitting a `RoutingDecision` with `re_invoke_nodes` populated.
- **Idempotency**: Publisher and Memory writes are keyed by `content_id` to make retries safe.

#### 15.3 Resilience Topology

```mermaid
flowchart TD
    subgraph Node[Any Agent Node]
      F[Function] --> RT[Retry policy]
      RT --> CB[Circuit Breaker]
      CB --> VAL[Pydantic strict validate]
    end
    VAL -->|fail| FB["LiteLLM fallback chain"]
    FB -->|exhausted| ESC["Escalate: route=human + auto-pause"]
    VAL -->|ok| OUT["State delta"]
    Node -.->|"all errors"| LF["Langfuse trace"]
    Node -.->|"cost tag"| LL["LiteLLM cost ledger"]
```

---

### 16. Deployment Topology (PRD §Tech Stack & §NFRs)

#### 16.1 Reference Topology — MVP (Phase 1, Docker Compose)

```mermaid
flowchart LR
    subgraph Host["Local workstation or 8-vCPU/16GB VPS"]
      direction TB
      UI["Streamlit UI"] --> APP["pred17ator app<br/>(LangGraph runtime)"]
      APP --> CK[("SqliteSaver checkpoint.db")]
      APP --> CHR[("Chroma volume")]
      APP --> LF["Langfuse self-hosted"]
      APP --> LL["LiteLLM proxy"]
    end
    APP -->|HTTPS| OR[OpenRouter]
    APP -->|HTTPS| GI["Grok Imagine"]
    APP -->|HTTPS| MM[MiniMax]
    APP -->|HTTPS| MED["Medium / WeChat / X APIs"]
    APP --> NOT["Telegram / Discord / Slack / Email"]
    CHR --> BK[("./backups")]
```

**Docker Compose services:** `app`, `streamlit`, `chroma`, `langfuse`, `litellm`, `cron-backup`. Health-checks gate startup ordering.

#### 16.2 Reference Topology — Scaled (Phase 3, optional Kubernetes)

```mermaid
flowchart LR
    subgraph K8s["Kubernetes cluster"]
      ING["Ingress / TLS"] --> UIK["Streamlit Deployment"]
      ING --> APIK["App Deployment (HPA)"]
      APIK --> PG[("Postgres checkpointer")]
      APIK --> CHRK[("Chroma StatefulSet → Pinecone migration optional")]
      APIK --> LFK[Langfuse]
      APIK --> LLK[LiteLLM]
    end
    APIK --> EXT["External LLM / publishing APIs"]
```

#### 16.3 Sizing & Capacity

- **MVP target**: 8 vCPU / 16 GB RAM / 100 GB disk; supports up to **5 concurrent sessions** and **20 pieces/day** (PRD §NFRs).
- **Scale trigger**: > 50 daily runs ⇒ migrate checkpointer to Postgres, switch UI/app to K8s; revisit Pinecone (§20 Open Questions).

---

### 17. Security Architecture (PRD §Security & Prompt-Injection Defense / §NFRs)

#### 17.1 Defence-in-Depth Layers

```mermaid
flowchart TD
    L1["L1 Input Sanitisation<br/>regex + length caps"] --> L2["L2 Guardrail LLM<br/>Llama-Guard / Claude Opus moderation"]
    L2 --> L3["L3 Tool-Call Allow-list<br/>tools/registry.py whitelist"]
    L3 --> L4["L4 Pydantic Strict Mode<br/>extra=forbid, frozen"]
    L4 --> L5["L5 Content Safety Agent<br/>pre-Publisher gate"]
    L5 --> L6["L6 Human Checkpoint<br/>no auto-publish"]
    L6 --> L7["L7 PII Redaction<br/>Memory + Langfuse export"]
```

#### 17.2 Data Residency & Secrets

- **Data residency** (rephrased per PRD): "*No persistent storage of user content outside user-controlled infrastructure; all model inference uses third-party APIs under their respective DPAs.*"
- **Secrets**: API keys encrypted at rest via **Docker secrets / Doppler / Vault**; `.env` is git-ignored; secrets never logged.
- **Langfuse** is self-hosted; traces are PII-redacted before export.

#### 17.3 WeChat-Specific Path

- Mandatory human approval (independent of `wechat_policy_safe`).
- Mandarin moderation (Zhipu GLM-5.1 + local CN classifier).
- Quarterly review of `config/wechat-policy-vX.Y.yaml`.

---

### 18. Configuration & Versioning (PRD §Configuration Versioning)

- All prompts, routing rules, and thresholds live under **`config/`** (YAML).
- Git-tracked; **`.gitignore` for secrets only**.
- **`CHANGELOG-config.md`** required for every change.
- **Semantic versioning** for files (e.g., `routing-v1.2.yaml`, `wechat-policy-v1.0.yaml`).
- Loaded at startup with schema validation; mis-versioned configs **fail-fast** on boot.

| File | Purpose | Owner |
|------|---------|-------|
| `config/routing-v1.0.yaml` | Supervisor rule engine | Lead Engineer |
| `config/models.yaml` | Per-agent model assignments + fallback chain | Lead Engineer |
| `config/thresholds.yaml` | Critic targets, CLIP threshold, safety risk threshold | Architect |
| `config/wechat-policy-v1.0.yaml` | WeChat deterministic rule set | Security Lead |
| `config/safety-cn.yaml` | CN toxicity classifier wiring (placeholder per §20) | Security Lead |
| `prompts/v1.0/**` | Per-agent prompt templates | Prompt Engineer |
| `eval/golden_dataset.json` | Critic / Safety calibration data | Data Scientist |

---

### 19. Phased Delivery View (PRD §Implementation Phases)

#### 19.1 Phase Matrix

| Phase | Duration | Agents Active | Tools / Subsystems | Out-of-Scope |
|-------|----------|---------------|--------------------|--------------|
| **Phase 1 — Core Text Pipeline (MVP)** | 4–6 weeks | Supervisor, Scout, Topic Selector, Researcher, Writer, Editor, Critic, Publisher | Chroma + backup, Streamlit, Telegram/Discord/Slack push, LangGraph + LangGraph Studio, LiteLLM, OpenRouter, Langfuse | Visual Artist, Content Safety Agent, Performance Analyst, multi-platform |
| **Phase 2 — Visuals + Multi-Platform** | +3–4 weeks | + **Visual Artist**, + **Content Safety Agent** | + Grok Imagine, MiniMax fallback, CLIP scorer, WeChat policy engine, all three publishing adapters | Performance Analyst, K8s |
| **Phase 3 — Analytics Loop & Advanced** | +3–4 weeks | + **Performance Analyst** | + Platform analytics adapters, scheduled trend scans, optional **Kubernetes** scaling | — |

#### 19.2 Phase-1 Acceptance (architectural)

- Graph compiles in LangGraph Studio with 7 nodes wired through hub-and-spoke Supervisor.
- All Pydantic contracts strict-validated end-to-end on the happy path.
- Bounded cycle proven (Editor ↔ Critic exits at iteration 3 on stuck draft).
- Human Checkpoint blocks all publishing; notifications delivered <30 s.
- Chroma backup + restore demonstrated.
- Langfuse trace + LiteLLM cost dashboard visible for a real run.

---

### 20. Open Architectural Questions (PRD §Open Questions)

> Tracked here so they don't block Phase 1 but are not lost. Each will be resolved by an ADR (inventory doc #10).

| # | Question | Trigger to Resolve | Default Until Resolved |
|---|----------|--------------------|------------------------|
| OQ-1 | Final video provider mix — **Grok Imagine vs. MiniMax** pricing/quality | After Phase 2 spike | Grok Imagine primary, MiniMax fallback |
| OQ-2 | Specific **CN toxicity classifier** model | Before Phase 2 GA | Placeholder in `config/safety-cn.yaml` |
| OQ-3 | **Video latency budget** — async "notify when ready" UX if provider queues are deep | End of Phase 2 | Synchronous; 8-min stretch goal honoured opportunistically |
| OQ-4 | **Pinecone migration trigger** (collection size / QPS) | When daily runs > 30 | Stay on Chroma; export-ready JSON dumps weekly |

---

### Appendix A — Glossary

| Term | Definition |
|------|------------|
| **Agent / Node** | A LangGraph node implemented as a pure function `(GraphState) → Partial[GraphState]`. |
| **GraphState** | The single TypedDict checkpointed by LangGraph (see §6.1). |
| **Iteration counter** | Integer in `iteration_count` mutated only by the Supervisor; bounds cycles (§7.2). |
| **High-stakes agent** | Critic, Safety, Supervisor — prefer Claude Opus per PRD. |
| **Hub-and-spoke** | Supervisor as sole router; nodes always return through it. |
| **Frozen Pydantic** | `ConfigDict(frozen=True, extra="forbid", strict=True)` — used on all artefact models. |
| **Ephemeral state** | Tool cache, in-flight futures — explicitly excluded from checkpointer. |

### Appendix B — Traceability Matrix (PRD ⇄ HLD)

| PRD Section | HLD Section |
|-------------|-------------|
| Executive Summary & Vision | §1 |
| Original 7 Requirements | §3.1, §4.1 |
| User Stories (US-01…05) | §3.3, §11.3, §13.1 |
| High-Level Architecture (Mermaid) | §5.1 |
| Cycle Bounds | §7.2 |
| Prompt Strategy & Library | §9.1 |
| Agent Tool Registry | §9.2 |
| Memory Layer – Full Specification | §8 |
| Supervisor Design – Deterministic Router | §7.1, §7.3 |
| Evaluation Strategy | §13 |
| NFRs & Cost Model | §3.2, §10.3, §15, §16 |
| Security & Prompt-Injection Defense | §9.3, §17 |
| WeChat Policy Engine | §12.2 |
| Observability | §14 |
| Testing Strategy | §6.2, §13.3 |
| Data Models & Schemas | §6 |
| Core Mechanisms | §7, §9, §10, §11, §12 |
| Tech Stack & Dependencies | §10, §16 |
| Configuration Versioning | §18 |
| Human Checkpoint & Supervisor Resilience | §11, §15 |
| Error Handling & Resilience | §15 |
| Implementation Phases | §19 |
| Open Questions | §20 |

<!-- End of HLD v1.0 -->

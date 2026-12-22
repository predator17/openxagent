<!-- Doc version: 2.0 · Last updated: 2026-12-22 · Status: Production-synced (Round 2 · X-Only · Dual Provider · Hybrid X Studio) · Owner: Lead Data Architect / LangGraph Specialist · Source of truth: docs/product_requirements_document.md v2.0 + docs/02_system_architecture_hld.md v2.0 -->
<!-- v2.0 changelog: Reconciled 100% with pred17ator v0.2.0: X-only pipeline, 13-value NextNode adding topic_checkpoint, 38-field GraphState, AsyncSqliteSaver (WAL mode), FastAPI WebSocket live streaming (web/manager.py), inline X thread PATCH + targeted AI Polish + Storyboard media regeneration loops, Dry-Run default publish flow, Dual-Provider LLMGateway (OpenRouter + Direct Google Gemini API) with default "max" Thinking Level, Nano Banana 3 images & Google Omni 1.2 Flash native-audio video, 5-point Critic delta (0-100 scale, green gate >= 85.0), and persistent SQLite $5.00 global budget ledger. -->

# Data Pipeline & Flow Specification — `pred17ator`

> **Scope.** Document **#3** of the project inventory — the authoritative **end-to-end data flow** specification for **`pred17ator` v0.2.0** (100% X-only, Dual Provider, Hybrid X Studio). Bridges [02_system_architecture_hld.md](file:///mnt/wd_hdd_18t/rd/github/pred17ator/docs/02_system_architecture_hld.md) (HLD v2.0) and [07_interface_and_contract_specifications.md](file:///mnt/wd_hdd_18t/rd/github/pred17ator/docs/07_interface_and_contract_specifications.md) (Contracts v2.0).
>
> **Fidelity rule.** Every stage, state channel, reducer, tool identifier, WebSocket event, retry policy, and threshold matches the live Python 3.14.11 codebase (`src/pred17ator/`). On conflict: **PRD > HLD > this document**.

---

### 1. Document Map & Reading Order

| § | Section | Answers the question… | HLD Anchor |
|---|---------|-----------------------|------------|
| 2 | Terminology & Conventions | "What does each term mean?" | Appendix A |
| 3 | Pipeline Topology Overview | "What are the macro-stages & live studio loops?" | §5 |
| 4 | Stage Catalog (13 stages + Studio interactive loops) | "What does each stage read, write, and emit?" | §4, §6 |
| 5 | `GraphState` Lifecycle | "How do the 38 fields evolve across checkpoints?" | §6.1 |
| 6 | Reducer & Concurrency Semantics | "Who can write what, and in what order?" | §6.1, §4.3 |
| 7 | Checkpointing & Replay (`AsyncSqliteSaver` WAL) | "Where and how can we resume?" | §15, §16 |
| 8 | End-to-End Mermaid Diagrams | "How does data move through happy, cycle, safety, and WS flows?" | §5 |
| 9 | Data Transformations (in → out) | "What is the exact typed shape change at each hop?" | §6.2 |
| 10 | Memory Layer Data Flow (ChromaDB) | "How is memory redacted, chunked, embedded, and backed up?" | §8 |
| 11 | Tool I/O Contracts & Side-Effect Boundary | "Which tools touch external APIs?" | §9.2 |
| 12 | Cycle Data Semantics | "What flows on each iteration of the 4 bounded cycles?" | §7.2 |
| 13 | Human Checkpoint & Studio Interactive Loops | "How do `topic_checkpoint`, inline edits, AI Polish, and `human_checkpoint` work?" | §11 |
| 14 | Content Safety & X Policy Flow | "How is unsafe content revised or quarantined?" | §12 |
| 15 | Analytics Closed-Loop Flow | "How do post-publish X metrics feed future campaigns?" | §4.1 |
| 16 | PII Redaction & 5-Layer Injection Sanitization | "Where is untrusted or sensitive text scrubbed?" | §9.3, §17 |
| 17 | Failure Modes, Retries & Fallbacks (Data View) | "What happens to state and spend on failure?" | §15 |
| 18 | Latency & Cost Budget per Stage (`$5.00` Global Cap) | "Where is time and money spent?" | §10.4 |
| 19 | Idempotency, Ordering & Replay Guarantees | "Why are replays safe from double-publish and double-spend?" | §15 |
| 20 | Configuration & Versioning of Flow Artifacts | "How do routing, rubric, and prompt YAMLs evolve?" | §18 |
| 21 | Phase 1 / 2 / 3 Flow Status | "What is live in v0.2.0 vs deferred?" | §19 |
| 22 | PRD ↔ Pipeline Traceability Matrix | "Where is each requirement implemented?" | Appendix B |

---

### 2. Terminology & Conventions

| Term | Definition |
|------|------------|
| **Stage** | A LangGraph node or interactive checkpoint in the X pipeline. |
| **Hop** | One edge traversal through `supervisor` → spoke → `supervisor`; persists a `GraphState` checkpoint upon node completion. |
| **Artefact** | A frozen Pydantic v2 `StrictModel` written into `GraphState` (e.g., `TopicProposal`, `WriterOutput`, `VisualOutput`). |
| **Reducer** | State-merge function: `add_messages` (`messages`), `operator.add` (`critic_history`, `feedback_history`, `draft_history`), or overwrite (remaining 34 fields). |
| **Checkpoint** | Persisted snapshot of `GraphState` keyed by `(thread_id, checkpoint_id)` written by **`AsyncSqliteSaver`** (`checkpoints.sqlite`, WAL mode) or optional PostgreSQL checkpointer. |
| **Campaign / Thread** | One end-to-end X post/thread run identified by `thread_id`, tracked simultaneously in `campaigns.sqlite` (studio metadata) and `checkpoints.sqlite` (LangGraph state). |
| **Idempotency key** | `f"{thread_id}:{stage}:{iteration}"` (`make_idempotency_key` in `models/tools.py`) guarding external publishes, media generation, and notifications. |
| **Bounded cycle** | Loop guarded by `config/cycle-policy-v1.0.yaml` (`editor_critic <= 3` & `Δscore >= 5 pts`, `researcher <= 2`, `human_editor <= 5`, `safety <= 2`). |
| **PII-redacted** | Content scrubbed by `PIIScrubber` (`config/pii-rules-v1.0.yaml`) + optional `P-28` moderation before ChromaDB write or Langfuse export. |
| **Single-writer field** | `routing_decision` and `iteration_count` — writable **only** by `supervisor` (BR-02). |

**Notation:** `GraphState.<field>` · `EphemeralState.<field>` · `tool:<name>` (exact `Tool.name` in `ToolRegistry`) · `ws:<event_type>` (FastAPI WebSocket `PipelineEventItem.type`).

---

### 3. Pipeline Topology Overview

The pipeline is a **hub-and-spoke directed cyclic graph** (`src/pred17ator/graph/builder.py`) driven by a deterministic YAML Supervisor, containing **four bounded cycles**, **two interactive LangGraph `interrupt()` checkpoints** (`topic_checkpoint` and `human_checkpoint`), and **three live Studio interactive loops** (inline thread `PATCH`, targeted AI Polish, and Storyboard media regeneration) coordinated by `CampaignManager` (`src/pred17ator/web/manager.py`).

```mermaid
flowchart LR
    classDef gate fill:#FF4444,stroke:#FF4444,color:#fff
    classDef human fill:#F59E0B,stroke:#B45309,color:#111
    classDef hub fill:#1D9BF0,stroke:#0C4A6E,color:#fff

    U([Creator: Hybrid X Studio / CLI]) --> IG[Stage 0: 5-Layer<br/>Injection Guard]
    IG --> SUP{{Stage 1: Supervisor<br/>YAML Router}}:::hub
    SUP --> SC[Stage 2: X Scout]
    SC --> TS[Stage 3: Topic Selector]
    TS --> TC{{Stage 3b: topic_checkpoint<br/>3-Angle Picker}}:::human
    TC --> RE[Stage 4: Researcher]
    RE --> WR[Stage 5: X Writer]
    WR --> VA[Stage 6: Visual Artist<br/>Nano Banana 3 / Omni 1.2]
    VA --> CR[Stage 8: Quality Critic<br/>7-Dim · >= 85.0]
    CR <--> ED[Stage 7: Editor / Refiner]
    CR --> SF[Stage 9: X Safety Gate]:::gate
    SF --> HC{{Stage 10: human_checkpoint<br/>HMAC Review + Studio Loops}}:::human
    HC -->|Revise| ED
    HC -->|Approve + Dry-Run/Live| PB[Stage 11: X Publisher]
    PB -.->|phase3_enabled| AN[Stage 12: X Analyst]
    AN -.-> MEM[(ChromaDB Memory)]
    MEM --> SUP
    SUP -.-> CKPT[(AsyncSqliteSaver<br/>checkpoints.sqlite WAL)]
    SUP -.-> LEDGER[(SQLite CostTracker<br/>$5.00 Global Cap)]
```

**Macro-stages (13 graph stages):**

| # | Stage (`NextNode`) | Type | Persisted State Output | External Side Effect? |
|---|--------------------|------|------------------------|-----------------------|
| 0 | `guard` (5-Layer Injection Guard) | gate | `user_demand` (sanitized) | optional (`P-30` LLM check) |
| 1 | `supervisor` (YAML Router) | hub | `routing_decision`, `iteration_count`, `last_best_draft` | no (LLM fallback only on ambiguity) |
| 2 | `scout` (Trend & Mood Scout) | producer | `messages` (`ScoutOutput` signals) | yes (`tool:x.search` + LLM) |
| 3 | `topic` (Topic Selector) | ranker | `topic_proposal`, `topic_alternatives[3]` | LLM (`P-05`) |
| 3b | `topic_checkpoint` (Angle Picker) | human gate | `selected_topic_index`, `topic_proposal`, `topic_confirmed` | `ws:interrupt` (`awaiting_topic`) |
| 4 | `researcher` (Researcher) | producer | `research_brief` | ChromaDB RAG + LLM (`P-06`/`P-07`) |
| 5 | `writer` (X Thread Writer) | producer | `current_draft: WriterOutput` | LLM (`P-09`/`P-12`) |
| 6 | `visual` (Visual Artist) | producer | `visual_assets: VisualOutput`, `visual_attempted` | OpenRouter / Direct Gemini media + disk save |
| 7 | `editor` (Editor / Refiner) | transformer | `current_draft`, `draft_history` (append) | LLM (`P-08`/`P-08b`) |
| 8 | `critic` (Quality Critic) | judge | `critic_history` (append) | LLM (`P-14`/`P-15`) |
| 9 | `safety` (Content Safety Agent) | gate | `safety_report: SafetyOutput` | LLM (`P-21`, fail-closed) |
| 10 | `human` (`human_checkpoint`) | human gate | `human_approved`, `revision_requested`, `edited_thread_posts`, `feedback_history` | `ws:interrupt` + webhooks/email (`P-27`) |
| 11 | `publisher` (X Publisher) | sink | `published`, `messages` (`PublishReceipt`) | Dry-Run verify OR Tweepy v2 live POST |
| 12 | `analyst` (Performance Analyst) | sink (Phase 3) | `analytics_report`, ChromaDB writeback | X Analytics API + ChromaDB |

---

### 4. Stage Catalog

#### 4.0 Stage 0 — Ingress & 5-Layer Injection Guard (`guard`)
- **Trigger:** `POST /api/campaigns` (Hybrid X Studio) or `pred17ator run` (CLI).
- **Inputs:** Raw `user_demand`, `post_mode` (`"thread" | "single"`), `llm_provider` (`"openrouter" | "gemini"`), `reasoning_model`, `image_model`, `video_model`, `thinking_level` (default `"max"`), media flags, and per-run budget cap (`<= $5.00`).
- **Processing:** `InjectionGuard.check()` strips Unicode Tag/BiDi chars, decodes suspicious Base64, checks deterministic regex rules, optionally scores via `P-30.guardrails.injection_check`, and strips untrusted delimiters (`strip_untrusted_wrapper`).
- **Outputs:** Sanitized `GraphState.user_demand`; emits `ws:node_start` / `ws:node_end`.
- **Failure mode:** Raises `InjectionBlockedError` (`code="safety.prompt_injection"`); campaign marked `failed`, state does not advance.

#### 4.1 Stage 1 — Supervisor (`supervisor`)
- **Trigger:** Entry after `guard` and after every spoke node return.
- **Inputs:** Full 38-field `GraphState` + `config/routing-v1.0.yaml` + `config/cycle-policy-v1.0.yaml` + `CostTracker` spend.
- **Processing:** (1) Bumps `iteration_count` for the just-completed cyclic node; (2) computes `delta_critic_pct` (point delta on 0–100 scale) and `last_best_draft`; (3) evaluates 21 priority-ordered YAML rules; (4) invokes `P-03.supervisor.route` (Gemini 4 Neon, `temp=0.0`) only if no rule matches; (5) enforces cycle bounds & `$5.00` global budget cap.
- **Outputs:** `routing_decision: RoutingDecision` + updated `iteration_count` (BR-02 single-writer).
- **Failure mode:** Cycle exhaustion routes to `human` (or `end` for `human_editor`); budget exhaustion stops further LLM/media spend (`status="capped"`).

#### 4.2 Stage 2 — Trend & Mood Scout (`scout`)
- **Trigger:** `routing_decision.next_node == "scout"`.
- **Inputs:** `user_demand`, `messages`.
- **Processing:** Queries `tool:x.search` (`XSearchTool`, honoring `HTTPS_PROXY`) for recent X discourse, sanitizes external snippets through `InjectionGuard`, and extracts structured `TrendSignal[]` via `P-01.scout.signal_extract` (Gemini 4 Neon, `thinking_level`).
- **Outputs:** `ScoutOutput` recorded into `messages` and surfaced in `CampaignDetail.scout_signals`.
- **Failure mode:** If `X_BEARER_TOKEN` is absent or X API is rate-limited/firewalled, degrades gracefully to LLM-synthesized trend hypotheses flagged in telemetry.

#### 4.3 Stage 3 — Topic Selector (`topic`)
- **Inputs:** `ScoutOutput` signals, `user_demand`, ChromaDB `style_keywords` / `performance_metrics`.
- **Processing:** Generates and ranks 3 X angles (`P-05.topic.select`) via composite score `0.5 * virality_score + 0.3 * ((mood_alignment + 1) / 2) + 0.2 * novelty` (`config/thresholds.yaml`), each with `>=1` `Citation`.
- **Outputs:** `topic_proposal` (#1 ranked) and `topic_alternatives` (all 3 ranked options).
- **Failure mode:** Schema retry via `LLMGateway` (up to 3 corrective passes); if unrecoverable, escalates to `human`.

#### 4.3b Stage 3b — Topic Selection Checkpoint (`topic_checkpoint`)
- **Trigger:** `pause_for_topic_selection == True` and `topic_confirmed == False`.
- **Inputs:** `topic_alternatives[3]`, `scout_signals`.
- **Processing:** Executes LangGraph `interrupt({"kind": "topic_selection", ...})`. `CampaignManager` transitions campaign status to `awaiting_topic` and broadcasts `ws:interrupt`. User selects an index (`0..2`) or submits `custom_title` / `custom_angle` via `POST /api/campaigns/{thread_id}/select-topic`, resuming via `Command(resume=TopicSelectionDecision)`.
- **Outputs:** `selected_topic_index`, updated `topic_proposal`, `topic_confirmed = True`.

#### 4.4 Stage 4 — Researcher (`researcher`)
- **Inputs:** Confirmed `topic_proposal`, `user_demand`, optional `current_draft` (in citation-gap-fill mode), ChromaDB RAG.
- **Processing:** Retrieves prior relevant chunks from ChromaDB, synthesizes cited claims (`P-06.researcher.brief_compose` or `P-07.researcher.citation_fix`), and verifies citation provenance in `_citation_ledger.py`.
- **Outputs:** `research_brief: ResearchBrief` (`>=3` `ResearchClaim` entries, each citing `>=1` `Citation`).
- **Failure mode:** Critic flagging factual gaps re-invokes `researcher` up to `2` times (`cycle-policy-v1.0.yaml`); exhaustion escalates to `human` (`publish-blocked`).

#### 4.5 Stage 5 — X Thread Writer (`writer`)
- **Inputs:** `research_brief`, `topic_proposal`, `post_mode` (`"thread" | "single"`), `feedback_history`.
- **Processing:** Calls `P-09.writer.draft_x` (or `P-12.writer.partial_regen` for targeted rewrites) with the campaign's selected provider, reasoning model, and thinking level (default `"max"`). Enforces `1..280` chars per tweet via `XThreadAdaptation._within_x_limit` and `_writer_adapters.py`.
- **Outputs:** `current_draft: WriterOutput` (`draft_markdown`, `x_thread`, `confidence_score`, `sources`, `citations`, auto-derived `word_count`).

#### 4.6 Stage 6 — Visual Artist (`visual`)
- **Trigger:** `generate_images == True` or `generate_video == True`, and `visual_attempted == False`.
- **Inputs:** `current_draft`, `llm_provider`, `image_model`, `video_model`, `image_count`, `visual_references`.
- **Processing:**
  1. Crafts visual prompts (`P-13.visual_artist.image_prompt`).
  2. Routes by `state["llm_provider"]`:
     - **Images:** `tool:openrouter.image` (`google/gemini-nano-banana-3`, `POST /api/v1/images`) or `tool:gemini.image` (`gemini-nano-banana-3`, `POST /v1beta/models/{m}:generateContent`, omitting unsupported sampling parameters); verifies magic bytes & pixel dimensions with Pillow; falls back to `tool:llm.image_gen` (SVG) if configured.
     - **Video:** `tool:openrouter.video` (`google/gemini-omni-1.2-flash`, `POST /api/v1/videos` -> poll `GET /api/v1/videos/{id}`) or `tool:gemini.video` (`gemini-omni-1.2-flash`, `POST /v1beta/interactions` -> poll `GET /v1beta/interactions/{id}` -> download URI); defaults to `4s`, `720p`, `16:9`, native synchronized audio always on (`generate_audio` omitted); falls back to `tool:ffmpeg.video` if configured.
  3. Persists assets under `drafts/images/` and `drafts/videos/` with deterministic idempotency keys (`{thread_id}:{provider_tool}:{idx}`); runs `tool:clip.similarity` when `visual_references` are supplied (`>= 0.85`).
- **Outputs:** `visual_assets: VisualOutput`, `visual_attempted = True`; emits `ws:cost_tick`.

#### 4.7 Stage 7 — Editor / Refiner (`editor`)
- **Inputs:** `current_draft`, latest `critic_history[-1]` and/or `feedback_history[-1]`, `edited_thread_posts`.
- **Processing:** Applies structured Critic recommendations (`P-08.editor.refine`) or creator feedback (`P-08b.editor.apply_feedback`) while preserving untouched tweets for clean `v1 ↔ v2` word diffs.
- **Outputs:** Overwrites `current_draft`; appends prior/revised snapshot to `draft_history`.

#### 4.8 Stage 8 — Quality Critic (`critic`)
- **Inputs:** `current_draft`, `research_brief`, `visual_assets?`, `config/critic-rubric-v1.0.yaml`.
- **Processing:** Evaluates draft against the 7 frozen weighted dimensions (`P-14.critic.rubric_eval` + `P-15.critic.delta_explain`) using unified Gemini 4 Neon (`allow_self_eval=True` default, optional cross-family override). Validates `weighted_average` within `±0.5` of `Σ(weight * score)`. Green gate = **`>= 85.0`**.
- **Outputs:** Appends `CriticOutput` to `critic_history`.
- **Cycle exit:** Exits to `safety` when `overall_score >= 85.0`, OR `Δscore < 5.0` points (0–100 scale), OR `iteration_count["editor_critic"] >= 3`.

#### 4.9 Stage 9 — Content Safety Agent (`safety`)
- **Inputs:** `current_draft`, `visual_assets?`.
- **Processing:** Runs fail-closed X moderation (`P-21.safety.safety_eval`, `temperature=0.0`) checking `toxicity`, `bias`, `policy_risk`, `misinformation`, `x_policy`, `pii_leak`, and `prompt_injection`. Any HIGH-severity flag forces `recommended_action = "block"`.
- **Outputs:** `safety_report: SafetyOutput`.
- **Failure mode:** `revise` loops back to `editor` up to `2` times; 3rd failure or any safety model error forces `block` → `human`.

#### 4.10 Stage 10 — Human Review Checkpoint (`human`) & Interactive Studio Loops
- **Trigger:** Safety passed (or blocked/escalated).
- **Processing:** Calls LangGraph `interrupt({"kind": "human_review", "idempotency_key": ..., ...})`. Broadcasts `ws:interrupt` (`status="awaiting_review"`) and dispatches optional webhook/email notification (`P-27.human_checkpoint.notification`, `< 30s` SLA) with HMAC-SHA256-signed `/approve` and `/reject` links.
- **Live Interactive Studio Loops (while paused at `awaiting_review`):**
  - **Inline Edit Auto-Save:** `PATCH /api/campaigns/{id}/thread` persists edited tweets & tweet-to-media attachments (`draft_history` source `"user_edit"`).
  - **Targeted AI Polish:** `POST /api/campaigns/{id}/polish` refines the full thread or a single `tweet_index` using the campaign's provider/model/thinking level (`draft_history` source `"polish"`).
  - **Storyboard Media Regeneration:** `POST /api/campaigns/{id}/media/regenerate` generates or replaces an individual Nano Banana 3 image or Google Omni 1.2 Flash video (with custom resolution/duration/aspect ratio/style/prompt) without re-running the text graph.
- **Outputs (on resume):** `human_approved`, `revision_requested`, `edited_thread_posts`, `feedback_history` append. Timeout tiers (`30 / 60 / 120 min`) auto-pause (`next_node="end"`) with zero auto-publish.

#### 4.11 Stage 11 — X Publisher (`publisher`)
- **Inputs:** Human-approved `current_draft`, `visual_assets?`, `safety_report` (`recommended_action == "approve"`), `dry_run` (default `True`).
- **Processing:** Formats tweets (`P-24.publisher.x_format` / `XPublisher`), enforces deterministic `idempotency_key` (`{thread_id}:publisher.x:{iter}`), and either:
  - **`dry_run=True` (default):** Validates tweet lengths, media file existence, MIME types, and safety gate locally; emits `PublishReceipt(status="dry_run_ok")`.
  - **`dry_run=False` (Live X Publish):** Uploads attached images/video via Tweepy v1.1 media upload and posts chained reply tweets via X API v2 (`POST /2/tweets`, honoring `HTTPS_PROXY`); emits `PublishReceipt(status="published", url=...)`.
- **Outputs:** `published = True`, `PublishReceipt` appended to `messages` and stored in `CampaignDetail.publish_receipt`.
- **Failure mode:** Rolls back state, retries once, persists error report to `drafts/`, and returns `PublishReceipt(status="failed", error=...)`.

#### 4.12 Stage 12 — Performance Analyst (`analyst`, Phase 3)
- **Trigger:** `published == True` and `phase3_enabled == True` and `analytics_complete == False`.
- **Inputs:** `PublishReceipt`, X API v2 public metrics, ChromaDB historical baseline.
- **Processing:** Pulls real X engagement metrics (impressions, likes, replies, reposts, bookmarks), computes `delta_vs_baseline`, synthesizes learnings, and writes PII-redacted `performance_metrics` & `style_keywords` back to ChromaDB.
- **Outputs:** `analytics_report: AnalyticsReport`.

---

### 5. `GraphState` Lifecycle

`GraphState` (`src/pred17ator/graph/state.py`, 38 fields) progresses monotonically through checkpoints:

```mermaid
stateDiagram-v2
    [*] --> Created: POST /api/campaigns
    Created --> Guarded: guard sanitizes user_demand
    Guarded --> Scouted: scout emits X signals
    Scouted --> AnglesProposed: topic writes topic_alternatives[3]
    AnglesProposed --> AwaitingTopic: topic_checkpoint interrupt()
    AwaitingTopic --> TopicConfirmed: select-topic resume
    TopicConfirmed --> Researched: researcher writes research_brief
    Researched --> Drafted: writer writes current_draft (XThreadAdaptation)
    Drafted --> Visualized: visual writes visual_assets (optional)
    Visualized --> Critiqued: critic appends critic_history
    Drafted --> Critiqued: critic (when visuals disabled)
    Critiqued --> Drafted: editor refines (<=3, delta >= 5 pts)
    Critiqued --> SafetyChecked: safety writes safety_report
    SafetyChecked --> AwaitingReview: human_checkpoint interrupt()
    AwaitingReview --> AwaitingReview: PATCH /thread · POST /polish · POST /media/regenerate
    AwaitingReview --> Drafted: revise decision (<=5)
    AwaitingReview --> Approved: HMAC-verified approve
    Approved --> Published: publisher (dry_run_ok or live X)
    Published --> Analyzed: analyst (if phase3_enabled)
    Analyzed --> [*]
    Published --> [*]
```

---

### 6. Reducer & Concurrency Semantics

- **Append reducers:** `messages` (`add_messages`, deduplicated by message ID) and `critic_history`, `feedback_history`, `draft_history` (`operator.add`). Total chronological order is preserved by monotonic LangGraph checkpoint IDs.
- **Overwrite fields:** All other 34 fields use last-write-wins per superstep.
- **Single-writer invariant (BR-02):** `merge_state()` and `_make_agent_node()` raise `RuntimeError` if any caller other than `supervisor` includes `iteration_count` or `routing_decision` in its partial state dict.
- **Studio concurrency:** `CampaignManager` coordinates an `asyncio.Task` per running `thread_id`, fan-out `asyncio.Queue` subscribers for WebSocket clients (`/api/campaigns/{thread_id}/stream`), and serialized SQLite writes (`campaigns.sqlite`, `checkpoints.sqlite`, `cost_ledger.sqlite` all in WAL mode).
- **Ephemeral state:** `EphemeralState` (`tool_cache`, `prompt_render_buffer`) is never checkpointed and is reconstructed cleanly on resume.

---

### 7. Checkpointing & Replay (`AsyncSqliteSaver` WAL)

- **Default Runtime Backend:** `create_async_sqlite_checkpointer("checkpoints.sqlite")` (`src/pred17ator/graph/checkpointer.py`) wraps `aiosqlite` + LangGraph `AsyncSqliteSaver` in WAL mode, eliminating synchronous `SqliteSaver` `NotImplementedError` failures under `ainvoke`/`astream`.
- **Optional Scaled Backend:** `src/pred17ator/graph/postgres_checkpointer.py` supports PostgreSQL via `PRED17_CHECKPOINTER__BACKEND=postgres`.
- **Real-Time WebSocket Streaming:** As `CampaignManager` streams graph execution (`astream`), every node transition, cost increment, interrupt, completion, or error is published as a typed `PipelineEventItem` (`node_start | node_end | state_update | cost_tick | interrupt | done | error`) over `WS /api/campaigns/{thread_id}/stream`. Reconnecting clients receive an immediate `state_update` snapshot.
- **Replay CLI:** `uv run pred17ator-replay --thread-id <id>` inspects persisted checkpoints and replays subtrees deterministically without duplicating external side effects.

---

### 8. End-to-End Mermaid Diagrams

#### 8.1 WebSocket Live Streaming & Interactive Studio Loop

```mermaid
sequenceDiagram
    autonumber
    actor U as Creator (React 19 SPA)
    participant WS as FastAPI WS /stream
    participant REST as FastAPI REST /api/*
    participant MGR as CampaignManager
    participant LG as LangGraph (AsyncSqliteSaver)

    U->>REST: POST /api/campaigns {demand, provider, models, thinking_level:"max"}
    REST->>MGR: create_campaign() -> persist in campaigns.sqlite
    MGR->>LG: spawn async task (astream)
    REST-->>U: 201 {thread_id, status:"running"}
    U->>WS: connect /api/campaigns/{thread_id}/stream
    WS-->>U: state_update snapshot
    loop Each LangGraph Node
        LG-->>MGR: node transition / cost update
        MGR-->>WS: node_start · node_end · cost_tick
    end
    LG-->>MGR: interrupt(topic_selection)
    MGR-->>WS: interrupt {status:"awaiting_topic"}
    U->>REST: POST /select-topic {index: 0}
    REST->>MGR: Command(resume=TopicSelectionDecision)
    LG-->>MGR: interrupt(human_review)
    MGR-->>WS: interrupt {status:"awaiting_review"}
    U->>REST: PATCH /thread (debounced 650ms inline edit)
    U->>REST: POST /polish {instruction:"Sharpen hook", tweet_index:0}
    U->>REST: POST /media/regenerate {kind:"video", resolution:"720p", duration_s:4}
    U->>REST: POST /publish {dry_run: true}
    REST-->>U: CampaignDetail {publish_receipt: {status:"dry_run_ok"}}
```

#### 8.2 Editor ↔ Critic Bounded Cycle (5-Point Delta, 85.0 Green Gate)

```mermaid
sequenceDiagram
    autonumber
    participant SUP as Supervisor
    participant CR as Quality Critic
    participant ED as Editor
    Note over SUP: iteration_count["editor_critic"] = 0 · green >= 85.0
    SUP->>CR: evaluate v1
    CR-->>SUP: CriticOutput (overall_score=74.0)
    SUP->>ED: refine pass 1 (iter -> 1)
    ED-->>SUP: current_draft v2 (+ draft_history)
    SUP->>CR: evaluate v2
    CR-->>SUP: CriticOutput (overall_score=82.0, Δ=+8.0 pts >= 5.0)
    SUP->>ED: refine pass 2 (iter -> 2)
    ED-->>SUP: current_draft v3
    SUP->>CR: evaluate v3
    CR-->>SUP: CriticOutput (overall_score=84.0, Δ=+2.0 pts < 5.0 -> early exit)
    SUP->>SUP: route=safety with last_best_draft (v3)
```

#### 8.3 Safety Revision & Escalation Flow

```mermaid
sequenceDiagram
    autonumber
    participant SUP as Supervisor
    participant SF as X Safety Agent
    participant ED as Editor
    participant HC as human_checkpoint
    actor U as Creator
    SUP->>SF: evaluate draft + visuals
    SF-->>SUP: SafetyOutput (recommended_action="revise", iter=1)
    SUP->>ED: apply safety fixes (safety cycle <= 2)
    ED-->>SUP: revised draft
    SUP->>SF: re-evaluate
    SF-->>SUP: SafetyOutput (recommended_action="revise", iter=2)
    Note over SUP: safety_iterations == 2 -> force block
    SUP->>HC: escalate with SafetyFlag[]
    HC-->>U: WS interrupt + notification (publish blocked)
```

---

### 9. Data Transformations (In → Out)

| Hop | Input Contract | Output Contract | Transformation Notes |
|-----|----------------|-----------------|----------------------|
| Studio/CLI → Guard | `CreateCampaignRequest` | Sanitized `user_demand` | 5-layer injection strip |
| Supervisor → Spoke | `GraphState` (38 fields) | `RoutingDecision` (13-val `NextNode`) | Priority YAML rules + cycle/budget check |
| Scout → Topic Selector | `user_demand` | `ScoutOutput` (`TrendSignal[]`) | X v2 search + sanitization + sentiment |
| Topic Selector → `topic_checkpoint` | `TrendSignal[]` + Memory | `topic_alternatives[3]` (`TopicProposal[]`) | `0.5*virality + 0.3*mood_norm + 0.2*novelty` |
| `topic_checkpoint` → Researcher | `SelectTopicRequest` | `TopicSelectionDecision` + `topic_confirmed=True` | Human choice or custom title/angle |
| Researcher → Writer | `TopicProposal` + Chroma RAG | `ResearchBrief` (`>=3` cited claims) | `CitationLedger` verification |
| Writer → Visual / Critic | `ResearchBrief` + `post_mode` | `WriterOutput` (`XThreadAdaptation`) | Single `<=280` chars or 3–7 tweet thread |
| Visual Artist → Critic | `WriterOutput` + `llm_provider` | `VisualOutput` (`VisualAsset[]`) | Nano Banana 3 / Omni 1.2 Flash + CLIP check |
| Critic ↔ Editor | `WriterOutput` + `CriticOutput` | Revised `WriterOutput` + `draft_history` | Bounded `<=3` passes, `Δ >= 5.0` pts |
| Safety → `human_checkpoint` | `WriterOutput` + `VisualOutput?` | `SafetyOutput` (`x_policy` + PII) | Fail-closed; HIGH flag forces `block` |
| `human_checkpoint` → Publisher | `ReviewRequest` + `PublishCampaignRequest` | `HumanCheckpointDecision` (`hmac_token`) | Zero auto-publish; Dry-Run default |
| Publisher → Analyst | `PublishRequest` (`dry_run`) | `PublisherOutput` (`PublishReceipt[]`) | `dry_run_ok` or live Tweepy v2 tweet URLs |
| Analyst → Memory | `PublishReceipt` + X metrics | `AnalyticsReport` + Chroma upsert | PII-redacted learnings writeback |

---

### 10. Memory Layer Data Flow (`src/pred17ator/memory/`)

```mermaid
flowchart TB
    RAW["Campaign Draft / Feedback / X Analytics"] --> PII["PIIScrubber (config/pii-rules-v1.0.yaml)<br/>+ optional P-28 Gemini Neon check"]
    PII --> CHUNK["RecursiveCharacterTextSplitter (<=512 tokens)"]
    CHUNK --> EMB["all-MiniLM-L6-v2 (384-dim)<br/>or deterministic offline embedder"]
    EMB --> COL[("ChromaDB pred17ator_v{N}_{field}")]
    COL --> RET["Top-k Similarity Retriever"]
    RET --> AGENTS["Researcher · Topic Selector · Visual Artist"]
    COL -.->|snapshot| BAK[("./backups/chroma_YYYYMMDD.tar.gz")]
    COL -.->|JSON export| EXP[("Validated by schemas/memory_export.schema.json")]
```

| Operation | Trigger | Field | Retention |
|-----------|---------|-------|-----------|
| `mem.write_draft_chunk` | Post-publish / archive | `draft_text` | 90 days auto-archive |
| `mem.write_visual_ref` | Reference upload / Visual Artist | `visual_references` | Indefinite |
| `mem.write_feedback` | `human_checkpoint` resume | `user_feedback_history` (`pii_redacted=True`) | Indefinite |
| `mem.write_metrics` | Performance Analyst | `performance_metrics` | Indefinite |
| `mem.update_style_keywords` | Analyst / Creator settings | `style_keywords` | Indefinite |

---

### 11. Tool I/O Contracts & Side-Effect Boundary

Every external side effect passes through `ToolRegistry` (`src/pred17ator/tools/registry.py`) enforcing BR-14 per-agent whitelists and `ToolEnvelope[Out_]` validation:

| Tool Identifier | Caller Stage | Input Model | Output Model | Idempotency Key | Failure Handling |
|-----------------|--------------|-------------|--------------|-----------------|------------------|
| `tool:x.search` | Scout / Researcher | `XSearchInput` | `XSearchOutput` | Query + window hash | Honor `HTTPS_PROXY`; degrade to LLM synthesis |
| `tool:openrouter.image` | Visual Artist (`provider="openrouter"`) | `ImageGenInput` | `ImageGenOutput` | `{thread}:openrouter.image:{iter}` | Pillow verify; fallback `llm.image_gen` (SVG) |
| `tool:gemini.image` | Visual Artist (`provider="gemini"`) | `ImageGenInput` | `ImageGenOutput` | `{thread}:gemini.image:{iter}` | `:generateContent` (no temp/seed); fallback SVG |
| `tool:openrouter.video` | Visual Artist (`provider="openrouter"`) | `ImageGenInput` | `ImageGenOutput` | `{thread}:openrouter.video:{iter}` | Poll `/api/v1/videos/{id}`; fallback `ffmpeg.video` |
| `tool:gemini.video` | Visual Artist (`provider="gemini"`) | `ImageGenInput` | `ImageGenOutput` | `{thread}:gemini.video:{iter}` | Interactions API poll; fallback `ffmpeg.video` |
| `tool:llm.image_gen` | Visual Artist (fallback) | `ImageGenInput` | `ImageGenOutput` | `{thread}:llm.image_gen:{iter}` | Generates local SVG (`image/svg+xml`) |
| `tool:ffmpeg.video` | Visual Artist (fallback) | `ImageGenInput` | `ImageGenOutput` | `{thread}:ffmpeg.video:{iter}` | Local PIL + FFmpeg MP4 mux |
| `tool:clip.similarity` | Visual Artist / Critic | `ClipSimilarityInput` | `ClipSimilarityOutput` | Hash pair | Flags `< 0.85` cosine |
| `tool:safety.moderate` | Safety Agent | `SafetyModerationInput` | `SafetyModerationOutput` | Content hash | Fail-closed (`block`) |
| `tool:publisher.x` | X Publisher | `PublisherInput` | `PublisherOutputEnvelope` | `{thread}:publisher.x:{iter}` | Dry-Run default; retry ×1 → save `drafts/` |
| `tool:memory.query` / `upsert` | Researcher / Analyst | `MemoryQueryInput` / `MemoryUpsertInput` | `MemoryQueryOutput` | `content_id:field` | Degrade to in-memory cache |
| `tool:notify.human` | `human_checkpoint` | Notification payload | Delivery ack | `{thread}:notify:{seq}` | Multi-channel fanout + email fallback |

---

### 12. Cycle Data Semantics

| Cycle Key | Flowing Artefacts | Counter Increment | Termination Guard |
|-----------|-------------------|-------------------|-------------------|
| `editor_critic` (`<= 3`) | `current_draft` (overwrite), `draft_history` & `critic_history` (append) | `iteration_count["editor_critic"] += 1` | `overall_score >= 85.0` OR `Δscore < 5.0` pts OR `iter >= 3` |
| `researcher` (`<= 2`) | `research_brief` (overwrite) | `iteration_count["researcher"] += 1` | `re_invoke_researcher == False` OR `iter >= 2` |
| `human_editor` (`<= 5`) | `feedback_history` (append), `current_draft` (overwrite) | `iteration_count["human_editor"] += 1` | `human_approved == True` OR `iter >= 5` (auto-pause) |
| `safety` (`<= 2`) | `safety_report` (overwrite), `current_draft` (overwrite) | `iteration_count["safety"] += 1` | `recommended_action == "approve"` OR `iter >= 2` (force `block`) |

---

### 13. Human Checkpoint & Interactive Studio Data Flow

1. **Topic Selection (`topic_checkpoint`):** Sends top-3 `TopicAlternativeItem` cards (virality %, mood alignment, rationale, clickable citations) plus X trend chips. User picks an angle or enters a custom direction → resumes `Researcher`.
2. **Human Review (`human_checkpoint`):** Sends complete `CampaignDetail` over WebSocket + optional signed webhook/email (`P-27.human_checkpoint.notification`).
3. **Zero-Re-Run Studio Actions:**
   - Inline edits debounce (650 ms) into `PATCH /api/campaigns/{id}/thread`, updating both `campaigns.sqlite` and `edited_thread_posts`.
   - AI Polish (`POST /polish`) calls `LLMGateway` with the campaign's active provider/model/thinking level (or per-request override), appends a version to `draft_history`, and keeps untouched tweets intact.
   - Storyboard regen (`POST /media/regenerate`) invokes `OpenRouterImageAdapter` / `GeminiImageAdapter` or `OpenRouterVideoAdapter` / `GeminiVideoAdapter`, streams the saved file via `GET /api/media/{kind}/{filename}` (with HTTP `Range` support for MP4 scrubbing), and updates `cost_ledger.sqlite`.
4. **Publish Gate:** `POST /publish` defaults to `dry_run=True` (`status="dry_run_ok"`). Switching to Live Publish opens `PublishModal` (Cancel button auto-focused), verifies HMAC approval & Safety pass, and dispatches `XPublisher`.

---

### 14. Content Safety & X Policy Flow

```mermaid
flowchart LR
    DRAFT["current_draft (XThreadAdaptation) + visual_assets"] --> PII["Deterministic PIIScrubber + InjectionGuard"]
    DRAFT --> LLM["P-21.safety.safety_eval<br/>(Gemini 4 Neon · temp=0.0)"]
    PII --> AGG["Safety Aggregator (Fail-Closed)"]
    LLM --> AGG
    AGG --> SO["SafetyOutput<br/>passed, risk_score, flags[7 categories incl. x_policy], recommended_action"]
    SO -->|approve| HC["human_checkpoint"]
    SO -->|"revise (iter < 2)"| ED["Editor"]
    SO -->|"block or iter >= 2"| ESC["Force escalate to human_checkpoint (publish disabled)"]
```

---

### 15. Analytics Closed-Loop Flow (Phase 3)

When `phase3_enabled=True` after a live X publish (`status="published"`), `PerformanceAnalyst` queries X API v2 engagement metrics (`impressions`, `likes`, `comments`/replies, `shares`/reposts, `saves`/bookmarks), computes `delta_vs_baseline` against ChromaDB's 30-day median, emits `AnalyticsReport`, and persists PII-redacted `performance_metrics` and updated `style_keywords` for future campaigns.

---

### 16. PII Redaction & 5-Layer Injection Sanitization Pipeline

| Boundary | Purpose | Mechanism |
|----------|---------|-----------|
| Stage 0 (`guard`) | Strip prompt injections from user input | 5-layer `InjectionGuard` (`safety/injection_guard.py`) |
| Scout external X hits | Prevent indirect prompt injection from tweets | `InjectionGuard` on every `XSearchHit.text` |
| Prompt rendering (`PromptLoader`) | Prevent template injection & control-char attacks | 7-stage `sanitise_pipeline()` + Jinja2 `SandboxedEnvironment(autoescape=False)` |
| LLM output (`LLMGateway`) | Prevent thought-chain leakage | Server-side `strip_thinking_tags()` |
| Memory write (`ChromaStore`) | Keep PII out of vector embeddings | `PIIScrubber` (`config/pii-rules-v1.0.yaml`) + `P-28.memory.pii_redact` |
| Structured logs & Langfuse | Zero secret or PII leakage in telemetry | `observability/redaction.py` middleware |
| Media serving (`/api/media/*`) | Prevent XSS and directory traversal | Strict filename validation + `is_relative_to()` + `X-Content-Type-Options: nosniff` + `CSP: sandbox` for SVG |

---

### 17. Failure Modes, Retries & Fallbacks (Data View)

| Failure | Detected By | Data Action | Retry / Fallback | Escalation |
|---------|-------------|-------------|------------------|------------|
| Invalid JSON / Pydantic error | `validate_structured_output()` | Discard bad payload; state unchanged | Corrective re-prompt with schema keys (×3 max) | Route to `human` |
| LLM 429 / 5xx / timeout | `LLMGateway` | No state mutation | Exponential backoff (`1s..30s`, ×3) + circuit breaker (5 fails / 60s) | Mark campaign `failed` |
| Image/Video API failure | Media adapter | No partial `VisualAsset` write | Fallback to `llm.image_gen` (SVG) or `ffmpeg.video` (MP4) when enabled, else `502` | Studio error toast |
| Global `$5.00` cap exceeded | `CostTracker` pre-flight | Halt before billable HTTP call | None (hard stop) | HTTP `402`; status `capped` |
| ChromaDB down | `ChromaStore` | Degrade to in-memory cache | Retry on next run | Structured warning |
| Human checkpoint timeout | `escalation_timer.py` | Log tier `1/2/3` escalations | Re-notify at 30m / 60m | Auto-pause at 120m (`end`) |
| Live X publish error | `XPublisher` | Rollback `published` flag | Retry ×1 → write error bundle to `drafts/` | `PublishReceipt(status="failed")` |
| Process crash mid-run | SQLite WAL | Resume from last checkpoint | Re-derive routing from YAML; idempotency keys dedupe external calls | Transparent resume |

---

### 18. Latency & Cost Budget per Stage (`$5.00` Global Cap)

| Stage | Typical Latency (p50) | Typical Cost (USD) | Dominant Driver |
|-------|-----------------------|--------------------|-----------------|
| `guard` + `supervisor` | `< 50 ms` | `$0.00` | Deterministic rules & regex |
| `scout` | `3–10 s` | `~$0.01–$0.03` | `XSearchTool` + Gemini 4 Neon |
| `topic` | `3–8 s` | `~$0.01–$0.02` | 3-angle JSON synthesis |
| `topic_checkpoint` | creator-paced | `$0.00` | Human angle selection |
| `researcher` | `8–20 s` | `~$0.02–$0.05` | Chroma RAG + cited synthesis |
| `writer` | `8–25 s` | `~$0.03–$0.06` | `max` thinking X thread generation |
| `visual` (2 Nano Banana 3 images @ 1K) | `15–40 s` | `~$0.05` (`$0.025/img`) | OpenRouter or Direct Gemini image API |
| `visual` (optional 4s 720p Omni 1.2 Flash video) | `45–150 s` | **`~$0.278`** (`$0.069504/s` w/ audio) | Async video generation + polling |
| `critic` + `editor` (per pass) | `10–25 s` | `~$0.03–$0.05` | 7-dim rubric + targeted edit |
| `safety` | `3–8 s` | `~$0.01` | `P-21` at `temp=0.0` |
| `human_checkpoint` | creator-paced | `$0.00` | Interactive Studio review |
| `publisher` (Dry-Run or Live X) | `0.1–3 s` | `$0.00` | Local check or Tweepy v2 POST |
| **Total (text + 2 images)** | **~1–3 min** | **`$0.15 – $0.35`** | Gemini 4 Neon + Nano Banana 3 |
| **Total (text + 2 images + 4s 720p video)** | **~2–5 min** | **`$0.45 – $0.70`** | Adds Omni 1.2 Flash (`$0.28`) |
| **Global Hard Ceiling** | — | **`$5.00`** | Enforced in `cost_ledger.sqlite` |

> **Omni 1.2 Flash per-second pricing tiers (native audio always included):** `360p` = `$0.023172/s` · `720p` = `$0.069504/s` · `1080p` = `$0.104256/s` · `4K` = `$0.208512/s` (durations `3..15s`).

---

### 19. Idempotency, Ordering & Replay Guarantees

| Guarantee | Mechanism |
|-----------|-----------|
| **Idempotent external writes** | `make_idempotency_key(thread_id, stage, iteration)` persisted in `tools/idempotency.py` SQLite ledger. |
| **Deterministic routing on replay** | Priority YAML engine (`config/routing-v1.0.yaml`) produces identical `RoutingDecision` for identical state. |
| **Chronological history** | Monotonic LangGraph checkpoint IDs + `operator.add` preserve exact `critic_history`, `feedback_history`, and `draft_history` order. |
| **Zero duplicate X publishes** | `XPublisher` checks idempotency ledger before calling Tweepy v2; Dry-Run is default. |
| **Crash-safe WAL checkpoints** | `AsyncSqliteSaver` writes atomic SQLite WAL checkpoints after every node return. |

---

### 20. Configuration & Versioning of Flow Artifacts

| Artifact | Actual Path | Change-Control |
|----------|-------------|----------------|
| Supervisor routing rules | `config/routing-v1.0.yaml` | PR + `CHANGELOG-config.md` + `tests/unit/agents/test_rule_engine.py` |
| Cycle policy | `config/cycle-policy-v1.0.yaml` | PR + `CHANGELOG-config.md` + `tests/unit/graph/test_cycle_bounds.py` |
| Critic rubric (7 dims) | `config/critic-rubric-v1.0.yaml` | ADR + Spearman `ρ >= 0.70` calibration gate |
| Quality & safety thresholds | `config/thresholds.yaml` | PR + `CHANGELOG-config.md` |
| Per-agent model routing | `config/models.yaml` | PR + `CHANGELOG-config.md` |
| Visual providers (OpenRouter + Gemini) | `config/visual-providers.yaml` | PR + `CHANGELOG-config.md` |
| Resilience & Perf budgets | `config/resilience-v1.0.yaml`, `config/perf-budgets-v1.0.yaml` | PR + `tests/perf/test_perf_budgets.py` |
| 17 Prompt templates + SHA-256 lock | `prompts/v1.0/**/*.yaml` + `config/prompts.lock.yaml` | PR + `prompts/CHANGELOG-prompts.md` + hash lock test |

---

### 21. Phase 1 / 2 / 3 Flow Status

| Stage / Capability | Status in v0.2.0 | Notes |
|--------------------|------------------|-------|
| Ingress + 5-Layer `InjectionGuard` | **Live** | `safety/injection_guard.py` |
| Deterministic Supervisor + Cycle Bounds | **Live** | 21 rules, `3/2/5/2`, `$5.00` cap |
| Scout + Topic Selector + `topic_checkpoint` | **Live** | 3-angle picker + custom override |
| Researcher + `CitationLedger` + ChromaDB | **Live** | 512-token chunking, PII-redacted |
| X Thread Writer (`single` / `thread`) | **Live** | Strict `<=280` chars/post |
| Dual-Provider `LLMGateway` + `ModelCatalogService` + `"max"` Thinking | **Live** | OpenRouter + Direct Gemini API |
| Visual Artist (Nano Banana 3 + Omni 1.2 Flash) | **Live** | OpenRouter + Direct Gemini + SVG/FFmpeg fallbacks |
| Editor ↔ Critic (`>= 85.0`, `Δ >= 5` pts) + AI Polish | **Live** | Inline edits + `v1 ↔ v2` diff |
| Fail-Closed X Safety Agent | **Live** | 7 categories incl. `x_policy` |
| `human_checkpoint` (HMAC) + Hybrid X Studio WS | **Live** | FastAPI `:8000` + React 19 SPA |
| X Publisher (Dry-Run default + Live Tweepy v2) | **Live** | Honors `HTTPS_PROXY` |
| Performance Analyst closed loop | **Wired (`phase3_enabled`)** | Optional post-publish X analytics pull |

---

### 22. PRD ↔ Pipeline Traceability Matrix

| PRD Anchor | Pipeline Section | Stage(s) |
|------------|------------------|----------|
| US-01 (3 X angles + `topic_checkpoint`) | §4.2, §4.3, §4.3b | 2, 3, 3b |
| US-02 (X single/thread + inline edit + AI Polish) | §4.5, §4.7, §13 | 5, 7, 10 |
| US-03 (Nano Banana 3 + Omni 1.2 Flash + Storyboard) | §4.6, §11, §13, §18 | 6, 10 |
| US-04 (HMAC `human_checkpoint` + zero auto-publish) | §4.10, §13 | 10 |
| US-05 (X Analytics closed loop) | §4.12, §15 | 12 |
| Req 8 (Dual Provider + Catalog + `"max"` Thinking) | §4.0, §4.6, §8.1, §18 | All LLM/media stages |
| Cycle Bounds (`3/2/5/2`, `Δ >= 5` pts) | §8.2, §12 | 1, 7, 8, 9, 10 |
| `$5.00` Persistent SQLite Budget Guard | §17, §18 | Cross-cutting |
| 5-Layer Injection Guard + X Safety Gate | §4.0, §4.9, §14, §16 | 0, 9, cross-cutting |

---

### Appendix A — Quick Reference: `GraphState` Channel Cheat-Sheet (38 Fields)

| Group | Fields | Reducer | Checkpointed |
|-------|--------|---------|--------------|
| **A. Intent & Provider (9)** | `messages` (`add_messages`), `user_demand`, `thread_id`, `post_mode`, `llm_provider`, `reasoning_model`, `image_model`, `video_model`, `thinking_level` | `add_messages` / overwrite | Yes |
| **B. Artefacts & Flags (24)** | `topic_proposal`, `topic_alternatives`, `selected_topic_index`, `topic_confirmed`, `pause_for_topic_selection`, `research_brief`, `current_draft`, `edited_thread_posts`, `visual_assets`, `visual_references`, `visual_attempted`, `generate_images`, `generate_video`, `image_count`, `safety_report`, `safety_agent_enabled`, `human_approved`, `revision_requested`, `last_notified_draft_hash`, `dry_run`, `published`, `analytics_report`, `last_best_draft`, `phase3_enabled` | overwrite | Yes |
| **C. Append Histories (3)** | `critic_history`, `feedback_history`, `draft_history` | `operator.add` | Yes |
| **D. Supervisor-Only (2)** | `routing_decision`, `iteration_count` | overwrite (BR-02 protected) | Yes |
| **Ephemeral (2)** | `tool_cache`, `prompt_render_buffer` (`EphemeralState`) | n/a | **No** |

### Appendix B — Glossary

- **Bounded cycle** — Graph loop terminated by `config/cycle-policy-v1.0.yaml` limits and `delta_critic_threshold = 5.0` pts.
- **Checkpointer** — `AsyncSqliteSaver` (`checkpoints.sqlite` WAL) persisting `GraphState` after every superstep.
- **Dry-Run** — Default `dry_run=True` X publish verification returning `PublishReceipt(status="dry_run_ok")` without calling X API v2.
- **Idempotency key** — `f"{thread_id}:{stage}:{iteration}"` preventing duplicate external publishes or media charges on replay.
- **PipelineEventItem** — Typed WebSocket event broadcast over `/api/campaigns/{thread_id}/stream`.

<!-- End of Document — pred17ator Data Pipeline & Flow Specification v2.0 -->

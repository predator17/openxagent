<!-- Doc version: 2.0 · Last updated: 2026-12-22 · Status: Production-synced (Round 2 · X-Only · Dual Provider · Hybrid X Studio) · Owner: Lead System Architect · Source of truth: docs/product_requirements_document.md v2.0 -->
<!-- v2.0 changelog: Full reconciliation with pred17ator v0.2.0: 100% X-only scope, Python 3.14.11 + uv >= 0.14.0, LangGraph >=1.1,<2.0 with AsyncSqliteSaver (WAL mode), 13-value NextNode (adding topic_checkpoint), 38-field GraphState, FastAPI :8000 + React 19/TypeScript/Vite/Tailwind CSS v4 Hybrid X Studio (src/pred17ator/web/ + frontend/studio/), Dual-Provider LLM & Media Gateway (OpenRouter + Direct Google Gemini API), ModelCatalogService live pickers, unified Gemini 4 Neon with default Maximum Thinking Level ("max"), Nano Banana 3 images, latest Google Omni 1.2 Flash native-audio video (google/gemini-omni-1.2-flash), persistent SQLite $5.00 global budget guard (cost_ledger.sqlite), Critic green gate >= 85.0 (allow_self_eval=True default), 17 SHA-256-locked Jinja2 prompts (autoescape=False), import-linter layered + 11-agent independence contracts, and Helm deployment chart. -->

# System Architecture Document (High-Level Design / HLD) — `pred17ator`

> **Scope.** This document is the High-Level Design (HLD) for **`pred17ator` v0.2.0**, the self-hosted, 100% X (Twitter)-focused multi-agent content studio specified in [product_requirements_document.md](file:///mnt/wd_hdd_18t/rd/github/pred17ator/docs/product_requirements_document.md) (v2.0). It is document **#2** of the project inventory and is the authoritative architectural reference for all downstream specifications (Data Pipeline #3, Feature Specs #4, Hybrid X Studio UI/UX #5, Coding Standards #6, Interface Contracts #7, Prompt Catalog #8, Test Strategy #9, ADRs #10, Deployment Runbook #11, Security Spec #12, and Evaluation Plan #13).
>
> **Fidelity rule.** Every requirement, agent name, Pydantic contract, Mermaid edge, Cycle Bound, NFR, and resilience pattern in this HLD aligns 1:1 with the v0.2.0 production codebase and PRD v2.0. On conflict, the **PRD wins**.
>
> **Audience.** Senior engineers, SRE and security reviewers, and AI coding agents operating on `/mnt/wd_hdd_18t/rd/github/pred17ator`.

---

### 1. Executive Architecture Summary

`pred17ator` (`v0.2.0`) is a **stateful, cyclic, human-in-the-loop multi-agent graph** orchestrated by **LangGraph (`>=1.1,<2.0`)** on **Python 3.14.11 (`>=3.14`)** managed via **`uv >= 0.14.0`**. It serves an interactive **Hybrid X Studio** web application (FastAPI `:8000` + WebSocket live streaming + React 19 / TypeScript / Vite / Tailwind CSS v4 SPA prebuilt into `src/pred17ator/web/static/`) alongside a Typer CLI (`pred17ator serve|run|status|budget|doctor` and `pred17ator-replay`).

**Eleven specialised agents plus two interactive LangGraph `interrupt()` checkpoints** — **Supervisor, Trend & Mood Scout, Topic Selector, Researcher, Writer, Visual Artist, Editor/Refiner, Quality Critic, Content Safety Agent, X Publisher, Performance Analyst**, plus **`topic_checkpoint`** (3-angle selector) and **`human_checkpoint`** (HMAC-signed publish review) — collaborate over a single 38-field **`GraphState`** persisted by **`AsyncSqliteSaver`** (SQLite WAL mode in `checkpoints.sqlite`; optional PostgreSQL backend for scaled deployments). A **deterministic YAML-driven Supervisor** (`config/routing-v1.0.yaml`) routes every transition and enforces **bounded cycles** (`config/cycle-policy-v1.0.yaml`).

The system is **100% X-only** (`Platform = Literal["x"]` — single post `<=280` chars or connected 3–7 tweet thread + synchronized images/video) and **dual-provider native**:
- **OpenRouter** (`PRED17_OPENROUTER_API_KEY`, default when both providers are configured) and **Direct Google Gemini API** (`PRED17_GEMINI_API_KEY` / `GEMINI_API_KEY`, `https://generativelanguage.googleapis.com/v1beta`), invoked in-process via LiteLLM (`LLMGateway`) and native `httpx` media adapters — with **no external proxy server required**.
- **Reasoning, Drafting, Critic & Safety:** Unified **`google/gemini-4-neon`** (OpenRouter) / **`gemini-4-neon`** (Direct Gemini via LiteLLM `gemini/gemini-4-neon`), with **Thinking Level defaulting to `"max"` ("Maximum")** across both providers.
- **Image Generation:** **`google/gemini-nano-banana-3`** (`OpenRouterImageAdapter` `openrouter.image` / `GeminiImageAdapter` `gemini.image` via `:generateContent`, offline `LLMImageAdapter` SVG fallback).
- **Video Generation:** Latest Google Omni native-audio video **`google/gemini-omni-1.2-flash`** (`canonical_slug: google/gemini-omni-1.2-flash-20261105`, 3–15s, `360p|720p|1080p|4K`, `16:9|9:16`, native synchronized audio always on) via `OpenRouterVideoAdapter` (`openrouter.video`) or Direct Gemini Interactions API (`GeminiVideoAdapter` `gemini.video`), with local `FFmpegVideoAdapter` fallback.
- **Dynamic Model Catalog:** `ModelCatalogService` (`src/pred17ator/llm/catalog.py`) exposes `GET /api/providers/models?provider=openrouter|gemini&refresh=false` (5-minute TTL cache + rich curated offline fallback) powering live searchable model pickers in the Studio UI.
- **Global Budget Guard:** Persistent SQLite **`CostTracker`** (`cost_ledger.sqlite`) enforces a hard **`$5.00`** global budget cap across all text, image, and video calls (`BudgetExceededError`, mapped to HTTP `402 Payment Required`).

**Architectural north stars:**

1. **Determinism over cleverness** — priority-ordered routing rules in `config/routing-v1.0.yaml`; LLM fallback only for ambiguous interrupts.
2. **Schema-first** — every inter-agent message inherits `StrictModel` (`extra="forbid"`, `frozen=True`, `strict=False` for safe JSON/LLM coercion).
3. **Bounded cycles, single writer (BR-02)** — `iteration_count` and `routing_decision` are mutated **only** by the Supervisor.
4. **No silent failures** — retry + circuit-breaker (`config/resilience-v1.0.yaml`), corrective JSON validation retry, and fail-closed safety gating.
5. **No auto-publish, ever (BR-01)** — `human_checkpoint` (with HMAC-SHA256 verification and Dry-Run on by default) is the sole path to X publishing.
6. **Cost & safety as first-class citizens** — pre-flight SQLite `$5.00` global budget checks + 5-layer `InjectionGuard` + fail-closed X `SafetyAgent`.

---

### 2. Document Map & Cross-References

| § | Section | Maps to PRD § | Maps to Inventory Doc |
|---|---------|---------------|------------------------|
| 1 | Executive Architecture Summary | §1 Executive Summary & Vision | — |
| 3 | Architectural Drivers | §2–§3 Functional, NFRs, Risks | #4, #9 |
| 4 | Logical Architecture (Agents & Package Tree) | §1, §4 High-Level Architecture | #4, #6, #7 |
| 5 | LangGraph Topology & Mermaid | §4 High-Level Architecture | #3 |
| 6 | GraphState & Pydantic Contracts | §Data Models & Schemas | #7 |
| 7 | Supervisor & Cycle Bounds | §4 Supervisor & Cycle Bounds | #7, #10 |
| 8 | Shared Memory Layer (ChromaDB) | §Memory Layer | #3, #11 |
| 9 | Prompt & Tool Subsystems | §Prompt Strategy, Tool Registry | #8, #7 |
| 10 | Dual-Provider Model Routing, Thinking Level & LLM Gateway | §1, §2 Req 8, Cost Model | #5, #7, #10 |
| 11 | Human Checkpoints (`topic_checkpoint` & `human_checkpoint`) | §3 US-01, US-04 | #4, #5, #11 |
| 12 | Content Safety & X Platform Policy | §Content Safety | #12 |
| 13 | Evaluation Hooks | §Evaluation Strategy | #13 |
| 14 | Observability & Cost Ledger | §Observability, Budget | #11, #13 |
| 15 | Resilience & Failure Modes | §Error Handling & Resilience | #11 |
| 16 | Deployment Topology | §Deployment & Operations | #11 |
| 17 | Security Architecture | §Security & Prompt-Injection Defense | #12 |
| 18 | Configuration & Versioning | §Configuration Versioning | #6, #10 |
| 19 | Phased Delivery View | §Implementation Phases | #4 |
| 20 | Resolved & Open Architectural Questions | §Open Questions | #10 |

---

### 3. Architectural Drivers

#### 3.1 Functional Drivers (Original 7 + Dual-Provider Extension)

| # | Requirement | Primary Agent(s) / Subsystem | Architectural Implication |
|---|-------------|------------------------------|---------------------------|
| 1 | Topic Selection | Trend & Mood Scout + Topic Selector + `topic_checkpoint` | Live X v2 search (`XSearchTool`) + 3 ranked `TopicProposal` angles with citations; pauses at `topic_checkpoint` for selection or custom angle |
| 2 | Writing X Posts & Threads | Researcher + Writer | RAG over ChromaDB + `CitationLedger` + `WriterOutput` with `XThreadAdaptation` (`single` `<=280` chars or 3–7 tweet `thread`) |
| 3 | Creating Images & Videos | Visual Artist | Nano Banana 3 raster images (`1K–8K`) + Google Omni 1.2 Flash native-audio video (`3–15s`, `360p–4K`) via OpenRouter or Direct Gemini API; CLIP gate `>= 0.85` |
| 4 | Refine Quality | Editor/Refiner ↔ Quality Critic | Bounded cycle (`<=3` passes, `delta >= 5` pts, green gate `>= 85.0`) + Hybrid X Studio inline editing & targeted AI Polish |
| 5 | Handle Demands & Feedback | Injection Guard + Supervisor + Human Checkpoints | Real LangGraph `interrupt()` + `Command(resume=...)` with HMAC-signed approvals |
| 6 | Provide Feedback & Insights | Quality Critic + Performance Analyst | Structured 7-dimension rubric + `v1 ↔ v2` word diff + post-publish X analytics writeback |
| 7 | Track Trending & Public Moods | Trend & Mood Scout | On-demand & scheduled X API v2 trend/sentiment scanning with graceful fallback |
| 8 | Dual Provider & Max Thinking | `LLMGateway` + `ModelCatalogService` + Hybrid X Studio | Runtime OpenRouter vs Direct Gemini switch, live dynamic model pickers, Thinking Level defaulting to `"max"` |

#### 3.2 Non-Functional Drivers (NFRs)

| Driver | Target | Architectural Mechanism |
|--------|--------|--------------------------|
| **Latency p50** | `<= 2 min` text-only X thread; `<= 4 min` text + 2 Nano Banana 3 images; `<= 8 min` with 4s Omni 1.2 Flash video | Async `httpx` I/O, FastAPI background tasks with WebSocket live streaming, in-process LiteLLM calls |
| **Supervisor decision latency p95** | `<= 200 ms` per routing decision (deterministic rule path) | In-memory YAML rule engine (`config/routing-v1.0.yaml`); LLM fallback only on ambiguous interrupts |
| **Throughput** | 5 concurrent studio sessions on single workstation/VPS | Per-thread `AsyncSqliteSaver` (WAL mode) + `campaigns.sqlite`; optional PostgreSQL checkpointer for >50 runs/day |
| **Availability** | 99.5% self-hosted uptime | FastAPI `/api/health` liveness/readiness probe, Helm chart (`deploy/helm/pred17ator/`), durable checkpoint resume |
| **Cost cap** | **`$5.00` global hard cap** (80% warning threshold at `$4.00`); typical text+2-image run `$0.10–$0.35`, +4s 720p Omni video `~$0.28` | Persistent SQLite `CostTracker` (`cost_ledger.sqlite`), pre-flight balance check before every LLM/media call, HTTP 402 on exhaustion |
| **Security** | Secrets never logged or committed; strict media/static path confinement; fail-closed safety | 5-layer `InjectionGuard`, regex `PIIScrubber`, HMAC-SHA256 callbacks, SVG `Content-Security-Policy: sandbox`, server-side `<thinking>` stripping |
| **Observability** | 100% structured audit trail; 10% prod Langfuse trace sampling; PII-redacted | `structlog` JSON + `LangfuseExporter` + SQLite call-by-call cost ledger + WebSocket `PipelineEventItem` stream |
| **Maintainability** | Zero hard-coded prompts or routing strings; strict layer isolation | 17 SHA-256-locked YAML prompts (`config/prompts.lock.yaml`), `mypy --strict`, `ruff`, `import-linter` (layers + 11-agent independence) |

#### 3.3 KPI-Driven Constraints

- **Critic green gate `>= 85.0/100`** (`supervisor.py:critic_quality_min = 85`, `min_score_delta = 5` pts) ⇒ Quality Critic calibrated against `eval/golden_dataset.json` (Spearman `ρ >= 0.70`).
- **Style similarity `>= 0.85` CLIP cosine** (`config/thresholds.yaml`) ⇒ `clip.similarity` verification against reference images when provided.
- **Safety precision & recall `>= 0.95`** ⇒ evaluated against `eval/safety_redteam.json` with fail-closed execution.
- **Zero accidental live X posts** ⇒ Dry-Run mode enabled by default, `PublishModal` focuses Cancel button first, and `human_checkpoint` enforces HMAC-SHA256 approval.

#### 3.4 Risk-Driven Constraints

- **X API regional firewall / rate limits (High)** → `XSearchTool` and `XPublisher` honor `HTTPS_PROXY` (e.g., `http://127.0.0.1:8118` with `NO_PROXY=openrouter.ai,generativelanguage.googleapis.com`), Dry-Run verification works fully offline, and Scout degrades gracefully if X search is blocked.
- **Coordination/handoff failures (High)** → Pydantic v2 `StrictModel` on every node, `RoutingDecision` contract, single-writer `iteration_count` guard (BR-02), and `import-linter` independence enforcement.
- **Cost explosion (Moderate-High)** → Iron-clad pre-flight SQLite `$5.00` global budget check before every LLM, image, and video API call; `BudgetExceededError` halts further spend cleanly (HTTP 402).

---

### 4. Logical Architecture — Agents & Responsibilities

The system is composed of **eleven** logical agent nodes, **two** interactive LangGraph `interrupt()` checkpoints, and cross-cutting library subsystems imported by nodes.

#### 4.1 Agent & Checkpoint Catalogue

| # | Node (`NextNode`) | Responsibility | Input Contract | Output Contract | Default Model (Dual Provider) |
|---|-------------------|----------------|----------------|-----------------|-------------------------------|
| 0 | **Supervisor** (`supervisor`) | Deterministic YAML router; cycle-bound guard; sole writer of `routing_decision` & `iteration_count`; LLM fallback only on ambiguity | `GraphState` | `RoutingDecision` | `google/gemini-4-neon` / `gemini-4-neon` (`max` thinking) |
| 1 | **Trend & Mood Scout** (`scout`) | On-demand & scheduled X v2 trend/sentiment listening; output sanitized before downstream use | `user_demand`, `messages` | `ScoutOutput` (`TrendSignal[]`) | `google/gemini-4-neon` / `gemini-4-neon` + `XSearchTool` |
| 2 | **Topic Selector** (`topic`) | Scores & ranks 3 X angles (`0.5*virality + 0.3*mood_norm + 0.2*novelty`) with trend citations | `ScoutOutput`, memory | `TopicProposal` + `topic_alternatives[3]` | `google/gemini-4-neon` / `gemini-4-neon` |
| 2b | **Topic Checkpoint** (`topic_checkpoint`) | LangGraph `interrupt()` letting creator pick one of 3 angles or enter custom title/angle | `topic_alternatives[]` | `TopicSelectionDecision` | n/a (human interrupt) |
| 3 | **Researcher** (`researcher`) | RAG over ChromaDB + synthesis + `CitationLedger` fact verification; re-invocable (`<=2`) for citation gaps | `TopicProposal`, Memory | `ResearchBrief` (`>=3` cited claims) | `google/gemini-4-neon` / `gemini-4-neon` |
| 4 | **Writer** (`writer`) | Drafts X single post (`<=280` chars) or 3–7 tweet thread + hashtags + markdown + citations | `ResearchBrief`, `post_mode`, `messages` | `WriterOutput` (`XThreadAdaptation`) | `google/gemini-4-neon` / `gemini-4-neon` |
| 5 | **Visual Artist** (`visual`) | Generates Nano Banana 3 images & optional Google Omni 1.2 Flash video via OpenRouter or Direct Gemini API; offline SVG/FFmpeg fallback; CLIP check | `WriterOutput`, `llm_provider`, `visual_references` | `VisualOutput` (`VisualAsset[]`) | `google/gemini-nano-banana-3` (image), `google/gemini-omni-1.2-flash` (video) |
| 6 | **Editor / Refiner** (`editor`) | Applies Critic rubric suggestions, user feedback, or targeted AI Polish (partial tweet/section regen) | `WriterOutput`, `CriticOutput`, `UserFeedback` | `WriterOutput` (revised) + `draft_history` | `google/gemini-4-neon` / `gemini-4-neon` |
| 7 | **Quality Critic** (`critic`) | 7-dimension frozen rubric LLM-as-Judge (green gate `>= 85.0`; `allow_self_eval=True` default, optional cross-family model override) | `WriterOutput`, `ResearchBrief`, `VisualOutput?` | `CriticOutput` (appended to `critic_history`) | `google/gemini-4-neon` / `gemini-4-neon` |
| 8 | **Content Safety Agent** (`safety`) | Fail-closed pre-publish gate screening toxicity, bias, policy risk, misinformation, `x_policy`, PII leak, prompt injection | `WriterOutput`, `VisualOutput?` | `SafetyOutput` (`SafetyFlag[]`) | `google/gemini-4-neon` / `gemini-4-neon` (`temp=0.0`) |
| 9 | **Human Review Checkpoint** (`human`) | LangGraph `interrupt()` + HMAC-SHA256 verification + Studio/webhook notifications; inline edits; zero auto-publish | `SafetyOutput`, `WriterOutput`, `VisualOutput?`, `CriticOutput` | `HumanCheckpointDecision` + `UserFeedback` | n/a (human interrupt) |
| 10 | **X Publisher** (`publisher`) | Tweepy v2 thread/single publisher with Dry-Run default, media upload, deterministic idempotency ledger, rollback to `drafts/` | Approved `WriterOutput`, `VisualOutput?`, `SafetyOutput` | `PublisherOutput` (`PublishReceipt[]`) | n/a (`XPublisher` tool) |
| 11 | **Performance Analyst** (`analyst`) | Pulls post-publish X engagement metrics, computes deltas vs baseline, writes PII-redacted learnings to ChromaDB | `PublishReceipt`, X API, Memory | `AnalyticsReport` | `google/gemini-4-neon` / `gemini-4-neon` |

> **Cross-cutting subsystems** (libraries imported by nodes, never graph nodes): **Shared Memory Layer** (`memory/`), **Prompt Loader** (`llm/prompts.py`, 17 SHA-256-locked YAMLs), **Tool Registry** (`tools/registry.py`), **Dual-Provider LLM Gateway & Catalog** (`llm/gateway.py`, `llm/catalog.py`), **5-Layer Prompt-Injection Guard & PII Scrubber** (`safety/`), **Observability & Persistent Cost Ledger** (`observability/`), **Checkpointer** (`graph/checkpointer.py`), and **Hybrid X Studio Web Layer** (`web/` + `frontend/studio/`).

#### 4.2 Package & Module Boundaries (Actual v0.2.0 Repository Layout)

```text
pred17ator/
├── src/pred17ator/
│   ├── __init__.py                 # __version__ = "0.2.0"
│   ├── cli.py                      # Typer CLI: serve | run | status | budget | doctor
│   ├── settings.py                 # Pydantic-Settings (PRED17_* dual-provider & budget config)
│   ├── web/                        # Top layer: FastAPI :8000 + WebSockets + SPA serving
│   │   ├── app.py                  # create_app() ASGI factory + static/SPA fallback
│   │   ├── manager.py              # CampaignManager (SQLite campaigns, WS pubsub, graph runner)
│   │   ├── routes.py               # REST /api/*, HMAC callbacks, Range media, WS /stream
│   │   ├── schemas.py              # Strict FastAPI request/response schemas
│   │   └── static/                 # Prebuilt React 19 SPA bundle (from frontend/studio/)
│   ├── graph/                      # LangGraph StateGraph wiring, state, checkpoints
│   │   ├── state.py                # GraphState (38 fields) + EphemeralState + merge_state()
│   │   ├── builder.py              # Hub-and-spoke build_graph()
│   │   ├── _edges.py               # Node sets & routing constants
│   │   ├── reducers.py             # State reducer registry
│   │   ├── cycle_bounds.py         # CycleBoundsGuard + delta/oscillation helpers
│   │   ├── cycle_graph.py          # Cycle graph test/composition helper
│   │   ├── checkpointer.py         # AsyncSqliteSaver (WAL) / SqliteSaver factory
│   │   ├── postgres_checkpointer.py # Optional PostgreSQL checkpointer (scaled Phase 3)
│   │   ├── interrupts.py           # topic_checkpoint & human_checkpoint interrupt nodes
│   │   └── escalation_timer.py     # 30/60/120-min timeout escalation state machine
│   ├── agents/                     # 11 independent agent modules (enforced by import-linter)
│   │   ├── base.py                 # BaseAgent + complete_with_schema()
│   │   ├── supervisor.py           # Deterministic rule router (+ _rule_engine.py, _llm_fallback.py)
│   │   ├── scout.py                # X trend & sentiment scout
│   │   ├── topic_selector.py       # 3-angle composite scorer
│   │   ├── researcher.py           # RAG + CitationLedger (+ _citation_ledger.py, _researcher_search.py)
│   │   ├── writer.py               # X single/thread writer (+ _writer_adapters.py)
│   │   ├── visual_artist.py        # Dual-provider Nano Banana 3 + Omni 1.2 Flash orchestrator
│   │   ├── editor.py               # Targeted revision & AI Polish
│   │   ├── critic.py               # 7-dimension frozen rubric evaluator
│   │   ├── safety.py               # Fail-closed X content safety gate
│   │   ├── publisher.py            # X publisher agent
│   │   └── analyst.py              # Post-publish X performance analyst
│   ├── tools/                      # Universal Tool[In, Out] protocol implementations
│   │   ├── base.py, registry.py, idempotency.py, resilience.py, notifications.py, safety.py, scheduler.py
│   │   ├── search/x_search.py      # X API v2 search (honors HTTPS_PROXY)
│   │   ├── images/                 # openrouter_image.py, gemini_image.py, llm_image_gen.py, clip_similarity.py
│   │   ├── videos/                 # openrouter_video.py, gemini_video.py, ffmpeg_video_gen.py
│   │   ├── publishing/x.py         # XPublisher (Tweepy v2 + Dry-Run)
│   │   ├── memory/__init__.py      # Chroma query/upsert tool wrappers
│   │   └── analytics/__init__.py   # X engagement analytics adapter
│   ├── llm/                        # Dual-provider gateway, catalog, prompts, budget shim
│   │   ├── gateway.py              # LLMGateway (OpenRouter + Direct Gemini + Thinking Level)
│   │   ├── catalog.py              # ModelCatalogService (5m TTL + curated offline fallback)
│   │   ├── prompts.py              # PromptLoader (SHA-256 lockfile + 7-stage sanitizer)
│   │   ├── _gateway_types.py, _fallback.py, _json_fixer.py, _models.py, _registry.py, _sanitizers.py
│   │   └── budget.py               # Re-export shim to observability.cost
│   ├── memory/                     # ChromaDB vector store, chunking, PII, retention, backup
│   ├── safety/                     # 5-layer InjectionGuard + PIIScrubber facade
│   ├── observability/              # cost.py (SQLite $5 cap), langfuse_exporter.py, logging_config.py, redaction.py
│   ├── config/                     # Strict YAML config loader & Pydantic models
│   ├── models/                     # Leaf layer: Pydantic v2 StrictModel domain contracts
│   └── scripts/replay_run.py       # pred17ator-replay checkpoint inspection & replay CLI
├── frontend/studio/                # React 19 + TypeScript + Vite + Tailwind CSS v4 SPA source
├── config/                         # 11 versioned YAML configs + CHANGELOG-config.md
├── prompts/v1.0/                   # 17 SHA-256-locked YAML prompts + CHANGELOG-prompts.md
├── schemas/memory_export.schema.json
├── eval/                           # Golden X dataset, red-team dataset, critic calibration
├── deploy/helm/pred17ator/         # Production Helm chart (:8000, /api/health)
└── tests/                          # unit, integration, e2e, eval, ui (Playwright), security, perf, meta
```

> **Layer & Isolation Enforcement (`pyproject.toml` `[tool.importlinter]`):** CI runs `uv run lint-imports` enforcing TWO contracts:
> 1. **Layered architecture (`type = "layers"`):** `pred17ator.web` → `pred17ator.graph` → `pred17ator.agents` → `pred17ator.tools | pred17ator.llm | pred17ator.memory | pred17ator.safety` → `pred17ator.models`.
> 2. **Agent independence (`type = "independence"`):** None of the 11 agent modules may import any other agent module.

#### 4.3 Agent Interaction Boundaries (Allowed Reads/Writes on `GraphState`)

| Node | Reads | Writes (overwrite) | Appends |
|------|-------|--------------------|---------|
| Guard (`guard`) | `user_demand` | `user_demand` (sanitized) | — |
| Supervisor | all 38 fields | `routing_decision`, `iteration_count`, `last_best_draft` | `messages` |
| Scout | `user_demand`, `messages` | — (signals carried in `messages` / tool layer) | `messages` |
| Topic Selector | scout signals, `messages`, Memory | `topic_proposal`, `topic_alternatives` | `messages` |
| Topic Checkpoint | `topic_alternatives`, `topic_proposal` | `selected_topic_index`, `topic_proposal`, `topic_confirmed` | `messages` |
| Researcher | `topic_proposal`, `current_draft?`, Memory | `research_brief` | `messages` |
| Writer | `research_brief`, `topic_proposal`, `post_mode`, `feedback_history` | `current_draft` | `messages` |
| Visual Artist | `current_draft`, `llm_provider`, `image_model`, `video_model`, `generate_images`, `generate_video`, `image_count`, `visual_references` | `visual_assets`, `visual_attempted` | `messages` |
| Editor | `current_draft`, `critic_history[-1]`, `feedback_history[-1]`, `edited_thread_posts` | `current_draft` | `draft_history`, `messages` |
| Critic | `current_draft`, `research_brief`, `visual_assets?` | — | `critic_history`, `messages` |
| Safety | `current_draft`, `visual_assets?` | `safety_report` | `messages` |
| Human Checkpoint | all | `human_approved`, `revision_requested`, `edited_thread_posts`, `last_notified_draft_hash` | `feedback_history`, `messages` |
| X Publisher | `current_draft`, `visual_assets?`, `safety_report`, `dry_run` | `published` | `messages` |
| Analyst | `published`, `messages` (receipt), Memory | `analytics_report` (+ Memory writeback) | `messages` |

> **BR-02 Invariant.** `graph/builder.py::_make_agent_node` and `graph/state.py::merge_state` enforce at runtime that no node other than `supervisor` may mutate `iteration_count` or `routing_decision`. All artefact contracts are frozen (`ConfigDict(frozen=True, extra="forbid")`).

---

### 5. LangGraph Topology

#### 5.1 Logical Architecture Graph

```mermaid
graph TD
    User["Hybrid X Studio (:8000) / CLI"] --> Guard["5-Layer Injection Guard"]
    Guard --> Supervisor["Deterministic YAML Supervisor"]
    Supervisor --> Scout["Trend & Mood Scout"]
    Scout --> Topic["Topic Selector (3 Angles)"]
    Topic --> TopicGate{"topic_checkpoint (interrupt)"}
    TopicGate --> Researcher["Researcher (RAG + Citations)"]
    Researcher --> Writer["X Thread Writer (Single / Thread)"]
    Writer --> Visual["Visual Artist (Nano Banana 3 / Omni 1.2 Flash)"]
    Visual --> Editor["Editor / Refiner"]

    Editor <--> Critic["Quality Critic (7-dim · >= 85.0)"]

    Critic --> Safety["Content Safety Agent (X Policy + PII)"]
    Safety --> Human{"human_checkpoint (HMAC interrupt)"}
    Human -->|Revise| Editor
    Human -->|Approved| Publisher["X Publisher (Tweepy v2 + Dry-Run)"]
    Publisher --> Analyst["Performance Analyst"]
    Analyst --> Memory["ChromaDB Shared Memory"]
    Memory --> Supervisor
    Supervisor -.->|"WAL Checkpoints"| Checkpoint["AsyncSqliteSaver (checkpoints.sqlite)"]
    Supervisor -.->|"$5.00 Global Cap"| Ledger["SQLite CostTracker (cost_ledger.sqlite)"]

    style Safety fill:#FF4444,stroke:#FF4444,color:#fff
```

#### 5.2 Implementation View (Hub-and-Spoke `StateGraph` with 13-Value `NextNode`)

All 11 agent nodes and both `interrupt()` checkpoints are wired around the Supervisor in `src/pred17ator/graph/builder.py`. Every node returns a state delta and hands control back to `supervisor`, which evaluates `config/routing-v1.0.yaml` and dispatches via `RoutingDecision.next_node` (13 values).

```mermaid
flowchart TD
    START([__start__]) --> GUARD[guard: 5-Layer Injection Guard]
    GUARD --> SUP[supervisor: Deterministic YAML Router]
    SUP -- next=scout --> SCOUT[scout] --> SUP
    SUP -- next=topic --> TOPIC[topic] --> SUP
    SUP -- next=topic_checkpoint --> TCK{{interrupt: topic_checkpoint}} --> SUP
    SUP -- next=researcher --> RES[researcher] --> SUP
    SUP -- next=writer --> WR[writer] --> SUP
    SUP -- next=visual --> VIS[visual] --> SUP
    SUP -- next=editor --> ED[editor] --> SUP
    SUP -- next=critic --> CR[critic] --> SUP
    SUP -- next=safety --> SAF[safety] --> SUP
    SUP -- next=human --> HUM{{interrupt: human_checkpoint}}
    HUM -- revise / reject --> SUP
    HUM -- approved --> SUP
    SUP -- next=publisher --> PUB[publisher] --> SUP
    SUP -. "next=analyst (phase3_enabled)" .-> AN[analyst] -.-> SUP
    SUP -- next=end --> END([__end__])

    classDef gate fill:#FF4444,stroke:#FF4444,color:#fff;
    classDef human fill:#F59E0B,stroke:#B45309,color:#111;
    classDef phase3 stroke-dasharray: 5 3,stroke:#888,color:#444;
    class SAF gate;
    class TCK,HUM human;
    class AN phase3;
```

#### 5.3 Happy-Path Sequence (Hybrid X Studio → Dual-Provider Pipeline → Dry-Run / Live X Publish)

```mermaid
sequenceDiagram
    autonumber
    actor U as Creator (Hybrid X Studio)
    participant API as FastAPI + WebSocket (:8000)
    participant G as 5-Layer Guard
    participant S as Supervisor
    participant SC as Scout
    participant TS as Topic Selector
    participant TC as topic_checkpoint
    participant R as Researcher
    participant W as X Writer
    participant V as Visual Artist
    participant C as Quality Critic
    participant E as Editor
    participant SF as Safety Agent
    participant H as human_checkpoint
    participant P as X Publisher
    participant M as Memory (ChromaDB)

    U->>API: POST /api/campaigns (provider, models, thinking_level="max")
    API-->>U: 201 Created + WS /api/campaigns/{id}/stream
    API->>G: ainvoke(initial_state)
    G->>S: sanitized user_demand
    S->>SC: next=scout
    SC-->>S: ScoutOutput (X signals)
    S->>TS: next=topic
    TS-->>S: 3 ranked TopicProposal alternatives
    S->>TC: next=topic_checkpoint (interrupt)
    API-->>U: WS interrupt (awaiting_topic)
    U->>API: POST /select-topic (index or custom angle)
    TC-->>S: Command(resume) -> topic_confirmed=True
    S->>R: next=researcher
    R->>M: RAG retrieve
    M-->>R: past context + style refs
    R-->>S: ResearchBrief (cited)
    S->>W: next=writer
    W-->>S: WriterOutput (XThreadAdaptation <= 280 chars/post)
    opt generate_images or generate_video
        S->>V: next=visual (OpenRouter or Direct Gemini)
        V-->>S: VisualOutput (Nano Banana 3 / Omni 1.2 Flash)
    end
    loop bounded <=3, delta >= 5 pts until score >= 85.0
        S->>C: next=critic
        C-->>S: CriticOutput (7-dim rubric)
        alt score < 85.0 and delta >= 5 pts
            S->>E: next=editor
            E-->>S: revised WriterOutput
        end
    end
    S->>SF: next=safety
    SF-->>S: SafetyOutput (x_policy + PII + toxicity)
    S->>H: next=human (interrupt)
    API-->>U: WS interrupt (awaiting_review)
    Note over U,API: Optional inline PATCH /thread, POST /polish, POST /media/regenerate
    U->>API: POST /review (approve) + POST /publish (dry_run=true|false)
    H-->>S: HMAC-verified approval
    S->>P: next=publisher
    P-->>S: PublishReceipt (dry_run_ok or published)
    API-->>U: WS done + tweet URLs / receipt
```

#### 5.4 Failure, Corrective Retry & Crash Recovery Sequences

```mermaid
sequenceDiagram
    autonumber
    participant N as Agent Node
    participant GW as LLMGateway
    participant CT as SQLite CostTracker ($5.00)
    participant CP as AsyncSqliteSaver (WAL)
    actor U as Creator

    N->>GW: complete(LLMRequest, response_schema=Model)
    GW->>CT: pre-flight budget check
    alt Global spend >= $5.00
        CT--xGW: BudgetExceededError (HTTP 402)
        GW--xN: halt run cleanly (status="capped")
    else Budget OK
        GW->>GW: call provider (OpenRouter or Direct Gemini) + strip <thinking>
        alt JSON / Pydantic validation fails
            GW->>GW: corrective retry with schema field hints (up to 3 attempts)
        end
        GW->>CT: record authoritative USD cost
        GW-->>N: validated LLMResponse
    end
    Note over CP,U: On process crash, CampaignManager / pred17ator-replay loads last WAL checkpoint and resumes from last stable node.
```

---

### 6. State, Schemas & Contracts

#### 6.1 `GraphState` (Authoritative 38-Field Schema — `src/pred17ator/graph/state.py`)

```python
class GraphState(TypedDict, total=False):
    # --- Group A: Conversation & run intent (9 fields) ---
    messages: Annotated[list[BaseMessage], add_messages]
    user_demand: str | None
    thread_id: str | None
    post_mode: Literal["thread", "single"] | None
    llm_provider: Literal["openrouter", "gemini"] | None
    reasoning_model: str | None
    image_model: str | None
    video_model: str | None
    thinking_level: str | None

    # --- Group B: Current artefacts & run flags (24 fields; overwrite per pass) ---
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

    # --- Group C: Append-only histories (3 fields; reducer = list concat) ---
    critic_history: Annotated[list[CriticOutput], operator.add]
    feedback_history: Annotated[list[UserFeedback], operator.add]
    draft_history: Annotated[list[WriterOutput], operator.add]

    # --- Group D: Routing & cycle control (2 fields; BR-02 Supervisor-only) ---
    routing_decision: RoutingDecision | None
    iteration_count: IterationCounters  # keys: editor_critic, researcher, human_editor, safety
```

**Reducer & Persistence Rules:**
- `messages` uses `add_messages`; `critic_history`, `feedback_history`, `draft_history` use `operator.add`.
- All other 34 fields are overwrite-on-write; `routing_decision` and `iteration_count` are protected by `_PROTECTED_FIELDS` (BR-02).
- Runtime persistence uses **`AsyncSqliteSaver`** (`aiosqlite`, WAL mode, `checkpoints.sqlite`), with optional PostgreSQL (`postgres_checkpointer.py`) for scaled multi-replica deployments.
- Volatile objects (`tool_cache`, `prompt_render_buffer`) live in `EphemeralState` and are never checkpointed.

#### 6.2 Inter-Agent Pydantic Contracts

All domain contracts live in `src/pred17ator/models/` and inherit from `StrictModel` (`ConfigDict(extra="forbid", frozen=True, strict=False, populate_by_name=True, validate_assignment=True, str_strip_whitespace=True, validate_default=True)`). Setting `strict=False` permits safe JSON/LLM deserialization (e.g., ISO strings → `datetime`, UUID strings → `UUID`) while rejecting unknown keys and invalid types.

| Model | Module | Producer | Consumers | Key Fields / Invariants |
|-------|--------|----------|-----------|-------------------------|
| `ScoutOutput` / `TrendSignal` | `models/scout.py` | Scout | Topic Selector | `signals[]`, `sanitized=True`, X/web/rss sources |
| `TopicProposal` | `models/scout.py` | Topic Selector | `topic_checkpoint`, Researcher | `title`, `angle`, `target_platform="x"`, `virality_score`, `mood_alignment`, `citations` (`min_length=1`) |
| `TopicSelectionDecision` | `models/user.py` | `topic_checkpoint` | Supervisor | `selected_index`, optional `custom_title` / `custom_angle` |
| `ResearchBrief` / `ResearchClaim` | `models/research.py` | Researcher | Writer, Critic | `summary`, `key_facts` (`min_length=3`, each with `>=1` `Citation`) |
| `WriterOutput` / `XThreadAdaptation` | `models/writer.py` | Writer, Editor | Visual, Critic, Safety, Publisher | X-only `x_thread` (`thread_posts` each `<=280` chars, `mode: "thread"|"single"`, `hashtags`), auto-derived `word_count` |
| `VisualOutput` / `VisualAsset` | `models/visual.py` | Visual Artist | Critic, Safety, Publisher | `provider: str`, `mime_type` (incl. `image/svg+xml`, `video/mp4`), `attached_tweet_index`, `clip_similarity` |
| `CriticOutput` / `RubricScore` | `models/critic.py` | Quality Critic | Supervisor, Editor, Studio | Exactly 7 frozen weighted dimensions; `weighted_average` validated within `±0.5` |
| `SafetyOutput` / `SafetyFlag` | `models/safety.py` | Safety Agent | Supervisor, Human, Publisher | 7 categories incl. `x_policy`; HIGH flag forces `recommended_action="block"` |
| `HumanCheckpointDecision` / `UserFeedback` | `models/user.py` | `human_checkpoint` | Supervisor, Editor, Memory | `approved`, `edited_posts`, `hmac_token`, `timeout_tier ∈ {0,1,2,3}`, `auto_paused` |
| `RoutingDecision` | `models/routing.py` | Supervisor | LangGraph router | 13-value `NextNode`, `cost_cap_usd=5.0`, `cost_so_far_usd <= cost_cap_usd` |
| `PublishRequest` / `PublishReceipt` / `PublisherOutput` | `models/publisher.py` | Publisher | Analyst, Studio | `platform="x"`, `dry_run=True` default, `status` includes `"dry_run_ok"`, requires `safety.recommended_action == "approve"` |
| `AnalyticsReport` / `EngagementMetrics` | `models/analyst.py` | Analyst | Memory, Studio | `delta_vs_baseline`, `learnings[]` |

#### 6.3 `WriterOutput` (`src/pred17ator/models/writer.py`)

```python
class XThreadAdaptation(StrictModel):
    thread_posts: list[str] = Field(min_length=1, max_length=25)
    media_attachments: list[str] = Field(default_factory=list)
    hashtags: list[str] = Field(default_factory=list)
    mode: Literal["thread", "single"] = "thread"  # each post validated 1..280 chars

class WriterOutput(VersionedModel):
    draft_markdown: str
    x_thread: XThreadAdaptation
    confidence_score: float = Field(ge=0.0, le=1.0)
    sources: list[str] = Field(default_factory=list)
    citations: list[Citation] = Field(default_factory=list)
    word_count: int | None = Field(default=None, ge=0)
    primary_language: LangCode = "en"
    trace: TraceMetadata = Field(default_factory=TraceMetadata.unset)
```

#### 6.4 `SafetyOutput` (`src/pred17ator/models/safety.py`)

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
    recommended_action: SafetyAction  # "approve" | "revise" | "block"
    risk_threshold: float = Field(ge=0.0, le=1.0, default=0.7)
    moderation_models: list[ModelId] = Field(default_factory=list)
    trace: TraceMetadata = Field(default_factory=TraceMetadata.unset)
```

#### 6.5 `RoutingDecision` (`src/pred17ator/models/routing.py`)

```python
type NextNode = Literal[
    "scout", "topic", "topic_checkpoint", "researcher", "writer",
    "visual", "editor", "critic", "safety", "publisher",
    "analyst", "human", "end",
]

class RoutingDecision(VersionedModel):
    next_node: NextNode
    reason: str = Field(min_length=3, max_length=400)
    max_iterations_remaining: int = Field(ge=0)
    re_invoke_nodes: list[str] = Field(default_factory=list)
    rule_id: str | None = None
    fallback_to_llm: bool = False
    cost_so_far_usd: float = Field(ge=0.0, default=0.0)
    cost_cap_usd: float = Field(ge=0.0, default=5.0)
```

---

### 7. Supervisor Design & Cycle Bounds

#### 7.1 Deterministic Router (`config/routing-v1.0.yaml`)

The Supervisor evaluates 21 strictly priority-ordered rules (priorities `100` down to `5`, `default_node: "scout"`) against the post-bump `iteration_count` and derived state signals (`published`, `human_approved`, `human_rejected`, `has_draft`, `visuals_requested`, `has_visuals`, `visual_attempted`, `critic_has_run`, `critic_score`, `delta_critic_pct`, `re_invoke_researcher`, `safety_agent_enabled`, `safety_checked`, `safety_action`, `pause_for_topic_selection`, `topic_confirmed`, etc.). **Only ambiguous unmatched states** invoke the LLM fallback (`P-03.supervisor.route`, `google/gemini-4-neon` / `gemini-4-neon` at `temperature=0.0`, validated against `RoutingDecision`).

```mermaid
flowchart LR
    IN[GraphState + last node output] --> BUMP[Post-bump iteration_count]
    BUMP --> R{YAML Rule Match?}
    R -- yes --> D[RoutingDecision via routing-v1.0.yaml]
    R -- "no, ambiguous" --> L["LLM Fallback (Gemini 4 Neon · temp=0)"]
    L --> V["Validate RoutingDecision schema"]
    V -- ok --> D
    V -- fail --> H["Fail-safe: next_node=human"]
    D --> G{"Cycle Bounds Guard<br/>(cycle-policy-v1.0.yaml)"}
    G -- ok --> COST{"SQLite $5.00 Budget Check"}
    G -- exhausted --> ESC["Escalate: human / block / end"]
    COST -- ok --> OUT["Emit RoutingDecision"]
    COST -- capped --> CAP["Stop spend -> human or end"]
```

**Representative rules (`config/routing-v1.0.yaml`):**

```yaml
rules:
  - condition: "human_approved == true and published == false"
    next_node: "publisher"
    priority: 85
  - condition: "has_draft == true and visuals_requested == true and has_visuals == false and visual_attempted == false"
    next_node: "visual"
    priority: 70
  - condition: "has_draft == true and last_node == 'critic' and critic_score < critic_spearman_min and editor_iterations < editor_critic_limit and delta_critic_pct >= 5"
    next_node: "editor"
    priority: 55
  - condition: "topic_selected == true and pause_for_topic_selection == true and topic_confirmed == false"
    next_node: "topic_checkpoint"
    priority: 15
```

> **Critic quality gate:** `Supervisor.__init__` sets `critic_quality_min = 85` (`85.0` green threshold) and `config/cycle-policy-v1.0.yaml` sets `delta_critic_threshold = 5.0` (**5 points** on the 0–100 rubric scale). Consecutive automated failures on any node are capped at `_MAX_CONSECUTIVE_SAME_NODE_FAILURES = 2` to eliminate livelocks.

#### 7.2 Cycle Bounds (`config/cycle-policy-v1.0.yaml`)

| Cycle Key | Trigger | Bound | Exhaustion Behavior |
|-----------|---------|-------|---------------------|
| `editor_critic` | Critic score `< 85.0` and `Δscore >= 5.0` pts | `<= 3` | Route to `human` with `last_best_draft` + critique trail (`cycle_exhausted_editor_critic`) |
| `researcher` | Critic sets `re_invoke_researcher=True` (citation gap) | `<= 2` | Route to `human` with `publish-blocked: researcher cycle exhausted` |
| `human_editor` | User requests revision at `human_checkpoint` | `<= 5` | Route to `end` (auto-pause; zero auto-publish) |
| `safety` | Safety returns `recommended_action == "revise"` | `<= 2` | Force `block`; route to `human` (`safety cycle exhausted: force block`) |

---

### 8. Shared Memory Layer (`src/pred17ator/memory/`)

| Aspect | Specification |
|--------|---------------|
| **Backend** | Local **ChromaDB** (`PRED17_CHROMA_PATH`, default `./chroma_data`) |
| **Embedding model** | `sentence-transformers/all-MiniLM-L6-v2` (384 dims) with deterministic offline hash embedder fallback for offline tests |
| **Chunking** | `RecursiveCharacterTextSplitter` (max **512 tokens** per semantic paragraph, `memory/chunking.py`) |
| **Retention** | `visual_references`, `performance_metrics`, `user_feedback_history`, `style_keywords` retained **indefinitely**; `draft_text` auto-archived after **90 days** (`memory/retention.py`) |
| **Schema versioning** | Versioned collections `pred17ator_v{version}_{field}` (`models/memory.py`) |
| **PII handling** | Regex `PIIScrubber` (`config/pii-rules-v1.0.yaml`) + optional Gemini Neon LLM moderation (`P-28.memory.pii_redact`) before every write |
| **Backup & export** | Tar snapshots (`./backups/chroma_YYYYMMDD.tar.gz`) + JSON export validated against `schemas/memory_export.schema.json` (`memory/backup.py`) |

**Degradation policy:** If ChromaDB is unreachable, read calls degrade cleanly to an in-memory fallback and log a structured warning without crashing active campaigns.

---

### 9. Prompt & Tool Subsystems

#### 9.1 Prompt Library (`prompts/v1.0/` & `src/pred17ator/llm/prompts.py`)

- **Exactly 17 SHA-256-locked YAML prompt templates** live under `prompts/v1.0/<agent>/<purpose>.yaml`, pinned by version and SHA-256 digest in `config/prompts.lock.yaml` (fail-closed on version or hash mismatch).
- Rendered through Jinja2 **`SandboxedEnvironment(autoescape=False, undefined=StrictUndefined)`** (`src/pred17ator/llm/_registry.py`) so raw JSON schemas, quotes, and Markdown are never HTML-entity-corrupted.
- Every template variable passes through a **7-stage recursive sanitization pipeline** (`llm/_sanitizers.py`: NFKC normalize → strip invisible/Unicode-Tag control chars → strip HTML tags → escape Jinja delimiters → enforce length cap → injection check → PII redaction).
- Complete 17-prompt catalog lives in Doc #8 (`docs/08_prompt_library_catalog.md`).

#### 9.2 Tool Registry (`src/pred17ator/tools/registry.py`)

All external side effects implement `Tool[In_, Out_]` (`models/tools.py`), return `ToolEnvelope[Out_]`, and are dispatched through `ToolRegistry.resolve(name, agent=...)` which enforces per-agent BR-14 whitelists at runtime:

| Tool Name | Implementation | Used By | I/O Contract |
|-----------|----------------|---------|--------------|
| `x.search` | `tools/search/x_search.py` | Scout, Researcher | `XSearchInput → XSearchOutput` |
| `openrouter.image` | `tools/images/openrouter_image.py` | Visual Artist | `ImageGenInput → ImageGenOutput` (Nano Banana 3) |
| `gemini.image` | `tools/images/gemini_image.py` | Visual Artist | `ImageGenInput → ImageGenOutput` (Direct Gemini Nano Banana 3) |
| `openrouter.video` | `tools/videos/openrouter_video.py` | Visual Artist | `ImageGenInput → ImageGenOutput` (Google Omni 1.2 Flash) |
| `gemini.video` | `tools/videos/gemini_video.py` | Visual Artist | `ImageGenInput → ImageGenOutput` (Direct Gemini Interactions API) |
| `llm.image_gen` | `tools/images/llm_image_gen.py` | Visual Artist (fallback) | `ImageGenInput → ImageGenOutput` (Offline SVG) |
| `ffmpeg.video` | `tools/videos/ffmpeg_video_gen.py` | Visual Artist (fallback) | `ImageGenInput → ImageGenOutput` (Local PIL+FFmpeg MP4) |
| `clip.similarity` | `tools/images/clip_similarity.py` | Visual Artist, Critic | `ClipSimilarityInput → ClipSimilarityOutput` |
| `safety.moderate` | `tools/safety.py` | Safety Agent | `SafetyModerationInput → SafetyModerationOutput` |
| `publisher.x` | `tools/publishing/x.py` | X Publisher | `PublisherInput → PublisherOutputEnvelope` |
| `memory.query` / `memory.upsert` | `tools/memory/__init__.py` | Researcher, Topic, Analyst | `MemoryQueryInput` / `MemoryUpsertInput` |
| `analytics.x` | `tools/analytics/__init__.py` | Performance Analyst | X engagement metrics fetch |
| `notify.human` | `tools/notifications.py` | Human Checkpoint | Webhook/email push + HMAC link signing |

#### 9.3 5-Layer Pre-Supervisor Prompt-Injection Guard (`src/pred17ator/safety/injection_guard.py`)

Runs as the entry graph node (`guard`) and on external tool payloads:
1. **Unicode & Invisible Tag Stripping** — strips Unicode Tag block (`U+E0000–U+E007F`), BiDi overrides, zero-width obfuscation.
2. **Base64 / Homoglyph De-obfuscation** — decodes suspicious payloads before pattern matching.
3. **Deterministic Regex Blocklist** — detects `instruction_override`, `role_swap`, `secret_exfil`, `tool_confusion`.
4. **Optional LLM Guardrail Classifier (`P-30.guardrails.injection_check`)** — scores ambiguous payloads with fail-closed health breaker (`InjectionGuardUnhealthyError`).
5. **Untrusted-Content Delimiter Wrapping + BR-14 Tool Whitelist** — wraps external data and blocks non-whitelisted tool calls.

---

### 10. Dual-Provider Model Routing, Thinking Level & LLM Gateway

#### 10.1 Dual-Provider Architecture (No External Proxy Server)

`LLMGateway` (`src/pred17ator/llm/gateway.py`) calls providers **directly in-process via the LiteLLM Python library** (`litellm.acompletion`) — no separate proxy daemon is required. Both providers are first-class citizens selectable per campaign or globally via `PRED17_LLM_PROVIDER`:

```mermaid
flowchart LR
    STUDIO["Hybrid X Studio / CLI"] --> CAT["ModelCatalogService<br/>(5m TTL + offline fallback)"]
    CAT -->|GET /api/v1/models| OR["OpenRouter<br/>openrouter.ai"]
    CAT -->|GET /v1beta/models| GEM["Direct Google Gemini API<br/>generativelanguage.googleapis.com"]

    AG["11 Pipeline Agents"] --> GW["LLMGateway (in-process LiteLLM)<br/>thinking_level='max' default"]
    GW -->|"provider=openrouter"| OR
    GW -->|"provider=gemini"| GEM

    VA["Visual Artist"] -->|"openrouter.image / .video"| OR
    VA -->|"gemini.image / .video"| GEM
    VA -.->|"offline fallback"| LOCAL["SVG / Local FFmpeg"]

    GW --> LEDGER[("SQLite CostTracker<br/>cost_ledger.sqlite · $5.00 cap")]
    VA --> LEDGER
    GW -.-> LF["Langfuse (optional)"]
```

- **Provider Defaults & Resolution:** OpenRouter (`PRED17_OPENROUTER_API_KEY` / `OPENROUTER_API_KEY`) is the default when both keys are configured; Direct Google Gemini API resolves `PRED17_GEMINI_API_KEY` → `GEMINI_API_KEY` → `GOOGLE_API_KEY` (`settings.py:resolve_gemini_api_key`).
- **Dynamic Live Model Catalog (`ModelCatalogService`, `src/pred17ator/llm/catalog.py`):** Queries free (`$0.00`) metadata endpoints (`openrouter.ai/api/v1/{models,images/models,videos/models}` and `generativelanguage.googleapis.com/v1beta/models?pageSize=1000`), caches for 300s, supports forced `?refresh=true`, and falls back seamlessly to rich curated catalogs when offline.

#### 10.2 Thinking Level Architecture (Default `"max"` Across Both Providers)

`ThinkingLevel = Literal["minimal", "low", "medium", "high", "xhigh", "max"]` defaults to **`"max"` ("Maximum")** globally (`Settings.thinking_level = "max"`, `LLMGateway(..., thinking_level="max")`, `CampaignConfig.thinking_level = "max"`).

`resolve_effective_thinking_level(model_id, requested, provider=..., supported_efforts=...)` dynamically maps and clamps requested depth so neither OpenRouter nor Direct Gemini rejects an unsupported effort:
- On **`gemini-4-neon`** and **`gemini-4-hydrogen`**: `"max"` resolves to **`"xhigh"`** (highest native Gemini 4 reasoning tier).
- On **`gemini-4-carbon`**, **`gemini-4-argon`**, and **`gemini-3*`** models: `"max"` clamps cleanly to **`"high"`**.
- On OpenRouter models that explicitly declare `"max"` in `supported_efforts` (e.g., `anthropic/claude-opus-5.6`, `anthropic/claude-sonnet-5.6`): `"max"` is passed through natively via `extra_body={"reasoning": {"effort": "max"}}`.
- **Token & Timeout Floor Bumping:** Because thinking tokens share `max_tokens` / `maxOutputTokens`, `LLMGateway` automatically bumps **`max_tokens >= 16384`** and **`timeout_s >= 180.0`** whenever effective effort is `xhigh`/`max` (`>= 8192` / `>= 120.0s` for `high`), preventing thinking chains from truncating JSON outputs.
- **Server-Side `<thinking>` Stripping:** `strip_thinking_tags()` strips `<thinking>...</thinking>` blocks before JSON validation, storage, or UI delivery.

#### 10.3 Default Model Matrix & Unified Critic Policy

| Modality | OpenRouter Default | Direct Google Gemini API Default | Offline Fallback |
|----------|--------------------|----------------------------------|------------------|
| **Reasoning / Drafting / Critic / Safety / Analyst** | `google/gemini-4-neon` | `gemini-4-neon` (via `gemini/gemini-4-neon`) | Any catalog model via `model_override` |
| **Images** | `google/gemini-nano-banana-3` (`POST /api/v1/images`, `openrouter.image`) | `gemini-nano-banana-3` (`POST /v1beta/models/{m}:generateContent`, `gemini.image`; omits temperature/topP/topK/seed/maxOutputTokens) | `LLMImageAdapter` (`llm.image_gen`, SVG) |
| **Video (Native Audio)** | `google/gemini-omni-1.2-flash` (`POST /api/v1/videos` -> poll `GET /api/v1/videos/{id}`, `openrouter.video`) | `gemini-omni-1.2-flash` (Interactions API `POST /v1beta/interactions` -> poll `GET /v1beta/interactions/{id}` -> download URI, `gemini.video`) | `FFmpegVideoAdapter` (`ffmpeg.video`, local MP4) |

- **Google Omni 1.2 Flash (`canonical_slug: google/gemini-omni-1.2-flash-20261105`):** Supports `duration_s` `3..15s` (default `4s`), `resolution` `360p | 720p | 1080p | 4K` (default `720p`), `aspect_ratio` `16:9 | 9:16`, and **native synchronized audio always enabled** (`generate_audio` parameter intentionally omitted).
- **Critic Self-Eval Policy:** Because unified Gemini 4 Neon runs across all agents by default, `QualityCritic` sets **`allow_self_eval=True`** by default while still honoring an explicit cross-family Critic model override when configured in `config/models.yaml` or campaign settings.

#### 10.4 Cost Model & Persistent SQLite `$5.00` Budget Guard

| Component | Verified Rate | Typical Campaign Cost |
|-----------|---------------|-----------------------|
| **Gemini 4 Neon** (text/reasoning) | `$3.00 / 1M` input · `$15.00 / 1M` output | `$0.05 – $0.25` (full X thread pipeline) |
| **Nano Banana 3** (images) | `~$0.025` (1K) · `$0.05` (2K) · `$0.08` (4K) · `$0.16` (8K) | `$0.05` (2 images @ 1K) |
| **Google Omni 1.2 Flash** (video w/ audio) | **`$0.023172/s`** (360p) · **`$0.069504/s`** (720p) · **`$0.104256/s`** (1080p) · **`$0.208512/s`** (4K) | **`~$0.28`** (4s @ 720p w/ native audio) |
| **Global Hard Cap** | **`$5.00`** persistent across all campaigns (`cost_ledger.sqlite`) | Warning at `80%` (`$4.00`); `BudgetExceededError` (HTTP 402) at `$5.00` |

---

### 11. Human Checkpoints & Notifications

`pred17ator` exposes **two** real LangGraph `interrupt()` checkpoints (`src/pred17ator/graph/interrupts.py`):

1. **`topic_checkpoint` (Angle Picker):** Triggered when `pause_for_topic_selection=True` after `topic` generates 3 ranked X angles. Creator selects an angle index or supplies a custom title/angle via `POST /api/campaigns/{id}/select-topic`, resuming via `Command(resume=...)`.
2. **`human_checkpoint` (Publish Gate):** Mandatory gate after `safety`. Supports inline thread editing (`PATCH /api/campaigns/{id}/thread`), targeted AI Polish (`POST /api/campaigns/{id}/polish`), storyboard media regeneration (`POST /api/campaigns/{id}/media/regenerate`), and HMAC-SHA256-signed approve/revise/reject callbacks (`POST /review` and `GET /approve|reject?key=...&token=...`).

```mermaid
stateDiagram-v2
    [*] --> AwaitingTopic: topic_checkpoint interrupt()
    AwaitingTopic --> Running: select-topic / custom angle
    Running --> AwaitingReview: human_checkpoint interrupt()
    AwaitingReview --> Notified30: notify@T+0 (<30s SLA)
    Notified30 --> Notified60: timeout 30m -> re-notify
    Notified60 --> Notified120: timeout 60m -> re-notify
    Notified120 --> AutoPaused: timeout 120m -> end (zero auto-publish)
    AwaitingReview --> Approved: HMAC-verified approve
    AwaitingReview --> Revision: revise feedback -> editor (<=5)
    Approved --> Published: X Publisher (Dry-Run or Live)
    Published --> [*]
```

- **Notification Channels (`tools/notifications.py`):** In-app Hybrid X Studio WebSocket events (primary) plus optional Telegram, Discord, Slack webhooks and SMTP email fallback (`P-27.human_checkpoint.notification`).
- **Zero Auto-Publish Invariant (BR-01):** Timeout exhaustion always auto-pauses (`next_node="end"`).

---

### 12. Content Safety & X Platform Policy

- **Position in graph:** Immediately after `critic` and before `human_checkpoint`.
- **Fail-closed execution (`src/pred17ator/agents/safety.py`):** Runs `P-21.safety.safety_eval` at `temperature=0.0` alongside deterministic PII/injection screening. Any provider error, validation failure, or unavailable safety check fails closed (`recommended_action="block"`).
- **7 Safety Categories (`models/safety.py`):** `toxicity`, `bias`, `policy_risk`, `misinformation`, `x_policy`, `pii_leak`, `prompt_injection`.

| `safety.passed` | `risk_score` | `recommended_action` | `iteration_count["safety"]` | Supervisor `next_node` |
|-----------------|--------------|----------------------|-----------------------------|------------------------|
| `true` | `< 0.7` | `approve` | any | `human` |
| `false` | `< 0.7` | `revise` | `< 2` | `editor` |
| `false` | `< 0.7` | `revise` | `>= 2` | force `block` → `human` |
| `false` | `>= 0.7` or any HIGH flag | `block` | any | `human` (publish blocked) |

---

### 13. Evaluation Hooks

- **7-Dimension Frozen Critic Rubric (`config/critic-rubric-v1.0.yaml` & `models/critic.py`):**

| Dimension | Weight | Target | Measurement |
|-----------|-------:|--------|-------------|
| `engagement_potential` | `0.25` | `>= 85` | LLM judge + historical calibration |
| `clarity_readability` | `0.20` | `>= 75` | Readability & thread punchiness |
| `emotional_resonance` | `0.20` | `>= 70` | Narrative hook & sentiment arc |
| `trend_mood_alignment` | `0.15` | `>= 78` | Alignment with current X signals |
| `factual_accuracy` | `0.10` | `100%` | `CitationLedger` source verification |
| `platform_optimization` | `0.05` | `100%` | X `<=280` char & thread/media craft |
| `visual_synergy` | `0.05` | `>= 85` | CLIP similarity + prompt coherence |

- **Calibration & Regression Assets (`eval/`):** `eval/golden_dataset.json` (50 X items), `eval/safety_redteam.json` (20 red-team probes), `eval/critic_calibration/{runner,stats}.py`, and `tests/eval/test_critic_calibration.py` enforcing Spearman `ρ >= 0.70`, Safety P/R `>= 0.95`, and CLIP `>= 0.85`.

---

### 14. Observability & Cost Ledger (`src/pred17ator/observability/`)

- **Structured Logging (`logging_config.py` & `redaction.py`):** `structlog` JSON renderer with automatic PII/secret redaction bound to `thread_id`, `node`, `model_id`, `cost_usd_delta`, and `idempotency_key`.
- **Langfuse Export (`langfuse_exporter.py`):** Optional trace export (10% production sampling, 100% on errors and safety blocks; PII-redacted before export).
- **Persistent SQLite Cost Ledger (`cost.py`):** `cost_ledger.sqlite` records every LLM, image, and video invocation with prompt/completion tokens, latency, modality, model, and authoritative USD spend; exposed via `GET /api/budget`, `pred17ator budget`, and the Studio Budget Ledger drawer.
- **Checkpoint Replay (`scripts/replay_run.py`):** `pred17ator-replay` inspects or replays persisted runs from `checkpoints.sqlite`.

---

### 15. Resilience & Failure Modes

| Failure Mode | Detection | Recovery Strategy |
|--------------|-----------|-------------------|
| **Invalid LLM JSON / Pydantic fail** | `validate_structured_output()` | Strips `<thinking>` & fences; corrective retry with allowed/required schema keys (up to 3 attempts); escalates to `human` on exhaustion |
| **LLM rate limit / timeout** | LiteLLM exception classifier (`llm/_fallback.py`) | Exponential backoff (`config/resilience-v1.0.yaml`: 3 attempts, 1s→30s) + circuit breaker (5 failures / 60s cooldown) |
| **Image/Video API unavailable** | HTTP 4xx/5xx or missing key | Automatic fallback to `LLMImageAdapter` (SVG) or `FFmpegVideoAdapter` (local MP4) when enabled, or clean `502 Bad Gateway` toast in Studio |
| **Budget cap reached (`$5.00`)** | Pre-flight `CostTracker` check | Raises `BudgetExceededError` (HTTP `402`), marks campaign `capped`, allows viewing/exporting existing draft without further spend |
| **X API firewalled or 429** | `XSearchTool` / `XPublisher` | Honors `HTTPS_PROXY`; Scout degrades to LLM synthesis; Publisher defaults to `dry_run=True`, rolls back and saves report to `drafts/` on live failure |
| **ChromaDB unavailable** | Store health check | Degrades to read-only in-memory cache; emits warning without aborting in-flight run |
| **Process crash mid-campaign** | SQLite WAL checkpoint | `AsyncSqliteSaver` resumes cleanly from last completed node; deterministic idempotency keys prevent duplicate external posts/charges |

---

### 16. Deployment Topology

#### 16.1 Actual Self-Hosted Single-Node Deployment (Implemented in v0.2.0)

```mermaid
flowchart LR
    BROWSER["Creator Browser"] -->|"HTTP/WS :8000"| FASTAPI["pred17ator serve<br/>(FastAPI + Prebuilt React 19 SPA)"]
    FASTAPI --> GRAPH["LangGraph Runtime<br/>(Python 3.14.11 · uv)"]
    GRAPH --> CKPT[("checkpoints.sqlite<br/>(AsyncSqliteSaver WAL)")]
    GRAPH --> CAMP[("campaigns.sqlite")]
    GRAPH --> COST[("cost_ledger.sqlite<br/>($5.00 global cap)")]
    GRAPH --> CHROMA[("chroma_data/")]
    FASTAPI --> MEDIA[("drafts/images & drafts/videos")]
    GRAPH -->|"HTTPS (Direct)"| OR["openrouter.ai"]
    GRAPH -->|"HTTPS (Direct)"| GEM["generativelanguage.googleapis.com"]
    GRAPH -->|"HTTPS (optional HTTPS_PROXY)"| XAPI["api.x.com"]
    GRAPH -.->|"Optional"| LF["Langfuse"]
```

- **Local Launch:** `uv run pred17ator serve --host 127.0.0.1 --port 8000` (serves both `/api/*` and the prebuilt React SPA at `/`).
- **Kubernetes Deployment:** Production-ready Helm chart at `deploy/helm/pred17ator/` (`Deployment`, `Service`, `PVC`, `HPA` targeting `:8000` and `GET /api/health`), validated by `tests/unit/test_k8s_manifests.py`.

#### 16.2 Future Phase-3 Production-Hardening Targets (Not Yet Implemented)

Multi-replica PostgreSQL checkpointer (`postgres_checkpointer.py` is implemented and tested, optional at runtime), container image build pipelines, Prometheus `/metrics` scraping, Grafana dashboards, and OIDC multi-user authentication are deferred to Phase 3.

---

### 17. Security Architecture

```mermaid
flowchart TD
    L1["L1: 5-Layer InjectionGuard<br/>(Unicode tags, base64, regex, P-30, delimiters)"] --> L2["L2: BR-14 ToolRegistry Whitelist<br/>(runtime per-agent allowlist)"]
    L2 --> L3["L3: Pydantic StrictModel<br/>(extra=forbid, frozen=True)"]
    L3 --> L4["L4: Server-Side <thinking> Stripping<br/>& Regex + P-28 PII Redaction"]
    L4 --> L5["L5: Fail-Closed X SafetyAgent<br/>(P-21, 7 categories, risk < 0.7)"]
    L5 --> L6["L6: HMAC-SHA256 Human Checkpoint<br/>& Dry-Run Default Publish Gate"]
    L6 --> L7["L7: Media Path-Traversal Confinement<br/>+ SVG CSP: sandbox + X-Content-Type-Options: nosniff"]
```

- **Data Residency:** All checkpoints, campaigns, media assets, cost ledger entries, and ChromaDB embeddings remain strictly on user-controlled infrastructure. External egress is limited to **`openrouter.ai`**, **`generativelanguage.googleapis.com`**, and **`api.x.com`** (plus optional configured notification webhooks / Langfuse).
- **Secrets:** Managed via `.env` (gitignored) or Kubernetes Secrets; never logged (`repr=False` on `Settings` secret fields) and scanned via `detect-secrets`, `bandit`, `ruff S`, and `pip-audit`.

---

### 18. Configuration & Versioning (`config/` & `prompts/`)

All configuration YAMLs are Git-tracked, schema-validated at startup (`src/pred17ator/config/loader.py`), and governed by `config/CHANGELOG-config.md` and `prompts/CHANGELOG-prompts.md`:

| File | Purpose |
|------|---------|
| `config/default.yaml` | Cycle bounds (`3/2/5/2`), thresholds, `$5.00` cost cap, notification SLA, default fallback |
| `config/routing-v1.0.yaml` | 21 priority-ordered deterministic Supervisor routing rules |
| `config/cycle-policy-v1.0.yaml` | Cycle limits (`3/2/5/2`), `delta_critic_threshold: 5.0`, exhaustion behaviors |
| `config/models.yaml` | Per-agent model routing (`google/gemini-4-neon`), temperatures, token/timeout defaults |
| `config/visual-providers.yaml` | Dual-provider image/video registry (`openrouter.image`, `openrouter.video`, `gemini.image`, `gemini.video`, `llm.image_gen`, `ffmpeg.video`) |
| `config/critic-rubric-v1.0.yaml` | 7 frozen Critic rubric dimensions & weights (ADR-0017) |
| `config/thresholds.yaml` | CLIP (`0.85`), Spearman (`0.70`), Safety P/R (`0.95`), Topic Selector ranking weights |
| `config/pii-rules-v1.0.yaml` | Deterministic regex PII scrubbing patterns |
| `config/resilience-v1.0.yaml` | Retry (`3` attempts, 1s–30s backoff) & circuit breaker (`5` failures, 60s recovery) |
| `config/perf-budgets-v1.0.yaml` | Performance latency/memory budgets |
| `config/prompts.lock.yaml` | Fail-closed version & SHA-256 lockfile for all 17 YAML prompts in `prompts/v1.0/` |

---

### 19. Phased Delivery View

| Phase | Status in v0.2.0 | Scope |
|-------|------------------|-------|
| **Phase 1 — Core X Pipeline** | **Shipped** | Guard, Supervisor, Scout, Topic Selector, `topic_checkpoint`, Researcher, X Writer, Editor, Critic, `human_checkpoint` (HMAC), X Publisher (Dry-Run + Live), ChromaDB, SQLite WAL checkpoints, `$5.00` SQLite Cost Ledger |
| **Phase 2 — Dual-Provider Media, Safety & Hybrid X Studio** | **Shipped** | Visual Artist (Nano Banana 3 images + Google Omni 1.2 Flash native-audio video across OpenRouter & Direct Gemini API), fail-closed X `SafetyAgent`, `ModelCatalogService` dynamic pickers, default `"max"` Thinking Level, FastAPI `:8000` + React 19/TS/Vite/Tailwind CSS v4 Hybrid X Studio, Helm chart |
| **Phase 3 — Analytics Loop & Enterprise Hardening** | **Partial / Planned** | `PerformanceAnalyst` wired (`phase3_enabled`) + PostgreSQL checkpointer ready; enterprise OIDC/TOTP, Prometheus `/metrics`, Grafana dashboards, and automated scheduled cron scans deferred |

---

### 20. Resolved & Open Architectural Questions

| # | Question | Status / Resolution |
|---|----------|---------------------|
| OQ-1 | Video provider selection | **Resolved (ADR-0043):** Latest Google Omni video **`google/gemini-omni-1.2-flash`** (OpenRouter + Direct Gemini Interactions API) with local `FFmpegVideoAdapter` fallback |
| OQ-2 | Multi-platform vs focused scope | **Resolved (ADR-0041):** 100% X-only scope (`Platform = Literal["x"]`) for maximum UX & reliability |
| OQ-3 | Frontend architecture | **Resolved (ADR-0042):** FastAPI `:8000` + WebSockets + React 19 / TypeScript / Vite / Tailwind CSS v4 Hybrid X Studio |
| OQ-4 | Scaled vector store & checkpointer trigger | **Open (Phase 3):** Stay on local ChromaDB + `AsyncSqliteSaver` WAL until daily runs `> 50`; migrate to PostgreSQL checkpointer (`postgres_checkpointer.py`) and hosted vector store via `schemas/memory_export.schema.json` export when needed |

---

### Appendix A — Glossary

| Term | Definition |
|------|------------|
| **Agent / Node** | Async LangGraph node function `(GraphState) -> dict[str, Any]` isolated under `src/pred17ator/agents/`. |
| **GraphState** | The 38-field `TypedDict` in `src/pred17ator/graph/state.py` checkpointed by `AsyncSqliteSaver`. |
| **Hybrid X Studio** | The FastAPI `:8000` + React 19/TS/Vite/Tailwind CSS v4 creator workspace (`src/pred17ator/web/` + `frontend/studio/`). |
| **Thinking Level** | Reasoning effort setting (`"minimal".."max"`, default `"max"`) resolved per provider/model by `resolve_effective_thinking_level()`. |
| **Hub-and-spoke** | Topology where `supervisor` is the sole router and sole writer of `routing_decision` and `iteration_count` (BR-02). |
| **`StrictModel`** | Frozen, extra-forbidden Pydantic v2 base (`strict=False` for safe JSON/LLM coercion) in `models/base.py`. |
| **Ephemeral state** | Volatile per-run scratch (`tool_cache`, `prompt_render_buffer`) never written to checkpoints. |

### Appendix B — Traceability Matrix (PRD v2.0 ⇄ HLD v2.0)

| PRD Section | HLD Section |
|-------------|-------------|
| §1 Executive Summary & Requirements Mapping | §1, §3.1, §4.1 |
| §2 Core Functional Requirements (1–8) | §3.1, §10 |
| §3 User Stories (US-01..US-05) | §3.3, §5.3, §11, §13 |
| §4 High-Level Architecture & Cycle Bounds | §5, §7 |
| Data Models & Schemas | §6 |
| Dual-Provider, Thinking Level & Cost Model (`$5.00`) | §10, §14 |
| Memory Layer & Prompt/Tool Subsystems | §8, §9 |
| Content Safety & Security Defense | §9.3, §12, §17 |
| Resilience, Operations & Deployment | §15, §16, §18 |
| Phased Delivery & Open Questions | §19, §20 |

<!-- End of HLD v2.0 -->

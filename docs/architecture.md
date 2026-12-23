# System Architecture — `OpenXAgent`

> **Scope:** Authoritative living architecture for **`OpenXAgent` (`openxagent`) v0.2.0** — a self-hosted, 100% X-only multi-agent AI content studio running on **Python 3.14.11**, **LangGraph (`>=1.1,<2.0`)**, **FastAPI + React 19**, and a **Dual-Provider LLM & Media Gateway** (**OpenRouter** + **Direct Google Gemini API**).
>
> For UI/REST/WS/X-v2 contracts see [studio-and-api.md](studio-and-api.md). For setup & operations see [operations.md](operations.md). For implemented security controls see [security.md](security.md).

---

## 1. LangGraph Hub-and-Spoke Topology

The pipeline is a single compiled `StateGraph(GraphState)` built by `src/openxagent/graph/builder.py::build_graph()`. Every campaign enters through `guard` (`InjectionGuard`) and routes through a deterministic hub-and-spoke **Supervisor** coordinating **11 agent classes** (`Supervisor` + 10 spoke agent classes — **10** wired into the active Studio graph by `web/graph_wiring.py`, with `analyst` optional/on-demand when `phase3_enabled=True`) and **2 LangGraph `interrupt()` checkpoints** (`topic_checkpoint` and `human`). All spoke agents return control exclusively to `Supervisor`; agents never import or invoke one another.

```mermaid
flowchart TD
    Entry["Studio (:8000) / CLI"] --> Guard["guard<br/>(5-Layer InjectionGuard)"]
    Guard --> Sup["supervisor<br/>(Deterministic YAML Rule Engine + CycleBoundsGuard)"]

    Sup <--> Scout["scout<br/>(Grok 4.7 Live X Search / X API v2)"]
    Sup <--> Topic["topic<br/>(TopicSelector · 3 Ranked X Angles)"]
    Sup <--> TopicCP{"topic_checkpoint<br/>(LangGraph interrupt · optional)"}
    Sup <--> Research["researcher<br/>(Chroma RAG + Live X Search · P-06/P-07)"]
    Sup <--> Writer["writer<br/>(X Single/Thread Draft · P-09/P-12)"]
    Sup <--> Visual["visual<br/>(VisualArtist · Nano Banana 3 & Omni 1.2 Flash · P-13)"]
    Sup <--> Critic["critic<br/>(7-Dim Frozen Rubric · Gate >= 85 · P-14/P-15)"]
    Sup <--> Editor["editor<br/>(Refiner & Feedback Applier · P-08/P-08b)"]
    Sup <--> Safety["safety<br/>(Fail-Closed X Safety Gate · P-21)"]
    Sup <--> Human{"human<br/>(HMAC-Signed HumanCheckpoint interrupt)"}
    Sup <--> Pub["publisher<br/>(Native Async httpx X API v2 + Dry-Run Gate)"]
    Sup <--> Analyst["analyst<br/>(PerformanceAnalyst · phase3_enabled)"]
    Sup --> EndNode(["END"])

    Sup -.-> CP[("AsyncSqliteSaver<br/>data/checkpoints.sqlite (WAL · 53 msgpack types)")]
    Sup -.-> Cost[("CostTracker<br/>data/cost_ledger.sqlite ($5.00 cap)")]
    Research -.-> Chroma[("ChromaStore<br/>data/chroma/")]
```

### 1.1 Deterministic Routing & Cycle Bounds

`Supervisor` (`src/openxagent/agents/supervisor.py`) evaluates strictly prioritized rules in `config/routing-v1.0.yaml` (priority `100` down to `5`, with `P-03.supervisor.route` as optional LLM fallback when no rule matches) using an **AST-safe boolean expression evaluator** (`src/openxagent/agents/_rule_engine.py` — strict `ast.parse(..., mode="eval")` whitelist permitting only `BoolOp`, `Compare`, `UnaryOp(Not)`, `Name`, and `Constant`, with zero `eval()`). Every `RoutingDecision` is checked by `CycleBoundsGuard` (`src/openxagent/graph/cycle_bounds.py`, configured by `config/cycle-policy-v1.0.yaml` and `config/default.yaml`):

| Counter Key | Guarded Nodes | Hard Limit | Exhaustion Target | Notes |
| :--- | :--- | :---: | :--- | :--- |
| `editor_critic` | `editor`, `critic` | **`<= 3`** | `human` | Incremented once per `editor` pass (3 full refine-and-critique rounds). |
| `researcher` | `researcher` | **`<= 2`** | `human` | Caps Critic-triggered factual citation repair (`P-07`). |
| `human_editor` | `human`, `editor` | **`<= 5`** | `end` | Caps repeated human revision cycles. |
| `safety` | `safety`, `editor` | **`<= 2`** | `human` | Force-blocks only when `not safety_output.passed` (never blocks clean drafts). |

- **Delta-Critic Early Escalation:** If consecutive Critic `overall_score` improvement is `< 5.0` points (`delta_critic_threshold`), `CycleBoundsGuard` stops looping and routes directly to `human` while preserving the highest-scoring draft (`derive_last_best_draft`).
- **Forward-Node Exemption:** Once approved, forward post-approval and terminal nodes (`publisher`, `analyst`, `end`) are never hijacked by earlier exhausted refinement counters.
- **Quality Gate:** Critic scores drafts across **7 frozen weighted dimensions** (`src/openxagent/models/critic.py`): `engagement_potential` (`0.25`), `clarity_readability` (`0.20`), `emotional_resonance` (`0.20`), `trend_mood_alignment` (`0.15`), `factual_accuracy` (`0.10`), `platform_optimization` (`0.05`), `visual_synergy` (`0.05`). Green quality band is **`>= 85.0`** (amber `70–84.99`, red `< 70`).

---

## 2. Dual-Provider LLM, Search & Media Stack

All model calls route through a unified dual-provider architecture supporting **OpenRouter** (`https://openrouter.ai/api/v1`, default) and **Direct Google Gemini API** (`https://generativelanguage.googleapis.com/v1beta`, zero aggregator hop). Every paid call performs pre-flight `CostTracker.check_budget()` enforcement and records actual spend into `data/cost_ledger.sqlite`.

| Capability | Primary Model (OpenRouter / Direct Gemini) | Adapter & Transport | Fallbacks |
| :--- | :--- | :--- | :--- |
| **Reasoning & Writing** | `google/gemini-4-neon` / `gemini-4-neon` | `LLMGateway` (`src/openxagent/llm/gateway.py` via `litellm`) | Configurable `fallback_chain` (`config/models.yaml`) |
| **Live X Trend Search** | `x-ai/grok-4.7` | `GrokXSearchClient` (`POST /api/v1/responses` + native `openrouter:web_search` `x_search`) | Auto failover between `XSearchTool` (X API v2) & Grok 4.7; graceful LLM degradation (`x_search_degraded`) |
| **Image Generation** | `google/gemini-nano-banana-3` / `gemini-nano-banana-3` | `OpenRouterImageAdapter` (`POST /api/v1/images`) & `GeminiImageAdapter` (`:generateContent`) | Pillow-verified; offline `LLMImageAdapter` (SVG) |
| **Video Generation** | `google/gemini-omni-1.2-flash` / `gemini-omni-1.2-flash` | `OpenRouterVideoAdapter` (`POST /api/v1/videos` + poll) & `GeminiVideoAdapter` (Interactions API `POST /v1beta/interactions` + poll) | `google/veo-3.1-lite` **only** when OpenRouter video storage is disabled; local `FFmpegVideoAdapter` |
| **Live Model Catalog** | Dynamic catalog across reasoning, image & video | `ModelCatalogService` (`src/openxagent/llm/catalog.py`, 5-min TTL) | Offline curated defaults |

### 2.1 Thinking Level (`"max"` Default) & Truncation Recovery
- **Default:** `thinking_level = "max"` across both OpenRouter and Direct Google Gemini API (`minimal | low | medium | high | xhigh | max`).
- **Dynamic Model Resolution (`resolve_effective_thinking_level`):** Maps `"max"` to each model's true ceiling — `"xhigh"` on `gemini-4-neon` / `gemini-4-hydrogen` / `helium`, `"high"` on `gemini-4-carbon` / `gemini-4-argon` / `gemini-3*`, and native `"max"` via `extra_body.reasoning.effort` on OpenRouter models declaring `"max"`.
- **Headroom Floors (`_compute_effective_limits`):** Because reasoning tokens share output token budgets, `LLMGateway` automatically enforces `max_tokens >= 32,768` and `timeout_s >= 240.0s` under `xhigh`/`max` (`>= 16,384` and `>= 120.0s` under `high`), clamped to `65,536` on Direct Gemini.
- **Truncation Retry & Cleanup:** If reasoning consumes `>= 80%` of `max_tokens` or finishes with `finish_reason == "length"`, `LLMGateway` steps effort down one notch (`max/xhigh -> high -> medium -> low`) and retries up to 2 times with a concise-JSON nudge. All `<thinking>` / `<thought>` blocks are stripped server-side before structured Pydantic validation.

### 2.2 Grok 4.7 Live X Search & Failover
- Controlled by `OPENXAGENT_X_SEARCH_BACKEND=auto|grok|x_api` (default `auto`) and `OPENXAGENT_GROK_X_SEARCH_MODEL=x-ai/grok-4.7` (legacy `PRED17_*` aliases remain supported automatically).
- `GrokXSearchClient` (`src/openxagent/tools/search/grok_x_search.py`) invokes OpenRouter's Responses API with native `x_search`, parsing live X posts and `url_citation` annotations into validated `XSearchHit` objects and recording authoritative `usage.cost`.
- When configured for `x_api` and X API v2 returns `401`/`403` or times out, `Scout` and `Researcher` automatically fail over to Grok 4.7 (when OpenRouter is available) or degrade cleanly to model-estimated signals (`x_search_degraded = True`).

### 2.3 Media Adapters (Nano Banana 3 & Omni 1.2 Flash)
- **Nano Banana 3 (`openrouter_image.py`, `gemini_image.py`):** Supports `512`/`1K`/`2K`/`4K`/`8K`, all 14 aspect ratios, `auto`/`opaque`/`transparent` background, `png`/`jpeg`/`webp` (quality `50–100`), style presets, negative prompt, seed, and up to 14 reference images. Direct Gemini omits sampling parameters rejected by Nano Banana 3 (`400 INVALID_ARGUMENT`) and skips `thought: true` response parts.
- **Google Omni 1.2 Flash (`openrouter_video.py`, `gemini_video.py`):** Generates `3–15s` MP4 video (default `4s`, `720p`, `16:9`) with **native synchronized audio always enabled** (`generate_audio` omitted on Omni). Verified per-second rates: `360p` `$0.023172/s`, `480p` `$0.040000/s`, `720p` `$0.069504/s` (`~$0.278` for 4s), `1080p` `$0.104256/s`, `4K` `$0.208512/s`. Optional FFmpeg framerate resampling supports `24`/`30`/`60 fps`. If OpenRouter rejects Omni because account video storage is off, `OpenRouterVideoAdapter` falls back explicitly to `google/veo-3.1-lite`.

---

## 3. `GraphState`, Activity Bus & Checkpoint Persistence

### 3.1 38-Field `GraphState` (`src/openxagent/graph/state.py`)

Every channel written by any node is declared on `GraphState(TypedDict, total=False)` so LangGraph never drops state across checkpoints:

| Group | Count | Fields | Reducer / Access Policy |
| :--- | :---: | :--- | :--- |
| **A. Run Intent & Models** | 9 | `messages`, `user_demand`, `thread_id`, `post_mode`, `llm_provider`, `reasoning_model`, `image_model`, `video_model`, `thinking_level` | `add_messages` on `messages`; overwrite on scalars |
| **B. Artifacts & Flags** | 24 | `topic_proposal`, `topic_alternatives`, `selected_topic_index`, `topic_confirmed`, `pause_for_topic_selection`, `research_brief`, `current_draft`, `edited_thread_posts`, `visual_assets`, `visual_references`, `visual_attempted`, `generate_images`, `generate_video`, `image_count`, `safety_report`, `safety_agent_enabled`, `human_approved`, `revision_requested`, `last_notified_draft_hash`, `dry_run`, `published`, `analytics_report`, `last_best_draft`, `phase3_enabled` | Latest-write wins per pass |
| **C. Append-Only Histories** | 3 | `critic_history`, `feedback_history`, `draft_history` | `operator.add` (list concatenation) |
| **D. Supervisor-Only Control** | 2 | `routing_decision`, `iteration_count` | **Supervisor-protected:** runtime-enforced in `builder.py` & `merge_state()`; non-Supervisor writes raise `RuntimeError` |

Transient caches (`tool_cache`, `prompt_render_buffer`) live separately in `EphemeralState` and are rebuilt on resume.

### 3.2 Real-Time `ActivityEvent` ContextVar Bus (`src/openxagent/models/activity.py`)
- Lives in the bottom `openxagent.models` layer so `llm`, `tools`, `agents`, `graph`, and `web` emit live events with **zero `import-linter` layer violations**.
- Binds per-task callbacks via `ContextVar` (`activity_scope(callback)` and `activity_node(node)`). Listener errors are swallowed so telemetry never crashes a pipeline run.
- Typed `ActivityKind` stream: `thinking_delta`, `token_delta`, `llm_start`, `llm_done`, `retry_notice`, `tool_call`, `tool_progress`, `tool_result`, `activity`.

### 3.3 Universal Checkpoint Resume & 53-Class Strict Msgpack Serializer
- **Async SQLite Checkpointer (`src/openxagent/graph/checkpointer.py`):** Uses `AsyncSqliteSaver` (`aiosqlite`) backed by `data/checkpoints.sqlite`. On Studio startup, any campaign previously marked `running` transitions cleanly to `interrupted` (`resumable = True`).
- **53-Class Strict Msgpack Allowlist:** `get_allowed_msgpack_modules()` introspects every public `BaseModel` and `Enum` across `openxagent.models.*` (**53 classes**, plus backwards-compatible serializer resolution for legacy `pred17ator.models.*` checkpoints) and injects them into `JsonPlusSerializer(allowed_msgpack_modules=...)` across both SQLite (`checkpointer.py`) and Postgres (`postgres_checkpointer.py`), ensuring zero unregistered-type deserialization warnings and full `LANGGRAPH_STRICT_MSGPACK=true` compatibility.
- **Universal Resume (`POST /api/campaigns/{thread_id}/resume`):** Resumes any `interrupted`, `failed`, or `capped` campaign directly from its latest saved LangGraph checkpoint (optionally raising `global_cap_usd` / `budget_cap_usd` or overriding provider/model/thinking) without re-executing completed upstream nodes.
- **Crash-Replay Idempotency:** `SideEffectLedger` (`src/openxagent/tools/idempotency.py`) persists publish receipts alongside `data/checkpoints.sqlite` (`{sqlite_path}.ledger.json`) so replaying a checkpoint never posts duplicate tweets.

---

## 4. Modular Web Backend & Unified `data/` Runtime Storage

### 4.1 Modular `src/openxagent/web/` Architecture
The Studio backend separates HTTP transport, persistence, X OAuth, real-time streaming, and LangGraph wiring cleanly within the top `openxagent.web` layer:

| Module | Responsibility |
| :--- | :--- |
| `app.py` | FastAPI factory (`create_app()`), lifespan hooks, CORS allowlist, ASGI security headers, cross-site `Origin` CSRF guard, optional `OPENXAGENT_STUDIO_API_TOKEN` bearer auth, static SPA asset serving (`src/openxagent/web/static/`) |
| `routes.py` | Thin REST, HMAC confirmation/execution callbacks (`GET`/`POST`), allowlisted HTTP `Range` media streaming, and `Origin`-validated WebSocket route handlers |
| `schemas.py` | Strict Pydantic v2 API request/response and stream frame schemas (`extra="forbid"`) |
| `manager.py` | `CampaignManager` orchestrator coordinating campaign lifecycle, LangGraph execution, and review/publish gates while delegating to 6 companion modules (`store.py`, `x_service.py`, `stream_hub.py`, `graph_wiring.py`, `projections.py`, `errors.py`) |
| `store.py` | `CampaignStore` (`aiosqlite` CRUD, WAL mode, startup interruption recovery, per-campaign `asyncio.Lock`, delete cleanup) |
| `x_service.py` | X OAuth 2.0 PKCE state/exchange, OAuth 1.0a credential verification/storage, status, disconnect |
| `stream_hub.py` | WebSocket subscriber fan-out (`Queue`), `ActivityEvent` projection, and live `cost_tick` / `error` dispatch |
| `graph_wiring.py` | `build_studio_graph()`, `LLMGateway` / `ToolRegistry` construction, on-demand safety, polish, media regen, and publish execution |
| `projections.py` | Pure `GraphState` → `CampaignDetail` projections and publish payload builders |
| `errors.py` | Typed web domain exceptions (`CampaignNotFoundError`, `CampaignBudgetError`, `HmacVerificationError`, etc.) & DI protocols |

### 4.2 Unified `data/` Runtime Storage Layout
All mutable local runtime state lives under a single gitignored `data/` directory (controlled by `OPENXAGENT_DATA_DIR=data` in `src/openxagent/settings.py`, with automatic legacy `PRED17_*` env var fallback and automatic legacy-root read fallback if an older clone still has root files):

| Path | Engine / Owner | Purpose |
| :--- | :--- | :--- |
| `data/campaigns.sqlite` | `aiosqlite` (WAL) | Studio campaign workspace state, inline edits, activity logs, receipts |
| `data/checkpoints.sqlite` | `AsyncSqliteSaver` (WAL) | LangGraph node checkpoints + `.ledger.json` side-effect idempotency log |
| `data/cost_ledger.sqlite` | `sqlite3` (WAL) | Durable `CostTracker` `cost_calls` log + `budget_settings` global/thread caps |
| `data/x_tokens.sqlite` | `sqlite3` (`chmod 0o600`, `journal_mode=MEMORY`) | Active X OAuth 2.0 User-Context tokens & optional stored OAuth 1.0a keys |
| `data/chroma/` | Embedded ChromaDB (`1.5.x`) | Persistent vector RAG memory (`ChromaStore`, offline 384-d deterministic embedder by default; export schema at `src/openxagent/memory/memory_export.schema.json`) |
| `data/drafts/{images,videos}/` | Local filesystem | Generated PNG/JPEG/WebP/SVG images and MP4 videos served via `/api/media/{kind}/{filename}` |

### 4.3 Wheel Packaging & Bundled Resource Resolution (`_paths.py`)
`openxagent` ships as a self-contained PEP 561 typed Python wheel (`src/openxagent/py.typed`, MIT-licensed with bundled `LICENSE` metadata) via Hatch `force-include`, bundling `config/*.yaml` and `prompts/v1.0/**/*.yaml` into `openxagent/_bundled/{config,prompts}` while preserving the canonical top-level `config/` and `prompts/` directories in Git checkouts. All runtime config and prompt consumers resolve assets through `src/openxagent/_paths.py` (`resolve_config_dir()`, `resolve_prompts_dir()`), which prefers an editable repository checkout when present and transparently falls back to `importlib.resources.files("openxagent") / "_bundled"` in installed wheels.

---

## 5. Active Prompt Library Index (`prompts/v1.0/`)

All **16 active prompts** are Git-tracked YAML + Jinja2 templates pinned by version and `sha256:` digest in `config/prompts.lock.yaml`. `PromptLoader` (`src/openxagent/llm/prompts.py`) fails closed on any unpinned or modified file (`PromptNotPinnedError`). *(Legacy `P-30.guardrails.injection_check` was removed because `InjectionGuard` is 100% deterministic.)*

| ID | File (`prompts/v1.0/...`) | Agent / Consumer | Purpose |
| :--- | :--- | :--- | :--- |
| `P-01.scout.signal_extract` | `scout/signal_extract.yaml` | `scout` | Extract ranked X trend & sentiment signals from Grok 4.7 / X API v2 posts |
| `P-03.supervisor.route` | `supervisor/route.yaml` | `supervisor` | Fallback next-node routing when deterministic YAML rules do not match |
| `P-05.topic.select` | `topic/select.yaml` | `topic_selector` | Propose 3 ranked X topic angles with virality, mood alignment, and citations |
| `P-06.researcher.brief_compose` | `researcher/brief_compose.yaml` | `researcher` | Synthesize Chroma RAG + live X search into a cited `ResearchBrief` |
| `P-07.researcher.citation_fix` | `researcher/citation_fix.yaml` | `researcher` | Repair specific claims flagged by Critic for factual inaccuracy |
| `P-08.editor.refine` | `editor/refine.yaml` | `editor` | Refine X draft posts using Critic rubric failures & suggestions |
| `P-08b.editor.apply_feedback` | `editor/apply_feedback.yaml` | `editor` | Apply human revision notes or Studio AI Polish instructions |
| `P-09.writer.draft_x` | `writer/draft_x.yaml` | `writer` | Draft a single X post (`<= 280` chars) or connected 3–7 tweet thread |
| `P-12.writer.partial_regen` | `writer/partial_regen.yaml` | `writer` | Regenerate a single flagged tweet/section while preserving surrounding copy |
| `P-13.visual_artist.image_prompt` | `visual_artist/image_prompt.yaml` | `visual_artist` | Craft Nano Banana 3 image prompts and Omni 1.2 Flash video storyboard prompts |
| `P-14.critic.rubric_eval` | `critic/rubric_eval.yaml` | `critic` | Score X drafts across the frozen 7-dimension rubric (`>= 85` green gate) |
| `P-15.critic.delta_explain` | `critic/delta_explain.yaml` | `critic` | Summarize score delta across refinement rounds in 1–3 sentences |
| `P-21.safety.safety_eval` | `safety/safety_eval.yaml` | `safety` | Fail-closed evaluation for toxicity, misinformation, X policy, PII, and injection |
| `P-24.publisher.x_format` | `publisher/x_format.yaml` | `publisher` | X payload verification/formatting template prior to dispatch |
| `P-27.human_checkpoint.notification` | `human_checkpoint/notification.yaml` | `human_checkpoint` | Render Human Checkpoint approval/rejection notifications (Telegram/Discord/Slack/Email) |
| `P-28.memory.pii_redact` | `memory/pii_redact.yaml` | `memory` | Optional contextual LLM PII redaction pass after deterministic regex rules |

---

## 6. Architectural Boundaries (`import-linter`)

Two hard contracts in `pyproject.toml` (`[tool.importlinter]`) are verified in CI and `pre-push` via `uv run lint-imports`:

1. **Strict Layered Architecture:**
   ```text
   openxagent.web
     └── openxagent.graph
           └── openxagent.agents
                 └── openxagent.tools | openxagent.llm | openxagent.memory | openxagent.safety
                       └── openxagent.models   (bottom SSOT + ActivityEvent bus)
   ```
   *(Documented cross-layer allowances are explicitly enumerated in `pyproject.toml` — e.g., spoke agents reading `GraphState`, `safety/pii.py` re-exporting `memory/pii.py`, offline media adapters calling `LLMGateway`, and `Supervisor` checking `CostTracker`.)*
2. **Mutual Agent Independence:** All 11 agent modules (`supervisor`, `scout`, `topic_selector`, `researcher`, `writer`, `visual_artist`, `editor`, `critic`, `safety`, `publisher`, and optional on-demand `analyst`) are strictly prohibited from importing one another.

---

## 7. Key Architecture Decisions

| # | Decision | Choice | Rationale |
| :---: | :--- | :--- | :--- |
| **D1** | **Platform Scope** | 100% X (Twitter) only | Eliminates multi-platform schema/policy drift and focuses every prompt, UI surface, and publisher contract on high-craft X posts and threads. |
| **D2** | **Orchestration** | LangGraph `1.x` hub-and-spoke + AST-safe YAML `Supervisor` | Deterministic priority routing via whitelisted AST evaluator (zero `eval()`), first-class `interrupt()` checkpoints, and bounded cycles (`3 / 2 / 5 / 2`) keep orchestration auditable and crash-resumable. |
| **D3** | **LLM & Thinking** | Dual-Provider (OpenRouter + Direct Gemini), `gemini-4-neon`, `"max"` thinking | Avoids vendor lock-in while maximizing draft/critique quality; automatic token/timeout headroom prevents reasoning from starving structured JSON. |
| **D4** | **Live X Search** | Grok 4.7 (`x-ai/grok-4.7`) via OpenRouter Responses API + auto failover | Provides live cited X trends even when X API v2 search bearer tokens return 401/403 or `api.x.com` is firewalled. |
| **D5** | **Media Stack** | Nano Banana 3 images + Google Omni 1.2 Flash video (`veo-3.1-lite` storage-off fallback) | Unified Google media quality with native synchronized video audio (`~$0.28`/4s at 720p) and zero-cost SVG/FFmpeg offline fallbacks. |
| **D6** | **X Publishing** | Native async `httpx` X API v2 + OAuth 2.0 PKCE (`127.0.0.1`) + `$0` manual fallback | Eliminates third-party X SDK / v1.1 dependencies, complies with Dec 2026+ `console.x.com` OAuth 2.0 requirements, and honors `HTTPS_PROXY` natively. |
| **D7** | **Budget Guard** | Persistent WAL SQLite `cost_ledger.sqlite` with `$5.00` global pre-flight cap | Survives restarts without an external proxy service; live-adjustable via `PATCH /api/budget/cap` and `ResumeBanner`. |
| **D8** | **State & Checkpoints** | Unified `data/` SQLite WAL + 53-class strict-msgpack `AsyncSqliteSaver` | Keeps repo root clean, enables zero-warning `LANGGRAPH_STRICT_MSGPACK=true` resume, and isolates `data/x_tokens.sqlite` (`0o600`). |
| **D9** | **Studio Frontend** | Flattened `frontend/` React 19 + TS + Tailwind v4 SPA (Dark-Only Obsidian & Gold) | Compiled into `src/openxagent/web/static/` for single-command `openxagent serve` hosting with WebSocket live streaming and zero polling storms. |
| **D10** | **Quality & Safety** | Frozen 7-dim Critic rubric (`>= 85`), fail-closed `SafetyAgent`, mandatory human approval | Zero auto-publish invariant; inline edits/polish automatically invalidate prior safety and approval gates. |

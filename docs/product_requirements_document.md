<!-- Doc version: 2.0 · Last updated: 2026-12-22 · Status: Production-synced (Round 2 · X-Only · Dual Provider · Hybrid X Studio) -->
<!-- v2.0 changelog: Full reconciliation with pred17ator v0.2.0: 100% X-only scope (removed legacy single-post/long-form multi-platform targets), Python 3.14.11 + uv >= 0.14.0, FastAPI :8000 + React 19/TypeScript/Vite/Tailwind CSS v4 Hybrid X Studio (removed broken mockup JPGs), Dual-Provider LLM & Media Gateway (OpenRouter + Direct Google Gemini API), unified Gemini 4 Neon with default Maximum Thinking Level ("max"), Nano Banana 3 images, latest Google Omni 1.2 Flash video (`google/gemini-omni-1.2-flash`), live dynamic model pickers, persistent SQLite $5.00 global budget cap, AsyncSqliteSaver WAL checkpoints, 13-value NextNode (adding topic_checkpoint), 33-field GraphState, and standardized Critic quality green gate >= 85.0. -->

# Product Requirements Document (PRD) — `pred17ator`

## 1. Executive Summary & Vision

**`pred17ator`** (`v0.2.0`) is a self-hosted, **100% X (Twitter)-focused** multi-agent AI content studio for a solo creator. It turns a single topic brief or trend scan into a researched, fact-checked, visually illustrated, safety-screened, human-approved **X single post or connected 3–7 tweet thread** with synchronized images and short-form video, publishes via Tweepy v2 (with Dry-Run protection on by default), and tracks spend against a hard persistent **`$5.00`** global SQLite budget cap.

The system is built on open-source orchestration (**LangGraph `>=1.1,<2.0`** with **`AsyncSqliteSaver`**), a **FastAPI + React 19 / TypeScript / Tailwind CSS v4** Hybrid X Studio (`:8000`), and a **Dual-Provider LLM & Media Gateway** supporting both **OpenRouter** (with live searchable catalogs across all reasoning, image, and video models) and **Direct Google Gemini API** (`generativelanguage.googleapis.com/v1beta`).

### Requirements-to-Agents Mapping Table

| Requirement | Agent(s) Responsible | Key Mechanism |
|---|---|---|
| 1. Topic Selection | Trend & Mood Scout + Topic Selector + `topic_checkpoint` | Live X search (`XSearchTool`) + 3 scored angles with citations + interactive human angle selection |
| 2. Writing X Posts & Threads | Researcher + X Thread Writer | RAG over ChromaDB memory + verified `CitationLedger` + X single-post (`<=280` chars) or 3–7 tweet thread adaptation |
| 3. Creating Images & Videos | Visual Artist | **Nano Banana 3** (`google/gemini-nano-banana-3`) images + **Google Omni 1.2 Flash** (`google/gemini-omni-1.2-flash`) native-audio short clips via OpenRouter or Direct Gemini API (with deterministic idempotency & style gate) |
| 4. Refine Quality | Editor / Refiner + Quality Critic | Bounded Editor↔Critic loop + 7-dimension frozen rubric (green gate `>= 85.0`) + inline Composer & AI Polish |
| 5. Handle Demands & Feedback | Pre-Supervisor 5-Layer Injection Guard + Deterministic Supervisor + Human Checkpoint | Real LangGraph `interrupt()` + `Command(resume=...)` with HMAC-signed callbacks; zero auto-publish |
| 6. Provide Feedback & Insights | Quality Critic + Performance Analyst | Structured 7-dim rubric + `v1 ↔ v2` diffs + post-publish engagement report & memory writeback |
| 7. Track Trending & Public Moods | Trend & Mood Scout | On-demand & scheduled X v2 API trend/sentiment scanning with graceful LLM fallback |
| 8. Dual Provider & Thinking Control | `LLMGateway` + `ModelCatalogService` + Hybrid X Studio | Live OpenRouter vs Direct Gemini toggle, dynamic model pickers, Thinking Level defaulting to **Maximum (`"max"`)** |

---

## 2. Core Functional Requirements (Enumerated)

1. **Topic Selection** — Data-driven proposal of 3 ranked X angles with virality, mood alignment, novelty scores, and source citations, paused at `topic_checkpoint` for human selection or custom angle override.
2. **Writing X Posts & Threads** — Generate crisp X single posts (`<= 280` chars) or connected 3–7 tweet threads tailored to the creator's voice, with hashtags and per-tweet visual cue mapping.
3. **Creating Images & Videos** — Generate visually coherent PNG/WebP stills (**Google Nano Banana 3**, `1K–8K`) and 3–15s native-audio MP4 clips (**Google Omni 1.2 Flash**, default `4s` @ `720p` `16:9`) via either OpenRouter or Direct Google Gemini API, with offline SVG/FFmpeg fallbacks.
4. **Refine Quality** — Automated Editor↔Critic refinement plus interactive inline tweet editing (with 250-amber/280-red character rings), word-level `v1 ↔ v2` diffs, and targeted AI Polish pills.
5. **Handle Demands & Feedback** — Conversational refinement and strict human-in-the-loop approval via real LangGraph interrupts (`topic_checkpoint` and `human_checkpoint`).
6. **Provide Feedback & Insights** — Transparent 7-dimension Critic score breakdowns, Safety audit flags, SQLite budget ledger, and post-publish performance writeback to ChromaDB memory.
7. **Track Latest Trending & Public Moods** — X v2 API search (`XSearchTool`, honoring `HTTPS_PROXY`) with graceful degradation when X API access is rate-limited or firewalled.
8. **Dual-Provider Flexibility & Maximum Reasoning** — First-class OpenRouter and Direct Google Gemini API execution with live searchable model catalogs and **Maximum (`"max"`)** default Thinking Level across both providers.

---

## 3. User Stories & Acceptance Criteria

- **US-01 (X Topic Selection):** As a creator, I can enter a brief (e.g., *"AI agent reliability in production"*) and receive 3 ranked X topic proposals with virality/mood scores and citations within 60 seconds, then select one or supply a custom angle at `topic_checkpoint`.
  - **Acceptance:** Proposals include source citations, composite ranking scores, and interrupt cleanly for human choice (`AT-089`).
- **US-02 (X Drafting, Inline Editing & AI Polish):** As a creator, I can review an X post or 3–7 tweet thread alongside its storyboard, edit tweets inline with live 280-char counter rings, or request targeted AI Polish (e.g., *"sharpen hook on Tweet 1"*), regenerating only the targeted section while preserving full revision history.
  - **Acceptance:** Every tweet respects `<= 280` chars, inline edits persist across browser reloads (`?campaign=<id>`), and `v1 ↔ v2` diffs are preserved (`AT-090`).
- **US-03 (Visual Storyboard & Style Consistency):** As a creator, I can attach generated **Nano Banana 3** images and **Google Omni 1.2 Flash** native-audio video clips to specific tweets, adjust aspect ratio / resolution / prompt, and regenerate individual assets without re-running the text pipeline.
  - **Acceptance:** Real Pillow-verified images and `ffprobe`-verified MP4s stream via HTTP `Range`, idempotency keys prevent double-billing on replay, and automated CLIP style checks target `>= 0.85` cosine similarity (`AT-026`, `AT-027`).
- **US-04 (Human Checkpoint & Zero Auto-Publish):** As a creator, I am notified when a campaign reaches `human_checkpoint`, inspect the full thread, visuals, Critic score, and Safety verdict, and explicitly approve (Dry-Run or Live X publish), revise, or reject via HMAC-signed tokens.
  - **Acceptance:** Notification SLA `< 30s`; timeout auto-pauses with zero auto-publish (`AT-092`, `AT-104`).
- **US-05 (Post-Publish Insights & Memory Loop):** As a creator, after live publishing I receive a structured performance report with engagement deltas and automatic PII-redacted writeback into ChromaDB memory.
  - **Acceptance:** Genuine publish receipts trigger honest analytics reporting and PII-redacted ChromaDB writeback (zero fabricated metrics).

---

## 4. High-Level Architecture (LangGraph Stateful Graph)

The system is a **hub-and-spoke LangGraph `StateGraph`** (`langgraph >=1.1,<2.0`) where the deterministic YAML **Supervisor** is the sole router across 11 specialized agents and 2 interactive human checkpoints (`topic_checkpoint` and `human_checkpoint`).

```mermaid
graph TD
    User["Hybrid X Studio (:8000) / CLI"] --> Guard["5-Layer Injection Guard"]
    Guard --> Supervisor["Deterministic YAML Supervisor"]
    Supervisor --> Scout["Trend & Mood Scout"]
    Supervisor --> Topic["Topic Selector"]
    Topic --> TopicGate{"topic_checkpoint (interrupt)"}
    TopicGate --> Supervisor
    Supervisor --> Researcher["Researcher"]
    Supervisor --> Writer["X Thread Writer"]
    Supervisor --> Visual["Visual Artist (Nano Banana 3 / Omni 1.2 Flash)"]
    Supervisor --> Critic["Quality Critic (7-dim Rubric · >= 85)"]
    Supervisor --> Editor["Editor / Refiner"]
    Supervisor --> Safety["Content Safety Agent (PII + Injection + X Policy)"]
    Supervisor --> Human{"human_checkpoint (HMAC interrupt)"}
    Human -->|Revise| Supervisor
    Human -->|Approved| Publisher["X Publisher (Tweepy v2 + Dry-Run)"]
    Publisher --> Analyst["Performance Analyst"]
    Analyst --> Memory["ChromaDB Shared Memory (PII-redacted)"]
    Supervisor -.-> Checkpointer["AsyncSqliteSaver (checkpoints.sqlite · WAL)"]
    Supervisor -.-> Ledger["SQLite CostTracker (cost_ledger.sqlite · $5.00 cap)"]

    style Safety fill:#FF4444,stroke:#FF4444
    style Guard fill:#FFC857,stroke:#FFC857
```

> **Termination Guarantee:** Every cycle is strictly bounded by `CycleBoundsGuard` and `GraphState.iteration_count` (persisted in `AsyncSqliteSaver`). No infinite loops and no auto-publish paths exist.

---

## 5. Cycle Bounds (Normative)

All limits are externalized in `config/cycle-policy-v1.0.yaml` and `config/default.yaml` and checked by `Supervisor` on every transition:

| Cycle | Trigger | Guard | Exhaustion Behavior |
|---|---|---|---|
| `editor_critic` | Critic score `< 85.0` OR rubric fail | `iteration_count["editor_critic"] <= 3` AND `ΔCritic >= 5` points (0–100 scale) per pass | Escalate to `human_checkpoint` with best draft + full critique trail |
| `researcher` | Critic flags `factual_accuracy < 100%` OR citation gap | `iteration_count["researcher"] <= 2` | Flag missing citations and surface to `human_checkpoint` |
| `human_editor` | Human requests revisions after checkpoint | `iteration_count["human_editor"] <= 5` (configurable) | Auto-pause; notify user; zero auto-publish |
| `safety` | Safety `recommended_action == "revise"` | `iteration_count["safety"] <= 2` | Force `recommended_action = "block"`; route to `human_checkpoint` |

---

## 6. Prompt Strategy, Tool Registry & Memory Layer

### Prompt Library
- Directory: `prompts/v1.0/` (**17** Git-tracked YAML + Jinja2 templates, rendered with `autoescape=False` so LLM prompts are never HTML-entity corrupted).
- Fail-closed integrity: every prompt ID, version, and SHA-256 digest is pinned in `config/prompts.lock.yaml` and audited in `prompts/CHANGELOG-prompts.md`.

### Agent Tool Registry (`src/pred17ator/tools/registry.py`)
Wired identically across both **Hybrid X Studio** (`web/manager.py`) and **CLI** (`cli.py`):
- `x.search` — `XSearchTool` (X API v2 recent search, `HTTPS_PROXY`-aware).
- `openrouter.image` / `gemini.image` — `OpenRouterImageAdapter` & `GeminiImageAdapter` (**Nano Banana 3**, Pillow-verified) + `llm.image_gen` SVG fallback.
- `openrouter.video` / `gemini.video` — `OpenRouterVideoAdapter` & `GeminiVideoAdapter` (**Google Omni 1.2 Flash**, native audio) + `ffmpeg.video` local fallback.
- `clip.similarity` — `ClipSimilarityTool` style consistency check (`>= 0.85` target).
- `x.publish` — `XPublisher` (Tweepy v2 thread/media publisher with default `dry_run=True` gate and SQLite `SideEffectLedger` idempotency).

### Memory Layer (`src/pred17ator/memory/`)
- **Backend:** Local **ChromaDB** (`1.5.x`, native Rust HNSW) with `sentence-transformers/all-MiniLM-L6-v2` (384-dim, cached singleton) and deterministic offline embedder fallback for tests.
- **Chunking:** Semantic splitting (`max 512` tokens) via `langchain-text-splitters`.
- **Retention:** Style guides and feedback retained indefinitely; old drafts archivable after 90 days (`memory/retention.py`).
- **PII Redaction:** Deterministic regex `PIIScrubber` (`config/pii-rules-v1.0.yaml`) + optional LLM moderation pass (`memory/_llm_moderation.py`) before storage in ChromaDB.
- **Backup / Restore:** JSON export/import validated against `schemas/memory_export.schema.json` (`src/pred17ator/memory/backup.py`).

---

## 7. Supervisor Design & Authoritative Data Contracts

The **Supervisor** (`src/pred17ator/agents/supervisor.py`) evaluates 21 descending-priority deterministic rules from `config/routing-v1.0.yaml` (`<= 200 ms` p95), falling back to `google/gemini-4-neon` only for ambiguous human instructions.

### `RoutingDecision` (`src/pred17ator/models/routing.py`)
```python
NextNode = Literal[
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
]  # 13 canonical values
```

### `WriterOutput` (`src/pred17ator/models/writer.py`, X-Only)
```python
class XThreadAdaptation(StrictModel):
    thread_posts: list[str]
    hashtags: list[str] = Field(default_factory=list)
    media_attachments: list[str] = Field(default_factory=list)
    mode: Literal["single", "thread"] = "thread"

class WriterOutput(VersionedModel):
    draft_markdown: str
    x_thread: XThreadAdaptation
    confidence_score: float
    sources: list[str]
    word_count: int
```

### `SafetyOutput` (`src/pred17ator/models/safety.py`, Fail-Closed X Policy)
```python
class SafetyFlag(StrictModel):
    category: Literal[
        "toxicity", "bias", "policy_risk", "misinformation",
        "x_policy", "pii_leak", "prompt_injection",
    ]
    severity: Literal["low", "medium", "high"]
    description: str
    source_text_snippet: str

class SafetyOutput(VersionedModel):
    passed: bool
    risk_score: float  # 0.0–1.0 (default threshold 0.7)
    flags: list[SafetyFlag]
    x_policy_safe: bool
    recommended_action: Literal["approve", "revise", "block"]
```

### `GraphState` (`src/pred17ator/graph/state.py`)
`GraphState(TypedDict, total=False)` defines **38 typed channels** persisted via `AsyncSqliteSaver` (WAL mode, `checkpoints.sqlite`), covering user intent, dual-provider runtime overrides (`llm_provider`, `reasoning_model`, `image_model`, `video_model`, `thinking_level`), `topic_proposal` + `selected_angle`, `research_brief`, `current_draft` + `draft_history`, `visual_assets` + `visual_attempted`, `critic_history`, `safety_report`, `feedback_history`, `routing_decision`, `iteration_count`, `human_approved`, `dry_run`, `publish_receipts`, `analytics_report`, and cumulative cost tracking. Full channel-by-channel specs live in [Doc #7](07_interface_and_contract_specifications.md).

---

## 8. Dual-Provider Model Stack, Thinking Level & Cost Model

| Role | OpenRouter Default | Direct Gemini API Default | Pricing & Key Behavior |
|---|---|---|---|
| **Reasoning / Agents / Polish** | `google/gemini-4-neon` | `gemini-4-neon` | `$3.00 / 1M` in · `$15.00 / 1M` out+thinking · `1M` ctx / `65K` out · **Default Thinking Level: `"max"`** (resolves to `"xhigh"`, auto-bumping `max_tokens >= 16384` & `timeout_s >= 180s`) |
| **Image Generation** | `google/gemini-nano-banana-3` | `gemini-nano-banana-3` | `~$0.045 / image` (`1K–8K`, 14 aspect ratios, PNG/WebP Pillow-verified) |
| **Video Generation** | `google/gemini-omni-1.2-flash` | `gemini-omni-1.2-flash` | Native synchronized audio always on · `3–15s` · `360p` (`$0.023/s`), **`720p` default (`$0.0695/s`, `~$0.28` for 4s)**, `1080p` (`$0.104/s`), `4K` (`$0.209/s`) |
| **Dynamic Model Catalog** | Live `/api/v1/{models,images/models,videos/models}` (480+ text, 69 image, 36 video) | Live `/v1beta/models` (75 Gemini models) | Cached 5m via `ModelCatalogService` (`GET /api/providers/models`) with curated offline fallback |

### Realistic Per-Campaign Cost & Global Budget Guard

| Component | Typical Cost | Guard Mechanism |
|---|---|---|
| Full 11-agent text pipeline (Gemini 4 Neon, Max thinking) | `$0.25 – $0.65` | Pre-flight `CostTracker.check_budget()` + authoritative `usage.cost` / local price table |
| Images (1–2 Nano Banana 3 stills) | `$0.05 – $0.10` | Deterministic idempotency key `{thread_id}:visual:{iteration}:{idx}` |
| Video (1× 4s `720p` Omni 1.2 Flash clip w/ native audio) | `~$0.28` (`$0.09` at `360p`) | Pre-flight budget check + HTTP 402 on cap breach |
| **Typical Full Campaign Total** | **`$0.55 – $1.05`** | **Hard global persistent SQLite cap: `$5.00` (`cost_ledger.sqlite`)** with 80% UI warning |

---

## 9. Quality Critic Rubric (Frozen 7-Dimension Weights — ADR-0017)

| Dimension | Weight | Measurement | Target |
|---|---:|---|---|
| `engagement_potential` | 25% | Hook strength, bookmarkability, scroll-stop clarity | `>= 85` |
| `clarity_readability` | 20% | Sentence variety, scannability, zero fluff | `>= 80` |
| `emotional_resonance` | 20% | Voice authenticity & narrative arc | `>= 80` |
| `trend_mood_alignment` | 15% | Relevance to live X conversation & sentiment | `>= 78` |
| `factual_accuracy` | 10% | Verified `CitationLedger` source backing | `100%` cited |
| `platform_optimization` | 5% | Strict `<= 280` char pacing, thread flow, clean hashtags | `100%` |
| `visual_synergy` | 5% | Visual prompt alignment & CLIP style check (`>= 0.85`) | `>= 85` |

- **Green Quality Gate:** Composite weighted score **`>= 85.0 / 100`** (`critic_quality_min = 85.0` in `config/thresholds.yaml` and `Supervisor`).
- **Self-Evaluation Policy:** Unified Gemini 4 Neon defaults to `allow_self_eval=True`; operators may optionally select a distinct Critic model via the live OpenRouter model picker.
- **Calibration Gate:** Spearman correlation `rho >= 0.70` (with bootstrap CI and `NaN -> hard_fail`) against the 50-item X golden dataset in `eval/golden_dataset.json` (`tests/eval/test_critic_calibration.py`).

---

## 10. Hybrid X Studio UI/UX Overview

Legacy Streamlit pages and AI-generated mockup JPGs are retired. The production interface is **Hybrid X Studio** (`frontend/studio/` compiled into `src/pred17ator/web/static/`, served by FastAPI on `:8000`) — combining Typefully's calm X composer, Linear's crisp typography, and Runway's visual storyboard:
- **TopBar & `ModelSettingsModal`:** Provider toggle (`OpenRouter` vs `Google Gemini API`), searchable live pickers for Reasoning / Image / Video models, **Thinking Level** segmented control defaulting to **`Maximum`**, live `$spend / $5.00` badge, dark/light theme toggle.
- **Core Workspace:** `ZenLauncher` → 3-angle `AnglePicker` → inline `XThreadComposer` (250-amber/280-red `CharRing`, auto-save, AI Polish) + `StoryboardCanvas` (Nano Banana 3 & Omni 1.2 Flash resolution/duration/cost controls) + `CompanionRail` (Critic rubric, Safety gate, Pipeline Inspector `v1 ↔ v2` diff, Budget Drawer) → `PublishModal` (Dry-Run + Live X publish with Cancel initial focus) + `CampaignSidebar` (`?campaign=<id>` URL sync).
- See [Doc #5](05_ui_ux_design_specifications_and_mockup_deck.md) for full UI/UX specifications, flows, and component contracts.

---

## 11. Security, Privacy & Non-Functional Requirements

- **Data Residency:** Zero persistent storage of user drafts or memory outside user-controlled infrastructure (local SQLite + ChromaDB); LLM/media inference uses user-selected third-party APIs (`openrouter.ai`, `generativelanguage.googleapis.com`) and X (`api.x.com`) under their respective DPAs.
- **Prompt-Injection Defense:** Mandatory pre-Supervisor 5-layer `InjectionGuard` (Unicode-tag stripping, pre-HTML injection blocklist, length cap, delimiter isolation, tool allowlist).
- **Content Safety Agent:** Fail-closed X policy, PII leak, injection, and toxicity screening before `human_checkpoint`.
- **Latency Budgets:**
  - Full X campaign with Omni 1.2 Flash video: **`<= 10 min` typical** (`<= 45 min` committed p50 ceiling, excluding human review).
  - Text + Nano Banana 3 images (no video): **`<= 4 min` typical** (`<= 12 min` committed p50).
  - Deterministic Supervisor routing decision: **`<= 200 ms` p95**.
- **Quality & CI Gates:** Single hard-fail CI pipeline (`.github/workflows/pr.yml`) enforcing `ruff`, `black`, `mypy --strict`, `lint-imports` (layered + agent-isolation), `bandit`, `pip-audit`, and `pytest --cov` (`>= 85%` combined line+branch coverage) plus Playwright GUI E2E.

---

## 12. Delivery Status & Roadmap

| Phase | Scope | Status |
|---|---|---|
| **Phase 1 & 2 (Delivered in `v0.2.0`)** | 11-agent LangGraph X pipeline, `AsyncSqliteSaver`, 5-layer `InjectionGuard`, fail-closed X `SafetyAgent`, `Nano Banana 3` + `Google Omni 1.2 Flash` visual storyboard, **Dual Provider (OpenRouter + Direct Gemini API)**, **Default Maximum Thinking Level**, live dynamic model catalog, persistent SQLite `$5.00` global budget guard, **Hybrid X Studio** (FastAPI `:8000` + React 19/TS/Vite/Tailwind), Tweepy v2 Dry-Run/Live X publisher, Helm chart (`deploy/helm/pred17ator/`), `>= 85%` coverage & Playwright human-mimicking E2E | **Implemented & Verified** |
| **Phase 3 (Optional Enterprise Hardening)** | Multi-user OIDC/TOTP auth, Postgres checkpointer HA, Prometheus `/metrics` + Grafana dashboards, SOPS/Vault secret rotation, automated scheduled trend daemons, GDPR `/dsr/*` endpoints, Pinecone scale-out migration | **Deferred / Clearly Labeled Targets** |

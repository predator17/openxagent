# pred17ator

> **Self-hosted, X-only multi-agent AI content studio** built on **LangGraph (`>=1.1,<2.0`)**, **FastAPI + React 19 / TypeScript / Tailwind CSS v4**, and a **Dual-Provider LLM & Media Gateway** (**OpenRouter** + **Direct Google Gemini API**). Go from a single sentence to a researched, visually illustrated, safety-screened, human-approved **X (Twitter) post or thread** — powered by **Gemini 4 Neon** (default **Maximum** Thinking Level), **Nano Banana 3** images, and **Google Omni 1.2 Flash** video with native audio, guarded by an iron-clad persistent **`$5.00`** global SQLite budget cap.

---

## System Overview

```mermaid
graph TD
    User["Hybrid X Studio (:8000) / CLI"] --> Guard["5-Layer Injection Guard"]
    Guard --> Supervisor["Deterministic YAML Supervisor"]
    Supervisor --> Scout["Trend & Mood Scout"]
    Supervisor --> Topic["Topic Selector"]
    Topic --> TopicGate{"Topic Checkpoint (interrupt)"}
    Supervisor --> Researcher["Researcher"]
    Supervisor --> Writer["X Thread Writer"]
    Supervisor --> Visual["Visual Artist (Nano Banana 3 / Omni 1.2 Flash)"]
    Supervisor --> Critic["Quality Critic (7-dim Rubric · Gate >= 85)"]
    Supervisor --> Editor["Editor / Refiner"]
    Supervisor --> Safety["Content Safety Agent (PII + Injection + X Policy)"]
    Supervisor --> Human{"Human Review Checkpoint (HMAC interrupt)"}
    Human -->|Revise| Editor
    Human -->|Approved| Publisher["X Publisher (Native X API v2 + Dry-Run Gate)"]
    Publisher --> Analyst["Performance Analyst"]
    Supervisor -.-> Checkpointer["AsyncSqliteSaver (checkpoints.sqlite · WAL)"]
    Supervisor -.-> Ledger["Persistent CostTracker (cost_ledger.sqlite · $5.00 cap)"]
```

- **100% X (Twitter) focus** — single posts (`<= 280` chars) and connected 3–7 tweet threads, hashtags, per-tweet image/video attachments, interactive 3-angle topic selection, inline tweet editing with 280-char counter rings, AI Polish presets, native async **X API v2** live thread + image/chunked-video publishing (**OAuth 2.0 PKCE** 1-click Connect + **OAuth 1.0a** keys, with Dry-Run safety gate enabled by default), and a zero-API-cost manual fallback (**`Open in X`**, **`Copy Thread`**, and 1-click Storyboard media **`Download`**).
- **Dual-Provider LLM & Media Architecture (OpenRouter + Direct Google Gemini API):**
  - **Reasoning / Writing / Critique / Safety:** **`google/gemini-4-neon`** (OpenRouter) or **`gemini-4-neon`** (Direct Google Gemini API via `generativelanguage.googleapis.com`, 1M context / 65K output, structured JSON outputs).
  - **Default Maximum Thinking Level (`"max"`):** Selectable across `Minimal`, `Low`, `Medium`, `High`, `XHigh`, and **`Maximum`** (default across **both** OpenRouter and Direct Gemini API). Dynamically resolves to each model's true maximum (`"xhigh"` for `gemini-4-neon`/`hydrogen`, `"high"` for `gemini-4-carbon`/`argon`/`gemini-3*`, `"max"` on OpenRouter models supporting it), auto-bumps `max_tokens >= 16384` and `timeout_s >= 180s` so reasoning tokens never starve JSON output, and strips raw `<thinking>` blocks server-side.
  - **Live Dynamic Model Pickers:** `GET /api/providers/models` (`ModelCatalogService`) fetches the live OpenRouter reasoning, image, and video catalogs (plus Direct Gemini models) with 5-minute caching and offline curated fallback, letting you pick any model directly inside the Studio UI.
  - **Live X Trend & Signal Search (Grok 4.7 Live X Search):** **`x-ai/grok-4.7`** via OpenRouter Responses API (`POST /api/v1/responses` + native `openrouter:web_search` `x_search`), returning live cited X posts with pre-flight budget enforcement, authoritative `usage.cost` recording, and automatic 401/403 failover from X API v2 (`PRED17_X_SEARCH_BACKEND=auto|grok|x_api`).
  - **Image Generation:** **`google/gemini-nano-banana-3`** via OpenRouter (`POST /api/v1/images`) or Direct Gemini (`POST /v1beta/models/gemini-nano-banana-3:generateContent`), `1K`–`8K`, all 14 aspect ratios, `Auto`/`Opaque`/`Transparent` background, `PNG`/`JPEG`/`WebP` (quality `50`–`100`), style presets, negative prompt, and seed — Pillow-verified with offline SVG fallback (`LLMImageAdapter`).
  - **Video Generation:** **`google/gemini-omni-1.2-flash`** (`google/gemini-omni-1.2-flash-20261105`) via OpenRouter (`POST /api/v1/videos`) or Direct Gemini Interactions API (`POST /v1beta/interactions`), `3–15s` (default `4s`), `360p` / `480p` / `720p` / `1080p` / `4K` (default `720p`, `~$0.28` for 4s), `16:9` / `9:16` / `1:1` / `4:3` / `3:4` / `21:9`, **Sound & Music** toggle + audio direction prompt (native synchronized audio on Omni, toggleable on Veo 3.1), `24`/`30`/`60 fps`, camera motion presets, negative prompt, and seed (`FFmpegVideoAdapter` local fallback).
- **Iron-clad persistent budget guard + runtime Global Cap control:** WAL-mode SQLite `cost_ledger.sqlite` persists every LLM, X-search, image, and video call across restarts with pre-flight `check_budget()` (HTTP 402 `BudgetExceededError`), authoritative OpenRouter `usage.cost` extraction, verified Direct Gemini price tables, and live runtime Global/Campaign cap updates via `PATCH /api/budget/cap` and `ResumeBanner` (persisted across restarts in `budget_settings`).
- **Obsidian & Brushed Gold Dark Studio + Granular Media Parameters + Universal Checkpoint Resume:** Dark-only **"Noir & Gold"** workspace (`#08080A` obsidian / `#D4AF37` brushed gold) featuring `Grok 4.7 Live X` indicator, collapsible `Media Parameters` controls across `ZenLauncher`, `ModelSettingsModal`, and per-asset `StoryboardCanvas` drawers, `LiveActivityFeed` (real-time streamed model thinking tokens, backend LLM/tool/search activity feed, ticking `MM:SS` timer, and zero polling storm), and one-click **Resume from Checkpoint** (`POST /api/campaigns/{id}/resume` + auto-opened Global/Campaign cap overrides on `ResumeBanner`) backed by strict-msgpack-safe `AsyncSqliteSaver` checkpoints.
- **No auto-publish, ever:** Real LangGraph `interrupt()` + `Command(resume=...)` backed by `AsyncSqliteSaver` and HMAC-signed approve/reject tokens.

---

## Tech Stack

| Layer | Technology |
| :--- | :--- |
| **Runtime** | **Python 3.14.11** managed by `uv` (`>= 0.14.0`) · strict typing (`mypy --strict`) · `pred17ator v0.2.0` |
| **Orchestration** | `langgraph` (`>=1.1,<2.0`) · `AsyncSqliteSaver` (`aiosqlite`) · deterministic YAML rule engine |
| **LLM / Media Gateway** | Dual-provider **OpenRouter** + **Direct Google Gemini API** (`litellm` + `httpx`, `ModelCatalogService`, default `google/gemini-4-neon`, `google/gemini-nano-banana-3`, `google/gemini-omni-1.2-flash`) |
| **Web Studio Backend** | **FastAPI** + **Uvicorn** + **WebSockets** on port `:8000` (REST API, live stream, `/api/providers/models`, media `Range` serving, HMAC callbacks) |
| **Web Studio Frontend** | **React 19 + TypeScript + Vite + Tailwind CSS v4** SPA (`frontend/studio/`, prebuilt into `src/pred17ator/web/static/`, Obsidian & Brushed Gold dark-only theme, `LiveActivityFeed`, `ResumeBanner`, `lucide-react` icons) |
| **Vector Memory** | **ChromaDB** (`1.5.x`, native Rust HNSW) + `sentence-transformers` (cached singleton) + PII redaction + JSON backup/restore (`schemas/memory_export.schema.json`) |
| **Publishing & Search** | **X (Twitter) only** — native async `httpx` **X API v2** (`XPublisher` + `XTokenStore`, OAuth 2.0 PKCE & RFC 5849 OAuth 1.0a, `/2/media/upload` images/chunked MP4 video + `/2/tweets` thread chaining) + `$0` manual `Open in X` / `Copy Thread` fallback + `GrokXSearchClient` (`x-ai/grok-4.7` native `x_search` via OpenRouter) / `XSearchTool` (with `HTTPS_PROXY` support) |
| **Observability & Safety** | `structlog`, `langfuse` (v5, PII-scrubbed), 5-layer `InjectionGuard`, regex `PIIScrubber`, SQLite `CostTracker` |

---

## Project Structure

```text
pred17ator/
├── src/pred17ator/
│   ├── agents/           # 11 specialised LangGraph nodes + deterministic Supervisor
│   ├── config/           # Typed YAML loaders, settings, semver/CHANGELOG validation
│   ├── graph/            # StateGraph topology (38-field GraphState), AsyncSqliteSaver, cycle bounds, interrupts
│   ├── llm/              # Dual-provider gateway (OpenRouter + Direct Gemini), ModelCatalogService, JSON fixer, prompt loader
│   ├── memory/           # ChromaStore, chunking, PII redaction, writeback, backup/restore
│   ├── models/           # Pydantic v2 contracts (X-only single source of truth)
│   ├── observability/    # Persistent SQLite CostTracker, structlog, redaction, Langfuse
│   ├── safety/           # 5-layer prompt-injection guard & PII facade
│   ├── scripts/          # Checkpoint replay CLI (`pred17ator-replay`)
│   ├── tools/            # OpenRouter + Direct Gemini image/video adapters, X search/publish, idempotency, resilience
│   ├── web/              # FastAPI REST/WebSocket server, CampaignManager, static SPA bundle
│   ├── cli.py            # Typer CLI (`pred17ator serve|run|status|budget|doctor`)
│   └── settings.py       # Pydantic Settings loader
├── frontend/studio/      # React 19 + TypeScript + Vite + Tailwind CSS v4 Hybrid X Studio SPA source
├── config/               # Versioned YAML configs (routing, models, visual-providers, rubric, thresholds) + CHANGELOG-config.md
├── prompts/v1.0/         # 17 Git-tracked YAML + Jinja2 prompts (SHA-256 locked) + CHANGELOG-prompts.md
├── schemas/              # JSON Schema for memory export/restore (`memory_export.schema.json`)
├── eval/                 # Critic calibration harness, 50-item X golden dataset, 20-item safety red-team set
├── deploy/helm/          # Kubernetes Helm chart (`deploy/helm/pred17ator/`, FastAPI :8000, PVC, HPA, Service)
├── tests/                # unit / integration / e2e / eval / security / perf / meta / ui (Playwright) / acceptance
├── docs/                 # Living architecture specs (PRD + Docs #02–#13), inventory, forensic report & ops notes
├── pyproject.toml        # Python 3.14.11 toolchain, deps, lint/type/import-linter (layered + agent-isolation) config
└── uv.lock               # Locked 100% binary-wheel dependency graph (Py 3.14.11)
```

---

## Getting Started

### Prerequisites

- **Python 3.14.11** (installed automatically by `uv`)
- **`uv` ≥ 0.14.0**
- **Node.js ≥ 22** & `npm` *(only required if rebuilding the React SPA in `frontend/studio/`)*

### 1. Install dependencies

```bash
git clone https://github.com/predator17/pred17ator.git && cd pred17ator
uv python install 3.14.11
uv sync --all-extras --all-groups --frozen
```

### 2. Configure environment

```bash
cp .env.example .env
```

Set at least one LLM/media provider key (`PRED17_OPENROUTER_API_KEY` and/or `PRED17_GEMINI_API_KEY`):

| Variable | Required? | Purpose |
| :--- | :---: | :--- |
| `PRED17_OPENROUTER_API_KEY` | Recommended | OpenRouter key for Gemini 4 Neon, Nano Banana 3, Omni 1.2 Flash & 480+ live catalog models |
| `PRED17_GEMINI_API_KEY` / `GEMINI_API_KEY` | Recommended | Direct Google Gemini API key (`generativelanguage.googleapis.com/v1beta`, zero aggregator hop) |
| `PRED17_LLM_PROVIDER` | Optional | Default provider: `openrouter` (default) or `gemini` |
| `PRED17_THINKING_LEVEL` | Optional | Default thinking level: `max` (default) · `xhigh` · `high` · `medium` · `low` · `minimal` |
| `PRED17_VIDEO_MODEL` | Optional | Default video model (default `google/gemini-omni-1.2-flash`) |
| `PRED17_COST_CAP_USD` / `PRED17_GLOBAL_COST_CAP_USD` | Recommended | Hard global spend cap in USD (default `5.0`; adjustable live via `PATCH /api/budget/cap`) |
| `PRED17_X_SEARCH_BACKEND` / `PRED17_GROK_X_SEARCH_MODEL` | Optional | Live X search backend (`auto` \| `grok` \| `x_api`, default `auto`) and Grok model (default `x-ai/grok-4.7`) |
| `PRED17_X_BEARER_TOKEN` | Optional | Optional direct X API v2 bearer token (auto-fails over to Grok 4.7 on 401/403) |
| `PRED17_X_OAUTH2_CLIENT_ID` / `CLIENT_SECRET` | Optional | 1-click OAuth 2.0 PKCE X Connect in Studio (auto-refreshing tokens persisted in `x_tokens.sqlite`, `0o600`) |
| `PRED17_X_API_KEY` / `SECRET` / `ACCESS_TOKEN` / `ACCESS_TOKEN_SECRET` | Optional | OAuth 1.0a live X API v2 publishing (`dry_run=True` and `$0` `Open in X` / `Copy Thread` / media download work without credentials) |
| `HTTPS_PROXY` / `NO_PROXY` | Optional | Proxy tunnel for `api.x.com` if X is firewalled (e.g., `http://127.0.0.1:8118`; keep `NO_PROXY=openrouter.ai,generativelanguage.googleapis.com`) |
| `PRED17_HMAC_SECRET` | Production | Secret for HMAC-signed `/approve` & `/reject` callbacks |

### 3. Verify installation

```bash
uv run pred17ator doctor
uv run pytest -m "not slow and not live_llm" -q
```

### 4. Launch Hybrid X Studio (`:8000`)

```bash
uv run pred17ator serve --host 127.0.0.1 --port 8000
```

Open **http://127.0.0.1:8000** to craft in the **Obsidian & Brushed Gold** dark Studio: switch between **OpenRouter** and **Direct Google Gemini API**, search live reasoning/image/video model catalogs, set **Thinking Level** (default **Maximum**), watch real-time streamed model thinking and backend tool activity over WebSocket (`LiveActivityFeed`), resume any interrupted or capped run from its exact LangGraph checkpoint (`ResumeBanner`), pick from 3 parallel-generated cited X angles, edit tweets inline with 280-char gold counter rings and `v1 ↔ v2` diffs, generate/attach **Nano Banana 3** images and **Google Omni 1.2 Flash** native-audio video clips, approve via real LangGraph HITL checkpoints, connect your X account via **OAuth 2.0 PKCE** or **OAuth 1.0a** for native X API v2 thread + media/video publishing (or post at `$0` API cost via **`Open in X`**, **`Copy Thread`**, and media **`Download`**), and audit every cent in the SQLite budget ledger.

### CLI Commands

```bash
uv run pred17ator doctor                                                  # Validate configs, lockfile & 17 prompts
uv run pred17ator serve --port 8000                                       # Start FastAPI + React Hybrid X Studio
uv run pred17ator run "AI agents in 2026" --provider openrouter --thinking-level max --dry-run
uv run pred17ator status                                                  # List SQLite checkpoint threads
uv run pred17ator budget                                                  # Inspect persistent SQLite spend vs $5.00 cap
uv run pred17ator-replay --db checkpoints.sqlite                          # Inspect recorded checkpoint transitions
```

### Rebuilding the React SPA (Optional)

```bash
cd frontend/studio && npm ci && npx tsc --noEmit && npm run build
```

Vite compiles the production bundle directly into `src/pred17ator/web/static/`, served by FastAPI on `:8000`.

---

## Quality Gates

```bash
uv run ruff format --check .
uv run black --check --target-version py314 .
uv run ruff check .
uv run mypy --strict --explicit-package-bases src tests
uv run lint-imports
uv run bandit -r src -c pyproject.toml
uv run detect-secrets-hook --baseline .secrets.baseline
uv run pytest -m "not slow and not live_llm" --cov=pred17ator --cov-branch --cov-fail-under=85
```

---

## Documentation

See [docs/document_inventory.md](docs/document_inventory.md) for the complete index of all 19 living specifications (`PRD`, Docs `#02`–`#13`, operational notes, changelogs, and forensic audit proof).

---

## License

Proprietary — All rights reserved. Unauthorized copying, modification, distribution, or use of this software is strictly prohibited.

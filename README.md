# pred17ator

> **Self-hosted, X-only multi-agent AI content studio** built on **LangGraph 1.3**, **FastAPI + React/TypeScript**, and **OpenRouter**. Go from a single sentence to a researched, visually illustrated, safety-screened, human-approved **X (Twitter) thread or post** — with an iron-clad persistent **`$5.00`** global budget cap.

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
    Supervisor --> Visual["Visual Artist (Nano Banana 3 / Veo 3.1 Lite)"]
    Supervisor --> Critic["Quality Critic (7-dim Rubric)"]
    Supervisor --> Editor["Editor / Refiner"]
    Supervisor --> Safety["Content Safety Agent (PII + Injection + Policy)"]
    Supervisor --> Human{"Human Review Checkpoint (HMAC interrupt)"}
    Human -->|Revise| Editor
    Human -->|Approved| Publisher["X Publisher (Tweepy v2 + Dry-Run Gate)"]
    Publisher --> Analyst["Performance Analyst"]
    Supervisor -.-> Checkpointer["AsyncSqliteSaver (checkpoints.sqlite)"]
    Supervisor -.-> Ledger["Persistent CostTracker (cost_ledger.sqlite · $5.00 cap)"]
```

- **100% X (Twitter) focus** — threads (`<= 280` chars per tweet), single posts, hashtags, per-tweet image/video attachments, interactive topic selection, inline tweet editing, Gemini Neon polish, and Tweepy v2 publishing (with Dry-Run safety gate enabled by default).
- **Unified OpenRouter model stack:**
  - **Reasoning / Writing / Critique / Safety:** `google/gemini-4-neon` (1M context, structured JSON outputs, capped `reasoning_effort`).
  - **Image Generation:** `google/gemini-nano-banana-3` via OpenRouter `POST /api/v1/images` (`1K`–`8K`, PNG/WebP Pillow-verified).
  - **Video Generation:** `google/veo-3.1-lite` via OpenRouter `POST /api/v1/videos` (async submit → poll → MP4 download, `$0.03–$0.08/s`).
- **Iron-clad `$5.00` global budget guard:** WAL-mode SQLite `cost_ledger.sqlite` persists every LLM, image, and video call across restarts with pre-flight `check_budget()` and authoritative OpenRouter `usage.cost` extraction.
- **No auto-publish, ever:** Real LangGraph `interrupt()` + `Command(resume=...)` backed by `AsyncSqliteSaver` and HMAC-signed approve/reject tokens.

---

## Tech Stack

| Layer | Technology |
| :--- | :--- |
| **Runtime** | **Python 3.14.11** managed by `uv` (`>= 0.14.0`) · strict typing (`mypy --strict`) |
| **Orchestration** | `langgraph` (`>=1.1,<2.0`) · `AsyncSqliteSaver` (`aiosqlite`) · YAML rule engine |
| **LLM / Media Gateway** | Unified OpenRouter via `litellm` + `httpx` (`google/gemini-4-neon`, `google/gemini-nano-banana-3`, `google/veo-3.1-lite`) |
| **Web Studio Backend** | **FastAPI** + **Uvicorn** + **WebSockets** on port `:8000` (REST API, live stream, media `Range` serving, HMAC callbacks) |
| **Web Studio Frontend** | **React 19 + TypeScript + Vite + Tailwind CSS** SPA (`frontend/studio/`, prebuilt into `src/pred17ator/web/static/`) |
| **Vector Memory** | **ChromaDB** (`1.5.x`, native Rust HNSW) + `sentence-transformers` (cached singleton) + PII redaction |
| **Publishing & Search** | **X (Twitter) only** — `tweepy` v2 (`XPublisher`) + `XSearchTool` |
| **Observability & Safety** | `structlog`, `langfuse` (v5, PII-scrubbed), 5-layer `InjectionGuard`, `PIIScrubber`, SQLite `CostTracker` |

---

## Project Structure

```text
pred17ator/
├── src/pred17ator/
│   ├── agents/           # 11 specialised LangGraph nodes + deterministic Supervisor
│   ├── config/           # Typed YAML loaders, settings, semver/CHANGELOG validation
│   ├── graph/            # StateGraph topology, AsyncSqliteSaver, cycle bounds, interrupts
│   ├── llm/              # OpenRouter gateway, fallback chain, JSON fixer, prompt loader
│   ├── memory/           # ChromaStore, chunking, PII redaction, writeback, backup
│   ├── models/           # Pydantic v2 contracts (X-only single source of truth)
│   ├── observability/    # Persistent SQLite CostTracker, structlog, redaction, Langfuse
│   ├── safety/           # 5-layer prompt-injection guard & PII facade
│   ├── scripts/          # Checkpoint replay CLI (`pred17ator-replay`)
│   ├── tools/            # OpenRouter image/video adapters, X search/publish, idempotency
│   ├── utils/            # Dependency-free ID, time, and retry helpers
│   ├── web/              # FastAPI REST/WebSocket server, CampaignManager, static SPA
│   ├── cli.py            # Typer CLI (`pred17ator serve|run|status|budget|doctor`)
│   └── settings.py       # Pydantic Settings loader
├── frontend/studio/      # React + TypeScript + Vite + Tailwind X Studio SPA source
├── config/               # Versioned YAML configs (routing, models, rubric, thresholds)
├── prompts/v1.0/         # Git-tracked YAML + Jinja2 prompts (SHA-256 locked)
├── deploy/helm/          # Kubernetes Helm chart (FastAPI :8000, PVC, HPA, Service)
├── tests/                # unit / integration / e2e / eval / security / meta / ui (Playwright)
├── docs/                 # Architecture specs & verified forensic audit report
├── pyproject.toml        # Python 3.14 toolchain, deps, lint/type/import-linter config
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

Set at minimum:

| Variable | Required? | Purpose |
| :--- | :---: | :--- |
| `PRED17_OPENROUTER_API_KEY` | **Required** | OpenRouter API key for Gemini 4 Neon, Nano Banana 3, and Veo 3.1 Lite |
| `PRED17_COST_CAP_USD` / `PRED17_GLOBAL_COST_CAP_USD` | Recommended | Hard global spend cap in USD (default `5.0`) |
| `PRED17_X_BEARER_TOKEN` | Optional | Live X trend search (`XSearchTool`) |
| `PRED17_X_API_KEY` / `SECRET` / `ACCESS_TOKEN` / `ACCESS_SECRET` | Optional | Live X publishing (`dry_run=True` works without credentials) |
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

Open **http://127.0.0.1:8000** in your browser to launch campaigns, pick from ranked X topic proposals, watch live WebSocket agent telemetry, edit tweets inline with 280-char counters and word-level diffs, generate/attach Nano Banana 3 images & Veo 3.1 Lite clips, approve via real LangGraph HITL checkpoints, dry-run or publish to X, and audit every cent in the SQLite budget ledger.

### CLI Commands

```bash
uv run pred17ator doctor                               # Validate configs, lockfile & prompts
uv run pred17ator serve --port 8000                    # Start FastAPI + React X Studio
uv run pred17ator run "AI agents in 2026" --dry-run    # Run an X campaign from CLI
uv run pred17ator status                               # List SQLite checkpoint threads
uv run pred17ator budget                               # Inspect persistent SQLite spend vs cap
uv run pred17ator-replay --db checkpoints.sqlite       # Inspect recorded checkpoint transitions
```

### Rebuilding the React SPA (Optional)

```bash
cd frontend/studio && npm ci && npm run build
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
uv run pytest -m "not slow and not live_llm"
```

---

## License

Proprietary — All rights reserved. Unauthorized copying, modification, distribution, or use of this software is strictly prohibited.

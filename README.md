# pred17ator

> **Self-hosted, 100% X-only multi-agent AI content studio** built on **Python 3.14.11**, **LangGraph (`>=1.1,<2.0`)**, **FastAPI + React 19 / TypeScript / Tailwind CSS v4**, and a **Dual-Provider LLM & Media Gateway** (**OpenRouter** + **Direct Google Gemini API**). Go from a single idea to a researched, visually illustrated, safety-screened, human-approved **X post or thread** — powered by **Gemini 4 Neon** (default **Maximum** Thinking Level), **Grok 4.7 Live X Search**, **Nano Banana 3** images, and **Google Omni 1.2 Flash** native-audio video, guarded by an iron-clad persistent **`$5.00`** SQLite budget cap.

---

## Highlights

- **Obsidian & Brushed Gold Dark Studio (`:8000`):** Calm, dark-only workspace (`ZenLauncher`, `AnglePicker`, `LiveActivityFeed` real-time thinking & tool stream over WebSocket, `ResumeBanner` universal checkpoint resume, `XThreadComposer` with live connected `@handle` & 280-char `CharRing`, 55/45 `StoryboardCanvas`, AI Polish presets, `v1 ↔ v2` diffs, and elevated **`Publish to X`** controls on `TopBar`, `CompanionRail`, and `StoryboardCanvas`).
- **Dual-Provider AI Gateway & Default `"max"` Thinking:** Switch seamlessly between **OpenRouter** and **Direct Google Gemini API** (`google/gemini-4-neon` / `gemini-4-neon`), browse live catalogs via `GET /api/providers/models`, and run at default **Maximum** thinking depth with automatic token/timeout headroom (`>= 32,768` tokens / `240s` on `xhigh`/`max`) and server-side `<thinking>` stripping.
- **Grok 4.7 Live X Search:** `x-ai/grok-4.7` via OpenRouter Responses API (`openrouter:web_search` `x_search`) delivers cited live X trends with automatic failover from X API v2 (`PRED17_X_SEARCH_BACKEND=auto|grok|x_api`).
- **Nano Banana 3 Images & Google Omni 1.2 Flash Video:** Pillow-verified `1K–8K` images (14 aspect ratios, style/background/format/seed controls) and `3–15s` `360p–4K` MP4 videos with native synchronized audio (`~$0.28` for 4s at 720p; `veo-3.1-lite` fallback only when OpenRouter video storage is off, plus offline SVG/FFmpeg fallbacks).
- **Native Async `httpx` X API v2 Publishing & Dec 2026+ OAuth 2.0 PKCE:** 1-click browser login (`XConnectModal` default Tab 1 with `http://127.0.0.1:8000/api/x/oauth/callback` + Legacy OAuth 1.0a Tab 2), auto-refreshing tokens in `data/x_tokens.sqlite` (`0o600`), `/2/media/upload` images, chunked `/2/media/upload/{initialize,{id}/append,{id}/finalize}` + `STATUS` polling for MP4 videos, `/2/tweets` thread chaining, smart media placement, durable `SideEffectLedger` idempotency, Dry-Run gate, and `$0` manual **`Open in X`** / **`Copy Thread`** / **`Download`** fallback.
- **Zero Auto-Publish & `$5.00` SQLite Budget Guard:** Fail-closed `SafetyAgent` (`P-21`) + mandatory HMAC-signed human approval (automatically invalidated on inline edit/polish) + persistent `data/cost_ledger.sqlite` cap adjustable live via `PATCH /api/budget/cap`.

---

## Repository Layout

```text
pred17ator/
├── src/pred17ator/
│   ├── agents/          # 11 LangGraph agents (Supervisor + 10 mutually independent spokes)
│   ├── config/          # Typed YAML loaders, semver & CHANGELOG-config.md validator
│   ├── graph/           # StateGraph (38-field GraphState), AsyncSqliteSaver (53 msgpack classes), cycle bounds, interrupts
│   ├── llm/             # Dual-provider LLMGateway, ModelCatalogService, fail-closed PromptLoader
│   ├── memory/          # Persistent ChromaStore, PII redactor, backup/restore + memory_export.schema.json
│   ├── models/          # Strict Pydantic v2 contracts (X-only SSOT) & ActivityEvent ContextVar bus
│   ├── observability/   # Persistent SQLite CostTracker, structlog, PIIScrubber, optional Langfuse
│   ├── safety/          # 5-layer deterministic InjectionGuard & PII facade
│   ├── tools/           # OpenRouter & Direct Gemini media adapters, Grok 4.7 / X search, native X API v2 publisher & OAuth
│   ├── web/             # Modular FastAPI server (app, routes, schemas, manager, store, x_service, stream_hub, graph_wiring, projections, errors, static/)
│   ├── cli.py           # Typer CLI (serve | run | status | budget | doctor | replay)
│   └── settings.py      # Centralized Pydantic Settings (PRED17_* env & data/ paths)
├── frontend/            # Flattened React 19 + TypeScript + Vite + Tailwind CSS v4 Studio SPA
├── config/              # Active YAML configs (default, models, routing, cycle-policy, thresholds, visual-providers, pii-rules, resilience, prompts.lock) + CHANGELOG-config.md
├── prompts/v1.0/        # 16 SHA-256-locked YAML + Jinja2 prompts
├── docs/                # 5 concise living engineering specifications
├── tests/               # unit / integration / e2e / eval (calibration + datasets) / security / ui (Playwright) / meta
└── data/                # Gitignored runtime state (campaigns, checkpoints, cost_ledger, x_tokens [0600], chroma/, drafts/)
```

---

## Quickstart

### Prerequisites
- **Python `3.14.11`** (managed automatically by **`uv >= 0.14.0`**)
- **Node.js `>= 22`** & `npm` *(only required if editing `frontend/`; prebuilt SPA ships in `src/pred17ator/web/static/`)*

### 1. Install & Configure

```bash
git clone https://github.com/predator17/pred17ator.git && cd pred17ator
uv python install 3.14.11
uv sync --all-extras --all-groups --frozen
cp .env.example .env && chmod 600 .env
```

Set at least one provider key in `.env`:
- **`PRED17_OPENROUTER_API_KEY`** — OpenRouter (`google/gemini-4-neon`, `x-ai/grok-4.7`, `google/gemini-nano-banana-3`, `google/gemini-omni-1.2-flash`)
- **`PRED17_GEMINI_API_KEY`** — Direct Google Gemini API (`generativelanguage.googleapis.com/v1beta`)
- *(Optional for live X posting)* **`PRED17_X_OAUTH2_CLIENT_ID`** + **`PRED17_X_OAUTH2_CLIENT_SECRET`** with `http://127.0.0.1:8000/api/x/oauth/callback` registered byte-for-byte in `console.x.com` (see [docs/operations.md](docs/operations.md))

### 2. Verify & Launch Studio (`:8000`)

```bash
uv run pred17ator doctor
uv run pred17ator serve --host 127.0.0.1 --port 8000
```

Open **http://127.0.0.1:8000** in your browser.

### Rebuilding the Frontend (Optional)

```bash
cd frontend && npm ci && npx tsc --noEmit && npm run build
```

---

## CLI Commands

```bash
uv run pred17ator serve --host 127.0.0.1 --port 8000     # Start FastAPI + Hybrid X Studio
uv run pred17ator run "AI agents in 2026" --dry-run      # Execute one X campaign from CLI
uv run pred17ator status                                 # List persisted checkpoint thread IDs
uv run pred17ator budget                                 # Show SQLite spend vs $5.00 global cap
uv run pred17ator doctor                                 # Validate configs, changelog, 16 prompts & keys
uv run pred17ator replay <thread_id>                     # Inspect checkpoint state (alias: pred17ator-replay)
```

---

## Quality Gates

```bash
uv run ruff format --check . && uv run black --check --target-version py314 . && uv run ruff check .
uv run mypy --strict --explicit-package-bases src tests
uv run lint-imports
uv run bandit -r src -c pyproject.toml && uv run detect-secrets-hook --baseline .secrets.baseline
uv run pytest -m "not slow and not live_llm and not ui" --cov=pred17ator --cov-branch --cov-fail-under=85 -q
uv run pytest tests/ui/ -q
```

---

## Documentation

| Document | Contents |
| :--- | :--- |
| [docs/architecture.md](docs/architecture.md) | 11-agent LangGraph topology, cycle bounds, dual-provider + Grok 4.7 + media stack, 38-field `GraphState`, Activity Bus, 53-class msgpack resume, modular `web/` & `data/` layout, 16-prompt index, `import-linter` contracts, and Key Decisions |
| [docs/studio-and-api.md](docs/studio-and-api.md) | Obsidian & Brushed Gold Studio UX & components, complete FastAPI REST & WebSocket (`/api/campaigns/{id}/stream`) API reference, and native async `httpx` X API v2 chunked upload & OAuth 2.0 PKCE contracts |
| [docs/operations.md](docs/operations.md) | Local setup, `.env` dual-provider & Dec 2026+ `console.x.com` OAuth 2.0 PKCE setup, `HTTPS_PROXY`/`NO_PROXY` firewall guide, CLI reference, SQLite WAL `PRAGMA wal_checkpoint(TRUNCATE)` backup/restore, live `$5.00` cap updates, and troubleshooting |
| [docs/security.md](docs/security.md) | Strictly implemented security controls: 5-layer `InjectionGuard`, fail-closed `SafetyAgent` + edit invalidation, HMAC approvals, `0o600` `XTokenStore`, PKCE loopback lock, PII & `<thinking>` stripping, media traversal/origin guards, and CI scanners |
| [docs/testing-and-eval.md](docs/testing-and-eval.md) | Test pyramid (including 23 Playwright Studio E2E tests), hermetic `conftest.py` X isolation, Critic Spearman calibration & safety red-team evaluation (`tests/eval/`), live observability (`structlog`, `cost_ledger`, Langfuse), and CI/pre-commit gates |

---

## License

Proprietary — All rights reserved. Unauthorized copying, modification, distribution, or use of this software is strictly prohibited.

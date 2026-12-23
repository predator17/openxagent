<div align="center">

# OpenXAgent

### Local-First Multi-Agent AI Content Studio for X (`openxagent`)

**Idea → Live X Research → Multi-Agent Draft & Visuals → 7-Dimension Critic Loop → Fail-Closed Safety → Human Approval → Native X Publish.**

[![License: MIT](https://img.shields.io/badge/License-MIT-D4AF37?style=flat-square)](LICENSE)
[![Python 3.14+](https://img.shields.io/badge/Python-3.14%2B-3776AB?style=flat-square&logo=python&logoColor=white)](pyproject.toml)
[![LangGraph 1.1+](https://img.shields.io/badge/LangGraph-1.1%2B-1C3C3C?style=flat-square)](docs/architecture.md)
[![React 19 + TS](https://img.shields.io/badge/React_19-TypeScript-61DAFB?style=flat-square&logo=react&logoColor=black)](frontend/package.json)
[![Coverage 91.8%](https://img.shields.io/badge/Coverage-91.8%25-34D399?style=flat-square)](docs/testing-and-eval.md)
[![Tests 2,185](https://img.shields.io/badge/Tests-2%2C185_passing-34D399?style=flat-square)](docs/testing-and-eval.md)
[![Security Hardened](https://img.shields.io/badge/Security-Hardened-D4AF37?style=flat-square)](docs/security.md)

[Quickstart](#60-second-quickstart) · [Visual Tour](#studio-visual-tour) · [Architecture](#architecture-at-a-glance) · [Roadmap (`v0.3.0`)](#upcoming-open-source-roadmap-v030) · [Documentation](#documentation--community)

<br />

<img src="docs/assets/studio-composer.png" alt="OpenXAgent Obsidian & Brushed Gold X Thread Composer, Quality Scorecard, Human Approval, and Live X Publish Studio" width="100%" />

*Obsidian & Brushed Gold Hybrid X Studio — connected X thread composer, inline Nano Banana 3 visuals, 7-dimension Critic scorecard (`94`), fail-closed Safety gate, explicit Human Approval, and 1-click Live X publishing.*

</div>

---

## Why `OpenXAgent`?

Most AI writing tools are thin single-shot wrappers over a chat prompt: no live X signal grounding, no adversarial quality loop, no hard spend ceiling, and SaaS cloud lock-in over your OAuth credentials and drafts. **`OpenXAgent`** (`openxagent`) is engineered from the ground up as a calm, self-hosted studio you own on `127.0.0.1:8000`:

- **Self-Hosted & Local-First:** Every campaign, LangGraph checkpoint, cost ledger, Chroma RAG index, generated visual, and `0o600` X OAuth token stays on your machine under a single gitignored `data/` directory.
- **Deterministic Multi-Agent Editorial Loop:** A hub-and-spoke LangGraph `Supervisor` orchestrates 11 isolated agent classes (`Scout → Topic Selector → Researcher → Writer → Visual Artist → Critic → Editor → Safety → Human Checkpoint → Publisher`) across 16 SHA-256-locked prompts with strict cycle bounds (`3 / 2 / 5 / 2`).
- **Zero Auto-Publish Guarantee:** Live X dispatch is blocked unless `SafetyAgent` (`P-21`, fail-closed) **and** a decision-bound HMAC-signed human approval both pass — and any inline edit or AI Polish automatically invalidates prior approval.
- **Iron-Clad `$5.00` SQLite Budget Cap:** Pre-flight `CostTracker` checks block every paid LLM, search, image, or video call before it leaves the process, persisted in SQLite WAL and adjustable live via `PATCH /api/budget/cap`.
- **Dual-Provider Freedom:** Switch live between **OpenRouter** and **Direct Google Gemini API** with zero aggregator hop, running **Gemini 4 Neon** at default **`max`** thinking depth, **Grok 4.7 Live X Search**, **Nano Banana 3** images, and **Google Omni 1.2 Flash** native-audio video.

---

## Studio Visual Tour

### Calm Zen Launcher & Multimodal Parameters
Start from a raw note or starter prompt with 1-click OpenRouter / Direct Gemini switching, `3 Angles` human selection, Nano Banana 3 image count, Google Omni 1.2 Flash video cost estimation, and an inline `$5.00` budget badge.

![ZenLauncher workspace showing prompt composer, OpenRouter and Gemini API toggle, Nano Banana 3 and Omni 1.2 Video controls, and live media parameter summary](docs/assets/studio-launcher.png)

### Visual Storyboard & Granular Media Parameter Studio
Inspect and regenerate `1K–8K` Nano Banana 3 visuals (`14` aspect ratios, `PNG/JPEG/WebP`, background, style presets, negative prompt, deterministic seed) or `3–15s` `360p–4K` Google Omni 1.2 Flash native-audio MP4 clips side-by-side with a live auto-saving X thread stack.

![Storyboard Studio displaying a bespoke hero visual with Nano Banana 3 metadata chips, expanded media parameter controls, thumbnail strip, and synced 4-post X thread](docs/assets/studio-storyboard.png)

### Dual-Provider Model Catalog & Default `Max` Thinking
Browse live or cached provider catalogs across reasoning, image, and video slots, switch seamlessly between **OpenRouter** and **Direct Google Gemini API**, and tune Thinking Level (`Minimal` → `Maximum`, auto-resolving per model ceiling).

![Models and Thinking Settings Modal displaying OpenRouter and Direct Google Gemini API toggle, Maximum thinking level selector, curated Gemini 4 Neon, Nano Banana 3, and Omni 1.2 Flash cards, and default media parameters](docs/assets/studio-model-settings.png)

---

## Architecture at a Glance

Every untrusted demand enters through a deterministic 5-layer `InjectionGuard` before reaching the YAML-driven LangGraph `Supervisor`. Spoke agents never import or call one another (enforced by `import-linter`) and persist resumable state at every step via `AsyncSqliteSaver` with a 53-class strict msgpack allowlist.

```mermaid
flowchart LR
    User["Studio SPA (:8000) / CLI"] --> Guard["guard (5-Layer InjectionGuard)"]
    Guard --> Sup["supervisor (AST Rule Engine + CycleBoundsGuard)"]

    subgraph Discovery ["Discovery & Grounding"]
        Scout["scout (Grok 4.7 Live X Search)"]
        Topic["topic (3 Ranked X Angles)"]
        TopicCP{"topic_checkpoint (interrupt)"}
        Research["researcher (Chroma RAG + Citations)"]
    end

    subgraph StudioLoop ["Draft, Visuals & Bounded Critique"]
        Writer["writer (X Post / Thread)"]
        Visual["visual (Nano Banana 3 + Omni 1.2)"]
        Critic["critic (7-Dim Rubric >= 85)"]
        Editor["editor (Refiner & AI Polish)"]
    end

    subgraph PublishGate ["Fail-Closed Safety & Human Gate"]
        Safety["safety (Fail-Closed P-21)"]
        Human{"human (HMAC Approval interrupt)"}
        Pub["publisher (Async httpx X API v2)"]
    end

    Sup <--> Discovery
    Sup <--> StudioLoop
    Sup <--> PublishGate
    Pub --> Done(["Published / Dry-Run Receipt"])

    Sup -.-> CP[("AsyncSqliteSaver (checkpoints.sqlite · 53 msgpack types)")]
    Sup -.-> Budget[("CostTracker (cost_ledger.sqlite · $5.00 cap)")]
    Research -.-> Chroma[("ChromaStore (data/chroma/)")]
```

### Repository Layout

```text
openxagent/
├── src/openxagent/
│   ├── agents/          # 11 LangGraph agent classes (Supervisor + 10 mutually independent spokes) + AST rule engine
│   ├── config/          # Typed YAML config loaders, semver & CHANGELOG-config.md validator
│   ├── graph/           # StateGraph (38-field GraphState), AsyncSqliteSaver (53 msgpack types), cycle bounds, interrupts
│   ├── llm/             # Dual-provider LLMGateway, ModelCatalogService, fail-closed SHA-256 PromptLoader
│   ├── memory/          # Persistent ChromaStore, PII redactor, schema-validated backup/restore
│   ├── models/          # Strict Pydantic v2 contracts (X-only SSOT) & ActivityEvent ContextVar bus
│   ├── observability/   # Persistent SQLite CostTracker, structlog, PIIScrubber, optional Langfuse
│   ├── safety/          # 5-layer deterministic InjectionGuard & PII facade
│   ├── tools/           # OpenRouter & Direct Gemini media adapters, Grok 4.7 / X search, native X API v2 & OAuth 2.0 PKCE, SSRF guard
│   ├── web/             # Modular FastAPI server (app, routes, schemas, manager, store, x_service, stream_hub, graph_wiring, projections, static/)
│   ├── _paths.py        # Unified checkout + wheel bundled resource resolver (PEP 561 py.typed)
│   ├── cli.py           # Typer CLI (serve | run | status | budget | doctor | replay)
│   └── settings.py      # Centralized Pydantic Settings (OPENXAGENT_* env & data/ paths)
├── frontend/            # React 19 + TypeScript + Vite + Tailwind CSS v4 Obsidian & Gold Studio SPA
├── config/              # Active YAML configs (models, routing, cycle-policy, thresholds, prompts.lock, etc.)
├── prompts/v1.0/        # 16 SHA-256-locked YAML + Jinja2 prompts
├── docs/                # 5 concise living engineering specifications + docs/assets/ visuals
├── tests/               # unit / integration / e2e / eval (Spearman calibration) / security / ui (Playwright) / meta
└── data/                # Gitignored runtime state (campaigns, checkpoints, cost_ledger, x_tokens [0600], chroma/, drafts/)
```

---

## Core Capabilities

| Capability | What's Built | Key Implementation Details |
| :--- | :--- | :--- |
| **Dual-Provider Gateway & Default `max` Thinking** | Seamless live switching between **OpenRouter** and **Direct Google Gemini API** (`google/gemini-4-neon` / `gemini-4-neon`) | Auto-resolves `"max"` to each model's true effort ceiling (`xhigh`/`high`/`max`), enforces `>= 32,768` token / `240s` headroom floors, steps down on truncation, strips `<thinking>` server-side, and serves live 5-min TTL catalogs via `GET /api/providers/models`. |
| **Grok 4.7 Live X Search** | Real-time cited X trend intelligence via `x-ai/grok-4.7` Responses API (`openrouter:web_search` `x_search`) | Configurable `OPENXAGENT_X_SEARCH_BACKEND=auto\|grok\|x_api` with automatic failover between X API v2 and Grok 4.7 plus graceful `x_search_degraded` fallback. |
| **Nano Banana 3 Images & Omni 1.2 Flash Video** | Pillow-verified `1K–8K` images (`14` aspect ratios, alpha background, format/quality/style/seed) & `3–15s` `360p–4K` native-audio MP4 videos | Supports HTTP `206` Range seeking, `24`/`30`/`60 fps` resampling, `~$0.28` for 4s @ 720p, `google/veo-3.1-lite` fallback when OpenRouter video storage is off, plus offline SVG/FFmpeg fallbacks. |
| **Native Async `httpx` X API v2 & OAuth 2.0 PKCE** | 1-click Dec 2026+ `console.x.com` browser OAuth 2.0 PKCE (`S256`) + Legacy OAuth 1.0a fallback | Auto-refreshing tokens in `data/x_tokens.sqlite`, `/2/media/upload` images, chunked `INITIALIZE`/`APPEND`/`FINALIZE` + `STATUS` polling for MP4 video, `/2/tweets` thread chaining, durable `SideEffectLedger` idempotency, Dry-Run gate, and `$0` **`Open in X`** / **`Copy Thread`** / **`Download`**. |
| **Defense-in-Depth Security** | Hardened end-to-end for local & authenticated LAN self-hosting | AST-whitelisted YAML routing engine (zero `eval()`), HTTPS+DNS `validate_egress_url()` SSRF guard, CSWSH WebSocket `Origin` + CSRF + CSP middleware, optional `OPENXAGENT_STUDIO_API_TOKEN` bearer auth (fail-closed on non-loopback `--host`), decision-bound fail-closed HMAC (`GET` confirm / `POST` execute), `defusedxml` SVG sanitizer, and atomic `0o600` `PRAGMA journal_mode=MEMORY` OAuth token store. |

---

## 60-Second Quickstart

### Prerequisites
- **Python `3.14.11`** (installed automatically by **[`uv`](https://docs.astral.sh/uv/) `>= 0.14.0`**)
- **Node.js `>= 22`** & `npm` *(only required if modifying `frontend/`; prebuilt SPA ships in `src/openxagent/web/static/`)*

### 1. Install, Configure & Launch Studio

```bash
git clone https://github.com/predator17/openxagent.git && cd openxagent
uv python install 3.14.11
uv sync --all-extras --all-groups --frozen
cp .env.example .env && chmod 600 .env
```

Add at least one AI provider key to `.env`:
- **`OPENXAGENT_OPENROUTER_API_KEY`** — OpenRouter (`google/gemini-4-neon`, `x-ai/grok-4.7`, `google/gemini-nano-banana-3`, `google/gemini-omni-1.2-flash`)
- **`OPENXAGENT_GEMINI_API_KEY`** — Direct Google Gemini API (`generativelanguage.googleapis.com/v1beta`)
- *(Optional for live X posting)* **`OPENXAGENT_X_OAUTH2_CLIENT_ID`** (+ optional **`OPENXAGENT_X_OAUTH2_CLIENT_SECRET`**) with `http://127.0.0.1:8000/api/x/oauth/callback` registered in `console.x.com` — see [docs/operations.md](docs/operations.md)

> **Backwards Compatibility:** Existing `.env` files using legacy `PRED17_*` environment variables continue to work automatically as fallbacks behind `OPENXAGENT_*`.

Verify your setup and launch the Studio:

```bash
uv run openxagent doctor
uv run openxagent serve --host 127.0.0.1 --port 8000
```

Open **http://127.0.0.1:8000** in your browser.

> **Optional Extras:** Default `uv sync` stays lightweight by using the built-in offline deterministic 384-d Chroma embedder. Install dense neural embeddings with `uv sync --extra embeddings` (`sentence-transformers`), Critic calibration deps with `--extra eval`, or Langfuse/OpenTelemetry tracing with `--extra obs` (all three are included in `--all-extras` above).

### Rebuilding the Frontend (Optional)

```bash
cd frontend && npm ci && npx tsc --noEmit && npm run build
```

---

## CLI Commands & Quality Gates

### CLI Reference

```bash
uv run openxagent serve --host 127.0.0.1 --port 8000     # Start FastAPI + Obsidian & Gold Studio SPA
uv run openxagent run "Open-source robotics" --dry-run   # Execute one X campaign from CLI
uv run openxagent status                                 # List persisted LangGraph checkpoint threads
uv run openxagent budget                                 # Inspect SQLite spend vs $5.00 global cap
uv run openxagent doctor                                 # Validate configs, changelog, 16 locked prompts & keys
uv run openxagent replay <thread_id>                     # Inspect checkpoint state (alias: openxagent-replay)
```

### Verification & Quality Gates

```bash
uv run ruff format --check . && uv run black --check --target-version py314 . && uv run ruff check .
uv run mypy --strict --explicit-package-bases src tests
uv run lint-imports
uv run bandit -r src -c pyproject.toml && uv run detect-secrets-hook --baseline .secrets.baseline
uv run pytest -m "not slow and not live_llm and not ui" --cov=openxagent --cov-branch --cov-fail-under=85 -q
uv run pytest tests/ui/ -q
```

---

## Upcoming Open-Source Roadmap (`v0.3.0`)

We are building `v0.3.0` transparently in public GitHub Issues. Contributions, RFC feedback, and PRs are welcome!

| Issue | Milestone Focus | Summary |
| :--- | :--- | :--- |
| [#3](https://github.com/predator17/openxagent/issues/3) | **Testing & CI** | Comprehensive Human-Emulated GUI E2E Test Suite & Continuous Feature-Sync CI Gate |
| [#4](https://github.com/predator17/openxagent/issues/4) | **Performance** | Campaign Pipeline Latency Optimization (3–5x Wall-Clock Speedup) |
| [#5](https://github.com/predator17/openxagent/issues/5) | **Studio UX** | Unified Studio Workspace: Eliminate Compose vs. Storyboard Mode Confusion |
| [#6](https://github.com/predator17/openxagent/issues/6) | **Streaming** | Real-Time Progressive Artifact Streaming During Agent Execution |
| [#7](https://github.com/predator17/openxagent/issues/7) | **Observability UX** | Interactive Multi-Agent Graph & Collaboration Visualizer (LangGraph Studio-Class Widget) |
| [#8](https://github.com/predator17/openxagent/issues/8) | **X Authoring** | Native X Articles Long-Form Authoring & Publishing Support |
| [#9](https://github.com/predator17/openxagent/issues/9) | **Onboarding** | Turnkey Zero-Friction X Account Onboarding, Popup OAuth & Connection Doctor |
| [#10](https://github.com/predator17/openxagent/issues/10) | **Extensibility** | Visual Agent Behavior Editor, Custom Agent CRUD & Visual Workflow Builder |

---

## Documentation & Community

| Resource | Description |
| :--- | :--- |
| [docs/architecture.md](docs/architecture.md) | 11-agent LangGraph topology, cycle bounds, dual-provider + Grok 4.7 + media stack, 38-field `GraphState`, Activity Bus, 53-class msgpack resume, modular `web/` & `data/` layout, and 16-prompt index |
| [docs/studio-and-api.md](docs/studio-and-api.md) | Obsidian & Brushed Gold Studio UX, full FastAPI REST & WebSocket (`/api/campaigns/{id}/stream`) API contracts, and native async `httpx` X API v2 chunked upload & OAuth 2.0 PKCE specs |
| [docs/operations.md](docs/operations.md) | Local setup, `.env` dual-provider & `console.x.com` OAuth 2.0 PKCE setup, `HTTPS_PROXY`/`NO_PROXY` firewall guide, CLI reference, SQLite WAL backup/restore, live `$5.00` cap updates, and troubleshooting |
| [docs/security.md](docs/security.md) | Verified security controls: 5-layer `InjectionGuard`, fail-closed `SafetyAgent`, decision-bound HMAC, `0o600` `XTokenStore`, SSRF & CSWSH/CSRF/CSP guards, `defusedxml` SVG sanitizer, and CI scanners |
| [docs/testing-and-eval.md](docs/testing-and-eval.md) | Test pyramid (`2,185` tests, `91.8%` coverage, `21` Playwright Studio E2E tests), hermetic X isolation, Critic Spearman calibration & safety red-team evaluation, live observability, and CI/pre-commit gates |
| [SECURITY.md](SECURITY.md) | Vulnerability disclosure policy, private reporting instructions, and response SLAs |
| [CONTRIBUTING.md](CONTRIBUTING.md) | Development workflow, Conventional Commits, pre-commit hooks, and PR checklist |
| [CODE_OF_CONDUCT.md](CODE_OF_CONDUCT.md) | Community standards and Contributor Covenant guidelines |
| [CHANGELOG.md](CHANGELOG.md) | Release history and security/engineering changelog |

---

## License

Released under the **[MIT License](LICENSE)**.

*OpenXAgent is an independent open-source project and is not affiliated with or endorsed by X Corp.*

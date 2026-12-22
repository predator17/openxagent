<!-- Doc version: 2.0 · Last updated: 2026-12-22 · Status: Living (Self-Hosted X Studio + Helm Chart) · Owner: DevOps / Lead Engineer · Source of truth: PRD v2.0 + HLD v2.0 + Pipeline Spec v2.0 + Feature Spec v2.0 + UI Spec v2.0 + Standards v2.0 + Contract Spec v2.0 + Prompt Catalog v2.0 + Test Plan v2.0 + ADRs v2.0 -->
<!-- v2.0 changelog: Rewritten around the actual implemented self-hosted stack: pred17ator v0.2.0 on Python 3.14.11 + uv 0.14.0+, FastAPI :8000 + React 19 Hybrid X Studio, actual CLI commands (serve|run|status|budget|doctor, pred17ator-replay), local SQLite $5.00 global budget ledger (cost_ledger.sqlite) & AsyncSqliteSaver WAL (checkpoints.sqlite), Dual-Provider .env config (OpenRouter + Direct Google Gemini API, default Thinking Level "max", Nano Banana 3, Google Gemini Omni 1.2 Flash video), X API firewall proxy setup (HTTPS_PROXY/NO_PROXY), real Helm chart deploy/helm/pred17ator/, and explicit separation of Future Phase-3 Production-Hardening Targets. -->
# Deployment & Operations Runbook — pred17ator

> **Scope.** Document **#11** of the project inventory. The authoritative, copy-paste-ready operations guide for installing, configuring, running, monitoring, backing up, restoring, upgrading, and troubleshooting **pred17ator v0.2.0** (100% X-only Hybrid X Studio). Covers the actual self-hosted Python/FastAPI/React stack on port `:8000`, the existing Kubernetes Helm chart (`deploy/helm/pred17ator/`), and clearly separates **Future Phase-3 Production-Hardening Targets (Not Yet Implemented)**.
>
> **Fidelity rule.** Every operational rule traces to a PRD anchor, an ADR (`ADR-0001..ADR-0044`), or an executable command/config in the repository. On conflict: **PRD > HLD > Pipeline Spec > Feature Spec > Contract Spec > Prompt Catalog > Test Plan > ADRs > this document**.
>
> **Hard operational invariants.**
> 1. **No-auto-publish:** `Publisher` NEVER dispatches live X posts unless `safety_gate.passed == True` AND explicit human approval is recorded; human checkpoint timeouts (30 / 60 / 120 min) re-notify and auto-pause, never auto-publish.
> 2. **Iron-clad `$5.00` global + per-run SQLite budget cap:** enforced locally by `CostTracker` (`cost_ledger.sqlite`, WAL mode) with pre-flight blocking before any paid LLM, image, or video call (no separate proxy server required).
> 3. **PII redaction before observability export:** `PIIScrubber` runs pre-export inside `LangfuseExporter`; redaction failures drop the span rather than leaking PII.
> 4. **Zero committed secrets:** `.env` is strictly gitignored; secrets never enter Git, logs, or prompt templates (`detect-secrets` pre-commit gate).
> 5. **Toolchain parity:** Python **`3.14.11`** (`requires-python = ">=3.14"`) and **`uv >= 0.14.0`** across local dev, CI, and production hosts (ADR-0040).
>
> **Audience.** Solo creators self-hosting Hybrid X Studio, DevOps/SRE engineers deploying via Helm, and coding agents executing diagnostics or recovery.
>
> **Implemented runtime stack.** Python `3.14.11` · `uv >= 0.14.0` · FastAPI + Uvicorn `:8000` + WebSockets · React 19 / TypeScript / Vite / Tailwind CSS v4 (prebuilt into `src/pred17ator/web/static/`) · LangGraph `>=1.1,<2.0` · `AsyncSqliteSaver` (WAL, `checkpoints.sqlite`) · SQLite cost ledger (`cost_ledger.sqlite`) & campaign store (`campaigns.sqlite`) · Embedded ChromaDB (`chroma_data/`, offline deterministic embedder by default per ADR-0037) · Dual Providers: OpenRouter (`openrouter.ai`) & Direct Google Gemini API (`generativelanguage.googleapis.com`) · Helm chart (`deploy/helm/pred17ator/`) · Optional self-hosted Langfuse (`[obs]`).

---

### 1. Document Map & Reading Order

| § | Section | Question Answered |
|---|---------|-------------------|
| 2 | Operating Principles & SLOs | "What invariants govern daily operations?" |
| 3 | Actual Self-Hosted Architecture & Persistence Map | "What processes and files run on disk?" |
| 4 | Prerequisites & First-Time Bootstrap (≤ 10 min) | "How do I install and launch Hybrid X Studio from zero?" |
| 5 | Configuration, `.env` Dual-Provider Setup & X Proxy | "How do I configure OpenRouter, Direct Gemini API, Thinking Level, and X proxy?" |
| 6 | CLI Reference (`pred17ator` & `pred17ator-replay`) | "What are every day's executable commands?" |
| 7 | HTTP / WebSocket Health & Operational Endpoints (`:8000`) | "How do I probe health, budget, models, and streams?" |
| 8 | Cost Control & `$5.00` SQLite Budget Ledger Operations | "How is the `$5.00` global cap inspected and enforced?" |
| 9 | Dual-Provider Failover, Thinking Level & Omni Video Ops | "How do I switch providers or troubleshoot slow/failing calls?" |
| 10 | Human Checkpoint, HMAC Callbacks & X Publisher Ops | "How do I manage review notifications, dry-run, and live X publishing?" |
| 11 | Backup & Restore (Chroma, SQLite WAL, Configs) | "How do I back up and recover local state safely?" |
| 12 | Frontend Rebuild, Upgrade & Rollback | "How do I rebuild the React SPA or roll back a release?" |
| 13 | Kubernetes Deployment via Helm (`deploy/helm/pred17ator/`) | "How do I deploy using the existing Helm chart?" |
| 14 | Incident Playbooks (RB-01 … RB-12) | "What do I run when something breaks?" |
| 15 | Future Phase-3 Production-Hardening Targets (Not Yet Implemented) | "What multi-node/Docker/monitoring infrastructure is deferred?" |
| 16 | Traceability Matrix (PRD ↔ ADR ↔ Runbook) | "Where is each operational invariant verified?" |

---

### 2. Operating Principles & SLOs

| Principle | Implemented Mechanism |
|-----------|-----------------------|
| **Single-command self-hosting** | `uv run pred17ator serve --host 127.0.0.1 --port 8000` serves the FastAPI API, WebSockets, media Range streaming, and prebuilt React SPA on one port. |
| **Fail-closed startup verification** | `uv run pred17ator doctor` validates all 5 config domains, `config/CHANGELOG-config.md`, all 17 SHA-256 prompt hashes in `config/prompts.lock.yaml`, and credential presence. |
| **Durable local budget safety** | `CostTracker` persists every paid call to `cost_ledger.sqlite` (WAL mode) so the `$5.00` global ceiling survives crashes and restarts. |
| **Crash-safe workflow resume** | `AsyncSqliteSaver` (`checkpoints.sqlite`, WAL mode) + idempotency keys (`{thread_id}:{stage}:{iteration}`) prevent duplicate X posts on restart. |
| **Graceful media fallbacks** | Nano Banana 3 falls back to offline `LLMImageAdapter` (SVG); Google Gemini Omni 1.2 Flash falls back to local `FFmpegVideoAdapter` (PIL + FFmpeg MP4). |

#### Operational SLO targets (self-hosted single-node)
- **Studio availability:** `GET /api/health` returns HTTP `200` within `< 200 ms`.
- **Budget cap breaches:** **0** unblocked calls past `$5.00` (`BudgetExceededError` → HTTP `402 Payment Required`).
- **Auto-publish breaches:** **0** (hard fail-closed invariant).
- **Backup cadence:** Daily local Chroma + SQLite WAL snapshot, weekly JSON memory export validated against `schemas/memory_export.schema.json`.

---

### 3. Actual Self-Hosted Architecture & Persistence Map

```mermaid
flowchart LR
    Browser["Creator Browser<br/>Hybrid X Studio (React 19 SPA)"] <-->|"HTTP + WS :8000"| FastAPI["pred17ator serve<br/>FastAPI + Uvicorn (:8000)"]
    FastAPI --> Graph["LangGraph 1.x Pipeline<br/>11 Agents + InjectionGuard"]
    Graph --> GW["LLMGateway (LiteLLM)<br/>Thinking Level: max"]
    GW -->|"openrouter"| OR["openrouter.ai<br/>Gemini 4 Neon · Nano Banana 3 · Omni 1.2 Flash"]
    GW -->|"gemini"| GEM["generativelanguage.googleapis.com<br/>gemini-4-neon · nano-banana-3 · Interactions API"]
    Graph -->|"HTTPS_PROXY optional"| XAPI["api.x.com (X API v2)<br/>Search & Publish"]
    FastAPI --> DB1[("checkpoints.sqlite<br/>AsyncSqliteSaver WAL")]
    FastAPI --> DB2[("campaigns.sqlite<br/>Studio Workspace")]
    FastAPI --> DB3[("cost_ledger.sqlite<br/>$5.00 Global Cap WAL")]
    Graph --> CH[("chroma_data/<br/>Chroma Vector Store")]
    FastAPI --> MEDIA[("drafts/{images,videos}/<br/>HTTP Range Media")]
```

#### Local persistent files on disk (all gitignored except `config/` and `prompts/`)

| Path | Role | Notes |
|------|------|-------|
| `.env` | Local operator secrets & defaults | **Never commit** (gitignored; template in `.env.example`). |
| `checkpoints.sqlite` (+ `-wal`, `-shm`) | LangGraph `AsyncSqliteSaver` state | Enables crash resume, human interrupt resume, and `pred17ator status`. |
| `campaigns.sqlite` (+ `-wal`, `-shm`) | FastAPI `CampaignManager` workspace state | Stores thread edits, media attachments, event history, and statuses. |
| `cost_ledger.sqlite` (+ `-wal`, `-shm`) | Persistent `CostTracker` spend ledger | Enforces `$5.00` global + per-run cap across restarts. |
| `chroma_data/` | Local ChromaDB embeddings & memory | Uses offline 384-d deterministic embedder by default (ADR-0037). |
| `drafts/images/`, `drafts/videos/` | Generated PNG/JPEG/SVG/MP4 assets | Served via `/api/media/{kind}/{filename}` with traversal guards & HTTP `Range`. |
| `backups/` | Operator backup output directory | Created on demand by `src/pred17ator/memory/backup.py`. |

---

### 4. Prerequisites & First-Time Bootstrap (≤ 10 min)

#### 4.1 Prerequisites
- **OS:** Linux or macOS (4+ vCPU, 8+ GB RAM recommended; 16 GB RAM if running local CLIP/sentence-transformers).
- **`uv >= 0.14.0`** (manages Python `3.14.11` automatically).
- **FFmpeg** (optional, required only if using local `FFmpegVideoAdapter` fallback).
- **Node.js 20+ / npm** (only needed when editing `frontend/studio/`; prebuilt assets already live in `src/pred17ator/web/static/`).

#### 4.2 Bootstrap steps

```bash
# 1. Clone and enter repository
git clone <repo-url> pred17ator && cd pred17ator

# 2. Install exact Python 3.14.11 & sync locked environment
uv python install 3.14.11
uv sync --frozen --all-extras

# 3. Create .env from template and populate API key(s)
cp .env.example .env
chmod 600 .env
# Edit .env: add PRED17_OPENROUTER_API_KEY and/or PRED17_GEMINI_API_KEY, plus PRED17_HMAC_SECRET

# 4. Run doctor check (verifies configs, CHANGELOG, all 17 SHA-256 prompt hashes, keys)
uv run pred17ator doctor

# 5. Launch Hybrid X Studio on http://127.0.0.1:8000
uv run pred17ator serve --host 127.0.0.1 --port 8000
```

#### 4.3 Post-bootstrap verification

```bash
curl -fsS http://127.0.0.1:8000/api/health | python3 -m json.tool
curl -fsS http://127.0.0.1:8000/api/budget | python3 -m json.tool
uv run pred17ator budget
```

Expected: `pred17ator doctor` returns `"status": "ok"` with `"issues": []`, and `/api/health` returns HTTP `200`.

---

### 5. Configuration, `.env` Dual-Provider Setup & X Proxy

#### 5.1 `.env` key reference (`src/pred17ator/settings.py`)

```dotenv
# ━━━ PROVIDER & THINKING DEFAULTS ━━━
PRED17_LLM_PROVIDER=openrouter                # openrouter | gemini
PRED17_THINKING_LEVEL=max                     # minimal | low | medium | high | xhigh | max (default: max)
PRED17_REASONING_MODEL=google/gemini-4-neon
PRED17_IMAGE_MODEL=google/gemini-nano-banana-3
PRED17_VIDEO_MODEL=google/gemini-omni-1.2-flash

# ━━━ DUAL PROVIDER CREDENTIALS (set one or both) ━━━
PRED17_OPENROUTER_API_KEY=sk-or-...           # OpenRouter (openrouter.ai)
OPENROUTER_API_KEY=sk-or-...
PRED17_GEMINI_API_KEY=...                     # Direct Google Gemini API (generativelanguage.googleapis.com)
GEMINI_API_KEY=...

# ━━━ X (TWITTER) API v2 ━━━
PRED17_X_BEARER_TOKEN=...                     # Search (Scout / Researcher)
PRED17_X_API_KEY=...                          # Live X Publish (OAuth 1.0a)
PRED17_X_API_SECRET=...
PRED17_X_ACCESS_TOKEN=...
PRED17_X_ACCESS_SECRET=...

# ━━━ BUDGET, SECURITY & PERSISTENCE ━━━
PRED17_COST_CAP_USD=5.0
PRED17_GLOBAL_COST_CAP_USD=5.0
PRED17_COST_WARN_PCT=0.80
PRED17_COST_LEDGER_PATH=cost_ledger.sqlite
PRED17_ENV=dev                                # dev | test | ci | production
PRED17_HMAC_SECRET=<32+ char random hex>      # Required in production for checkpoint callbacks
PRED17_CHROMA_PATH=./chroma_data
PRED17_CHECKPOINTER__BACKEND=sqlite           # sqlite | postgres
PRED17_CHECKPOINTER__SQLITE_PATH=checkpoints.sqlite
```

#### 5.2 X API Firewall Bypass (`ADR-0036` & `docs/notes/x-api-firewall-block.md`)
On hosts where outbound TCP 443 to `api.x.com` is firewalled (causing 30 s timeouts in `XSearchTool` or `XPublisher`), route X traffic through a local HTTP proxy (such as Privoxy on `127.0.0.1:8118`) while keeping LLM API calls direct:

```dotenv
HTTPS_PROXY=http://127.0.0.1:8118
HTTP_PROXY=http://127.0.0.1:8118
NO_PROXY=openrouter.ai,generativelanguage.googleapis.com,localhost,127.0.0.1,::1
```

> If your region also requires the proxy to reach `generativelanguage.googleapis.com` or `openrouter.ai`, remove that hostname from `NO_PROXY`.

#### 5.3 Static YAML configuration files (`config/`)
- `config/default.yaml` — top-level pipeline defaults.
- `config/models.yaml` — per-agent Gemini 4 Neon defaults and fallback chains.
- `config/visual-providers.yaml` — `openrouter.image`, `openrouter.video`, `gemini.image`, `gemini.video`, `llm.image_gen`, `ffmpeg.video`.
- `config/routing-v1.0.yaml` — deterministic Supervisor routing rules.
- `config/cycle-policy-v1.0.yaml` — cycle limits (`editor_critic: 3`, `researcher: 2`, `human_editor: 5`, `safety: 2`, `delta_critic_threshold: 5.0`).
- `config/critic-rubric-v1.0.yaml` — frozen 7-dimension Critic rubric weights (ADR-0017).
- `config/thresholds.yaml` — CLIP (`0.85`), Spearman (`0.70`), Safety P/R (`0.95`), topic weights.
- `config/pii-rules-v1.0.yaml`, `config/perf-budgets-v1.0.yaml`, `config/resilience-v1.0.yaml`.
- `config/prompts.lock.yaml` — SHA-256 lockfile for all 17 YAML prompts.
- `config/CHANGELOG-config.md` — mandatory audit log checked by `pred17ator doctor`.

---

### 6. CLI Reference (`pred17ator` & `pred17ator-replay`)

Defined in `pyproject.toml` (`[project.scripts]`) and implemented in `src/pred17ator/cli.py` and `src/pred17ator/scripts/replay_run.py`:

| Command | Purpose | Example |
|---------|---------|---------|
| `pred17ator serve` | Start FastAPI + React Hybrid X Studio web server | `uv run pred17ator serve --host 127.0.0.1 --port 8000` |
| `pred17ator run` | Execute a single X campaign pipeline from CLI | `uv run pred17ator run "AI agents in 2026" --mode thread --provider openrouter --thinking-level max --dry-run --images --no-video --budget-cap 5.0` |
| `pred17ator status` | List persisted LangGraph checkpoint thread IDs | `uv run pred17ator status --db checkpoints.sqlite` |
| `pred17ator budget` | Print cumulative USD spend vs. `$5.00` global cap | `uv run pred17ator budget --ledger cost_ledger.sqlite` |
| `pred17ator doctor` | Validate configs, changelog, all 17 SHA-256 prompts, and keys | `uv run pred17ator doctor` |
| `pred17ator-replay` | Replay / inspect a persisted campaign checkpoint thread | `uv run pred17ator-replay --help` |

---

### 7. HTTP / WebSocket Health & Operational Endpoints (`:8000`)

| Endpoint | Method | Operational Purpose |
|----------|--------|---------------------|
| `/api/health` | `GET` | Liveness & readiness probe (used by Helm chart); returns configured models & key presence. |
| `/api/budget` | `GET` | Global cumulative spend, `$5.00` cap, modality/model breakdowns, and recent call ledger. |
| `/api/providers/models` | `GET` | Dynamic live model catalog (`?provider=openrouter\|gemini&refresh=false`) via `ModelCatalogService`. |
| `/api/campaigns` | `GET` / `POST` | List durable campaigns or launch a new async X campaign pipeline. |
| `/api/campaigns/{thread_id}` | `GET` / `DELETE` | Fetch full campaign state or cancel/delete campaign. |
| `/api/campaigns/{thread_id}/select-topic` | `POST` | Pick one of 3 angles or submit custom angle override at `topic_checkpoint`. |
| `/api/campaigns/{thread_id}/thread` | `PATCH` | Persist inline manual tweet edits & tweet-to-media attachments. |
| `/api/campaigns/{thread_id}/polish` | `POST` | AI Polish full thread or targeted tweet. |
| `/api/campaigns/{thread_id}/media/regenerate` | `POST` | Generate/regenerate Nano Banana 3 image or Google Gemini Omni 1.2 Flash video. |
| `/api/campaigns/{thread_id}/review` | `POST` | Submit approve/revise/reject decision from Studio UI. |
| `/api/campaigns/{thread_id}/approve` & `/reject` | `GET` | HMAC-SHA256-verified one-click notification callback endpoints. |
| `/api/campaigns/{thread_id}/publish` | `POST` | Execute Dry-Run verification (`dry_run_ok`) or Live X API v2 publish. |
| `/api/media/{kind}/{filename}` | `GET` | Path-confined media streaming with HTTP `Range` (MP4) and `CSP: sandbox` (SVG). |
| `/api/campaigns/{thread_id}/stream` | `WS` | Real-time JSON pipeline events with immediate reconnect state snapshot. |

---

### 8. Cost Control & `$5.00` SQLite Budget Ledger Operations

There is **no** separate external proxy server. Budget safety is enforced directly in-process and durably on disk by `CostTracker` (`src/pred17ator/observability/cost.py`):

1. **Authoritative ledger:** Every call inserts a row into `cost_calls` inside `cost_ledger.sqlite` (`PRAGMA journal_mode=WAL`, `busy_timeout=5000`).
2. **Pre-flight blocking:** `check_budget(thread_id, estimated_usd)` queries SQLite before every LLM, image, or video HTTP request leaves the process. If `global_total + estimated_usd > $5.00` (or per-thread cap exceeded), `BudgetExceededError` is raised immediately (HTTP `402 Payment Required` in FastAPI).
3. **80% warning:** Fires a one-time `structlog` `budget_warning` event at `$4.00` (`PRED17_COST_WARN_PCT=0.80`) and updates Studio's Budget Ledger drawer.
4. **Raising or resetting the cap intentionally:**
   - To lower the cap temporarily: set `PRED17_COST_CAP_USD=2.0`.
   - To raise the global cap above `$5.00`: set `PRED17_GLOBAL_COST_CAP_USD=<new_usd>` explicitly (stale `PRED17_COST_CAP_USD` values alone cannot silently raise the `$5.00` global ceiling).
   - To start a fresh billing window after archiving spend: back up `cost_ledger.sqlite` (while server is stopped) and rotate the file.

---

### 9. Dual-Provider Failover, Thinking Level & Omni Video Ops

- **Switching providers on outage or quota exhaustion:**
  - In **Hybrid X Studio (ZenLauncher)**: switch the Provider selector between **OpenRouter** and **Google Gemini API** per campaign (zero restart required).
  - Globally via `.env`: set `PRED17_LLM_PROVIDER=gemini` (or `openrouter`), ensure the matching key is configured, and restart `pred17ator serve`.
- **Thinking Level tuning:**
  - Default is `PRED17_THINKING_LEVEL=max` (`"xhigh"` on `gemini-4-neon`/`hydrogen`, `"high"` on `gemini-4-carbon`/`argon`/`gemini-3*`, `"max"` on OpenRouter models declaring `"max"`).
  - `LLMGateway` auto-bumps `max_tokens >= 16384` and `timeout_s >= 180.0` for `xhigh`/`max` calls and strips `<thinking>` tags server-side.
  - To trade reasoning depth for faster latency or lower token spend on a run, choose `medium`, `low`, or `minimal` in ZenLauncher or `.env`.
- **Google Gemini Omni 1.2 Flash video (`google/gemini-omni-1.2-flash`):**
  - Default clip spec: `4s` at `720p` (`~$0.28` with always-on synchronized native audio; `360p` = `$0.023172/s`, `720p` = `$0.069504/s`, `1080p` = `$0.104256/s`, `4K` = `$0.208512/s`).
  - Direct Gemini API runs asynchronously via the Interactions API (`POST /v1beta/interactions` → poll `GET /v1beta/interactions/{id}` → download URI with `x-goog-api-key`).
  - If remote video generation fails or budget is tight, `VisualArtist` falls back cleanly to local `FFmpegVideoAdapter`.

---

### 10. Human Checkpoint, HMAC Callbacks & X Publisher Ops

- **Production HMAC secret:** Set a strong random `PRED17_HMAC_SECRET` and `PRED17_ENV=production` in `.env` (or K8s Secret). In `dev` mode, missing secrets log a loud warning; in `production`, HMAC verification fails closed if tampered or misconfigured.
- **Notifications:** Optional Telegram (`PRED17_TELEGRAM_BOT_TOKEN`) and Discord (`PRED17_DISCORD_WEBHOOK_URL`) webhooks deliver rendered `P-27.human_checkpoint.notification` payloads over `httpx` (no legacy bot polling daemons).
- **Dry-Run vs. Live X Publish:**
  - Default publish mode is **Dry-Run** (`dry_run=True`), validating tweet lengths (`<= 280` chars), safety gate, and formatting without posting to X (`PublishReceipt.status == "dry_run_ok"`).
  - Live X publishing requires OAuth 1.0a credentials (`PRED17_X_API_KEY`, `PRED17_X_API_SECRET`, `PRED17_X_ACCESS_TOKEN`, `PRED17_X_ACCESS_SECRET`), `safety_gate.passed == True`, explicit human approval, and confirmation inside Studio's `PublishModal`.

---

### 11. Backup & Restore (Chroma, SQLite WAL, Configs)

#### 11.1 Safe local backup (SQLite WAL-safe + Chroma JSON export)

```bash
mkdir -p backups/$(date +%F)

# 1. Online WAL-safe SQLite backups (no corruption while running)
python3 -c '
import sqlite3, pathlib, datetime
out = pathlib.Path("backups") / datetime.date.today().isoformat()
for name in ("checkpoints.sqlite", "campaigns.sqlite", "cost_ledger.sqlite"):
    src = pathlib.Path(name)
    if src.exists():
        with sqlite3.connect(src) as s, sqlite3.connect(out / name) as d:
            s.backup(d)
'

# 2. Chroma directory tarball snapshot
tar -czf backups/$(date +%F)/chroma_data.tar.gz chroma_data/
```

For schema-validated Chroma JSON exports, invoke `src/pred17ator/memory/backup.py` (validates output against `schemas/memory_export.schema.json`).

#### 11.2 Restore procedure
1. Stop `pred17ator serve`.
2. Remove stale `-wal` / `-shm` sidecar files alongside any SQLite DB being replaced.
3. Copy the backed-up `.sqlite` file(s) and/or extract `chroma_data.tar.gz` into place.
4. Run `uv run pred17ator doctor` and `uv run pred17ator status` to verify restored thread IDs.
5. Restart `uv run pred17ator serve --host 127.0.0.1 --port 8000`.

---

### 12. Frontend Rebuild, Upgrade & Rollback

#### 12.1 Rebuilding the Hybrid X Studio SPA (`frontend/studio/`)
Whenever React/TypeScript/Tailwind code under `frontend/studio/` changes:

```bash
cd frontend/studio
npm ci
npm run build      # outputs compiled assets into src/pred17ator/web/static/
cd ../..
uv run pytest tests/ui/ -v
```

#### 12.2 Upgrading & rolling back the application

```bash
# Upgrade
git fetch origin && git checkout <tag-or-commit>
uv sync --frozen --all-extras
uv run pred17ator doctor
uv run pytest -m "not slow and not live_llm" -q

# Rollback
git checkout <previous-known-good-tag>
uv sync --frozen --all-extras
uv run pred17ator doctor
```

---

### 13. Kubernetes Deployment via Helm (`deploy/helm/pred17ator/`)

The repository ships a validated Helm chart at `deploy/helm/pred17ator/` (tested by `tests/unit/test_k8s_manifests.py`):

- **Command:** `pred17ator serve --host 0.0.0.0 --port 8000`
- **Probes:** `livenessProbe` (initialDelay `10s`, period `30s`) & `readinessProbe` (initialDelay `5s`, period `10s`) on `GET /api/health` (`port: 8000`).
- **Service:** `ClusterIP` on port `8000`.
- **Storage:** `10Gi` `ReadWriteOnce` PVC mounted at `/data` (`PRED17_CHECKPOINTER__SQLITE_PATH=/data/checkpoints.sqlite`, `PRED17_COST_LEDGER_PATH=/data/cost_ledger.sqlite`).
- **Budget:** `PRED17_COST_CAP_USD="5.0"`, `PRED17_GLOBAL_COST_CAP_USD="5.0"`.
- **Secrets (`pred17ator-secrets`):** `openrouter-api-key`, `hmac-secret`, optional `x-bearer-token` (and optional `gemini-api-key` for Direct Gemini API).
- **Autoscaling:** Optional HPA (`autoscaling.enabled: false` by default; enable only when switching `PRED17_CHECKPOINTER__BACKEND=postgres` for multi-replica shared state).

```bash
# Pre-create secret out-of-band (never commit real keys in values.yaml)
kubectl create secret generic pred17ator-secrets \
  --from-literal=openrouter-api-key="$PRED17_OPENROUTER_API_KEY" \
  --from-literal=hmac-secret="$PRED17_HMAC_SECRET" \
  --from-literal=x-bearer-token="$PRED17_X_BEARER_TOKEN"

# Render & install / upgrade
helm template pred17ator deploy/helm/pred17ator
helm upgrade --install pred17ator deploy/helm/pred17ator \
  --set image.repository=<your-registry>/pred17ator \
  --set image.tag=0.2.0
```

---

### 14. Incident Playbooks (RB-01 … RB-12)

| ID | Symptom | Immediate Action |
|----|---------|------------------|
| **RB-01** | `pred17ator doctor` fails on prompt hash mismatch | Inspect `git diff prompts/ config/prompts.lock.yaml`; either revert tampering or recompute SHA-256 and update `prompts/CHANGELOG-prompts.md`. |
| **RB-02** | HTTP `402 Payment Required` / `BudgetExceededError` | Run `uv run pred17ator budget` or open Studio Budget Ledger; confirm spend against `$5.00` cap; archive ledger or raise `PRED17_GLOBAL_COST_CAP_USD` explicitly if intended. |
| **RB-03** | OpenRouter `5xx` or rate-limit storm | Switch campaign or `.env` `PRED17_LLM_PROVIDER=gemini` (Direct Google Gemini API) and verify `PRED17_GEMINI_API_KEY` is valid. |
| **RB-04** | JSON truncation or timeout under `"max"` thinking | Confirm `LLMGateway` headroom (`max_tokens >= 16384`, `timeout_s >= 180.0`) is active; optionally lower Thinking Level (`high`/`medium`) in ZenLauncher. |
| **RB-05** | `XSearchTool` or `XPublisher` 30 s TCP timeout | Verify local Privoxy/proxy is running on `127.0.0.1:8118` and `HTTPS_PROXY` + `NO_PROXY` are exported (§5.2). |
| **RB-06** | `XSearchTool` HTTP `400` bad query | Verify query passed through `sanitise_x_query()` (ADR-0038) and `PRED17_X_BEARER_TOKEN` is unexpired. |
| **RB-07** | Omni 1.2 Flash video fails / stalls | Check OpenRouter status or Direct Gemini Interactions API polling logs; verify `FFmpegVideoAdapter` fallback produced MP4 cleanly. |
| **RB-08** | Studio shows placeholder HTML instead of React UI | Run `npm ci && npm run build` inside `frontend/studio/` to populate `src/pred17ator/web/static/` (§12.1). |
| **RB-09** | HMAC `403 Forbidden` on `/approve` or `/reject` | Confirm `PRED17_HMAC_SECRET` did not rotate mid-checkpoint and the URL was not truncated by a messaging client. |
| **RB-10** | `sqlite3.OperationalError: database is locked` | Confirm WAL mode (`PRAGMA journal_mode=WAL`), check for stray second `pred17ator serve` process, ensure single-replica PVC under SQLite. |
| **RB-11** | Chroma slow or trying to access HuggingFace offline | Ensure default offline embedder is active (unset `PRED17_MEMORY_EMBEDDING=sentence_transformers` per ADR-0037). |
| **RB-12** | Suspected API key leak in `.env` or logs | Immediately revoke and rotate key at OpenRouter / Google AI Studio / X Developer Portal; run `uv run detect-secrets scan` and verify `.gitignore`. |

---

### 15. Future Phase-3 Production-Hardening Targets (Not Yet Implemented)

The items below are **explicitly NOT implemented in the current repository** (no `Dockerfile`, no Docker Compose stack, no `Makefile`, no Prometheus `/metrics` exporter, no Grafana dashboards) and remain optional Phase-3 production-hardening targets if multi-user or >50 runs/day scale is needed:

- **Containerization & multi-service packaging:** Multi-stage distroless `Dockerfile`, signed container digests (`cosign`), and local multi-service orchestration.
- **Shared multi-replica storage:** Managed PostgreSQL (`AsyncPostgresSaver` via `PRED17_CHECKPOINTER__BACKEND=postgres`) with WAL PITR + managed Pinecone vector store migration (when daily runs > 30 or Chroma RAM > 12 GB).
- **Full metrics & alerting stack:** Real Prometheus `/metrics` instrumentation, Grafana dashboards, Loki log aggregation, Alertmanager paging, and automated nightly restore drills.
- **Enterprise secret & backup ops:** SOPS + `age` Git-encrypted secrets, `restic` off-site WORM encrypted backups, reverse proxy TLS/WAF/OIDC (Caddy/Traefik + Authelia).

---

### 16. Traceability Matrix (PRD ↔ ADR ↔ Runbook)

| Invariant / Requirement | ADR | Runbook Section | Automated Verification |
|-------------------------|-----|-----------------|------------------------|
| Python `3.14.11` & `uv 0.14.0+` | ADR-0040 | §4, §12 | `.github/workflows/pr.yml`, `tests/meta/test_ci_config.py` |
| 100% X-Only Studio on `:8000` | ADR-0041, ADR-0042 | §3, §6, §7, §12 | `tests/unit/web/test_web_api.py`, `tests/ui/test_studio_*.py` |
| Dual Providers, Max Thinking, Nano Banana 3, Omni 1.2 Flash | ADR-0043 | §5, §9 | `tests/unit/llm/`, `tests/unit/tools/`, `tests/e2e/test_live_openrouter.py` |
| Persistent SQLite `$5.00` Budget Guard & `AsyncSqliteSaver` WAL | ADR-0044 | §3, §8, §11 | `tests/unit/observability/test_cost*.py`, `tests/integration/test_cost_cap_flow.py` |
| X API Egress Proxy (`HTTPS_PROXY` + `NO_PROXY`) | ADR-0036 | §5.2, RB-05 | `tests/unit/tools/search/test_x_search.py` |
| No-Auto-Publish + HMAC Human Checkpoint | ADR-0011 | §10, RB-09 | `tests/integration/test_human_timeout.py`, `tests/integration/test_publisher_flow.py` |
| Helm Chart (`deploy/helm/pred17ator/`) | ADR-0020 | §13 | `tests/unit/test_k8s_manifests.py` |

---

> **End of Document #11 — Deployment & Operations Runbook v2.0.**

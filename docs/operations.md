# Local Setup & Operations Runbook — `pred17ator`

> **Scope:** Copy-paste-ready setup, `.env` configuration (OpenRouter, Direct Google Gemini API, Dec 2026+ `console.x.com` OAuth 2.0 PKCE, and `HTTPS_PROXY`), CLI commands, SQLite WAL backup/restore for `data/`, `$5.00` global budget cap operations, and troubleshooting for **`pred17ator` v0.2.0**.

---

## 1. Prerequisites & First-Time Setup

- **Python `3.14.11`** (installed automatically by `uv`) and **`uv >= 0.14.0`**
- **Node.js `>= 22` & `npm`** *(only needed when editing `frontend/`; prebuilt assets already ship in `src/pred17ator/web/static/`)*
- **FFmpeg** *(optional — only needed for offline local `FFmpegVideoAdapter` fallback or `30`/`60 fps` resampling)*

```bash
git clone https://github.com/predator17/pred17ator.git && cd pred17ator
uv python install 3.14.11
uv sync --all-extras --all-groups --frozen

cp .env.example .env
chmod 600 .env
# Edit .env with at least one LLM key (OpenRouter and/or Direct Gemini)

uv run pred17ator doctor
uv run pred17ator serve --host 127.0.0.1 --port 8000
```

> **Optional Local Embeddings:** Default installs keep the dependency footprint lean using the built-in offline deterministic Chroma embedder. To opt into `PRED17_MEMORY_EMBEDDING=sentence_transformers`, install with `uv sync --extra embeddings`.

Verify the server is healthy on **http://127.0.0.1:8000**:

```bash
curl -fsS http://127.0.0.1:8000/api/health | python3 -m json.tool
curl -fsS http://127.0.0.1:8000/api/budget | python3 -m json.tool
```

### Rebuilding the React SPA (`frontend/`)
When modifying TypeScript/React code in the flattened `frontend/` workspace:

```bash
cd frontend && npm ci && npx tsc --noEmit && npm run build
```

Vite writes the production bundle directly into `src/pred17ator/web/static/`, which `pred17ator serve` hosts automatically.

---

## 2. `.env` Configuration Reference

`.env` lives at the repository root and is strictly gitignored. Template defaults live in `.env.example` and are loaded into typed `Settings` (`src/pred17ator/settings.py`).

### 2.1 Dual-Provider AI & Live X Search

```dotenv
# Active provider & reasoning defaults
PRED17_LLM_PROVIDER=openrouter                      # openrouter | gemini
PRED17_THINKING_LEVEL=max                           # minimal | low | medium | high | xhigh | max
PRED17_REASONING_MODEL=google/gemini-4-neon
PRED17_IMAGE_MODEL=google/gemini-nano-banana-3
PRED17_VIDEO_MODEL=google/gemini-omni-1.2-flash

# Provider keys (set one or both)
PRED17_OPENROUTER_API_KEY=sk-or-...                 # https://openrouter.ai/keys
PRED17_GEMINI_API_KEY=...                           # https://aistudio.google.com/apikey

# Live X trend & citation search (Grok 4.7 via OpenRouter by default)
PRED17_X_SEARCH_BACKEND=auto                        # auto | grok | x_api
PRED17_GROK_X_SEARCH_MODEL=x-ai/grok-4.7
PRED17_X_BEARER_TOKEN=                              # Optional search-only bearer token (never used for posting)
```

### 2.2 X Publishing — Dec 2026+ `console.x.com` OAuth 2.0 PKCE (Recommended)

Apps created in `console.x.com` on or after **December 1, 2026** require **OAuth 2.0 PKCE** User-Context login (X retired static OAuth 1.0a User Access Tokens for new apps).

1. Open **`console.x.com` → Apps → Your App → Settings → User authentication settings**:
   - **App permissions:** `Read and write`
   - **Type of app:** `Web app, automated app or bot` (Confidential client)
   - **Callback URI / Redirect URL:** register **`http://127.0.0.1:8000/api/x/oauth/callback`** with **zero trailing slash**.
     > **Critical:** `127.0.0.1` and `localhost` do **not** match byte-for-byte on X's OAuth server. Open Studio on `http://127.0.0.1:8000` (matching the default callback preset) or select the exact preset in `XConnectModal` that matches `console.x.com`.
2. Add your OAuth 2.0 credentials to `.env`:
   ```dotenv
   PRED17_X_OAUTH2_CLIENT_ID=<your-client-id>
   PRED17_X_OAUTH2_CLIENT_SECRET=<your-client-secret>
   # Optional explicit override (must match console.x.com byte-for-byte):
   #PRED17_X_OAUTH2_REDIRECT_URI=http://127.0.0.1:8000/api/x/oauth/callback
   ```
3. Restart `pred17ator serve`, open **Connect X Account** in Studio, stay signed into `x.com` in the same browser, and click **Connect with X**.
4. On X's consent screen, check **`I trust this app`** before clicking **`Authorize app`**.
5. Studio exchanges the PKCE code, fetches `/2/users/me`, persists auto-refreshing tokens to `data/x_tokens.sqlite` (`chmod 0o600`), and redirects back with `?x_connected=1`.
   - *Browser proxy tip:* If a browser proxy intercepts loopback redirects, open **Fix 'Something went wrong' on X** inside `XConnectModal` and paste the redirected `http://127.0.0.1:8000/api/x/oauth/callback?state=...&code=...` URL into the manual completion box (`POST /api/x/oauth/complete`).

*Legacy Pre-Dec 2026 Apps (OAuth 1.0a):* Either set `PRED17_X_API_KEY`, `PRED17_X_API_SECRET`, `PRED17_X_ACCESS_TOKEN`, `PRED17_X_ACCESS_TOKEN_SECRET` in `.env`, or paste them directly into Tab 2 (`Direct Keys (Legacy 1.0a)`) of `XConnectModal` (`POST /api/x/credentials`).

### 2.3 Storage, Security, Proxy & Optional Integrations

```dotenv
# Unified runtime data directory, server URL & budget ceiling
PRED17_BASE_URL=http://127.0.0.1:8000               # Default loopback origin for Studio & OAuth callbacks
PRED17_DATA_DIR=data
PRED17_X_TOKEN_STORE_PATH=data/x_tokens.sqlite
PRED17_CHROMA_PATH=./data/chroma
PRED17_COST_CAP_USD=5.0
PRED17_GLOBAL_COST_CAP_USD=5.0
PRED17_COST_WARN_PCT=0.80

# Environment, HMAC approval signing & optional non-loopback bearer auth
PRED17_ENV=dev                                      # dev | test | ci | production
PRED17_HMAC_SECRET=<32+ char random hex>            # Fail-closed (RuntimeError) if unset outside dev/test/ci
PRED17_STUDIO_API_TOKEN=                            # Required when binding --host to a non-loopback address

# Network proxy for firewalled api.x.com:443 hosts (keep LLM endpoints direct)
#HTTPS_PROXY=http://proxy.example.com:8080
#HTTP_PROXY=http://proxy.example.com:8080
#NO_PROXY=localhost,127.0.0.1,::1,openrouter.ai,generativelanguage.googleapis.com

# Optional Langfuse tracing (opt-in; zero telemetry by default) & P-27 notifications
#LANGFUSE_PUBLIC_KEY=pk-...
#LANGFUSE_SECRET_KEY=sk-...
#LANGFUSE_HOST=http://localhost:3000
#PRED17_TELEGRAM_BOT_TOKEN=
#PRED17_DISCORD_WEBHOOK_URL=
```

> **Non-Loopback Binding & Production Security:**
> - `pred17ator serve` defaults to `--host 127.0.0.1 --port 8000` (`PRED17_BASE_URL=http://127.0.0.1:8000`). If you bind `--host` to a non-loopback address (e.g. `0.0.0.0`), the CLI **fails closed** unless `PRED17_STUDIO_API_TOKEN` is set (enforcing `Authorization: Bearer <token>` on `/api/*` and `?token=<token>` or `Authorization` header on WebSockets) or `--allow-unauthenticated-lan` is explicitly passed.
> - Whenever `PRED17_ENV` is outside `dev`/`test`/`ci` (such as `production`), `PRED17_HMAC_SECRET` is mandatory and fails closed with `RuntimeError` if unset. In `dev`/`test`/`ci`, an ephemeral per-process secret is generated automatically when unset.
>
> **Firewall / Proxy Verification:** If direct TCP egress to `api.x.com:443` is blocked, `XPublisher`, `XSearchTool`, and `x_oauth` honor `HTTPS_PROXY` automatically (`httpx`). Verify proxy reachability with:
> `curl -I --max-time 8 --proxy http://proxy.example.com:8080 https://api.x.com/2/openapi.json`

---

## 3. CLI Reference

Defined in `pyproject.toml` (`[project.scripts]`) and implemented in `src/pred17ator/cli.py`:

| Command | Purpose | Example |
| :--- | :--- | :--- |
| `pred17ator serve` | Launch FastAPI + React Hybrid X Studio server (`127.0.0.1:8000`; requires `PRED17_STUDIO_API_TOKEN` for non-loopback `--host`) | `uv run pred17ator serve --host 127.0.0.1 --port 8000` |
| `pred17ator run` | Execute one X campaign directly from CLI | `uv run pred17ator run "AI agents in 2026" --mode thread --provider openrouter --thinking-level max --dry-run` |
| `pred17ator status` | List persisted LangGraph checkpoint thread IDs | `uv run pred17ator status` |
| `pred17ator budget` | Show cumulative SQLite spend vs. global cap | `uv run pred17ator budget` |
| `pred17ator doctor` | Verify configs, `CHANGELOG-config.md`, 16 SHA-256 prompts & keys | `uv run pred17ator doctor` |
| `pred17ator replay` / `pred17ator-replay` | Inspect checkpoint state for a thread without invoking LLMs | `uv run pred17ator-replay <thread_id> --db data/checkpoints.sqlite` |

---

## 4. `data/` SQLite WAL Backup & Restore

All runtime state lives inside `data/`: `campaigns.sqlite`, `checkpoints.sqlite` (+ `.ledger.json`), `cost_ledger.sqlite`, `x_tokens.sqlite` (`0o600`), `chroma/`, and `drafts/{images,videos}/`.

> **CRITICAL — Never `mv` or `cp` live WAL SQLite files without checkpointing first.** Unflushed `-wal` journals can hold megabytes of live campaigns and checkpoints; copying only the `.sqlite` main file silently discards committed WAL data.

### Safe Backup Procedure
1. Stop `pred17ator serve` (confirm zero running `uvicorn` / `pred17ator` processes).
2. Flush all 4 WAL journals cleanly with `PRAGMA wal_checkpoint(TRUNCATE)`:
   ```bash
   uv run python -c "
   import sqlite3, pathlib
   for name in ('campaigns.sqlite', 'checkpoints.sqlite', 'cost_ledger.sqlite', 'x_tokens.sqlite'):
       p = pathlib.Path('data') / name
       if p.is_file():
           with sqlite3.connect(p) as c:
               print(name, c.execute('PRAGMA wal_checkpoint(TRUNCATE)').fetchall())
   "
   ```
3. Archive `data/` (and optionally `.env`) outside the repo with restricted permissions:
   ```bash
   umask 077
   tar -czf ~/pred17ator-backup-$(date +%Y%m%d-%H%M%S).tar.gz data/
   ```
4. For portable Chroma memory exports, use `src/pred17ator/memory/backup.py`, which validates JSON exports against `src/pred17ator/memory/memory_export.schema.json`.

### Safe Restore Procedure
1. Stop `pred17ator serve`, extract the backup archive into the repo root, and enforce token file permissions:
   ```bash
   chmod 600 data/x_tokens.sqlite
   ```
2. Verify with `uv run pred17ator status`, `uv run pred17ator budget`, and `uv run pred17ator doctor`.

---

## 5. `$5.00` Global Budget Cap & Live Updates

`CostTracker` (`src/pred17ator/observability/cost.py`) enforces both per-campaign and global USD caps directly against `data/cost_ledger.sqlite` (WAL mode):

- **Pre-Flight Blocking:** Before any paid LLM, Grok X-search, Nano Banana 3 image, or Omni 1.2 Flash video request executes, `check_budget()` blocks calls that would breach the cap (`BudgetExceededError` → HTTP `402 Payment Required`), while preserving the exact LangGraph checkpoint for resume.
- **80% Warning:** Emits a one-time `budget_warning` log event and switches the Studio Budget Pill to amber at `>= 80%` (`$4.00` of `$5.00`).
- **Live Runtime Cap Updates (No Restart Needed):**
  - Open the **Cost Ledger Drawer** in Studio → **Update Global Cap ($)** (`PATCH /api/budget/cap`), OR
  - When a campaign hits the cap, edit **Global Cap ($)** / **Campaign Cap ($)** directly inside **`ResumeBanner`** and click **Resume from Checkpoint** (`POST /api/campaigns/{id}/resume`).
  - Updated caps persist across restarts in the `budget_settings` table inside `data/cost_ledger.sqlite`.
- **Intentional Env Ceiling:** Setting `PRED17_GLOBAL_COST_CAP_USD=<usd>` raises the initial ceiling cleanly; a stale `PRED17_COST_CAP_USD` value alone cannot silently raise the `$5.00` global default.

---

## 6. Troubleshooting Runbook

| Symptom | Likely Root Cause | Resolution |
| :--- | :--- | :--- |
| **X OAuth shows "Something went wrong"** | Callback URI mismatch (`127.0.0.1` vs `localhost` or trailing `/`), wrong app type, or `"I trust this app"` unchecked | Match `console.x.com` Callback URI byte-for-byte (`http://127.0.0.1:8000/api/x/oauth/callback`), verify Confidential Web App + Read/Write perms, check `"I trust this app"`, or paste the redirected URL into `XConnectModal` manual completion. |
| **HTTP `402 Payment Required` / `capped` status** | Cumulative spend in `data/cost_ledger.sqlite` reached `$5.00` (or per-run cap) | Raise `Global Cap ($)` in `ResumeBanner` or Cost Ledger Drawer (`PATCH /api/budget/cap`) and click **Resume from Checkpoint** (or archive & rotate `data/cost_ledger.sqlite` while stopped). |
| **X search offline / amber degraded pill** | Direct `api.x.com` blocked by firewall or invalid `PRED17_X_BEARER_TOKEN` | Keep `PRED17_X_SEARCH_BACKEND=auto` with `PRED17_OPENROUTER_API_KEY` set so Grok 4.7 handles live X search; set `HTTPS_PROXY` + `NO_PROXY` for live X publishing. |
| **OpenRouter video falls back to Veo 3.1 Lite** | OpenRouter account video storage disabled for Omni 1.2 Flash | Enable OpenRouter video storage or switch Provider to **Direct Google Gemini API** (`PRED17_GEMINI_API_KEY`) for direct Omni 1.2 Flash Interactions API generation. |
| **`pred17ator doctor` fails on prompt/config** | Edited `prompts/v1.0/**/*.yaml` without updating `config/prompts.lock.yaml`, or added `config/*.yaml` without `config/CHANGELOG-config.md` entry | Update the `sha256:` digest in `config/prompts.lock.yaml` or add a matching `## [<config-id>]` section in `config/CHANGELOG-config.md`, then re-run `uv run pred17ator doctor`. |
| **Campaign stuck `interrupted` after restart** | Server restarted mid-pipeline | Open the campaign in Studio and click **Resume from Checkpoint** in `ResumeBanner` (`POST /api/campaigns/{id}/resume`); completed nodes are skipped cleanly. |

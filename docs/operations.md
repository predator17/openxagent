# Local Setup & Operations Runbook — `OpenXAgent`

> **Scope:** Copy-paste-ready setup, `.env` configuration (OpenRouter, Direct Google Gemini API, Dec 2026+ `console.x.com` OAuth 2.0 PKCE, and `HTTPS_PROXY`), CLI commands, SQLite WAL backup/restore for `data/`, `$5.00` global budget cap operations, and troubleshooting for **`OpenXAgent` (`openxagent`) v0.2.0**.

---

## 1. Prerequisites & First-Time Setup

- **Python `3.14.11`** (installed automatically by `uv`) and **`uv >= 0.14.0`**
- **Node.js `>= 22` & `npm`** *(only needed when editing `frontend/`; prebuilt assets already ship in `src/openxagent/web/static/`)*
- **FFmpeg** *(optional — only needed for offline local `FFmpegVideoAdapter` fallback or `30`/`60 fps` resampling)*

```bash
git clone https://github.com/predator17/openxagent.git && cd openxagent
uv python install 3.14.11
uv sync --all-extras --all-groups --frozen

cp .env.example .env
chmod 600 .env
# Edit .env with at least one LLM key (OpenRouter and/or Direct Gemini)

uv run openxagent doctor
uv run openxagent serve --host 127.0.0.1 --port 8000
```

> **Optional Local Embeddings:** Default installs keep the dependency footprint lean using the built-in offline deterministic Chroma embedder. To opt into `OPENXAGENT_MEMORY_EMBEDDING=sentence_transformers`, install with `uv sync --extra embeddings`.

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

Vite writes the production bundle directly into `src/openxagent/web/static/`, which `openxagent serve` hosts automatically.

---

## 2. `.env` Configuration Reference

`.env` lives at the repository root and is strictly gitignored. Template defaults live in `.env.example` and are loaded into typed `Settings` (`src/openxagent/settings.py`). Canonical variables use the **`OPENXAGENT_*`** prefix; legacy **`PRED17_*`** environment variables remain supported automatically as backwards-compatible fallbacks for existing setups.

### 2.1 Dual-Provider AI & Live X Search

```dotenv
# Active provider & reasoning defaults
OPENXAGENT_LLM_PROVIDER=openrouter                      # openrouter | gemini
OPENXAGENT_THINKING_LEVEL=max                           # minimal | low | medium | high | xhigh | max
OPENXAGENT_REASONING_MODEL=google/gemini-4-neon
OPENXAGENT_IMAGE_MODEL=google/gemini-nano-banana-3
OPENXAGENT_VIDEO_MODEL=google/gemini-omni-1.2-flash

# Provider keys (set one or both)
OPENXAGENT_OPENROUTER_API_KEY=sk-or-...                 # https://openrouter.ai/keys
OPENXAGENT_GEMINI_API_KEY=...                           # https://aistudio.google.com/apikey

# Live X trend & citation search (Grok 4.7 via OpenRouter by default)
OPENXAGENT_X_SEARCH_BACKEND=auto                        # auto | grok | x_api
OPENXAGENT_GROK_X_SEARCH_MODEL=x-ai/grok-4.7
OPENXAGENT_X_BEARER_TOKEN=                              # Optional search-only bearer token (never used for posting)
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
   OPENXAGENT_X_OAUTH2_CLIENT_ID=<your-client-id>
   OPENXAGENT_X_OAUTH2_CLIENT_SECRET=<your-client-secret>
   # Optional explicit override (must match console.x.com byte-for-byte):
   #OPENXAGENT_X_OAUTH2_REDIRECT_URI=http://127.0.0.1:8000/api/x/oauth/callback
   ```
3. Restart `openxagent serve`, open **Connect X Account** in Studio, stay signed into `x.com` in the same browser, and click **Connect with X**.
4. On X's consent screen, check **`I trust this app`** before clicking **`Authorize app`**.
5. Studio exchanges the PKCE code, fetches `/2/users/me`, persists auto-refreshing tokens to `data/x_tokens.sqlite` (`chmod 0o600`), and redirects back with `?x_connected=1`.
   - *Browser proxy tip:* If a browser proxy intercepts loopback redirects, open **Fix 'Something went wrong' on X** inside `XConnectModal` and paste the redirected `http://127.0.0.1:8000/api/x/oauth/callback?state=...&code=...` URL into the manual completion box (`POST /api/x/oauth/complete`).

*Legacy Pre-Dec 2026 Apps (OAuth 1.0a):* Either set `OPENXAGENT_X_API_KEY`, `OPENXAGENT_X_API_SECRET`, `OPENXAGENT_X_ACCESS_TOKEN`, `OPENXAGENT_X_ACCESS_TOKEN_SECRET` in `.env`, or paste them directly into Tab 2 (`Direct Keys (Legacy 1.0a)`) of `XConnectModal` (`POST /api/x/credentials`).

### 2.3 Storage, Security, Proxy & Optional Integrations

```dotenv
# Unified runtime data directory, server URL & budget ceiling
OPENXAGENT_BASE_URL=http://127.0.0.1:8000               # Default loopback origin for Studio & OAuth callbacks
OPENXAGENT_DATA_DIR=data
OPENXAGENT_X_TOKEN_STORE_PATH=data/x_tokens.sqlite
OPENXAGENT_CHROMA_PATH=./data/chroma
OPENXAGENT_COST_CAP_USD=5.0
OPENXAGENT_GLOBAL_COST_CAP_USD=5.0
OPENXAGENT_COST_WARN_PCT=0.80

# Environment, HMAC approval signing & optional non-loopback bearer auth
OPENXAGENT_ENV=dev                                      # dev | test | ci | production
OPENXAGENT_HMAC_SECRET=<32+ char random hex>            # Fail-closed (RuntimeError) if unset outside dev/test/ci
OPENXAGENT_STUDIO_API_TOKEN=                            # Required when binding --host to a non-loopback address

# Network proxy for firewalled api.x.com:443 hosts (keep LLM endpoints direct)
#HTTPS_PROXY=http://proxy.example.com:8080
#HTTP_PROXY=http://proxy.example.com:8080
#NO_PROXY=localhost,127.0.0.1,::1,openrouter.ai,generativelanguage.googleapis.com

# Optional Langfuse tracing (opt-in; zero telemetry by default) & P-27 notifications
#LANGFUSE_PUBLIC_KEY=pk-...
#LANGFUSE_SECRET_KEY=sk-...
#LANGFUSE_HOST=http://localhost:3000
#OPENXAGENT_TELEGRAM_BOT_TOKEN=
#OPENXAGENT_DISCORD_WEBHOOK_URL=
```

> **Non-Loopback Binding & Production Security:**
> - `openxagent serve` defaults to `--host 127.0.0.1 --port 8000` (`OPENXAGENT_BASE_URL=http://127.0.0.1:8000`). If you bind `--host` to a non-loopback address (e.g. `0.0.0.0`), the CLI **fails closed** unless `OPENXAGENT_STUDIO_API_TOKEN` is set (enforcing `Authorization: Bearer <token>` on `/api/*` and `?token=<token>` or `Authorization` header on WebSockets) or `--allow-unauthenticated-lan` is explicitly passed.
> - Whenever `OPENXAGENT_ENV` is outside `dev`/`test`/`ci` (such as `production`), `OPENXAGENT_HMAC_SECRET` is mandatory and fails closed with `RuntimeError` if unset. In `dev`/`test`/`ci`, an ephemeral per-process secret is generated automatically when unset.
>
> **Firewall / Proxy Verification:** If direct TCP egress to `api.x.com:443` is blocked, `XPublisher`, `XSearchTool`, and `x_oauth` honor `HTTPS_PROXY` automatically (`httpx`). Verify proxy reachability with:
> `curl -I --max-time 8 --proxy http://proxy.example.com:8080 https://api.x.com/2/openapi.json`

---

## 3. CLI Reference

Defined in `pyproject.toml` (`[project.scripts]`) and implemented in `src/openxagent/cli.py`:

| Command | Purpose | Example |
| :--- | :--- | :--- |
| `openxagent serve` | Launch FastAPI + React Hybrid X Studio server (`127.0.0.1:8000`; requires `OPENXAGENT_STUDIO_API_TOKEN` for non-loopback `--host`) | `uv run openxagent serve --host 127.0.0.1 --port 8000` |
| `openxagent run` | Execute one X campaign directly from CLI | `uv run openxagent run "AI agents in 2026" --mode thread --provider openrouter --thinking-level max --dry-run` |
| `openxagent status` | List persisted LangGraph checkpoint thread IDs | `uv run openxagent status` |
| `openxagent budget` | Show cumulative SQLite spend vs. global cap | `uv run openxagent budget` |
| `openxagent doctor` | Verify configs, `CHANGELOG-config.md`, 16 SHA-256 prompts & keys | `uv run openxagent doctor` |
| `openxagent replay` / `openxagent-replay` | Inspect checkpoint state for a thread without invoking LLMs | `uv run openxagent-replay <thread_id> --db data/checkpoints.sqlite` |

---

## 4. `data/` SQLite WAL Backup & Restore

All runtime state lives inside `data/`: `campaigns.sqlite`, `checkpoints.sqlite` (+ `.ledger.json`), `cost_ledger.sqlite`, `x_tokens.sqlite` (`0o600`), `chroma/`, and `drafts/{images,videos}/`.

> **CRITICAL — Never `mv` or `cp` live WAL SQLite files without checkpointing first.** Unflushed `-wal` journals can hold megabytes of live campaigns and checkpoints; copying only the `.sqlite` main file silently discards committed WAL data.

### Safe Backup Procedure
1. Stop `openxagent serve` (confirm zero running `uvicorn` / `openxagent` processes).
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
   tar -czf ~/openxagent-backup-$(date +%Y%m%d-%H%M%S).tar.gz data/
   ```
4. For portable Chroma memory exports, use `src/openxagent/memory/backup.py`, which validates JSON exports against `src/openxagent/memory/memory_export.schema.json`.

### Safe Restore Procedure
1. Stop `openxagent serve`, extract the backup archive into the repo root, and enforce token file permissions:
   ```bash
   chmod 600 data/x_tokens.sqlite
   ```
2. Verify with `uv run openxagent status`, `uv run openxagent budget`, and `uv run openxagent doctor`.

---

## 5. `$5.00` Global Budget Cap & Live Updates

`CostTracker` (`src/openxagent/observability/cost.py`) enforces both per-campaign and global USD caps directly against `data/cost_ledger.sqlite` (WAL mode):

- **Pre-Flight Blocking:** Before any paid LLM, Grok X-search, Nano Banana 3 image, or Omni 1.2 Flash video request executes, `check_budget()` blocks calls that would breach the cap (`BudgetExceededError` → HTTP `402 Payment Required`), while preserving the exact LangGraph checkpoint for resume.
- **80% Warning:** Emits a one-time `budget_warning` log event and switches the Studio Budget Pill to amber at `>= 80%` (`$4.00` of `$5.00`).
- **Live Runtime Cap Updates (No Restart Needed):**
  - Open the **Cost Ledger Drawer** in Studio → **Update Global Cap ($)** (`PATCH /api/budget/cap`), OR
  - When a campaign hits the cap, edit **Global Cap ($)** / **Campaign Cap ($)** directly inside **`ResumeBanner`** and click **Resume from Checkpoint** (`POST /api/campaigns/{id}/resume`).
  - Updated caps persist across restarts in the `budget_settings` table inside `data/cost_ledger.sqlite`.
- **Intentional Env Ceiling:** Setting `OPENXAGENT_GLOBAL_COST_CAP_USD=<usd>` raises the initial ceiling cleanly; a stale `OPENXAGENT_COST_CAP_USD` value alone cannot silently raise the `$5.00` global default.

---

## 6. Troubleshooting Runbook

| Symptom | Likely Root Cause | Resolution |
| :--- | :--- | :--- |
| **X OAuth shows "Something went wrong"** | Callback URI mismatch (`127.0.0.1` vs `localhost` or trailing `/`), wrong app type, or `"I trust this app"` unchecked | Match `console.x.com` Callback URI byte-for-byte (`http://127.0.0.1:8000/api/x/oauth/callback`), verify Confidential Web App + Read/Write perms, check `"I trust this app"`, or paste the redirected URL into `XConnectModal` manual completion. |
| **HTTP `402 Payment Required` / `capped` status** | Cumulative spend in `data/cost_ledger.sqlite` reached `$5.00` (or per-run cap) | Raise `Global Cap ($)` in `ResumeBanner` or Cost Ledger Drawer (`PATCH /api/budget/cap`) and click **Resume from Checkpoint** (or archive & rotate `data/cost_ledger.sqlite` while stopped). |
| **X search offline / amber degraded pill** | Direct `api.x.com` blocked by firewall or invalid `OPENXAGENT_X_BEARER_TOKEN` | Keep `OPENXAGENT_X_SEARCH_BACKEND=auto` with `OPENXAGENT_OPENROUTER_API_KEY` set so Grok 4.7 handles live X search; set `HTTPS_PROXY` + `NO_PROXY` for live X publishing. |
| **OpenRouter video falls back to Veo 3.1 Lite** | OpenRouter account video storage disabled for Omni 1.2 Flash | Enable OpenRouter video storage or switch Provider to **Direct Google Gemini API** (`OPENXAGENT_GEMINI_API_KEY`) for direct Omni 1.2 Flash Interactions API generation. |
| **`openxagent doctor` fails on prompt/config** | Edited `prompts/v1.0/**/*.yaml` without updating `config/prompts.lock.yaml`, or added `config/*.yaml` without `config/CHANGELOG-config.md` entry | Update the `sha256:` digest in `config/prompts.lock.yaml` or add a matching `## [<config-id>]` section in `config/CHANGELOG-config.md`, then re-run `uv run openxagent doctor`. |
| **Campaign stuck `interrupted` after restart** | Server restarted mid-pipeline | Open the campaign in Studio and click **Resume from Checkpoint** in `ResumeBanner` (`POST /api/campaigns/{id}/resume`); completed nodes are skipped cleanly. |

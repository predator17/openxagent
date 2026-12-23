# Hybrid X Studio, REST/WS API & X v2 Publishing Contract

> **Scope:** Complete living specification for the **Obsidian & Brushed Gold** dark-only **Hybrid X Studio** (`frontend/` → prebuilt into `src/openxagent/web/static/`), the **FastAPI REST & WebSocket API** (`src/openxagent/web/`), and the **native async `httpx` X API v2 publishing & OAuth 2.0 PKCE contract** (`src/openxagent/tools/publishing/`).
>
> Live OpenAPI schema is served at `GET /openapi.json` (interactive Swagger UI at `/docs`).

---

## 1. Hybrid X Studio — Design System & Workspace

### 1.1 Obsidian & Brushed Gold ("Noir & Gold") — Dark-Only Theme
The Studio is strictly **dark-only** (`color-scheme: dark`, zero light-mode toggle), built with React 19, TypeScript, Vite, Tailwind CSS v4 (`@tailwindcss/vite`), and `lucide-react` icons. Key tokens in `frontend/src/index.css`:

| Token | Value | Usage |
| :--- | :--- | :--- |
| `--surface-canvas` / `--surface-panel` | `#08080A` / `#0F0F13` | Obsidian background canvas, TopBar, Sidebar, CompanionRail, Modals, Drawers |
| `--surface-card` / `--surface-elevated` | `#15151B` / `#1C1C24` | Tweet cards, pills, inputs, `ResumeBanner`, hover surfaces |
| `--text-primary` / `--text-secondary` / `--text-muted` | `#F6F4EF` / `#A39E93` / `#6E6A61` | Warm ivory copy, warm stone subtitles, timestamps & hints |
| `--gold` / `--gold-hover` / `--gold-champagne` | `#D4AF37` / `#E5C458` / `#E8C96D` | Primary CTAs (`Create`, `Resume`, `Publish to X`), active pills, `CharRing` |
| `--text-on-gold` | `#09090B` | High-contrast (`>10:1`) button ink on brushed-gold CTAs |
| `--sem-ok` / `--sem-warn` / `--sem-danger` | `#34D399` / `#F59E0B` / `#FB7185` | Emerald (Pass/`>=85`/Published), Amber (`250–280` chars/Warn/Paused), Crimson (`>280`/Block/Capped) |

Typography uses `Inter` (`15.5px` composer body) + `JetBrains Mono` (slugs, URLs, env vars) with mandatory `.tabular-nums` on spend, scores, timers, and character counters. All modals/drawers implement `role="dialog"`, `aria-modal="true"`, `Escape` dismissal, `:focus-visible` gold outlines, and `@media (prefers-reduced-motion: reduce)`.

### 1.2 Workspace State Machine

```mermaid
flowchart LR
    ZEN["ZenLauncher<br/>(Prompt + Media Params)"] -->|"POST /api/campaigns<br/>(⌘↵)"| LIVE["LiveActivityFeed<br/>(WS Thinking + Tools)"]
    LIVE -->|"restart / error / cap"| RES["ResumeBanner<br/>(Checkpoint Resume + Cap Override)"]
    RES -->|"POST /resume"| LIVE
    LIVE -->|"awaiting_topic"| ANG["AnglePicker<br/>(3 Ranked X Angles + Custom)"]
    ANG -->|"POST /select-topic"| LIVE
    LIVE -->|"awaiting_review"| COMP["Mode A: XThreadComposer<br/>+ CompanionRail"]
    COMP <-->|"Composer | Storyboard"| STORY["Mode B: StoryboardCanvas<br/>(55% Visuals | 45% Thread)"]
    COMP -->|"Dry-Run ON"| DRY["Dry-Run Receipt (dry_run_ok)"]
    COMP -->|"Publish Live / TopBar CTA"| MOD["PublishModal<br/>(Cancel auto-focused)"]
    STORY -->|"Publish Live"| MOD
    MOD -->|"Confirm & Post"| PUB["Live X Receipt + Tweet Links"]
```

### 1.3 Studio Component Architecture (`frontend/src/components/`)

| Component | Purpose & Key Implemented Controls |
| :--- | :--- |
| **`TopBar`** | Sidebar toggle, `Composer`/`Storyboard` tablist, `Pick Angle` pill, champagne **`Grok 4.7 Live X`** badge (when `x_search_backend === "grok"`), Model/Provider/Thinking pill (`ModelSettingsModal`), Pipeline pill, Budget pill (`$spend / $cap`), and prominent **`Publish to X`** button (or `safeExternalUrl`-validated emerald **`Published on X ↗`** link once published). |
| **`ZenLauncher`** | Centered prompt composer (`⌘↵` / `Ctrl+Enter`), OpenRouter ↔ Gemini toggle, `Thread`/`Single` mode, `3 Angles` switch, Nano Banana 3 count (`1|2|3`), opt-in Omni 1.2 Flash video toggle with cost estimate, per-run cap input, starter prompt chips, and collapsible **`Media Parameters`** drawer (14 image aspect ratios, `1K–8K`, background, `PNG`/`JPEG`/`WebP` + quality, style presets, negative prompt, seed; video resolution `360p–4K`, durations, **Sound & Music** toggle + audio prompt, `24/30/60 fps`, camera motion). |
| **`AnglePicker`** | Scout trend chips + 3 horizontal angle cards (`#1 Recommended` in gold border) showing virality/mood bars, `safeExternalUrl`-validated citations, `Choose Angle ->`, and collapsible custom title/angle form. |
| **`LiveActivityFeed`** | Replaces static spinners while `status === "running"`: 8-stage Obsidian & Gold stepper, `MM:SS` ticking clock, active model/spend pills, calm amber degraded-X-search pill, collapsible live `thinking_delta` stream with pause-on-scroll + `Jump to live`, and chronological tool/LLM activity log. Zero HTTP polling storm while WebSocket stays connected. |
| **`ResumeBanner`** | Shown when `resumable === true` (`interrupted`/`failed`/`capped`): displays status reason, last completed node, campaign + global spend breakdown, auto-opened **`Global Cap ($)`** & **`Campaign Cap ($)`** inputs when capped, provider/thinking tweaks, and brushed-gold **`Resume from Checkpoint`** CTA. |
| **`XThreadComposer`** | Connected vertical tweet timeline showing neutral **`@your_handle`** preview until an X account is connected (then live connected **`@handle`** / `Live as @handle`), `AutoTextarea`, circular 280-char **`CharRing`** (gold `0–249`, amber `250–280`, crimson `>280`), reorder/delete/target-polish controls, debounced 650 ms `PATCH /thread` auto-save, and inline media previews with `Expand in Storyboard` and `Regenerate`. |
| **`StoryboardCanvas`** | 55% obsidian visual stage + 45% compact inline thread. Renders Nano Banana 3 images & HTTP-206-seekable Omni 1.2 Flash `<video>`, Obsidian-Gold spec chips (`1344×756 · 1K · 16:9` / `720p · 4s · 24fps · Audio ON`), 1-click **`Download`** button, filmstrip, per-asset collapsible `Parameters` drawer, tweet attachment selector, and compact **Human Approval Bar** + gated Publish button. |
| **`CompanionRail`** | 320px right rail containing: (1) circular Quality Score ring (`>=85` emerald) + expandable 7-dim rubric + Safety pill; (2) **AI Polish** presets (`Sharpen hook`, `Make punchier`, `Lead with data`, `Trim fluff`) + custom input scoped to whole thread or single tweet; (3) **`Human Review & Approval`** 2-gate card (`Safety` + `Human Approved ✓`) with `Approve Draft` / `Run Safety & Approve Draft`, `Request Revision` (inline Editor feedback), and `Reject`; (4) elevated **`Publish to X`** widget with status badge (`Dry-Run Mode` / `Live Ready` / `Published`), clickable X account readiness bar (`@handle · Live X Ready` or `Connect X Account`), Dry-Run switch, primary CTA, direct **`Publish Live to @handle`** CTA (always accessible even when Dry-Run is ON), `$0` **`Open in X`** / **`Copy Thread`** manual fallback row, and `safeExternalUrl`-validated clickable multi-tweet receipt pills (`Open Tweet #1`, `#2`, …). |
| **`PublishModal`** | Live publish confirmation gate showing tweet/media counts, Tweet #1 preview, non-blocking amber warning when X is disconnected, and **explicit initial focus on `Cancel`** (never on `Confirm & Post to X`). |
| **`XConnectModal`** | Two-tab X authentication modal: **Tab 1 (Default — `OAuth 2.0 (Browser)` for Dec 2026+ `console.x.com` apps):** strictly local loopback presets (`http://127.0.0.1:8000/api/x/oauth/callback` default + `http://localhost:8000/api/x/oauth/callback`) with 1-click copy, `media.write` scope toggle, `x.com`/`twitter.com` auth host selector, required scopes badges (`tweet.read`, `tweet.write`, `users.read`, `media.write`, `offline.access`), `Connect with X` CTA, and collapsible **`Fix 'Something went wrong' on X`** guide (byte-for-byte `127.0.0.1` vs `localhost` warning, `"I trust this app"` checkbox, and manual callback URL paste form calling `POST /api/x/oauth/complete`). **Tab 2 (`Direct Keys (Legacy 1.0a)` for pre-Dec 2026 apps):** 4 password-masked inputs verified live and stored in `data/x_tokens.sqlite` (`POST /api/x/credentials`). Footer includes **`Test Connection`** (`POST /api/x/verify`) and **`Disconnect`** (`POST /api/x/disconnect`). |
| **`ModelSettingsModal`** | OpenRouter ↔ Direct Gemini switcher, live catalog `Refresh` button, 3 searchable model pickers (reasoning, image, video) showing pricing/context/native-audio badges, 6-tier Thinking Level selector with real-time `resolveEffectiveThinkingEffort()` preview, and synced default Media Parameters. |
| **`Drawers` & `Sidebar`** | 460px slide-over **Pipeline Inspector** (10-step timeline, persisted `activity_log`, `v1 ↔ v2` word-level diff) and **Cost Ledger** (modality bars, call log, inline `PATCH /api/budget/cap` editor). 240px collapsible **Sidebar** with `?campaign=` URL sync, two-step delete confirmation, and clickable X status footer. |

---

## 2. FastAPI REST & WebSocket API Reference

All endpoints live under `/api` (`src/openxagent/web/routes.py`) and serve the prebuilt SPA on all non-`/api` paths (`src/openxagent/web/app.py`).

- **Optional Bearer Token Authentication:** When `OPENXAGENT_STUDIO_API_TOKEN` is configured (required automatically for non-loopback `openxagent serve --host`; legacy `PRED17_*` env vars remain supported as automatic fallbacks), all `/api/*` requests must include `Authorization: Bearer <token>` and WebSocket clients must pass `?token=<token>` or the `Authorization` header (`/api/health`, `/api/x/oauth/callback`, and HMAC-verified `/api/campaigns/{id}/approve|reject` remain exempt).
- **Origin & Security Headers:** Mutating HTTP routes enforce same-origin `Origin` checks against configured `cors_origins` (`403` on cross-site mismatch), and every response sets `X-Frame-Options: DENY`, `X-Content-Type-Options: nosniff`, `Referrer-Policy: no-referrer`, and a strict `Content-Security-Policy`.
- **Frontend External URL Safety:** All external `<a href>` links (`AnglePicker`, `CompanionRail`, `TopBar`) and OAuth redirects (`XConnectModal`) are validated through `safeExternalUrl()` (`frontend/src/utils/urlSafety.ts`), permitting only `http:` and `https:` schemes.

### 2.1 System, Provider Catalog & Budget

| Method & Path | Query / Body | Response & Notes |
| :--- | :--- | :--- |
| `GET /api/health` | — | `HealthResponse`: runtime status, Python version, active provider/thinking/models, provider key flags, `x_search_backend` (`grok\|x_api\|none`), `grok_x_search_model`. |
| `GET /api/providers/models` | `?provider=openrouter\|gemini&refresh=false` | `ProviderModelsResponse`: live or 5-min cached reasoning, image, and video catalogs with capability metadata and pricing summaries. |
| `GET /api/budget` | — | `BudgetResponse`: `global_spend_usd`, `global_cap_usd`, SQLite `by_modality` / `by_model` breakdowns, and chronological call ledger. |
| `PATCH /api/budget/cap` | `{ "global_cap_usd": 10.0 }` (`0 < cap <= 500`) | Persists new global USD ceiling in `data/cost_ledger.sqlite` (`budget_settings`) across restarts; returns updated `BudgetResponse`. |

### 2.2 X (Twitter) Account & OAuth 2.0 PKCE

| Method & Path | Query / Body | Response & Notes |
| :--- | :--- | :--- |
| `GET /api/x/status` | — | `XConnectionStatusResponse`: `connected`, `auth_mode` (`oauth2\|oauth1\|none`), `@username`, `stored_in_db`, `callback_url`, `callback_presets`, `proxy_active`, `missing_env_vars`. |
| `POST /api/x/verify` | — | Live-verifies active User-Context auth against `GET https://api.x.com/2/users/me`; returns `XVerifyResponse`. |
| `POST /api/x/credentials` | `XSaveCredentialsRequest` (`mode: "oauth1" \| "oauth2_token"`, keys, `verify: true`) | Validates, optionally verifies live against X, persists to `data/x_tokens.sqlite` (`0o600`), and returns `XConnectionStatusResponse`. |
| `GET /api/x/oauth/start` | `?redirect_uri=...&include_media_scope=true&auth_host=x.com\|twitter.com` | Generates PKCE `S256` challenge & CSRF `state` (strict loopback callback validation); returns `{ authorize_url, state, redirect_uri, scopes }`. |
| `GET /api/x/oauth/callback` | `?code=...&state=...` (or `?error=...`) | Exchanges code for OAuth 2.0 tokens, fetches `/2/users/me`, saves to `data/x_tokens.sqlite`, and `302` redirects to `/?x_connected=1` (or `/?x_error=...`). |
| `POST /api/x/oauth/complete` | `{ "callback_url": "..." }` or `{ "code": "...", "state": "..." }` | Manual fallback PKCE exchange when a browser proxy blocks loopback redirect; returns `XConnectionStatusResponse`. |
| `POST /api/x/disconnect` | — | Clears stored OAuth 2.0 and OAuth 1.0a rows from `data/x_tokens.sqlite`; returns `{ "disconnected": true }`. |

### 2.3 Campaigns, Review, Media & Live Streaming

| Method & Path | Query / Body | Response & Notes |
| :--- | :--- | :--- |
| `GET /api/campaigns` | — | `CampaignListResponse`: newest-first `CampaignSummary[]` + global spend & cap. |
| `POST /api/campaigns` | `CreateCampaignRequest` (demand, mode, models, thinking, image/video params, cap) | `201 Created` `{ thread_id, status }`; launches async LangGraph pipeline in background. |
| `GET /api/campaigns/{thread_id}` | — | Full `CampaignDetail` snapshot (signals, angles, thread, draft history, critic, safety, media, activity log, receipt, interrupt). |
| `DELETE /api/campaigns/{thread_id}` | — | Cancels active task cleanly, removes campaign record, and returns `{ deleted: true, thread_id }`. |
| `POST /api/campaigns/{thread_id}/resume` | Optional `ResumeCampaignRequest` (`global_cap_usd`, `budget_cap_usd`, provider/model/thinking overrides) | Resumes `interrupted`/`failed`/`capped` campaign from its saved LangGraph checkpoint; returns `CampaignDetail`. |
| `POST /api/campaigns/{thread_id}/select-topic` | `{ index, custom_title?, custom_angle? }` | Resumes `topic_checkpoint` interrupt with chosen or custom angle. |
| `PATCH /api/campaigns/{thread_id}/thread` | `{ posts: string[], attachments?: { [tweetIdx]: assetId[] } }` | Persists inline edits & media bindings (280-char limit enforced on publish); **invalidates prior safety/approval gates** whenever tweet text changes. |
| `POST /api/campaigns/{thread_id}/polish` | `{ instruction, tweet_index?, provider?, reasoning_model?, thinking_level? }` | Rewrites whole thread or one tweet via reasoning model; records new `draft_history` snapshot and invalidates prior safety/approval gates. |
| `POST /api/campaigns/{thread_id}/media/regenerate` | `RegenerateMediaRequest` (`kind`, `prompt`, resolution, aspect ratio, audio/fps/camera/seed overrides) | Generates or regenerates a Nano Banana 3 image or Omni 1.2 Flash video (`RegenerateMediaResponse`). |
| `POST /api/campaigns/{thread_id}/review` | `{ decision: "approve"\|"revise"\|"reject", feedback?, edited_posts? }` | Runs on-demand safety check if `safety` is absent, signs HMAC server-side, and resumes `human` checkpoint (or marks approved for capped/interrupted drafts). |
| `GET /api/campaigns/{thread_id}/approve` / `/reject` | `?key=<idempotency_key>&token=<hmac_sha256>` | Validates decision- and thread-bound HMAC token (`403` on tamper) and renders a minimal escaped, script-free HTML confirmation form submitting `POST` (prefetch-safe). |
| `POST /api/campaigns/{thread_id}/approve` / `/reject` | `?key=<idempotency_key>&token=<hmac_sha256>` (or form fields) | Executes the decision- and thread-bound HMAC-SHA256-verified review decision (`403` on tamper or cross-decision replay); returns `HmacDecisionResponse`. |
| `POST /api/campaigns/{thread_id}/publish` | `{ "dry_run": true \| false }` | Runs honest Dry-Run validation (`status="dry_run_ok"`) or Live X API v2 publish after verifying Safety + Human Approval gates. |
| `GET /api/media/{kind}/{filename}` | Optional `Range: bytes=...` (`kind ∈ {images, videos}`) | Path-confined & extension-allowlisted (`png|webp|jpg|jpeg|svg|mp4|webm`) `64 KiB` streaming (`200` / `206 Partial Content` / `416`), `X-Content-Type-Options: nosniff`, `Cache-Control: private, no-store`, `Content-Security-Policy: sandbox` on SVG. |
| **`WS /api/campaigns/{thread_id}/stream`** | Path param `thread_id`; validates `Origin` header (`1008` on mismatch) and optional `OPENXAGENT_STUDIO_API_TOKEN` (`?token=` or header); closes `4404` if missing | Immediately sends a `snapshot` frame followed by live JSON frames: `node_start`, `node_end`, `state_update`, `cost_tick`, `interrupt`, `done`, `error`, `thinking_delta`, `token_delta`, `llm_start`, `llm_done`, `retry_notice`, `tool_call`, `tool_progress`, `tool_result`, `activity`. |

**HTTP Error Mapping (`_raise_http`):** `400` bad input / missing X credentials / invalid OAuth config · `401` missing/invalid `OPENXAGENT_STUDIO_API_TOKEN` · `402` budget cap exceeded · `403` invalid HMAC token or untrusted `Origin` · `404` campaign/media not found · `409` state conflict · `422` validation failure · `502` upstream media/X API failure.

---

## 3. Native Async `httpx` X API v2 Publishing Contract

`XPublisher` (`src/openxagent/tools/publishing/x.py`) uses pure `httpx.AsyncClient` against `https://api.x.com` (zero third-party X SDKs; automatically honors `HTTPS_PROXY` / `HTTP_PROXY`).

### 3.1 Credential Resolution Priority (User-Context Only)
1. **OAuth 2.0 User-Context token** from `data/x_tokens.sqlite` (or `OPENXAGENT_X_OAUTH2_ACCESS_TOKEN`), auto-refreshing within `120s` of expiry via `POST https://api.x.com/2/oauth2/token` when `refresh_token` + `OPENXAGENT_X_OAUTH2_CLIENT_ID` are available.
2. **Stored OAuth 1.0a 4-key record** in `data/x_tokens.sqlite` (`x_oauth1_credentials`).
3. **Environment OAuth 1.0a keys** (`OPENXAGENT_X_API_KEY`, `OPENXAGENT_X_API_SECRET`, `OPENXAGENT_X_ACCESS_TOKEN`, `OPENXAGENT_X_ACCESS_TOKEN_SECRET`).

App-Only `OPENXAGENT_X_BEARER_TOKEN` is **never** used for write endpoints; missing User-Context credentials raise `CredentialsMissingError` (`tool.publisher.x.credentials_missing`).

### 3.2 Media Upload & Thread Chaining Protocol

1. **Images (`image/png`, `image/jpeg`, `image/webp`, `image/gif`):**
   - `POST https://api.x.com/2/media/upload` (multipart form `media_category=tweet_image`, `media_type=<mime>`, file part `media`).
   - Returns `data.id` (`media_id`).
2. **Chunked Video (`video/mp4`, strictly `< 4 MB` chunks, default `2 MiB`):**
   - **Initialize:** `POST https://api.x.com/2/media/upload/initialize` with JSON `{ "total_bytes", "media_type": "video/mp4", "media_category": "tweet_video" }`.
   - **Append:** `POST https://api.x.com/2/media/upload/{media_id}/append` with multipart `segment_index` + binary `media` chunk for each segment.
   - **Finalize:** `POST https://api.x.com/2/media/upload/{media_id}/finalize` (auth headers only).
   - **Status Poll:** While `processing_info` is present and not `succeeded`/`failed`, polls `GET https://api.x.com/2/media/upload?command=STATUS&media_id={media_id}` respecting `check_after_secs` (clamped `<= 5s`, timeout `180s`), streaming `tool_progress` frames to Studio.
3. **Smart Media Placement (`_assign_media_to_tweets`):**
   - Enforces X's strict rule: each tweet attaches **either 1 video OR 1–4 images, never both**.
   - Videos claim slots first; conflicting images are moved cleanly to the next non-video tweet slot (or dropped with a warning on a single-tweet post rather than triggering HTTP 400). Unsupported MIME types (such as fallback `image/svg+xml`) are skipped safely.
4. **Thread Chaining:**
   - `POST https://api.x.com/2/tweets` with JSON `{ "text": "...", "reply": { "in_reply_to_tweet_id": "<prev_id>" }, "media": { "media_ids": [...] } }`.
   - Builds canonical `https://x.com/{username}/status/{id}` URLs for every posted tweet (`tweet_urls`).
5. **Dry-Run & Crash-Replay Idempotency:**
   - `dry_run=True` validates safety approval, non-empty tweets, and `<= 280` chars without external calls or ledger mutation, returning `PublishReceipt(status="dry_run_ok")`.
   - `dry_run=False` checks and records receipts in `SideEffectLedger` under `{thread_id}:publisher.x:{iteration}` so retries/replays suppress duplicate posts and return the original receipt.

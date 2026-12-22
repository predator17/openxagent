<!-- Doc version: 2.4 · Last updated: 2026-12-22 · Status: Production-synced (Round 6 · XConnectModal OAuth 2.0 PKCE, Live X Readiness, Multi-Tweet Receipts & $0 Manual X Fallback) · Owner: Principal Product Designer & Frontend Architect · Source of truth: docs/product_requirements_document.md v2.0 + frontend/studio/ + src/pred17ator/web/ -->
<!-- v2.4 changelog: Added XConnectModal (OAuth 2.0 PKCE 1-click Connect + OAuth 1.0a checklist + live Test Connection / Disconnect), live X account readiness bar in CompanionRail and clickable X status footer in Sidebar, clickable multi-tweet receipt links (Open Tweet #1, #2, ...), $0 manual X posting bar (Open in X, Copy Thread, Storyboard Download), non-blocking PublishModal amber X warning, and synced Playwright E2E coverage to 20 passing tests (incl. test_18). -->

# UI/UX Design Specifications & Interactive Architecture — `pred17ator` Hybrid X Studio

> **Scope.** Document **#5** of the project inventory — the authoritative design, interaction, visual system, component architecture, and accessibility specification for the **`pred17ator` v0.2.0 Hybrid X Studio** (`frontend/studio/` prebuilt into `src/pred17ator/web/static/`, served by FastAPI on `:8000`).
>
> **Design Philosophy.** Inspired by **Typefully × Linear × Runway**: calm, distraction-free writing paired with razor-sharp visual craft and quiet, on-demand observability. Zero dashboard bloat, zero multi-platform clutter — **100% focused on crafting, visualizing, refining, and publishing X posts and threads**.

---

### 1. Product Experience & Architectural Overview

#### 1.1 Tech Stack & Delivery Architecture

| Layer | Implementation | Location |
|-------|----------------|----------|
| **Backend API & SPA Host** | FastAPI `>=0.115` + Uvicorn `:8000` + WebSockets | `src/pred17ator/web/{app,routes,manager,schemas}.py` |
| **Frontend Framework** | React `19.1` + TypeScript `5.8` + Vite `6.3` | `frontend/studio/src/` |
| **Styling System** | Tailwind CSS `v4.1` (`@tailwindcss/vite`) + CSS custom properties (Dark-Only Obsidian & Brushed Gold) | `frontend/studio/src/index.css` |
| **Iconography** | `lucide-react` (`^0.511.0`) — crisp 14–16px stroke icons | Imported per component (no static SVG icon folders) |
| **Static Bundle Serving** | Prebuilt `index.html` + hashed JS/CSS served directly by `pred17ator serve` | `src/pred17ator/web/static/` |
| **Real-Time Transport** | WebSocket `/api/campaigns/{thread_id}/stream` (initial `snapshot` + live thinking/activity frames; fallback polling ONLY when `!wsConnected`) | `frontend/studio/src/api.ts`, `App.tsx` |
| **Client Persistence** | `localStorage` (model/provider prefs) + URL query sync (`?campaign=<thread_id>`) | `frontend/studio/src/App.tsx` |

#### 1.2 Workspace State Machine & Navigation Flow

```mermaid
flowchart LR
    EMPTY["ZenLauncher<br/>(No active campaign)"] -->|"POST /api/campaigns<br/>(⌘↵ or Create)"| RUN["LiveActivityFeed<br/>(Live Thinking + Tool Stream)"]
    RUN -->|"restart / error / cap"| RESUME["ResumeBanner<br/>(Universal Checkpoint Resume)"]
    RESUME -->|"POST /resume"| RUN
    RUN -->|"interrupt: awaiting_topic"| ANGLE["AnglePicker<br/>(3 Ranked X Angles + Custom)"]
    ANGLE -->|"POST /select-topic"| RUN
    RUN -->|"interrupt: awaiting_review"| COMP["Hybrid Mode A:<br/>XThreadComposer + CompanionRail"]
    COMP <-->|"TopBar Tab / Expand Visual"| STORY["Hybrid Mode B:<br/>StoryboardCanvas (55/45 split)"]
    COMP -->|"Dry-Run ON"| DRY["Dry-Run Receipt<br/>(status: dry_run_ok)"]
    COMP -->|"Dry-Run OFF"| MODAL["PublishModal<br/>(Cancel auto-focused)"]
    STORY -->|"Dry-Run OFF"| MODAL
    MODAL -->|"Confirm & Post to X"| LIVE["Live X Receipt<br/>(Tweet URLs)"]

    TOP["TopBar Persistent Controls"] -.->|"Model Pill"| MSET["ModelSettingsModal<br/>(Provider · Models · Max Thinking)"]
    TOP -.->|"Pipeline Pill"| PDRAW["Pipeline Inspector Drawer<br/>(Steps + v1 <-> v2 Diff)"]
    TOP -.->|"Budget Pill ($x/$5.00)"| BDRAW["Cost Ledger Drawer<br/>(Modality Bars + Call Log)"]
```

---

### 2. Design System — Themes, Tokens & Typography

#### 2.1 Obsidian & Brushed Gold ("Noir & Gold") — Dark-Only Palette

Hybrid X Studio is intentionally **Dark-Only** (`color-scheme: dark`; Light Mode and the legacy theme toggle have been removed) to deliver a calm, high-contrast editorial hardware aesthetic inspired by Linear, Typefully, and Leica/Rolex dark surfaces. Exact CSS custom properties from `frontend/studio/src/index.css`:

| Semantic Token | Value | Role |
|----------------|-------|------|
| `--surface-canvas` | `#08080a` | Deep obsidian application canvas |
| `--surface-panel` | `#0f0f13` | TopBar, Sidebar, CompanionRail, Modals, Drawers |
| `--surface-card` | `#15151b` | Tweet cards, pill containers, ResumeBanner, secondary controls |
| `--surface-elevated` / `--surface-hover` | `#1c1c24` | Inputs, elevated chips, interactive hover surface |
| `--border-subtle` | `rgba(246, 244, 239, 0.08)` | Quiet warm-ivory hairline dividers |
| `--border-strong` | `rgba(246, 244, 239, 0.15)` | Focused inputs, modal/drawer edges |
| `--text-primary` | `#f6f4ef` | Warm ivory headlines, tweet copy, primary labels |
| `--text-secondary` | `#a39e93` | Warm stone descriptions, inactive tabs |
| `--text-muted` | `#6e6a61` | Timestamps, character counters, hints |
| `--gold` / `--gold-hover` | `#d4af37` / `#e5c458` | Primary brushed-gold CTA accent (Create, Resume, Publish, active stepper) |
| `--gold-champagne` | `#e8c96d` | Active pills, thinking stream header, `CharRing` default stroke |
| `--gold-tint` / `--gold-border` / `--gold-ring` | `rgba(212,175,55,0.12 / 0.28 / 0.48)` | Subtle gold badges, hairline borders, `:focus-visible` ring |
| `--text-on-gold` | `#09090b` | High-contrast (>10:1) label ink on brushed-gold buttons |

**Harmonized Semantic Status Accents:**
- **Emerald (`--sem-ok: #34D399`):** Quality Score `>= 85`, Safety Passed, Published/Dry-Run OK, Completed stages, Native Audio badge.
- **Amber (`--sem-warn: #F59E0B`):** Interrupted/Resumable badges, Degraded X Search pill, Character warning (`250..280`), Quality Score `70–84`, Budget `>= 80%` (`$4.00+`), Awaiting Topic / Review.
- **Crimson (`--sem-danger: #FB7185`):** Character overflow (`> 280`), Quality Score `< 70`, Safety Blocked, Budget Capped (`$5.00`), Failed run.

#### 2.2 Typography & Motion

- **UI & Composer Font:** `'Inter', -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif` (Composer body `15.5px` / `leading-[1.52]`, compact UI `12px–13.5px`).
- **Monospace Font:** `'JetBrains Mono', ui-monospace, SFMono-Regular, Menlo, monospace` (model slugs, env vars, keyboard hints).
- **Tabular Numerals:** `.tabular-nums` (`font-variant-numeric: tabular-nums`) mandatory on character counts, USD spend, quality scores, percentages, and durations to prevent jitter during live updates.
- **Reduced Motion:** `@media (prefers-reduced-motion: reduce)` collapses transitions and ping animations to `0.01ms`.

---

### 3. Application Shell & Layout Geometry

```text
+---------------------------------------------------------------------------------------------------+
| TopBar (52px)                                                                                     |
| [=] [X] pred17ator     [ Composer | Storyboard ] [Pick Angle]        [OR · Neon · Max] [Pipe] [$0.42/$5.00] |
+-----------------------+-------------------------------------------------------+-------------------+
| CampaignSidebar       | Main Stage (flex-1)                                   | CompanionRail     |
| (240px collapsible)   |                                                       | (320px in Mode A) |
|                       |  Mode 0: ZenLauncher (680px centered hero card)       |                   |
| [+ New X Post]        |  Live:   LiveActivityFeed (Stepper+Thinking+Tools)    | [ (88) Quality ]  |
|                       |  Paused: ResumeBanner (Checkpoint Resume Card)        | [ Safety: Pass ]  |
| RECENT POSTS          |  Mode 1: AnglePicker (1040px, 3-col cards + custom)   |                   |
|  ● AI Agents Fail...  |  Mode A: XThreadComposer (connected tweet cards)      | [ AI Polish ]     |
|    5 tweets · 2m      |  Mode B: StoryboardCanvas (55% Media | 45% Thread)    |  [Sharpen hook]   |
|  ● AAA Game 2028...   |                                                       |  [Make punchier]  |
|    Interrupted · res. |                                                       |  [Lead w/ data]   |
|                       |                                                       |  [Trim fluff]     |
|                       |                                                       |  [Custom input..] |
|                       |                                                       |                   |
|                       |                                                       | [Dry-Run: ON]     |
|                       |                                                       | [ Verify / Post ] |
+-----------------------+-------------------------------------------------------+-------------------+
```

---

### 4. Detailed Component & Screen Specifications

#### 4.1 `TopBar` (`frontend/studio/src/components/TopBar.tsx` — 52px Height)
- **Left Zone:** Sidebar collapse/expand button (`data-testid="toggle-sidebar-btn"`, `aria-pressed`), brand mark (`𝕏 pred17ator`).
- **Center Zone:** Contextual `role="tablist"` (`Composer` / `Storyboard`) visible whenever the active campaign has draft posts or media, plus optional `Pick Angle` button when `topic_alternatives.length > 0`.
- **Right Zone (Quiet Utility Pills):**
  1. **Grok 4.7 Live X Badge (`data-testid="grok-x-search-badge"`):** Champagne-gold pill (`"Grok 4.7 Live X"`) displayed whenever `GET /api/health` reports `x_search_backend === "grok"`, clearly signalling live X trend & citation grounding via `x-ai/grok-4.7`. (The separate amber `x-search-degraded-pill` inside `LiveActivityFeed` appears strictly when `campaign.x_search_degraded === true`.)
  2. **Model & Provider Status Pill:** Opens `ModelSettingsModal`. Displays active provider (`OpenRouter` or `Gemini`), credential status dot, shortened reasoning model name (e.g., `Gemini 4 Neon`), and compact thinking level badge (`Max`).
  3. **Pipeline Status Pill (`data-testid="pipeline-pill"`):** Live pulsing brushed-gold dot + humanized active node while running (`Scanning X trends`, `Drafting X thread`, etc.), amber on `awaiting_topic` / `awaiting_review` / `interrupted`, emerald on `approved` / `published`, crimson on `failed` / `capped`. Opens the Pipeline Inspector slide-over drawer.
  4. **Budget Ledger Pill (`data-testid="budget-pill"`):** Displays `{globalSpendUsd} / {globalCapUsd}` in tabular numerals (reflecting live `PATCH /api/budget/cap` updates); switches border/text to amber at `>= 80%` and crimson at `100%`. Opens the Cost Ledger drawer.

#### 4.2 `ModelSettingsModal` (`frontend/studio/src/components/ModelSettingsModal.tsx`)
Centered accessible dialog (`role="dialog"`, `aria-modal="true"`, Escape to close) governing dual-provider AI configuration across all new launches, AI Polish calls, and Storyboard regenerations:
- **Provider Switcher (`OpenRouter` vs `Direct Google Gemini API`):** Shows live credential readiness (`Configured` / `Key missing in .env` from `GET /api/health`). Switching provider fetches `GET /api/providers/models?provider=<selected>` and snaps defaults cleanly (`google/gemini-4-neon`, `google/gemini-nano-banana-3`, `google/gemini-omni-1.2-flash` for OpenRouter; bare `gemini-4-neon`, `gemini-nano-banana-3`, `gemini-omni-1.2-flash` for Direct Gemini).
- **Catalog Status & Refresh Button:** Displays `Live` vs `Cached` vs `Offline Curated` badge, timestamp, and a `Refresh` button calling `GET /api/providers/models?provider=...&refresh=true` to bypass the 5-minute TTL.
- **3 Expandable Searchable Model Pickers (`data-testid="model-picker-{reasoning,image,video}"`):**
  - Search filters across `id`, `name`, and `description` (rendering up to 60 prioritized matches with Recommended & selected items pinned at top).
  - Shows pricing summary (`$3.00/$15.00 /1M`, `~$0.025 / 1K`, `$0.07/s (720p w/ audio)`), context length (`1M`), `Recommended` pill, and emerald `Native Audio` badge for Google Omni models.
- **Thinking Level Selector (Default: `"max"` / `"Maximum"`):**
  - Six selectable tiers: `"minimal"`, `"low"`, `"medium"`, `"high"`, `"xhigh"`, and **`"max"` ("Maximum", default)**.
  - **Live Effective Effort Indicator:** Computes `resolveEffectiveThinkingEffort()` in real time so creators see exactly what the provider executes (e.g., *"Maximum → effective `xhigh` on Gemini 4 Neon"*, *"Maximum → effective `high` on Gemini 4 Carbon"*, or *"Maximum → native `max` on Claude Opus 5.6"*).
- **Default Media Parameters Section:** Synced bidirectionally with `ZenLauncher` and persisted in `localStorage` (`pred17ator-media-prefs` via `frontend/studio/src/mediaParams.ts`), exposing default Image (`count 0..4`, `1K/2K/4K/8K`, all 14 Nano Banana 3 aspect ratios, `Auto/Opaque/Transparent` background, `PNG/JPEG/WebP` + quality `50..100`, style preset, negative prompt, seed) and Video (`360p..4K`, aspect ratios, model-aware durations, **Sound & Music** toggle + audio direction prompt, `24/30/60 fps`, camera motion, negative prompt, seed) preferences filtered strictly by live catalog model capabilities.
- **Reset to Defaults:** Restores canonical defaults (`Maximum` thinking, Gemini 4 Neon, Nano Banana 3, Google Omni 1.2 Flash, and default media parameters).

#### 4.3 `ZenLauncher` (`frontend/studio/src/components/ZenLauncher.tsx`)
Centered `680px` calm entry experience shown when no campaign is active:

```text
                       What do you want to post on X?
      Draft punchy threads with Nano Banana 3 visuals and optional Google Omni 1.2 Flash video.

+---------------------------------------------------------------------------+
| Share a topic, link, opinion, or raw note...                              |
|                                                                           |
+---------------------------------------------------------------------------+
| [ OpenRouter | Gemini ]                   [Brain: Neon · Max] [Configure] |
+---------------------------------------------------------------------------+
| [Thread | Single] [3 Angles] [Nano Banana 3 | 1 2 3] [Omni Video] [Cap $5]|
|                                                              [ Create -> ]|
+---------------------------------------------------------------------------+
  [ AI Agents starter ]      [ Product Craft starter ]     [ Data Take starter ]
                             Press ⌘↵ to launch
```

- **Prompt Textarea (`data-testid="demand-input"`):** Auto-focused; `⌘↵` / `Ctrl+Enter` submits immediately.
- **Compact Provider & Model Strip (`data-testid="zen-provider-toggle"`):** One-click OpenRouter vs Gemini toggle plus current reasoning model + thinking level pill opening `ModelSettingsModal`.
- **Format & Media Pill Bar:**
  - `Thread` (3–7 tweets) vs `Single Post` (`<= 280` chars).
  - `3 Angles` (`role="switch"`, default `true` — pauses at `topic_checkpoint`).
  - `Nano Banana 3` image toggle (default `true`) with inline `1 | 2 | 3` image count picker.
  - `Google Omni 1.2 Flash` opt-in video toggle (default `false`, displays transparent `~$0.28/4s · Audio` estimate).
  - Per-run budget cap input (`Cap $`, up to `$500.00`, defaulting to remaining global budget).
- **Granular `Media Parameters` Drawer (`data-testid="media-params-toggle"` / `"media-params-panel"`):**
  - Displays a live collapsed summary chip (`data-testid="media-params-summary"`, e.g. `2K · 4:5 · WEBP · 1080p · 8s · 30fps`) and expands cleanly inside a scrollable `my-auto` flex stage (zero top-composer clipping on `1440×900`).
  - **Image Controls:** Count (`0..4`), resolution (`1K`/`2K`/`4K`/`8K`), all 14 Nano Banana 3 aspect ratios (`16:9`, `1:1`, `9:16`, `4:5`, `3:4`, `4:3`, `3:2`, `2:3`, `21:9`, `5:4`, `1:4`, `4:1`, `1:8`, `8:1`), background (`Auto`/`Opaque`/`Transparent`), output format (`PNG`/`JPEG`/`WebP`) with conditional compression quality slider (`50..100` for JPEG/WebP), style presets (`Editorial`, `Photoreal`, `Cinematic`, `Minimalist`, `3D Render`, `Cyber Noir`), negative prompt, and deterministic seed.
  - **Video Controls:** Resolution (`360p`/`480p`/`720p`/`1080p`/`4K`), aspect ratio (`16:9`/`9:16`/`1:1`/`4:3`/`3:4`/`21:9`), model-aware durations, **Sound & Music** switch (`data-testid="video-audio-toggle"`, `With Sound` / `Muted` with honest model capability badge for Omni always-on native audio vs Veo 3.1 toggleable audio) + audio direction prompt (`data-testid="video-audio-prompt"`), frame rate (`24`/`30`/`60 fps`), camera motion (`Static`, `Slow Pan`, `Dolly In`, `Tracking`, `Orbit`, `Handheld`), negative prompt, and seed.
- **Credential Notice:** Non-blocking amber callout if the selected provider's API key is unconfigured in `.env`.
- **3 Clickable Starter Prompt Cards:** Populate the textarea with ready-to-run X campaign ideas.

#### 4.3b `LiveActivityFeed` (`frontend/studio/src/components/LiveActivityFeed.tsx`)
Rendered in the main stage whenever `campaign.status === "running"` (`data-testid="live-studio-console"`), replacing any static spinner with real-time WebSocket visibility (zero 2-second HTTP polling while WS stays connected):
- **Header & Live Telemetry:** Pulsing brushed-gold indicator, active topic/demand title, humanized active stage, 1-second ticking `MM:SS` elapsed clock (`data-testid="live-elapsed-timer"`), active provider/model/thinking champagne pill (`data-testid="live-model-pill"`), and live `$0.0000` spend badge (`data-testid="live-spend-badge"`).
- **Degraded X Search Pill (`data-testid="x-search-degraded-pill"`):** Calm amber badge (`X live search offline (401) · using model-estimated signals`) displayed automatically when `campaign.x_search_degraded` is true or a degraded `tool_result` arrives.
- **8-Stage Obsidian & Gold Pipeline Stepper:** Visual progression across `Scout` → `Angles` → `Research` → `Write` → `Visuals` → `Critic` → `Safety` → `Review` with emerald checkmarks on completed stages and a brushed-gold active ring.
- **Live Model Thinking Stream (`data-testid="live-thinking-stream"`):** Collapsible (`data-testid="thinking-toggle-btn"`) obsidian monospace panel streaming `thinking_delta` tokens in real time with blinking gold caret, live character count, automatic scroll-to-bottom, and pause-on-scroll-up with a `Jump to live` pill.
- **Live Tool & Backend Activity Feed (`data-testid="live-activity-feed"`):** Chronological feed of `tool_call`, `tool_progress`, `tool_result`, `llm_start`, `llm_done`, `retry_notice`, and `activity` entries with icon coding, node badge, latency chip, champagne cost badge, and clock timestamp. Also displays an emerging draft preview if `writer` has completed before final review.

#### 4.3c `ResumeBanner` (`frontend/studio/src/components/ResumeBanner.tsx`)
Rendered in the main stage whenever `campaign.resumable === true` (`status` in `{"interrupted", "failed", "capped"}`, `data-testid="resume-banner"`):
- **Status & Reason Callout:** Semantic status pill (`Global Budget Cap Reached · Resumable`, `Budget Cap Reached · Resumable`, `Interrupted · Resumable`, or `Paused on Error · Resumable`), a single `role="alert"` callout describing the interruption/cap/error reason, and a tabular breakdown (`data-testid="resume-cap-breakdown"`) showing **both** Campaign (`Campaign: $X.XXXX / $cap`) and Global (`Global: $X.XX / $cap`) spend whenever capped.
- **Checkpoint Telemetry Tiles:** Three Obsidian tiles displaying **Last Completed Stage** (`data-testid="resume-last-stage"` showing humanized label + `last_completed_node`), **Spend So Far** (campaign + global totals), and **Saved Model Stack** (provider, reasoning model, thinking level).
- **Global & Campaign Cap Overrides (`data-testid="resume-tweaks-toggle"`):** Auto-opens whenever `campaign.status === "capped"` or `global_spend_usd >= global_cap_usd`, exposing string-buffered **`Global Cap ($)`** (`data-testid="resume-global-cap-input"`, pre-filled cleanly above current global spend) and **`Campaign Cap ($)`** (`budget_cap_usd`), plus optional `provider` and `thinking_level` overrides.
- **Primary Brushed-Gold CTA (`data-testid="resume-campaign-btn"`):** Submits both `global_cap_usd` and `budget_cap_usd` to `POST /api/campaigns/{id}/resume` (persisting the updated cap via SQLite `budget_settings`) and transitions immediately into `LiveActivityFeed` streaming from the saved LangGraph checkpoint (zero re-execution of completed earlier nodes).

#### 4.4 `AnglePicker` (`frontend/studio/src/components/AnglePicker.tsx`)
Displayed automatically when `campaign.status === "awaiting_topic"` (or toggled via TopBar `Pick Angle`):
- **Trending on X Strip:** Quiet chips showing `ScoutSignal` keywords and virality percentages.
- **3 Horizontal Angle Cards (`data-testid="angle-cards-grid"`, `angle-card-0..2`):**
  - `#1 Recommended` highlighted with brushed-gold border; `#2` and `#3` subtle obsidian cards.
  - Each card shows title, editorial angle summary, rationale, Virality `%` & Mood Alignment `%` bars, clickable source citations (`ExternalLink`), and `Choose Angle ->` button (`POST /api/campaigns/{id}/select-topic`).
- **Custom Angle Override:** Collapsible inline form allowing the creator to enter a `custom_title` and `custom_angle` directly instead of picking a generated option.

#### 4.5 `XThreadComposer` (`frontend/studio/src/components/XThreadComposer.tsx` — Hybrid Mode A Center)
Authentic X-native vertical thread composer with vertical connector lines between chained tweets:
- **Header:** Active topic title, tweet count, and live save indicator (`Saved` / `Saving…` / `Unsaved changes`, debounced 650 ms → `PATCH /api/campaigns/{id}/thread`).
- **Connected Tweet Cards:**
  - Auto-expanding `AutoTextarea` (`15.5px`) styled like an X timeline post.
  - Circular **`CharRing`** (`20×20px` SVG progress ring): Champagne gold (`#E8C96D`) for `0..249`, **Amber (`#F59E0B`) + remaining counter at `250..280`**, **Crimson (`#FB7185`) + negative overflow counter at `> 280`**.
  - Per-tweet toolbar: Move Up (`ArrowUp`), Move Down (`ArrowDown`), Target AI Polish (`Sparkles` — pins `polishTargetIndex` in `CompanionRail`), Delete Tweet (`Trash2`, disabled on single-tweet drafts).
  - **Attached Inline Media Previews:** Displays attached Nano Banana 3 images (`<img>`) and Google Omni 1.2 Flash video (`<video controls playsInline>`) inside the tweet card with one-click `Expand in Storyboard` (`Maximize2`) and inline `Regenerate` (`RefreshCw`).
  - `+ Add tweet to thread` button appends a blank tweet card at the bottom.

#### 4.6 `StoryboardCanvas` (`frontend/studio/src/components/StoryboardCanvas.tsx` — Hybrid Mode B)
Runway-inspired **55% Visual Stage / 45% Compact Thread** split view (`data-testid="storyboard-canvas"`):
- **Left 55% — Hero Media Stage, Spec Chips & Per-Asset Parameters:**
  - Deep obsidian `#050507` preview stage rendering the active Nano Banana 3 image or Google Omni 1.2 Flash `<video controls playsInline>` (streamed with HTTP `Range` seeking via `/api/media/...`).
  - **Obsidian-Gold Spec Chips Overlay (`data-testid="storyboard-asset-specs"`) & 1-Click Download:** Displays rendered asset specs directly over the preview stage — e.g., `Nano Banana 3 · 1344×756 · 1K · 16:9 · JPEG · Seed 42` for images and `Google Omni 1.2 Flash · MP4 · 720p · 4s · 16:9 · 24fps · Audio ON` (emerald) or `Muted` (amber) for videos (also echoed as compact inline badges inside `XThreadComposer`) — paired with a 1-click **`Download`** anchor (`data-testid="storyboard-download-asset-btn"`) for zero-API manual X posting.
  - Asset filmstrip strip + `+ Add Image` (Nano Banana 3) / `+ Omni 1.2 Video` creation buttons.
  - **Creative Parameters & Per-Asset Collapsible `Parameters` Drawer (`data-testid="storyboard-params-toggle"` / `"storyboard-params-panel"`):**
    - Quick Aspect Ratio selector (`16:9`, `1:1`, `9:16` + full capability-filtered dropdown), Style Preset pills (`Editorial`, `Minimal 3D`, `Data Graphic`, `Cinematic`), editable prompt textarea, and Attach-to-Tweet dropdown (`Tweet #1 .. #N`, syncing immediately via `PATCH /thread`).
    - **Expanded Per-Asset Image Parameters:** Resolution (`1K`/`2K`/`4K`/`8K`), background (`Auto`/`Opaque`/`Transparent`), output format (`PNG`/`JPEG`/`WebP`) + quality slider (`50..100`), negative prompt, and seed.
    - **Expanded Per-Asset Video Parameters:** Resolution (`360p`/`480p`/`720p`/`1080p`/`4K`), model-aware duration (`3s..15s`), **Sound & Music** toggle (`storyboard-video-audio-toggle`) + audio direction prompt (`storyboard-video-audio-prompt`), frame rate (`24`/`30`/`60 fps`), camera motion preset (`storyboard-video-camera-motion`), negative prompt, and seed + real-time estimated USD cost (`estimateOmniVideoUsd(durationS, resolution)`).
    - `Regenerate` / `Generate` primary CTA forwarding every active image/video override to `POST /api/campaigns/{id}/media/regenerate`.
- **Right 45% — Compact Inline Thread, Human Approval Bar & Publish Footer:** Keeps tweets editable alongside visuals with `CharRing`, renders a compact **Human Approval Bar** (`data-testid="storyboard-approval-bar"`) with 2-gate pills (`Safety: Passed/Blocked/Pending` + `Human Approved ✓` [`storyboard-approved-badge`] / `Needs Approval`) and inline **`Approve Draft`** / **`Run Safety & Approve Draft`** CTA (`data-testid="storyboard-approve-btn"`), and enforces identical honest Publish gating on `storyboard-publish-btn`.

#### 4.7 `CompanionRail` (`frontend/studio/src/components/CompanionRail.tsx` — 320px Right Rail in Mode A)
1. **Quality Score Card:** Circular `56×56px` SVG score ring (`data-testid="quality-score-value"`): Emerald `>= 85`, Amber `70–84`, Rose `< 70`, delta badge (`+8`), expandable 7-dimension rubric breakdown with per-dimension bars, and Safety status pill (`Safe to post` / `Safety note` / `Blocked by safety` with expandable flags).
2. **AI Polish Studio:**
   - Scope pill showing `Whole thread` or `Tweet #N` (with `×` clear button when targeted from `XThreadComposer`).
   - Four one-click preset pills: **`Sharpen hook`**, **`Make punchier`**, **`Lead with data`**, **`Trim fluff`**.
   - Custom instruction input calling `POST /api/campaigns/{id}/polish` using active provider/model/thinking preferences.
3. **Human Review & Approval Card (`data-testid="human-review-card"` — above Publish Footer):**
   - Rendered whenever generated tweets exist and status is neither `running` nor `awaiting_topic`, displaying header status pill (`Approved`, `Approval Required`, or `Blocked`).
   - **2-Gate Readiness Row (`data-testid="publish-gates"`):** Pairs the Safety gate pill (`Safety: Passed`, `Safety: Blocked`, or `Safety: Pending` with `"Runs automatically on Approve"` subtext) with the Human Approval gate pill (`Approved ✓` [`data-testid="human-approved-badge"`] or `Needs Approval`).
   - **Explicit Review Controls (`POST /api/campaigns/{id}/review`):**
     - Primary emerald-accented CTA (`data-testid="approve-draft-btn"`): **`Approve Draft`** when safety has passed or **`Run Safety & Approve Draft`** when safety is pending (flushes unsaved thread edits first).
     - Secondary actions on `awaiting_review`: **`Request Revision`** (`data-testid="request-revision-btn"` toggling inline `revision-feedback-input` + `revision-submit-btn` `Send to Editor`, switching live into Editor streaming) and **`Reject`** (`data-testid="reject-draft-btn"`).
4. **Sticky Publish Footer (Live X Readiness, Honest Publish Gating & `$0` Manual Fallback):**
   - **Live X Account Readiness Bar (`data-testid="x-account-bar"`):** Displays either an emerald **`@username · Live X Ready`** button (`data-testid="x-connected-btn"`) or a brushed-gold **`Connect X Account`** button (`data-testid="connect-x-btn"`), opening `XConnectModal` on click.
   - **Dry-Run Switch** (ON by default — prevents accidental live X posts).
   - Single brushed-gold CTA (`data-testid="publish-x-btn"`): `Verify X Dry-Run` (executes immediately when Dry-Run is ON) or `Post Thread to X` / `Post to X` (opens `PublishModal` when Dry-Run is OFF). Enabled **only** when `overLimitCount === 0`, `!safetyBlocked`, not running/reviewing, and either `human_approved && safety.passed` or `status === 'awaiting_review' && safety.passed`.
   - When gated (e.g., `capped`/`interrupted` draft with `safety: null`), disables `publish-x-btn` and shows the amber-gold hint (`data-testid="publish-gate-hint"`): *"Approve draft above (runs safety check) or resume pipeline to unlock publishing to X."*
   - **`$0` Manual X Posting Bar (`data-testid="manual-x-actions"`):** Rendered whenever posts exist, pairing **`Open in X`** (`data-testid="open-x-composer-btn"`, pre-filled `https://x.com/intent/post?text=...` link) with **`Copy Thread`** (`data-testid="copy-thread-btn"`, copying formatted numbered thread text with `"Copied!"` confirmation & toast) so creators can always post at `$0` X API cost.
   - **Multi-Tweet `PublishReceipt` Banner (`data-testid="publish-receipt"`):** Shows `dry_run_ok` verification or `Published live to X` with clickable per-tweet pills (`data-testid="receipt-tweet-links"` → `Open Tweet #1`, `#2`, `#3`, … via `receipt-tweet-link-{idx}`).

#### 4.8 Slide-Over Drawers (`frontend/studio/src/components/Drawers.tsx` — 460px Max Width)
1. **Pipeline Inspector Drawer (`data-testid="pipeline-drawer"`):**
   - **Steps & Activity Tab:** Real-time 10-step execution timeline (`X Trend Scan` → `3 Angle Proposals` → `Fact & Context Research` → `X Thread Draft` → `Visuals & Video` → `Editorial Refinement` → `Quality Scoring` → `Safety Verification` → `Creator Review` → `Post to X`) displaying active provider/model/thinking metadata, completion ticks, persisted `activity_log` (`data-testid="drawer-activity-log"`), and latest `live_thinking` summary surviving page reloads.
   - **Version Diff Tab (`v1 ↔ v2`):** Side-by-side version dropdowns comparing any two `draft_history` snapshots (`pipeline`, `polish`, `user_edit`, `revise`) with inline emerald/crimson word-level diff highlighting (`computeWordDiff`).
2. **Cost Ledger Drawer (`data-testid="budget-drawer"`):**
   - Global spend progress bar (`global_spend_usd / global_cap_usd`) across OpenRouter, Grok 4.7 Live X Search, and Direct Gemini calls.
   - Inline **`Update Global Cap ($)`** form (`data-testid="budget-global-cap-input"` / `"budget-global-cap-save"`) calling `PATCH /api/budget/cap` to update and durably persist the studio global budget ceiling across restarts without editing `.env`.
   - Modality breakdown bar (`Text`, `Image`, `Video`) and per-model summary.
   - Chronological call ledger table (`agent`, `model`, `modality`, tokens, `latency_ms`, micro-USD cost, timestamp) backed by `GET /api/budget`.

#### 4.9 `PublishModal` (`frontend/studio/src/components/PublishModal.tsx`)
Deliberate confirmation gate shown **only** when Dry-Run is OFF and the creator clicks `Post to X`:
- Displays thread count (`Post N-tweet thread live to X?`), attached media count, and Tweet #1 preview.
- **Non-Blocking X Account Warning (`data-testid="publish-modal-x-warning"`):** When `GET /api/x/status` reports `connected === false`, shows a calm amber callout linking directly to `XConnectModal` (without blocking custom/mocked test flows).
- **Safety Focus Rule:** On open, focus is placed explicitly on the **`Cancel`** button — never on `Confirm & Post to X` — eliminating accidental Enter-key live posting. `Escape` or backdrop click cancels cleanly unless a publish request is already in flight.

#### 4.9b `XConnectModal` (`frontend/studio/src/components/XConnectModal.tsx`)
Obsidian & Brushed Gold modal (`role="dialog"`, `aria-modal="true"`, `data-testid="x-connect-modal"`, `Escape` to close) managing live X API v2 User-Context authentication:
- **Live Connection Status Header (`data-testid="x-connect-status-header"`):** Emerald pill (`@username · Connected via OAuth 2.0 / OAuth 1.0a`) when connected or amber pill (`Live X API Not Connected`) when unconfigured.
- **Two Clean Auth Tabs:**
  - **`OAuth 2.0 (1-Click)` (`data-testid="x-tab-oauth2"` / `"x-panel-oauth2"`):** Displays the copyable Callback URL (`{base_url}/api/x/oauth/callback`, e.g. `http://localhost:8000/api/x/oauth/callback`, with `x-copy-callback-btn`), the 5 required X scopes (`tweet.read`, `tweet.write`, `users.read`, `media.write`, `offline.access`), and either a brushed-gold **`Connect with X`** CTA (`x-oauth-start-btn` → `GET /api/x/oauth/start`) or a concise `.env` setup guide (`x-oauth2-setup-snippet`).
  - **`OAuth 1.0a Keys` (`data-testid="x-tab-oauth1"` / `"x-panel-oauth1"`):** 4-row environment checklist (`PRED17_X_API_KEY`, `PRED17_X_API_SECRET`, `PRED17_X_ACCESS_TOKEN`, `PRED17_X_ACCESS_TOKEN_SECRET`) with live Emerald `Configured` / Amber `Missing` badges.
- **Live Verification & Disconnect Footer:** **`Test Connection`** (`data-testid="x-verify-btn"` → `POST /api/x/verify`, rendering inline `x-verify-result` status), conditional OAuth 2.0 **`Disconnect`** (`data-testid="x-disconnect-btn"` → `POST /api/x/disconnect`), plus automatic `?x_connected=1` / `?x_error=...` callback toast & URL cleanup on Studio boot.

#### 4.10 `CampaignSidebar` (`frontend/studio/src/components/Sidebar.tsx` — 240px Collapsible)
- `+ New X Post` (`data-testid="new-x-post-btn"`) resets workspace to `ZenLauncher` and clears `?campaign=` from the URL.
- Chronological campaign list with color-coded status dots (pulsing brushed-gold `running`, amber `awaiting_topic`/`awaiting_review`/`interrupted` with `"Interrupted · resumable"` subtitle, emerald `approved`/`published`, crimson `failed`/`capped`), compact metadata (`5 tweets · 2 visuals · 3m ago`), and **two-step inline delete confirmation** (first click arms delete, second click executes `DELETE /api/campaigns/{id}`).
- **Live X Account Footer (`data-testid="sidebar-x-status-btn"`):** Clickable bottom status pill showing `@username` (emerald) or `Connect X` (amber/gold), opening `XConnectModal` from any screen.
- **URL Synchronization (`?campaign=<thread_id>`):** Selecting or launching a campaign updates `window.history.replaceState` with `?campaign=<id>`, and loading the page with `?campaign=<id>` restores that exact campaign workspace immediately.

---

### 5. Keyboard Shortcuts & Accessibility (WCAG 2.1 AA)

#### 5.1 Keyboard Map

| Context | Shortcut | Action |
|---------|----------|--------|
| `ZenLauncher` textarea | `⌘+Enter` / `Ctrl+Enter` | Launch X campaign (`POST /api/campaigns`) |
| `PublishModal`, `ModelSettingsModal`, `XConnectModal`, `Drawers` | `Escape` | Close active dialog/drawer cleanly |
| `CampaignSidebar` list items | `Enter` / `Space` | Select & open campaign (`role="button"`, `tabIndex=0`) |
| All interactive controls | `Tab` / `Shift+Tab` | Visible `2px solid var(--gold-ring)` `:focus-visible` outline |

#### 5.2 Accessibility & Semantics Checklist
- Landmark roles: `<header role="banner">`, `<aside aria-label="Campaigns">`, `<main>`, `<aside aria-label="Quality and publish tools">`.
- Interactive roles: `role="tablist"` / `role="tab"` (`aria-selected`) for Composer/Storyboard switcher; `role="switch"` (`aria-checked`) for feature toggles; `role="dialog"` + `aria-modal="true"` on modals and drawers; `role="alert"` on errors/interruption reasons; `aria-live="polite"` on live console status & toast notifications.
- Color contrast: All primary (`#F6F4EF` on `#08080A` / `#0F0F13` / `#15151B`), secondary (`#A39E93`), and brushed-gold button ink (`#09090B` on `#D4AF37`, >10:1) meet WCAG 2.1 AA (`>= 4.5:1`).
- Status never relies on color alone: every status dot, quality score, safety verdict, and character ring pairs color with explicit text, numeric value, or icon.

---

### 6. Automated UI Verification Matrix (`tests/ui/`)

The Hybrid X Studio is verified end-to-end with **Playwright** (**20 passing browser E2E tests**) against a real FastAPI server running the prebuilt `src/pred17ator/web/static/` bundle:
- `tests/ui/test_studio_e2e.py` (2 tests) — full campaign creation, WebSocket progress, 3-angle `AnglePicker`, inline editing + auto-save, Storyboard, drawers, and Obsidian & Brushed Gold dark-only theme enforcement (`AT-111`).
- `tests/ui/test_studio_human_e2e.py` (18 human-mimicking tests) — Dark-Only Noir & Gold verification (no light toggle), `ModelSettingsModal` OpenRouter ↔ Gemini switching & catalog fetch dedup, `ZenLauncher`, `AnglePicker`, `XThreadComposer` `CharRing` & auto-save, AI Polish, `StoryboardCanvas` Nano Banana 3 & Google Omni 1.2 Flash HTTP 206 video streaming, Dry-Run & `PublishModal` Cancel-focus safety, Sidebar switching & two-step delete, Budget cap & missing-key guards, 390px mobile responsiveness, **`test_13`** (live `thinking_delta`, `tool_call`/`tool_result`, ticking timer, `x-search-degraded-pill`, persisted drawer `activity_log`, and `<= 1` GET proving zero WS polling storm), **`test_14`** (SQLite restart recovery → Sidebar `"Interrupted · resumable"` → `ResumeBanner` → live `writer` streaming to `awaiting_review` without re-running `scout`/`researcher`), **`test_15`** (`Grok 4.7 Live X` top-bar badge, `ZenLauncher` `Media Parameters` image & video controls persisted into campaign config, and `StoryboardCanvas` spec chips + per-asset `Parameters` drawer regeneration), **`test_16`** (globally capped `$5.26 / $5.00` campaign → auto-opened `Global Cap ($)` input → 200 OK checkpoint resume + inline Budget Drawer `PATCH /api/budget/cap` persistence across reload), **`test_17`** (`Human Review & Approval` card on `awaiting_review` → explicit `Approve Draft` → Dry-Run receipt, plus `capped` draft with `safety: null` → disabled Publish + `publish-gate-hint` + Storyboard gating → `Run Safety & Approve Draft` → on-demand safety pass & `human-approved-badge` → enabled Publish → `200 OK` receipt), and **`test_18`** (`XConnectModal` OAuth 2.0/1.0a tabs, live `POST /api/x/verify` & `/api/x/disconnect`, `?x_connected=1` toast + URL cleanup, `$0` `Open in X` / `Copy Thread` / Storyboard `Download`, `PublishModal` amber warning, and clickable multi-tweet receipt links `Open Tweet #1`, `#2`, `#3`).

<!-- End of Document #5 — Hybrid X Studio UI/UX Design Specification v2.4 -->

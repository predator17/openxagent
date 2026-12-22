<!-- Doc version: 2.0 · Last updated: 2026-12-22 · Status: Production-synced (Round 2 · Hybrid X Studio · Dual Provider · React 19 SPA) · Owner: Principal Product Designer & Frontend Architect · Source of truth: docs/product_requirements_document.md v2.0 + frontend/studio/ + src/pred17ator/web/ -->
<!-- v2.0 changelog: Complete ground-up rewrite replacing the obsolete legacy mockup specification with the production Hybrid X Studio SPA (FastAPI :8000 + WebSocket + React 19 / TypeScript / Vite / Tailwind CSS v4). Documents Dark + Light themes, lucide-react iconography, TopBar provider/model/thinking pill & ModelSettingsModal (OpenRouter vs Direct Google Gemini API, searchable dynamic model pickers with refresh, Thinking Level defaulting to Maximum with live effective effort display), ZenLauncher, 3-Angle AnglePicker, XThreadComposer (250-amber/280-red CharRing, 650ms auto-save), StoryboardCanvas (Nano Banana 3 images & Google Omni 1.2 Flash native-audio video with resolution/duration/cost preview), CompanionRail (Quality Score >= 85 green gate, Safety gate, AI Polish pills), Pipeline Inspector (Steps + v1 <-> v2 word diff) & Cost Ledger drawers, PublishModal (Cancel initial focus, Dry-Run default), CampaignSidebar (?campaign=<id> URL sync), keyboard shortcuts, WCAG 2.1 AA / ARIA specs, and clean ASCII/Mermaid wireframes. -->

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
| **Styling System** | Tailwind CSS `v4.1` (`@tailwindcss/vite`) + CSS custom properties (Dark + Light theme) | `frontend/studio/src/index.css` |
| **Iconography** | `lucide-react` (`^0.511.0`) — crisp 14–16px stroke icons | Imported per component (no static SVG icon folders) |
| **Static Bundle Serving** | Prebuilt `index.html` + hashed JS/CSS served directly by `pred17ator serve` | `src/pred17ator/web/static/` |
| **Real-Time Transport** | WebSocket `/api/campaigns/{thread_id}/stream` + 2.5s–4s graceful polling fallback | `frontend/studio/src/api.ts` |
| **Client Persistence** | `localStorage` (`pred17ator-theme`, model/provider prefs) + URL query sync (`?campaign=<thread_id>`) | `frontend/studio/src/App.tsx` |

#### 1.2 Workspace State Machine & Navigation Flow

```mermaid
flowchart LR
    EMPTY["ZenLauncher<br/>(No active campaign)"] -->|"POST /api/campaigns<br/>(⌘↵ or Create)"| RUN["Running Pipeline<br/>(Live WS Progress)"]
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

#### 2.1 Dual Theme Palette (Dark Default + Light Mode)

Theme preference persists in `localStorage["pred17ator-theme"]` (`"dark"` default, toggles `.dark` class on `<html>`). Exact CSS variables from `frontend/studio/src/index.css`:

| Semantic Token | Dark Mode (Default) | Light Mode | Role |
|----------------|---------------------|------------|------|
| `--surface-canvas` | `#09090b` | `#f8fafc` | Application canvas background |
| `--surface-panel` | `#111114` | `#ffffff` | TopBar, Sidebar, CompanionRail, Modals, Drawers |
| `--surface-card` | `#18181b` | `#f4f4f5` | Tweet cards, pill containers, secondary controls |
| `--surface-hover` | `#222227` | `#e4e4e7` | Interactive hover surface |
| `--border-subtle` | `rgba(255, 255, 255, 0.08)` | `rgba(9, 9, 11, 0.09)` | Quiet hairline dividers |
| `--border-strong` | `rgba(255, 255, 255, 0.14)` | `rgba(9, 9, 11, 0.16)` | Focused inputs, modal/drawer edges |
| `--text-primary` | `#fafafa` | `#09090b` | Headlines, tweet copy, primary labels |
| `--text-secondary` | `#a1a1aa` | `#52525b` | Supporting descriptions, inactive tabs |
| `--text-muted` | `#71717a` | `#71717a` | Timestamps, character counters, hints |
| `--x-blue` / hover | `#1d9bf0` / `#1a8cd8` | `#1d9bf0` / `#1a8cd8` | Single primary accent (Create, Publish, active indicators) |

**Semantic Status Accents:**
- **Emerald (`#10B981`):** Quality Score `>= 85`, Safety Passed, Published/Dry-Run OK, Native Audio badge.
- **Amber (`#F59E0B`):** Character warning (`250..280`), Quality Score `70–84`, Budget `>= 80%` (`$4.00+`), Awaiting Topic / Review.
- **Rose (`#F43F5E`):** Character overflow (`> 280`), Quality Score `< 70`, Safety Blocked, Budget Capped (`$5.00`), Failed run.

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
| [=] [X] pred17ator     [ Composer | Storyboard ] [Pick Angle]     [OR · Neon · Max] [Pipe] [$0.42/$5.00] [☀] |
+-----------------------+-------------------------------------------------------+-------------------+
| CampaignSidebar       | Main Stage (flex-1)                                   | CompanionRail     |
| (240px collapsible)   |                                                       | (320px in Mode A) |
|                       |  Mode 0: ZenLauncher (680px centered hero card)       |                   |
| [+ New X Post]        |  Mode 1: AnglePicker (1040px, 3-col cards + custom)   | [ (88) Quality ]  |
|                       |  Mode A: XThreadComposer (connected tweet cards)      | [ Safety: Pass ]  |
| RECENT POSTS          |  Mode B: StoryboardCanvas (55% Media | 45% Thread)    |                   |
|  ● AI Agents Fail...  |                                                       | [ AI Polish ]     |
|    5 tweets · 2m      |                                                       |  [Sharpen hook]   |
|  ● Solo Creator...    |                                                       |  [Make punchier]  |
|    1 post · 1h        |                                                       |  [Lead w/ data]   |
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
  1. **Model & Provider Status Pill:** Opens `ModelSettingsModal`. Displays active provider (`OpenRouter` or `Gemini`), credential status dot, shortened reasoning model name (e.g., `Gemini 4 Neon`), and compact thinking level badge (`Max`).
  2. **Pipeline Status Pill (`data-testid="pipeline-pill"`):** Live pulsing blue dot + humanized active node while running (`Scanning X trends`, `Drafting X thread`, etc.), amber on `awaiting_topic` / `awaiting_review`, emerald on `published`, rose on `failed` / `capped`. Opens the Pipeline Inspector slide-over drawer.
  3. **Budget Ledger Pill (`data-testid="budget-pill"`):** Displays `{globalSpendUsd} / $5.00` in tabular numerals; switches border/text to amber at `>= 80%` (`$4.00`) and rose at `100%` (`$5.00`). Opens the Cost Ledger drawer.
  4. **Theme Toggle (`data-testid="theme-toggle"`):** Sun/Moon `lucide-react` icon toggling Dark/Light mode.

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
- **Reset to Defaults:** Restores canonical Round 2 defaults (`Maximum` thinking, Gemini 4 Neon, Nano Banana 3, Google Omni 1.2 Flash).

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
  - Per-run budget cap input (`Cap $`, clamped `0.10..5.00`, defaulting to remaining global budget).
- **Credential Notice:** Non-blocking amber callout if the selected provider's API key is unconfigured in `.env`.
- **3 Clickable Starter Prompt Cards:** Populate the textarea with ready-to-run X campaign ideas.

#### 4.4 `AnglePicker` (`frontend/studio/src/components/AnglePicker.tsx`)
Displayed automatically when `campaign.status === "awaiting_topic"` (or toggled via TopBar `Pick Angle`):
- **Trending on X Strip:** Quiet chips showing `ScoutSignal` keywords and virality percentages.
- **3 Horizontal Angle Cards (`data-testid="angle-cards-grid"`, `angle-card-0..2`):**
  - `#1 Recommended` highlighted with X-blue border; `#2` and `#3` subtle cards.
  - Each card shows title, editorial angle summary, rationale, Virality `%` & Mood Alignment `%` bars, clickable source citations (`ExternalLink`), and `Choose Angle ->` button (`POST /api/campaigns/{id}/select-topic`).
- **Custom Angle Override:** Collapsible inline form allowing the creator to enter a `custom_title` and `custom_angle` directly instead of picking a generated option.

#### 4.5 `XThreadComposer` (`frontend/studio/src/components/XThreadComposer.tsx` — Hybrid Mode A Center)
Authentic X-native vertical thread composer with vertical connector lines between chained tweets:
- **Header:** Active topic title, tweet count, and live save indicator (`Saved` / `Saving…` / `Unsaved changes`, debounced 650 ms → `PATCH /api/campaigns/{id}/thread`).
- **Connected Tweet Cards:**
  - Auto-expanding `AutoTextarea` (`15.5px`) styled like an X timeline post.
  - Circular **`CharRing`** (`20×20px` SVG progress ring): X-blue (`#1D9BF0`) for `0..249`, **Amber (`#F59E0B`) + remaining counter at `250..280`**, **Rose (`#F43F5E`) + negative overflow counter at `> 280`**.
  - Per-tweet toolbar: Move Up (`ArrowUp`), Move Down (`ArrowDown`), Target AI Polish (`Sparkles` — pins `polishTargetIndex` in `CompanionRail`), Delete Tweet (`Trash2`, disabled on single-tweet drafts).
  - **Attached Inline Media Previews:** Displays attached Nano Banana 3 images (`<img>`) and Google Omni 1.2 Flash video (`<video controls playsInline>`) inside the tweet card with one-click `Expand in Storyboard` (`Maximize2`) and inline `Regenerate` (`RefreshCw`).
  - `+ Add tweet to thread` button appends a blank tweet card at the bottom.

#### 4.6 `StoryboardCanvas` (`frontend/studio/src/components/StoryboardCanvas.tsx` — Hybrid Mode B)
Runway-inspired **55% Visual Stage / 45% Compact Thread** split view (`data-testid="storyboard-canvas"`):
- **Left 55% — Hero Media Stage & Creative Controls:**
  - Deep obsidian `#050507` preview stage rendering the active Nano Banana 3 image or Google Omni 1.2 Flash `<video controls playsInline>` (streamed with HTTP `Range` seeking via `/api/media/...`).
  - Asset filmstrip strip + `+ New Image` (Nano Banana 3) / `+ New Video` (Google Omni 1.2 Flash) creation buttons.
  - **Creative Parameters Panel:**
    - Editable prompt textarea.
    - Aspect Ratio selector: `16:9`, `1:1`, `9:16` (video supports `16:9` & `9:16`).
    - Style Preset pills: `Editorial`, `Minimal 3D`, `Data Graphic`, `Cinematic`.
    - **Google Omni 1.2 Flash Video Controls (when `kind === "video"`):**
      - Resolution selector: `360p` (`$0.023/s`), `720p` (`$0.070/s`, default), `1080p` (`$0.104/s`), with `4K` (`$0.209/s`) API support.
      - Duration selector: `3s`, `4s` (default), `6s`, `8s` (backend supports `3..15s`).
      - Emerald **`Native Audio Included`** badge + real-time estimated USD cost (`estimateOmniVideoUsd(durationS, resolution)`, e.g. `~$0.28`).
    - Attach-to-Tweet dropdown (`Tweet #1 .. #N`), updating `attached_tweet_index` immediately via `PATCH /thread`.
    - `Regenerate` / `Generate` primary CTA calling `POST /api/campaigns/{id}/media/regenerate`.
- **Right 45% — Compact Inline Thread & Publish Bar:** Keeps tweets editable alongside visuals with `CharRing` and shares the same Dry-Run toggle + Publish button.

#### 4.7 `CompanionRail` (`frontend/studio/src/components/CompanionRail.tsx` — 320px Right Rail in Mode A)
1. **Quality Score Card:** Circular `56×56px` SVG score ring (`data-testid="quality-score-value"`): Emerald `>= 85`, Amber `70–84`, Rose `< 70`, delta badge (`+8`), expandable 7-dimension rubric breakdown with per-dimension bars, and Safety status pill (`Safety Passed` / `Safety Blocked` with expandable flags).
2. **AI Polish Studio:**
   - Scope pill showing `Whole thread` or `Tweet #N` (with `×` clear button when targeted from `XThreadComposer`).
   - Four one-click preset pills: **`Sharpen hook`**, **`Make punchier`**, **`Lead with data`**, **`Trim fluff`**.
   - Custom instruction input calling `POST /api/campaigns/{id}/polish` using active provider/model/thinking preferences.
3. **Sticky Publish Footer:**
   - **Dry-Run Switch** (ON by default — prevents accidental live X posts).
   - Single primary CTA: `Verify Dry-Run` (executes immediately when Dry-Run is ON) or `Post to X` (opens `PublishModal` when Dry-Run is OFF). Disabled whenever any tweet exceeds `280` chars, Safety status is `block`, or the pipeline is running.
   - Displays clickable `PublishReceipt` banner (`dry_run_ok` verification badge or live X tweet URLs).

#### 4.8 Slide-Over Drawers (`frontend/studio/src/components/Drawers.tsx` — 460px Max Width)
1. **Pipeline Inspector Drawer (`data-testid="pipeline-drawer"`):**
   - **Steps Tab:** Real-time 10-step execution timeline (`X Trend Scan` → `3 Angle Proposals` → `Fact & Context Research` → `X Thread Draft` → `Visuals & Video` → `Editorial Refinement` → `Quality Scoring` → `Safety Verification` → `Creator Review` → `Post to X`) displaying active provider/model/thinking metadata, completion ticks, and live event timestamps.
   - **Version Diff Tab (`v1 ↔ v2`):** Side-by-side version dropdowns comparing any two `draft_history` snapshots (`pipeline`, `polish`, `user_edit`, `revise`) with inline green/rose word-level diff highlighting (`computeWordDiff`).
2. **Cost Ledger Drawer (`data-testid="budget-drawer"`):**
   - Global spend progress bar (`global_spend_usd / $5.00`) across both OpenRouter and Direct Gemini calls.
   - Modality breakdown bar (`Text`, `Image`, `Video`) and per-model summary.
   - Chronological call ledger table (`agent`, `model`, `modality`, tokens, `latency_ms`, micro-USD cost, timestamp) backed by `GET /api/budget`.

#### 4.9 `PublishModal` (`frontend/studio/src/components/PublishModal.tsx`)
Deliberate confirmation gate shown **only** when Dry-Run is OFF and the creator clicks `Post to X`:
- Displays thread count (`Post N-tweet thread live to X?`), attached media count, and Tweet #1 preview.
- **Safety Focus Rule:** On open, focus is placed explicitly on the **`Cancel`** button — never on `Confirm & Post to X` — eliminating accidental Enter-key live posting. `Escape` or backdrop click cancels cleanly unless a publish request is already in flight.

#### 4.10 `CampaignSidebar` (`frontend/studio/src/components/Sidebar.tsx` — 240px Collapsible)
- `+ New X Post` (`data-testid="new-x-post-btn"`) resets workspace to `ZenLauncher` and clears `?campaign=` from the URL.
- Chronological campaign list with color-coded status dots (pulsing blue `running`, amber `awaiting_topic`/`awaiting_review`, emerald `approved`/`published`, rose `failed`/`capped`), compact metadata (`5 tweets · 2 visuals · 3m ago`), and **two-step inline delete confirmation** (first click arms delete, second click executes `DELETE /api/campaigns/{id}`).
- **URL Synchronization (`?campaign=<thread_id>`):** Selecting or launching a campaign updates `window.history.replaceState` with `?campaign=<id>`, and loading the page with `?campaign=<id>` restores that exact campaign workspace immediately.

---

### 5. Keyboard Shortcuts & Accessibility (WCAG 2.1 AA)

#### 5.1 Keyboard Map

| Context | Shortcut | Action |
|---------|----------|--------|
| `ZenLauncher` textarea | `⌘+Enter` / `Ctrl+Enter` | Launch X campaign (`POST /api/campaigns`) |
| `PublishModal`, `ModelSettingsModal`, `Drawers` | `Escape` | Close active dialog/drawer cleanly |
| `CampaignSidebar` list items | `Enter` / `Space` | Select & open campaign (`role="button"`, `tabIndex=0`) |
| All interactive controls | `Tab` / `Shift+Tab` | Visible `2px solid var(--x-blue)` `:focus-visible` outline |

#### 5.2 Accessibility & Semantics Checklist
- Landmark roles: `<header role="banner">`, `<aside aria-label="Campaigns">`, `<main>`, `<aside aria-label="Quality and publish tools">`.
- Interactive roles: `role="tablist"` / `role="tab"` (`aria-selected`) for Composer/Storyboard switcher; `role="switch"` (`aria-checked`) for feature toggles; `role="dialog"` + `aria-modal="true"` on modals and drawers; `role="alert"` on errors; `aria-live="polite"` on toast notifications.
- Color contrast: All primary and secondary text tokens meet WCAG AA (`>= 4.5:1`) in both Dark (`#fafafa` on `#09090b` / `#111114`) and Light (`#09090b` on `#ffffff` / `#f8fafc`) themes.
- Status never relies on color alone: every status dot, quality score, safety verdict, and character ring pairs color with explicit text, numeric value, or icon.

---

### 6. Automated UI Verification Matrix (`tests/ui/`)

The Hybrid X Studio is verified end-to-end with **Playwright** against a real FastAPI server running the prebuilt `src/pred17ator/web/static/` bundle:
- `tests/ui/test_studio_e2e.py` — full campaign creation, WebSocket progress, 3-angle `AnglePicker`, inline editing + auto-save + `?campaign=<id>` reload persistence, `CharRing` 250/280 threshold states, AI Polish, Storyboard Nano Banana 3 / Google Omni 1.2 Flash controls, `ModelSettingsModal` OpenRouter ↔ Gemini switching & Thinking Level selection, Pipeline Inspector `v1 ↔ v2` diff, Budget Ledger drawer, Dry-Run & `PublishModal` Cancel-focus check, and Dark/Light theme persistence (`AT-111`).

<!-- End of Document #5 — Hybrid X Studio UI/UX Design Specification v2.0 -->

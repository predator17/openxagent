<!-- Doc version: 1.1 · Last updated: 2026-05-05 · Status: Implementation-ready (Phase 1) · Owner: Senior UX Designer · Source of truth: PRD v1.4 + HLD v1.1 + Pipeline Spec v1.1 + Detailed Feature Spec v1.1 -->
<!-- v1.1 changelog: §4.3 agent-icon set extended to cover all eleven specialised agents (added Supervisor, Topic Selector, Researcher) plus Memory/Guardrails as back-of-house icons; missing-asset CI gate referenced. -->
# UI/UX Design Specifications & Mockup Deck — pred17ator

> **Scope.** Document **#5** of the project inventory. Defines the visual language, component library, information architecture, screen-by-screen mockup deck, interaction patterns, accessibility rules, and Streamlit-specific implementation guidance for **pred17ator**'s Phase 1 MVP UI and its Phase 2/3 evolutions.
>
> **Fidelity rule.** Every screen, control, and copy element traces to a Feature (`F-NN`), Business Rule (`BR-NN`), Acceptance Test (`AT-NNN`), Pipeline stage, or PRD anchor. On conflict: **PRD > HLD > Pipeline Spec > Feature Spec > this document**.
>
> **Visual direction.** **Dark-mode cyber-noir** SaaS aesthetic — navy base, cyan/purple neon accents, cinematic depth — established by the six PRD mockups (`docs/images/qonXv.jpg`, `qXtiQ.jpg`, `NA80A.jpg`, `NROnG.jpg`, `SY7ix.jpg`, `0RYwq.jpg`).
>
> **Audience.** UX engineers, Streamlit/React implementers, prompt engineers writing user-facing copy, QA, accessibility reviewers, and future AI coding agents wiring frontend to `GraphState`.

---

### 1. Document Map & Reading Order

| § | Section | Question Answered |
|---|---------|-------------------|
| 2  | Design Principles & UX North-Star | "What experience are we crafting?" |
| 3  | Persona, Jobs-To-Be-Done, Mental Model | "Who is the user and how do they think?" |
| 4  | Visual Language — Cyber-Noir System | "What does it look like?" |
| 5  | Design Tokens (color, type, spacing, motion, elevation) | "What are the exact values?" |
| 6  | Component Library (atoms → molecules → organisms) | "What building blocks exist?" |
| 7  | Information Architecture & Navigation Map | "How are screens organized?" |
| 8  | Primary User Flows (5 flows) | "How does the user move through tasks?" |
| 9  | Screen-by-Screen Mockup Deck (S-01 … S-14) | "What does each screen contain?" |
| 10 | Interaction Patterns & Micro-Interactions | "How do controls behave?" |
| 11 | State Visualization (GraphState → UI) | "How is backend state rendered?" |
| 12 | Real-Time Streaming & Progress Affordances | "How do we show long-running work?" |
| 13 | Human Checkpoint Review Experience | "How does approval feel?" |
| 14 | Notifications, Escalation & Out-of-Band Channels | "How do we reach the user when away?" |
| 15 | Error, Empty, Loading, Offline States | "What happens when things go sideways?" |
| 16 | Accessibility (WCAG 2.2 AA) & Internationalization | "Is it usable for everyone?" |
| 17 | Responsive & Multi-Device Behavior | "How does it adapt?" |
| 18 | Streamlit Implementation Guidance (2026) | "How do we build it?" |
| 19 | Telemetry, UX Analytics & Feedback Capture | "How do we learn?" |
| 20 | Phase 1 / 2 / 3 UI Evolution | "What ships when?" |
| 21 | Open UX Questions | "What is deferred?" |
| 22 | Traceability Matrix (Screen ↔ Feature ↔ AT ↔ Mockup) | "Where is each requirement reflected?" |
| A  | Appendix A — Mockup Reference Sheet | — |
| B  | Appendix B — Copy Deck (microcopy & tone-of-voice) | — |
| C  | Appendix C — Component Props Cheat-Sheet | — |

---

### 2. Design Principles & UX North-Star

#### 2.1 North-Star statement
> *"From a single sentence to a publish-ready, brand-consistent multi-platform piece — with the human always in the driver's seat."*

#### 2.2 Five guiding principles

| # | Principle | What it means in pixels | Anti-pattern (avoid) |
|---|-----------|-------------------------|-----------------------|
| P-01 | **Glass-cockpit, not autopilot** | Every agent decision visible; one-click intervention always available. | Hidden background work without trace. |
| P-02 | **Cinematic calm** | Dark canvas, restrained neon, generous whitespace, slow easing curves. | Loud gradients, flashing toasts, dense dashboards. |
| P-03 | **Conversation is primary** | Chat lane is always the first column; structured panels are companions. | Form-first UIs that hide the dialog. |
| P-04 | **Trust through traceability** | Every score, citation, cost, and version is hover-explainable. | Magic numbers without provenance. |
| P-05 | **Human gate is sacred** | Approval requires deliberate action; no defaults that auto-publish. | Pre-checked "publish" boxes, dismiss-by-timer. |

#### 2.3 UX quality attributes (measurable)
- **Time-to-first-proposal**: ≤ 60 s wall-clock from "next topic" submission to 3 ranked proposals on screen (US-01 / AT-001).
- **Approval friction**: ≤ 2 clicks from notification → approve, ≤ 4 clicks from notification → revise-with-reason.
- **Comprehension**: ≥ 90 % of new users (n ≥ 10 in usability test) correctly identify Critic score, cost, and cycle counter on first view of S-04.
- **Accessibility**: WCAG 2.2 AA on every Phase-1 screen; zero critical axe-core violations in CI.
- **Perceived latency**: skeleton + streaming tokens visible within 400 ms of any agent invocation (P-02 + §12).

---

### 3. Persona, Jobs-To-Be-Done & Mental Model

#### 3.1 Primary persona — "Mei, the Solo Polymath Creator"
| Attribute | Value |
|-----------|-------|
| Role | Independent creator publishing weekly to Medium + WeChat + X |
| Tech fluency | High; comfortable with Markdown, basic YAML, Telegram |
| Devices | 14" laptop (primary), iPhone (review-on-the-go), iPad occasionally |
| Pain points | Context-switching between 3 platforms; visual inconsistency; brittle hand-offs between tools |
| Success | "I shipped a piece in under an hour and it sounds like *me*." |

#### 3.2 Jobs-To-Be-Done (JTBD)

| JTBD | Trigger | Desired outcome | Mapped Feature |
|------|---------|-----------------|----------------|
| **J-1** Find a topic worth writing today | Morning routine / news spike | 3 ranked, citation-backed proposals | F-01 |
| **J-2** Get a first draft in my voice | Topic chosen | Draft + per-platform adaptations + visuals | F-02, F-03 |
| **J-3** Refine one section without redoing the whole piece | Reads draft, feels section 2 is flat | Partial regen with full diff | F-05 |
| **J-4** Approve or block before anything goes live | Critic + Safety pass | Single-screen review + approve / revise / reject | F-08 |
| **J-5** Learn what worked after publish | 24 h post-publish | Engagement vs. baseline + actionable insights | F-06 (Analyst) |

#### 3.3 Mental model
The user thinks of pred17ator as **"a writers' room of specialists I chair"**. The UI must therefore expose:
- a **chair's seat** (chat lane + supervisor status),
- a **table of specialists** (per-agent panels with status lights),
- a **whiteboard of artefacts** (draft, images, scores),
- and an **always-visible exit door** (Pause / Cancel / Rollback).

---

### 4. Visual Language — Cyber-Noir System

#### 4.1 Mood and metaphor
Inspired by the PRD mockup deck (`docs/images/*.jpg`): **midnight control-room**. The interface should feel like piloting a quiet, precise instrument at night — confident, never frantic.

#### 4.2 Tone of voice
- **Concise**: imperative verbs, ≤ 12 words per primary CTA.
- **Transparent**: surface the *why* ("Critic ↑ 6 % — continuing cycle 2/3").
- **Respectful**: no exclamation marks; no celebratory animation on approve (it's a deliberate act, not a game).

#### 4.3 Iconography
- Line icons, 1.5 px stroke, 24 px grid, rounded joins.
- Agent icons: a unique monogram per agent. **Front-of-house** (always rendered in the agent strip): Supervisor = compass-rose, Scout = radar, Topic Selector = signpost, Researcher = magnifier, Writer = quill, Visual = aperture, Editor = blue-pencil, Critic = scales, Safety = shield, Publisher = paper-plane, Analyst = sparkline. **Back-of-house** (rendered only on demand, inside `AgentDrawer` → §6.3): Memory = stack, Guardrails = lock. Every icon ships in `frontend/icons/agents/` at 24 px and 16 px sizes; missing assets MUST fail the `assets-coverage` CI gate (Doc #9 §12).
- Status glyphs: ● idle / ◐ working / ✓ done / ⚠ flagged / ✕ blocked.

#### 4.4 Imagery rules (per US-03 / F-03)
- Hero areas may render generated visuals only after **CLIP cosine ≥ 0.85** (BR-09).
- Pre-approval, generated images carry a subtle **`UNREVIEWED`** corner watermark (10 % opacity, removed on approval; BR-12).

---

### 5. Design Tokens

> Design tokens are implemented as Python constants in
> `src/pred17ator/ui/theme.py` (`DesignTokens` frozen Pydantic v2 model)
> and are exported to Streamlit via `.streamlit/config.toml` +
> `inject_theme_css()`. The `frontend/design-tokens/tokens.json`
> (Style-Dictionary format) is **deferred to Phase 2** (KD-2 in
> `implementation_summary.md` TASK-026).

#### 5.1 Color — Core palette (dark mode first; light mode is Phase 3)

| Token | Hex | Usage |
|-------|-----|-------|
| `color.bg.canvas` | `#0A0F1F` | App background |
| `color.bg.surface-1` | `#0F1730` | Cards, panels |
| `color.bg.surface-2` | `#152043` | Elevated panels, modals |
| `color.bg.surface-3` | `#1C2A57` | Hover / active row |
| `color.border.subtle` | `#1F2C58` | 1 px panel borders |
| `color.border.strong` | `#2E4490` | Focus ring base |
| `color.text.primary` | `#E6ECFF` | Body text |
| `color.text.secondary` | `#9AA8D4` | Meta, captions |
| `color.text.muted` | `#6675A8` | Placeholders, disabled |
| `color.accent.cyan` | `#3CE0FF` | Primary CTA, agent active |
| `color.accent.cyan-2` | `#7AF0FF` | Hover state of cyan |
| `color.accent.violet` | `#A56BFF` | Secondary CTA, AI-generated badge |
| `color.accent.magenta` | `#FF5BD4` | Highlight (rare; used for "new") |
| `color.semantic.success` | `#34D399` | Pass, approve |
| `color.semantic.warning` | `#F5B547` | Cycle warning, cost ≥ 80 % |
| `color.semantic.danger` | `#FF5C7A` | Safety block, rollback |
| `color.semantic.info` | `#5BA8FF` | Notifications, info |

Contrast: every text-on-surface pair ≥ 4.5:1 (WCAG AA); accent-on-canvas ≥ 3:1 for non-text UI per WCAG 2.2 1.4.11.

#### 5.2 Typography
- **Display / UI**: `Inter Variable` (fallback: system-ui).
- **Mono / code**: `JetBrains Mono`.
- **CJK**: `Noto Sans SC` (WeChat preview), `Noto Sans TC` fallback.

| Token | Size / Line / Weight | Usage |
|-------|----------------------|-------|
| `text.display` | 32 / 40 / 600 | Screen H1 |
| `text.h1` | 24 / 32 / 600 | Card title |
| `text.h2` | 20 / 28 / 600 | Section title |
| `text.body` | 15 / 24 / 400 | Default |
| `text.body-strong` | 15 / 24 / 600 | Emphasis |
| `text.meta` | 13 / 20 / 400 | Captions, scores |
| `text.mono` | 13 / 20 / 400 | IDs, JSON |

#### 5.3 Spacing scale (4 px base)
`4, 8, 12, 16, 20, 24, 32, 40, 56, 80` (tokens `space.1 … space.10`).

#### 5.4 Radius
`radius.sm = 6`, `radius.md = 10`, `radius.lg = 16`, `radius.pill = 999`.

#### 5.5 Elevation
- `elev.0` — flush.
- `elev.1` — `0 1 2 0 rgba(0,0,0,.45)` — cards.
- `elev.2` — `0 8 24 -4 rgba(0,0,0,.55)` — modals.
- `elev.glow.cyan` — `0 0 0 1 #3CE0FF inset, 0 0 24 0 rgba(60,224,255,.25)` — active agent ring.

#### 5.6 Motion
- Durations: `motion.fast = 120 ms`, `motion.base = 200 ms`, `motion.slow = 360 ms`, `motion.cinematic = 600 ms`.
- Easing: `ease.standard = cubic-bezier(.2,.8,.2,1)`, `ease.entrance = cubic-bezier(.16,1,.3,1)`.
- **Reduced-motion**: respect `prefers-reduced-motion`; replace transitions with cross-fades only.

#### 5.7 Z-index
`z.base=0, z.sticky=10, z.popover=30, z.modal=50, z.toast=70, z.command=90`.

---

### 6. Component Library

> Atomic-design taxonomy. Every component lists props, states, accessibility role, and the Streamlit primitive used to realise it in Phase 1. The full prop cheat-sheet is in **Appendix C**.

#### 6.1 Atoms

| Component | States | Streamlit primitive | A11y role |
|-----------|--------|---------------------|-----------|
| `Button` (primary / secondary / ghost / danger) | default · hover · active · focus · loading · disabled | `st.button` + custom CSS | `button` |
| `IconButton` | as above | `st.button` w/ icon-only label | `button` + `aria-label` |
| `Tag` (cyan / violet / success / warning / danger / neutral) | default · selected · removable | custom HTML | `listitem` |
| `Score chip` | low (<70 red) · mid (70–84 amber) · high (≥85 green) | custom HTML | `meter` |
| `Cost chip` | under-budget · 80%-warn · over | custom HTML | `text` + tooltip |
| `Progress dot` (agent status) | idle · working · done · flagged · blocked | custom CSS | `status` (live region) |
| `Avatar / Agent monogram` | idle · active (cyan glow) | custom HTML | `img` w/ alt |
| `Input` (text / textarea) | rest · focus · error · disabled | `st.text_input` / `st.text_area` | `textbox` |
| `Toggle` | off · on · loading | `st.toggle` | `switch` |
| `Tooltip` | — | custom (HTML title + popover) | `tooltip` |
| `Skeleton` (line · block · image) | — | custom CSS shimmer | `progressbar` (indeterminate) |
| `Divider` (subtle / strong) | — | `st.markdown('---')` styled | `separator` |

#### 6.2 Molecules

| Component | Composition | Notes |
|-----------|-------------|-------|
| `AgentCard` | Avatar + name + status dot + last-action timestamp + score chip | Click → opens AgentDrawer (S-04). |
| `CycleMeter` | Label "Editor↔Critic 2/3" + filled segments + ΔCritic delta | Color shifts amber on iteration ≥ guard-1, red on guard. |
| `CitationPill` | Source domain favicon + title + ↗ external link | Hover → tooltip with snippet. |
| `DiffBlock` | Side-by-side or inline; before / after; word-level highlight | Used after partial regen (F-05). |
| `ImageTile` | Thumbnail + CLIP score chip + watermark + actions (regen / approve / reject) | Locked aspect ratio per platform (Medium 16:9, X 1:1, WeChat 2.35:1). |
| `PlatformPreviewTab` | Tab strip (Medium / WeChat / X) + per-tab skin | WeChat tab uses CJK font stack. |
| `CostMeter` | Horizontal bar 0 → $20 cap; sub-segments (text / image / video) | Tooltip lists per-call cost (LiteLLM). |
| `SafetyBanner` | Icon + severity + flags list + "View details" | Red surface when `recommended_action == "block"`. |
| `Toast` | Icon + title + body + action; auto-dismiss 6 s except danger (sticky) | `aria-live="polite"` (info), `assertive` (danger). |
| `CommandPalette item` | Icon + label + shortcut hint | Used in ⌘K palette. |

#### 6.3 Organisms

| Component | Used on | Description |
|-----------|---------|-------------|
| `ChatLane` | All run screens | Streaming message list + composer + slash-command suggester. |
| `AgentSidebar` | S-04, S-05 | Vertical list of `AgentCard`s; current node highlighted with `elev.glow.cyan`. |
| `ArtefactDeck` | S-04 | Tabbed deck: Draft · Visuals · Critique · Safety · Cost · Trace. |
| `ReviewPanel` | S-06 | Three-column: original · proposed · verdict; sticky approve/revise/reject footer. |
| `RunHeader` | All run screens | Thread ID, phase, cycle counters, cost, ETA, Pause / Cancel. |
| `TopicProposalGrid` | S-03 | 3 cards with virality / mood / projected engagement; "Choose" CTA. |
| `AnalyticsBoard` | S-09 | KPI tiles + per-platform sparkline + "vs. baseline" delta. |
| `SettingsTabs` | S-10 | Tabs: Profile · Style · Models · Budget · Notifications · Memory · Safety · About. |
| `OnboardingStepper` | S-01 | 5 numbered steps with progress; can skip optional. |

#### 6.4 Component-state matrix (canonical)

Every interactive component MUST implement the full state set: `default`, `hover`, `focus-visible`, `active`, `disabled`, `loading`, `error`. Focus ring: 2 px `color.border.strong` outline + 2 px offset (never `outline:none`).

---

### 7. Information Architecture & Navigation Map

#### 7.1 Top-level nav (left rail, collapsible to icons at < 1280 px)

```mermaid
graph LR
    Home[Home / Inbox] --> NewRun[New Run]
    Home --> ActiveRuns[Active Runs]
    Home --> Reviews[Pending Reviews]
    Home --> Library[Library]
    Library --> Drafts
    Library --> Published
    Library --> Assets[Visual Assets]
    Library --> StyleGuide[Style Guide]
    Home --> Analytics
    Home --> Trends[Trend Radar]
    Home --> Settings
    Home --> Trace[Trace & Logs]
```

#### 7.2 Screen inventory (Phase 1 = ✅ MVP, Phase 2 = ◐, Phase 3 = ○)

| ID | Screen | Phase | Mockup ref |
|----|--------|-------|------------|
| S-01 | Onboarding & Setup Wizard | ✅ | `qonXv.jpg` |
| S-02 | Home / Inbox | ✅ | `NA80A.jpg` |
| S-03 | New-Run / Topic Selection | ✅ | `qXtiQ.jpg` |
| S-04 | Active Run Cockpit | ✅ | `NROnG.jpg` |
| S-05 | Agent Drawer (detail) | ✅ | `NROnG.jpg` |
| S-06 | Human Review Checkpoint | ✅ | `SY7ix.jpg` |
| S-07 | Diff & Partial-Regen | ✅ | `SY7ix.jpg` |
| S-08 | Publish Confirmation & Rollback | ✅ | `0RYwq.jpg` |
| S-09 | Analytics & Performance Report | ○ | `0RYwq.jpg` |
| S-10 | Settings (8 tabs) | ✅ | — |
| S-11 | Trend Radar | ◐ | `qonXv.jpg` |
| S-12 | Trace & Replay Viewer | ✅ | — |
| S-13 | Cost & Budget Dashboard | ✅ | — |
| S-14 | Mobile Review (read-only + approve) | ✅ | — |

#### 7.3 Global affordances (always present)

- **Top bar**: app logo, current `thread_id` (mono), phase pill (Phase 1/2/3), global search (⌘K command palette), cost chip, notifications bell, account menu.
- **Bottom bar (compact)**: build version, model-routing version (`routing-vX.Y.yaml`), prompt-pack version, environment (dev/stage/prod).
- **Command Palette (⌘K / Ctrl K)**: fuzzy search over actions ("Pause run", "Open S-06 for thread T-...", "Switch model: Critic → Claude Opus 4-7").

---

### 8. Primary User Flows

#### 8.1 Flow F-A — Topic to Publish (happy path)

```mermaid
sequenceDiagram
    participant U as User
    participant H as Home (S-02)
    participant N as New Run (S-03)
    participant C as Cockpit (S-04)
    participant R as Review (S-06)
    participant P as Publish (S-08)
    U->>H: Open app
    U->>N: "next topic on AI agents for WeChat"
    N-->>U: 3 ranked proposals (≤ 60 s)
    U->>N: Choose proposal #2
    N->>C: Spawn run, stream agents
    C-->>U: Live progress, cost, cycles
    C->>R: Critic + Safety pass → checkpoint
    R-->>U: Push notification (≤ 30 s)
    U->>R: Approve
    R->>P: Publish to platforms
    P-->>U: Confirmation + rollback window 5 min
```

#### 8.2 Flow F-B — Partial Revision (US-02 / F-05)

User reads draft → clicks "Revise" on section 2 → composer opens with quoted section → user types "make it more personal + add WeChat hook" → Editor invoked with scoped diff → DiffBlock shown → Approve / Iterate.

#### 8.3 Flow F-C — Safety Block

Critic pass → Safety flags `recommended_action == "block"` → run halts → SafetyBanner with flag list → user choices: **Edit & retry** (loops Editor with redaction hints, max 2 cycles per BR-Cycle Safety) or **Abandon**.

#### 8.4 Flow F-D — Mid-flight Pause / Cancel

User clicks `Pause` in RunHeader → Supervisor receives interrupt → graph yields at next node boundary → state checkpointed → run card moves to "Paused"; resume restores from last checkpoint (BR-Idempotency).

#### 8.5 Flow F-E — Post-Publish Insights (Phase 3)

24 h after publish → Analyst job emits report → notification → S-09 → user reads engagement deltas vs. baseline → can star "lessons" which write to `style_keywords` memory.

---

### 9. Screen-by-Screen Mockup Deck

> Every screen entry contains: **Purpose · Layout · Key components · Data bindings (GraphState path) · Empty/Loading/Error · Acceptance refs**. ASCII wireframes show layout intent only — pixel-true mockups are the PRD JPGs in `docs/images/`.

#### 9.1 S-01 — Onboarding & Setup Wizard
- **Purpose.** First-run setup: account, primary platform choice, reference-image upload (US-03), notification channel, budget cap.
- **Layout.** Centered 720 px card on canvas; 5-step `OnboardingStepper`.
- **Steps.** (1) Welcome & telemetry consent · (2) Platforms & API keys · (3) Style — upload ≥ 5 reference images (CLIP calibration) · (4) Notifications — Telegram/Discord/Slack/email · (5) Budget — default $20 cap, 80 % warn.
- **Data bindings.** Writes to `config/profile.yaml`, `memory.visual_references`.
- **Empty/Error.** If < 5 ref images: blocking inline error "Upload at least 5 to enable style consistency (US-03)".
- **Acceptance.** Maps to AT covering US-03 setup; BR-09 enforced.
- **Mockup.** `qonXv.jpg` (control-room login feel; navy gradient + cyan accent).

#### 9.2 S-02 — Home / Inbox
- **Purpose.** Single landing surface aggregating *what needs me*.
- **Layout.** 3-column grid (≥ 1280 px): **Active Runs** · **Pending Reviews** · **Recent Activity**. Stacks vertically below 1024 px.
- **Key components.** RunCard (status dot + cycle meter + cost chip + ETA + "Open"), ReviewCard (Critic score, Safety verdict, "Review" CTA), ActivityFeed (timeline of agent events).
- **Empty.** "No active runs. ▸ Start a new run" CTA card.
- **Mockup.** `NA80A.jpg` (dashboard tiles, neon edge-lighting).

#### 9.3 S-03 — New Run / Topic Selection
- **Purpose.** Convert a free-text demand into 3 ranked proposals (US-01 / F-01).
- **Layout.** Two-row stack: composer top, `TopicProposalGrid` (3 cards) below. Right side panel: trend snapshot from Scout (sparkline of keyword volume).
- **Composer.** Multiline `Input`, slash-commands (`/platform wechat`, `/style witty`, `/length short`), submit on ⌘↵.
- **Proposal card.** Title · 1-line angle · virality score · mood badge · projected engagement vs. baseline · 2–3 `CitationPill`s · "Choose" CTA + "Why?" tooltip.
- **Loading.** Skeleton grid; first proposal streams in within 8 s, full set ≤ 60 s (US-01).
- **Error.** Scout API down → graceful banner with cached trends + "Retry".
- **Mockup.** `qXtiQ.jpg` (cinematic command console).

#### 9.4 S-04 — Active Run Cockpit
- **Purpose.** The "glass-cockpit" — observe and steer a live run end-to-end (P-01).
- **Layout.** 3-pane:
  - **Left (320 px) — `AgentSidebar`**: vertical 11-agent list, current node ringed cyan, prior nodes ✓, queued nodes muted.
  - **Center (fluid) — `ChatLane`**: streaming agent dialogue + user composer pinned bottom; supervisor narration prefix `· Supervisor:` italic.
  - **Right (420 px, collapsible) — `ArtefactDeck`**: tabs Draft · Visuals · Critique · Safety · Cost · Trace.
- **`RunHeader` (sticky top).** Thread ID · Phase pill · `CycleMeter` for active cycle · cumulative `CostMeter` · ETA · `Pause` `Cancel`.
- **Data bindings.** `GraphState.messages` (chat), `routing_decision.next_node` (active node ring), `iteration_count` (cycle meters), `current_draft`, `visual_assets`, `safety_report`, `critic_history[-1]`.
- **Streaming.** Token-stream into the active agent's bubble; per-token cursor animation respects reduced-motion.
- **Mockup.** `NROnG.jpg` (multi-pane command theatre).

#### 9.5 S-05 — Agent Drawer
- **Purpose.** Deep-dive into a single agent's last invocation (inputs, prompt rendered, raw output, tokens, cost, latency, retries).
- **Layout.** Right-edge drawer (560 px), opens over Cockpit.
- **Sections.** Header (agent name, model used, fallback chain status) · Input snapshot · Prompt (rendered, copy-button) · Output (validated Pydantic JSON) · Trace link to Langfuse · Re-run with edits.
- **Privileges.** "Re-run" requires confirmation; writes new entry in `critic_history` if applicable, never mutates prior entries (append-only invariant).

#### 9.6 S-06 — Human Review Checkpoint
- **Purpose.** Single-screen approval surface (US-04 / F-08).
- **Layout.** Two-column: **left** = final draft preview tabbed by platform (`PlatformPreviewTab`), **right** = `ReviewPanel` with Critic rubric breakdown (7 dims), Safety summary, Cost summary, Visual Synergy gallery.
- **Sticky footer.** `Approve & Publish` (primary cyan) · `Revise` (secondary violet, opens composer) · `Reject` (ghost, danger on confirm).
- **Guardrails.** `Approve & Publish` is **never** the focused element on screen open (P-05); requires explicit click (no Enter-to-approve). WeChat tab shows the `wechat_policy_safe` flag prominently — if false, Approve is disabled.
- **Timeout UI.** Banner shows remaining minutes against the 30/60/120 escalation ladder; never auto-approves.
- **Mockup.** `SY7ix.jpg` (review console, dual-panel).

#### 9.7 S-07 — Diff & Partial-Regen
- **Purpose.** Visualize and accept partial revisions (US-02 / F-05).
- **Layout.** Top bar with section selector ("Section 2: Hook"); below, side-by-side `DiffBlock` (or inline toggle); right-rail Critic delta and cost delta for this regen.
- **Actions.** `Apply` · `Iterate` (re-prompts) · `Discard`.

#### 9.8 S-08 — Publish Confirmation & Rollback
- **Purpose.** Confirm successful publish per platform; expose 5-minute rollback window where supported.
- **Layout.** Three platform tiles (Medium / WeChat / X) — each with status (✓ posted, ⚠ queued, ✕ failed), URL/copy-link, and `Rollback` (where API permits) or `Save as Draft` fallback.
- **Mockup.** `0RYwq.jpg` (results board with neon status pulses).

#### 9.9 S-09 — Analytics & Performance Report (Phase 3)
- **Purpose.** Show post-publish engagement vs. historical baseline (US-05 / F-06 Analyst).
- **Layout.** KPI tiles (views, reactions, shares, comments) · per-platform sparkline · "Lessons" panel (LLM-summarized actionable insights) · `★ Star` to push into memory `style_keywords`.

#### 9.10 S-10 — Settings (8 tabs)
1. **Profile** — display name, avatar, time zone.
2. **Style** — manage reference images, CLIP threshold (default 0.85, range 0.75–0.95), tone keywords.
3. **Models** — view/edit `routing-vX.Y.yaml` (per-task model picker; primary + fallback chain Grok-4 → Claude Opus → Zhipu GLM → MiniMax → DeepSeek).
4. **Budget** — per-campaign cap (default $20), 80 % warning toggle, monthly cap.
5. **Notifications** — channels (Telegram/Discord/Slack/email), escalation ladder 30/60/120 min, quiet hours.
6. **Memory** — Chroma stats, retention (default 90 d for drafts, ∞ for feedback/style), backup now, restore from `.tar.gz`, JSON export.
7. **Safety** — risk-score threshold (default 0.7), CN toxicity model picker, WeChat policy YAML version.
8. **About** — versions (app, prompts pack, routing config), open-source licenses, Junie credits.

#### 9.11 S-11 — Trend Radar (Phase 2)
- Continuous Scout view: keyword cloud, source mix (X / WeChat / News), sentiment arc, "Pin → propose" action.

#### 9.12 S-12 — Trace & Replay Viewer
- Per-thread Langfuse-style timeline; PII-redacted; replay-from-checkpoint button (calls `LangGraph` resume with `checkpoint_id`).

#### 9.13 S-13 — Cost & Budget Dashboard
- Day/Week/Month toggles · per-component breakdown (LLM text / images / video) · projected month-end vs. cap · per-thread top-N spenders.

#### 9.14 S-14 — Mobile Review (read-only + approve)
- Single-column responsive view of S-06; large tap targets (≥ 44 px); approve requires hold-to-confirm gesture (1.5 s) to prevent accidental publish (P-05).

---

### 10. Interaction Patterns & Micro-Interactions

| Pattern | Behavior | Rationale |
|---------|----------|-----------|
| **Streaming bubble** | Tokens append in chat with caret cursor; finalize reflow at message end. | Reduces perceived latency below 400 ms. |
| **Status-light pulse** | Active agent dot pulses every 2 s (cyan), 6 px halo. | Calm signal of liveness. |
| **Cycle meter color shift** | Green (1/3) → amber (2/3) → red (3/3). | Telegraph cycle exhaustion to user (PRD §Cycle Bounds). |
| **Cost chip warn** | At 80 % cap, chip turns amber + tooltip "Approaching $20 cap". At 100 %, run pauses awaiting user override. | NFR cost control. |
| **Hover provenance** | Hover any score / citation / cost → popover with model, prompt id, timestamp, latency. | Trust through traceability (P-04). |
| **Slash commands** | `/platform`, `/style`, `/length`, `/regen <section>`, `/pause`, `/rollback`. | Power-user efficiency. |
| **Hold-to-confirm** | Destructive or final actions (Publish, Reject, Rollback) require 1.5 s press. | Prevents accidents. |
| **Undo toast** | After non-destructive actions (close drawer, pin trend) — 6 s undo. | Forgiveness. |
| **Optimistic UI** | Local actions (star, tag, pin) update immediately; reconcile on server ACK. | Responsiveness. |
| **Empty-state CTA** | Every empty list has a single primary CTA + 1-line guidance. | Reduces dead-ends. |

---

### 11. State Visualization — `GraphState` to UI Bindings

> Every UI surface that renders dynamic data binds to a single, named field of `GraphState` (or a derived selector). This table is the canonical contract between frontend and backend.

| UI element | `GraphState` source | Selector / derivation | Update cadence |
|------------|---------------------|------------------------|----------------|
| Active agent ring (S-04) | `routing_decision.next_node` | direct | on each Supervisor write |
| Cycle meter "Editor↔Critic n/3" | `iteration_count["editor_critic"]` | `f"{n}/3"` | on Supervisor write |
| Researcher cycle meter | `iteration_count["researcher"]` | `f"{n}/2"` | on Supervisor write |
| Safety cycle meter | `iteration_count["safety"]` | `f"{n}/2"` | on Supervisor write |
| Human-editor cycle meter | `iteration_count["human_editor"]` | `f"{n}/5"` | on Supervisor write |
| Critic score (S-04, S-06) | `critic_history[-1].overall_score` | last | on Critic node return |
| Critic delta arrow | `critic_history[-1].overall - critic_history[-2].overall` | derived | on Critic node return |
| Safety banner | `safety_report.recommended_action` | direct | on Safety node return |
| WeChat policy chip | `safety_report.wechat_policy_safe` | direct | on Safety node return |
| Draft preview tabs | `current_draft.medium / .wechat / .x_thread` | direct | on Writer / Editor return |
| Visuals gallery + CLIP chips | `visual_assets.images[*].clip_score` | direct | on Visual return |
| Citations under draft | `current_draft.sources` | direct | on Writer return |
| Chat lane | `messages` (append reducer) | tail-streamed | on every node emit |
| Cost meter | LiteLLM ledger keyed by `thread_id` | sum | on each LLM call |
| Trace timeline (S-12) | Langfuse export filtered by `thread_id` | external | on event |

**Invariant.** The UI never *writes* to checkpointed `GraphState` directly; user actions emit messages or interrupts handled by the Supervisor (single-writer invariant for `routing_decision`, `iteration_count`).

---

### 12. Real-Time Streaming & Progress Affordances

#### 12.1 Streaming primitives
- **Token streaming**: `LangGraph.astream_events()` over WebSocket (Phase 1 uses `st.write_stream`); each agent's tokens append into a single bubble until node return.
- **Per-stage skeletons**: while a node is invoked but no tokens yet streamed, show shimmer skeleton matching the artefact shape (image tile / paragraph block).
- **Aggregate ETA**: derived from rolling p50 latencies per stage (PRD NFR §10) shown in `RunHeader`; recomputed every node return.

#### 12.2 Progress hierarchy
1. **Macro** — phase pill (Researching / Writing / Reviewing / Approving / Publishing).
2. **Meso** — agent sidebar status dots.
3. **Micro** — per-bubble token cursor / per-image generation bar.

#### 12.3 Long-running visual / video
- Image generation: skeleton tile + indeterminate progress + textual ETA ("≈ 25 s remaining").
- Video generation (Phase 2): explicit "This may take 2–6 min — we'll notify you" banner; if ETA > 90 s, push notification offered.

#### 12.4 Reduced-motion fallback
Replace shimmer/skeleton with a static pulsing dot; replace token cursor with a dashed underline that toggles every 800 ms.

---

### 13. Human Checkpoint Review Experience (S-06 deep-dive)

#### 13.1 Visual hierarchy
1. **Hero** — final draft preview (platform tab). 60 % of viewport.
2. **Side rail** — Critic rubric (7 dims, weighted), Safety summary, Cost summary, Visual Synergy gallery.
3. **Sticky footer** — Approve & Publish · Revise · Reject · Pause.

#### 13.2 Critic rubric breakdown (per PRD)
Visualised as a 7-row meter group with weights and targets (Engagement 25 %, Clarity 20 %, Emotional Resonance 20 %, Trend/Mood 15 %, Factual 10 %, Platform 5 %, Visual Synergy 5 %). Each row colors green ≥ target / amber 90–99 % / red < 90 %. Hovering a row reveals the underlying snippet from `critic_history[-1]`.

#### 13.3 Safety surface
- Pass → small green "✓ Safety pass" chip.
- Revise → amber `SafetyBanner` with flag list; Approve disabled until the banner is acknowledged via "Send back for revision".
- Block → red `SafetyBanner` full-width; Approve hidden; only "Edit & retry" or "Abandon".

#### 13.4 Approval contract (BR-Approval)
- No keyboard shortcut may approve.
- Approve & Publish requires a 1.5 s **hold-to-confirm**.
- For WeChat tab: if `wechat_policy_safe == false`, the Approve action is hard-disabled with a tooltip referencing PRD §WeChat Policy Engine.
- A confirmation modal lists destinations + estimated time and requires a final click.

#### 13.5 Timeout ladder UI
| Elapsed | UI change | Out-of-band |
|---------|-----------|-------------|
| 0 min | Standard view | First push (≤ 30 s SLA per US-04). |
| 30 min | Banner amber: "Awaiting your review (30 min)". | Second push (Telegram/Discord/Slack). |
| 60 min | Banner amber-strong + sound (if enabled). | Third push + email. |
| 120 min | Banner red: "Auto-paused — no auto-publish." | Repeated digest; run state checkpointed. |

---

### 14. Notifications, Escalation & Out-of-Band Channels

#### 14.1 Channel matrix

| Channel | Phase | Latency target | Use cases |
|---------|-------|----------------|-----------|
| In-app toast | 1 | < 200 ms | Any UI event while app open |
| Telegram | 1 | ≤ 30 s | Review needed, run paused, error |
| Discord | 1 | ≤ 30 s | Same |
| Slack | 1 | ≤ 30 s | Same |
| Email | 1 | ≤ 5 min | Fallback / digest |
| Web Push (PWA) | 2 | ≤ 10 s | When app is installed as PWA |

#### 14.2 Notification anatomy
Title (≤ 50 chars) · Body (≤ 140 chars) · Primary action (deep link to S-06 with `thread_id`) · Secondary action (Pause). Severity icon mapping: info (ℹ), success (✓), warning (⚠), danger (✕).

#### 14.3 Quiet hours
User-configurable per channel; safety-blocking events override quiet hours; budget-cap-reached events override quiet hours.

#### 14.4 Deduplication
Per-thread, per-event-class, per 60 s window — prevents notification storms during retries.

---

### 15. Error, Empty, Loading & Offline States

| State | Pattern | Copy template |
|-------|---------|---------------|
| **Loading** | Skeleton matching final shape; ≥ 400 ms perceived feedback. | — |
| **Empty** | Centered illustration (line-art) + 1-line explanation + 1 primary CTA. | "No active runs. Start one →" |
| **Error (recoverable)** | Inline banner, amber, with "Retry" + "Details" (expands trace). | "We couldn't reach Grok Imagine. Retry?" |
| **Error (fatal)** | Full-card, danger surface; preserves work; "Save as Draft" + "Open Trace". | "Run halted. Your draft is saved as Draft #..." |
| **Validation** | Inline below field, danger; never modal. | "Upload at least 5 reference images." |
| **Offline** | Top sticky banner; queue user actions; auto-retry on reconnect. | "You're offline. Actions will resume automatically." |
| **Rate-limited** | Toast with countdown; non-blocking. | "Provider rate-limited; retrying in 12 s (DeepSeek fallback)." |
| **Budget-cap reached** | Modal blocking new LLM calls; offers `Raise cap` / `Pause`. | "Budget cap reached ($20). Raise cap or pause?" |
| **Safety block** | Full red SafetyBanner; Approve hidden. | "Content Safety blocked publish. See flags." |

---

### 16. Accessibility (WCAG 2.2 AA) & Internationalization

#### 16.1 WCAG 2.2 commitments
- **Contrast**: 4.5:1 text, 3:1 non-text (verified in CI via axe-core + Pa11y).
- **Keyboard**: every action reachable via Tab order; visible focus ring (P-04 §6.4).
- **Target size** (2.2 SC 2.5.8): ≥ 24×24 px on desktop, ≥ 44×44 px on mobile (S-14).
- **Focus not obscured** (2.2 SC 2.4.11): sticky footers leave ≥ 8 px gap above focused element.
- **Dragging movements** (2.2 SC 2.5.7): all drag actions (image reorder) have keyboard equivalents.
- **Consistent help** (2.2 SC 3.2.6): help icon in same top-bar position on every screen.
- **Accessible authentication** (2.2 SC 3.3.8): no cognitive function tests at login.
- **Live regions**: chat lane = `aria-live="polite"`; safety block = `aria-live="assertive"`.
- **Reduced motion**: see §5.6.

#### 16.2 Screen reader behavior
- Agent status dot: `<span role="status" aria-label="Writer agent: working, 12 seconds elapsed">`.
- Cycle meter: `<meter min=0 max=3 value=2 aria-label="Editor-Critic cycle 2 of 3">`.
- Streaming bubble: announce only on completion to avoid spam.

#### 16.3 i18n
- Phase 1: English UI; preview supports Markdown in any language (drafts may be Mandarin for WeChat).
- Phase 2: locale strings extracted to `frontend/i18n/{en,zh-CN}.json`.
- Numbers / dates via `Intl`; CJK-safe line-breaking on WeChat preview.
- Right-to-left (RTL) is a Phase 3 stretch goal.

---

### 17. Responsive & Multi-Device Behavior

#### 17.1 Breakpoints
`xs < 480`, `sm 480–767`, `md 768–1023`, `lg 1024–1439`, `xl ≥ 1440`.

#### 17.2 Layout adaptations

| Screen | xl (≥ 1440) | lg (1024–1439) | md (768–1023) | sm/xs (< 768) |
|--------|-------------|----------------|----------------|----------------|
| S-02 Home | 3-column | 3-column | 2-column | 1-column |
| S-04 Cockpit | 3-pane | 3-pane (right collapsible) | 2-pane (sidebar collapses to icons) | Tabbed (Chat ▸ Agents ▸ Artefacts) |
| S-06 Review | 2-column | 2-column | Stacked (preview top, panel below) | S-14 pattern |
| S-13 Cost | full grid | full grid | scrolling table | KPI cards stack |

#### 17.3 Device-specific gestures (mobile)
- Swipe right on a run card → Pause.
- Long-press on agent card → Re-run (S-05 actions).
- Pull-to-refresh on Home and Trace.

---

### 18. Streamlit Implementation Guidance (2026)

> Phase 1 ships on **Streamlit ≥ 1.40 (2026 line)** + **Python 3.13**. The cyber-noir theme is delivered via a small custom-component layer where Streamlit primitives are insufficient.

#### 18.1 Project layout (UI slice)

> **Revision (2026-06-14, TASK-026 D1 drift resolution):**
> Python UI code lives in `src/pred17ator/ui/` (the canonical package
> established in TASK-001, per Doc #6 §5 and `pyproject.toml`
> `[tool.hatch.build.targets.wheel] packages`).
> `frontend/` is used **only for static assets** (SVG icons, future
> Style-Dictionary tokens, i18n locale files). This avoids breaking
> import-linter layers, package resolution, pre-commit hooks, and
> 1,700+ existing tests.

```
src/pred17ator/ui/             # Python package — all importable UI code
  __init__.py
  app.py                       # entrypoint; st.set_page_config, theme injection, st.Page/st.navigation registration
  theme.py                     # DesignTokens (frozen Pydantic) + CSS generator
  state_binding.py             # GraphState → UI selectors (pure functions)
  pages/                       # one module per top-level screen
    __init__.py
    01_Home.py                 # S-02 Home
    02_New_Run.py              # S-03 New Run
    03_Cockpit.py              # S-04 Cockpit
    04_Review.py               # S-06 Review
    05_Publish.py              # S-08 Publish Confirmation
    06_Cost.py                 # S-13 Cost Dashboard
  components/                  # reusable Streamlit components
    __init__.py
    agent_card.py              # AgentCard molecule
    cycle_meter.py             # CycleMeter molecule
    cost_meter.py              # CostMeter molecule
    safety_banner.py           # SafetyBanner molecule
    score_chip.py              # ScoreChip atom
    chat_lane.py               # ChatLane organism
    topic_proposal_grid.py     # TopicProposalGrid organism
    review_panel.py            # ReviewPanel organism

frontend/                      # static assets only (NOT a Python package)
  icons/agents/                # agent SVG icons (24px + 16px)
    supervisor_24.svg
    ...                        # see §4.3 for full icon manifest
  design-tokens/               # Phase 2 — Style-Dictionary tokens.json
  i18n/                        # Phase 2 — locale JSON files

.streamlit/
  config.toml                  # base theme (primary, background, text, font)
```

#### 18.2 Key Streamlit APIs (2026)
- `st.set_page_config(layout="wide", page_title="pred17ator", initial_sidebar_state="expanded")`
- `st.Page(path, title=..., icon=...)` + `st.navigation(pages).run()` — explicit multipage registration (pages live outside the auto-discovered `pages/` dir)
- `st.fragment` (auto-rerun scoped to a single section) — use for live cost meter and active agent ring.
- `st.write_stream(generator)` — token streaming into chat bubbles.
- `st.dialog("…")` — confirm-publish modal (S-06).
- `st.popover` — hover provenance details.
- `st.toast(..., icon=..., duration=...)` — notifications.
- `st.session_state` keyed by `thread_id` — never mutate `GraphState` directly; instead post messages to LangGraph via the API client.

#### 18.3 Theming
`.streamlit/config.toml`:
```toml
[theme]
base = "dark"
primaryColor = "#3CE0FF"
backgroundColor = "#0A0F1F"
secondaryBackgroundColor = "#0F1730"
textColor = "#E6ECFF"
font = "Inter"
```
Custom CSS injected via `st.markdown("<style>…</style>", unsafe_allow_html=True)` from `theme.css` exporting all design tokens as CSS variables.

#### 18.4 Custom components (where Streamlit is insufficient)
Use `streamlit.components.v1.declare_component` or `st-components-lab` (2026) for: streaming chat with stable bubble identities, cycle meter with animated segments, hold-to-confirm button, and the agent sidebar with cyan glow ring.

#### 18.5 Performance notes
- Cache reference-image embeddings with `@st.cache_resource(ttl=24h)`.
- Avoid `st.experimental_rerun()` storms — prefer `st.fragment` for partial reruns.
- Subscribe to backend events via SSE (Phase 1) → upgrade to WebSocket (Phase 2) for sub-100 ms updates.

#### 18.6 Future-proofing
Keep all UI logic decoupled from Streamlit primitives behind a thin `ui_runtime` module so Phase 3 can migrate to a full React/Next front-end without touching component logic.

---

### 19. Telemetry, UX Analytics & Feedback Capture

#### 19.1 Events (PII-redacted)

| Event | When | Properties |
|-------|------|------------|
| `ui.run.started` | S-03 submit | thread_id, demand_length, platform |
| `ui.proposal.chosen` | S-03 → S-04 | proposal_index, virality, mood |
| `ui.review.opened` | S-06 mount | thread_id, time_since_checkpoint |
| `ui.review.action` | Approve/Revise/Reject | action, hold_duration_ms |
| `ui.partial_regen` | S-07 Apply | section_id, critic_delta, cost_delta |
| `ui.cost.warn` | 80 % cap | thread_id, current_spend |
| `ui.error.shown` | any error state | code, screen, recoverable |
| `ui.a11y.reduced_motion` | on detect | true/false |

#### 19.2 In-app feedback widget
Top-bar "Send feedback" → modal with rating (1–5), free text (≤ 500 chars), and optional anonymized screenshot. Stored in `feedback/ui-YYYY-MM-DD.jsonl`; reviewed weekly.

#### 19.3 Usability test cadence
End of each phase: 5-user moderated test on top 3 flows; success criteria = §2.3 thresholds.

---

### 20. Phase 1 / 2 / 3 UI Evolution

| Capability | Phase 1 | Phase 2 | Phase 3 |
|-----------|---------|---------|---------|
| Screens shipped | S-01..S-08, S-10, S-12, S-13, S-14 | + S-11 (Trend Radar) | + S-09 (Analytics) |
| Visual generation UI | hidden / disabled | full ImageTile + CLIP | + video tiles |
| WeChat preview | text-only | text + image | + analytics |
| Notifications | Telegram/Discord/Slack/email | + Web Push (PWA) | + digest summaries |
| Theme | dark only | dark + high-contrast | dark + high-contrast + light |
| Frontend stack | Streamlit | Streamlit + custom components | Streamlit OR Next.js (decided in Phase 2) |
| i18n | EN | EN + zh-CN | + RTL stretch |

---

### 21. Open UX Questions

| # | Question | Why deferred | Revisit |
|---|----------|--------------|---------|
| UQ-1 | Mobile-native app vs. PWA-only | Depends on usage telemetry | After Phase 1 dogfood |
| UQ-2 | Light-mode theme demand | All target users prefer dark | Phase 3 |
| UQ-3 | Inline AI commenting on draft (à la Notion) vs. side-rail Critic | Risk of clutter; needs user test | Phase 2 |
| UQ-4 | Voice-driven demand entry | Requires STT integration; cost unclear | Phase 3 |
| UQ-5 | Multi-user collaboration on a single thread | Out of MVP persona scope | Phase 3+ |
| UQ-6 | Drag-and-drop reorder of WeChat hooks vs. structured form | Awaiting WeChat Policy Engine v2 | Phase 2 |

---

### 22. Traceability Matrix (Screen ↔ Feature ↔ AT ↔ Mockup)

| Screen | Primary Features | User Stories | Acceptance Tests (range) | Mockup | PRD Anchor |
|--------|------------------|---------------|--------------------------|--------|------------|
| S-01 Onboarding | F-11 Memory, F-13 Budget, F-15 Config | US-03 (setup) | AT-001..AT-008 (setup) | qonXv.jpg | Memory Layer / NFR Cost |
| S-02 Home | F-12 Supervisor, F-17 Resilience | — | AT-090..AT-094 | NA80A.jpg | High-Level Architecture |
| S-03 New Run | F-01 Topic Selection, F-07 Trend | US-01 | AT-001..AT-010 | qXtiQ.jpg | Req 1, Req 7 |
| S-04 Cockpit | F-02, F-03, F-04, F-12, F-13, F-14 | US-02 | AT-020..AT-060 | NROnG.jpg | Req 2/3/4 |
| S-05 Agent Drawer | F-14 Observability | — | AT-061..AT-068 | NROnG.jpg | Observability |
| S-06 Review | F-08 Human Checkpoint, F-09 Safety | US-04 | AT-070..AT-082 | SY7ix.jpg | Human Checkpoint, Content Safety |
| S-07 Diff | F-05 Demands & Feedback | US-02 | AT-040..AT-045 | SY7ix.jpg | Req 5 |
| S-08 Publish | F-10 Publishing & Rollback | — | AT-083..AT-089 | 0RYwq.jpg | Error Handling |
| S-09 Analytics | F-06 Critic & Performance | US-05 | AT-095..AT-104 | 0RYwq.jpg | Req 6 |
| S-10 Settings | F-11..F-16 | — | AT-105..AT-110 | — | Configuration Versioning, Security |
| S-11 Trend Radar | F-07 Trend & Mood | — | AT-011..AT-019 | qonXv.jpg | Req 7 |
| S-12 Trace | F-14 Observability | — | AT-061..AT-068 | — | Observability |
| S-13 Cost | F-13 Cost & Budget | — | AT-088..AT-094 | — | NFR Cost Model |
| S-14 Mobile Review | F-08 Human Checkpoint | US-04 | AT-070..AT-082 | — | Human Checkpoint |

Coverage check: every Feature F-01…F-17, every User Story US-01…US-05, and every Original Requirement (1..7) has at least one screen entry above. **0 orphans.**

---

### Appendix A — Mockup Reference Sheet

| File | Likely role | Notes |
|------|-------------|-------|
| `docs/images/qonXv.jpg` | S-01 Onboarding & S-11 Trend Radar | Cinematic gradient hero, single primary CTA. |
| `docs/images/qXtiQ.jpg` | S-03 New Run / Topic Selection | Composer + 3 proposal cards, sparkline rail. |
| `docs/images/NA80A.jpg` | S-02 Home / Inbox | Tile grid with neon edge-lighting. |
| `docs/images/NROnG.jpg` | S-04 Cockpit & S-05 Agent Drawer | 3-pane control theatre. |
| `docs/images/SY7ix.jpg` | S-06 Review & S-07 Diff | Dual-panel review console. |
| `docs/images/0RYwq.jpg` | S-08 Publish & S-09 Analytics | Status board with platform tiles. |

> All mockups exhibit the cyber-noir palette (`#0A0F1F` canvas, `#3CE0FF` cyan accents, `#A56BFF` violet highlights) consistent with §5.1.

---

### Appendix B — Copy Deck (microcopy & tone-of-voice)

| Surface | Copy | Notes |
|---------|------|-------|
| Empty Home | "No active runs. Start one to get topic proposals in under a minute." | Sets expectation (US-01). |
| Topic composer placeholder | "Tell me what to write — e.g., 'next AI agents piece for WeChat'." | Mirrors US-01 phrasing. |
| Pause confirmation | "Pause this run? You can resume from the last checkpoint anytime." | Reassures replay safety. |
| Approve modal | "Publish to {platforms}? Hold for 1.5 s to confirm." | Hold-to-confirm. |
| Safety block banner | "Content Safety blocked publish. {N} flag(s) found. Edit & retry, or abandon." | No accusation, no exclamation. |
| Cost warn | "Approaching budget cap ($16 of $20). Continue or pause?" | Concrete numbers. |
| Cycle exhausted | "Editor↔Critic reached its 3-iteration limit. Sending to Human review." | Names the rule. |
| Reduced-motion notice | "Animations reduced based on your system preference." | Detected automatically. |
| Style upload error | "Upload at least 5 reference images so we can lock your visual style (CLIP ≥ 0.85)." | Explains the why. |
| Rollback | "Rollback issued for Medium. WeChat does not support rollback — saved as draft instead." | Honest about limits. |

**Tone rules.** Imperative · concrete numbers · no exclamation marks · no jokes in error states · explain *why* whenever a constraint blocks the user.

---

### Appendix C — Component Props Cheat-Sheet (Phase 1)

```ts
// Pseudocode contracts (TypeScript-flavored) — implemented in Python via Pydantic for the Streamlit custom-component bridge.

type Severity = "info" | "success" | "warning" | "danger";
type AgentStatus = "idle" | "working" | "done" | "flagged" | "blocked";

interface AgentCardProps {
  id: string;             // e.g., "writer"
  label: string;          // "Writer"
  status: AgentStatus;
  lastActionAt?: string;  // ISO-8601
  scoreChip?: { value: number; max: number };  // e.g., {88, 100}
  active?: boolean;       // adds elev.glow.cyan
  onOpenDrawer?: () => void;
}

interface CycleMeterProps {
  label: "editor_critic" | "researcher" | "human_editor" | "safety";
  current: number;
  max: 3 | 2 | 5 | 2;     // matches PRD §Cycle Bounds
  delta?: number;         // ΔCritic %
}

interface CostMeterProps {
  current: number;        // USD
  cap: number;            // USD, default 20
  breakdown: { text: number; image: number; video: number };
  warnAt?: number;        // default 0.8
}

interface SafetyBannerProps {
  recommendedAction: "approve" | "revise" | "block";
  flags: { category: string; severity: "low"|"medium"|"high"; description: string }[];
  wechatPolicySafe: boolean;
}

interface DiffBlockProps {
  before: string;
  after: string;
  mode?: "side-by-side" | "inline";
  granularity?: "word" | "line";
}

interface ImageTileProps {
  src: string;
  alt: string;
  clipScore: number;        // 0..1
  watermarkUnreviewed: boolean;
  aspectRatio: "16:9" | "1:1" | "2.35:1";
  onRegen?: () => void;
  onApprove?: () => void;
  onReject?: () => void;
}

interface ToastProps {
  severity: Severity;
  title: string;            // ≤ 50 chars
  body?: string;            // ≤ 140 chars
  action?: { label: string; href?: string; onClick?: () => void };
  durationMs?: number;      // info=6000, danger=sticky
}
```

> All component props are mirrored 1:1 in the Streamlit component Python wrappers under `src/pred17ator/ui/components/`. Validation uses Pydantic v2 to enforce ranges (e.g., `clipScore ∈ [0, 1]`, `cycle.current ≤ cycle.max`).

---

*End of document. Next inventory item: #6 — Project Directory Structure & Coding Standards.*

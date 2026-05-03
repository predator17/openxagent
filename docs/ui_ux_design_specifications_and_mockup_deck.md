<!-- Doc version: 1.0 · Last updated: 2026-05-03 · Status: Implementation-ready (Phase 1) -->

### Introduction & Scope

This document specifies the UI/UX design for pred17ator's Streamlit-based frontend. The design follows a dark-mode SaaS aesthetic (navy + cyan/purple neon accents) consistent with the system's "cinematic cyber-noir" visual identity.

**Phase 1 (MVP):** Streamlit chat interface + basic dashboard. Text-only workflow.
**Phase 2:** Visual asset gallery, expanded dashboard, Content Safety indicators.
**Phase 3:** Performance analytics dashboard, advanced reporting.

### Design System

#### Color Palette

| Role | Color | Hex Code | Usage |
|------|-------|----------|-------|
| Background (primary) | Navy dark | `#0A0E1A` | Page background |
| Background (secondary) | Navy medium | `#131830` | Cards, panels |
| Background (elevated) | Navy light | `#1C2240` | Inputs, hover states |
| Accent (primary) | Cyan neon | `#00E5FF` | Primary buttons, links, highlights |
| Accent (secondary) | Purple neon | `#7B61FF` | Secondary actions, badges |
| Accent (success) | Green neon | `#00FF94` | Approval indicators, pass states |
| Accent (warning) | Orange | `#FF8800` | Human checkpoint, pending states |
| Accent (danger) | Red | `#FF4444` | Blocked content, errors |
| Text (primary) | White | `#E8EAF6` | Body text |
| Text (secondary) | Gray | `#8B92A8` | Captions, metadata |
| Border | Subtle | `#2A3050` | Card borders, dividers |

#### Typography

| Element | Font | Size | Weight |
|---------|------|------|--------|
| Page title | System sans-serif | 24px | Bold |
| Section heading | System sans-serif | 18px | Semibold |
| Body text | System sans-serif | 14px | Regular |
| Caption/metadata | System sans-serif | 12px | Regular |
| Code/monospace | Monospace | 13px | Regular |

#### Component Library (Streamlit-Native)

| Component | Streamlit Widget | Styling |
|-----------|-----------------|---------|
| Chat input | `st.chat_input` | Cyan border on focus |
| Chat messages | `st.chat_message` | Dark cards with user/assistant icons |
| Cards/panels | `st.container` | Navy medium bg, subtle border |
| Buttons (primary) | `st.button` | Cyan bg, dark text |
| Buttons (secondary) | `st.button` | Purple bg, white text |
| Metrics | `st.metric` | Large number + delta indicator |
| Data tables | `st.dataframe` | Dark theme, sticky headers |
| Progress bar | `st.progress` | Cyan fill on navy track |
| Status indicators | `st.status` | Colored dot + label |
| Tabs | `st.tabs` | Cyan underline on active tab |
| Sidebar nav | `st.sidebar` | Navy bg, cyan active indicator |

### User Flows

#### Flow 1: Topic-to-Publish Happy Path

```mermaid
flowchart TD
    A[User opens Streamlit] --> B[Types demand in chat]
    B --> C[System shows topic proposals]
    C --> D{User selects topic}
    D --> E[System generates draft]
    E --> F[System shows draft in review panel]
    F --> G[Critic scores displayed]
    G --> H{Score ≥ 88?}
    H -->|Yes| I[Safety check passes]
    H -->|No| J[Auto-revision cycle]
    J --> F
    I --> K[Notification: review required]
    K --> L{User reviews}
    L -->|Approve| M[Published to platform]
    L -->|Request changes| N[User types feedback]
    N --> O[System revises draft]
    O --> F
    M --> P[Performance report in 24h]
```

#### Flow 2: Human Review Interrupt

```mermaid
sequenceDiagram
    participant U as User (Streamlit)
    participant S as System (LangGraph)
    participant N as Notification Service
    participant T as Telegram

    S->>S: Critic passes, Safety passes
    S->>S: interrupt() — state saved
    S->>N: NotificationPayload
    N->>T: Push notification with approve/reject buttons
    N->>U: Streamlit shows review panel
    U->>S: Command(resume=True) or feedback
    S->>S: Resume execution
```

#### Flow 3: Reference Image Upload (Phase 2)

```mermaid
flowchart TD
    A[User navigates to Settings] --> B[Clicks Upload Reference Images]
    B --> C[Selects 5 images]
    C --> D[System processes images]
    D --> E[EXIF data stripped]
    E --> F[CLIP embeddings computed]
    F --> G[Stored in Chroma]
    G --> H[Confirmation: 5 reference images stored]
    H --> I[Future generations use these references]
```

### Screen Specifications

#### Screen 1: Main Chat Interface

**Purpose:** Primary interaction point. User types demands, receives responses, reviews content.

**Layout:**
```
┌─────────────────────────────────────────────────┐
│  pred17ator                         [Settings] ⚙ │
├─────────────────────────────────────────────────┤
│                                                  │
│  ┌──────────────────────────────────────────┐   │
│  │ 🤖 Welcome! What would you like to        │   │
│  │    create today?                           │   │
│  └──────────────────────────────────────────┘   │
│                                                  │
│  ┌──────────────────────────────────────────┐   │
│  │ 👤 Next topic on AI agents for WeChat     │   │
│  └──────────────────────────────────────────┘   │
│                                                  │
│  ┌──────────────────────────────────────────┐   │
│  │ 🤖 Here are 3 topic proposals:            │   │
│  │                                            │   │
│  │ 1. [Score: 0.89] How Multi-Agent Systems  │   │
│  │    Are Reshaping Enterprise Software       │   │
│  │ 2. [Score: 0.82] The Rise of Autonomous   │   │
│  │    AI Teams in Production                  │   │
│  │ 3. [Score: 0.76] From Chatbots to Agent   │   │
│  │    Swarms: AI's Next Evolution             │   │
│  │                                            │   │
│  │ [Select #1] [Select #2] [Select #3]       │   │
│  └──────────────────────────────────────────┘   │
│                                                  │
├─────────────────────────────────────────────────┤
│  [Type your message...                    ] [▶]  │
└─────────────────────────────────────────────────┘
```

**Key components:**
- Chat history area (scrollable, markdown rendered)
- Chat input with send button
- Quick-action buttons in bot messages (topic selection, approve/reject)
- Status indicator (pipeline stage) in sidebar

**Data from GraphState:** `messages` (conversation), `user_demand`, `routing_decision`

#### Screen 2: Topic Proposal View

**Purpose:** Display ranked topic proposals with scores and source citations.

**Layout:** Embedded in chat as a structured card with:
- Ranked list (1, 2, 3)
- Each entry: topic text, virality_score badge, mood_score badge, trend sources expandable
- Selection buttons

**Data from GraphState:** `topic_proposal` (TopicProposal)

#### Screen 3: Draft Review & Editing

**Purpose:** Display generated draft with section-by-section view, critic scores, and feedback input.

**Layout:**
```
┌─────────────────────────────────────────────────┐
│  Draft Review                    [Phase: Editing] │
├──────────────────────┬──────────────────────────┤
│                      │                           │
│  # Article Title     │  Quality Score: 86/100    │
│                      │  ┌──────────────────────┐ │
│  Section 1 content   │  │ Engagement:    85 ■■  │ │
│  here...             │  │ Readability:   88 ■■  │ │
│                      │  │ Emotion:       82 ■   │ │
│  ## Section 2        │  │ Trend Align:   90 ■■  │ │
│  Content here...     │  │ Factual:       95 ■■  │ │
│                      │  │ Platform:     100 ■■  │ │
│  ## Section 3        │  │ Visual:        85 ■   │ │
│  Content here...     │  └──────────────────────┘ │
│                      │                           │
│                      │  [Approve] [Request Changes]│
│                      │  ┌──────────────────────┐ │
│                      │  │ Feedback:            │ │
│                      │  │ Make section 2 more  │ │
│                      │  │ personal             │ │
│                      │  └──────────────────────┘ │
└──────────────────────┴──────────────────────────┘
```

**Data from GraphState:** `current_draft` (WriterOutput), `critic_history` (latest CriticOutput)

#### Screen 4: Visual Asset Gallery (Phase 2)

**Purpose:** Display generated images/video with style consistency scores.

**Layout:** Grid of generated images with:
- Thumbnail preview
- CLIP similarity score badge
- Expand for full view
- Download button
- Regenerate button (per image)

**Data from GraphState:** `visual_assets` (VisualOutput)

#### Screen 5: Quality Dashboard

**Purpose:** Aggregated view of quality metrics across recent content pieces.

**Layout:** Dashboard with st.metric cards showing:
- Average Critic score (last 10 pieces)
- User approval rate
- Dimension breakdown chart (bar chart per dimension)
- Trend over time (line chart: score vs. piece number)

**Data source:** Aggregated from Langfuse traces + Chroma memory

#### Screen 6: Publishing Status

**Purpose:** Show per-platform publish status with links.

**Layout:** Table with columns: Platform, Status (published/failed/pending), Published URL, Published At, Actions (retry if failed)

**Data from GraphState:** `PublisherOutput`

#### Screen 7: Performance Analytics (Phase 3)

**Purpose:** Post-publish engagement metrics vs. historical baseline.

**Layout:**
- KPI cards: Views, Likes, Shares, Comments (each with delta vs. baseline)
- Engagement trend chart (daily views over time)
- Platform comparison (if multi-platform)
- Recommendations from Analyst

**Data source:** `AnalystOutput` + Chroma memory

#### Screen 8: Settings / Configuration

**Purpose:** Configure system behavior.

**Sections:**
- **Model routing:** Display current config, allow overrides per agent
- **Budget:** Set campaign cap, view current spend
- **Notifications:** Configure channels (Telegram bot token, Discord webhook)
- **Reference images:** Upload/manage reference images (Phase 2)
- **Platform credentials:** Manage Medium/WeChat/X API tokens
- **Advanced:** Cycle bound overrides, rubric weights, sampling rate

#### Screen 9: Cost Dashboard

**Purpose:** Real-time and historical cost tracking.

**Layout:**
- Current campaign spend (progress bar toward $20 cap)
- Per-piece cost history (bar chart)
- Per-model cost breakdown (pie chart)
- Cost trend (line chart: daily spend)
- LiteLLM integration: link to LiteLLM dashboard for detailed drill-down

**Data source:** LiteLLM API + Langfuse cost attribution tags

### Notification UX

#### Telegram

```markdown
🔔 *pred17ator — Review Required*

*Draft:* "How Multi-Agent Systems Are Reshaping Enterprise Software"
*Platform:* WeChat
*Critic Score:* 89/100 ✅
*Safety:* Passed ✅

[✅ Approve] [❌ Reject] [👀 Review in Dashboard]

_Thread ID: content-2026-05-03-001_
```

Quick-action buttons are Telegram inline keyboards that send callbacks to the bot. The bot then resumes the LangGraph graph with `Command(resume=True/False)`.

#### Discord/Slack

Same content as Telegram but using Discord embed or Slack Block Kit formatting.

#### Email (fallback)

Plain text with:
- Subject: "pred17ator — Review Required: [Article Title]"
- Body: summary + direct link to Streamlit review panel
- No quick-action buttons (email limitation)

### Responsive Design

**Desktop (primary):** Full layout as described above. Minimum 1200px width.

**Tablet:** Two-column layouts collapse to single column. Chat input remains at bottom.

**Mobile (limited):**
- Notification quick-actions (approve/reject) work on mobile
- Deep links open Streamlit in mobile browser
- Full editing workflow NOT optimized for mobile (desktop recommended)
- Mobile-optimized: approve/reject, view scores, view published URL

### Mockup Reference

The following 6 mockups were generated with Grok Imagine and represent the visual target for the Streamlit frontend:

| Mockup | File | Description |
|--------|------|-------------|
| #1 | `images/qonXv.jpg` | Main dashboard with agent pipeline visualization |
| #2 | `images/qXtiQ.jpg` | Chat interface with topic proposals |
| #3 | `images/NA80A.jpg` | Draft review panel with critic scores |
| #4 | `images/NROnG.jpg` | Visual asset gallery with style scores |
| #5 | `images/SY7ix.jpg` | Publishing status and analytics overview |
| #6 | `images/0RYwq.jpg` | Settings and configuration panel |

All mockups use the navy + cyan/purple neon dark-mode theme. Implementation should match the color palette specified above, not the exact mockup layouts (which may differ from Streamlit's widget constraints).

### Phase 1 vs Phase 2/3 UI Differences

| Screen/Feature | Phase 1 | Phase 2 | Phase 3 |
|---------------|---------|---------|---------|
| Main Chat | Full | Full | Full |
| Topic Proposals | Full | Full | Full |
| Draft Review | Text only | Text + visual assets | Text + visual assets |
| Visual Gallery | Not shown | Full (images + video) | Full |
| Quality Dashboard | Basic (scores only) | Full (incl. visual synergy) | Full |
| Publishing Status | Single platform | All 3 platforms | All 3 platforms |
| Performance Analytics | Not shown | Not shown | Full dashboard |
| Settings | Basic config | + Reference images, safety rules | + Scaling config |
| Cost Dashboard | Basic (total spend) | Full | Full |
| Mobile approve/reject | Yes | Yes | Yes |

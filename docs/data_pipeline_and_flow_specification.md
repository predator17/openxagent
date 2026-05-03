<!-- Doc version: 1.0 · Last updated: 2026-05-03 · Status: Implementation-ready (Phase 1) -->

### Introduction & Scope

This document specifies the end-to-end data flow through the pred17ator multi-agent system: how data enters, is transformed by each agent node, persisted in GraphState, stored in Chroma memory, and ultimately published to external platforms.

Scope: Phase 1 (text pipeline) data flows are fully specified. Phase 2 (visuals) and Phase 3 (analytics loop) flows are described as extensions.

### End-to-End Data Flow Overview

```mermaid
flowchart TD
    U[User Demand / Chat] -->|natural language| SUP[Supervisor]
    SUP -->|route| SC[Scout]
    SC -->|ScoutOutput| TS[Topic Selector]
    TS -->|TopicProposal| RS[Researcher]
    RS -->|ResearchBrief| WR[Writer]
    WR -->|WriterOutput| ED[Editor]
    ED <-->|EditorOutput / CriticOutput| CR[Critic]
    CR -->|if passed| SA[Safety Agent]
    SA -->|SafetyOutput| HC{Human Checkpoint}
    HC -->|Feedback| ED
    HC -->|Approved| PB[Publisher]
    PB -->|PublisherOutput| AN[Analyst]
    AN -->|AnalystOutput| MEM[Memory Layer]
    MEM -->|RAG context| SUP

    style HC fill:#FF8800
    style SA fill:#FF4444
```

### State Transition Diagram

The graph progresses through distinct state phases. Each phase is characterized by which artefact fields in GraphState are populated.

```mermaid
stateDiagram-v2
    [*] --> Empty: User demand received
    Empty --> Scouted: Scout completes
    Scouted --> Proposed: Topic Selector completes
    Proposed --> Researched: Researcher completes
    Researched --> Drafted: Writer completes
    Drafted --> Edited: Editor completes (pass 1)
    Edited --> Critiqued: Critic completes

    Critiqued --> Edited: Critic fail + iterations < 3
    Critiqued --> SafetyChecked: Critic pass
    SafetyChecked --> HumanReview: Safety pass
    SafetyChecked --> Edited: Safety revise + iterations < 2
    SafetyChecked --> HumanReview: Safety block

    HumanReview --> Edited: User feedback
    HumanReview --> Published: User approves
    Published --> Analysed: Analyst completes
    Analysed --> [*]: End

    Critiqued --> HumanReview: Iterations exhausted
```

**State field progression:**

| State | user_demand | scout_output | topic_proposal | research_brief | current_draft | critic_history | safety_report |
|-------|-------------|-------------|----------------|----------------|---------------|----------------|---------------|
| Empty | set | None | None | None | None | [] | None |
| Scouted | set | set | None | None | None | [] | None |
| Proposed | set | set | set | None | None | [] | None |
| Researched | set | set | set | set | None | [] | None |
| Drafted | set | set | set | set | set | [] | None |
| Critiqued | set | set | set | set | set (growing) | [] | None |
| SafetyChecked | set | set | set | set | set | [last] | set |
| HumanReview | set | set | set | set | set | [all] | set |
| Published | set | set | set | set | set | [all] | set |

### Per-Node Data Transformations

#### Trend & Mood Scout

**Input (reads from GraphState):** `user_demand`

**Processing:**
1. Extract topic keywords from `user_demand` (or use scheduled scan config)
2. Query X v2 API (keyword + semantic search, rate-limited, authenticated)
3. Query WeChat hot-search APIs (public lists, hourly)
4. Query Web/RSS feeds (on-demand)
5. Run sentiment analysis via Grok-4 + local NLP
6. Aggregate results, deduplicate, rank by momentum × sentiment

**Output (writes to GraphState):** `ScoutOutput` — trends list, mood_summary, data_freshness, source_coverage

**Side effects:** None (all external reads, no writes)

**Error handling:** If a source is unreachable, set `source_coverage[source] = False` and continue with available sources. If all sources fail, write `ScoutOutput` with empty trends and set `source_coverage` all False — Supervisor will route to human.

#### Topic Selector

**Input (reads from GraphState):** `user_demand`, `ScoutOutput`

**Processing:**
1. Filter and rank trends by relevance to `user_demand`
2. Score each topic: `virality_score` (momentum × volume), `mood_score` (sentiment alignment)
3. Calculate `engagement_proxy` based on historical performance of similar topics (from Chroma memory)
4. Rank top 3–5 topics

**Output (writes to GraphState):** `TopicProposal` — ranked topics with scores and sources

**Side effects:** None

#### Researcher

**Input (reads from GraphState):** `user_demand`, `TopicProposal`

**Processing:**
1. Select the top-ranked topic from `TopicProposal`
2. Query Chroma memory for relevant past content (RAG): style guide, past drafts, feedback history
3. Generate search queries for web sources
4. Collect facts, verify citations
5. Identify knowledge gaps

**Output (writes to GraphState):** `ResearchBrief` — key_facts, sources, citations, memory context, gaps

**Side effects:** None (reads from Chroma, does not write)

#### Writer

**Input (reads from GraphState):** `user_demand`, `TopicProposal`, `ResearchBrief`, `messages` (for conversation context)

**Processing:**
1. Compose draft in markdown using research brief + memory context
2. Generate platform-specific adaptations:
   - **Medium:** title, subtitle, tags
   - **WeChat:** title, summary (≤120 chars), hooks, censorship_safe flag
   - **X:** thread posts (≤280 chars each)
3. Attach all source citations
4. Calculate confidence score

**Output (writes to GraphState):** `WriterOutput` — draft_markdown, medium, wechat, x_thread, confidence_score, sources

**Side effects:** None

#### Editor / Refiner

**Input (reads from GraphState):** `WriterOutput` (or previous `EditorOutput`), `CriticOutput` (latest, from `critic_history`), `UserFeedback` (from `feedback_history`, if human review happened)

**Processing:**
1. If first pass: apply general editorial polish to draft
2. If re-editing after Critic: address specific `improvement_suggestions` from latest CriticOutput
3. If re-editing after Human feedback: apply user's `feedback_text` to `target_sections`
4. Track which sections were modified and why

**Output (writes to GraphState):** Overwrites `current_draft` with new `WriterOutput` (updated markdown), appends `EditorOutput` to draft history (if tracked separately)

**Side effects:** None

#### Quality Critic

**Input (reads from GraphState):** `current_draft` (WriterOutput), `ResearchBrief` (for citation verification)

**Processing:**
1. Evaluate draft against 7-dimension rubric:
   - Engagement Potential (25%): LLM judge + historical regression
   - Clarity & Readability (20%): Flesch-Kincaid + sentence variety
   - Emotional Resonance (20%): Sentiment arc analysis
   - Trend/Mood Alignment (15%): Cosine similarity to current hot posts
   - Factual Accuracy (10%): Citation verification against ResearchBrief
   - Platform Optimization (5%): Adaptation completeness check
   - Visual Synergy (5%): CLIP + prompt match (Phase 2; skipped in Phase 1)
2. Calculate weighted overall score
3. Determine pass/fail (threshold: overall ≥ 88)
4. Calculate delta from previous CriticOutput (if exists)

**Output (writes to GraphState):** Appends `CriticOutput` to `critic_history`

**Side effects:** None

#### Content Safety Agent (Phase 2)

**Input (reads from GraphState):** `current_draft`

**Processing:**
1. Run Grok-4 moderation prompt on full draft text
2. Run MiniMax safety tools as secondary check
3. If WeChat platform: run Zhipu GLM-5.1 + CN toxicity classifier for WeChat policy compliance
4. Aggregate flags, calculate risk_score
5. Determine recommended_action: approve / revise / block

**Output (writes to GraphState):** `SafetyOutput`

**Side effects:** None

#### Human Checkpoint

**Input (reads from GraphState):** `current_draft`, `safety_report` (if available), `critic_history` (latest critique)

**Processing:**
1. LangGraph `interrupt()` pauses execution
2. Construct `NotificationPayload` with draft summary and action options
3. Dispatch notification via configured channels (Telegram/Discord/Slack/email)
4. Wait for `Command(resume=...)` from user

**Output (writes to GraphState):** Appends `UserFeedback` to `feedback_history` (if feedback provided), or sets approval flag

**Side effects:** Push notification dispatch to external services

**Timeout behavior:** 30 min → first reminder, 60 min → second reminder + email, 120 min → final notification + auto-pause. No auto-publish.

#### Publisher Agent

**Input (reads from GraphState):** `current_draft`, platform selection from Supervisor

**Processing:**
1. Select target platform (single platform in Phase 1)
2. Format content per platform API requirements:
   - **Medium:** HTML conversion, tag submission, draft → publish
   - **WeChat:** OAuth token, rich-media article creation, image upload, submit
   - **X:** Thread stitching (post sequence), media attachment upload
3. Execute publish API call
4. Handle rate limits and API errors

**Output (writes to GraphState):** `PublisherOutput` — published_url, status, platform_response

**Side effects:** External API call to publishing platform. **Idempotency:** Check if content already published (by content_id) before re-publishing.

**Error handling:** On failure, retry once. On second failure, save to local `./drafts/` folder with full error report and set `status = "failed"`.

#### Performance Analyst (Phase 3)

**Input (reads from GraphState):** `PublisherOutput`

**Processing:**
1. Wait configured period (default 24 hours) after publish
2. Pull engagement metrics from platform APIs
3. Calculate delta vs. historical baseline (from Chroma memory)
4. Generate performance report with recommendations
5. Store metrics in Chroma for future regression model training

**Output (writes to GraphState):** `AnalystOutput`

**Side effects:** Writes engagement metrics to Chroma memory

### Memory Layer Data Flow

```mermaid
flowchart LR
    AN[Analyst] -->|metrics| CHR[Chroma]
    UF[User Feedback] -->|PII-redacted| CHR
    RI[Reference Images] -->|embeddings| CHR
    RS[Researcher] -->|reads RAG| CHR
    TS[Topic Selector] -->|reads history| CHR
    SUP[Supervisor] -->|reads style guide + metrics| CHR
    BK[Backup Cron] -->|daily snapshot| FS[Filesystem backup/]
```

**Write path:**
1. Agent produces output → PII redaction applied to feedback text
2. Text chunked via RecursiveCharacterTextSplitter (max 512 tokens)
3. Chunks embedded via `sentence-transformers/all-MiniLM-L6-v2` (384 dimensions)
4. Stored in Chroma collection `pred17ator_v{version}` with metadata (content_id, type, timestamp)

**Read path (RAG):**
1. Agent constructs `MemoryQuery` with query text
2. Chroma returns top-N results by cosine distance
3. Results injected into agent prompt as context

**Retention policy:**
- Feedback history & style references: indefinite
- Draft text: auto-archived after 90 days (configurable)
- Performance metrics: indefinite (used for regression model)

### Cycle Bound Enforcement Flow

```mermaid
flowchart TD
    AGENT[Agent Node] -->|output| SUP[Supervisor]
    SUP -->|check iteration_count| DEC{Cycle guard}
    DEC -->|count < max AND delta ≥ threshold| AGENT
    DEC -->|count ≥ max OR delta < threshold| EXHAUST[Exhaustion behavior]
    EXHAUST -->|editor_critic| HC[Escalate to Human with last-best draft]
    EXHAUST -->|researcher| BLOCK[Mark publish-blocked, surface to Human]
    EXHAUST -->|human_editor| PAUSE[Auto-pause, notify user]
    EXHAUST -->|safety| FORCE[Force block, route to Human]
```

**iteration_count management:**
- Stored in `GraphState.iteration_count` as `dict[str, int]`
- Incremented by Supervisor on every cycle re-entry
- Single-writer: only the Supervisor modifies this field
- Reset to 0 when a new content pipeline starts (new user_demand)

### Checkpoint & Recovery Flow

**When checkpoints are taken:**
- After every node completes (LangGraph automatic checkpointing)
- Before human interrupt (state saved so it can be resumed)
- After Supervisor routing decision (so crash recovery knows the next step)

**What is persisted:**
- All fields in GraphState (messages, artefacts, histories, routing_decision, iteration_count)
- LangGraph checkpoint metadata (thread_id, checkpoint_id, parent_checkpoint_id)

**What is NOT persisted (ephemeral):**
- Tool response cache
- Rendered prompt buffers
- In-flight LLM API futures
- UI connection state

**Recovery procedure:**
1. On crash, LangGraph loads the latest checkpoint for the thread_id
2. Supervisor reads `routing_decision` to determine which node was next
3. Graph resumes execution from that node
4. Side effects before the crash are assumed idempotent (per LangGraph best practices)

### Error & Fallback Data Flow

```mermaid
flowchart TD
    NODE[Agent Node] -->|Pydantic validation| PASS{Output valid?}
    PASS -->|Yes| NEXT[Next node via Supervisor]
    PASS -->|No| RETRY{Retry count < 3?}
    RETRY -->|Yes| FALLBACK[Try fallback LLM]
    FALLBACK --> NODE
    RETRY -->|No| ERROR[Write ErrorPayload]
    ERROR --> NOTIFY[Notify user]
    NOTIFY -->|recoverable| HC[Route to Human Checkpoint]
    NOTIFY -->|unrecoverable| END[End pipeline with error state]

    NODE -->|LLM rate limit| BACKOFF[Exponential backoff]
    BACKOFF --> FALLBACK2[Try next in fallback chain]
    FALLBACK2 --> NODE

    NODE -->|Tool failure| TOOL_ERR[Log + retry once]
    TOOL_ERR -->|still failing| ERROR
```

**Model fallback chain:** Grok-4 → Claude Opus → Zhipu GLM → MiniMax → DeepSeek
**High-stakes agents** (Critic, Safety, Supervisor LLM fallback) start at Claude Opus

### Notification Data Flow

```mermaid
sequenceDiagram
    participant G as Graph (interrupt)
    participant N as Notification Service
    participant T as Telegram
    participant D as Discord/Slack
    participant E as Email
    participant U as User
    participant S as Streamlit

    G->>N: NotificationPayload
    N->>T: Telegram message + inline keyboard
    N->>D: Discord/Slack message + action buttons
    N->>E: Email (fallback only)
    T->>U: Push notification
    U->>S: Click deep link → Streamlit review UI
    U->>G: Command(resume=feedback)
```

**Dispatch priority:**
1. Telegram (primary) — push with inline approve/reject buttons
2. Discord/Slack (secondary) — message with action buttons
3. Email (fallback) — plain text with link to Streamlit

**SLA:** Notification dispatched < 30 seconds after interrupt triggers.

### Analytics Feedback Loop (Phase 3)

After publishing, the closed-loop analytics flow:

1. **Publisher** writes `PublisherOutput` with `published_url` and timestamp
2. **Scheduler** triggers Analyst after configured delay (default 24h)
3. **Analyst** pulls metrics from platform APIs (views, likes, shares, comments)
4. **Analyst** queries Chroma for historical baseline metrics on similar content
5. **Analyst** calculates `delta_vs_baseline` and generates recommendations
6. **Analyst** writes `AnalystOutput` to GraphState
7. **Analyst** writes engagement metrics to Chroma (for future regression model)
8. **Supervisor** reads updated metrics on next content cycle → adjusts routing (e.g., if WeChat consistently underperforms, flag for human review)

This closes the loop: past performance informs future content decisions.

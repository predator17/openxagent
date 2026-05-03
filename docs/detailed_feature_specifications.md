<!-- Doc version: 1.0 · Last updated: 2026-05-03 · Status: Implementation-ready (Phase 1) -->

### Introduction & Scope

This document expands each of the 7 core requirements from the PRD into detailed feature specifications with edge cases, business rules, and testable acceptance criteria.

**Phase assignments:**
- Phase 1: REQ-01, REQ-02, REQ-04, REQ-05 (text pipeline)
- Phase 2: REQ-03, REQ-04 (visual extension), REQ-06 (safety)
- Phase 3: REQ-06 (analytics), REQ-07 (advanced scanning)

### Feature Dependency Map

```mermaid
graph TD
    REQ07[REQ-07: Trend Scanning] --> REQ01[REQ-01: Topic Selection]
    REQ01 --> REQ02[REQ-02: Writing]
    REQ07 --> REQ02
    REQ02 --> REQ04[REQ-04: Quality Refinement]
    REQ04 --> REQ03[REQ-03: Visual Assets]
    REQ03 --> SAFETY[Safety Gate]
    REQ04 --> SAFETY
    SAFETY --> REQ05[REQ-05: Human Feedback]
    REQ05 --> PUB[Publishing]
    REQ06[REQ-06: Analytics] --> REQ07
```

---

## REQ-01: Topic Selection

### Description
Automated, data-driven topic proposals based on real-time trends and public moods. The user provides a natural-language demand (or the system runs a scheduled scan), and receives ranked topic proposals with virality and mood scores.

### User Stories Covered
- US-01: "next topic on AI agents for WeChat" → 3 ranked proposals within 60 seconds

### Business Rules
1. Proposals must be derived from real trend data (not fabricated by the LLM)
2. Each proposal must include at least one trend source citation
3. Virality score is calculated from momentum × volume (not subjective)
4. Mood score reflects current public sentiment alignment
5. Engagement proxy is calculated from historical performance of similar topics in Chroma memory
6. If no trend data is available, the system must inform the user (not generate generic topics)

### Detailed Acceptance Criteria

| AC ID | Criterion | Testable Condition |
|-------|-----------|-------------------|
| AC-01-01 | 3 proposals returned | `len(TopicProposal.topics) >= 3` |
| AC-01-02 | Each proposal has virality_score | Every TopicEntry has `virality_score` in [0.0, 1.0] |
| AC-01-03 | Each proposal has mood_score | Every TopicEntry has `mood_score` in [0.0, 1.0] |
| AC-01-04 | Trend sources cited | Every TopicEntry has `len(trend_sources) >= 1` |
| AC-01-05 | Proposals are ranked | TopicEntry.rank is 1, 2, 3 (or higher) in order |
| AC-01-06 | Latency < 60s | Wall-clock time from user_demand to TopicProposal < 60s |
| AC-01-07 | Engagement proxy provided | Every TopicEntry has `engagement_proxy > 0` |

### Edge Cases & Error Scenarios

| Scenario | Expected Behavior |
|----------|------------------|
| All trend sources unreachable | ScoutOutput.source_coverage all False → Supervisor routes to Human with "no trend data available" message |
| User demand is vague ("write something") | System picks top trends by momentum regardless of topic relevance |
| User demand is in Chinese | Scout searches Chinese-language sources; Topic Selector generates Chinese proposals |
| No historical data for engagement proxy | Engagement proxy set to 1.0 (baseline) with note "no historical data" |
| Trend data is stale (>24h old) | Warning flag on ScoutOutput; user notified that data may be outdated |

### Dependencies
- REQ-07 (Trend Scanning) provides the data
- Chroma memory (historical performance for engagement proxy)
- Supervisor (routing to Scout then Topic Selector)

### Phase Assignment: Phase 1
### Priority: High

---

## REQ-02: Writing Stories/Articles

### Description
Generate full drafts tailored to each target platform in the user's voice. The system produces a single markdown draft with platform-specific adaptations (Medium, WeChat, X) in a single WriterOutput.

### User Stories Covered
- US-02 (partial): Draft generation before revision

### Business Rules
1. Draft must be in the user's established voice (learned from Chroma memory of past content)
2. All factual claims must be cited from the ResearchBrief
3. Platform adaptations are generated simultaneously (not sequentially)
4. WeChat adaptation must include censorship_safe self-assessment
5. X thread posts must each be ≤ 280 characters
6. Writer confidence_score reflects overall draft quality self-assessment

### Detailed Acceptance Criteria

| AC ID | Criterion | Testable Condition |
|-------|-----------|-------------------|
| AC-02-01 | Draft is non-empty markdown | `len(draft_markdown) > 100` |
| AC-02-02 | Medium adaptation complete | MediumAdaptation has title, subtitle, tags |
| AC-02-03 | WeChat adaptation complete | WeChatAdaptation has title, summary (≤120 chars), hooks |
| AC-02-04 | X thread complete | Each post in thread_posts ≤ 280 chars |
| AC-02-05 | Sources cited | `len(sources) >= 1` |
| AC-02-06 | Confidence score set | `0.0 <= confidence_score <= 1.0` |
| AC-02-07 | WeChat summary length | `len(wechat.summary) <= 120` |

### Edge Cases & Error Scenarios

| Scenario | Expected Behavior |
|----------|------------------|
| No memory context (first run) | Writer uses default style; note in confidence_score that no voice data was available |
| ResearchBrief has knowledge gaps | Writer notes gaps in draft and sets lower confidence_score |
| Platform is WeChat and content touches sensitive topic | WeChatAdaptation.censorship_safe = False; Writer flags for human review |
| Draft exceeds max_tokens | Writer truncates gracefully and adds "[continued]" marker |
| LLM returns invalid markdown | Pydantic validation fails → retry with fallback LLM (up to 3 times) |

### Dependencies
- REQ-01 (Topic Selection) provides the topic
- Researcher provides the ResearchBrief
- Chroma memory (user's voice/style)
- REQ-07 (Trend context for alignment)

### Phase Assignment: Phase 1
### Priority: High

---

## REQ-03: Creating Images and Videos

### Description
Generate visual assets with strict style consistency driven by reference images. Users upload reference images once; all future generations maintain character/palette consistency.

### User Stories Covered
- US-03: Style consistency ≥ 0.85 CLIP cosine from 5 reference images

### Business Rules
1. Reference images are stored as embeddings in Chroma (not raw files in generation prompts)
2. Style consistency is measured by CLIP cosine similarity (primary) + independent VLM (secondary)
3. Generator self-evaluation is NOT used (circularity risk)
4. Generated images pass through the style checker before being added to VisualOutput
5. Video generation is optional and falls back to cached reference images if provider is unavailable

### Detailed Acceptance Criteria

| AC ID | Criterion | Testable Condition |
|-------|-----------|-------------------|
| AC-03-01 | Reference images accepted | System stores 5 reference image embeddings in Chroma |
| AC-03-02 | Style consistency ≥ 0.85 | CLIP cosine similarity between generated and reference ≥ 0.85 |
| AC-03-03 | VLM secondary check passes | Independent VLM score ≥ 70/100 |
| AC-03-04 | Multiple images generated | VisualOutput.images has ≥ 3 entries |
| AC-03-05 | Video asset optional | VisualOutput.video_asset is None if provider unavailable |

### Edge Cases & Error Scenarios

| Scenario | Expected Behavior |
|----------|------------------|
| Grok Imagine unavailable | Fallback to MiniMax; if both fail, generate text-only piece |
| CLIP score < 0.85 on generated image | Discard and regenerate (max 3 attempts); if still fails, include with warning |
| Reference images deleted from Chroma | System prompts user to re-upload before generating visuals |
| Video generation timeout (>6 min) | Cancel generation, include only images, note in VisualOutput |
| Content is text-only (no visual needed) | Visual Artist node skipped by Supervisor routing |

### Dependencies
- Chroma memory (reference image embeddings)
- Grok Imagine API (primary image generation)
- MiniMax API (fallback video generation)
- CLIP similarity checker tool

### Phase Assignment: Phase 2
### Priority: High (Phase 2)

---

## REQ-04: Refine Quality

### Description
Multi-stage editing with iterative Critic feedback and human-in-the-loop approval. The Editor↔Critic loop runs up to 3 times with delta thresholds, then escalates to human review.

### User Stories Covered
- US-02 (primary): Partial re-generation with preserved trace

### Business Rules
1. Editor↔Critic cycle is bounded: max 3 iterations OR delta < 5%
2. Each Critic pass produces a full 7-dimension rubric score
3. Overall pass threshold: weighted score ≥ 88/100
4. Critic scores are append-only in `critic_history` (full audit trail)
5. Editor must address each improvement suggestion from Critic
6. Human can provide feedback at any checkpoint (max 5 rounds)

### Detailed Acceptance Criteria

| AC ID | Criterion | Testable Condition |
|-------|-----------|-------------------|
| AC-04-01 | Cycle terminates | `iteration_count["editor_critic"] <= 3` |
| AC-04-02 | Delta tracked | Each CriticOutput has `delta_from_previous` (except first pass) |
| AC-04-03 | Audit trail preserved | `len(critic_history) >= 1` after any editing |
| AC-04-04 | Editor addresses suggestions | EditorOutput.edit_rationale references Critic suggestions |
| AC-04-05 | Exhaustion escalates | When count=3 or delta<5%, Supervisor routes to Human |
| AC-04-06 | Partial re-gen works | US-02: only specified sections change, others unchanged |

### Edge Cases & Error Scenarios

| Scenario | Expected Behavior |
|----------|------------------|
| Critic always returns passed=False | After 3 iterations, escalate to Human with last-best draft + critique trail |
| Critic score oscillates (85, 90, 87) | Delta check fails on third pass (87-90 = -3 < 5%), escalate to Human |
| User provides contradictory feedback | Editor applies feedback as-is; if contradictions, note in edit_rationale |
| Editor makes draft worse (score drops) | Critic detects negative delta; Supervisor routes to Human instead of continuing |
| Factual accuracy flag from Critic | Trigger researcher re-invoke (max 2 times) |

### Dependencies
- Writer (initial draft)
- Quality Critic (rubric evaluation)
- Researcher (re-invoke for citation fixes)
- Supervisor (routing and cycle bound enforcement)

### Phase Assignment: Phase 1
### Priority: High

---

## REQ-05: Handle Demands & Feedback

### Description
Conversational refinement via natural language. Users interact with the system through a Streamlit chat interface, providing demands, feedback, and approval/rejection.

### User Stories Covered
- US-02: "make section 2 more personal + add WeChat hook"
- US-04: Notification SLA < 30 seconds

### Business Rules
1. All user input passes through the input sanitizer (prompt injection defense)
2. Natural language feedback is parsed into structured UserFeedback (feedback_type, target_sections)
3. Human checkpoint uses LangGraph interrupt + push notification
4. Timeout behavior: auto-pause with escalating notifications (30/60/120 min)
5. No content is ever published without explicit human approval
6. WeChat drafts ALWAYS require explicit approval (never auto-approved)

### Detailed Acceptance Criteria

| AC ID | Criterion | Testable Condition |
|-------|-----------|-------------------|
| AC-05-01 | Input sanitized | All user input passes through InputSanitizer before processing |
| AC-05-02 | Feedback parsed | UserFeedback has correct feedback_type and target_sections |
| AC-05-03 | Notification SLA | Notification dispatched < 30s after interrupt |
| AC-05-04 | No auto-publish | No content published without Command(resume=True) |
| AC-05-05 | Timeout escalation | 30 min → notify, 60 min → notify + email, 120 min → final + auto-pause |
| AC-05-06 | Feedback trace | All feedback stored in feedback_history with timestamps |

### Edge Cases & Error Scenarios

| Scenario | Expected Behavior |
|----------|------------------|
| User sends prompt injection attempt | Input sanitizer detects and filters; user receives "input filtered" message |
| User feedback is ambiguous | Supervisor LLM fallback parses intent; if still ambiguous, ask for clarification |
| User approves with modifications | "Approve but change the title" → system applies changes, then publishes |
| Notification channel unavailable | Fallback to next channel in priority list (Telegram → Discord → Email) |
| User is offline for > 2 hours | Pipeline auto-paused; user notified on next login via Streamlit |

### Dependencies
- Supervisor (routing and interrupt handling)
- LangGraph checkpointing (resume capability)
- Notification service (Telegram/Discord/Slack/email)
- Streamlit frontend (chat interface)

### Phase Assignment: Phase 1
### Priority: High

---

## REQ-06: Provide Feedback & Insights

### Description
Two-part feature: (1) AI Critic scores during the content creation pipeline, (2) post-publish performance analytics. Critic is Phase 1; Analytics is Phase 3.

### User Stories Covered
- US-05: Automated performance report within 24 hours (Phase 3)

### Business Rules

**Quality Critic (Phase 1):**
1. 7-dimension weighted rubric (see PRD §Quality Critic Rubric)
2. Scores are structured JSON (CriticOutput model)
3. Spearman correlation ≥ 0.7 vs. human ratings (regression gate)
4. Factual accuracy dimension checks citations against ResearchBrief

**Performance Analyst (Phase 3):**
5. Engagement metrics pulled from platform APIs after 24 hours
6. Delta calculated vs. historical baseline from Chroma memory
7. Recommendations are actionable (specific, not generic)
8. Metrics feed back into Chroma for future regression model

### Detailed Acceptance Criteria

| AC ID | Criterion | Testable Condition |
|-------|-----------|-------------------|
| AC-06-01 | 7 dimensions scored | `len(CriticOutput.dimension_scores) == 7` |
| AC-06-02 | Overall score weighted | Weighted sum matches overall_score within rounding |
| AC-06-03 | Pass/fail threshold | `CriticOutput.passed == (overall_score >= 88)` |
| AC-06-04 | Citations checked | `CriticOutput.factual_citations_checked == True` |
| AC-06-05 | Regression gate | Spearman ≥ 0.7 on golden dataset |

### Edge Cases & Error Scenarios

| Scenario | Expected Behavior |
|----------|------------------|
| Draft has no citations | Factual accuracy dimension scores 0; Critic flags for researcher re-invoke |
| Rubric dimension not applicable (e.g., Visual Synergy in Phase 1) | Default score of 85 applied with note "not evaluated in this phase" |
| Platform API rate limit prevents metric pull | Retry with exponential backoff; report "metrics pending" if still failing after 3 attempts |
| No historical baseline for new platform | Analyst sets delta to 0 with note "first piece on this platform" |

### Dependencies
- Critic: Writer output, ResearchBrief, trend context
- Analyst: Publisher output, platform API access, Chroma memory

### Phase Assignment: Critic = Phase 1, Analyst = Phase 3
### Priority: High (Critic), Medium (Analyst)

---

## REQ-07: Track Trending & Public Moods

### Description
Continuous social/web listening and sentiment analysis. The Scout agent collects trend data from multiple sources on a scheduled or on-demand basis.

### User Stories Covered
- US-01 (provides data for topic selection)

### Business Rules
1. Only use official APIs and public data sources (no unauthorized scraping)
2. Raw posts are NOT stored — only aggregated trend data and sentiment scores
3. Each source has its own rate limit and legal/TOS handling (see PRD §Trend/Mood Scanning)
4. Sentiment analysis uses Grok-4 + local NLP
5. Data freshness is tracked in ScoutOutput.data_freshness

### Detailed Acceptance Criteria

| AC ID | Criterion | Testable Condition |
|-------|-----------|-------------------|
| AC-07-01 | Sources queried | ScoutOutput.source_coverage has entries for all configured sources |
| AC-07-02 | Trends are real | Each TrendItem has source and URL (not fabricated) |
| AC-07-03 | Sentiment scored | Each TrendItem has sentiment in [-1.0, 1.0] |
| AC-07-04 | No raw storage | No raw social media posts stored in Chroma (only aggregated data) |
| AC-07-05 | Freshness tracked | ScoutOutput.data_freshness within last hour for scheduled scans |

### Edge Cases & Error Scenarios

| Scenario | Expected Behavior |
|----------|------------------|
| X API rate limit hit | Skip X source; set source_coverage["X"] = False; continue with other sources |
| WeChat hot-search returns no results | Log warning; proceed with other sources |
| Sentiment model disagrees with LLM | Use LLM sentiment as primary (more nuanced); local NLP as validation |
| Scheduled scan runs during active content creation | Scout runs independently; does not block active pipeline |

### Dependencies
- External APIs (X v2, WeChat, Web search, RSS)
- Grok-4 (sentiment analysis)

### Phase Assignment: Phase 1 (basic), Phase 3 (advanced scheduled scanning)
### Priority: High

---

### Cross-Cutting Features

#### Notification System

**Applies to:** REQ-05 (human checkpoint), REQ-06 (performance reports), system alerts

**Channels:** Telegram (primary), Discord/Slack (secondary), Email (fallback)

**Implementation:** `tools/notification_dispatch.py` — takes NotificationPayload, dispatches to configured channels.

**Business rules:**
- Each notification has a type, priority, and set of actions
- High-priority notifications go to all configured channels
- Normal-priority notifications go to primary channel only
- Notifications include deep link back to Streamlit (thread_id)

#### Memory & RAG System

**Applies to:** All REQs (shared Chroma instance)

**Implementation:** Chroma with all-MiniLM-L6-v2 embeddings, RecursiveCharacterTextSplitter chunking

**Business rules:**
- Write: PII redaction before storage
- Read: RAG query returns top-N results by cosine similarity
- Retention: feedback/style indefinite, drafts 90 days
- Migration: to Pinecone documented, triggered at >30 daily runs

#### Model Routing

**Applies to:** All REQs (LLM model selection per agent)

**Implementation:** `config/routing-v1.0.yaml`

**Business rules:**
- High-stakes agents (Critic, Safety, Supervisor LLM fallback) use Claude Opus
- Cost-efficient agents (Writer, Editor) use Grok-4
- WeChat-specific tasks use Zhipu GLM
- Fallback chain on failure: Grok-4 → Claude Opus → Zhipu GLM → MiniMax → DeepSeek

### Priority Matrix

| Feature | Phase 1 (Must Have) | Phase 2 (Should Have) | Phase 3 (Nice to Have) |
|---------|--------------------|-----------------------|------------------------|
| REQ-01: Topic Selection | Full | - | - |
| REQ-02: Writing | Single platform | Multi-platform | - |
| REQ-03: Visual Assets | - | Full | - |
| REQ-04: Quality Refinement | Full (text) | Visual synergy dimension | - |
| REQ-05: Human Feedback | Full | - | - |
| REQ-06: Quality Critic | Full | Safety Agent | Performance Analyst |
| REQ-07: Trend Scanning | On-demand | - | Scheduled + advanced |
| Notification System | Telegram/Email | Discord/Slack | - |
| Memory & RAG | Chroma | - | Pinecone migration |
| Model Routing | OpenRouter + LiteLLM | - | K8s scaling |

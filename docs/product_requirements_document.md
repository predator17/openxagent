<!-- Doc version: 1.4 · Last updated: 2026-05-05 · Status: Implementation-ready (Phase 1) -->
<!-- v1.4 changelog: (a) RoutingDecision.next_node Literal now includes "scout" and "topic" (was missing); (b) SafetyFlag.category narrowed to a 7-value Literal (PRD-frozen); (c) WeChat publish gate authoritatively assigned to SafetyOutput.wechat_policy_safe — WriterOutput.wechat.censorship_safe is retained as an advisory Writer hint; (d) Phase 1 explicitly includes the Supervisor; (e) GraphState becomes TypedDict(total=False); (f) RoutingDecision.re_invoke_nodes uses default_factory=list; (g) HLD Mermaid labels containing "/" are quoted; (h) NFR latency adds the no-video p50 budget; (i) Pre-Supervisor Injection Guard added to the HLD Mermaid. See Doc #7 §3 (StrictModel/VersionedModel) for the strict-mode wrappers used by every code block below. -->

### Executive Summary & Vision
pred17ator (code name) is a self-hosted, multi-agent system that automates the full content creation pipeline for a solo creator. It ingests natural-language demands or scheduled trend scans, produces platform-optimized articles/stories with consistent visual assets, supports iterative human feedback, publishes to Medium/WeChat/X, and closes the loop with performance analytics.

The system is built entirely on open-source tools (LangGraph + LangGraph Studio), uses only the user-approved LLM providers (Zhipu GLM, DeepSeek, MiniMax and Grok, Claude Opus, Gemini via OpenRouter), and runs with zero execution limits on local or VPS infrastructure.

Requirements-to-Agents Mapping Table (New – Explicit Traceability)

| Requirement | Agent(s) Responsible | Key Mechanism |
|-------------|----------------------|---------------|
| 1. Topic Selection | Trend & Mood Scout + Topic Selector | Real-time data sources + ranking |
| 2. Writing Stories/Articles | Researcher + Writer | RAG over memory + platform adaptations |
| 3. Creating Images/Videos | Visual Artist | Grok Imagine with reference images |
| 4. Refine Quality | Editor/Refiner + Quality Critic | Iterative loops + rubric scoring |
| 5. Handle Demands/Feedback | Supervisor + Human Checkpoint | Natural-language interrupts |
| 6. Provide Feedback & Insights | Quality Critic + Performance Analyst | Structured rubric + post-publish analytics |
| 7. Track Trending & Public Moods | Trend & Mood Scout | Scheduled + on-demand listening |

### Original 7 Requirements (Explicitly Enumerated)
1. **Topic Selection** – Automated, data-driven proposals based on real-time trends and moods.
2. **Writing Stories/Articles** – Generate full drafts tailored to each platform in the user’s voice.
3. **Creating Images and Videos** – Generate assets with strict visual-style consistency (reference-image driven).
4. **Refine Quality** – Multi-stage editing with human-in-the-loop approval.
5. **Handle Demands & Feedback** – Conversational refinement via natural language.
6. **Provide Feedback & Insights** – AI critic scores + post-publish analytics.
7. **Track Latest Trending & Public Moods** – Continuous social/web listening and sentiment analysis.

All 7 are directly mapped to specific agents/mechanisms in §High-Level Architecture and §Data Models & Schemas.

### User Stories & Acceptance Criteria (New – Actionable)
**US-01** As a user, I can say “next topic on AI agents for WeChat” and receive 3 ranked topic proposals with virality/mood scores within 60 seconds.
**Acceptance:** Proposals include trend source citations and projected engagement proxy.

**US-02** As a user, I can review a draft + images/video and reply “make section 2 more personal + add WeChat hook” and receive only the revised section regenerated.
**Acceptance:** Partial re-generation, full trace preserved.

**US-03** As a user, I can upload 5 reference images once and all future visual assets maintain exact character/palette consistency.
**Acceptance:** Style similarity score ≥ **0.85** CLIP cosine on automated check (calibrated threshold; see §Evaluation Strategy).

**US-04** As a user, I receive social network notification when human review is required.
**Acceptance:** SLA < 30 seconds after checkpoint.

**US-05** As a user, after publishing I receive automated performance report within 24 hours.
**Acceptance:** Report includes engagement deltas vs. historical baseline.

### High-Level Architecture (LangGraph Stateful Graph)
The system is a directed graph with explicit cycles, conditional routing, and human interrupts.

```mermaid
graph TD
    User["User Demand / Chat"] --> Guard["Prompt-Injection Guard"]
    Guard --> Supervisor["Supervisor / Orchestrator"]
    Supervisor --> Scout["Trend & Mood Scout"]
    Scout --> Topic["Topic Selector"]
    Topic --> Researcher["Researcher"]
    Researcher --> Writer["Writer"]
    Writer --> Visual["Visual Artist"]
    Visual --> Editor["Editor / Refiner"]

    %% Iterative feedback loop between Editor and Critic
    Editor <--> Critic["Quality Critic"]

    Critic --> Safety["Content Safety Agent"]
    Safety --> Human{"Human Review Checkpoint"}
    Human -->|Feedback| Editor
    Human -->|Approved| Publisher["Publisher Agent"]
    Publisher --> Analyst["Performance Analyst"]
    Analyst --> Memory["Shared Memory Layer"]
    Memory --> Supervisor
    Supervisor -.->|"Crash / Re-route"| Checkpoint["LangGraph Persistent Checkpoint"]

    style Safety fill:#FF4444,stroke:#FF4444
    style Guard fill:#FFC857,stroke:#FFC857
```

> **Logical view.** The arrows above represent the *logical* happy-path flow. The implementation realises the same edge set as a hub-and-spoke graph in which the **Supervisor** is the sole router (see HLD §5.2 for the isomorphic `StateGraph` rendering). The pre-Supervisor **Prompt-Injection Guard** is mandatory and runs before any user input reaches the Supervisor (see §Security & Prompt-Injection Defense).

> **All cycles have explicit termination conditions** (see §Cycle Bounds): max 3 iterations OR Critic score improvement < 5 points (absolute, on the 0–100 score scale) OR user approval / explicit human escalation.

### Cycle Bounds (Normative)
Every cycle in the graph is bounded; iteration counters are persisted in `GraphState.iteration_count` (see §Data Models & Schemas) and checked by the Supervisor on every transition.

| Cycle | Trigger | Guard | Exhaustion Behavior |
|-------|---------|-------|---------------------|
| Editor ↔ Critic | Critic score < target OR rubric fail | `iteration_count["editor_critic"] ≤ 3` AND ΔCritic ≥ 5 points (absolute, 0–100 scale) per pass | Escalate to Human Checkpoint with last-best draft + critique trail |
| Researcher re-invoke | Critic flags `factual_accuracy < 100%` OR Editor requests citation fix | `iteration_count["researcher"] ≤ 2` | Mark draft `publish-blocked`; surface to Human with missing-citations report |
| Human ↔ Editor | User feedback after checkpoint | `iteration_count["human_editor"] ≤ 5` (configurable) | Auto-pause; Supervisor notifies user; no auto-publish |
| Safety re-run | Safety `recommended_action == "revise"` | `iteration_count["safety"] ≤ 2` | Force `recommended_action = "block"`; route to Human |

### Prompt Strategy & Library
- Directory: `/prompts/` (Git-tracked, YAML + Jinja2 templates)
- Versioning: `prompts/v1.0/` with `CHANGELOG-prompts.md`
- All agent prompts loaded at runtime via `PromptTemplate.from_yaml()`
- No hard-coded strings anywhere in code.

### Agent Tool Registry
Separate `tools/registry.py` defines typed contracts for:
- X semantic/keyword search
- Grok Imagine (reference-image payload)
- Medium/WeChat/X publishing adapters
- Content Safety moderation
- CLIP similarity checker
All tools are Pydantic-validated and mockable for tests.

### Memory Layer – Full Specification
- **Backend**: Chroma (local MVP default, `sentence-transformers/all-MiniLM-L6-v2` embedding model, 384 dimensions).
- **Chunking Strategy**: Draft text split by semantic paragraphs (max 512 tokens per chunk) using LangChain RecursiveCharacterTextSplitter.
- **Retention / TTL Policy**: Feedback history & style references retained indefinitely; old drafts auto-archived after 90 days (configurable).
- **Schema Migration**: Versioned collection names (`pred17ator_v{version}_{field}`); automated migration script on startup.
- **PII Handling**: Automatic redaction of any personally identifiable information in `user_feedback_history` before storage (using local regex + Grok-4 moderation prompt).
- **Backup / Restore**: Daily cron snapshot (`./backups/chroma_YYYYMMDD.tar.gz`); one-command restore (`chroma restore --backup backups/xxx.tar.gz`); weekly full JSON export to `./backups/json/`; on-demand JSON export of all feedback/style history.
- **Migration Path to Pinecone**: Documented in `docs/migration-pinecone.md` (zero-downtime export/import via JSON dump).

### Supervisor Design – Deterministic Router
Supervisor is **deterministic by default** (rule engine in YAML) with LLM fallback only for ambiguous interrupts.

**RoutingDecision Pydantic Model** (versioned in `config/routing-v1.0.yaml`):
```python
class RoutingDecision(BaseModel):
    # See Doc #7 §3 — in code, this model is wrapped as `VersionedModel`/`StrictModel`.
    next_node: Literal[
        "scout", "topic",                                       # Phase 1+ early stages
        "researcher", "writer", "visual", "editor", "critic",
        "safety", "publisher", "analyst", "human", "end",
    ]
    reason: str
    max_iterations_remaining: int
    re_invoke_nodes: list[str] = Field(default_factory=list)   # e.g., ["researcher"] for fact-fix
```

Rules are loaded at runtime; infinite re-routing is prevented by `iteration_count` guard (max 3 per cycle).

### Evaluation Strategy for Critic & Safety Agent
- **Golden Dataset**: 50 human-labeled pieces (quality scores + safety labels) stored in `eval/golden_dataset.json`.
- **Critic Calibration**: Spearman correlation target ≥ 0.7 vs. human ratings.
- **Regression Gate**: On model upgrade, run golden set; if correlation drops below 0.7, block rollout and alert.
- **Safety Agent**: Precision/recall target ≥ 0.95 on red-team set (100 adversarial examples).
- **Style Consistency Scorer** (authoritative; supersedes the `0.92` figure used in earlier drafts): primary metric is CLIP cosine similarity with a **calibrated threshold of 0.85** on held-out good/bad reference pairs; secondary scorer is an **independent VLM** (local LLaVA or Grok-4 vision). No generator self-evaluation. The calibration set and script live in `eval/style_calibration/`.

### Non-Functional Requirements & Cost Model
**Realistic Latency** (authoritative; supersedes the flat `≤ 8 min` figure in earlier drafts):
- **Committed NFR**: Full cycle (demand → publish, excluding human review wait) **≤ 45 minutes** at p50.
- **Stretch goal**: Text + 3 images + 1 short video **≤ 8 minutes** (video generation alone is 2–6 min per clip; achievable only when video provider queue is empty).

**Per-Piece Cost Model (LiteLLM tracked)**:

| Component       | Avg. Cost | Notes |
|-----------------|-----------|-------|
| LLM calls (text) | $0.80     | Grok-4 + DeepSeek tiering |
| Images (3)      | $1.20     | Grok Imagine |
| Video (1 short) | $4–8      | Grok Imagine / MiniMax fallback |
| **Total**       | **$6–12** | Hard cap $20 per campaign enforced |

### Security & Prompt-Injection Defense
**Rephrased Claim**: “No persistent storage of user content outside user-controlled infrastructure; all model inference uses third-party APIs under their respective DPAs.”

**Prompt-Injection Defense Layer** (new pre-Supervisor guard):
- Input sanitization + guardrails (Llama-Guard style prompt + regex blocklist).
- Tool-call validation (only whitelisted tools allowed).
- Scout output is sanitized before feeding downstream agents.

### WeChat Policy Engine
- **Authoritative WeChat publish gate.** `SafetyOutput.wechat_policy_safe: bool` (Safety-Agent-owned; see §Data Models & Schemas / `SafetyOutput`). The Publisher MUST refuse to publish to WeChat unless `wechat_policy_safe == True`.
- **Writer hint (advisory).** `WriterOutput.wechat.censorship_safe: bool` is authored by the Writer as an *advisory* hint to surface its own self-assessment of likely WeChat-policy compliance. It NEVER substitutes for the Safety-Agent gate above; in case of disagreement the Safety-Agent value wins. (Renaming this field to `wechat_policy_hint` is tracked as a non-breaking deprecation in Doc #7 §6 / Doc #10 ADR-0027.)
- Produced by: deterministic rule set (YAML) + Mandarin-specific moderation model (Zhipu GLM-5.1 (primary) + local CN toxicity classifier (hybrid keyword rule pack + local fine-tuned model; ADR-0022)).
- Rule set versioned and updated quarterly.

### Observability
- **PII redaction** before Langfuse export.
- **Trace sampling** (10% in production).
- **Cost attribution** via LiteLLM tags in every trace.
- Replay capability from any checkpoint.

### Testing Strategy
**Test Pyramid**:
- **Unit**: Every Pydantic schema + node function (mocked LLM via LangChain fake + VCR.py).
- **Contract**: Graph edge tests.
- **Integration**: Frozen-LLM replay tests.
- **E2E**: Smoke test on Phase 1 happy path + red-team safety tests.
Implemented with pytest + LangGraph test harness.

### Data Models & Schemas
All inter-agent communication uses Pydantic v2 models.

**WriterOutput (example – strict):**
```python
from pydantic import BaseModel
class MediumAdaptation(BaseModel):
    title: str
    subtitle: str
    tags: list[str]
    canonical_url: str | None

class WeChatAdaptation(BaseModel):
    title: str
    summary: str
    wechat_friendly_hooks: list[str]
    censorship_safe: bool   # Writer-authored advisory hint only (§WeChat Policy Engine);
                            # the authoritative publish gate is SafetyOutput.wechat_policy_safe.

class XThreadAdaptation(BaseModel):
    thread_posts: list[str]
    media_attachments: list[str] = []   # may be empty when no visuals are attached

class WriterOutput(BaseModel):
    draft_markdown: str
    medium: MediumAdaptation
    wechat: WeChatAdaptation
    x_thread: XThreadAdaptation
    confidence_score: float
    sources: list[str]
```

Similar strict models exist for every node output (CriticOutput, VisualOutput, SafetyOutput, etc.).

**GraphState (LangGraph global state — authoritative contract):**
```python
from typing import Annotated, TypedDict
from operator import add
from langchain_core.messages import BaseMessage
from langgraph.graph.message import add_messages

class GraphState(TypedDict, total=False):   # total=False: keys are populated incrementally by LangGraph nodes
    # --- Conversation & user intent (checkpointed) ---
    messages: Annotated[list[BaseMessage], add_messages]
    user_demand: str | None

    # --- Current artefacts (checkpointed; overwritten per pass) ---
    topic_proposal: TopicProposal | None
    research_brief: ResearchBrief | None
    current_draft: WriterOutput | None
    visual_assets: VisualOutput | None
    safety_report: SafetyOutput | None

    # --- Append-only histories (checkpointed; reducer = list concat) ---
    critic_history: Annotated[list["CriticOutput"], add]
    feedback_history: Annotated[list["UserFeedback"], add]

    # --- Routing & cycle control (checkpointed) ---
    routing_decision: "RoutingDecision | None"
    iteration_count: dict[str, int]   # keys: "editor_critic", "researcher", "human_editor", "safety"

    # --- Ephemeral (NOT checkpointed; rebuilt on resume) ---
    # tool_cache, prompt_render_buffer, in-flight LLM futures — stored in a separate
    # `EphemeralState` object outside the LangGraph checkpointer.
```
Reducer notes:
- `messages`, `critic_history`, `feedback_history` use append reducers; everything else is overwrite-on-write.
- `iteration_count` is overwrite-on-write but mutated only by the Supervisor (single writer) to avoid races.
- Persistence: LangGraph SqliteSaver (MVP) / Postgres (prod). Ephemeral fields are explicitly excluded from the checkpoint schema.

**SafetyOutput (Content Safety Agent):**
```python
class SafetyFlag(BaseModel):
    category: Literal[
        "toxicity", "bias", "policy_risk", "misinformation",
        "wechat_policy", "pii_leak", "prompt_injection",
    ]   # PRD-frozen; the last three categories are Phase-2+ scope.
    severity: Literal["low", "medium", "high"]
    description: str
    source_text_snippet: str

class SafetyOutput(BaseModel):
    passed: bool
    risk_score: float  # 0.0–1.0, threshold configurable (default 0.7)
    flags: list[SafetyFlag]
    wechat_policy_safe: bool
    recommended_action: Literal["approve", "revise", "block"]
```

**Memory Layer Schema (Vector DB):**
- Key: `content_id`
- Fields:
  - `draft_text` — chunked per §Memory Layer – Full Specification
  - `visual_references` — image embeddings
  - `performance_metrics` — platform engagement deltas
  - `user_feedback_history` — **PII-redacted before storage** (see §Memory Layer – Full Specification)
  - `style_keywords`

### Core Mechanisms
- **Style Consistency:** Reference images embedded via the user-selected diffusion model's reference-image API + style keyword lock. Default provider: Google Imagen 3 (ADR-0035).
- **Model Routing:** Configurable YAML file (e.g., `we_chat_draft: "zhipu/glm-4-plus"`, `quality_critic: "anthropic/claude-opus-4-7"`, or latest equivalent). OpenRouter primary; LiteLLM fallback. Claude Opus is the designated model for high-stakes tasks: Quality Critic rubric evaluation, Content Safety Agent moderation, and Supervisor routing decisions.
- **Human Checkpoint:** LangGraph interrupt + push notification (Telegram/Discord/Slack primary, email fallback). Timeout: 30/60/120 min escalation → auto-pause + repeated notifications. No auto-publish.
- **Quality Critic:** Rubric-based LLM-as-Judge + historical regression model. Scores emitted as structured JSON.

#### Trend/Mood Scanning – Explicit Data Sources

| Source | Method | Legal/TOS Handling | Frequency |
|--------|--------|--------------------|-----------|
| X (Twitter) | Official v2 API (keyword + semantic search) | Rate-limited, authenticated | Real-time / scheduled |
| WeChat | Public hot-search APIs + respectful scraping | Only public lists, no user data | Hourly |
| Web/News | Web search tools + RSS feeds | Public content only | On-demand |
| Sentiment | Grok-4 + local NLP | No storage of raw posts | Aggregated only |

**Style Consistency Measurement (US-03)** — see §Evaluation Strategy for the authoritative spec.
- Primary metric: **CLIP embedding cosine similarity** between reference images and generated output, calibrated threshold **≥ 0.85** (configurable).
- Secondary validation: independent VLM scorer (LLaVA local or Grok-4 vision). Generator self-evaluation is explicitly **not used** (circularity).
- Automated test script: `eval/style_calibration/run.py`.

**Quality Critic Rubric (Req 6 – Fully Weighted Table)**

| Dimension | Weight | Measurement | Target |
|-----------|--------|-------------|--------|
| Engagement Potential | 25% | LLM judge + historical regression | ≥ 85 |
| Clarity & Readability | 20% | Flesch-Kincaid + sentence variety | 60–75 |
| Emotional Resonance | 20% | Sentiment arc analysis | Balanced positive curve |
| Trend/Mood Alignment | 15% | Cosine similarity to current hot posts | ≥ 0.78 |
| Factual Accuracy | 10% | Source citation check | 100% cited |
| Platform Optimization | 5% | Adaptation completeness | 100% |
| Visual Synergy | 5% | CLIP + prompt match (independent VLM secondary) | ≥ 0.85 |

**New Content Safety Agent** (pre-Publisher gate)
- Runs Grok-4 moderation prompt + MiniMax safety tools.
- Flags or blocks toxicity, bias, or WeChat policy risks.
- High-risk content auto-rejected with user notification.


### Tech Stack & Dependencies (Definitive MVP Choices)
- Orchestration & Visual Editor: LangGraph + LangGraph Studio (free local desktop)
- LLM Gateway: Native `ChatOpenRouter` (single key, model switching by string) + LiteLLM proxy
- Memory: **Chroma (local, MVP default)** – migration path to Pinecone documented
- Media: Grok Imagine (primary); fallback = MiniMax video + cached reference images
- Frontend: Streamlit (MVP chat + dashboard)
- Deployment: Docker Compose (local/VPS); optional Kubernetes for >50 daily runs
- Observability: LangGraph tracing + export to Langfuse (self-hosted)


#### Configuration Versioning
- All prompts, routing rules, and thresholds live in `config/` directory (YAML).
- Git-tracked with `.gitignore` for secrets only.
- Required `CHANGELOG-config.md` for every change.
- Semantic versioning (e.g., `routing-v1.2.yaml`).

#### Human Checkpoint & Supervisor Resilience
- **Safer default**: No auto-approve. On timeout (default 30/60/120 min escalations) → **auto-pause + repeated notifications** (Telegram/Discord/Slack + email). WeChat drafts always require explicit user approval.
- **Supervisor crash mid-workflow**: LangGraph persistent checkpointing allows full subtree re-execution from last stable state.
- **Memory inputs to the Supervisor**: the deterministic router (see §Supervisor Design) reads (1) style guide, (2) past performance metrics, and (3) user feedback history as *inputs to its rule evaluation*; only ambiguous interrupts fall through to the LLM fallback path.

### Non-Functional Requirements (NFRs)
- **Latency**: Committed **≤ 45 min full cycle at p50** (text + visuals + video; excludes human review wait); **≤ 12 min p50 when no video is generated**; **stretch ≤ 8 min** for text + 3 images + 1 short video on 8-vCPU/16 GB VPS (see §Non-Functional Requirements & Cost Model).
- **Supervisor decision latency**: ≤ 200 ms p95 per routing decision (deterministic rule path).
- **Throughput**: Up to 5 concurrent sessions; 20 full pieces per day on single node.
- **Availability**: 99.5% uptime target (self-hosted Docker Compose).
- **Cost Control**: Hard budget cap per campaign (configurable, default $20); real-time LiteLLM dashboard warning at 80% threshold.
- **Security**: API keys encrypted at rest (Docker secrets / Doppler). **Data residency**: no persistent storage of user content outside user-controlled infrastructure; all model inference uses third-party APIs under their respective DPAs (see §Security & Prompt-Injection Defense).
- **Scalability**: Horizontal scaling via Kubernetes optional for >50 daily runs.
- **Observability**: Full LangGraph trace export to self-hosted Langfuse (PII-redacted, 10% sampled in prod); audit log for every agent decision.
- **Maintainability**: All prompts and routing rules in external YAML files (no hard-coded strings).

### Error Handling & Resilience
**Failure Modes & Recovery Strategies**
- **Invalid agent output** (Pydantic validation fail): Auto-retry with fallback LLM (DeepSeek) up to 3 times; log full trace; notify user.
- **LLM rate limits / timeouts**: Exponential backoff (OpenRouter native) + automatic model fallback chain (Grok-4 → Claude Opus → Zhipu GLM → MiniMax → DeepSeek). High-stakes agents (Critic, Safety, Supervisor) prefer Claude Opus as primary; others use cost-efficient models.
- **Primary image provider unavailable**: Fallback to MiniMax video + cached reference images; system queues and retries every 60s. The user-selected diffusion provider is the primary (ADR-0035).
- **Vector DB / Memory down**: Graceful degradation to in-memory cache; alert user and pause new sessions until restored.
- **Human reviewer SLA timeout** (default 30/60/120 min escalation): Auto-pause + repeated notifications (Telegram/Discord/Slack + email). WeChat drafts always require explicit user approval regardless of timeout. No content is published without human confirmation.
- **Publishing failure** (API error): Rollback draft, retry once, then save to local “Drafts” folder with full error report.
- **General resilience**: Every graph node wrapped in LangGraph retry + circuit-breaker pattern; Supervisor can force partial re-execution of any subtree.

### Visual Mockups (Grok Imagine-Generated – v1.2)
All mockups follow the consistent dark-mode SaaS style (navy + cyan/purple neon). Mockups #2 and #5 have been re-generated to eliminate any placeholder text and align with cinematic cyber-noir style.

![qonXv.jpg](images/qonXv.jpg)
![qXtiQ.jpg](images/qXtiQ.jpg)
![NA80A.jpg](images/NA80A.jpg)
![NROnG.jpg](images/NROnG.jpg)
![SY7ix.jpg](images/SY7ix.jpg)
![0RYwq.jpg](images/0RYwq.jpg)

### Success Metrics / KPIs
- **Output Quality**: Average Critic score ≥ 88/100; user approval rate ≥ 85%.
- **Style Consistency**: Automated reference-image similarity ≥ **0.85** CLIP cosine across 10+ generations (calibrated threshold; see §Evaluation Strategy).
- **Engagement Lift**: Post-publish average engagement 1.5× historical baseline (tracked via platform APIs).
- **Cycle Time**: End-to-end from demand to publish **≤ 45 minutes** at p50 (committed NFR), **≤ 12 minutes** when no video is generated; **≤ 8 minutes** is a stretch goal for the video path. Excludes human review wait, which is user-dependent.
- **Cost Efficiency**: Average cost per full piece ≤ $12 (tracked monthly).
- **User Satisfaction**: Net Promoter Score target ≥ 70 after first 10 pieces.

### Risks & Mitigations (Updated & Prioritized)
| Risk                                 | Likelihood | Impact | Mitigation (Built-in)                                      | Priority |
|--------------------------------------|------------|--------|------------------------------------------------------------|----------|
| WeChat AI-content policies           | Medium     | High   | Human approval gate + notifications before publish         | High     |
| Observability & debugging            | Low        | Medium | LangGraph Studio + export to Langfuse/Phoenix              | High     |
| Cost explosion (video gen)           | Medium     | Medium | LiteLLM tracking + visible cost dashboard + budget caps    | High     |
| Coordination / handoff failures      | Medium     | High   | Strict Pydantic schemas on every node + `RoutingDecision` model + `iteration_count` guard + contract tests | High     |
| Legal / TOS / scraping issues        | Low        | Medium | Prefer official APIs only                                  | Medium   |
| Style drift over time                | Low        | Medium | Persistent reference-image vector DB + consistency benchmark | Medium   |
| No post-publish feedback loop        | Low        | Medium | Auto-pull analytics → closed-loop Analyst                  | Medium   |
| Security (API keys)                  | Low        | High   | Docker secrets + Doppler/Vault + .env best practices       | High     |
| Scalability / deployment             | Low        | Medium | Docker base + optional Kubernetes for 50+ daily runs       | Medium   |

### Implementation Phases

The full system is deliberately scoped across three phases to allow iterative delivery and validation.

**Phase 1 – Core Text Pipeline (MVP)**
- Agents: **Supervisor**, Trend & Mood Scout, Topic Selector, Researcher, Writer, Editor/Refiner, Quality Critic, Publisher
  (the Supervisor is the deterministic router and is foundational; it cannot be deferred)
- Single platform (Medium or WeChat — user choice at setup)
- Text-only output, no visual generation
- Human checkpoint via push notification
- Chroma memory layer with backup
- Streamlit chat + dashboard
- Target: 4–6 weeks

**Phase 2 – Visuals + Multi-Platform**
- Adds: Visual Artist agent, Content Safety Agent
- Visual asset generation with reference-image style consistency (Grok Imagine + MiniMax fallback)
- All three publishing platforms (Medium, WeChat, X)
- Expanded Pydantic models for platform-specific adaptations
- Target: 3–4 weeks after Phase 1

**Phase 3 – Analytics Loop & Advanced Features**
- Adds: Performance Analyst agent, closed-loop engagement tracking
- Post-publish analytics auto-pull + performance reports
- Advanced trend scanning with scheduled + on-demand modes
- Kubernetes scaling support
- Target: 3–4 weeks after Phase 2

### Open Questions (Deferred Decisions)
Tracked here so they don’t block Phase 1 but are not lost.

- **Final video provider mix** — Grok Imagine vs. MiniMax pricing/quality TBD after Phase 2 spike.
- **CN toxicity classifier** — specific model (e.g., `uer/roberta-base-finetuned-chinanews-chinese` vs. an internal one) TBD; placeholder in `config/safety-cn.yaml`.
- **Video latency budget** — stretch ≤ 8 min may need an async “notify when ready” UX if provider queues are deep; revisit at end of Phase 2.
- **Pinecone migration trigger** — the threshold (collection size / QPS) at which we move from Chroma is not yet set; revisit when daily runs exceed 30.

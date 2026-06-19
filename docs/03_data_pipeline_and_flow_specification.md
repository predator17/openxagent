<!-- Doc version: 1.1 · Last updated: 2026-05-05 · Status: Implementation-ready (Phase 1) · Owner: Lead Data Architect / LangGraph Specialist · Source of truth: docs/product_requirements_document.md v1.4 + docs/02_system_architecture_hld.md v1.1 -->
# Data Pipeline & Flow Specification — pred17ator
> **Scope.** This document is the authoritative **end-to-end data flow** specification for **pred17ator**. It is document **#3** of the project inventory and the binding contract between the **HLD** (logical components) and the downstream **Interface & Contract Specifications (#7)**, **Prompt Library Catalog (#8)**, **Test Strategy (#9)**, **Deployment Runbook (#11)**, **Security & Compliance Spec (#12)**, and **Evaluation & Monitoring Plan (#13)**.
>
> **Fidelity rule.** Every stage, schema, transformation, checkpoint, reducer, retry policy, and threshold below is derived **verbatim** from PRD v1.3 (2026-05-03) and the HLD v1.0. Where this document elaborates (data-transformation tables, per-stage Mermaid sequence diagrams, replay semantics, idempotency keys), it does so **without contradicting** the PRD; on conflict, the PRD wins, the HLD breaks ties.
>
> **Audience.** Data engineers, LangGraph implementers, SRE / observability owners, security reviewers, and future AI coding agents wiring nodes against `GraphState`.
---

### 1. Document Map & Reading Order

| § | Section | Answers the question… | PRD anchor | HLD anchor |
|---|---------|-----------------------|------------|------------|
| 2 | Terminology & Conventions | "What does each term mean?" | Glossary | §Glossary |
| 3 | Pipeline Topology Overview | "What are the macro-stages?" | High-Level Architecture | §5 |
| 4 | Stage Catalog (12 stages) | "What does each stage read/write/transform?" | Data Models & Schemas, Core Mechanisms | §4, §6 |
| 5 | GraphState Lifecycle | "How does state evolve over time?" | Data Models & Schemas | §6 |
| 6 | Reducer & Concurrency Semantics | "Who can write what, and in what order?" | Data Models & Schemas | §6.3 |
| 7 | Checkpointing & Replay | "Where can we resume from?" | Human Checkpoint & Supervisor Resilience | §15 |
| 8 | End-to-End Mermaid Diagrams | "How does it look in motion?" | High-Level Architecture | §5 |
| 9 | Data Transformations (in→out tables) | "What is the exact shape change at each hop?" | Data Models & Schemas | §6 |
| 10 | Memory Layer Data Flow | "How is memory written, read, redacted, expired?" | Memory Layer – Full Specification | §8 |
| 11 | Tool I/O Contracts & Side Effects | "What touches the outside world?" | Agent Tool Registry | §9 |
| 12 | Cycle Data Semantics | "What flows on each iteration of a bounded cycle?" | Cycle Bounds | §7 |
| 13 | Human Checkpoint Data Flow | "What is sent to the user, what comes back?" | Human Checkpoint | §11 |
| 14 | Content Safety & WeChat Policy Flow | "How is unsafe data quarantined?" | Content Safety Agent, WeChat Policy Engine | §12 |
| 15 | Analytics Closed-Loop Flow | "How do post-publish metrics feed back?" | Performance Analyst | §4.7 |
| 16 | PII Redaction & Prompt-Injection Sanitization Pipeline | "Where is sensitive data scrubbed?" | Security & Prompt-Injection Defense | §17 |
| 17 | Failure Modes, Retries, Fallbacks (data view) | "What happens to in-flight data on failure?" | Error Handling & Resilience | §15 |
| 18 | Latency & Cost Budget per Stage | "Where is the time/money spent?" | NFRs & Cost Model | §3.2, §10 |
| 19 | Idempotency, Ordering & Replay Guarantees | "Is the pipeline safe to re-run?" | — (HLD) | §15.3 |
| 20 | Configuration & Versioning of Flow Artifacts | "How do flow rules evolve?" | Configuration Versioning | §18 |
| 21 | Phase 1 / 2 / 3 Flow Differences | "What ships when?" | Implementation Phases | §19 |
| 22 | PRD ↔ Pipeline Traceability Matrix | "Where is requirement N implemented?" | All | — |

---

### 2. Terminology & Conventions

| Term | Definition |
|------|------------|
| **Stage** | A logical step in the pipeline; usually maps 1:1 to a LangGraph node, occasionally to a sub-graph (e.g., Editor↔Critic cycle). |
| **Hop** | A single edge traversal in the LangGraph; produces exactly one `GraphState` checkpoint when the target node returns. |
| **Artefact** | A typed Pydantic v2 object written into `GraphState` (e.g., `TopicProposal`, `WriterOutput`). |
| **Reducer** | A LangGraph state-merge function: `add_messages` (messages), `operator.add` (list concat), or **overwrite** (default). |
| **Checkpoint** | A persisted snapshot of `GraphState` keyed by `(thread_id, checkpoint_id)` written by `SqliteSaver` (MVP) or `PostgresSaver` (prod) after every node return. |
| **Thread** | A single user campaign (one run of the graph from `User Demand` to `Performance Analyst → Memory`). `thread_id` is the canonical correlation key in logs and traces. |
| **Idempotency key** | `f"{thread_id}:{stage}:{iteration_count[stage]}"` — used by every external-side-effect tool (publishers, image gen, notifications). |
| **Bounded cycle** | A loop with explicit termination guard; see PRD §Cycle Bounds. |
| **PII-redacted** | Data passed through the redaction middleware (regex blocklist + Grok-4 moderation prompt) before storage or trace export. |
| **Single writer** | A field whose only writer is the Supervisor (currently: `routing_decision`, `iteration_count`). |

**Notation.**
- `GraphState.X` — a field of the checkpointed state.
- `Ephemeral.X` — a field of `EphemeralState` (NOT checkpointed; rebuilt on resume).
- `tool:<name>` — a registered tool invocation (see PRD §Agent Tool Registry).
- `event:<name>` — an observability event emitted to Langfuse.

---

### 3. Pipeline Topology Overview

The pipeline is a **directed cyclic graph** with one **deterministic Supervisor hub**, three **bounded cycles** (Editor↔Critic, Researcher re-invoke, Human↔Editor, Safety re-run), and exactly **one externalisation gate** (Human Checkpoint → Publisher). All persistent state lives in `GraphState`; all volatile artefacts live in `EphemeralState`.

```mermaid
flowchart LR
    classDef gate fill:#FF4444,stroke:#FF4444,color:#fff
    classDef human fill:#FFC857,stroke:#A07800,color:#000
    classDef hub fill:#1F6FEB,stroke:#0B3D91,color:#fff
    U([User Demand / Chat]) --> IG[Ingress &<br/>Injection Guard]
    IG --> SUP{{Supervisor<br/>deterministic router}}:::hub
    SUP --> SC[Trend & Mood Scout]
    SC --> TS[Topic Selector]
    TS --> RE[Researcher]
    RE --> WR[Writer]
    WR --> VA[Visual Artist]
    VA --> ED[Editor / Refiner]
    ED <--> CR[Quality Critic]
    CR --> SF[Content Safety Agent]:::gate
    SF --> HC{{Human Review<br/>Checkpoint}}:::human
    HC -->|Feedback| ED
    HC -->|Approved| PB[Publisher]
    PB --> AN[Performance Analyst]
    AN --> MEM[(Shared Memory<br/>Chroma)]
    MEM --> SUP
    SUP -.->|crash / re-route| CKPT[(LangGraph<br/>Checkpointer)]
```

**Macro-stages (12).** Each is fully specified in §4.

| # | Stage | Type | Persisted Artefact(s) | External Side Effect? |
|---|-------|------|----------------------|------------------------|
| 0 | Ingress & Injection Guard | gate | `messages`, `user_demand` | no |
| 1 | Supervisor (router) | hub | `routing_decision`, `iteration_count` | no |
| 2 | Trend & Mood Scout | producer | `topic_proposal.candidates[]` (raw trends) | yes (X API, RSS, WeChat hot lists) |
| 3 | Topic Selector | reducer | `topic_proposal` (ranked) | no |
| 4 | Researcher | producer | `research_brief` | yes (web search, RAG) |
| 5 | Writer | producer | `current_draft: WriterOutput` | no |
| 6 | Visual Artist | producer | `visual_assets: VisualOutput` | yes (Grok Imagine / MiniMax) |
| 7 | Editor / Refiner | transformer | `current_draft` (overwrite) | no |
| 8 | Quality Critic | judge | `critic_history` (append) | no |
| 9 | Content Safety Agent | gate | `safety_report: SafetyOutput` | yes (moderation tools) |
| 10 | Human Checkpoint | gate | `feedback_history` (append), `messages` | yes (Telegram/Discord/Slack/email) |
| 11 | Publisher | sink | `publish_receipt` (in `messages`) | yes (Medium/WeChat/X) |
| 12 | Performance Analyst → Memory | sink | `performance_metrics` in Chroma | yes (platform analytics APIs) |

---

### 4. Stage Catalog

Each stage is specified with the same six-row template: **Trigger · Inputs · Processing · Outputs · Side Effects · Failure Mode**. All schema names match PRD §Data Models & Schemas verbatim.

#### 4.0 Stage 0 — Ingress & Injection Guard
- **Trigger.** New user message arrives via Streamlit chat (or scheduled trend-scan cron).
- **Inputs.** Raw `HumanMessage(content=str)`; (optional) attached reference images (Phase 2+).
- **Processing.** (1) Llama-Guard-style classifier + regex blocklist on user text; (2) tool-call whitelist preflight; (3) reference-image MIME / size validation; (4) attach `thread_id`, `trace_id`, `correlation_id`.
- **Outputs.** `GraphState.messages` += sanitised message; `GraphState.user_demand` ← extracted intent string.
- **Side effects.** `event:ingress.received`, `event:injection.flagged` (if any).
- **Failure mode.** Injection score ≥ 0.7 → reject before Supervisor; respond to user with a safe-mode message; do **not** advance state.

#### 4.1 Stage 1 — Supervisor (Deterministic Router)
- **Trigger.** Every node return (LangGraph routes back to Supervisor in hub-and-spoke).
- **Inputs.** Full `GraphState` (read-only) + `config/routing-v1.0.yaml` rules + memory inputs (style guide, past performance metrics, user feedback history) per PRD §Human Checkpoint & Supervisor Resilience.
- **Processing.** Evaluate YAML rule cascade in order; first match wins. On no-match, fallback to LLM router (Claude Opus per PRD §Core Mechanisms) with rubric prompt; validate output against `RoutingDecision` schema; enforce `iteration_count` guards.
- **Outputs.** `routing_decision: RoutingDecision`; mutate `iteration_count[next_node]` (single-writer).
- **Side effects.** `event:supervisor.decision` with reason + remaining iterations.
- **Failure mode.** Cycle guard exceeded → force `next_node="human"` with escalation reason; LLM fallback invalid → retry once with DeepSeek; second failure → escalate.

#### 4.2 Stage 2 — Trend & Mood Scout
- **Trigger.** `routing_decision.next_node == "scout"` (typically first hop after Supervisor on a fresh thread).
- **Inputs.** `user_demand`, optional schedule context (`cron_tag`).
- **Processing.** Parallel calls to: X API v2 (keyword + semantic), WeChat public hot-search, web/news search + RSS, Grok-4 sentiment aggregator (no raw-post storage). Each adapter returns a typed `TrendCandidate`. Output is sanitised (downstream injection-guard pass) before joining the state.
- **Outputs.** Provisional `topic_proposal.candidates: list[TrendCandidate]` (overwrite).
- **Side effects.** External API calls (rate-limited, authenticated); cost tagged via LiteLLM.
- **Failure mode.** Source unavailable → degrade to remaining sources, mark `source_health` flags; full outage → Supervisor routes to Human with notice.

#### 4.3 Stage 3 — Topic Selector
- **Inputs.** `topic_proposal.candidates`, memory `style_keywords`, historical `performance_metrics`.
- **Processing.** Score each candidate by virality × mood-fit × style-fit; rank top-N (default 3 per US-01); attach citations and projected engagement proxy.
- **Outputs.** `topic_proposal: TopicProposal` (overwrite) — ranked list with reasons + citations.
- **Failure mode.** Empty candidate set → escalate to Human with "no viable topics" reason.

#### 4.4 Stage 4 — Researcher
- **Inputs.** Selected `topic_proposal.selected`, `user_demand`, RAG over Chroma (`draft_text`, `style_keywords`).
- **Processing.** Web search + Chroma retrieval; produce `ResearchBrief` (claims, sources, quotes, suggested angles); enforce 100 % source-citation guarantee for downstream Critic check.
- **Outputs.** `research_brief: ResearchBrief` (overwrite).
- **Failure mode.** Critic later flags `factual_accuracy < 100%` → bounded re-invoke (`iteration_count["researcher"] ≤ 2`).

#### 4.5 Stage 5 — Writer
- **Inputs.** `research_brief`, `topic_proposal.selected`, `style_keywords`, prior `feedback_history` (Editor passes only the relevant slice).
- **Processing.** Generate `draft_markdown` + per-platform `MediumAdaptation`, `WeChatAdaptation`, `XThreadAdaptation` (PRD verbatim).
- **Outputs.** `current_draft: WriterOutput` (overwrite).
- **Failure mode.** Pydantic validation fail → fallback LLM (DeepSeek) up to 3 attempts → user notification.

#### 4.6 Stage 6 — Visual Artist (Phase 2+)
- **Inputs.** `current_draft.draft_markdown`, reference-image embeddings from memory (`visual_references`), `style_keywords`.
- **Processing.** User-selectable diffusion provider API call (primary; default: Google Imagen 3) → MiniMax fallback (ADR-0035). CLIP cosine self-check ≥ 0.85; secondary independent VLM (LLaVA / Grok-4 vision) — no generator self-evaluation.
- **Outputs.** `visual_assets: VisualOutput` (overwrite) — image/video URIs, prompts, similarity scores.
- **Side effects.** External media generation API; cached locally; cost tagged.
- **Failure mode.** Provider unavailable → MiniMax fallback + cached references; queue retry every 60 s; budget cap enforced.

#### 4.7 Stage 7 — Editor / Refiner
- **Inputs.** `current_draft`, latest `critic_history[-1]`, latest `feedback_history[-1]` (if any), `visual_assets` (Phase 2+).
- **Processing.** Apply targeted edits per Critic rubric and/or user feedback; supports **partial re-generation** (US-02) — only sections referenced by the feedback are mutated; the rest are byte-identical for diff stability.
- **Outputs.** `current_draft: WriterOutput` (overwrite). `iteration_count["editor_critic"]` is incremented by Supervisor on next hop.
- **Failure mode.** No measurable improvement (ΔCritic < 5 %) → cycle guard fires → Human escalation.

#### 4.8 Stage 8 — Quality Critic
- **Inputs.** `current_draft`, `research_brief` (for fact-check), rubric YAML.
- **Processing.** LLM-as-Judge (Claude Opus per PRD) using the **7-dimension rubric** (Engagement 25 %, Clarity 20 %, Emotional Resonance 20 %, Trend/Mood 15 %, Factual 10 %, Platform Opt 5 %, Visual Synergy 5 %); outputs structured JSON.
- **Outputs.** `critic_history` += `CriticOutput` (append reducer).
- **Failure mode.** Schema fail → DeepSeek retry × 3 → notify; Spearman regression < 0.7 on golden set → block model rollout (offline gate, not runtime).

#### 4.9 Stage 9 — Content Safety Agent (Phase 2+)
- **Inputs.** Final `current_draft` + `visual_assets`.
- **Processing.** Grok-4 moderation prompt + MiniMax safety tools + (for WeChat) Zhipu GLM-5.1 + local CN toxicity classifier (hybrid keyword + local model; ADR-0022).
- **Outputs.** `safety_report: SafetyOutput` (overwrite, PRD verbatim schema).
- **Failure mode.** `recommended_action == "revise"` ≤ 2 times → on third pass force `block` → Human escalation.

#### 4.10 Stage 10 — Human Checkpoint
- **Trigger.** `safety_report.recommended_action == "approve"` (or any explicit Supervisor escalation).
- **Inputs.** `current_draft`, `visual_assets`, `safety_report`, latest `critic_history`.
- **Processing.** LangGraph `interrupt()`; push notification (Telegram/Discord/Slack primary, email fallback) within < 30 s SLA (US-04). Timeouts: 30 / 60 / 120 min escalations → auto-pause, never auto-publish.
- **Outputs (on resume).** `feedback_history` += `UserFeedback`; `messages` += user reply; `routing_decision` set by Supervisor on next hop.
- **Failure mode.** No-show timeout → repeated notifications; WeChat drafts always require explicit approval regardless.

#### 4.11 Stage 11 — Publisher
- **Inputs.** Approved `current_draft` + `visual_assets`.
- **Processing.** Platform adapter (Medium / WeChat / X) writes; idempotency key `f"{thread_id}:publish:{platform}"`.
- **Outputs.** `publish_receipt` appended into `messages` (`AIMessage` with structured payload: URL, post_id, timestamp).
- **Side effects.** External publish API calls.
- **Failure mode.** API error → rollback draft, retry once, then save to local "Drafts/" with full error report (PRD §Error Handling).

#### 4.12 Stage 12 — Performance Analyst → Memory
- **Inputs.** `publish_receipt`, platform analytics APIs (≤ 24 h SLA per US-05).
- **Processing.** Pull engagement metrics, compute deltas vs. historical baseline, write `performance_metrics` row keyed by `content_id`; update `style_keywords` weights.
- **Outputs.** Memory write to Chroma; report message back into `messages`.
- **Failure mode.** Analytics API down → exponential backoff; partial metrics persisted with `is_partial=true`.

---

### 5. GraphState Lifecycle

`GraphState` evolves monotonically per checkpoint. Append-only fields (`messages`, `critic_history`, `feedback_history`) accumulate; overwrite fields (`topic_proposal`, `research_brief`, `current_draft`, `visual_assets`, `safety_report`, `routing_decision`) reflect the most recent producer. `iteration_count` is mutated only by the Supervisor.

```mermaid
stateDiagram-v2
    [*] --> Empty: thread created
    Empty --> Demanded: ingress writes user_demand + messages
    Demanded --> Scouted: topic_proposal.candidates set
    Scouted --> Topiced: topic_proposal ranked
    Topiced --> Researched: research_brief set
    Researched --> Drafted: current_draft set
    Drafted --> Visualised: visual_assets set (Phase 2+)
    Visualised --> Critiqued: critic_history append
    Critiqued --> Drafted: editor refine (cycle, ≤3)
    Critiqued --> Safetied: safety_report set
    Safetied --> AwaitingHuman: interrupt()
    AwaitingHuman --> Drafted: feedback_history append (cycle, ≤5)
    AwaitingHuman --> Approved: user approves
    Approved --> Published: publish_receipt in messages
    Published --> Analysed: performance_metrics in memory
    Analysed --> [*]
```

#### 5.1 Per-stage Read/Write Matrix

| Stage | Reads | Writes (reducer) |
|-------|-------|------------------|
| Ingress | — | `messages` (add_messages), `user_demand` (overwrite) |
| Supervisor | all | `routing_decision` (overwrite), `iteration_count` (overwrite, single-writer) |
| Scout | `user_demand` | `topic_proposal.candidates` (overwrite) |
| Topic Selector | `topic_proposal.candidates`, memory | `topic_proposal` (overwrite) |
| Researcher | `topic_proposal`, memory | `research_brief` (overwrite) |
| Writer | `research_brief`, `topic_proposal`, `feedback_history` | `current_draft` (overwrite) |
| Visual Artist | `current_draft`, memory | `visual_assets` (overwrite) |
| Editor | `current_draft`, `critic_history[-1]`, `feedback_history[-1]`, `visual_assets` | `current_draft` (overwrite) |
| Critic | `current_draft`, `research_brief` | `critic_history` (append) |
| Safety | `current_draft`, `visual_assets` | `safety_report` (overwrite) |
| Human | full state | `feedback_history` (append), `messages` (add_messages) |
| Publisher | `current_draft`, `visual_assets` | `messages` (add_messages — receipt) |
| Analyst | `messages` (receipt), platform APIs | memory (Chroma) — out-of-band |

---

### 6. Reducer & Concurrency Semantics

- **Append reducers** (`messages`, `critic_history`, `feedback_history`) are **commutative** under LangGraph's per-step batching but **NOT** order-independent across cycles; ordering is preserved by the checkpointer's monotonic `checkpoint_id`.
- **Overwrite fields** are last-write-wins per superstep. Two concurrent producers writing the same field is a **bug**: the only legitimate concurrent producers are Visual Artist and Critic, which write to disjoint fields.
- **Single-writer invariant.** `iteration_count` and `routing_decision` are mutated **only** by the Supervisor (PRD §Data Models — reducer notes). Any other mutation is rejected by a runtime invariant check.
- **Concurrency model.** LangGraph runs nodes in **supersteps**; one superstep = one checkpoint. Within a superstep, parallel branches (Phase 2: Visual Artist may run in parallel with a no-op pass-through after Writer) merge through declared reducers.
- **Ephemeral state** (`tool_cache`, `prompt_render_buffer`, in-flight LLM futures) lives in `EphemeralState` (PRD verbatim) and is **rebuilt** on resume — never checkpointed.

---

### 7. Checkpointing & Replay

- **Backend.** `SqliteSaver` (MVP, file `./checkpoints/pred17ator.sqlite`) → `PostgresSaver` (prod, schema `pred17ator_ckpt`).
- **Granularity.** One checkpoint per node return (LangGraph default). `thread_id` = campaign id; `checkpoint_id` = monotonic ULID.
- **Resume points.** Any checkpoint is a valid resume point. The Supervisor on resume re-reads the latest checkpoint and re-derives `routing_decision` deterministically from the YAML rules; the LLM fallback is only used when rules don't match.
- **Crash recovery.** Per PRD §Error Handling, "Supervisor crash mid-workflow → LangGraph persistent checkpointing allows full subtree re-execution from last stable state."
- **Retention.** Checkpoints retained 30 days post-publish (configurable). Memory artefacts retained indefinitely (style refs / feedback) or 90 days (drafts) per PRD §Memory Layer.

---

### 8. End-to-End Mermaid Diagrams

#### 8.1 Happy Path — Demand → Publish (Phase 2 full pipeline)

```mermaid
sequenceDiagram
    autonumber
    actor U as User (Streamlit)
    participant IG as Ingress + Injection Guard
    participant SUP as Supervisor (YAML rules)
    participant SC as Trend & Mood Scout
    participant TS as Topic Selector
    participant RE as Researcher
    participant WR as Writer
    participant VA as Visual Artist
    participant ED as Editor
    participant CR as Critic
    participant SF as Safety Agent
    participant HC as Human Checkpoint
    participant PB as Publisher
    participant AN as Analyst
    participant MEM as Memory (Chroma)
    participant CKPT as Checkpointer

    U->>IG: "next topic on AI agents for WeChat"
    IG->>SUP: sanitised messages + user_demand
    SUP->>CKPT: persist routing_decision(scout)
    SUP->>SC: invoke
    SC->>SUP: topic_proposal.candidates
    SUP->>TS: invoke
    TS->>SUP: topic_proposal (top-3)
    SUP->>RE: invoke
    RE->>SUP: research_brief
    SUP->>WR: invoke
    WR->>SUP: current_draft (WriterOutput)
    SUP->>VA: invoke
    VA->>SUP: visual_assets (CLIP ≥ 0.85)
    SUP->>ED: invoke (first pass = no-op refine)
    ED->>SUP: current_draft
    SUP->>CR: invoke
    CR->>SUP: critic_history += CriticOutput
    alt Critic score ≥ target
        SUP->>SF: invoke
        SF->>SUP: safety_report (approve)
        SUP->>HC: interrupt()
        HC-->>U: push notification (≤30s)
        U->>HC: "Approved"
        HC->>SUP: feedback_history += approval
        SUP->>PB: invoke
        PB->>SUP: publish_receipt (URL)
        SUP->>AN: invoke
        AN->>MEM: write performance_metrics (≤24h)
    else Critic score < target
        SUP->>ED: re-invoke (cycle, ≤3)
    end
```

#### 8.2 Editor ↔ Critic Bounded Cycle

```mermaid
sequenceDiagram
    autonumber
    participant SUP as Supervisor
    participant ED as Editor
    participant CR as Critic
    Note over SUP: iteration_count["editor_critic"] = 0
    SUP->>ED: refine pass 1
    ED->>SUP: current_draft v2
    SUP->>CR: judge
    CR->>SUP: CriticOutput (Δ +12%)
    Note over SUP: iter=1, ΔCritic ≥ 5% → continue
    SUP->>ED: refine pass 2
    ED->>SUP: current_draft v3
    SUP->>CR: judge
    CR->>SUP: CriticOutput (Δ +3%)
    Note over SUP: iter=2, ΔCritic < 5% → exit
    SUP->>SUP: route to Safety with last-best draft
```

#### 8.3 Safety Block + Human Escalation

```mermaid
sequenceDiagram
    autonumber
    participant SUP as Supervisor
    participant SF as Safety
    participant ED as Editor
    participant HC as Human Checkpoint
    actor U as User
    SUP->>SF: invoke
    SF->>SUP: safety_report.recommended_action="revise" (iter=1)
    SUP->>ED: re-invoke (Safety cycle ≤2)
    ED->>SUP: current_draft v2
    SUP->>SF: invoke
    SF->>SUP: recommended_action="revise" (iter=2)
    SUP->>SF: invoke (3rd pass forces block)
    SF->>SUP: recommended_action="block"
    SUP->>HC: escalate with safety flags
    HC-->>U: high-risk notification (Telegram)
    U->>HC: decision (revise / abandon)
```

#### 8.4 Crash & Replay

```mermaid
sequenceDiagram
    autonumber
    participant CKPT as Checkpointer
    participant SUP as Supervisor (new process)
    participant ED as Editor
    Note over CKPT: last good checkpoint = after Editor pass 2
    SUP->>CKPT: load(thread_id)
    CKPT->>SUP: GraphState @ checkpoint_id=01HX...
    SUP->>SUP: re-derive routing from YAML rules
    SUP->>ED: idempotent re-invoke (key=thread:editor:2)
    Note over ED: tool_cache rebuilt from EphemeralState=∅
```

#### 8.5 Analytics Closed Loop

```mermaid
flowchart LR
    PB[Publisher] -->|publish_receipt| AN[Analyst]
    AN -->|GET /analytics| API1[(Medium API)]
    AN -->|GET /analytics| API2[(WeChat API)]
    AN -->|GET /analytics| API3[(X API)]
    AN -->|deltas vs baseline| MEM[(Chroma · performance_metrics)]
    MEM -->|read at next thread| TS[Topic Selector]
    MEM -->|read at next thread| SUP[Supervisor]
```

---

### 9. Data Transformations (in → out)

Every hop is a **pure typed transformation**. The table below is the canonical reference for the Interface & Contract Specifications (#7).

| Hop | Input Schema | Output Schema | Transformation Notes |
|-----|--------------|---------------|----------------------|
| Ingress → Supervisor | `HumanMessage` | `messages[]`, `user_demand: str` | Sanitisation + intent extraction |
| Supervisor → Scout | `GraphState` (read) | `RoutingDecision(next_node="scout")` | Pure rule evaluation |
| Scout → Topic Selector | `user_demand` | `list[TrendCandidate]` | Multi-source fan-out + sanitisation |
| Topic Selector → Researcher | `list[TrendCandidate]` + memory | `TopicProposal` | Ranking by virality × mood × style |
| Researcher → Writer | `TopicProposal` + RAG | `ResearchBrief` | Web/RAG; 100 % cited claims |
| Writer → Visual Artist | `ResearchBrief` + style | `WriterOutput` | Markdown + 3 platform adaptations |
| Visual Artist → Editor | `WriterOutput` + refs | `VisualOutput` | Grok Imagine + CLIP gate ≥ 0.85 |
| Editor → Critic | `WriterOutput` v_n + Critic_{n-1} | `WriterOutput` v_{n+1} | Partial regen (US-02) |
| Critic → Supervisor | `WriterOutput` | `CriticOutput` (rubric JSON) | LLM-as-Judge, Claude Opus |
| Safety → Supervisor | `WriterOutput`+`VisualOutput` | `SafetyOutput` | Mod prompt + tools |
| Human → Editor/Publisher | NL reply | `UserFeedback` | Routed by Supervisor |
| Publisher → Analyst | approved bundle | `PublishReceipt` (in messages) | Idempotent post |
| Analyst → Memory | `PublishReceipt` + APIs | `PerformanceMetrics` row | Delta vs baseline |

#### 9.1 Verbatim Pydantic Anchors (PRD-derived)
The schemas `WriterOutput`, `MediumAdaptation`, `WeChatAdaptation`, `XThreadAdaptation`, `SafetyOutput`, `SafetyFlag`, `RoutingDecision`, and the `GraphState` `TypedDict` are **defined verbatim in PRD §Data Models & Schemas** and re-used here without modification. The Interface & Contract Specifications (#7) is the single normative source for any schema field additions.

---

### 10. Memory Layer Data Flow

```mermaid
flowchart TB
    subgraph Ingress
      RAW[Raw user content]
    end
    RAW --> RD["PII Redactor<br/>regex + Grok-4 mod"]
    RD --> CHUNK["Recursive Splitter<br/>≤512 tokens"]
    CHUNK --> EMB["MiniLM-L6-v2<br/>384-dim"]
    EMB --> COL[("Chroma collection<br/>pred17ator_v{N}")]
    COL --> RET["Retriever<br/>top-k similarity"]
    RET --> AGENTS["Researcher / Topic / Visual / Supervisor"]
    COL -.->|daily| BAK[("./backups/chroma_YYYYMMDD.tar.gz")]
    COL -.->|weekly| EXP[("./backups/json/")]
```

#### 10.1 Memory Operations

| Operation | Trigger | Source Stage | Target Field | Reducer | Retention |
|-----------|---------|--------------|--------------|---------|-----------|
| `mem.write_draft_chunk` | Writer success | 5 | `draft_text` | append | 90 d |
| `mem.write_visual_ref` | Visual Artist success | 6 | `visual_references` | append | indefinite |
| `mem.write_feedback` | Human resume | 10 | `user_feedback_history` (PII-redacted) | append | indefinite |
| `mem.write_metrics` | Analyst | 12 | `performance_metrics` | upsert by `content_id` | indefinite |
| `mem.update_style_keywords` | Analyst | 12 | `style_keywords` | weighted merge | indefinite |
| `mem.read_style` | Topic / Writer / Visual | 3, 5, 6 | read | — | — |
| `mem.read_metrics` | Topic / Supervisor | 3, 1 | read | — | — |
| `mem.read_feedback` | Writer / Editor / Supervisor | 5, 7, 1 | read | — | — |

#### 10.2 PII Redaction at Memory Boundary
All writes that originate from user-authored content (`user_feedback_history`, `draft_text` containing user quotes) pass through the redaction middleware **before** embedding. The middleware is idempotent and emits `event:pii.redacted` with redaction counts (no content) for observability.

#### 10.3 Backup & Restore Flow
- **Daily** cron writes `./backups/chroma_YYYYMMDD.tar.gz` (full collection snapshot).
- **Weekly** JSON export to `./backups/json/` for portability and Pinecone migration path.
- **Restore.** Single command per PRD §Memory Layer: `chroma restore --backup backups/xxx.tar.gz`.

---

### 11. Tool I/O Contracts & Side-Effect Boundary

All external side effects are mediated by the **Agent Tool Registry** (`tools/registry.py`). Every tool is Pydantic-validated, mockable, idempotent (where the underlying API permits), and tagged for cost attribution.

| Tool | Caller Stage | Input | Output | Idempotency Strategy | Failure Handling |
|------|--------------|-------|--------|----------------------|------------------|
| `tool:x_search` | Scout | `XSearchRequest` | `list[TrendCandidate]` | Query + window hash | Skip + degrade |
| `tool:wechat_hot` | Scout | `WeChatHotRequest` | `list[TrendCandidate]` | Hourly cache key | Skip + degrade |
| `tool:web_search` | Scout/Researcher | `WebSearchRequest` | `list[Source]` | Query hash | Retry × 3 |
| `tool:rag_retrieve` | Researcher | `RagQuery` | `list[Chunk]` | Query+collection | Degrade to in-mem |
| `tool:grok_imagine` | Visual Artist | `ImageGenRequest` (refs) | `VisualOutput` | `f"{thread}:visual:{iter}"` | MiniMax fallback |
| `tool:minimax_video` | Visual Artist | `VideoGenRequest` | `VisualOutput` | same | Cached refs |
| `tool:clip_score` | Visual Artist | image+ref | float | Hash-pair | Block on < 0.85 |
| `tool:vlm_secondary` | Visual Artist | image+ref | float | Hash-pair | Independent VLM |
| `tool:safety_moderate` | Safety | text/image | `SafetyOutput` | Content hash | Conservative-fail |
| `tool:wechat_policy` | Safety | text | `WeChatPolicyResult` | Content hash | Conservative-fail |
| `tool:publish_medium` | Publisher | `MediumAdaptation` | `PublishReceipt` | `f"{thread}:publish:medium"` | Retry × 1 → drafts/ |
| `tool:publish_wechat` | Publisher | `WeChatAdaptation` | `PublishReceipt` | same | Retry × 1 → drafts/ |
| `tool:publish_x` | Publisher | `XThreadAdaptation` | `PublishReceipt` | same | Retry × 1 → drafts/ |
| `tool:analytics_pull` | Analyst | `AnalyticsQuery` | `PerformanceMetrics` | `f"{content_id}:{date}"` | Backoff + partial |
| `tool:notify_human` | Human Checkpoint | `Notification` | `Ack` | `f"{thread}:notify:{seq}"` | Multi-channel fanout |

**Tool-call validation**: only whitelisted tools allowed by Injection Guard preflight. Tool outputs are Pydantic-validated; any validation failure goes through the §17 retry/fallback chain.

---

### 12. Cycle Data Semantics

For every bounded cycle (PRD §Cycle Bounds), the table specifies **what flows on each iteration**, **what increments**, and **what terminates the cycle**.

| Cycle | Flowing artefact (per iter) | State increments | Per-iter cost guard | Termination |
|-------|-----------------------------|------------------|---------------------|-------------|
| Editor↔Critic (≤3) | `current_draft` (overwrite), `critic_history` (append) | `iteration_count["editor_critic"] += 1` | LLM tier check | iter > 3 OR ΔCritic < 5% OR target met |
| Researcher re-invoke (≤2) | `research_brief` (overwrite) | `iteration_count["researcher"] += 1` | search-API budget | iter > 2 OR factual_accuracy = 100% |
| Human↔Editor (≤5) | `feedback_history` (append), `current_draft` (overwrite) | `iteration_count["human_editor"] += 1` | none (human-paced) | iter > 5 OR user "approve" |
| Safety re-run (≤2) | `safety_report` (overwrite) | `iteration_count["safety"] += 1` | none | iter > 2 → force `block` |

**Anti-thrash guarantee.** Because `iteration_count` is single-writer (Supervisor) and each cycle requires a Supervisor hop, no cycle can advance without a guard check.

---

### 13. Human Checkpoint Data Flow

```mermaid
sequenceDiagram
    autonumber
    participant SUP as Supervisor
    participant HC as Human Checkpoint (interrupt)
    participant NOT as Notifier (Telegram/Discord/Slack/email)
    actor U as User
    SUP->>HC: invoke (full bundle: draft+visuals+safety+critic_history)
    HC->>NOT: send compact summary + deep-link
    NOT-->>U: push (≤30s SLA per US-04)
    alt User responds within 30 min
        U->>HC: approve | feedback NL
        HC->>SUP: feedback_history += UserFeedback
    else 30 min timeout
        NOT-->>U: re-notify (escalation 1)
    else 60 min timeout
        NOT-->>U: re-notify (escalation 2)
    else 120 min timeout
        HC->>SUP: auto-pause (no auto-publish)
    end
```

**Payload to user (compact).** title, top-line metrics (Critic score, CLIP, Safety risk_score), 3 best-paragraph excerpts, image thumbnails, deep-link to full draft. **No raw PII** in notifications.

**Payload from user.** Free-form NL → parsed by Supervisor's LLM fallback into one of: `{approve, revise(target_section, instruction), reject, escalate}`.

---

### 14. Content Safety & WeChat Policy Flow

```mermaid
flowchart LR
    DRAFT[current_draft + visual_assets] --> MOD[Grok-4 moderation]
    DRAFT --> MM[MiniMax safety tools]
    DRAFT --> CN{Target = WeChat?}
    CN -- yes --> ZH[Zhipu GLM-5.1 + CN toxicity classifier]
    CN -- no --> SKIP[skip CN gate]
    MOD --> AGG[Aggregator]
    MM --> AGG
    ZH --> AGG
    SKIP --> AGG
    AGG --> SO[SafetyOutput<br/>passed, risk_score, flags, wechat_policy_safe, recommended_action]
    SO -->|approve| HC[Human Checkpoint]
    SO -->|revise iter≤2| ED[Editor]
    SO -->|block / 3rd revise| ESC[Force escalate to Human]
```

**WeChat policy rule set** is YAML-versioned and quarterly-reviewed (PRD §WeChat Policy Engine). The **authoritative WeChat publish gate** is `SafetyOutput.wechat_policy_safe` — produced by the Safety Agent and re-checked by `tool:publish_wechat` immediately before POST. The Writer-authored `WriterOutput.wechat.censorship_safe` is an **advisory hint only** and never substitutes for `SafetyOutput.wechat_policy_safe`; on disagreement, the Safety-Agent value wins (PRD v1.4 §WeChat Policy Engine; ADR-0027).

---

### 15. Analytics Closed-Loop Flow

```mermaid
flowchart TB
    PB[Publisher] -->|publish_receipt URL+post_id+ts| AN[Performance Analyst]
    AN -->|t+1h, t+6h, t+24h| API[(Platform Analytics APIs)]
    API --> RAW[raw engagement metrics]
    RAW --> NORM[Normaliser → PerformanceMetrics]
    NORM --> BASE[Compare vs historical baseline]
    BASE --> DELTA[engagement_delta · sentiment_delta]
    DELTA --> WMEM[(Chroma · performance_metrics)]
    DELTA --> WSTYLE[(Chroma · style_keywords reweighted)]
    WMEM -.feedback.-> SUP[Supervisor of NEXT thread]
    WSTYLE -.feedback.-> TS[Topic Selector of NEXT thread]
    DELTA --> RPT[24h report → user via messages]
```

#### 15.1 Sampling Schedule
- **t+1h**: early signal pull (best-effort, may fail silently).
- **t+6h**: primary pull; partial allowed.
- **t+24h**: authoritative pull; report sent to user (US-05 SLA).

#### 15.2 Closed-Loop Effect on Future Threads
- `performance_metrics` ⇒ Topic Selector ranking (§4.3) and Quality Critic's "Engagement Potential" historical regression (PRD rubric).
- `style_keywords` weights ⇒ Writer prompt context and Visual Artist style lock.

---

### 16. PII Redaction & Prompt-Injection Sanitization Pipeline

```mermaid
flowchart LR
    IN[User input / Scout output / Tool output] --> RX[Regex blocklist]
    RX --> LG[Llama-Guard-style classifier]
    LG --> MODP[Grok-4 moderation prompt]
    MODP --> DEC{decision}
    DEC -->|safe| PASS[forward to next stage]
    DEC -->|risky| RDC[redact / mask]
    DEC -->|hostile| BLK[block + alert]
    RDC --> PASS
    BLK -.event.-> LF[(Langfuse PII-redacted)]
```

**Boundaries where redaction/sanitisation runs (defense-in-depth).**

| Boundary | Purpose | Tools |
|----------|---------|-------|
| Stage 0 Ingress | Block injection from user | regex + Llama-Guard + tool whitelist preflight |
| Scout output → state | Block injection from external sources | regex + classifier on each `TrendCandidate.text` |
| Memory write | Strip PII before embedding | regex + Grok-4 mod |
| Langfuse export | Strip PII from traces | redaction middleware (10 % sample) |
| Human notification payload | No raw PII in push channels | summariser drops named entities by default |

**Determinism guarantee.** All redaction operations are deterministic (no temperature on the classifier prompt; cached by content hash) so replay produces byte-identical state.

---

### 17. Failure Modes, Retries, Fallbacks (Data View)

| Failure | Detected By | Data Action | Retry Policy | Escalation |
|---------|-------------|-------------|--------------|------------|
| Pydantic validation fail (any node) | Output validator | Discard invalid output; do **not** mutate state | Fallback chain Grok-4 → Claude Opus → Zhipu GLM → MiniMax → DeepSeek (×3 max) | Notify user; route to Human |
| LLM rate limit / timeout | LiteLLM | No state change | Exp. backoff + fallback chain | Same |
| Grok Imagine unavailable | tool error | No `visual_assets` write | MiniMax fallback + cached refs; queue retry every 60 s | Budget cap may abort |
| Vector DB / Memory down | health check | Degrade to in-memory cache | Pause new sessions until restored | Alert user |
| Human SLA timeout (30/60/120 min) | interrupt timer | Append escalation events to `messages` | Repeated notifications | Auto-pause; never auto-publish |
| Publish API error | tool error | Rollback draft transaction | Retry × 1 | Save to local Drafts/ + report |
| Supervisor crash | process supervisor | Resume from last checkpoint | Re-derive routing from YAML | Same thread, no re-publish (idempotency key blocks dup) |
| Schema validation fail on resume (state migration) | startup migration | Refuse to start; require migration script | n/a | Operator action |
| Cycle guard exceeded | Supervisor | Force route to Human | n/a | Human takes over |
| Cost cap exceeded ($20 hard cap) | LiteLLM | Pause thread | n/a | Notify user |

**Crash invariants.** External side effects are gated by idempotency keys derived from `(thread_id, stage, iteration_count[stage])`. A crash between "side effect committed" and "checkpoint persisted" is recoverable: the idempotency key prevents duplicate publishes / image generations on replay.

---

### 18. Latency & Cost Budget per Stage

Aligned with PRD NFR (≤ 45 min p50; stretch ≤ 8 min for text+3 images+1 short video) and per-piece cost ($6–12, hard cap $20).

| Stage | Latency budget (p50) | Cost budget | Dominant driver |
|-------|----------------------|-------------|-----------------|
| Ingress + Supervisor | < 1 s each | ~$0.00 | YAML eval + small LLM only on fallback |
| Scout | 5–20 s | $0.05 | Parallel API calls |
| Topic Selector | 1–3 s | $0.05 | Small LLM scoring |
| Researcher | 30–90 s | $0.10–0.20 | Web search + RAG + LLM synthesis |
| Writer | 30–90 s | $0.30 | Long-context generation (Grok-4 / Claude) |
| Visual Artist | 60–180 s × N | $1.20 (3 images) / $4–8 (video) | Image / video gen |
| Editor | 20–60 s × iter | $0.10/iter | Targeted regen |
| Critic | 10–30 s × iter | $0.10/iter | Claude Opus rubric |
| Safety | 10–30 s | $0.05 | Mod prompt + classifiers |
| Human Checkpoint | human-paced | $0.00 | n/a |
| Publisher | 1–5 s × platform | $0.00 | API write |
| Analyst | offline (≤ 24 h SLA) | $0.05 | Analytics pull |
| **Total (text-only)** | **3–8 min** | **~$1** | — |
| **Total (text + visuals)** | **8–20 min** | **$6–12** | — |
| **Total with video** | **10–45 min** (stretch ≤ 8 min) | **$10–20** | Video provider queue |

**Budget enforcement.** LiteLLM tags every call with `thread_id`; an 80 % warning and 100 % hard cap are evaluated by the Supervisor before each costly hop (Visual Artist, video gen). Over-budget threads are paused and surfaced to the user.

---

### 19. Idempotency, Ordering & Replay Guarantees

| Guarantee | Mechanism |
|-----------|-----------|
| **Idempotent external writes** | Tool-level idempotency key `f"{thread_id}:{stage}:{iteration_count[stage]}"`; receivers (Medium/WeChat/X publishers, image gen, notifications) dedupe. |
| **Deterministic routing on replay** | YAML-first Supervisor; LLM fallback is content-addressed (cached by prompt hash) so a second eval returns the same `RoutingDecision` for identical inputs. |
| **Append reducer ordering** | Checkpoint `checkpoint_id` (ULID) preserves total order across cycles. |
| **No duplicated publishes** | Publisher checks Chroma for an existing `PublishReceipt` keyed by `(thread_id, platform)` before POST. |
| **Safe re-run from any checkpoint** | All state is checkpointed; Ephemeral state is rebuilt; tool caches keyed by inputs. |
| **Schema version migration** | Vector DB collection name encodes version (`pred17ator_v{N}`); checkpoint schema version stored alongside; mismatched versions refuse to load and trigger a documented migration. |

---

### 20. Configuration & Versioning of Flow Artifacts

All flow-defining artefacts live under `config/` (Git-tracked), versioned with semantic versioning, and accompanied by `CHANGELOG-config.md`.

| Artefact | Path | Owner | Change-control |
|----------|------|-------|----------------|
| Routing rules | `config/routing-v{maj.min}.yaml` | Architect | PR + golden-set regression |
| Cycle bounds | `config/cycles-v{maj.min}.yaml` | Architect | PR + load-test |
| Critic rubric | `config/critic-rubric-v{maj.min}.yaml` | Data Scientist | PR + Spearman ≥ 0.7 gate |
| Safety thresholds | `config/safety-v{maj.min}.yaml` | Security Lead | PR + red-team set ≥ 0.95 P/R |
| WeChat policy | `config/safety-cn-v{maj.min}.yaml` | Security Lead | Quarterly review |
| Model routing | `config/models-v{maj.min}.yaml` | Lead Engineer | PR + cost regression |
| Prompts | `prompts/v{maj.min}/*.yaml` | Prompt Engineer | PR + offline eval |
| Memory schema version | encoded in collection name | Data Engineer | Migration script required |

---

### 21. Phase 1 / 2 / 3 Flow Differences

| Stage | Phase 1 (MVP) | Phase 2 | Phase 3 |
|-------|---------------|---------|---------|
| Ingress + Injection Guard | ✅ | ✅ | ✅ |
| Supervisor (deterministic) | ✅ | ✅ | ✅ |
| Scout | ✅ scheduled or on-demand (basic) | ✅ + sentiment fan-out | ✅ + scheduled cron + on-demand |
| Topic Selector | ✅ | ✅ | ✅ historical regression |
| Researcher | ✅ | ✅ | ✅ |
| Writer | ✅ single platform | ✅ all 3 platforms | ✅ |
| Visual Artist | ❌ | ✅ Grok Imagine + CLIP gate | ✅ |
| Editor ↔ Critic | ✅ | ✅ + Visual Synergy dim | ✅ |
| Content Safety | ❌ | ✅ | ✅ |
| Human Checkpoint | ✅ push notification | ✅ + WeChat-mandatory approval | ✅ |
| Publisher | ✅ Medium **or** WeChat (user choice) | ✅ Medium + WeChat + X | ✅ |
| Performance Analyst | ❌ | ❌ | ✅ closed-loop analytics |
| Memory layer | ✅ Chroma | ✅ + visual_references | ✅ + performance_metrics |

---

### 22. PRD ↔ Pipeline Traceability Matrix

| PRD Anchor | Pipeline Section | Stage(s) |
|------------|------------------|----------|
| US-01 (topic in 60 s) | §4.2, §4.3, §18 | 2, 3 |
| US-02 (partial regen) | §4.7, §9 | 7 |
| US-03 (CLIP ≥ 0.85) | §4.6, §11, §17 | 6 |
| US-04 (notification ≤ 30 s) | §4.10, §13 | 10 |
| US-05 (24 h report) | §4.12, §15 | 12 |
| Cycle Bounds | §12 | 7, 8, 9, 10 |
| RoutingDecision | §4.1, §6, §19 | 1 |
| GraphState (verbatim) | §5, §6 | all |
| WriterOutput (verbatim) | §4.5, §9 | 5 |
| SafetyOutput (verbatim) | §4.9, §14 | 9 |
| Memory Layer Spec | §10 | 12 + readers |
| Prompt-Injection Defense | §16 | 0 + tool boundary |
| WeChat Policy Engine | §14 | 9 + 11 |
| Observability (Langfuse 10 %, PII) | §16 | cross-cutting |
| Cost Model ($6–12, $20 cap) | §18 | cross-cutting |
| Resilience patterns | §17, §19 | cross-cutting |
| Implementation Phases | §21 | all |

---

### Appendix A — Quick Reference: GraphState Field Cheat-Sheet

| Field | Reducer | Writers | Readers | Checkpointed |
|-------|---------|---------|---------|--------------|
| `messages` | `add_messages` | Ingress, Human, Publisher, Analyst | all | yes |
| `user_demand` | overwrite | Ingress | all | yes |
| `topic_proposal` | overwrite | Scout, Topic Selector | Researcher, Writer, Critic | yes |
| `research_brief` | overwrite | Researcher | Writer, Editor, Critic | yes |
| `current_draft` | overwrite | Writer, Editor | Visual, Critic, Safety, Publisher | yes |
| `visual_assets` | overwrite | Visual Artist | Editor, Safety, Publisher | yes |
| `safety_report` | overwrite | Safety | Supervisor, Human | yes |
| `critic_history` | append | Critic | Editor, Supervisor | yes |
| `feedback_history` | append | Human | Writer, Editor, Supervisor | yes |
| `routing_decision` | overwrite (single-writer) | Supervisor | runtime | yes |
| `iteration_count` | overwrite (single-writer) | Supervisor | Supervisor | yes |
| `tool_cache`, `prompt_render_buffer` | n/a | runtime | runtime | **no** (Ephemeral) |

### Appendix B — Glossary

- **Bounded cycle** — a loop with explicit termination guard (PRD §Cycle Bounds).
- **Checkpointer** — LangGraph component that persists `GraphState` (SqliteSaver / PostgresSaver).
- **Compact summary** — the redacted, metric-first view sent to humans on checkpoint.
- **Ephemeral state** — fields explicitly excluded from the checkpoint schema (PRD verbatim).
- **Idempotency key** — `f"{thread_id}:{stage}:{iteration_count[stage]}"`.
- **Single-writer field** — a `GraphState` field that only the Supervisor may mutate.
- **Superstep** — one LangGraph execution step containing one or more parallel node invocations.
- **Thread** — one campaign / one full pipeline run.

<!-- End of Document — pred17ator Data Pipeline & Flow Specification v1.0 -->

<!-- Doc version: 2.0 · Last updated: 2026-12-22 · Status: Living (Append-only Ledger) · Owner: Lead Engineer · Source of truth: PRD v2.0 + HLD v2.0 + Pipeline Spec v2.0 + Feature Spec v2.0 + UI Spec v2.0 + Standards v2.0 + Contract Spec v2.0 + Prompt Catalog v2.0 + Test Plan v2.0 -->
<!-- v2.0 changelog: Clarified inline single-file ADR storage (all ADRs live in docs/10_architecture_decision_records.md; no docs/adr/ directory or scripts/adr_lint.py exists); synced §8 Index Table with previously omitted ADR-0022, ADR-0035, ADR-0036, ADR-0037, ADR-0038 and updated Superseded statuses while keeping all historical accepted ADR bodies immutable; appended ADR-0040 (Python 3.14.11 + uv 0.14.0+), ADR-0041 (100% X-Only Scope), ADR-0042 (FastAPI + React 19 Hybrid X Studio on :8000), ADR-0043 (Dual-Provider OpenRouter + Direct Gemini API, Gemini 4 Neon with Default Max Thinking Level, Nano Banana 3, Google Gemini Omni 1.2 Flash Video, Dynamic Model Catalog), and ADR-0044 (Persistent SQLite $5.00 Global Budget Guard & AsyncSqliteSaver WAL Checkpointer). -->
<!-- v1.4 changelog: New **ADR-0032** records dual formatter strategy (ruff-format + black with code restructuring guidelines). New **ADR-0033** records phase-gated CI pipeline scope (Phase 0 implements 9 of Doc #12 §16's 17 gates, 1 of Doc #9 §21's 5 workflows). -->
<!-- v1.3 changelog: New **ADR-0030** amends ADR-0018 minimum uv version from 0.4+ to 0.11.10+ (required for Python 3.13.13 support). New **ADR-0031** records src-layout + 5-layer import-linter architecture enforced from TASK-001. Removed MIT License — project is proprietary. -->
<!-- v1.2 changelog: ADR-0001 amended (LangGraph baseline 0.6+ → 1.1+); new **ADR-0029** records the 0.6 → 1.1 baseline upgrade with rollback plan. -->
<!-- v1.1 changelog: ADR-0027 = WeChat publish gate authority on `SafetyOutput.wechat_policy_safe` (advisory `WriterOutput.wechat.censorship_safe` retained as a hint) — Accepted; the prior placeholder "Streamlit→Next.js re-platform" entry is renumbered to ADR-0028 to keep the WeChat-policy-gate ADR id stable across PRD v1.4, HLD v1.1, Doc #3, Doc #4, Doc #7, Doc #9, and Doc #12. -->
# Architecture Decision Records — pred17ator

> **Scope.** Document **#10** of the project inventory. The authoritative, append-only ledger of every significant architectural, technological, process, and policy decision taken on **pred17ator**. Each ADR is a *short, permanent, immutable* record that explains *why* — the *what* lives in the design docs (#2–#9) and the source of truth (PRD v1.3). When a decision is revisited, the original ADR is **never edited**; instead a new ADR is written that **supersedes** the older one (the older one is marked `Superseded by ADR-NNNN` but otherwise preserved verbatim).
>
> **Fidelity rule.** Every ADR cites at least one PRD anchor and the Feature/Business-Rule/AT IDs it affects. On conflict: **PRD > HLD > Pipeline Spec > Feature Spec > Contract Spec > Prompt Catalog > Test Plan > this document > individual ADRs**. The reverse is true at decision authoring time: an ADR may *propose* a change to upstream documents, but until the upstream is updated, the upstream wins.
>
> **Hard rules.** (1) **Append-only** — never delete or rewrite an accepted ADR; only supersede. (2) **One decision per ADR** — no omnibus records. (3) **Self-contained** — an ADR must read in isolation; copy enough context. (4) **Numbered monotonically** — `ADR-0001`, `ADR-0002`, … with no gaps and no reuse. (5) **Status lifecycle** — `Proposed → Accepted → (Deprecated | Superseded)`; `Rejected` ADRs are also kept (negative knowledge has value). (6) **Reviewed within 7 days** of `Proposed`. (7) Every ADR ends with a **Consequences** section that calls out *both* positive and negative outcomes.
>
> **Audience.** Lead engineers, architects, future contributors and AI coding agents who need to understand *why* the system looks the way it does without re-running the original debates.
>
> **Format baseline.** This catalog adopts the **MADR 4.0 (May 2026 revision)** template — a Markdown Any Decision Record schema widely adopted across LangGraph/LangChain ecosystems — augmented with three project-specific fields: `PRD Anchors`, `Feature/AT IDs`, and `Reversibility` (one-way / two-way door, after Bezos).

---

### 1. Document Map & Reading Order

| § | Section | Question Answered |
|---|---------|-------------------|
| 2 | ADR Process & Lifecycle | "How do we author, review, and retire decisions?" |
| 3 | ADR Template (MADR 4.0 + project extensions) | "What goes in every ADR?" |
| 4 | Status Definitions & State Machine | "What does each status mean?" |
| 5 | Numbering, Filenames & Storage Layout | "Where do ADRs live on disk?" |
| 6 | Cross-Referencing Conventions | "How do ADRs link to each other and to the design docs?" |
| 7 | Reversibility Classification (Type-1 vs Type-2 doors) | "How urgently must we get this right?" |
| 8 | ADR Index (master table) | "What decisions exist?" |
| 9 | Initial ADRs (ADR-0001 … ADR-0020) | "The decisions themselves" |
| 10 | Open / In-Flight Decisions | "What is still being debated?" |
| 11 | Superseded & Rejected Records | "What did we change our mind on?" |
| 12 | Tooling, Linting & CI Enforcement | "How is the catalog kept clean?" |
| 13 | Phase 1 / 2 / 3 Roadmap of ADRs | "When is each decision due?" |
| 14 | Traceability Matrix (ADR ↔ PRD ↔ Doc# ↔ Feature/AT) | "Where is each decision bound?" |
| A | Appendix A — Blank ADR Template (copy-paste) | — |
| B | Appendix B — Pre-commit hook & CI script reference | — |
| C | Appendix C — Glossary delta | — |

---

### 2. ADR Process & Lifecycle

#### 2.1 When to write an ADR
Write an ADR whenever a decision satisfies **any** of:
- Changes a public contract (Pydantic schema, tool signature, prompt slot — see Doc #7, Doc #8).
- Picks among ≥ 2 viable technologies, libraries, or providers (e.g., Chroma vs Qdrant vs pgvector).
- Sets a numerical threshold that gates a release (CLIP ≥ 0.85, Spearman ρ ≥ 0.7, $20 cost cap, 30/60/120 escalation ladder).
- Establishes a process or policy that constrains future code (Python 3.13, no-auto-publish, single-writer invariant).
- Is reasonably **likely to be questioned** by a future contributor in 6+ months.

If the change is purely cosmetic, mechanical, or a one-line bug-fix → **no ADR**; a Conventional Commit is sufficient.

#### 2.2 Workflow
```
draft (PR) ──► Proposed ──► (review ≤ 7 days) ──► Accepted
                  │                                  │
                  └──► Rejected                      ├──► Deprecated  (decision no longer relevant)
                                                     └──► Superseded  (replaced by new ADR-NNNN)
```

1. **Draft.** Author copies `Appendix A` and appends a new `### ADR-NNNN — <Title>` section at the end of `docs/10_architecture_decision_records.md`, adds the corresponding row in §8 Index and §14 Traceability Matrix, and opens a PR titled `docs(adr): ADR-NNNN <title>`.
2. **Review.** At minimum two reviewers from `CODEOWNERS`: one Architect-track and one Engineer-track. Reviewers MUST challenge at least one of {drivers, alternatives, consequences}. SLA: 7 calendar days.
3. **Decision meeting** (only if PR comments are not converging within 7 days). Outcome recorded inside the ADR's `Decision Outcome` section.
4. **Merge.** On approval, status flips `Proposed → Accepted` and the ADR body becomes immutable. The number is frozen.
5. **Living index update.** The author updates §8 Index and marks any superseded ADR's front-matter `Status:` line (`Superseded by ADR-NNNN`) in the same PR without editing the superseded ADR's body.

#### 2.3 Immutability rule (the hard one)
After `Accepted`, an ADR's body MUST NOT be edited except to:
- Add `Superseded by ADR-NNNN` / `Deprecated on YYYY-MM-DD` notes in the front-matter status block.
- Fix typos that do not change meaning (Conventional Commit prefix `docs(adr): typo` is required).

All other changes require a **new ADR** that supersedes the old one.

---

### 3. ADR Template (MADR 4.0 + project extensions)

Every ADR uses **exactly** the following sections, in this order:

```markdown
# ADR-NNNN — <Title in sentence case>

- **Status:** Proposed | Accepted | Rejected | Deprecated | Superseded by ADR-MMMM
- **Date:** YYYY-MM-DD (proposed) · YYYY-MM-DD (accepted)
- **Deciders:** @handle1, @handle2, @handle3
- **Consulted:** @handle4 (security), @handle5 (UX)
- **Informed:** team-eng, team-product
- **Reversibility:** Type-1 (one-way door) | Type-2 (two-way door)
- **PRD Anchors:** §<section>, §<section>
- **Feature/AT IDs:** F-NN, AT-NNN, BR-NN
- **Supersedes:** —  /  ADR-MMMM
- **Superseded by:** —  /  ADR-MMMM

## Context and Problem Statement
<1-3 paragraphs. State the forces at play, the constraints, and the question being answered.>

## Decision Drivers
- <Driver 1 — e.g., must run on 8-vCPU/16 GB VPS>
- <Driver 2 — e.g., open-source-only constraint (PRD §Tech Stack)>
- <Driver 3>

## Considered Options
1. **Option A** — <one-line summary>
2. **Option B** — <one-line summary>
3. **Option C** — <one-line summary>

## Decision Outcome
**Chosen option:** *Option X*, because <one or two sentences justifying the trade-off>.

### Positive Consequences
- <e.g., zero infra cost in Phase 1>
- <e.g., aligns with existing Pydantic-first culture>

### Negative Consequences / Risks
- <e.g., requires migration to Postgres for Phase 3 scale>
- <Mitigation: ADR-NNNN documents the migration trigger>

## Pros and Cons of the Options
### Option A
- 👍 <pro>
- 👎 <con>
### Option B
- 👍 <pro>
- 👎 <con>
### Option C
- 👍 <pro>
- 👎 <con>

## Validation
<How will we know this decision was right? Metrics, tests, AT IDs, KPIs from PRD §Success Metrics.>

## Links
- PRD §<anchor>
- Doc #<n> §<n>
- Related ADRs: ADR-NNNN, ADR-MMMM
- External: <RFC, paper, vendor docs>
```

#### 3.1 Why MADR 4.0
- Markdown-native, GitHub-renderable, no toolchain lock-in.
- "Pros and Cons of the Options" forces explicit trade-off articulation — the single most-cited cause of ADR usefulness in long-term project archaeology.
- Consulted/Informed (RACI light) makes the decision audit-trail explicit without ceremony.
- The 4.0 (May 2026) revision adds the `Reversibility` field, aligned with Amazon's two-way-door framing — critical for a multi-agent system where some choices (e.g., Pydantic v2) are deeply embedded while others (e.g., notification channel) are trivially swappable.

---

### 4. Status Definitions & State Machine

| Status | Meaning | Allowed transitions |
|--------|---------|---------------------|
| **Proposed** | Draft under review; **not yet binding**. Code MUST NOT depend on it. | → Accepted, → Rejected |
| **Accepted** | Binding. Code, tests, and CI MUST honour it. Body is immutable. | → Deprecated, → Superseded |
| **Rejected** | Reviewed and declined. Body is immutable; kept as negative knowledge. | (terminal) |
| **Deprecated** | Was Accepted but is no longer relevant (e.g., the feature it described was removed). Not replaced. | (terminal) |
| **Superseded by ADR-MMMM** | Replaced by a newer decision. Body is immutable; readers MUST follow the link. | (terminal) |

**Invariant.** An ADR's body is immutable from the moment it leaves `Proposed`. Only the front-matter status fields may be appended.

---

### 5. Numbering, Filenames & Storage Layout

#### 5.1 Storage
All Architecture Decision Records live **inline inside this single authoritative file**:

```text
docs/
└── 10_architecture_decision_records.md   # Authoritative inline ledger + §8 Index + Appendix A template
```

> **Storage Note (v2.0 reconciliation):** Early design drafts anticipated splitting ADRs into per-file Markdown records under `docs/adr/NNNN-*.md` managed by `scripts/adr_lint.py` / `scripts/adr_next_number.py`. Neither `docs/adr/` nor those helper scripts exist in the repository; every ADR from `ADR-0001` through `ADR-0044` is stored inline in `docs/10_architecture_decision_records.md` for single-file searchability and atomic PR review.

#### 5.2 Heading format
`### ADR-NNNN — <Title>` (or `#### ADR-NNNN — <Title>` in §9) where `NNNN` is the **zero-padded 4-digit** decision number, monotonically assigned at PR open time. Numbers are **never reused**, even if an ADR is rejected.

#### 5.3 Number assignment
Authors pick the next unused integer above the highest row in §8 Index. Race conditions between concurrent PRs are resolved by the PR that merges second rebasing and incrementing its number.

---

### 6. Cross-Referencing Conventions

- **Within ADRs:** `ADR-0007` (uppercase, dash, zero-padded), resolving to its section heading in `docs/10_architecture_decision_records.md`.
- **From design docs:** Always reference both number and short title on first mention: `ADR-0003 (Chroma as MVP vector store)`.
- **From code:** Permitted in module docstrings only, of the form `# See ADR-0007.` Never in inline code where it could rot.
- **From commit messages:** Conventional Commits scope = `adr` for new/superseding ADRs; trailer `Refs: ADR-NNNN` for code that implements an ADR.

---

### 7. Reversibility Classification

Borrowed from Bezos's two-door framing and adapted for AI systems where *contract* changes are particularly costly:

| Type | Meaning | Examples in pred17ator | Review intensity |
|------|---------|------------------------|------------------|
| **Type-1 (one-way door)** | Reversal cost is high; hidden coupling likely. Treat as a public-API change. | `GraphState` schema, Pydantic anchor models, Python version, prompt-injection guard model, idempotency-key contract. | ≥ 2 senior reviewers, mandatory consulted: security, QA. |
| **Type-2 (two-way door)** | Easily reversed; local impact. | Notification channel order, individual prompt few-shot examples, Streamlit theme tokens, log levels. | 1 reviewer; merge can fast-track. |

The `Reversibility` field is **mandatory** in every ADR.

---

### 8. ADR Index (master table)

The table below is the **authoritative living index** for all accepted and superseded ADRs recorded inline in `docs/10_architecture_decision_records.md`. New ADRs are appended in numeric order alongside their §8 row.

| # | Title | Status | Date | Reversibility | PRD Anchor(s) | Supersedes | Superseded by |
|---|-------|--------|------|---------------|---------------|------------|---------------|
| 0001 | LangGraph as the orchestration framework | Accepted | 2026-05-04 | Type-1 | §High-Level Architecture, §Tech Stack | — | — |
| 0002 | Deterministic Supervisor router with LLM fallback | Accepted | 2026-05-04 | Type-1 | §Supervisor Design | — | — |
| 0003 | Chroma as MVP vector store, Pinecone path documented | Accepted | 2026-05-04 | Type-2 | §Memory Layer | — | — |
| 0004 | CLIP cosine ≥ 0.85 as style-consistency gate | Accepted | 2026-05-04 | Type-1 | §Evaluation Strategy, US-03 | — | — |
| 0005 | Python 3.13.13 enforced project-wide | Superseded by ADR-0040 | 2026-05-04 | Type-1 | Doc #6 §3 | — | ADR-0040 |
| 0006 | Pydantic v2 strict-mode as the universal contract layer | Accepted | 2026-05-04 | Type-1 | §Data Models & Schemas | — | — |
| 0007 | Cycle Bounds 3 / 2 / 5 / 2 with single-writer `iteration_count` | Accepted | 2026-05-04 | Type-1 | §Cycle Bounds | — | — |
| 0008 | LangGraph SqliteSaver (MVP) → Postgres (prod) checkpointing | Accepted (amended by ADR-0044) | 2026-05-04 | Type-2 | §Data Models & Schemas (reducer notes) | — | ADR-0044 (amended) |
| 0009 | OpenRouter primary + LiteLLM fallback chain (historical 5-vendor chain) | Superseded by ADR-0043 | 2026-05-04 | Type-2 | §Error Handling & Resilience, §Core Mechanisms | — | ADR-0039, ADR-0043 |
| 0010 | High-stakes default model routing for Critic, Safety, Supervisor | Superseded by ADR-0043 | 2026-05-04 | Type-2 | §Core Mechanisms (Model Routing) | — | ADR-0039, ADR-0043 |
| 0011 | No-auto-publish + 30/60/120 min escalation ladder | Accepted | 2026-05-04 | Type-1 | §Human Checkpoint & Supervisor Resilience, US-04 | — | — |
| 0012 | Hard cost cap per campaign (historical $20 cap), warn at 80 % | Superseded by ADR-0044 | 2026-05-04 | Type-2 | §NFRs, §Per-Piece Cost Model | — | ADR-0044 |
| 0013 | Idempotency key `f"{thread_id}:{stage}:{iteration_count[stage]}"` for every external side effect | Accepted | 2026-05-04 | Type-1 | §Error Handling & Resilience | — | — |
| 0014 | Pre-Supervisor injection-guard layer (classifier + regex blocklist) | Accepted | 2026-05-04 | Type-1 | §Security & Prompt-Injection Defense | — | — |
| 0015 | Legacy MVP frontend choice; SPA deferred to Phase 3 | Superseded by ADR-0042 | 2026-05-04 | Type-2 | §Tech Stack | — | ADR-0042 |
| 0016 | YAML + Jinja2 prompt library under `/prompts/v{MAJOR}.{MINOR}/` (no inline strings) | Accepted | 2026-05-04 | Type-1 | §Prompt Strategy & Library | — | — |
| 0017 | Critic rubric weights frozen at 25 / 20 / 20 / 15 / 10 / 5 / 5 | Accepted | 2026-05-04 | Type-1 | §Quality Critic Rubric | — | — |
| 0018 | `uv` as the canonical Python package manager | Accepted | 2026-05-04 | Type-2 | Doc #6 §4 | — | — |
| 0019 | Self-hosted Langfuse with PII redaction + 10 % prod sampling | Accepted | 2026-05-04 | Type-2 | §Observability | — | — |
| 0020 | Docker Compose for MVP; Kubernetes optional > 50 daily runs | Accepted | 2026-05-04 | Type-2 | §Tech Stack, §NFRs (Scalability) | — | — |
| 0022 | CN toxicity classifier: hybrid keyword + local model | Superseded by ADR-0041 | 2026-06-19 | Type-2 | §Open Questions (CN classifier) | — | ADR-0041 |
| 0027 | Historical CN platform publish-gate authority | Superseded by ADR-0041 | 2026-05-05 | Type-1 | §Safety & Content Moderation, §Publishing Gate | — | ADR-0041 |
| 0029 | LangGraph baseline upgrade 0.6 → 1.1 (the 2026 stable line) | Accepted | 2026-05-06 | Type-2 | §Tech Stack & Dependencies, §High-Level Architecture | — | — |
| 0030 | `uv` minimum version 0.11.10+ (historical Python 3.13 pin) | Superseded by ADR-0040 | 2026-05-07 | Type-2 | Doc #6 §4 | ADR-0018 (amended) | ADR-0040 |
| 0031 | `src/` layout + 5-layer import-linter architecture | Accepted | 2026-05-07 | Type-1 | Doc #6 §5, HLD §4.2 | — | — |
| 0032 | Dual formatter strategy: ruff-format + black with code restructuring | Accepted | 2026-05-07 | Type-2 | Doc #6 §7, §15 | — | — |
| 0033 | Phase-gated CI pipeline scope (foundational subset in `.github/workflows/pr.yml`) | Accepted | 2026-05-07 | Type-2 | Doc #6 §19, Doc #9 §17, Doc #12 §16 | — | — |
| 0034 | CVE-driven dependency upgrade: langgraph-checkpoint 2.1.2 → 4.0.3, langgraph-checkpoint-sqlite 2.0.11 → 3.0.3 | Accepted | 2026-05-07 | Type-2 | §Tech Stack & Dependencies | ADR-0029 (amended) | — |
| 0035 | User-selectable diffusion model adapter protocol | Superseded by ADR-0043 | 2026-06-19 | Type-2 | §Tech Stack, §Core Mechanisms, US-03 | ADR-0021 | ADR-0043 |
| 0036 | `XSearchTool` egress proxy support (`HTTPS_PROXY` + `NO_PROXY`) | Accepted | 2026-06-20 | Type-2 | §Scout Agent, §Researcher Agent | — | — |
| 0037 | Offline deterministic ChromaStore embedder (`_offline_embed`) | Accepted | 2026-06-20 | Type-2 | §Memory Layer | — | — |
| 0038 | X API v2 query sanitisation layer (`sanitise_x_query`) | Accepted | 2026-06-20 | Type-1 | §Scout Agent, §Researcher Agent | — | — |
| 0039 | Historical 4-model fallback chain migration | Superseded by ADR-0043 | 2026-06-20 | Type-2 | §Error Handling & Resilience, §Core Mechanisms | ADR-0009, ADR-0010 | ADR-0043 |
| 0040 | Python 3.14.11 & `uv 0.14.0+` Runtime Baseline | Accepted | 2026-12-22 | Type-1 | Doc #6 §3–§4, CI Toolchain | ADR-0005, ADR-0030 | — |
| 0041 | 100% X-Only Platform Scope Simplification | Accepted | 2026-12-22 | Type-1 | PRD Scope, §Safety, §Publisher | ADR-0022, ADR-0027 | — |
| 0042 | FastAPI + React 19 / TypeScript / Vite / Tailwind CSS v4 Hybrid X Studio on `:8000` | Accepted | 2026-12-22 | Type-2 | §Tech Stack, Doc #5 UI/UX | ADR-0015, ADR-0028 | — |
| 0043 | Dual-Provider Architecture (OpenRouter + Direct Google Gemini API), Unified Gemini 4 Neon with Default Maximum Thinking Level (`"max"`), Nano Banana 3 Images, Google Gemini Omni 1.2 Flash Video, and Dynamic Live Model Catalog | Accepted | 2026-12-22 | Type-2 | §Core Mechanisms, §Visual Artist, §Error Handling | ADR-0009, ADR-0010, ADR-0035, ADR-0039 | — |
| 0044 | Persistent SQLite Global `$5.00` Budget Guard (`cost_ledger.sqlite`) & `AsyncSqliteSaver` WAL Checkpointer | Accepted | 2026-12-22 | Type-2 | §NFRs (Cost Control), §Data Models & Schemas | ADR-0012 (supersedes), ADR-0008 (amends) | — |

---

### 9. Initial ADRs (ADR-0001 … ADR-0020)

The following short, permanent records capture the *initial* set of architectural decisions taken at PRD v1.3 sign-off. Every ADR in this repository lives inline in `docs/10_architecture_decision_records.md`. Bodies have been compressed to one page each per the MADR 4.0 "succinct mode" (May 2026) and remain immutable once accepted.

---

#### ADR-0001 — LangGraph as the orchestration framework

- **Status:** Accepted · **Date:** 2026-05-04 · **Reversibility:** Type-1
- **PRD Anchors:** §High-Level Architecture, §Tech Stack & Dependencies
- **Feature/AT IDs:** F-01..F-17, AT-001..AT-110, BR-01, BR-07

**Context.** pred17ator is an explicitly cyclic, stateful, human-in-the-loop multi-agent system with Pydantic-typed messages, persistent checkpointing, and conditional routing. The PRD mandates "LangGraph + LangGraph Studio" as the orchestration baseline.

**Decision Drivers.** Native cycles & conditional edges; first-class persistent checkpointer (Sqlite/Postgres); built-in human-interrupt primitive; Studio visualiser; open-source; mature 1.x test harness; alignment with the Pydantic-first culture (Doc #6).

**Considered Options.** (a) LangGraph 1.1+ (originally 0.6+ at v1.1 of this document; upgraded — see ADR-0029); (b) CrewAI; (c) AutoGen 0.4; (d) Bespoke asyncio + state machine.

**Decision.** **LangGraph 1.1+** (originally **0.6+**; see ADR-0029 for the 2026-05-06 upgrade). Cycles, interrupts, and the checkpointer are native rather than bolted-on; CrewAI's role/task abstraction does not naturally express our `Editor↔Critic` bounded loop; AutoGen 0.4 lacks the Studio visualiser and persistent checkpointer parity; a bespoke engine would re-invent state-management we get for free.

**Positive.** Visual debugging via Studio; replay-from-checkpoint; aligns with PRD v1.3 verbatim; rich community 2026.
**Negative.** Couples us to LangChain Core upgrade cadence — mitigated by pinning in `uv.lock` and Doc #6 §4.
**Validation.** AT-021 (graph topology test), AT-070 (checkpoint replay), AT-101 (interrupt resume).

---

#### ADR-0029 — LangGraph baseline upgrade 0.6 → 1.1 (the 2026 stable line)

- **Status:** Accepted · **Date:** 2026-05-06 · **Reversibility:** Type-2
- **Supersedes:** — (amends ADR-0001 baseline)
- **PRD Anchors:** §Tech Stack & Dependencies, §High-Level Architecture
- **Feature/AT IDs:** AT-005 (toolchain version assertion), CI dep-resolve gate

**Context.** ADR-0001 v1.1 of this catalog pinned the orchestrator at **LangGraph 0.6.x** ("the 2026 release line"). Public PyPI evidence as of 2026-05-06 shows the project moved off the 0.x line: **LangGraph 1.0.0 GA shipped 2025-10-17** with an explicit "no breaking changes until 2.0" commitment from LangChain Inc., and the **1.1 series** is the current stable train (latest: **1.1.10** on 2026-04-27; `1.1.7` was yanked for a custom-callback-handler bug). The 0.6.x line is no longer the supported baseline.

**Decision Drivers.**
- Day-1 `uv lock` resolution against an actively maintained line (0.6.x receives only security back-ports).
- LangChain Inc.'s public stability commitment removes the historic "LangGraph breaks every release" risk that drove the original conservative 0.6 pin.
- Native APIs we rely on — `StateGraph`, `add_conditional_edges`, `interrupt()`, `SqliteSaver`/Postgres checkpointers, `Annotated[list[BaseMessage], add_messages]`, `langgraph.testing` harness — are unchanged across 0.6 → 1.x; the migration is a version bump, not a rewrite.
- API hygiene: `langgraph.prebuilt.create_react_agent` is deprecated in 1.x in favour of LangChain's `create_agent` — confirmed not used anywhere in this codebase (zero matches).

**Considered Options.** (a) Stay on `langgraph>=0.6,<0.7` and accept maintenance drift; (b) Jump to **`langgraph>=1.1,<2.0`** (this decision); (c) Track the 1.2 alpha line (`1.2.0a*`); (d) Pin a single exact version (`==1.1.10`).

**Decision.** **(b) — `langgraph>=1.1,<2.0`.** The `<2.0` ceiling honours LangChain Inc.'s public stability commitment; `>=1.1` brings in the stabilised 1.1 API surface and avoids the yanked `1.1.7` (the lower bound resolves to `1.1.8`+ in practice via `uv`'s yanked-aware solver). `langgraph-checkpoint-sqlite` upgraded to `>=3.0.1` (resolves CVE-2025-64439, CVE-2026-27794, CVE-2025-67644 in langgraph-checkpoint 2.x); `langgraph-checkpoint` resolved to 4.0.3.

**Positive.** Active maintenance line; documented stability window; no API rewrites; aligns with 2026 community guidance ("LangGraph 1.x is stability-first").
**Negative.** Possible minor behavioural drift in conditional-edge dispatch ordering vs 0.6 — mitigated by AT-021 (graph topology test) and replay tests against frozen-seed VCR cassettes (Doc #9).

**Rollback Plan.** If `1.1.x` regresses against AT-021/AT-070/AT-101 in CI, the rollback is mechanical: revert the `pyproject.toml` pin to `langgraph>=0.6,<0.7`, regenerate `uv.lock`, and reopen this ADR as `Superseded by ADR-0030`. No data-model, schema, or graph-topology change is required.

**Validation.** AT-005 (toolchain version assertion: `langgraph.__version__` ≥ `1.1`), AT-021 (graph topology smoke), AT-070 (checkpoint replay roundtrip), AT-101 (Human Checkpoint interrupt resume), CI dep-resolve gate (`uv lock` must succeed on a clean cache).

**Links.** Cross-refs PRD §Tech Stack; Doc #2 §1/§5; Doc #6 §3 + Appendix B; Doc #11 §Tooling baseline.

---

#### ADR-0002 — Deterministic Supervisor router with LLM fallback

- **Status:** Accepted · **Reversibility:** Type-1
- **PRD Anchors:** §Supervisor Design – Deterministic Router
- **Feature/AT IDs:** F-03 (Supervisor), BR-03, AT-030..AT-034

**Context.** The Supervisor must route every transition deterministically to satisfy reproducibility, replayability, and the single-writer invariant on `iteration_count`. Pure LLM routing would be non-deterministic, costly per hop, and prone to drift across model upgrades.

**Decision Drivers.** Reproducibility (frozen-seed replay, Doc #9 §6); cost (≤ $0.80 LLM budget, PRD §Cost Model); auditability (every transition explainable from a YAML rule); cycle-bound enforcement (PRD §Cycle Bounds).

**Considered Options.** (a) YAML rule engine + LLM fallback for ambiguous interrupts (PRD §Supervisor Design); (b) Pure LLM router with structured output; (c) Hard-coded `if/elif` Python.

**Decision.** **(a)** — `config/routing-v1.0.yaml` rule engine reading `style guide`, `past performance`, `feedback history` as inputs (PRD §Human Checkpoint & Supervisor Resilience); LLM fallback only when rules return `ambiguous`.

**Positive.** 100 % deterministic happy path; rule changes are SemVer-versioned; LLM cost amortised to ~5 % of transitions; testable with unit tests, no replay needed.
**Negative.** Rule maintenance overhead; mitigated by SemVer + `CHANGELOG-config.md` and contract tests.
**Validation.** AT-031 (rule coverage matrix), AT-033 (LLM fallback only for `ambiguous`), AT-070 (deterministic replay).

---

#### ADR-0003 — Chroma as MVP vector store, Pinecone migration documented

- **Status:** Accepted · **Reversibility:** Type-2
- **PRD Anchors:** §Memory Layer – Full Specification, §Tech Stack
- **Feature/AT IDs:** F-09 (Memory), BR-09, AT-050..AT-052

**Context.** The MVP must run on a single 8-vCPU/16 GB VPS with zero external dependencies, while preserving a clean migration path to managed vector DBs at scale.

**Decision Drivers.** Open-source, self-hosted; embedded mode (no extra service); `sentence-transformers/all-MiniLM-L6-v2` (384-d) compatibility; backup/restore tooling (PRD §Memory Layer); ≤ 30 daily runs at MVP scale.

**Considered Options.** (a) Chroma (embedded); (b) Qdrant (self-hosted server); (c) pgvector on Postgres; (d) Pinecone (managed).

**Decision.** **Chroma** for MVP. `docs/migration-pinecone.md` documents zero-downtime export/import; revisit at > 30 daily runs (PRD Open Questions).

**Positive.** Zero ops; daily `tar.gz` snapshot satisfies backup NFR; in-process latency < 5 ms.
**Negative.** Single-process; no built-in HA — acceptable for MVP. Migration cost mitigated by JSON dump strategy.
**Validation.** AT-050 (embed roundtrip), AT-052 (backup/restore), nightly migration dry-run.

---

#### ADR-0004 — CLIP cosine ≥ 0.85 as style-consistency gate

- **Status:** Accepted · **Reversibility:** Type-1
- **PRD Anchors:** §Evaluation Strategy, §Core Mechanisms (Style Consistency Measurement), US-03
- **Feature/AT IDs:** F-08 (Visual Artist), BR-12, AT-060..AT-063

**Context.** US-03 requires "exact character/palette consistency" across all future visuals. The PRD authoritatively supersedes earlier 0.92 figure with **0.85** calibrated on held-out good/bad reference pairs (`eval/style_calibration/`).

**Decision Drivers.** Calibrated against real reference sets; published threshold; secondary independent VLM scorer (LLaVA / Grok-4 vision) avoids generator self-evaluation circularity.

**Considered Options.** (a) CLIP cosine ≥ 0.85 (calibrated); (b) ≥ 0.92 (legacy unpublished); (c) DINOv2 embedding similarity; (d) generator self-rating.

**Decision.** **(a)**. (d) is rejected as circular; (c) is deferred (open question for Phase 3); (b) is rejected as uncalibrated.

**Positive.** Reproducible, automatable; clearly tied to a benchmark set; survives provider swap.
**Negative.** CLIP embeddings can miss semantic identity drift — mitigated by VLM secondary scorer.
**Validation.** AT-060 (threshold gate), AT-061 (VLM cross-check), AT-062 (calibration drift alarm).

---

#### ADR-0005 — Python 3.13.13 enforced project-wide

- **Status:** Superseded by ADR-0040 · **Reversibility:** Type-1
- **PRD Anchors:** Doc #6 §3 (Python Version Enforcement)
- **Feature/AT IDs:** R-VER (Doc #6), AT-005

**Context.** A single Python version eliminates an entire class of environment-drift bugs and unlocks PEP 695 native generics, the new `Annotated`/`TypedDict` semantics, and the 3.13 free-threaded GIL toggle for future Phase 3 perf work.

**Decision Drivers.** Doc #6's six-layer pinning (`.python-version` / `pyproject.toml requires-python` / `uv.lock` / CI matrix / `Dockerfile` / IDE SDK); reproducible builds; alignment with LangGraph 1.1+, Pydantic 2.10+, `mypy --strict`.

**Considered Options.** (a) Python 3.13.13 (current stable May 2026); (b) 3.13.x; (c) range `>=3.12,<3.14`.

**Decision.** **(a)**. Single point of truth, zero floating-version flake.

**Positive.** Reproducibility; modern type-system features; future-ready for free-threaded mode.
**Negative.** Some dependency wheels lag — mitigated by `uv` build-from-sdist fallback and CI smoke matrix.
**Validation.** CI gate `python --version` byte-equality; pre-commit hook checks all six layers.

---

#### ADR-0006 — Pydantic v2 strict-mode as the universal contract layer

- **Status:** Accepted · **Reversibility:** Type-1
- **PRD Anchors:** §Data Models & Schemas
- **Feature/AT IDs:** Doc #7 frozen anchors, AT-010..AT-019

**Context.** Inter-agent messages, tool I/O, and `GraphState` need machine-checkable schemas with frozen byte-equality for PRD-verbatim models (`WriterOutput`, `SafetyOutput`, `RoutingDecision`).

**Decision Drivers.** PRD verbatim Python snippets are Pydantic-style; performance (Rust core); native JSON-Schema export for prompt structured-output binding (Doc #8); ecosystem fit with LangGraph/LangChain.

**Considered Options.** (a) Pydantic v2 + `StrictModel` base (`frozen=True, strict=True, extra="forbid"`); (b) `attrs` + cattrs; (c) `dataclasses` + `jsonschema`; (d) msgspec.

**Decision.** **(a)**. PRD-mandated; mature 2.10+; `StrictModel` base codified in Doc #7 §3.

**Positive.** One contract layer for code, prompts, and tests; JSON-Schema export drives promptfoo regressions.
**Negative.** Some perf overhead vs msgspec — negligible at our QPS.
**Validation.** AT-011 frozen-anchor byte-equality; Doc #7 §23 contract test ladder.

---

#### ADR-0007 — Cycle Bounds 3 / 2 / 5 / 2 with single-writer `iteration_count`

- **Status:** Accepted · **Reversibility:** Type-1
- **PRD Anchors:** §Cycle Bounds
- **Feature/AT IDs:** F-05, BR-04, AT-040..AT-044

**Context.** Every cycle (Editor↔Critic, Researcher re-invoke, Human↔Editor, Safety re-run) needs a hard upper bound to prevent infinite loops, runaway costs, and to give the Supervisor a deterministic exhaustion behaviour.

**Decision Drivers.** PRD-authoritative bounds; reproducibility; cost cap; safety; race-free counter mutation.

**Considered Options.** (a) Bounds 3/2/5/2 with Supervisor-only writer; (b) Per-agent self-incrementing counters; (c) No hard bound, rely on critic delta.

**Decision.** **(a)**. Single-writer invariant on `iteration_count` eliminates concurrent-write races on the LangGraph reducer.

**Positive.** Predictable termination; auditable trace; clear escalation behaviour.
**Negative.** Supervisor must touch state on every transition — acceptable cost.
**Validation.** AT-040..AT-044 cycle-exhaustion tests; chaos test forcing 4 iterations rejects with `CycleBoundExceeded`.

---

#### ADR-0008 — LangGraph SqliteSaver (MVP) → Postgres (prod) checkpointing

- **Status:** Accepted (amended by ADR-0044) · **Reversibility:** Type-2
- **PRD Anchors:** §Data Models & Schemas (reducer notes), §NFRs

**Context.** Need persistent checkpoints to survive crashes and to support replay (Doc #3 §8).

**Decision.** **SqliteSaver** for MVP (single-file, zero ops); Postgres `AsyncPostgresSaver` for production once concurrent sessions > 5 or HA required. Migration is a config-only change because both implement the same `BaseCheckpointSaver` interface.

**Positive.** Smooth path; same API surface; MVP zero-ops.
**Negative.** Sqlite single-writer caveat — acceptable at ≤ 5 concurrent sessions (PRD NFR).
**Validation.** AT-070 replay; nightly Postgres dry-run.

---

#### ADR-0009 — OpenRouter primary + LiteLLM fallback chain Grok-4 → Claude Opus → Zhipu GLM → MiniMax → DeepSeek

- **Status:** Superseded by ADR-0039, ADR-0043 · **Reversibility:** Type-2
- **PRD Anchors:** §Error Handling & Resilience, §Core Mechanisms

**Context.** Resilience to provider outages, rate limits, and cost spikes requires a typed, deterministic fallback chain (Doc #7 §20).

**Decision.** OpenRouter as the single API surface; LiteLLM proxy for cost tracking and fallback orchestration; chain order frozen by PRD verbatim.

**Positive.** Single API key surface; per-call cost attribution; chain matches PRD.
**Negative.** OpenRouter outage is a single point of failure — mitigated by LiteLLM direct-provider escape hatch.
**Validation.** Chaos test "kill primary" forces fallback within ≤ 30 s; AT-080 chain order assertion.

---

#### ADR-0010 — Claude Opus as default model for Critic, Safety, Supervisor (high-stakes)

- **Status:** Superseded by ADR-0039, ADR-0043 · **Reversibility:** Type-2
- **PRD Anchors:** §Core Mechanisms (Model Routing)

**Context.** High-stakes nodes need the strongest reasoning + safety alignment; cost is justified given they run ≤ 1× per cycle.

**Decision.** `quality_critic`, `content_safety`, and `supervisor_llm_fallback` route to `anthropic/claude-opus-4-7` (or latest equivalent) per PRD verbatim. Cost-efficient models (Zhipu GLM, DeepSeek) handle voluminous nodes (Writer, Editor) per `config/models.yaml`.

**Positive.** Aligns with PRD; ≥ 0.7 Spearman correlation achievable; safety P/R ≥ 0.95 reachable.
**Negative.** Vendor concentration — mitigated by ADR-0009 fallback chain.
**Validation.** AT-090 model-routing matrix test; nightly eval suite (Doc #9 §13).

---

#### ADR-0011 — No-auto-publish + 30 / 60 / 120 min escalation ladder

- **Status:** Accepted · **Reversibility:** Type-1
- **PRD Anchors:** §Human Checkpoint & Supervisor Resilience, US-04
- **Feature/AT IDs:** F-13 (Human Checkpoint), BR-05, AT-100..AT-104

**Context.** WeChat policy and editorial integrity require explicit human approval before any external side-effect. A timeout must NEVER auto-publish — silence is interpreted as "still reviewing".

**Decision.** No auto-publish under any circumstance; on 30/60 min the system re-notifies (Telegram → Discord → Slack → email); on 120 min Supervisor auto-pauses, persists state, and surfaces a "Resume" affordance in the UI (Doc #5 §13).

**Positive.** Editorial sovereignty; aligns with WeChat policy; replay-safe.
**Negative.** Throughput bound by human availability — accepted by PRD.
**Validation.** AT-100 timeout ladder test; AT-104 chaos: kill notifier mid-ladder, verify pause-on-timeout still fires.

---

#### ADR-0012 — Hard cost cap $20 / campaign with 80 % warning

- **Status:** Superseded by ADR-0044 · **Reversibility:** Type-2
- **PRD Anchors:** §NFRs (Cost Control), §Per-Piece Cost Model
- **Feature/AT IDs:** BR-08, AT-105

**Context.** LLM and video generation can spike beyond budget. A hard cap with early warning protects the user from runaway costs.

**Decision.** LiteLLM tag-based per-thread cost tally; warn UI banner at $16 (80 %); hard-stop at $20 — Supervisor refuses new external-side-effect calls and routes to Human with a budget-exhausted message.

**Positive.** Predictable cost; aligns with PRD; visible to user.
**Negative.** Long campaigns may need a re-arm — Type-2 reversible per-campaign config override.
**Validation.** AT-105 cap enforcement; promptfoo cost-budget assertions (Doc #8 §17).

---

#### ADR-0013 — Idempotency key `f"{thread_id}:{stage}:{iteration_count[stage]}"` for every external side effect

- **Status:** Accepted · **Reversibility:** Type-1
- **PRD Anchors:** §Error Handling & Resilience
- **Feature/AT IDs:** BR-10, AT-110

**Context.** Replay from checkpoint, retries, and crash-recovery would otherwise double-publish, double-charge, or double-image. Each side-effect call must be idempotent at the boundary.

**Decision.** Every Tool implementing the `Tool[In_, Out_]` Protocol (Doc #7 §18) MUST accept an `idempotency_key` derived from `f"{thread_id}:{stage}:{iteration_count[stage]}"`. External adapters (Medium/WeChat/X publish, Grok Imagine, MiniMax video) MUST de-duplicate against this key; duplicates return the original `ToolEnvelope` from cache.

**Positive.** Replay-safe; double-publish impossible; cost double-count impossible.
**Negative.** External vendors that lack idempotency-key headers need a local de-dup cache — implemented in `tools/_idempotency.py`.
**Validation.** AT-110 replay-doesn't-double-publish; chaos test "crash mid-publish" verified.

---

#### ADR-0014 — Pre-Supervisor injection-guard layer (Llama-Guard style + regex blocklist)

- **Status:** Accepted · **Reversibility:** Type-1
- **PRD Anchors:** §Security & Prompt-Injection Defense
- **Feature/AT IDs:** F-16 (Guardrails), BR-13, AT-090..AT-093 (security suite)

**Context.** Untrusted user input and Scout-pulled content can carry prompt-injection payloads (instructions, hidden Unicode, role-confusion). All inputs must pass a guard before reaching downstream agents.

**Decision.** A dedicated `Guardrails` node runs (a) NFKC normalisation, (b) Unicode-Tag (U+E0000–U+E007F) strip, (c) regex blocklist (Doc #8 Appendix B), (d) Llama-Guard 3 classifier on suspicious text, (e) tool-call whitelist enforcement. Scout output is sanitised before downstream propagation.

**Positive.** Defence-in-depth; pre-Supervisor placement minimises blast radius; aligns with Doc #8 §9.
**Negative.** Adds ~150 ms per turn — within latency budget.
**Validation.** AT-091 garak red-team battery; promptfoo redteam suite (Doc #8 §17); Llama-Guard recall ≥ 0.95.

---

#### ADR-0015 — Streamlit as MVP frontend; React/Next.js deferred to Phase 3

- **Status:** Superseded by ADR-0042 · **Reversibility:** Type-2
- **PRD Anchors:** §Tech Stack
- **Feature/AT IDs:** Doc #5 §18

**Context.** MVP needs a chat + dashboard UI fast; full SPA polish is Phase 3 territory.

**Decision.** Streamlit 1.40+ for MVP (chat lane, structured panels, human-checkpoint review). Phase 3 may swap to Next.js if real-time UX, multi-user, or marketing requirements demand it.

**Positive.** Days, not weeks; native to data-science culture; rich component ecosystem (May 2026).
**Negative.** Limited custom-component story for advanced interactions — Doc #5 §18 documents `streamlit-components` escape hatch.
**Validation.** AT-115 UI smoke (Playwright on Streamlit).

---

#### ADR-0016 — YAML + Jinja2 prompt library under `/prompts/v{MAJOR}.{MINOR}/` (no inline strings)

- **Status:** Accepted · **Reversibility:** Type-1
- **PRD Anchors:** §Prompt Strategy & Library
- **Feature/AT IDs:** Doc #8 §3, AT-200+ (promptfoo)

**Context.** Hard-coded prompts entangle code and content, block A/B promotion, and break audit. PRD line 91 mandates "No hard-coded strings anywhere in code".

**Decision.** All prompts live under `/prompts/v{MAJOR}.{MINOR}/` as YAML+Jinja2; loaded via `PromptTemplate.from_yaml()`; locked by `config/prompts.lock.yaml`; A/B promoted via promptfoo + 48 h canary (Doc #8 §18).

**Positive.** SemVer-versioned; testable in isolation; survives model swap.
**Negative.** Build-time loading required — handled by `PromptLoader` cache (Doc #8 §6).
**Validation.** Lint hook rejects any `f"…"` LLM-call literal in `src/`; AT-200+ promptfoo regressions.

---

#### ADR-0017 — Critic rubric weights frozen at 25 / 20 / 20 / 15 / 10 / 5 / 5

- **Status:** Accepted · **Reversibility:** Type-1
- **PRD Anchors:** §Quality Critic Rubric
- **Feature/AT IDs:** F-11 (Quality Critic), BR-06, AT-080..AT-084

**Context.** Stable Critic calibration (Spearman ρ ≥ 0.7) requires a frozen weighting; otherwise golden-set scores drift on every edit.

**Decision.** Weights: Engagement 25, Clarity 20, Emotional 20, Trend Alignment 15, Factual 10, Platform 5, Visual Synergy 5 — sum = 100. Stored in `config/critic-rubric-v1.0.yaml`; any change is a new ADR + new rubric version + re-calibration pass.

**Positive.** Comparable scores across versions; reproducible eval; PRD-verbatim.
**Negative.** Reduces flexibility — accepted; rubric versioning is the escape hatch.
**Validation.** AT-080 weight sum=100; AT-082 Spearman regression on golden set.

---

#### ADR-0018 — `uv` as the canonical Python package manager

- **Status:** Accepted · **Reversibility:** Type-2
- **PRD Anchors:** Doc #6 §4

**Context.** Reproducible installs, fast resolution, lock-file determinism, and Python-version pinning are all required.

**Decision.** `uv` 0.4+ replaces pip/poetry. `uv.lock` is the source of truth; CI uses `uv sync --frozen`.

**Positive.** 10-100× faster installs; `requires-python = "==3.13.13"` enforced; native lockfile.
**Negative.** Newer ecosystem — mitigated by `uv pip` fallback compatibility.
**Validation.** CI matrix `uv sync --frozen --check`; Doc #6 §4.

---

#### ADR-0019 — Self-hosted Langfuse with PII redaction + 10 % prod sampling

- **Status:** Accepted · **Reversibility:** Type-2
- **PRD Anchors:** §Observability

**Context.** End-to-end traces must support replay/debug while honouring data residency ("no persistent storage of user content outside user-controlled infrastructure").

**Decision.** Self-hosted Langfuse via Docker Compose; PII redaction in the OTel exporter pre-flight; trace sampling 10 % in prod, 100 % in staging.

**Positive.** Data residency satisfied; rich trace UI; LiteLLM cost tags propagate.
**Negative.** Self-hosting ops burden — minimal under Compose; backup-included.
**Validation.** AT-120 PII never leaves the redactor; nightly export integrity check.

---

#### ADR-0020 — Docker Compose for MVP; Kubernetes optional > 50 daily runs

- **Status:** Accepted · **Reversibility:** Type-2
- **PRD Anchors:** §Tech Stack, §NFRs (Scalability)

**Context.** MVP runs on a single VPS; horizontal scale is a Phase 3 concern only when daily runs exceed 50.

**Decision.** `docker-compose.yml` is the canonical deployment for Phase 1–2; Helm chart in `deploy/k8s/` is provided for Phase 3+ activation.

**Positive.** Solo-creator-friendly; single-command up/down; backup story trivial.
**Negative.** No HA — accepted at MVP scale (99.5 % uptime target).
**Validation.** Smoke test `docker compose up -d` followed by E2E happy-path AT-001.

---

#### ADR-0030 — `uv` minimum version 0.11.10+ for Python 3.13.13 support

- **Status:** Superseded by ADR-0040 · **Date:** 2026-05-07 · **Reversibility:** Type-2
- **Amends:** ADR-0018 (which stated "`uv` 0.4+ replaces pip/poetry")
- **PRD Anchors:** Doc #6 §4, Doc #6 §3 (Python 3.13.13 enforcement)
- **Feature/AT IDs:** AT-005 (toolchain version assertion)

**Context.** ADR-0018 accepted `uv` 0.4+ as the package manager. During TASK-001 execution, `uv python install 3.13.13` failed on uv 0.9.17 because that version did not include a download for Python 3.13.13 (released 2026-04-07). Upgrading to **uv 0.11.10** resolved the issue — this version ships the 3.13.13 binary and correctly manages the `.python-version` file.

**Decision Drivers.** ADR-0005 pins Python 3.13.13 exactly; `uv` must be able to download, install, and manage that specific patch; `uv.lock` determinism requires a recent-enough resolver.

**Considered Options.** (a) Pin `uv >= 0.11.10` (this decision); (b) Build Python 3.13.13 from source via `uv python install --compile`; (c) Use conda's 3.13.x as a floating target.

**Decision.** **(a)**. Option (b) adds 15–30 min compile time to every fresh checkout — unacceptable for DX and CI. Option (c) violates ADR-0005's exact-patch requirement. uv 0.11.10 is the minimum version that ships Python 3.13.13 binaries for all platforms.

**Positive.** Instant Python setup (< 10 s download); exact patch match; `uv sync --frozen` remains deterministic.
**Negative.** uv moves fast — 0.11.10 may not be the floor forever if Python 3.13.14 or 3.14 is needed later — mitigated by this ADR's Type-2 reversibility.
**Validation.** CI gate `uv --version` ≥ `0.11.10`; `uv python install 3.13.13` succeeds in CI; AT-005.

**Links.** ADR-0018 (original uv decision), ADR-0005 (Python 3.13.13), Doc #6 §4.

---

#### ADR-0031 — `src/` layout + 5-layer import-linter architecture

- **Status:** Accepted · **Date:** 2026-05-07 · **Reversibility:** Type-1
- **PRD Anchors:** Doc #6 §5 (Canonical Repository Layout), HLD §4.2 (Package & Module Boundaries)
- **Feature/AT IDs:** TASK-001 acceptance criteria, AT-005

**Context.** The project uses a `src/pred17ator/` layout (as opposed to a flat `pred17ator/` at repo root) and enforces a 5-layer dependency hierarchy via `import-linter`. This prevents circular imports, ensures models/utils have zero internal dependencies, and keeps the dependency graph acyclic across 10+ sub-packages.

**Decision Drivers.** Doc #6 §5 mandates `src`-layout with no flat structures; HLD §4.2 defines allowed reads/writes per agent; import-linter is already in `pyproject.toml` dev-dependencies; CI gate `lint-imports` enforces at PR time.

**Considered Options.** (a) `src/` layout + 5-layer import-linter (this decision); (b) `src/` layout without import-linter (trust conventions); (c) flat `pred17ator/` at repo root.

**Decision.** **(a)**. The 5 layers are:

| Layer | Packages | May import |
|-------|----------|------------|
| 1 (top) | `ui`, `ui.components`, `ui.pages` | Layers 2–5 |
| 2 | `graph` | Layers 3–5 |
| 3 | `agents` | Layers 4–5 |
| 4 | `tools`, `tools.*`, `llm`, `memory`, `safety` | Layer 5 |
| 5 (bottom) | `models`, `utils` | Nothing (self-contained) |

Additionally, agents are forbidden from importing each other (enforced by a separate `forbidden` contract in `import-linter`).

**Positive.** Mechanical enforcement of architecture rules; CI catches violations before review; `models/` and `utils/` remain dependency-free (testable in isolation); mirrors HLD §4.2 agent→tool→model dependency direction.
**Negative.** Import-linter configuration must be updated when new sub-packages are added — mitigated by `pyproject.toml` being the single source of truth.
**Validation.** `uv run lint-imports` green; CI gate on every PR; TASK-001 layout tests assert all required packages exist.

**Links.** Doc #6 §5, HLD §4.2, `pyproject.toml` `[tool.importlinter]`.

---

#### ADR-0032 — Dual formatter strategy: ruff-format + black with code restructuring

- **Status:** Accepted · **Date:** 2026-05-07 · **Reversibility:** Type-2
- **PRD Anchors:** Doc #6 §7 (Formatting & Linting), Doc #6 §15 (Pre-commit Hook Stack)
- **Feature/AT IDs:** TASK-002, R-LINT-01, R-HOOK-01..03

**Context.** Doc #6 §15 mandates both `ruff format` and `black` in the pre-commit hook stack, with `black` designated as the "format guarantor" running after ruff. During TASK-002 implementation, `ruff-format` and `black` were found to disagree on multi-line expressions — specifically: (a) multi-line `assert (` statements where black wraps the assertion body differently from ruff, and (b) function signatures exceeding 88 characters where black wraps to multi-line while ruff keeps single-line. The conflict is unresolvable at the configuration level (no ruff or black option makes them agree on these patterns).

**Decision Drivers.** Doc #6 §15 explicitly lists both hooks; ruff provides lint + isort + format while black is the final-pass guarantor; removing either weakens the dual-formatter safety net; R-HOOK-03 requires an ADR for any hook removal.

**Considered Options.** (a) Keep both formatters and restructure code to avoid conflicting patterns; (b) Remove `ruff-format`, let `black` be the sole formatter; (c) Remove `black`, let `ruff-format` be the sole formatter; (d) Add `ruff-format` only in CI (not pre-commit) with `--diff` output.

**Decision.** **(a)**. Both formatters are retained in `.pre-commit-config.yaml` and CI. Code must be structured to avoid patterns where they disagree. The following guidelines apply to all Python files:

1. **Avoid multi-line `assert (` expressions.** Extract the condition to a boolean variable first:
   ```python
   # AVOID (formatters disagree):
   assert (
       step.get("continue-on-error") is False
   ), "message"
   # USE (both agree):
   is_hard = step.get("continue-on-error") is False
   assert is_hard, "message"
   ```
2. **Avoid `assert all(...)` across multiple lines.** Use a `for` loop with individual asserts instead.
3. **Keep function signatures under 88 characters total line length.** Shorten parameter names or drop type annotations from fixture parameters where needed.
4. **Order imports as `import X` before `from Y import Z`.** With `force-sort-within-sections = true` in ruff's isort config, both formatters agree on this ordering.

**Positive.** Dual-formatter safety net catches edge cases; aligns with Doc #6 §15 verbatim; no configuration hacks needed.
**Negative.** Developers must learn the code patterns that satisfy both formatters; CI will fail on conflicting patterns until restructured — mitigated by pre-commit catching this locally before push.
**Validation.** `pre-commit run --all-files` passes with both `ruff-format` and `black` hooks; CI gate `ruff format --check` + `black --check` both green; 155 tests pass.

**Links.** Doc #6 §7, Doc #6 §15, Doc #6 Appendix C, `.pre-commit-config.yaml`.

---

#### ADR-0033 — Phase-gated CI pipeline scope (Phase 0 minimal subset)

- **Status:** Accepted · **Date:** 2026-05-07 · **Reversibility:** Type-2
- **PRD Anchors:** Doc #6 §19 (CI Gates), Doc #9 §21 (CI/CD Pipeline), Doc #12 §16 (Pipeline Security)
- **Feature/AT IDs:** TASK-002, R-CI-01..05

**Context.** Doc #12 §16.3 mandates **17 CI pipeline gates** (including semgrep, grype, trivy, SBOM generation, SLSA-3 provenance, container scanning, E2E smoke). Doc #9 §21.1 mandates **5 GitHub Actions workflow files** (`pr.yml`, `eval.yml`, `nightly.yml`, `release.yml`, `security.yml`). Doc #6 §19 lists **14 gates** for the per-merge ladder. Phase 0 (TASK-002) implements a foundational subset — the full pipeline is a Phase 2+ target. Without explicit documentation, this gap could be misread as non-compliance.

**Decision Drivers.** Phase 0 has no production code (only scaffold stubs); many Phase 2+ tools (semgrep, grype, trivy, syft, cosign, SLSA, pytest-playwright) require application logic, container images, or infrastructure not yet built; the Phase 1/2/3 evolution table in Doc #6 §20 already anticipates incremental gate activation.

**Considered Options.** (a) Implement only Phase 0-appropriate gates now, document the phase gate explicitly; (b) Implement all 17 gates immediately with stubs/skips; (c) Implement Doc #6's 14 gates but defer Doc #12's 3 additional security gates.

**Decision.** **(a)**. Phase 0 implements the following **9 gates** in a single workflow file (`.github/workflows/pr.yml`):

| Gate | Tool | Scope |
|------|------|-------|
| 1 | Toolchain check | python 3.13.13, uv >= 0.11.10 |
| 2 | Lockfile integrity | `uv sync --frozen` |
| 3 | Format | `ruff format --check` + `black --check` |
| 4 | Lint | `ruff check .` |
| 5 | Types | `mypy --strict src tests scripts` |
| 6 | Architecture | `lint-imports` |
| 7 | Security (basic) | `bandit` + `pip-audit --skip-editable` |
| 8 | Unit tests + coverage | `pytest --cov` |
| 9 | Meta test | `pytest tests/meta/` (asserts CI config itself) |

**Deferred to Phase 1+:** semgrep, gitleaks/trufflehog, grype, trivy, SBOM (`syft`), SLSA (`cosign`), container scanning, E2E smoke (Playwright), eval suite, mutation testing (`mutmut`), cost budget regression, mkdocs build.

**Deferred workflow files:** `eval.yml` (Phase 1), `nightly.yml` (Phase 1), `release.yml` (Phase 2), `security.yml` (Phase 2).

**Positive.** Practical scope for Phase 0; prevents premature infrastructure; phase evolution table remains authoritative; CI runs in < 2 min on stubs.
**Negative.** Gap between current gates and Doc #12 §16 must be tracked — mitigated by this ADR and the Phase roadmap in Doc #6 §20.
**Validation.** TASK-002 acceptance criteria met; `pre-commit run --all-files` green; 155 tests pass; CI workflow triggers on push/PR.

**Links.** Doc #6 §19, Doc #9 §21, Doc #12 §16, Doc #6 §20 (Phase Evolution), `.github/workflows/pr.yml`.

---

#### ADR-0034 — CVE-driven dependency upgrade: langgraph-checkpoint 2.1.2 → 4.0.3, langgraph-checkpoint-sqlite 2.0.11 → 3.0.3

| Field | Value |
|-------|-------|
| Status | Accepted |
| Date | 2026-05-07 |
| Decision type | Type-2 (upgrade) |
| Supersedes | — |
| Superseded by | — |

**Context.** `pip-audit --skip-editable` (TASK-002 pre-push gate) discovered 3 known vulnerabilities in transitive dependencies:

| Package | Installed | CVE | Fix version |
|---------|-----------|-----|-------------|
| `langgraph-checkpoint` | 2.1.2 | CVE-2025-64439 | 3.0.0 |
| `langgraph-checkpoint` | 2.1.2 | CVE-2026-27794 | 4.0.0 |
| `langgraph-checkpoint-sqlite` | 2.0.11 | CVE-2025-67644 | 3.0.1 |

The `pyproject.toml` pin `langgraph-checkpoint-sqlite>=2.0,<3.0` blocked the fix versions. `pip-audit` exits non-zero on any finding, causing the pre-push gate and CI to fail.

**Considered Options.** (a) Suppress CVEs via `pip-audit --ignore-vuln` (masks security issues); (b) **Upgrade to fix versions** (this decision); (c) Pin `langgraph-checkpoint` to 3.0.1 (only partially resolves — CVE-2026-27794 requires 4.0.0+).

**Decision.** **(b) — Upgrade to fix versions.** Updated `pyproject.toml` pin from `>=2.0,<3.0` to `>=3.0.1` (no upper ceiling). `uv lock` resolved `langgraph-checkpoint` to 4.0.3 and `langgraph-checkpoint-sqlite` to 3.0.3. Both are backward-compatible with `langgraph 1.1.10` (which declares `langgraph-checkpoint` with no upper bound).

**Positive.** All 3 CVEs resolved; `pip-audit` exits 0; no API changes required (checkpoint API is backward-compatible); all 155 tests pass.
**Negative.** Major version bump (2.x → 4.0.3) on a transitive dependency — future langgraph releases may constrain this ceiling.
**Validation.** `uv run pip-audit --skip-editable` reports "No known vulnerabilities found"; `uv run pytest` 155/155 pass; `uv run mypy --strict src tests` clean.

**Links.** ADR-0029 (LangGraph baseline upgrade), `pyproject.toml`, `uv.lock`.

---

### 10. Open / In-Flight Decisions

These are tracked as `Proposed` ADRs (or PRD Open Questions) to be resolved during the indicated phase.

| Tentative # | Working title                                                      | Phase target | Linked PRD Open Question |
|-------------|--------------------------------------------------------------------|--------------|---------------------------|
| ~~ADR-0021~~ | ~~Final video provider mix~~ | **Superseded by ADR-0035, ADR-0043** | Resolved |
| ~~ADR-0022~~ | ~~CN toxicity classifier: hybrid keyword + local model~~ | **Superseded by ADR-0041** | Obsolete (X-only) |
| ADR-0023 | Async "notify when ready" UX for video latency | Phase 2 | Handled via FastAPI WebSocket streaming (ADR-0042) |
| ADR-0024 | Pinecone migration trigger threshold (collection size / QPS) | When daily runs > 30 | "Pinecone migration trigger" |
| ADR-0025 | DINOv2 vs CLIP for style consistency (re-evaluation) | Phase 3 | (internal) |
| ADR-0026 | Free-threaded Python GIL mode evaluation (Python 3.14+ per ADR-0040) | Phase 3 | (internal) |
| ~~ADR-0028~~ | ~~Frontend re-platform~~ | **Superseded by ADR-0042** | Delivered as FastAPI + React 19 Hybrid X Studio |

---

### 11. Superseded & Rejected Records

Active supersession chains preserved inline (historical accepted bodies remain unmodified):

```text
ADR-0005 / ADR-0030 (Python & uv baseline)
   └── superseded by ADR-0040 (Python 3.14.11 & uv 0.14.0+ baseline) — 2026-12-22

ADR-0022 / ADR-0027 (multi-platform CN safety & publish gate)
   └── superseded by ADR-0041 (100% X-Only Platform Scope) — 2026-12-22

ADR-0015 / ADR-0028 (legacy MVP UI & deferred SPA)
   └── superseded by ADR-0042 (FastAPI + React 19 Hybrid X Studio on :8000) — 2026-12-22

ADR-0009 / ADR-0010 / ADR-0035 / ADR-0039 (historical model routing & diffusion adapters)
   └── superseded by ADR-0043 (Dual-Provider OpenRouter + Direct Gemini API, Gemini 4 Neon Max Thinking, Nano Banana 3, Google Gemini Omni 1.2 Flash Video, Dynamic Model Catalog) — 2026-12-22

ADR-0012 (historical campaign cost cap) & ADR-0008 (sync checkpointer)
   └── superseded/amended by ADR-0044 (Persistent SQLite Global $5.00 Budget Guard & AsyncSqliteSaver WAL) — 2026-12-22
```

---

### 12. Tooling, Linting & CI Enforcement

#### 12.1 Current enforcement
Because all ADRs live inline in `docs/10_architecture_decision_records.md` (no `docs/adr/` directory or `scripts/adr_lint.py` scripts exist), ADR governance is enforced through:
- **PR code review** verifying that accepted historical ADR bodies are never rewritten (only front-matter status notes updated when superseded) and that §8 Index and §14 Traceability Matrix remain in sync.
- **Repository release-readiness test (`tests/unit/test_release_readiness.py`)** asserting `docs/10_architecture_decision_records.md` exists.
- **Pre-commit hygiene hooks** (`trailing-whitespace`, `end-of-file-fixer`, `check-merge-conflict`, `detect-secrets`).

#### 12.2 Future Phase-3 automation (Not Yet Implemented)
Automated Markdown AST immutability checking and index regeneration scripts remain optional Phase-3 developer-experience tooling if the ledger grows beyond inline management.

---

### 13. Phase 1 / 2 / 3 Roadmap of ADRs

| Phase | Required ADRs (must be Accepted before phase entry) | Optional / In-Flight |
|-------|------------------------------------------------------|----------------------|
| **Phase 1 (MVP)** | ADR-0001..ADR-0020 + ADR-0027 + ADR-0029..ADR-0034 (this catalog) | — |
| **Phase 2 (Visuals + Multi-Platform)** | ADR-0021 (video provider mix), ADR-0022 (CN toxicity classifier), ADR-0023 (async video UX) | Re-evaluate ADR-0003 trigger |
| **Phase 3 (Analytics Loop & Scale)** | ADR-0024 (Pinecone trigger), ADR-0026 (free-threaded GIL eval) | ADR-0025 (DINOv2 composite), ADR-0028 (Next.js re-platform) |

---

### 14. Traceability Matrix (ADR ↔ PRD ↔ Doc# ↔ Feature/AT)

| ADR | Title (short)                                                                                                              | PRD Anchor | Primary Doc# § | Features / ATs |
|-----|----------------------------------------------------------------------------------------------------------------------------|------------|----------------|----------------|
| 0001 | LangGraph orchestrator                                                                                                     | §High-Level Architecture | Doc #2 §5 | F-01..F-17, AT-021/070/101 |
| 0002 | Deterministic Supervisor                                                                                                   | §Supervisor Design | Doc #2 §7, Doc #3 §5 | F-03, AT-030..034 |
| 0003 | Chroma MVP store                                                                                                           | §Memory Layer | Doc #2 §8 | F-09, AT-050..052 |
| 0004 | CLIP ≥ 0.85                                                                                                                | §Evaluation Strategy, US-03 | Doc #9 §13 | F-08, AT-060..063 |
| 0005 | Python 3.13                                                                                                                | Doc #6 §3 | Doc #6 §3 | R-VER, AT-005 |
| 0006 | Pydantic v2 strict                                                                                                         | §Data Models & Schemas | Doc #7 §3 | AT-010..019 |
| 0007 | Cycle Bounds 3/2/5/2                                                                                                       | §Cycle Bounds | Doc #2 §7, Doc #3 §13 | F-05, AT-040..044 |
| 0008 | SqliteSaver→Postgres                                                                                                       | §Data Models & Schemas | Doc #3 §8 | AT-070 |
| 0009 | OpenRouter+LiteLLM chain                                                                                                   | §Error Handling | Doc #7 §20 | AT-080 |
| 0010 | Claude Opus high-stakes                                                                                                    | §Core Mechanisms | Doc #7 §20, Doc #8 §15 | AT-090 |
| 0011 | No-auto-publish + ladder                                                                                                   | §Human Checkpoint, US-04 | Doc #2 §10, Doc #5 §13 | F-13, AT-100..104 |
| 0012 | $20 cost cap                                                                                                               | §NFRs (Cost) | Doc #2 §11 | AT-105 |
| 0013 | Idempotency key                                                                                                            | §Error Handling | Doc #3 §7, Doc #7 §21 | AT-110 |
| 0014 | Injection guard                                                                                                            | §Security & Prompt-Injection | Doc #2 §16, Doc #8 §9 | F-16, AT-091 |
| 0015 | Streamlit MVP                                                                                                              | §Tech Stack | Doc #5 §18 | AT-115 |
| 0016 | YAML+Jinja prompts                                                                                                         | §Prompt Strategy | Doc #8 §3 | AT-200+ |
| 0017 | Critic rubric weights                                                                                                      | §Quality Critic Rubric | Doc #7 §10 | F-11, AT-080..084 |
| 0018 | `uv` package manager                                                                                                       | Doc #6 §4 | Doc #6 §4 | CI gate |
| 0019 | Langfuse self-hosted                                                                                                       | §Observability | Doc #2 §17 | AT-120 |
| 0020 | Docker Compose MVP                                                                                                         | §Tech Stack, §NFRs | Doc #2 §18 | AT-001 smoke |
| 0027 | WeChat publish gate authority on `SafetyOutput.wechat_policy_safe`; `WriterOutput.wechat.censorship_safe` is advisory hint | §WeChat Policy Engine (PRD v1.4) | Doc #12 §12.1–12.2; Doc #7 §9/§11; Doc #3 §14 | F-09, AC-02.4, CT-safety-002 |
| 0029 | LangGraph baseline upgrade 0.6 → 1.1 (the 2026 stable line)                                                                | §Tech Stack, §High-Level Architecture | Doc #2 §1/§5; Doc #6 §3 + Appendix B; Doc #10 ADR-0001 (amended) | AT-005, CI dep-resolve gate |
| 0030 | `uv` minimum version 0.11.10+                                                                                               | Doc #6 §4 | Doc #6 §4; ADR-0018 (amended) | AT-005 |
| 0031 | `src/` layout + 5-layer import-linter                                                                                       | Doc #6 §5, HLD §4.2 | Doc #6 §5; HLD §4.2 | TASK-001, AT-005 |
| 0032 | Dual formatter: ruff-format + black                                                                                         | Doc #6 §7, §15 | Doc #6 §7, §15, App C | TASK-002, R-HOOK-01..03 |
| 0033 | Phase-gated CI pipeline scope                                                                                               | Doc #6 §19, Doc #9 §21 | Doc #6 §19, Doc #9 §21, Doc #12 §16 | TASK-002, R-CI-01..05 |
| 0034 | CVE-driven dependency upgrade: langgraph-checkpoint 2.1.2 → 4.0.3, langgraph-checkpoint-sqlite 2.0.11 → 3.0.3              | §Tech Stack & Dependencies | Doc #6 App B; ADR-0029 (amended) | TASK-002, pip-audit gate |
| 0022 | Hybrid CN toxicity classifier (superseded by ADR-0041) | §Open Questions | Doc #12 (historical) | F-09 (retired) |
| 0035 | Pluggable diffusion model adapter (superseded by ADR-0043) | §Visual Artist, US-03 | Doc #7, Doc #8 | F-03, AT-026..038 |
| 0036 | `XSearchTool` egress proxy (`HTTPS_PROXY` + `NO_PROXY`) | §Scout, §Researcher | Doc #11, `docs/notes/x-api-firewall-block.md` | F-01, F-02 |
| 0037 | Offline deterministic ChromaStore embedder | §Memory Layer | Doc #2, Doc #11 | F-11 |
| 0038 | X API v2 query sanitisation (`sanitise_x_query`) | §Scout, §Researcher | Doc #3, Doc #7 | F-01, F-02 |
| 0039 | Historical 4-model fallback chain (superseded by ADR-0043) | §Model Routing | Doc #8, `config/models.yaml` | AT-080, AT-090 |
| 0040 | Python 3.14.11 & `uv 0.14.0+` runtime baseline | Doc #6 §3–§4, CI Toolchain | Doc #6, Doc #9, Doc #11 | `.github/workflows/pr.yml`, `tests/meta/test_ci_config.py` |
| 0041 | 100% X-only platform scope simplification | PRD Scope, §Safety, §Publisher | Docs #1–#13 | `tests/unit/models/`, `tests/unit/agents/` |
| 0042 | FastAPI + React 19/TS/Vite/Tailwind Hybrid X Studio on `:8000` | §Tech Stack, Doc #5 UI/UX | Doc #5, Doc #7, Doc #11 | `tests/unit/web/test_web_api.py`, `tests/ui/test_studio_*.py` |
| 0043 | Dual-Provider (OpenRouter + Direct Gemini API), Gemini 4 Neon Max Thinking, Nano Banana 3, Google Gemini Omni 1.2 Flash Video, Dynamic Model Catalog | §Model Routing, §Visual Artist | Doc #2, Doc #7, Doc #8, Doc #11, Doc #12, Doc #13 | `tests/unit/llm/`, `tests/unit/tools/`, `tests/e2e/test_live_openrouter.py` |
| 0044 | Persistent SQLite `$5.00` global budget guard & `AsyncSqliteSaver` WAL checkpointer | §NFRs (Cost), §Checkpointer | Doc #7, Doc #9, Doc #11, Doc #12, Doc #13 | `tests/unit/observability/test_cost*.py`, `tests/integration/test_cost_cap_flow.py`, `tests/unit/graph/test_checkpointer.py` |

**Coverage invariant:** every active architectural decision is indexed in §8 and mapped above (**38 recorded ADRs: 27 active/amended + 11 superseded**).

---

### Appendix A — Blank ADR Template (append inline to `docs/10_architecture_decision_records.md`)

```markdown
# ADR-NNNN — <Title in sentence case>

- **Status:** Proposed
- **Date:** YYYY-MM-DD (proposed)
- **Deciders:** @lead-eng, @architect
- **Consulted:** @security, @qa, @ux
- **Informed:** team-eng, team-product
- **Reversibility:** Type-1 | Type-2
- **PRD Anchors:** §<anchor>
- **Feature/AT IDs:** F-NN, AT-NNN, BR-NN
- **Supersedes:** —
- **Superseded by:** —

## Context and Problem Statement
<1-3 paragraphs>

## Decision Drivers
- <driver 1>
- <driver 2>

## Considered Options
1. **Option A** — <one-liner>
2. **Option B** — <one-liner>
3. **Option C** — <one-liner>

## Decision Outcome
**Chosen option:** *Option X*, because <trade-off justification>.

### Positive Consequences
- <pos 1>

### Negative Consequences / Risks
- <neg 1> — Mitigation: <…>

## Pros and Cons of the Options
### Option A
- 👍 <pro> · 👎 <con>
### Option B
- 👍 <pro> · 👎 <con>
### Option C
- 👍 <pro> · 👎 <con>

## Validation
<metrics, AT IDs, KPIs>

## Links
- PRD §<anchor>
- Doc #<n> §<n>
- Related ADRs: ADR-NNNN
- External: <links>
```

---

### Appendix B — Verification Checklist for Inline ADR PRs

Because ADRs are maintained inline in `docs/10_architecture_decision_records.md` (no `scripts/adr_lint.py` exists), reviewers verify these 4 checks on every ADR PR:
1. **Immutability:** `git diff docs/10_architecture_decision_records.md` modifies ONLY front-matter `Status:` lines on previously accepted ADRs — never their bodies.
2. **Bidirectional supersession:** every `Supersedes: ADR-NNNN` in a new ADR matches a `Superseded by ADR-MMMM` update in §8 Index and on the superseded ADR's status line.
3. **Monotonic numbering:** new ADR uses the next unused 4-digit integer with no reused numbers.
4. **Traceability:** §8 Index and §14 Traceability Matrix include the new ADR row.

---

### Appendix C — Glossary delta

| Term | Definition |
|------|------------|
| **MADR 4.0** | Markdown Any Decision Record template, May 2026 revision; the catalog format used here. |
| **Type-1 door / Type-2 door** | Bezos one-way / two-way door reversibility framing. |
| **Immutability rule** | Bodies of `Accepted` ADRs MUST NOT be edited; only superseded. |
| **Supersedes / Superseded by** | Bidirectional pointer between an old ADR and its replacement; lint-enforced. |
| **Frozen anchor** | A PRD-verbatim Pydantic model whose JSON Schema must round-trip byte-equal across versions (Doc #7 §25). |

---

*End of Document #10 — Architecture Decision Records v1.4.*

---

### ADR-0035 — User-selectable diffusion model (supersedes ADR-0021)

- **Status:** Superseded by ADR-0043 · **Date:** 2026-06-19 · **Reversibility:** Type-2
- **Supersedes:** ADR-0021 (Final video provider mix)
- **PRD Anchors:** §Tech Stack (revised), §Core Mechanisms (revised), US-03
- **Feature/AT IDs:** F-03, AC-03.1..03.5 (revised), AT-026..AT-038

**Context.** ADR-0021 locked Grok Imagine as the sole image provider. User feedback (2026-06-19) requests user-selectable diffusion models, with Google Imagen 3 ("Banana 2 Pro") as the preferred default. The existing `VisualAsset.provider` Literal and `_kind_dimensions` validator hardcode `"grok-imagine"` as the only valid image provider, blocking any alternative.

**Decision Drivers.** Provider portability (avoid lock-in); user preference; Google Imagen 3 quality; reference-image API availability across providers.

**Considered Options.** (a) Keep Grok Imagine only (status quo); (b) Pluggable `DiffusionModelAdapter` Protocol with user-selectable providers; (c) Multiple hardcoded providers.

**Decision.** **(b)**. Widen `VisualAsset.provider` from `Literal["grok-imagine", "minimax-video"]` to `str` (open). Introduce a `DiffusionModelAdapter` Protocol that any provider implements. Add `config/visual-providers.yaml` listing available providers. Add a Streamlit `selectbox` for model selection. Default provider: Google Imagen 3 (`google/imagen-3`). Video providers remain MiniMax-only (video is a separate kind).

**Positive.** User choice; no provider lock-in; clean Protocol boundary; ADR-0021's "video provider mix" question is moot (video stays MiniMax).
**Negative.** CLIP ≥ 0.85 gate (ADR-0004) must be verified per-provider — each provider's output is still scored by the same independent CLIP model. Mitigated by the existing injectable scorer.
**Validation.** AT-026 (image generation), AT-036..AT-038 (CLIP gate per provider).

### ADR-0022 — CN toxicity classifier: hybrid keyword + local model (Accepted)

- **Status:** Superseded by ADR-0041 · **Date:** 2026-06-19 · **Reversibility:** Type-2
- **PRD Anchors:** §WeChat Policy Engine, §Open Questions (CN classifier)
- **Feature/AT IDs:** F-09, BR-10, AT-107..AT-110

**Context.** The PRD names "local CN toxicity classifier" as the fallback behind Zhipu GLM-5.1 for WeChat policy evaluation. SPIKE-S03 was to evaluate candidate local classifiers. Implementation took a different path: TASK-034 shipped a deterministic keyword rule pack as a proxy.

**Decision Drivers.** "Local" constraint (6 documents freeze this term — no API calls for the CN layer); BR-10 (P/R ≥ 0.95 release gate); zero per-evaluation cost; transparency (keyword pack is auditable).

**Considered Options.** (a) LLM-as-Judge via API (violates "local" constraint in 6 docs); (b) Local fine-tuned CN toxicity model (e.g. `uer/roberta-base-finetuned-chinanews-chinese`); (c) Keyword pack only (status quo — insufficient recall); (d) Hybrid: keyword pre-filter + local model (best of both).

**Decision.** **(d)** — Hybrid. The existing keyword rule pack (TASK-034) remains the fast pre-filter (catches obvious violations, < 1ms). A local fine-tuned CN toxicity model (`uer/roberta-base-finetuned-chinanews-chinese` or equivalent via `transformers`) serves as the second-pass classifier for context-dependent violations. No API calls — satisfies the "local" constraint in all 6 documents.

**Positive.** Satisfies "local" requirement; zero per-eval cost; transparent; high recall via the local model.
**Negative.** Local model weights (~500MB) must be downloaded once and cached on the VPS.
**Validation.** BR-10 P/R ≥ 0.95 on the CN red-team subset; Doc #13 §7.6 union-recall ≥ 0.97.

---

### ADR-0036 — XSearchTool egress proxy support (Accepted)

- **Status:** Accepted · **Date:** 2026-06-20 · **Reversibility:** Type-2
- **PRD Anchors:** §Scout Agent, §Researcher Agent
- **Feature/AT IDs:** E2E-FIX bug #1

**Context.** The production VPS firewall blocks egress to `api.x.com:443`
(TCP SYN dropped), preventing `XSearchTool` from reaching the X API. A local
Privoxy instance at `127.0.0.1:8118` can reach `api.x.com` but the tool
hardcoded `transport=httpx.AsyncHTTPTransport(proxy=None)`, ignoring the
`HTTPS_PROXY` env var.

**Decision Drivers.** Network isolation (firewall blocks X hosts); zero code
change for deployment (must "just work" when proxy env vars are set);
`NO_PROXY` support (OpenRouter must stay direct).

**Decision.** `XSearchTool.__init__` now accepts an optional `proxy` arg and
falls back to `HTTPS_PROXY`/`HTTP_PROXY` env vars when `proxy=None`. When a
proxy is resolved, it's passed as `httpx.AsyncClient(proxy=...)`. The
`NO_PROXY` env var exempts specific hosts (e.g. `openrouter.ai`).

**Positive.** Works transparently behind any HTTP proxy via standard env vars;
explicit `proxy` arg for programmatic control; OpenRouter stays direct via
`NO_PROXY`.
**Negative.** Requires a proxy to be available in firewall-restricted
environments (documented in `docs/notes/x-api-firewall-block.md`).
**Validation.** E2E: x.search latency dropped from 30033ms (TCP timeout) to
415ms (HTTP 200 with hits).

### ADR-0037 — Offline deterministic ChromaStore embedder (Accepted)

- **Status:** Accepted · **Date:** 2026-06-20 · **Reversibility:** Type-2
- **PRD Anchors:** §Memory Layer
- **Feature/AT IDs:** E2E-FIX bug #5

**Context.** The default ChromaStore embedding function
(`default_embedding_fn`) lazily downloaded `sentence-transformers/all-MiniLM-L6-v2`
from HuggingFace on every query. In air-gapped / CI / sandboxed environments
where HuggingFace is unreachable, this caused a 5-minute retry loop per query,
stalling the entire pipeline.

**Decision Drivers.** Network isolation (HuggingFace unreachable); pipeline
latency (5-min hang is unacceptable); RAG quality (some similarity is better
than none); opt-in path for production (real model when network is available).

**Decision.** Replace the default embedding with an offline deterministic
hash-based 384-dim embedder (`_offline_embed`). Uses rolling SHA-256 over
3-grams to build stable, deterministic vectors. L2-normalised for cosine
similarity. Production can opt into the real `all-MiniLM-L6-v2` model via
`PRED17_MEMORY_EMBEDDING=sentence_transformers`.

**Positive.** Zero network access; 7ms per query (vs 5+ min); deterministic;
same 384-dim output shape for Chroma compatibility.
**Negative.** Lower semantic quality than a real transformer model
(suitable for RAG in mostly-empty stores; production should use the real model).
**Validation.** ChromaStore upsert+query in 7ms; deterministic vectors;
`_offline_embed` roundtrips match.

---

### ADR-0038 — X API query sanitisation layer (Accepted)

- **Status:** Accepted · **Date:** 2026-06-20 · **Reversibility:** Type-1
- **PRD Anchors:** §Scout Agent, §Researcher Agent
- **Feature/AT IDs:** QUALITY-FIX-2 bug #2

**Context.** The X API v2 search endpoint treats several characters as
query operators: parentheses `()` (grouping), colons `:` (field qualifiers
like `is:`, `from:`), quotes `""` (exact match), `#` (hashtag), `@`
(mention), and boolean keywords `AND`/`OR`/`NOT`. Passing raw user text or
LLM-generated topic titles containing these characters (e.g.
`"why Tencent's (HKG: 0700) stock..."`) causes HTTP 400, which cascades
into a total pipeline failure (no tweet data → Researcher crashes →
Writer never called → no article).

**Decision Drivers.** Robustness (user input is unpredictable); X API
strictness (operators must be well-formed); separation of concerns
(sanitisation should not be scattered across agents).

**Decision.** Centralised query sanitisation in
`pred17ator.tools.search._query_util.sanitise_x_query()`. Both Scout and
Researcher call it before constructing `XSearchInput`. The function:
1. Strips stock-exchange notation (`(HKG: 0700)`, `(0700.HK)`, `NYSE: AAPL`)
2. Removes `()`, `:`, `"`, `#`, `@` characters
3. Removes `Trending:` prefix
4. Removes X reserved keywords (`is:`, `from:`, `to:`, `AND`, `OR`, `NOT`)
5. Normalises dashes, quotes, and special punctuation
6. Truncates to 120 chars (keyword-rich prefix)

**Positive.** Single point of sanitisation; any agent that constructs an X
search query is protected; eliminates the most common 400 cause.
**Negative.** Over-strips some queries (e.g. `@mentions` are removed even
when they might be valid search terms); acceptable trade-off for robustness.
**Validation.** X search no longer returns 400 on parenthesised input;
pipeline completes through Writer with real tweet data.

---

### ADR-0039 — Model migration to Claude Fable 5 + 4-model fallback chain (supersedes ADR-0009, amends ADR-0010)

- **Status:** Superseded by ADR-0043 · **Date:** 2026-06-20 · **Reversibility:** Type-2
- **Supersedes:** ADR-0009 (fallback chain order); amends ADR-0010 (high-stakes default model)
- **PRD Anchors:** §Error Handling & Resilience, §Core Mechanisms (Model Routing)
- **Feature/AT IDs:** AT-080 (chain-order assertion), AT-090 (model-routing matrix)

**Context.** ADR-0009 froze the fallback chain as
`Grok-4 → Claude Opus → Zhipu GLM → MiniMax → DeepSeek`, and ADR-0010 routed
the high-stakes nodes (Critic, Safety, Supervisor) to `anthropic/claude-opus-4-7`.
On **2026-06-20** the model lineup was migrated in `config/models.yaml`: the
default and every per-agent `model` became `anthropic/claude-fable-5`, and the
per-agent `fallback_chain` became the four-model sequence
`anthropic/claude-fable-5 → x-ai/grok-4.3 → z-ai/glm-5.2 → deepseek/deepseek-v4-pro`
(MiniMax dropped from the LLM text chain; MiniMax remains the video provider per
ADR-0035). The decision records (ADR-0009/0010) predate this migration and were
left describing the superseded lineup — a documentation drift surfaced by the
2026-06-25 integrity audit.

**Decision Drivers.** Keep the decision log truthful to the running config
(`config/models.yaml` is the executable source of truth); preserve the
chain-order-frozen discipline of ADR-0009 by recording the new order in a
superseding ADR rather than silently editing the historical record; retain
MiniMax for video (ADR-0035) while removing it from the LLM text chain.

**Decision.** Record the migrated lineup as the authoritative model routing:
all agents default to `anthropic/claude-fable-5`; the frozen LLM fallback chain
is `Claude Fable 5 → Grok 4.3 → Zhipu GLM 5.2 → DeepSeek V4`. ADR-0010's
"Claude Opus high-stakes" intent is preserved in spirit — the strongest
available model (now Claude Fable 5) is the default for the high-stakes nodes;
the anti-self-eval guard (FR-06.6) still forces a distinct fallback model when
Writer and Critic resolve to the same model.

**Positive.** Decision log matches the executable config; chain order remains
explicit and test-asserted (AT-080); single primary vendor simplifies cost
attribution.
**Negative.** Heavier single-vendor concentration on Anthropic for the primary
slot — mitigated by the 3-deep cross-vendor fallback (Grok / Zhipu / DeepSeek).

**Note — residual config reconciliation.** `config/default.yaml`'s global
`llm_fallback_chain` still lists five entries including a bare `minimax`
token (asserted by `test_default_llm_fallback_chain`, `len == 5`), whereas the
per-agent chains in `config/models.yaml` list four entries without MiniMax.
These two keys model different layers (global provider list vs per-agent text
chain); reconciling them (and the bare-`minimax` slug vs the canonical
`vendor/model` form) is tracked as a follow-up and intentionally **not** changed
here because it is coupled to a frozen test and would be a behavioural change.

**Validation.** `config/models.yaml` per-agent `model` == `anthropic/claude-fable-5`
for all agents; per-agent `fallback_chain` length == 4 with the order above;
full test suite green (2258 passed).

---

### ADR-0040 — Python 3.14.11 & `uv 0.14.0+` Runtime Baseline

- **Status:** Accepted · **Date:** 2026-12-22 · **Reversibility:** Type-1
- **Supersedes:** ADR-0005, ADR-0030
- **PRD Anchors:** Doc #6 §3–§4 (Runtime & Toolchain Pinning), CI Toolchain
- **Feature/AT IDs:** `AT-005`, `tests/meta/test_ci_config.py`

**Context.** By December 2026, Python `3.14.11` is the mature production Python release line with full wheel coverage across the entire dependency graph (`langgraph`, `chromadb`, `onnxruntime`, `orjson`, `pydantic`, `fastapi`, `playwright`). Evaluating Python `3.15` revealed two hard upstream binary-wheel blockers: `onnxruntime` (required transitively by `chromadb`) and `orjson` do not yet ship stable Python 3.15 wheels. `uv 0.14.0+` is required to provision and lock Python `3.14.11` cleanly across developer machines and GitHub Actions.

**Decision Drivers.** Modern Python 3.14 performance and typing improvements; zero native-wheel build failures in CI (`uv sync --frozen --all-extras`); strict toolchain parity across `.python-version`, `pyproject.toml`, `.pre-commit-config.yaml`, and `.github/workflows/pr.yml`.

**Considered Options.** (a) Remain on the older Python line (ADR-0005); (b) Upgrade to **Python 3.14.11** with `requires-python = ">=3.14"` and `uv >= 0.14.0`; (c) Jump to Python 3.15 and compile native extensions from source.

**Decision.** **(b)** — standardize on **Python 3.14.11** (`requires-python = ">=3.14"`, `target-version = "py314"` in Ruff/Black, `python_version = "3.14"` in Mypy) and **`uv >= 0.14.0`**. Python 3.15 remains deferred until both `onnxruntime` and `orjson` publish official cp315 wheels.

**Positive Consequences.** 100% prebuilt binary wheel resolution in seconds; modern Python 3.14 syntax and runtime speedups; unified CI and pre-commit toolchain assertion (`sys.version_info[:3] == (3, 14, 11)`).
**Negative Consequences / Risks.** Any contributor machine running older `uv` must upgrade to `>= 0.14.0` — mitigated by `astral-sh/setup-uv@v5` pinning `0.14.0` in CI and clear quickstart instructions in `README.md` and Doc #11.
**Validation.** `.github/workflows/pr.yml` asserts exact `(3, 14, 11)`; `uv sync --frozen --all-extras`, `ruff`, `black --target-version py314`, `mypy --strict`, and full `pytest` suite pass green.

---

### ADR-0041 — 100% X-Only Platform Scope Simplification

- **Status:** Accepted · **Date:** 2026-12-22 · **Reversibility:** Type-1
- **Supersedes:** ADR-0022, ADR-0027
- **PRD Anchors:** PRD Scope & Core Workflows, §Content Safety, §Publisher
- **Feature/AT IDs:** `F-04`, `F-09`, `F-10`, `AT-089..AT-110`

**Context.** Supporting multiple divergent publishing ecosystems forced heavyweight dependencies, platform-specific moderation branches, duplicated drafting/formatting prompts, and complex UI workflows that diluted X (Twitter) content craft. The product mission consolidated exclusively onto delivering a best-in-class X content studio supporting single posts (`<= 280` chars) and connected threads (`3–7` tweets, up to 25) with editorial images and synchronized-audio video.

**Decision Drivers.** Single-platform product excellence for X; elimination of dead SDKs, local heavyweight NLP models, and unmaintained platform adapters; slimmer SHA-256 prompt catalog (17 focused YAML files); faster, tighter safety and formatting guarantees.

**Considered Options.** (a) Maintain three separate publishing stacks with conditional feature flags; (b) Simplify to **100% X-only scope** across schemas, prompts, agents, tools, safety, and Studio UI.

**Decision.** **(b)** — constrain `Platform` strictly to `Literal["x"]` in `src/pred17ator/models/writer.py`, streamline `WriterOutput` to `XThreadAdaptation` (`mode ∈ {"single", "thread"}`), focus `SafetyOutput` and `P-21.safety.safety_eval` exclusively on X content safety (`x_policy`, `toxicity`, `bias`, `policy_risk`, `misinformation`, `pii_leak`, `prompt_injection`), retain `XPublisher` (`src/pred17ator/tools/publishing/x.py`) with `dry_run_ok` and live X API v2 dispatch, and remove obsolete third-party platform SDKs and CN-specific toxicity classifiers (superseding ADR-0022 and ADR-0027).

**Positive Consequences.** Dramatically simpler codebase and dependency tree; unified 17-prompt SHA-256-locked catalog; sharp 280-character validation across Writer, Editor, Critic, Publisher, and Studio composer.
**Negative Consequences / Risks.** Adding a second social platform later requires an explicit new ADR and schema evolution — accepted as intentional focus.
**Validation.** `tests/unit/models/`, `tests/unit/agents/`, `tests/unit/tools/test_multi_platform_publishers.py`, and `pred17ator doctor` verify X-only contracts cleanly.

---

### ADR-0042 — FastAPI + React 19 / TypeScript / Vite / Tailwind CSS v4 Hybrid X Studio on `:8000`

- **Status:** Accepted · **Date:** 2026-12-22 · **Reversibility:** Type-2
- **Supersedes:** ADR-0015, ADR-0028
- **PRD Anchors:** §Tech Stack, Doc #5 UI/UX Design Specifications
- **Feature/AT IDs:** `F-05`, `F-08`, `tests/unit/web/test_web_api.py`, `tests/ui/test_studio_e2e.py`, `tests/ui/test_studio_human_e2e.py`

**Context.** A script-rerun Python UI framework could not deliver live WebSocket pipeline streaming, instant inline X tweet editing with 250/280-character rings, debounced auto-save, interactive storyboard media regeneration with HTTP `Range` MP4 scrubbing, dynamic provider/model pickers, or clean `?campaign=<id>` URL state persistence.

**Decision Drivers.** Real-time WebSocket responsiveness; single-binary / single-port self-hosted simplicity (`pred17ator serve --host 127.0.0.1 --port 8000`); full offline dependency injection for FastAPI + Playwright E2E testing; typed REST/WebSocket schemas.

**Considered Options.** (a) Continue extending the legacy Python UI; (b) Deploy separate Next.js + Python API servers requiring two runtime processes; (c) Build a **FastAPI `:8000` backend serving a prebuilt React 19 / TypeScript / Vite / Tailwind CSS v4 SPA** (`src/pred17ator/web/` + `frontend/studio/` compiled to `src/pred17ator/web/static/`).

**Decision.** **(c)** — ship the **Hybrid X Studio** powered by FastAPI + Uvicorn + WebSockets on port `:8000` (`pred17ator serve`), serving REST endpoints (`/api/health`, `/api/budget`, `/api/providers/models`, `/api/campaigns/*`, `/api/media/*` with HTTP `Range`, path-traversal guards, and SVG `Content-Security-Policy: sandbox`), HMAC-SHA256 human checkpoint callbacks (`/approve`, `/reject`), WebSocket `/api/campaigns/{thread_id}/stream`, and the static React 19 SPA (`ZenLauncher`, `AnglePicker`, `XThreadComposer`, `StoryboardCanvas`, `CompanionRail`, `PublishModal`, `CampaignSidebar`).

**Positive Consequences.** Single self-hosted server on `:8000`; sub-second UI responsiveness; real Playwright human-mimicking browser E2E tests running hermetically at `$0.00`; clean `import-linter` top layer `pred17ator.web`.
**Negative Consequences / Risks.** Frontend edits require `npm run build` inside `frontend/studio/` to refresh `src/pred17ator/web/static/` — mitigated by automated Playwright assertions against the built bundle.
**Validation.** `tests/unit/web/test_web_api.py`, `tests/ui/test_studio_e2e.py`, and `tests/ui/test_studio_human_e2e.py` pass 100% in headless Chromium.

---

### ADR-0043 — Dual-Provider Architecture (OpenRouter + Direct Google Gemini API), Unified Gemini 4 Neon with Default Maximum Thinking Level (`"max"`), Nano Banana 3 Images, Google Gemini Omni 1.2 Flash Video, and Dynamic Live Model Catalog

- **Status:** Accepted · **Date:** 2026-12-22 · **Reversibility:** Type-2
- **Supersedes:** ADR-0009, ADR-0010, ADR-0035, ADR-0039
- **PRD Anchors:** §Core Mechanisms (Model Routing), §Visual Artist, §Error Handling & Resilience
- **Feature/AT IDs:** `F-03`, `F-07`, `F-09`, `tests/unit/llm/`, `tests/unit/tools/`, `tests/e2e/test_live_openrouter.py`

**Context.** Maintaining a fragmented 4–5 vendor LLM text chain created uneven instruction following, JSON schema drift, and multi-vendor key overhead, while locking exclusively to OpenRouter prevented users with a Direct Google Gemini API key from connecting directly to `generativelanguage.googleapis.com`. Additionally, modern reasoning models expose explicit thinking-effort controls, and Google's latest Omni video model (`google/gemini-omni-1.2-flash`, canonical slug `google/gemini-omni-1.2-flash-20261105`) supersedes earlier video models with synchronized native audio and flexible `3..15s` durations across `360p|720p|1080p|4K`.

**Decision Drivers.** Dual-provider flexibility (`openrouter` and direct `gemini`) with zero new runtime SDK dependencies; maximum reasoning quality by default without JSON truncation; latest Google multimodal image and synchronized-audio video models; dynamic live model discovery in Hybrid X Studio; unified cost attribution under the `$5.00` global budget cap.

**Considered Options.** (a) Remain OpenRouter-only with static hardcoded model lists; (b) Add a separate third-party Gemini SDK alongside LiteLLM; (c) Implement a **Dual-Provider architecture** extending `LLMGateway` (LiteLLM `openrouter/` + `gemini/`), lightweight `httpx` Direct Gemini media adapters, **default `"max"` Thinking Level**, **Google Gemini Omni 1.2 Flash** video, and a live **`ModelCatalogService`**.

**Decision.** **(c)**:
1. **Dual Providers:** Support both OpenRouter (`PRED17_OPENROUTER_API_KEY` / `OPENROUTER_API_KEY` → `openrouter.ai`) and Direct Google Gemini API (`PRED17_GEMINI_API_KEY` / `GEMINI_API_KEY` / `GOOGLE_API_KEY` → `generativelanguage.googleapis.com`), selectable via `PRED17_LLM_PROVIDER` and Hybrid X Studio's ZenLauncher.
2. **Unified Reasoning Model & Default Maximum Thinking Level:** Standardize reasoning, drafting, critic, and safety agents on **`google/gemini-4-neon`** (OpenRouter) / **`gemini-4-neon`** (Direct Gemini) with `Critic` defaulting to `allow_self_eval=True` (and optional cross-family Critic model override via `config/models.yaml` or Studio picker). Expose `thinking_level ∈ {"minimal", "low", "medium", "high", "xhigh", "max"}` defaulting to **`"max"` ("Maximum")** across both providers:
   - `"max"` resolves dynamically to `"xhigh"` on `gemini-4-neon`/`hydrogen`, `"high"` on `gemini-4-carbon`/`argon`/`gemini-3*`, and `"max"` via `extra_body={"reasoning": {"effort": "max"}}` on OpenRouter models declaring `"max"`.
   - When effective thinking is `"xhigh"`/`"max"`, `LLMGateway` automatically bumps `max_tokens >= 16384` and `timeout_s >= 180.0` to prevent reasoning-token truncation, and strips `<thinking>...</thinking>` tags server-side.
3. **Images & Latest Google Omni Video:**
   - Images: **`google/gemini-nano-banana-3`** via `OpenRouterImageAdapter` (`openrouter.image`) or `GeminiImageAdapter` (`gemini.image`, `generateContent` `responseModalities: ["TEXT", "IMAGE"]`), with offline `LLMImageAdapter` SVG fallback.
   - Video: **`google/gemini-omni-1.2-flash`** (`canonical_slug: google/gemini-omni-1.2-flash-20261105`) via `OpenRouterVideoAdapter` (`openrouter.video`) or `GeminiVideoAdapter` (`gemini.video`, Direct Gemini Interactions API `POST /v1beta/interactions` → poll `GET /v1beta/interactions/{id}` → URI download), with local `FFmpegVideoAdapter` fallback. Parameters: `duration_s` `3..15s` (default `4s`), `resolution` `360p|720p|1080p|4K` (default `720p`), `aspect_ratio` `16:9|9:16`, native synchronized audio always on (`generate_audio` omitted). Pricing: `$0.023172/s` (`360p`), `$0.069504/s` (`720p`, ~$0.28 for 4s), `$0.104256/s` (`1080p`), `$0.208512/s` (`4K`).
4. **Dynamic Live Model Catalog:** `ModelCatalogService` (`src/pred17ator/llm/catalog.py`) powers `GET /api/providers/models?provider=openrouter|gemini&refresh=false` so Studio users can search and pick any live reasoning, image, or video model without code or YAML edits.

**Positive Consequences.** Direct Gemini API removes OpenRouter single-point-of-failure; Maximum Thinking elevates X writing, critique, and safety rigor; Omni 1.2 Flash delivers native-audio video across 4 resolutions; zero extra third-party SDK bloat.
**Negative Consequences / Risks.** Maximum thinking consumes more output tokens and wall-clock latency — mitigated by automatic `max_tokens >= 16384` / `timeout_s >= 180.0` headroom, user-selectable thinking levels (`minimal..max`), and strict `$5.00` SQLite pre-flight budget enforcement (ADR-0044).
**Validation.** Unit tests covering Dual-Provider routing, `"max"` effort mapping, `<thinking>` stripping, `ModelCatalogService`, Nano Banana 3, and Omni 1.2 Flash adapters, plus opt-in `@pytest.mark.live_llm` end-to-end verification.

---

### ADR-0044 — Persistent SQLite Global `$5.00` Budget Guard (`cost_ledger.sqlite`) & `AsyncSqliteSaver` WAL Checkpointer

- **Status:** Accepted · **Date:** 2026-12-22 · **Reversibility:** Type-2
- **Supersedes:** ADR-0012 (supersedes); ADR-0008 (amends)
- **PRD Anchors:** §NFRs (Cost Control), §Data Models & Schemas (Checkpointer)
- **Feature/AT IDs:** `BR-09`, `AT-101..AT-103`, `tests/unit/observability/test_cost*.py`, `tests/integration/test_cost_cap_flow.py`, `tests/unit/graph/test_checkpointer.py`

**Context.** Running an external proxy server just to track API spend added unnecessary operational overhead for a self-hosted studio, while an in-memory-only budget counter reset on server restarts. Meanwhile, LangGraph's async execution inside FastAPI required an async SQLite checkpointer (`AsyncSqliteSaver`) with WAL mode enabled to avoid event-loop blocking and database lock errors under concurrent Studio requests. With unified Gemini 4 Neon + Nano Banana 3 + Omni 1.2 Flash pricing (~$0.15–$0.55 per campaign), a strict **`$5.00`** global cumulative cap provides tight, transparent cost safety out of the box.

**Decision Drivers.** Zero-ops self-hosted deployment (no external proxy server required); crash-safe cross-restart cumulative budget enforcement; pre-flight blocking before paid outbound calls; non-blocking async LangGraph checkpointing.

**Considered Options.** (a) Deploy an external proxy server with Redis/Postgres solely for cost capping; (b) Use an in-memory counter per process; (c) Embed a **WAL-mode SQLite cost ledger (`cost_ledger.sqlite`)** in `CostTracker` enforcing a **`$5.00` per-run and global cumulative cap**, paired with **`AsyncSqliteSaver` (WAL mode, `checkpoints.sqlite`)**.

**Decision.** **(c)**:
1. **`CostTracker` (`src/pred17ator/observability/cost.py`):** Persists every LLM, image, and video call (`thread_id`, `agent`, `model`, `modality`, `cost_usd`, `prompt_tokens`, `completion_tokens`, `latency_ms`, `status`) into `cost_ledger.sqlite` (`PRAGMA journal_mode=WAL`, `busy_timeout=5000`). Enforces a **`$5.00`** default per-run AND global cap (`PRED17_COST_CAP_USD`, `PRED17_GLOBAL_COST_CAP_USD`), fires a one-time warning at `80%` (`$4.00`), executes pre-flight `check_budget(thread_id, estimated_usd)` before outbound API calls, and persists overages before raising `BudgetExceededError` (mapped to HTTP `402 Payment Required` in FastAPI). Exposed via `GET /api/budget` and `pred17ator budget`.
2. **`AsyncSqliteSaver` WAL Checkpointer (`src/pred17ator/graph/checkpointer.py`):** Amends ADR-0008 so local/single-host runs use `AsyncSqliteSaver` (`aiosqlite` + WAL mode, `checkpoints.sqlite`), retaining the optional `AsyncPostgresSaver` configuration path (`PRED17_CHECKPOINTER__BACKEND=postgres`) for multi-replica Kubernetes deployments.

**Positive Consequences.** Iron-clad `$5.00` global spend ceiling survives restarts with zero external proxy infrastructure; clean async concurrency under FastAPI/Uvicorn; full auditability in SQLite and Studio's Budget Ledger drawer.
**Negative Consequences / Risks.** SQLite WAL files require single-node PVC storage (`ReadWriteOnce`) — mitigated by optional Postgres backend for multi-node Kubernetes (Phase 3).
**Validation.** `tests/unit/observability/test_cost.py`, `tests/unit/observability/test_cost_at.py`, `tests/integration/test_cost_cap_flow.py`, `tests/unit/graph/test_checkpointer.py`, and `pred17ator budget` / `GET /api/budget`.

---

*End of Document #10 — Architecture Decision Records v2.0.*

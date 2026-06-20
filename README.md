<!-- Doc version: 1.1 · Last updated: 2026-05-05 · Status: Implementation-ready (Phase 1) · Owner: Lead Engineer · Source of truth: docs/product_requirements_document.md v1.4 + every numbered doc at v1.1 -->
<!-- v1.1 changelog: PRD bumped to v1.4 and all 12 numbered specs to v1.1; replaced the marketing label "LangGraph 2026" with the precise version "LangGraph 0.6 (the 2026 release line)"; added the no-video p50 (≤ 12 min) and Supervisor decision p95 (≤ 200 ms) NFR rows; pinned `langgraph>=0.6,<0.7` and `pydantic>=2.10`; ADR ledger grew from 20 to 21 with ADR-0027 (WeChat publish gate authority on `SafetyOutput.wechat_policy_safe`). -->
<!-- v1.2 changelog: LangGraph baseline upgraded from 0.6.x to **1.1.x** (the 2026 stable line; v1.0 GA 2025-10-17 with a no-breaking-changes-until-2.0 commitment; latest stable 1.1.10 on 2026-04-27). Pin updated to `langgraph>=1.1,<2.0`. ADR ledger grows to 22 with ADR-0029 (LangGraph 0.6 → 1.1 baseline upgrade). Affected docs: HLD #2 v1.2, Standards #6 v1.2, Contract Spec #7 v1.2, Prompt Catalog #8 v1.2, Test Plan #9 v1.2, ADRs #10 v1.2, Runbook #11 v1.2. -->

# pred17ator

> **Self-hosted, multi-agent content-creation system** for the solo creator. From a single sentence to a publish-ready, brand-consistent, multi-platform piece — with the human always in the driver's seat.

pred17ator automates the full content pipeline: topic discovery, research, drafting, visual asset generation, quality critique, safety screening, human review, multi-platform publishing, and post-publish performance analytics. It is built on **LangGraph 1.1** (the 2026 stable line) with a deterministic Supervisor, bounded cycles, and strict Pydantic v2.10+ contracts between every agent.

---

### System Overview

```mermaid
graph TD
    User["User Demand / Chat"] --> Supervisor["Supervisor / Orchestrator"]
    Supervisor --> Scout["Trend & Mood Scout"]
    Scout --> Topic["Topic Selector"]
    Topic --> Researcher["Researcher"]
    Researcher --> Writer["Writer"]
    Writer --> Visual["Visual Artist"]
    Visual --> Editor["Editor / Refiner"]

    Editor <--> Critic["Quality Critic"]

    Critic --> Safety["Content Safety Agent"]
    Safety --> Human{"Human Review Checkpoint"}
    Human -->|Feedback| Editor
    Human -->|Approved| Publisher["Publisher Agent"]
    Publisher --> Analyst["Performance Analyst"]
    Analyst --> Memory["Shared Memory Layer"]
    Memory --> Supervisor
    Supervisor -.->|Crash / Re-route| Checkpoint["LangGraph Persistent Checkpoint"]

    style Safety fill:#FF4444,stroke:#FF4444
```

**Eleven specialised agents** collaborate over a single typed `GraphState` persisted by LangGraph's checkpointer, with a YAML-driven deterministic Supervisor routing transitions and bounded cycles preventing runaway loops.

---

### Key Capabilities

| # | Capability | Agent(s) | Detail |
|---|-----------|----------|--------|
| 1 | **Topic Selection** | Trend & Mood Scout + Topic Selector | 3 ranked proposals with virality/mood scores from X, WeChat, web sources in ≤ 60 s |
| 2 | **Platform-Optimised Writing** | Researcher + Writer | RAG-grounded drafts with per-platform adaptations (Medium, WeChat, X) |
| 3 | **Consistent Visual Assets** | Visual Artist | Reference-image-locked generation via Grok Imagine; CLIP ≥ 0.85 gate |
| 4 | **Iterative Quality Refinement** | Editor ↔ Quality Critic | Bounded cycles (≤ 3 iterations) with 7-dimension rubric scoring |
| 5 | **Conversational Feedback** | Supervisor + Human Checkpoint | Partial-section regeneration from natural-language demands |
| 6 | **Post-Publish Insights** | Quality Critic + Performance Analyst | Structured critique + 24 h engagement-vs-baseline reports |
| 7 | **Continuous Trend Tracking** | Trend & Mood Scout | Scheduled + on-demand listening across social/web/news with sentiment analysis |

---

### Tech Stack

| Layer | Technology                                                                        |
|-------|-----------------------------------------------------------------------------------|
| Orchestration | LangGraph 1.1.x (`langgraph>=1.1,<2.0`) + LangGraph Studio (the 2026 stable line) |
| LLM Gateway | OpenRouter (primary) + LiteLLM (fallback proxy)                                   |
| LLM Providers | Grok-4, Claude Opus, Zhipu GLM, DeepSeek, MiniMax, Gemini                         |
| Memory / Vector DB | Chroma (MVP; Pinecone migration documented)                                       |
| Embedding Model | `sentence-transformers/all-MiniLM-L6-v2` (384 dims)                               |
| Visual Generation | Grok Imagine (primary); MiniMax (fallback)                                        |
| Frontend | Streamlit (MVP); cyber-noir dark-mode UI                                          |
| Observability | LangGraph tracing → self-hosted Langfuse (PII-redacted, 10 % sampled)             |
| Deployment | Docker Compose (local/VPS); optional Kubernetes for >50 daily runs                |
| Language | Python 3.13 · Pydantic v2.10+ · strict typing (`mypy --strict`)                 |
| Security | Docker secrets / Doppler / Vault · Prompt-injection defence (5-layer)             |

---

### Non-Functional Requirements

| NFR | Target |
|-----|--------|
| Full-cycle latency (committed) | ≤ 45 min p50 (text + visuals + video) |
| Full-cycle latency (no video) | **≤ 12 min p50** (text + visuals only) |
| Full-cycle latency (stretch) | ≤ 8 min (text + 3 images + 1 short video) |
| Supervisor decision latency | ≤ 200 ms p95 (deterministic rule path) |
| Throughput | 5 concurrent sessions; 20 pieces/day on single node |
| Per-piece cost | $6–12 average; **$20 hard cap** per campaign |
| Availability | 99.5 % uptime target |
| Security | API keys encrypted at rest; no persistent user content outside user infra |
| Style consistency | CLIP cosine ≥ 0.85 across all generated visuals |

---

### Implementation Phases

| Phase | Scope | Duration |
|-------|-------|----------|
| **Phase 1 — Core Text Pipeline (MVP)** | Supervisor, Scout, Topic Selector, Researcher, Writer, Editor, Critic, Publisher; single platform; Chroma memory; Streamlit UI | 4–6 weeks |
| **Phase 2 — Visuals + Multi-Platform** | + Visual Artist, Content Safety Agent; all 3 publishing platforms; Grok Imagine + CLIP gate | +3–4 weeks |
| **Phase 3 — Analytics & Scaling** | + Performance Analyst; closed-loop engagement tracking; scheduled scans; optional Kubernetes | +3–4 weeks |

---

### Architecture North Stars

1. **Determinism over cleverness** — routing rules in versioned YAML; LLM only as fallback.
2. **Schema-first** — every inter-agent message is a strict Pydantic v2 model; no free-form strings cross node boundaries.
3. **Bounded cycles, single writer** — `iteration_count` mutated only by the Supervisor.
4. **No silent failures** — every node wrapped in retry + circuit-breaker.
5. **No auto-publish, ever** — Human Checkpoint is the only path to the Publisher.
6. **Cost and safety as first-class citizens** — LiteLLM budget caps + Content Safety Agent gate.

---

### Project Structure

```
pred17ator/
├── src/pred17ator/           # The only importable package (src-layout)
│   ├── agents/               # One module per agent node
│   ├── graph/                # LangGraph topology, Supervisor, reducers, checkpointer
│   ├── schemas/              # Pydantic v2 contracts (single source of truth)
│   ├── tools/                # External side-effects (search, imaging, publishing, memory)
│   ├── llm/                  # Gateway + fallback chain + budget enforcement
│   ├── memory/               # Chroma wrapper + retention + backup
│   ├── safety/               # PII redaction, injection guard, WeChat policy engine
│   ├── observability/        # structlog, Langfuse exporter, OTel
│   ├── ui/                   # Streamlit components (cyber-noir theme)
│   └── utils/                # Dependency-free helpers
├── prompts/                  # Git-tracked YAML + Jinja2 prompt library (versioned)
├── config/                   # Runtime configuration (routing rules, thresholds, models)
├── tests/                    # unit / integration / e2e / eval (mirrors src/)
├── scripts/                  # Ops one-shots (replay, export, cost report)
├── docs/                     # Full specification suite (see below)
├── pyproject.toml            # Tool config + deps + entry-points
├── uv.lock                   # Committed lock file
├── Dockerfile
└── docker-compose.yaml
```

---

### Documentation Suite

The `docs/` directory contains 13 inter-linked, implementation-ready specification documents (the PRD plus 12 numbered specs) alongside a master inventory. Every document uses a consistent format: HTML-comment header, scope/fidelity-rule blockquote, numbered sections with reading-order maps, Mermaid diagrams, traceability matrices, and appendices.

| # | Document | Purpose                                                                                                                                            |
|---|----------|----------------------------------------------------------------------------------------------------------------------------------------------------|
| 1 | [Product Requirements Document](docs/product_requirements_document.md) | Vision, user stories, data models, NFRs, KPIs, phases                                                                                              |
| 2 | [System Architecture (HLD)](docs/02_system_architecture_hld.md) | Agent catalogue, LangGraph topology, state contracts, deployment                                                                                   |
| 3 | [Data Pipeline & Flow Specification](docs/03_data_pipeline_and_flow_specification.md) | End-to-end data flow, 12-stage catalog, checkpointing, replay                                                                                      |
| 4 | [Detailed Feature Specifications](docs/04_detailed_feature_specifications.md) | 17 features with GWT acceptance criteria, edge cases, MoSCoW priority                                                                              |
| 5 | [UI/UX Design Specifications & Mockup Deck](docs/05_ui_ux_design_specifications_and_mockup_deck.md) | Dark-mode cyber-noir design system, 14 screens, component library                                                                                  |
| 6 | [Project Directory Structure & Coding Standards](docs/06_project_directory_structure_and_coding_standards.md) | Repo layout, Python 3.13 toolchain, ruff/black/mypy, pre-commit                                                                                    |
| 7 | [Interface & Contract Specifications](docs/07_interface_and_contract_specifications.md) | Pydantic v2 strict models, tool signatures, error hierarchy                                                                                        |
| 8 | [Prompt Library Catalog](docs/08_prompt_library_catalog.md) | YAML + Jinja2 templates, 32 prompts, injection guardrails, promptfoo                                                                               |
| 9 | [Test Strategy & Acceptance Test Plan](docs/09_test_strategy_and_acceptance_test_plan.md) | 11-layer test pyramid, golden datasets, 110 acceptance tests                                                                                       |
| 10 | [Architecture Decision Records](docs/10_architecture_decision_records.md) | MADR 4.0 format, 22 accepted ADRs (incl. ADR-0027 WeChat publish gate authority + ADR-0029 LangGraph 0.6→1.1 baseline upgrade), append-only ledger |
| 11 | [Deployment & Operations Runbook](docs/11_deployment_and_operations_runbook.md) | Docker Compose setup, backup/restore, scaling, monitoring                                                                                          |
| 12 | [Security & Compliance Specification](docs/12_security_and_compliance_specification.md) | 5-layer injection defence, PII handling, GDPR/PIPL, SOC 2 mapping                                                                                  |
| 13 | [Evaluation & Monitoring Plan](docs/13_evaluation_and_monitoring_plan.md) | Critic calibration (Spearman ≥ 0.7), Safety P/R ≥ 0.95, drift detection                                                                            |
| — | [Document Inventory](docs/document_inventory.md) | Master index of all documents with owners, dependencies, priority                                                                                  |

**Fidelity rule** (applies across all docs): On conflict, the **PRD wins**, then HLD, then Pipeline Spec, then downstream documents in inventory order.

---

### Getting Started

> **Prerequisites:** Python 3.13, `uv` ≥ 0.5.0
>
> **Note:** Docker / Docker Compose is **not required** for the current
> Phase-1 MVP. The product runs entirely via `uv` + Streamlit. The Docker
> Compose topology (Chroma, Langfuse, LiteLLM proxy, Caddy) documented in
> the Deployment Runbook (Doc #11) is a **future-phase** deployment target
> for production VPS hosting — it is not yet implemented.

#### 1. Install

```bash
# Clone
git clone https://github.com/predator17/pred17ator.git && cd pred17ator

# Bootstrap environment (uv manages Python + all deps automatically)
uv python install 3.13.13
uv sync --all-extras --frozen
uv run pre-commit install --hook-type pre-commit --hook-type commit-msg
```

#### 2. Configure API keys

```bash
# Create your .env from the template
cp .env.example .env
```

Edit `.env` and fill in **at minimum**:

| Variable | Required? | Where to get it |
|----------|-----------|-----------------|
| `PRED17_OPENROUTER_API_KEY` | ✅ **Required** | https://openrouter.ai/keys |
| `OPENROUTER_API_KEY` | ✅ **Required** (same value) | Same — LiteLLM reads this env name |
| `PRED17_X_BEARER_TOKEN` | Optional (trend scanning) | https://developer.x.com → your app → Keys and tokens |
| `HTTPS_PROXY` / `HTTP_PROXY` | Optional (if `api.x.com` is firewall-blocked) | Your local HTTP proxy URL, e.g. `http://127.0.0.1:8118` |
| `NO_PROXY` | Optional (exempt OpenRouter from proxy) | `openrouter.ai,localhost,127.0.0.1` |

```bash
# Example minimal .env:
# PRED17_OPENROUTER_API_KEY=sk-or-v1-xxxxx
# OPENROUTER_API_KEY=sk-or-v1-xxxxx
```

#### 3. Run the smoke test

```bash
uv run pytest -q -m "not slow and not live_llm"
```

#### 4. Launch the UI

```bash
# Start the Streamlit app (opens at http://localhost:8501)
uv run streamlit run src/pred17ator/ui/app.py --server.port 8501
```

**That's it.** Open http://localhost:8501 in your browser, go to the
**New Run** page, type your content demand, and press **Submit**.

#### What you'll see

1. **New Run** — enter a topic, click Submit; the pipeline runs
   (Scout → Topic → Research → Writer → Editor ↔ Critic → Human Checkpoint)
   and produces an **article + 3 images + a promo video**, all rendered
   inline in the browser.
2. **Cockpit** — live agent status, chat lane, cost meter, cycle meters.
3. **Review** — critic scores, safety report, approve/revise/reject.
4. **Publish** — export the finished article as Markdown to `drafts/`.

> **Tip:** If `api.x.com` is unreachable from your network (firewall
> block), set `HTTPS_PROXY` to your local proxy in `.env`. The
> `XSearchTool` reads it automatically. See
> `docs/notes/x-api-firewall-block.md` for details.

---

### Quality Gates

Every PR must pass the full CI ladder before merge:

| Gate | Tool | Threshold |
|------|------|-----------|
| Format | `ruff format` + `black` | Zero diff |
| Lint | `ruff check` (all families) | Zero violations |
| Types | `mypy --strict` | Zero errors |
| Architecture | `import-linter` | Layered deps enforced |
| Security | `bandit` + `pip-audit` + `detect-secrets` | Zero High findings |
| Unit tests | `pytest` | ≥ 85 % branch coverage |
| Contract tests | `pytest` | All node I/O schemas validated |
| Schema lock | Frozen-anchor tests | PRD-verbatim fields unchanged |

---

### License

Proprietary — All rights reserved. Unauthorized copying, modification, distribution, or use of this software is strictly prohibited.

---

*pred17ator — from a single sentence to a published piece, deterministically.*

<!-- Doc version: 1.0 · Last updated: 2026-05-03 · Status: Active -->

### Architecture Decision Records (ADRs)

---

## ADR-001: LangGraph as Orchestration Framework

**Status:** Accepted

**Context:** The system needs a framework that supports stateful directed graphs with cycles, conditional routing, human interrupts, and persistent checkpointing. Alternatives considered: CrewAI, AutoGen, custom async pipeline, Temporal.io.

**Decision:** Use LangGraph as the orchestration framework. It provides native support for all required features: TypedDict-based state with reducers, conditional edges, `interrupt()` for human-in-the-loop, SqliteSaver/PostgresSaver for checkpointing, and LangGraph Studio for visual debugging.

**Consequences:**
- (+) Native support for cycles, interrupts, and checkpointing without custom code
- (+) LangGraph Studio provides free visual debugging and step-through
- (+) Strong integration with LangChain ecosystem (tools, models, memory)
- (-) Tied to LangChain/LangGraph ecosystem; migration would be costly
- (-) LangGraph is still evolving; API changes possible between versions

---

## ADR-002: Deterministic Supervisor with LLM Fallback

**Status:** Accepted

**Context:** The Supervisor/Orchestrator routes between agents and handles edge cases. A fully LLM-driven Supervisor is flexible but expensive, non-deterministic, and hard to test. A fully deterministic router is fast and testable but cannot handle ambiguous user feedback.

**Decision:** Supervisor uses a deterministic YAML rule engine as the default routing mechanism. Only ambiguous interrupts (unparseable user feedback, unexpected state combinations) fall through to LLM-based routing via Claude Opus.

**Consequences:**
- (+) 95%+ of routing decisions are deterministic, fast, and free (no LLM cost)
- (+) Routing rules are versioned in YAML, reviewable, and testable
- (+) Deterministic routing is reproducible — same state always produces same route
- (-) YAML rules must be maintained and updated as new edge cases are discovered
- (-) LLM fallback path adds latency (~2s) and cost for ambiguous cases

---

## ADR-003: Chroma as MVP Vector Database

**Status:** Accepted

**Context:** The system needs a vector store for memory (past drafts, feedback, style references, performance metrics). Alternatives: Pinecone (managed, cost), Weaviate (self-hosted, complex), Qdrant (self-hosted, good but less familiar).

**Decision:** Use Chroma as the local MVP default with `sentence-transformers/all-MiniLM-L6-v2` (384 dimensions). Migration path to Pinecone is documented for when daily runs exceed 30.

**Consequences:**
- (+) Zero infrastructure cost; runs in-process or as a local Docker container
- (+) Simple API; no credentials or network configuration
- (+) Good enough for single-node, solo-creator workload
- (-) No built-in replication or high availability
- (-) Backup is filesystem-level (tar the data directory), not a managed service
- (-) Will need migration to Pinecone if collection grows beyond ~100k vectors or QPS exceeds ~50

---

## ADR-004: Pydantic v2 Strict Typing for All Agent Contracts

**Status:** Accepted

**Context:** Multi-agent systems are prone to coordination failures when agents make assumptions about each other's output format. Unstructured data passing leads to silent bugs that only surface in production.

**Decision:** Every agent's output must be a strict Pydantic v2 BaseModel. Every graph edge validates the output model before the next node processes it. No bare dicts, no `Any` types, no optional fields without defaults.

**Consequences:**
- (+) Type errors caught at graph edge boundaries, not deep in agent logic
- (+) Contract tests are trivial — validate that output A satisfies input B's schema
- (+) IDE autocompletion and mypy catching work across agent boundaries
- (-) More upfront modeling work; every data shape must be designed before coding
- (-) Schema changes require coordinated updates across multiple files

---

## ADR-005: CLIP Cosine Similarity at 0.85 for Style Consistency

**Status:** Accepted

**Context:** The system needs to measure whether generated images match the user's reference style. Previous threshold of 0.92 was arbitrary and uncalibrated. Using the generator (Grok Imagine) to self-evaluate style consistency is circular.

**Decision:** Primary metric is CLIP embedding cosine similarity with a calibrated threshold of 0.85 (determined empirically on held-out good/bad reference pairs). Secondary scorer is an independent VLM (LLaVA or Grok-4 vision). Generator self-evaluation is explicitly excluded. Calibration set and script live in `eval/style_calibration/`.

**Consequences:**
- (+) Calibrated threshold is grounded in actual data, not guesswork
- (+) Independent VLM scorer provides a second opinion not biased by the generator
- (+) Threshold is configurable; can be tightened or relaxed based on user feedback
- (-) CLIP embeddings may not perfectly capture all style attributes (especially color grading)
- (-) Running two evaluation models adds ~2s latency per image

---

## ADR-006: OpenRouter as Primary LLM Gateway

**Status:** Accepted

**Context:** The system uses multiple LLM providers (Grok, Claude, Zhipu, MiniMax, DeepSeek, Gemini). Direct API integration with each provider would require separate authentication, billing, error handling, and fallback logic.

**Decision:** Use OpenRouter as the primary LLM gateway (single API key, model switching by string identifier). LiteLLM proxy as secondary for cost tracking and budget enforcement.

**Consequences:**
- (+) Single API key, unified billing, single point of configuration
- (+) Model switching is a string change in YAML config
- (+) OpenRouter handles rate limiting and basic failover
- (-) Additional network hop adds ~50-100ms latency per call
- (-) Dependent on OpenRouter availability (single point of failure)
- (-) LiteLLM proxy adds operational complexity

---

## ADR-007: Streamlit for MVP Frontend

**Status:** Accepted

**Context:** The system needs a frontend for the solo creator to interact with (chat, review drafts, view analytics). Alternatives: Gradio, custom React app, Next.js, FastAPI + vanilla HTML.

**Decision:** Use Streamlit for the MVP. It provides built-in chat components, rapid prototyping, and is acceptable for a single-user tool. A custom frontend may be needed for Phase 3 if UX requirements exceed Streamlit's capabilities.

**Consequences:**
- (+) Fastest path to working UI; chat interface is ~50 lines of Streamlit code
- (+) Built-in support for markdown rendering, dataframes, charts
- (+) No frontend build pipeline or JavaScript tooling required
- (-) Limited customization; dark-mode SaaS styling requires CSS hacks
- (-) Not ideal for complex multi-screen workflows
- (-) WebSocket reconnection can be unreliable in long-running sessions

---

## ADR-008: Cycle Bounds with Iteration Counters

**Status:** Accepted

**Context:** Multi-agent systems with feedback loops (Editor↔Critic, Human↔Editor) can iterate indefinitely if quality targets are never met or if user feedback is circular. This wastes LLM tokens, time, and money.

**Decision:** Every cycle in the graph has explicit termination conditions: maximum iteration count AND minimum delta threshold. Iteration counters are persisted in `GraphState.iteration_count` and enforced by the Supervisor. Exhaustion behavior is explicitly defined for each cycle type.

**Consequences:**
- (+) Guaranteed termination; no infinite loops
- (+) Cost control — each cycle has a maximum token budget
- (+) Latency control — each cycle has a maximum time budget
- (-) May terminate before reaching quality target (trades quality for cost/latency)
- (-) Thresholds need tuning based on real-world data

---

## ADR-009: Human Checkpoint as Auto-Pause (Not Auto-Approve)

**Status:** Accepted

**Context:** When human reviewers don't respond within the timeout, the system must decide what to do. Auto-approving unreviewed content is risky, especially for WeChat where AI-generated content is subject to platform policies and potential account suspension.

**Decision:** On timeout, the system auto-pauses and sends escalating notifications (30 min, 60 min, 120 min). No content is ever published without explicit human approval. WeChat drafts always require approval regardless of timeout.

**Consequences:**
- (+) Zero risk of unreviewed content being published
- (+) Compliant with WeChat content policies (human approval is documented)
- (-) Content pipeline stalls if human is unavailable for extended periods
- (-) Requires notification infrastructure (Telegram/Discord/Slack + email)

---

## ADR-010: Separate Ephemeral vs Persistent State

**Status:** Accepted

**Context:** LangGraph checkpointing persists the full GraphState on every node transition. Including ephemeral data (tool caches, prompt buffers, in-flight LLM futures) would bloat checkpoints and slow resume times.

**Decision:** GraphState contains only durable, checkpoint-worthy data (messages, artefacts, histories, routing decisions). Ephemeral data lives in a separate `EphemeralState` object that is rebuilt on resume and explicitly excluded from the checkpoint schema.

**Consequences:**
- (+) Checkpoints are small and fast to serialize/deserialize
- (+) Resume times are predictable and fast
- (+) Clean separation of concerns — durable vs transient data
- (-) Ephemeral state must be rebuilt on resume (adds ~1-2s to recovery)
- (-) Two state objects to manage; developers must be clear about which is which

---

## ADR-011: Golden Dataset Regression Gate

**Status:** Accepted

**Context:** LLM outputs are non-deterministic. Model upgrades and prompt changes can silently degrade output quality. Without an objective quality gate, degraded quality is only discovered after user complaints.

**Decision:** Maintain a golden dataset of 50+ human-labeled pieces. On any model or prompt change, run the full pipeline against the golden set and measure Spearman correlation between Critic scores and human ratings. Block rollout if correlation drops below 0.7.

**Consequences:**
- (+) Objective, automated quality gate for every change
- (+) Catches regressions before they reach production
- (+) Golden dataset grows over time, improving signal
- (-) Golden dataset requires ongoing curation and labeling effort
- (-) Running 50+ full pipeline evaluations takes ~30-60 minutes
- (-) Spearman correlation can be noisy with small datasets

---

## ADR-012: Docker Compose for MVP Deployment

**Status:** Accepted

**Context:** The system runs on a single VPS (8-vCPU/16GB) for a solo creator. Kubernetes provides robustness but adds significant operational complexity for a single-node deployment.

**Decision:** Use Docker Compose for Phase 1/2 deployment. Kubernetes is optional for Phase 3 if daily runs exceed 50. Docker Compose services: pred17ator-app, Chroma, Langfuse, Streamlit frontend, LiteLLM proxy.

**Consequences:**
- (+) Simple deployment: `docker compose up -d`
- (+) Easy backup/restore (single server)
- (+) Low operational overhead for a solo creator
- (-) No automatic failover or self-healing
- (-) Scaling requires manual intervention (vertical scaling or Kubernetes migration)
- (-) Monitoring is manual (check logs, Langfuse dashboard)

---

## ADR-013: Fallback Chain for LLM Failures

**Status:** Accepted

**Context:** Individual LLM providers have rate limits, downtime, and regional availability issues. A single-provider approach would make the entire system dependent on one provider's availability.

**Decision:** Implement a 5-tier fallback chain: Grok-4 → Claude Opus → Zhipu GLM → MiniMax → DeepSeek. High-stakes agents (Critic, Safety, Supervisor) start at Claude Opus. Cost-efficient agents (Writer, Editor) start at Grok-4. Exponential backoff between retries.

**Consequences:**
- (+) System remains functional even if primary provider is down
- (+) Cost optimization: expensive models (Claude Opus) only for high-stakes tasks
- (-) Fallback models may produce different quality output
- (-) Each provider requires its own prompt tuning
- (-) 5 providers means 5 sets of API keys to manage and rotate

---

## ADR-014: YAML + Jinja2 Prompt Management

**Status:** Accepted

**Context:** Prompts are iterated frequently (multiple times per week during development). Hard-coding prompts in Python source files requires code redeployment for every prompt change.

**Decision:** All prompts live in external YAML files with Jinja2 template support. Prompts are loaded at runtime via `PromptTemplate.from_yaml()`. Versioned directory structure: `prompts/v1.0/`. CHANGELOG required for every change.

**Consequences:**
- (+) Prompt changes require no code redeployment — just config update and restart
- (+) Prompts are version-controlled and reviewable in git
- (+) Jinja2 enables dynamic prompt construction (variable injection, conditionals)
- (-) Prompt errors (syntax, missing variables) only caught at runtime
- (-) Adds a template rendering step to every LLM call (~10ms overhead)

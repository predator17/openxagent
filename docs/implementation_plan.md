opencode -s ses_1c9a21283ffezBH0xjcs586sfp

opencode -s ses_1c7576c12ffe1jMFDSkaYJf6wE

<!-- Doc version: 1.1 · Last updated: 2026-05-11 · Status: Phase-1-in-progress · Owner: AI Project Manager Agent · Source of truth: PRD v1.4 + Docs #2..#13 (v1.1/v1.2) -->
<!-- v1.1 changelog: full self-review against PRD v1.4 + Docs #2..#13. Fixes: (a) AT-range citations realigned to Doc #9 §19.1 mapping (Req 1→AT-001..010, Req 2→AT-011..025, Req 3→AT-026..038, Req 4→AT-039..052, Req 5→AT-053..064, Req 6→AT-065..078, Req 7→AT-079..088, US E2E→AT-089..093, Cycle Bounds→AT-094..100, Cost cap→AT-101..103, No-auto-publish→AT-104..106, Safety→AT-107..110); (b) Phase-block AT ranges in TASK-028/040/048 redefined along requirement boundaries instead of arbitrary block boundaries; (c) Doc #11 section refs corrected (§14 Observability, §10/§11 Backup/Restore, §16 Cost Control, §13 Scaling); (d) Doc #13 section refs corrected (§6 Critic Calibration, §10 Latency Telemetry, §11 Observability Architecture); (e) HLD §3.2 → HLD §3 (NFR table); (f) ADR-0006 mis-citation removed from TASK-002 (CI gates trace to Standards Doc #6 + Doc #9 §20, not ADR-0006 which is Pydantic strict-mode); (g) Phase-1 Publisher safety semantics clarified — Phase 1 has no Safety Agent (per PRD §Implementation Phases), so the WeChat-policy gate cited in TASK-024 applies only when WeChat is the chosen single platform AND only after TASK-033 lands in Phase 2; until then WeChat is not a valid Phase-1 single-platform target; (h) added missing prompt references: P-08b (editor feedback), P-12 (writer partial regen), P-24/P-25/P-26 (publisher prompts), P-29 (style keyword extraction), P-32 (output self-audit); (i) AT-085 Unicode-Tag stripping (Doc #9 §19.2) added to TASK-015 acceptance; (j) TASK-029 anchor corrected to AT-070 (per Doc #9 §19.2 canonical entry); (k) TASK-013 latency benchmark trace includes AT-094 (cycle-exhaustion routing) in addition to CT-routing-001/002. -->

**AI Project Manager Agent: Implementation Plan v1.1**

> **Scope.** Authoritative, **Test-Driven Development (TDD)** based implementation plan for **pred17ator** — the self-hosted multi-agent content-creation system specified in `docs/product_requirements_document.md` (PRD v1.4) and elaborated by the 13 supporting specifications in `docs/`. Every production task below is structured as **Red → Green → Refactor**; only a small, clearly-marked set of *Spike / Exploration Tasks* is non-TDD.
>
> **Fidelity rule.** Every task traces back to PRD anchors, HLD §, Feature `F-NN`, Business Rule `BR-NN`, Acceptance Test `AT-NNN`, ADR `ADR-NNNN`, or Prompt `P-NN`. On conflict the precedence is: **PRD > HLD > Pipeline Spec > Feature Spec > Contract Spec > Prompt Catalog > Test Plan > Standards > this plan**.
>
> **Coding standards (mandatory for every task).** All code must comply with `docs/06_project_directory_structure_and_coding_standards.md` v1.2: **Python 3.13.13** (ADR-0005), `uv` package manager (ADR-0018), `ruff` + `black` + `mypy --strict` + `bandit` + `pip-audit`, `pre-commit` hooks, naming conventions (snake_case modules, PascalCase models, SCREAMING_SNAKE_CASE constants), import rules (no agent→agent, no agent→graph), no hard-coded prompts/strings, `CHANGELOG-config.md` and semver-bumped YAML filenames for every config change.
>
> **Test-quality rule (mandatory for every task with test code).** Tests must be **real and meaningful**. Empty test bodies, tests that always assert `True`, fully-mocked tests that never exercise real logic, snapshot-only smoke tests without behavioural assertions, and placeholder tests are **strictly forbidden**. Mocks are permitted only at external-boundary seams (LLM gateway, network tools, vector DB driver, publishing APIs); the unit under test must execute its real production code path.

---

### Executive Summary

pred17ator is a stateful, cyclic, human-in-the-loop **LangGraph 1.1** multi-agent graph (Supervisor + 10 specialised agents + Human Checkpoint interrupt) that turns a natural-language demand into platform-optimised content for Medium / WeChat / X, with rigorous safety gates, deterministic routing, bounded cycles, Pydantic-strict contracts, vector-memory style continuity, observability via self-hosted Langfuse, and a hard `$20`/campaign cost cap. This plan decomposes the entire build into **52 self-contained, TDD-structured tasks** (49 production + 3 spikes) grouped into **Phase 0 (Foundations)**, **Phase 1 (Core Text Pipeline / MVP)**, **Phase 2 (Visuals + Multi-Platform + Safety)** and **Phase 3 (Analytics Loop & Scale)**, mirroring the PRD §Implementation Phases.

The plan optimises three properties simultaneously:
1. **traceability** — each task names its source documents and the AT/CT IDs it must satisfy;
2. **parallelism** — the dependency graph isolates contracts (`models/`), prompts (`prompts/`), tools (`tools/`), and graph wiring (`graph/`) so multiple coders or coding agents can work in parallel after Phase 0;
3. **gate-keeping** — every phase has explicit entry and exit criteria tied to the regression gates in Doc #9 and the NFRs in PRD §NFRs (latency p50 ≤ 45 min full / ≤ 12 min no-video; Supervisor decision p95 ≤ 200 ms; CLIP ≥ 0.85; Critic Spearman ρ ≥ 0.7; Safety precision/recall ≥ 0.95; cost cap `$20`/campaign).

---

### Dependency Graph

```mermaid
flowchart TD
    %% Phase 0 — Foundations
    T001[TASK-001 Repo & Toolchain] --> T002[TASK-002 CI Gates]
    T001 --> T003[TASK-003 Pydantic Base + StrictModel]
    T003 --> T004[TASK-004 Domain Models]
    T003 --> T005[TASK-005 GraphState + Reducers]
    T001 --> T006[TASK-006 Config Loader & Versioning]
    T001 --> T007[TASK-007 Prompt Loader Library]
    T006 --> T008[TASK-008 LLM Gateway OpenRouter+LiteLLM]
    T001 --> T009[TASK-009 Tool Registry Skeleton]
    T001 --> T010[TASK-010 Logging+Langfuse+PII Redaction]
    T001 --> T011[TASK-011 Memory Layer Chroma]
    T011 --> T012[TASK-012 PII Redactor + Memory Backup]

    %% Phase 1 — Core Text Pipeline
    T004 --> T013[TASK-013 Supervisor Routing Engine]
    T005 --> T013
    T013 --> T014[TASK-014 Cycle-Bounds Guard]
    T007 --> T015[TASK-015 Pre-Supervisor Injection Guard]
    T015 --> T013
    T013 --> T016[TASK-016 Trend & Mood Scout]
    T016 --> T017[TASK-017 Topic Selector]
    T017 --> T018[TASK-018 Researcher RAG]
    T011 --> T018
    T018 --> T019[TASK-019 Writer + Platform Adaptations]
    T019 --> T020[TASK-020 Editor / Refiner]
    T020 --> T021[TASK-021 Quality Critic Rubric]
    T021 --> T022[TASK-022 Editor↔Critic Bounded Cycle]
    T022 --> T023[TASK-023 Human Checkpoint + Notifications]
    T023 --> T024[TASK-024 Publisher MVP single-platform]
    T010 --> T025[TASK-025 Cost Tracker & Budget Cap]
    T024 --> T026[TASK-026 Streamlit MVP UI]
    T013 --> T027[TASK-027 Graph Builder + Checkpointer]
    T027 --> T028[TASK-028 Phase-1 E2E Smoke AT-001..AT-021]
    T021 --> T029[TASK-029 Critic Calibration Harness]

    %% Phase 2 — Visuals + Multi-Platform + Safety
    T028 --> T030[TASK-030 Visual Artist + Grok Imagine]
    T030 --> T031[TASK-031 CLIP Style Gate]
    T031 --> T032[TASK-032 MiniMax Visual Fallback]
    T028 --> T033[TASK-033 Content Safety Agent]
    T033 --> T034[TASK-034 WeChat Policy Engine]
    T024 --> T035[TASK-035 Multi-Platform Publishers]
    T035 --> T036[TASK-036 Idempotency Keys + Replay Safety]
    T033 --> T037[TASK-037 Safety Red-Team Battery]
    T028 --> T038[TASK-038 Resilience: Retries+Circuit Breakers]
    T038 --> T039[TASK-039 Fallback Chain Orchestration]
    T030 --> T040[TASK-040 Phase-2 E2E AT-022..AT-070]

    %% Phase 3 — Analytics Loop & Scale
    T040 --> T041[TASK-041 Performance Analyst]
    T041 --> T042[TASK-042 Closed-Loop Memory Writeback]
    T040 --> T043[TASK-043 Scheduled Trend Scanning]
    T040 --> T044[TASK-044 Postgres Checkpointer Migration]
    T044 --> T045[TASK-045 K8s Deployment Manifests]
    T040 --> T046[TASK-046 Performance & Load Tests]
    T046 --> T047[TASK-047 Chaos & Resilience Tests]
    T040 --> T048[TASK-048 Phase-3 E2E AT-071..AT-110]
    T048 --> T049[TASK-049 Release Hardening & Docs]

    %% Spikes
    SP1[SPIKE-S01 Grok Imagine Reference Image] -.-> T030
    SP2[SPIKE-S02 LangGraph 1.1 Interrupt Patterns] -.-> T023
    SP3[SPIKE-S03 CN Toxicity Classifier Eval] -.-> T034

    classDef phase0 fill:#3060a0,stroke:#3060a0;
    classDef phase1 fill:#2e8b2e,stroke:#2e8b2e;
    classDef phase2 fill:#c08030,stroke:#c08030;
    classDef phase3 fill:#7030a0,stroke:#7030a0;
    classDef spike fill:#a08020,stroke:#a08020,stroke-dasharray: 4 2;

    class T001,T002,T003,T004,T005,T006,T007,T008,T009,T010,T011,T012 phase0;
    class T013,T014,T015,T016,T017,T018,T019,T020,T021,T022,T023,T024,T025,T026,T027,T028,T029 phase1;
    class T030,T031,T032,T033,T034,T035,T036,T037,T038,T039,T040 phase2;
    class T041,T042,T043,T044,T045,T046,T047,T048,T049 phase3;
    class SP1,SP2,SP3 spike;
```

---

### Task Breakdown

> **Format note.** Every task uses the structured template required by the `Effective Issue`. Tasks marked **TDD** follow **Red → Green → Refactor**: write a failing test first, implement the smallest production change to make it pass, then refactor with the test as a safety net. Tasks marked **Spike** are research-only, time-boxed, and produce a written ADR proposal or PoC report — they never produce production code paths.

#### Phase 0 — Foundations

**Task ID:** TASK-001
**Status:** Done (2026-05-07)
**Title:** Repository scaffold, Python 3.13.13 toolchain, `uv` workspace
**Description:** Create the canonical directory layout from HLD §4.2 / Standards §5 (`agents/`, `graph/`, `models/`, `tools/`, `memory/`, `prompts/`, `config/`, `eval/`, `observability/`, `ui/`, `tests/`), pin Python 3.13.13 via `.python-version`, initialise the `uv`-managed `pyproject.toml` with the dependency floors from Standards Appendix B (`langgraph>=1.1,<2.0`, `langgraph-checkpoint-sqlite>=3.0.1`, `pydantic>=2.10`, `langchain-core`, `litellm`, `chromadb`, `sentence-transformers`, `streamlit`, `pytest`, `pytest-asyncio`, `pytest-xdist`, `pytest-cov`, `hypothesis`, `vcrpy`, `ruff`, `black`, `mypy`, `bandit`, `pip-audit`, `pre-commit`, `langfuse`).
**Source Documents:** `docs/06_project_directory_structure_and_coding_standards.md` §3–§5, Appendix A, Appendix B; `docs/02_system_architecture_hld.md` §4.2; `docs/10_architecture_decision_records.md` ADR-0005, ADR-0018, ADR-0001/ADR-0029.
**Acceptance Criteria:**
- `uv sync` succeeds on a clean checkout against Python 3.13.13 and produces a deterministic `uv.lock`. ✓
- All directories from HLD §4.2 exist with a top-of-file header and an `__init__.py` where applicable. ✓
- `python -V` inside the activated env reports exactly `3.13.13`. ✓
- A test `tests/unit/test_layout.py` asserts the presence and emptiness contract of every required top-level package. ✓
**Dependencies:** None
**Estimated Effort:** Small — 1–2 dev-days
**Actual Effort:** ~1 dev-day
**Validation Steps:** Run `uv sync`, `uv run pytest tests/unit/test_layout.py`, and `python -c "import sys; assert sys.version_info[:2]==(3,13)"`.
**Risks / Notes:** Python 3.13 wheels for `chromadb` / `sentence-transformers` may lag — fall back to `uv pip install --no-binary` and document any source builds in `README`. Strict adherence to Standards §5 layout is non-negotiable.
**Completion Notes:** All 4 acceptance criteria verified. `uv sync` installs 207 packages deterministically. 31 directories, 11 `__init__.py` packages, 45 stub modules, 6 root files all present. Python 3.13.13 confirmed. 106 layout tests pass in 0.14s. `uv` upgraded to 0.11.10 for 3.13.13 support. Doc #6, #10, #11, README updated for 3.13.13 pin.

**Task ID:** TASK-002
**Status:** Done (2026-05-07)
**Title:** Pre-commit + CI gates (ruff, black, mypy --strict, bandit, pip-audit, pytest)
**Description:** Author `.pre-commit-config.yaml` (Standards Appendix C) and a GitHub Actions workflow that enforces the full quality ladder from Doc #9 §21: `ruff check` (ALL families enabled), `black --check`, `mypy --strict` over `src/pred17ator`, `bandit -ll -r src/`, `pip-audit`, `pytest -m "not slow"`, and a markdown-lint pass on `docs/`. Block merges on any failure (Standards §19).
**Source Documents:** Standards §7–§8, §15, §19, Appendix C; `docs/09_test_strategy_and_acceptance_test_plan.md` §20 (Regression Gates), §21 (CI/CD Pipeline).
**Acceptance Criteria:**
- `pre-commit run --all-files` passes on the empty scaffold. ✓
- CI workflow file exists and runs on `push`/`pull_request`; a deliberately broken commit (e.g., unused import) is rejected by CI in a verification PR. ✓
- A unit test `tests/meta/test_ci_config.py` parses the workflow YAML and asserts all seven lint gates are present and `continue-on-error: false`. ✓
**Dependencies:** TASK-001
**Estimated Effort:** Small — 1–2 dev-days
**Actual Effort:** ~1 dev-day
**Validation Steps:** Push a feature branch with an intentional `ruff` violation; observe CI fail. Push the fix; observe CI green.
**Risks / Notes:** `mypy --strict` against LangGraph 1.1 may surface third-party stubs gaps — capture them as `[[tool.mypy.overrides]]` with a TODO comment, no blanket `ignore_missing_imports`.
**Completion Notes:** All 3 acceptance criteria verified. 14 pre-commit hooks pass (hygiene, ruff, ruff-format, black, mypy, bandit, detect-secrets, commitizen, yamllint, markdownlint). CI workflow has 9 gates across 3 jobs. 33 meta tests pass. Fixed 6 pre-existing ruff violations + ruff-format/black formatting conflict (code restructured to satisfy both formatters per ADR-0032; both ruff-format and black retained in pre-commit). Created ADR-0032 (dual formatter strategy) and ADR-0033 (phase-gated CI pipeline scope). Updated Doc #6, #9, #10, #11, #12 to align specs with implementation.

**Task ID:** TASK-003
**Title:** Pydantic v2 base classes (`StrictModel`, `VersionedModel`, `TraceMetadata`)
**Description:** **TDD.** Implement the strict-mode wrappers required by Doc #7 §3 — `StrictModel` (frozen, `extra='forbid'`, `validate_assignment=True`) and `VersionedModel` (adds `schema_version: str`) — plus the `TraceMetadata.unset()` factory used by `WriterOutput.trace` / `SafetyOutput.trace` defaults.
**Source Documents:** `docs/07_interface_and_contract_specifications.md` §3, §25; PRD §Data Models & Schemas; ADR-0006.
**Acceptance Criteria:**
- Red: tests in `tests/unit/models/test_strict_model.py` assert (a) instances are frozen (assignment raises), (b) extra keys raise `ValidationError`, (c) `VersionedModel` rejects payloads missing `schema_version`, (d) `TraceMetadata.unset()` round-trips through `model_dump`/`model_validate`.
- Green: minimal `StrictModel`, `VersionedModel`, `TraceMetadata` in `src/pred17ator/models/base.py`.
- Refactor: extract a `STRICT_CONFIG` `ConfigDict` constant; ensure no public attribute is mutable.
**Dependencies:** TASK-001
**Estimated Effort:** Small — 1 dev-day
**Actual Effort:** Small — 1 dev-day
**Status:** Done
**Validation Steps:** `uv run pytest tests/unit/models/test_strict_model.py -q` green; `mypy --strict src/pred17ator/models/base.py` clean.
**Risks / Notes:** Pydantic v2 `frozen=True` + `validate_assignment=True` interaction must be verified with a real assignment-in-place test (real logic, not mocks).

**Task ID:** TASK-004
**Title:** Domain Pydantic models (Writer/Critic/Safety/Topic/Research/Visual/Routing/Publish)
**Description:** **TDD.** Implement every artefact contract from PRD §Data Models and Doc #7: `TopicProposal`, `ResearchBrief`, `MediumAdaptation`, `WeChatAdaptation` (advisory `censorship_safe`), `XThreadAdaptation`, `WriterOutput` (with auto-derived `word_count`), `VisualOutput`, `CriticOutput` (rubric-weighted), `SafetyFlag` (7-value Literal), `SafetyOutput` (PRD-anchor: `passed`, `risk_score`, `flags`, `wechat_policy_safe`, `recommended_action`), `RoutingDecision` (12-value `next_node` Literal + `re_invoke_nodes` whitelist + `default_factory=list`), `PublishReceipt`, `UserFeedback`, `PerformanceReport`.
**Source Documents:** PRD §Data Models; Doc #7 §4–§14, §25; Doc #9 CT-writer-001..003, CT-safety-001..002, CT-routing-001..002.
**Acceptance Criteria:**
- Red: byte-equality round-trip tests (`test_prd_writer_output_roundtrip`, `test_safety_output_prd_anchor`) reject any drift; literal-count tests for `next_node` (12) and `SafetyFlag.category` (7).
- Green: all models implemented as `StrictModel`/`VersionedModel` subclasses; `WriterOutput.word_count` auto-derived in a `@model_validator(mode='after')`.
- Refactor: shared `Score` and `Severity` types; no duplicated literal lists between models and `RoutingDecision`.
**Dependencies:** TASK-003
**Estimated Effort:** Medium — 3–4 dev-days
**Actual Effort:** ~3 dev-days
**Status:** Done — 551 tests pass, ruff/mypy --strict clean, all contract test IDs covered. Commits: `841374e` (Step 0), `6907bae` (Step 1), `87e66c1` (Step 2), `ff2e123` (Step 3).
**Validation Steps:** `pytest tests/unit/models/ -q`; verify CT-writer-003 & CT-safety-002 pass against PRD-shaped fixture JSONs in `tests/fixtures/prd_anchors/`.
**Risks / Notes:** `WriterOutput.wechat.censorship_safe` is **advisory only**; tests must explicitly assert that no production code path treats it as a publish gate (BR-01, ADR-0027). ErrorEnvelope scope expansion — only data model implemented, full exception hierarchy deferred.

**Task ID:** TASK-005
**Status:** Done (2026-05-09)
**Title:** `GraphState` TypedDict + reducers
**Description:** **TDD.** Implement `GraphState(TypedDict, total=False)` per PRD §Data Models with `add_messages` for `messages`, `operator.add` reducers for `critic_history` & `feedback_history`, overwrite semantics elsewhere, and the single-writer invariant for `iteration_count` and `routing_decision` (BR-02). Provide a helper `merge_state(prev, partial)` that mirrors LangGraph's reducer dispatch and is the unit-of-test.
**Source Documents:** PRD §Data Models — GraphState; HLD §6.1 (GraphState verbatim), §4.3 (allowed reads/writes); BR-02, BR-15.
**Acceptance Criteria:**
- Red: tests verify (a) message append, (b) critic_history append, (c) overwrite for `current_draft`, (d) `iteration_count` mutation only via Supervisor-tagged path raises `RuntimeError` otherwise, (e) ephemeral fields (`tool_cache`) are NOT in the checkpoint dict.
- Green: minimal implementation in `src/pred17ator/graph/state.py`.
- Refactor: typed alias `IterationCounters = dict[str, int]`; reducers exported as a `REDUCERS` mapping consumed by the graph builder.
**Dependencies:** TASK-003
**Estimated Effort:** Small — 2 dev-days
**Validation Steps:** `pytest tests/unit/graph/test_state.py -q`; mypy strict pass.
**Risks / Notes:** Single-writer enforcement must be runtime-checked, not only typed; an annotation-only guard is insufficient (BR-02).

**Task ID:** TASK-006
**Title:** Config loader & versioned YAML governance
**Description:** **TDD.** Implement `config/` loader (`pred17ator/config/loader.py`) that reads semver-named YAML files (`routing-v1.0.yaml`, `models.yaml`, `thresholds.yaml`, `safety-cn.yaml`) into typed `pydantic-settings` models, validates `CHANGELOG-config.md` is updated for any version bump (CI gate), and exposes a `get_config(name, version=None)` API with default = highest semver in dir.
**Source Documents:** PRD §Configuration Versioning; Standards §16, §18; BR-19; ADR-0016.
**Acceptance Criteria:**
- Red: tests cover (a) loading `routing-v1.0.yaml`, (b) rejecting non-semver filenames, (c) failing when `CHANGELOG-config.md` is missing an entry for a new version, (d) selecting highest version when none requested.
- Green: implementation passes all four; configs are immutable after load.
- Refactor: dataclass-style typed accessors per config domain.
**Dependencies:** TASK-001
**Estimated Effort:** Small — 2 dev-days
**Validation Steps:** `pytest tests/unit/config/ -q`; lint `config/*.yaml` via `yamllint`.
**Risks / Notes:** No hard-coded thresholds anywhere in code (BR-05).
**Status:** Done (2026-05-09)
**Completion Notes:** 780 tests pass (62 config tests), ruff/mypy --strict/yamllint clean. 5 config domains (default, routing, thresholds, models, safety-cn) loadable via `get_config()`. QA-reviewed (2 rounds). Package split into 5 files: exceptions.py (35 lines), models.py (288 lines, 20 Pydantic models), _semver.py (167 lines, extracted from loader.py during review), loader.py (299 lines), __init__.py (76 lines, 25 re-exports).

**Task ID:** TASK-007
**Title:** Prompt loader (YAML + Jinja2 + structured-output binding)
**Description:** **TDD.** Implement the `PromptTemplate.from_yaml()` loader required by PRD §Prompt Strategy, supporting the canonical schema in Doc #8 §4 (id, version, role, locale, output_format, allowed_tools, variables w/ sanitisation contract, jinja body), with a runtime cache and the variable-sanitisation pipeline (Doc #8 §11). Bind each prompt to its Pydantic output model via the registry in Doc #8 §7.
**Source Documents:** Doc #8 §3–§7, §11; PRD §Prompt Strategy; ADR-0016; BR-05, BR-14.
**Acceptance Criteria:**
- Red: tests assert (a) loading a sample `prompts/v1.0/scout/signal_extract.yaml`, (b) rejecting templates whose declared `output_format` doesn't match the bound Pydantic model, (c) sanitisation strips control chars / applies `pii_redact` markers, (d) `allowed_tools` whitelist enforced at render time.
- Green: minimal implementation in `pred17ator/llm/prompts.py` (per Doc #6 R-PRM-05).
- Refactor: separate cache layer; prompt id → file path resolver.
**Dependencies:** TASK-006, TASK-004
**Estimated Effort:** Medium — 3 dev-days
**Validation Steps:** `pytest tests/unit/llm/test_prompts.py -q` with at least 5 real YAML fixtures (P-01, P-03, P-05, P-09, P-30).
**Risks / Notes:** No string concatenation of prompts in production code (BR-05).
**Status:** Done (2026-05-10)

**Task ID:** TASK-008
**Status:** Done (2026-05-10)
**Title:** LLM Gateway — OpenRouter primary + LiteLLM fallback chain
**Description:** **TDD.** Implement `pred17ator/llm/gateway.py` exposing `complete(prompt, model_route, schema)`-style API on top of `litellm`, with the fallback chain Grok-4 → Claude Opus → Zhipu GLM → MiniMax → DeepSeek (BR-12, ADR-0009), per-call cost tagging for LiteLLM dashboard, structured-output enforcement against the bound Pydantic model, and tool-whitelist validation (P-31).
**Source Documents:** PRD §Tech Stack, §Error Handling; HLD §10; ADR-0009, ADR-0010; BR-12, BR-14; Doc #8 §6.
**Acceptance Criteria:**
- Red: tests with VCR cassettes (recorded once, never re-hit) verify (a) primary model success, (b) fallback on 429/5xx within retry budget, (c) cost tag emitted per call, (d) structured-output validation failure triggers 1 retry then propagates.
- Green: implementation in `pred17ator/llm/`.
- Refactor: pluggable retry policy; replace ad-hoc dicts with typed `LLMCallResult`.
**Dependencies:** TASK-006
**Estimated Effort:** Medium — 4 dev-days
**Validation Steps:** `pytest tests/unit/llm/ -q`; cost tags visible in trace export sample.
**Risks / Notes:** Live LLM calls forbidden in CI (Doc #9 §6 frozen replay).

**Task ID:** TASK-009
**Status:** Done
**Title:** Tool Registry skeleton (typed, mockable)
**Description:** **TDD.** Implement `tools/registry.py` per PRD §Agent Tool Registry: a singleton registry that stores `Tool[InModel, OutModel]` entries, enforces signature validation, exposes `list_tools(allowed_for=agent_name)` for the prompt whitelist, and rejects unknown tool names (BR-14, ADR-0014). Provide stub adapters for X search, Grok Imagine, Medium/WeChat/X publish, Content Safety moderation, CLIP similarity (real impls land in later tasks).
**Source Documents:** PRD §Agent Tool Registry, §Security; HLD §9, §17; BR-14; ADR-0014.
**Acceptance Criteria:**
- Red: tests assert (a) calling unregistered tool raises `ToolNotAllowedError`, (b) input/output types validated against Pydantic models, (c) `allowed_for` whitelist filters correctly, (d) re-registering same id raises.
- Green: minimal registry + 6 stub adapters with `NotImplementedError` bodies.
- Refactor: separate `ToolSpec` dataclass.
**Dependencies:** TASK-004
**Estimated Effort:** Small — 2 dev-days
**Validation Steps:** `pytest tests/unit/tools/test_registry.py -q`.
**Risks / Notes:** Stubs must raise, not return placeholders, to prevent silent passes.

**Task ID:** TASK-010
**Status:** Done
**Title:** Logging, tracing & Langfuse exporter with PII redaction
**Description:** **TDD.** Implement `observability/` per HLD §14 and Doc #11/§13: structured JSON logging (`structlog`), Langfuse exporter with **10 % production sampling** (100 % on errors and Safety blocks), and a redaction middleware that scrubs PII before any export (BR-06, BR-18). Cost-attribution tags (LiteLLM call id, agent name, thread id) propagate into every span.
**Source Documents:** PRD §Observability, §NFRs; HLD §14; Doc #11 §14 (Monitoring & Observability Stack); Doc #13 §3 (Quality KPI Tree), §11 (Observability Architecture); ADR-0019; BR-06, BR-18.
**Acceptance Criteria:**
- Red: tests assert (a) emails / phone numbers / API keys are redacted before export, (b) sampler returns 100 % when level=ERROR or `safety.blocked=True`, (c) cost tags present on every span.
- Green: minimal exporter + redactor.
- Refactor: pluggable redaction rule set.
**Dependencies:** TASK-001
**Estimated Effort:** Medium — 3 dev-days
**Validation Steps:** `pytest tests/unit/observability/ -q`; manual smoke against a local Langfuse instance.
**Risks / Notes:** Redaction must be applied **before** Langfuse SDK enqueue, not after.

**Task ID:** TASK-011
**Status:** Done
**Title:** Memory layer — Chroma backend, chunking, schema versioning
**Description:** **TDD.** Implement `memory/` per PRD §Memory Layer: Chroma local store with `sentence-transformers/all-MiniLM-L6-v2` (384-dim) embeddings, `RecursiveCharacterTextSplitter` (max 512 tokens/chunk), versioned collection names `pred17ator_v{N}`, automated migration on startup, and the schema fields `draft_text`, `visual_references`, `performance_metrics`, `user_feedback_history`, `style_keywords`.
**Source Documents:** PRD §Memory Layer; HLD §8; ADR-0003; F-11.
**Acceptance Criteria:**
- Red: tests cover (a) chunking of a known doc yields expected counts, (b) round-trip insert/query returns correct top-k, (c) collection migration script renames old → new without data loss.
- Green: implementation passes; Chroma started in-process via test fixture.
- Refactor: `MemoryStore` Protocol abstracting Chroma so Pinecone path is a swap-in.
**Dependencies:** TASK-001
**Estimated Effort:** Medium — 4 dev-days
**Validation Steps:** `pytest tests/unit/memory/ -q`; integration test with on-disk Chroma.
**Risks / Notes:** Embedding model download must be cached in CI to avoid network flakes.

**Task ID:** TASK-012
**Title:** PII redactor + memory backup/restore
**Status:** Done
**Description:** **TDD.** Implement `memory/pii.py` (regex + LLM-moderation prompt P-28 from Doc #8) that redacts before storage, plus `memory/backup.py` (daily tar.gz snapshot, weekly JSON export, one-command restore per PRD §Memory Layer).
**Source Documents:** PRD §Memory Layer, §Security; Doc #11 §10 (Backup Strategy), §11 (Restore & DR), §20 (Memory Layer Operations); Doc #8 P-28, P-29; BR-06, BR-20.
**Acceptance Criteria:**
- Red: tests cover (a) redactor strips real PII patterns from a fixture corpus (precision ≥ 0.95 on a 50-row test set), (b) snapshot → restore round-trip preserves vector counts and metadata exactly, (c) JSON export schema validates against `memory_export.schema.json`.
- Green: implementations of both modules.
- Refactor: rule packs externalised to `config/pii-rules-v1.0.yaml`.
**Dependencies:** TASK-011, TASK-007
**Estimated Effort:** Medium — 3 dev-days
**Validation Steps:** Run backup, delete collection, run restore, assert equivalence.
**Risks / Notes:** Backup tarballs must NOT contain unredacted feedback rows (defence-in-depth check in test).

#### Phase 1 — Core Text Pipeline (MVP)

**Task ID:** TASK-013
**Title:** Supervisor — deterministic YAML rule engine + LLM fallback
**Status:** Done (2026-05-12)
**Description:** **TDD.** Implement `agents/supervisor.py`: a deterministic rule engine that consumes `GraphState` and emits `RoutingDecision` from `config/routing-v1.0.yaml`; the LLM fallback path (P-04) is invoked only when rules return `ambiguous`. The Supervisor is the **sole writer** of `routing_decision` and `iteration_count` (BR-02). Decision latency must be ≤ 200 ms p95 on the rule path (PRD §NFRs; HLD §3 NFR table).
**Source Documents:** PRD §Supervisor Design; HLD §7; Doc #3 §6; Doc #8 P-03/P-04; ADR-0002; F-12; BR-01, BR-02.
**Acceptance Criteria:**
- Red: tests cover (a) every rule branch from `routing-v1.0.yaml` (one parametrised test per branch), (b) ambiguity triggers exactly one P-04 LLM call (mocked at gateway boundary, real prompt rendered), (c) `RoutingDecision.next_node` always one of the 12 PRD literals (CT-routing-001 literal-count), (d) `re_invoke_nodes` whitelist enforced (CT-routing-002), (e) `iteration_count` mutation only via `Supervisor.update_iteration()`, (f) cycle-exhaustion routing (AT-094: when `iteration_count["editor_critic"] == 3`, next_node == "human"), (g) p95 latency benchmark < 200 ms over 1 000 calls.
- Green: rule engine + fallback wired through `LLMGateway`.
- Refactor: rule DSL extracted; pluggable predicate registry.
**Dependencies:** TASK-004, TASK-005, TASK-006, TASK-008
**Estimated Effort:** Large — 5–7 dev-days
**Validation Steps:** `pytest tests/unit/agents/test_supervisor.py -q`; perf benchmark via `pytest-benchmark`.
**Risks / Notes:** Hub-and-spoke purity (HLD §5.2) — every transition flows through the Supervisor.

**Task ID:** TASK-014 · **Status:** Done (2026-05-12)
**Title:** Cycle-Bounds guard (`editor_critic≤3`, `researcher≤2`, `human_editor≤5`, `safety≤2`)
**Description:** **TDD.** Implement `graph/cycle_bounds.py` consumed by the Supervisor that enforces PRD §Cycle Bounds and the exhaustion behaviours (escalate to Human, mark `publish-blocked`, force `recommended_action="block"`).
**Source Documents:** PRD §Cycle Bounds; ADR-0007; F-04, F-09, F-12; BR-04.
**Acceptance Criteria:**
- Red: tests parametrised over each cycle: 4th editor_critic loop is rejected and routes to Human; 3rd researcher re-invoke yields `publish-blocked`; ΔCritic < 5 % per pass triggers escalation; Safety re-run > 2 forces block.
- Green: implementation makes all parametrised cases green.
- Refactor: typed `CycleBudget` dataclass per cycle.
**Dependencies:** TASK-013
**Estimated Effort:** Small — 2 dev-days
**Validation Steps:** `pytest tests/unit/graph/test_cycle_bounds.py -q`.
**Risks / Notes:** ΔCritic computation must use `critic_history[-1].score - critic_history[-2].score` only — no smoothing.

**Task ID:** TASK-015
**Title:** Pre-Supervisor Prompt-Injection Guard
**Description:** **TDD.** Implement the pre-Supervisor guard required by PRD §Security: regex blocklist (L1) + Llama-Guard-style prompt P-30 (L2) producing `InjectionVerdict`; emit `event:injection_blocked` and pass only sanitised text to the Supervisor. Tool-call validation P-31 plugs into the LLM gateway. P-32 (output self-audit) provides the post-agent defence layer.
**Source Documents:** PRD §Security & Prompt-Injection Defense; HLD §9, §17; Doc #8 §9, P-30/P-31/P-32; Doc #12 §5; ADR-0014; F-16; BR-14.
**Acceptance Criteria:**
- Red: tests cover (a) 20 known injection payloads from Doc #12 §5 are blocked or redacted, (b) clean inputs pass through unchanged, (c) tool-call attempts in scout output are stripped before downstream agents (EC-01a / EC-05a), (d) garak red-team smoke produces ≥ 0.95 block rate, ≥ 0.98 recall (Doc #9 §2.2 KPI), (e) AT-085 — Unicode-Tag U+E0000–U+E007F stripped from Scout output before downstream agents.
- Green: implementation in `pred17ator/security/injection_guard.py`.
- Refactor: defence layers as composable pipeline.
**Dependencies:** TASK-007, TASK-008
**Estimated Effort:** Medium — 4 dev-days
**Validation Steps:** `pytest tests/security/test_injection_guard.py -q`; replay garak corpus.
**Risks / Notes:** Guard must run **before** any Supervisor LLM call (HLD §9).
**Status:** Done

**Task ID:** TASK-016
**Title:** Trend & Mood Scout agent
**Description:** **TDD.** Implement `agents/scout.py` consuming X v2 API, WeChat hot-search APIs, web/RSS adapters; produce `TrendSignals`/`ScoutOutput` with sentiment aggregation; output sanitised through guard before downstream use (F-16, F-07).
**Source Documents:** PRD §Trend/Mood Scanning; Doc #4 F-07; Doc #8 P-01/P-02; F-07.
**Acceptance Criteria:**
- Red: tests with VCR-recorded API responses verify (a) at least 3 trend signals returned for a known seed, (b) sentiment aggregation correct vs golden labels (Spearman ρ ≥ 0.6 on 30-row fixture), (c) outputs sanitised; (d) AT-001 segment satisfied.
- Green: implementation; tools registered.
- Refactor: per-source adapter Protocol; ranking strategy pluggable.
**Dependencies:** TASK-009, TASK-013, TASK-015
**Estimated Effort:** Medium — 4 dev-days
**Validation Steps:** Run AT-001 fixture; assert ScoutOutput schema; rate-limit handling test.
**Risks / Notes:** Public-only data; no user-private content (BR-20, PRD §Trend table).
**Status:** Done (2026-05-13)
**Actual Effort:** ~4 dev-days
**Completion Notes:** 46 new tests pass (24 Scout + 22 XSearchTool). scout.py=277 lines, x_search.py=255 lines. QA: 3 rounds (2 HIGH + 6 MEDIUM resolved). AC-2 (Spearman ρ ≥ 0.6) deferred to TASK-029. All gates green: ruff, mypy --strict, pytest. Async __call__ for LangGraph compatibility. PromptLoader required (no hard-coded fallbacks). BR-14 allowlist enforced.

**Task ID:** TASK-017
**Title:** Topic Selector agent
**Description:** **TDD.** Implement `agents/topic_selector.py` (P-05) consuming `ScoutOutput`, emitting 3 ranked `TopicProposal`s with virality + mood scores and trend-source citations (US-01).
**Source Documents:** PRD US-01; Doc #4 F-01 §5 (AC-01.1..01.5); Doc #9 AT-001..AT-010; Doc #8 P-05.
**Status:** Done (2026-05-13)
**Acceptance Criteria:**
- Red: AT-001 — 3 proposals returned within 60 s on golden fixture; each with citation list, virality score, mood score; ranking deterministic for fixed seed.
- Green: implementation passes AT-001 + AC-01.1..AC-01.4.
- Refactor: ranking weights externalised to `config/thresholds.yaml`.
**Dependencies:** TASK-016
**Estimated Effort:** Small — 2 dev-days
**Actual Effort:** ~2 dev-days
**Validation Steps:** `pytest tests/unit/agents/test_topic_selector.py tests/unit/agents/test_topic_selector_ranking.py -q`.
**Completion Notes:** 27 tests pass. topic_selector.py=306 lines. Config-driven ranking via TopicSelectorThresholdsConfig. Doc #4 FR-01.4 updated with mood normalization + novelty deferral drift. All gates green: ruff, black, mypy --strict, lint-imports, pytest (1412 passed, 0 failed).
**Risks / Notes:** Citations must be real URLs from Scout payload — no hallucinated sources.

**Task ID:** TASK-017.5
**Title:** Async LLMGateway + models.yaml config wiring
**Status:** Done
**Description:** **TDD.** Migrate `LLMGateway.complete()` from sync to async (`litellm.acompletion`). Wire per-agent `temperature`, `max_tokens`, `model`, `timeout` from `config/models.yaml` into all agents instead of hardcoding. Update `FallbackChain`, Supervisor, Scout, TopicSelector, and LLMModerationPass to async. Ensures TASK-018+ build on correct async pattern.
**Source Documents:** Doc #6 §5/§9/§17 R-TOOL-07; Doc #7 §20; Doc #8 §15 (config/models.yaml); PRD Tech Stack (LiteLLM); ADR-0009.
**Acceptance Criteria:**
- Red: tests assert (a) gateway.complete is awaitable, (b) agents read temperature from models.yaml not hardcoded values, (c) fallback chain works with async callables, (d) all existing tests still pass after migration.
- Green: implementation passes all four.
- Refactor: remove hardcoded temperature/max_tokens/model_id and TODO markers from all agents.
**Pre-Implementation Fixes:** C1 (Doc #8 file ref), C2 (supervisor model), C3 (topic_selector model), minimax ID fix.
**Dependencies:** TASK-008, TASK-016, TASK-017
**Estimated Effort:** Medium — 2–3 dev-days
**Validation Steps:** `uv run pytest tests/ -q` (full regression), `uv run ruff check .`, `uv run mypy --strict src/`, `uv run lint-imports`.
**Risks / Notes:** Supervisor `__call__` changes from sync to async — LangGraph supports both but callers must be verified. Pre-implementation fixes C1–C3 must complete before async migration begins.
**Completion Notes:** 1425 tests pass (1414 existing + 11 new). Gateway migrated to `litellm.acompletion`. FallbackChain.execute() made async. Scout and TopicSelector `_call_llm` made async with ModelsConfig wiring via `models_config` parameter. Supervisor `__call__` and `_llm_fallback` made async. `_DEFAULT_MODEL` constant removed from topic_selector.py. LLMModerationPass.redact() made async; MemoryPIIRedactor.redact() bridges via asyncio.run(). All gates green: ruff, mypy --strict, pytest.

**Task ID:** TASK-017.8
**Status:** Done
**Title:** Post-TASK-017.5 cross-task audit fixes
**Description:** Fix documentation drift (model_routing.yaml references in Doc #10, Doc #12), align hardcoded config values with models.yaml (Scout, Supervisor LLM fallback, LLM moderation), add memory_pii agent to models.yaml with x-ai/grok-4.3, rewrite Doc #8 §15 to agent-centric structure, add PII async context skip tests, fix stale test mocks.
**Source Documents:** Doc #8 §15; Doc #10 ADR-0009; Doc #12 §10/§13; config/models.yaml; prompts/v1.0/
**Acceptance Criteria:**
- All 3 stale `model_routing.yaml` references corrected to `models.yaml`
- Scout `_DEFAULT_AGENT_CONFIG` matches models.yaml (temperature=0.5, max_tokens=4096)
- Supervisor LLM fallback matches models.yaml (temperature=0.0, max_tokens=2048)
- `memory_pii` agent entry added to models.yaml with model `x-ai/grok-4.3`
- `_llm_moderation.py` reads from ModelsConfig when available
- Doc #8 §15 rewritten to agent-centric structure
- PII async context skip tests pass (2-3 new tests)
- All 1425+ tests pass, ruff/mypy clean
**Dependencies:** TASK-017.5
**Estimated Effort:** Small — 0.5–1 dev-day
**Validation Steps:** `uv run pytest tests/ -q`, `uv run ruff check .`, `uv run mypy --strict src/`
**Risks / Notes:** No architectural changes. All fixes are config values, doc text, and tests. `x-ai/grok-4.3` confirmed on OpenRouter.

**Task ID:** TASK-018
**Title:** Researcher agent + RAG over Memory
**Description:** **TDD.** Implement `agents/researcher.py` (P-06, P-07) producing `ResearchBrief` with 100 %-cited claims; supports re-invocation up to 2× for fact fixes (BR-04). Pulls from Chroma memory + web search tool.
**Source Documents:** PRD §Cycle Bounds (Researcher), §Memory Layer; Doc #4 F-02; Doc #8 P-06/P-07; BR-04, BR-17.
**Acceptance Criteria:**
- Red: tests assert (a) every fact in brief carries a source URL, (b) re-invoke patches only flagged claims (delta-prompt P-07), (c) 3rd re-invoke is refused (BR-04), (d) RAG retrieval returns top-k from style/feedback memory.
- Green: implementation passes all four.
- Refactor: extract `CitationLedger`.
**Dependencies:** TASK-011, TASK-008, TASK-007
**Estimated Effort:** Medium — 4 dev-days
**Validation Steps:** `pytest tests/unit/agents/test_researcher.py -q`.
**Risks / Notes:** `factual_accuracy < 100% cited` blocks publish (BR-17).
**Status:** Done (2026-05-15)

**Task ID:** TASK-019
**Title:** Writer + per-platform adaptations (Medium/WeChat/X)
**Description:** **TDD.** Implement `agents/writer.py` (P-09 medium, P-10 wechat, P-11 x) producing `WriterOutput` with `draft_markdown`, three adaptations, `confidence_score`, and `sources`. WeChat advisory `censorship_safe` set per Writer self-assessment but is **never** the publish gate (ADR-0027).
**Source Documents:** PRD §Data Models; Doc #4 F-02 §6 (AC-02.1..AC-02.5); Doc #9 AT-011..AT-025; Doc #8 P-09, P-10, P-11, P-12 (partial regen); ADR-0027; BR-03, BR-17.
**Acceptance Criteria:**
- Red: tests assert (a) all three adaptations emitted, (b) `word_count` auto-derived correctly, (c) AC-02.3 — partial-section regeneration only changes section 2, (d) explicit assertion that publish gate is `SafetyOutput.wechat_policy_safe`, not Writer's hint.
- Green: implementation passes.
- Refactor: per-platform adapter Strategy.
**Dependencies:** TASK-018
**Estimated Effort:** Large — 5 dev-days
**Validation Steps:** AT-021 (partial-regen, Doc #9 §19.2) green; CT-writer-001..003 green.
**Risks / Notes:** Confidence score must reflect Critic feedback when running in editor cycle.
**Status:** Done (2026-05-16)

**Task ID:** TASK-020
**Title:** Editor / Refiner agent
**Description:** **TDD.** Implement `agents/editor.py` (P-08 refine, P-08b apply_feedback) consuming latest `WriterOutput` + `CriticOutput` ∪ `UserFeedback`, emitting revised `WriterOutput`; supports section-targeted edits for US-02 via P-08b (P-12 partial-regen deferred to TASK-022 per D1 resolution).
**Source Documents:** Doc #4 F-04, F-05; Doc #8 P-08, P-08b; Doc #9 AT-039..AT-052 (Refine), AT-053..AT-064 (Demands & Feedback); PRD US-02.
**Acceptance Criteria:**
- Red: tests verify (a) only flagged sections are rewritten, (b) untouched sections byte-equal between drafts, (c) feedback containing tool-call attempts stripped by guard (EC-05a).
- Green: implementation passes.
- Refactor: diff-aware prompt rendering.
**Dependencies:** TASK-019
**Estimated Effort:** Medium — 3 dev-days
**Validation Steps:** Unit tests (36 tests, all pass); injection EC-05a green; section-diff and citation-preservation post-processors verified. AT-039 (Editor↔Critic loop integration test) deferred to TASK-022.
**Risks / Notes:** Editor must not drop citations introduced by Researcher. P-12 partial-regen excluded from scope (deferred to TASK-022 per D1 resolution).

**Task ID:** TASK-021
**Title:** Quality Critic — rubric scoring
**Status:** Done (2026-05-17)
**Description:** **TDD.** Implement `agents/critic.py` (P-14, P-15) with the **frozen rubric weights 25/20/20/15/10/5/5** (ADR-0017) producing `CriticOutput` with per-dimension scores, weighted total, and pass/fail vs targets.
**Source Documents:** PRD §Quality Critic Rubric; Doc #4 F-06; Doc #8 P-14/P-15; Doc #9 AT-065..AT-078, AT-070 (Spearman ρ ≥ 0.7); ADR-0017.
**Acceptance Criteria:**
- Red: tests assert (a) weighted total == sum(weight·dim_score), (b) Engagement target ≥ 85 enforced as a flag, (c) Visual Synergy uses CLIP independent VLM (not generator), (d) frozen weights — any drift fails CT.
- Green: implementation passes.
- Refactor: rubric loaded from `config/critic-rubric-v1.0.yaml`.
**Dependencies:** TASK-019, TASK-008
**Estimated Effort:** Medium — 3 dev-days
**Validation Steps:** `pytest tests/unit/agents/test_critic.py -q`. 1583 total tests pass; QA formal PASS (2 rounds).
**Risks / Notes:** Generator self-eval forbidden for Visual Synergy. Anti-self-eval hard-block with model fallback per FR-06.6. P-14 + P-15 separate prompts; delta_summary field added to CriticOutput.

**Task ID:** TASK-022
**Title:** Editor ↔ Critic bounded cycle
**Description:** **TDD.** Wire the Editor↔Critic cycle through the Supervisor with cycle-bounds guard: `iteration_count["editor_critic"] ≤ 3` AND ΔCritic ≥ 5 % per pass, escalate to Human on exhaustion with last-best draft + critique trail (PRD §Cycle Bounds).
**Source Documents:** PRD §Cycle Bounds; Doc #4 F-04 EC-04a..c; ADR-0007; BR-04.
**Acceptance Criteria:**
- Red: tests parametrise (a) happy path 1-pass success, (b) 3 passes with improving deltas → publish, (c) 3 passes flat delta → escalate to Human with `last_best_draft`, (d) injected user feedback mid-loop pauses cycle.
- Green: implementation passes.
- Refactor: cycle policy externalised.
**Dependencies:** TASK-014, TASK-020, TASK-021
**Estimated Effort:** Medium — 3 dev-days
**Validation Steps:** AT-039 (Editor↔Critic loop bounds) + AT-040..AT-052 (Refine cycle suite, Doc #9 §19.1) green; AT-094 (cycle exhaustion → human) green.
**Risks / Notes:** Avoid livelock — guard logs every pass with reason.

**Status:** Done (2026-05-17)

**Task ID:** TASK-023
**Title:** Human Checkpoint + push notifications (Telegram/Discord/Slack/email)
**Description:** **TDD.** Implement LangGraph `interrupt()`-backed Human Checkpoint with notifications < 30 s SLA, 30/60/120-min escalation ladder, auto-pause on final escalation, and **no auto-publish**. WeChat drafts always require explicit approval irrespective of timeout (BR-01, BR-13, ADR-0011).
**Source Documents:** PRD US-04, §Human Checkpoint; HLD §11; Doc #4 F-08; ADR-0011; BR-01, BR-13.
**Acceptance Criteria:**
- Red: tests assert (a) notification dispatched < 30 s after interrupt, (b) escalation ladder fires at 30/60/120 min using a virtual clock, (c) timeout never auto-publishes (BR-01), (d) WeChat path always blocks even after escalations.
- Green: implementation with pluggable notifier adapters.
- Refactor: notifier Protocol; channel registry.
**Dependencies:** TASK-022, SPIKE-S02
**Estimated Effort:** Medium — 4 dev-days
**Validation Steps:** AT-053..AT-064 (Demands & Feedback / Human path, Doc #9 §19.1) green; AT-104 (timeout never auto-publishes, Doc #9 §19.2) green; virtual-clock SLA test.
**Risks / Notes:** Notifier credentials via Docker secrets only.

**Status:** Done (2026-05-18)

**Task ID:** TASK-024
**Title:** Publisher (Phase 1, single platform)
**Description:** **TDD.** Implement `agents/publisher.py` + adapter for one platform with rollback on failure, retry once, then save to local Drafts folder with full error report. **Phase-1 platform constraint (clarified):** because Phase 1 has no Content Safety Agent (per PRD §Implementation Phases), Phase-1 single-platform deployments MUST select Medium. WeChat single-platform is deferred to Phase 2 once `SafetyOutput.wechat_policy_safe` is available (TASK-033 + TASK-034 + ADR-0027). The adapter Protocol is shared with Phase-2 Multi-platform.

**Prompts used:** P-24 (Medium format); P-25/P-26 added in Phase 2.
**Source Documents:** PRD §Error Handling, §Implementation Phases; Doc #4 F-10; Doc #8 P-24; Doc #9 AT-104..AT-106 (no-auto-publish); ADR-0011, ADR-0013, ADR-0027; BR-01, BR-11, BR-16.
**Acceptance Criteria:**
- Red: tests assert (a) publish succeeds and emits `PublishReceipt`, (b) failure rolls back and writes Drafts file with error trace, (c) replay of same checkpoint never duplicates posts (idempotency key from BR-11; AT-105 replay safety), (d) AT-104 — Human-checkpoint timeout never auto-publishes, (e) Phase-1 Medium adapter requires explicit `Approval.approved == True` (BR-01).
- Green: implementation passes.
- Refactor: adapter Protocol shared with Phase-2 Multi-platform.
**Dependencies:** TASK-023
**Estimated Effort:** Medium — 4 dev-days
**Validation Steps:** AT-104..AT-106 (no-auto-publish, Doc #9 §19.1) green; replay-idempotency test green.
**Risks / Notes:** No live publishing in CI; cassettes only.

**Task ID:** TASK-025
**Title:** Cost tracker + budget cap enforcement
**Status:** Done (2026-05-18)
**Description:** **TDD.** Implement `observability/cost.py` aggregating LiteLLM tags into a per-thread `CampaignBudget`; emit dashboard event at 80 % threshold; **hard-stop** the run when 100 % of `$20` cap is reached (ADR-0012, BR-07).
**Source Documents:** PRD §NFRs, §Cost Model; Doc #11 §16 (Cost Control & Budget Enforcement); Doc #9 AT-101..AT-103 (Cost cap); Doc #13 §9 (Cost & Budget Telemetry); ADR-0012; BR-07.
**Acceptance Criteria:**
- Red: tests cover (a) tag aggregation per thread, (b) 80 % warning event emitted exactly once, (c) hard-stop raises `BudgetExceededError` and pauses graph (no Publisher call).
- Green: implementation passes.
- Refactor: budget config externalised.
**Dependencies:** TASK-010, TASK-008
**Estimated Effort:** Small — 2 dev-days
**Validation Steps:** AT-101 (`BudgetExceededError` at $20 cap, Doc #9 §19.2) green; AT-102/AT-103 (cap suite) green; synthetic-cost integration test with frozen LLM.
**Risks / Notes:** Stop must be deterministic — no race with concurrent tool calls.

**Task ID:** TASK-026
**Title:** Streamlit MVP UI (chat + dashboard)
**Description:** **TDD.** Implement `src/pred17ator/app.py` (Streamlit) per Doc #5: chat panel, draft preview, Critic score panel, Human-checkpoint approve/feedback controls, cost dashboard, agent-icon set for all 11 agents (Doc #5 §4.3).
**Source Documents:** Doc #5 §3–§7; PRD §Tech Stack; ADR-0015.
**Acceptance Criteria:**
- Red: Playwright tests cover (a) sending demand renders 3 topic proposals, (b) approve button progresses graph, (c) feedback box round-trips into `UserFeedback`, (d) all 11 agent icons present (missing-asset CI gate).
- Green: implementation passes.
- Refactor: components extracted under `ui/components/`.
**Dependencies:** TASK-024, TASK-025
**Estimated Effort:** Large — 5 dev-days
**Validation Steps:** `pytest tests/ui/ -q --headed=false`.
**Risks / Notes:** UI is read-only on graph state; never mutates `iteration_count`.
**Status:** Done (2026-06-15) — QA PASSED. 1921 tests (155 UI unit + 16 layout + 6 Playwright E2E). D1 drift resolved (src/pred17ator/ui/ for Python, frontend/ for static assets). All quality gates green. QA Round 2 fixes applied (2026-06-15): time.sleep exemption documented (Doc #9 §6.4), test_pages.py split into 7 per-page modules (≤500 lines each), test_organisms.py trimmed (531→499), shared mutable state fixed (deepcopy isolation). Pending QA Round 2 re-review. **Bug fix (2026-06-15):** app crashed on load with `KeyError: 'url_pathname'` because `st.page_link(<file path>)` only works for auto-discovered `pages/`; migrated to `st.Page` + `st.navigation().run()`, corrected page paths (relative to main-script parent, not CWD), and added `tests/ui/test_app_smoke.py` (Playwright-driven, catches script-run exceptions the mock-based unit tests and HTTP-only checks miss). Full suite now **1924 passed**. See implementation_summary.md TASK-026 §14.

**Task ID:** TASK-027
**Title:** Graph builder + Sqlite checkpointer
**Description:** **TDD.** Wire all Phase 1 nodes into a `StateGraph` (`graph/builder.py`) with hub-and-spoke topology (HLD §5.2), conditional routing through Supervisor, `interrupt()` at Human Checkpoint, and SqliteSaver persistence (ADR-0008).
**Source Documents:** HLD §5; PRD §High-Level Architecture; ADR-0001/0029, ADR-0008.
**Acceptance Criteria:**
- Red: graph contract tests (a) every edge in HLD §5.2 present, (b) only Supervisor has outgoing edges to specialised agents, (c) checkpoint round-trip survives a kill-mid-run + resume, (d) ephemeral state NOT persisted.
- Green: implementation passes.
- Refactor: edge declaration table externalised.
**Dependencies:** TASK-013..TASK-024
**Estimated Effort:** Medium — 3 dev-days
**Actual Effort:** ~1 session (2026-06-17)
**Status:** Done — 1986 tests pass (was 1924; +62 new, 0 regressions); ruff/black/mypy --strict clean on all TASK-027 files; `lint-imports` KEPT; coverage 92% on graph source files. All 4 ACs + CT-graphstate-001/002/003 verified; 3 drifts resolved (DRIFT-1/2/3). Expanded scope (user-approved post-QA): E-1 `_last_notified_draft_hash` write-back, E-2 HMAC resume verification (AC-08.5), E-3 `settings.py` wire-in. Full details in `implementation_summary.md` §TASK-027. Commits: *(pending user instruction)*.
**Validation Steps:** Resume-from-crash integration test green.
**Risks / Notes:** LangGraph 1.1 API only (ADR-0029).

**Task ID:** TASK-028
**Title:** Phase-1 E2E smoke (Phase-1 AT subset of Doc #9 §19.1)
**Description:** **TDD.** Run the full Phase-1 happy path with frozen-LLM replay: demand → Scout → Topic → Researcher → Writer → Editor↔Critic → Human → Publisher (Medium only). The Phase-1 AT subset (per Doc #9 §19.1 mapping) covers: AT-001..AT-010 (Topic, Req 1), AT-011..AT-025 (Writing, Req 2), AT-039..AT-052 (Refine, Req 4), AT-053..AT-064 (Demands & Feedback, Req 5), AT-065..AT-078 (Critic insights, Req 6, text-only subset), AT-079..AT-088 (Trend/Mood, Req 7), AT-089..AT-093 (US E2E one each), AT-094..AT-100 (Cycle Bounds), AT-101..AT-103 (Cost cap), AT-104..AT-106 (No-auto-publish). Phase-1-applicable visual ATs (AT-026..AT-038) and Safety ATs (AT-107..AT-110) are deferred to Phase 2.
**Source Documents:** Doc #9 §12 (Layer 6 E2E), §19 (AT Catalogue), §20 (Regression Gates); PRD §Implementation Phases (Phase 1).
**Acceptance Criteria:**
- Red: every Phase-1-applicable AT (per the subset above) has at least one assertion that fails on a missing requirement; `tests/acceptance/at_catalogue.yaml` Phase-1 marker covers exactly this subset.
- Green: pipeline produces a fully-cited published draft on the golden fixture in ≤ 12 min p50 wall-clock with frozen LLM (no-video budget K-L1b).
- Refactor: shared pytest fixtures under `tests/e2e/conftest.py`.
**Dependencies:** TASK-027, TASK-026
**Estimated Effort:** Large — 5 dev-days
**Actual Effort:** ~1 session (2026-06-18)
**Status:** Done — 1993 tests pass (+7 E2E, 0 regressions); ruff/black/mypy clean; lint-imports KEPT. DRIFT-1 (routing-rule ordering bug) resolved: 5 condition fixes + 3 new rules in routing-v1.0.yaml + supervisor.py context-var fixes. All 4 ACs verified. Full details in `implementation_summary.md` §TASK-028. Commits: *(pending user instruction)*.
**Validation Steps:** Nightly E2E run; latency report archived.
**Risks / Notes:** No live LLM, no live publishing.

**Task ID:** TASK-029
**Title:** Critic calibration harness (Spearman ρ ≥ 0.7)
**Description:** **TDD.** Build `eval/critic_calibration/` script that runs the 50-row golden dataset through the Critic, computes Spearman ρ vs human ratings, and **blocks rollout** when ρ < 0.7 (regression gate).
**Source Documents:** PRD §Evaluation Strategy; Doc #13 §6 (Critic Calibration); Doc #9 AT-070 (Spearman §19.2 canonical entry); ADR-0017; BR-09; F-06.
**Acceptance Criteria:**
- Red: tests cover (a) ρ computed correctly on synthetic monotonic data, (b) gate fails CI when ρ < 0.7 on a synthetic-bad model (AT-070), (c) report artefact stored under `reports/critic_calibration_<date>.json`.
- Green: implementation passes.
- Refactor: calibration data versioned with semver.
**Dependencies:** TASK-021
**Estimated Effort:** Medium — 3 dev-days
**Actual Effort:** ~1 session (2026-06-18)
**Status:** Done — 2009 tests pass (+16 calibration, 0 regressions); ruff/black/mypy clean; lint-imports KEPT. DRIFT-1 (dimension-naming mismatch Doc #13 vs PRD) resolved per directive #1 (PRD = ground truth). All 3 ACs verified (rho computation + gate + report artifact). Synthetic 50-item golden dataset seeded. Full details in `implementation_summary.md` §TASK-029. Commits: *(pending — pre-authorized).*
**Validation Steps:** Calibration job in CI nightly; threshold gate enforced.
**Risks / Notes:** Golden dataset must not leak into Critic prompt context.

#### Phase 2 — Visuals + Multi-Platform + Safety

**Task ID:** TASK-030
**Title:** Visual Artist agent + Grok Imagine reference-image binding
**Description:** **TDD.** Implement `agents/visual_artist.py` (P-13/P-13b) using Grok Imagine reference-image API to enforce style consistency from Memory-stored references; emits `VisualOutput` with image URIs and embeddings.
**Source Documents:** PRD US-03, §Core Mechanisms; Doc #4 F-03 §7; Doc #9 AT-026..AT-038 (Visuals, Req 3); Doc #8 P-13, P-13b, P-29 (style keywords); ADR-0004.
**Acceptance Criteria:**
- Red: tests with cassettes verify (a) reference images are passed to Grok Imagine, (b) `VisualOutput.embeddings` populated, (c) face-of-real-person guard refuses generation (EC-03a), (d) replay returns identical outputs.
- Green: adapter + agent pass tests.
- Refactor: provider Protocol shared with MiniMax fallback.
**Dependencies:** TASK-009, TASK-011, SPIKE-S01
**Estimated Effort:** Large — 5 dev-days
**Validation Steps:** AT-026..AT-035 (Visuals subset, Doc #9 §19.1) green.
**Risks / Notes:** No live calls in CI.

**Task ID:** TASK-031
**Title:** CLIP style-consistency gate (≥ 0.85)
**Description:** **TDD.** Implement `tools/clip_similarity.py` and the gate that blocks downstream when CLIP cosine < 0.85 vs reference set, with independent VLM secondary scorer (no generator self-eval).
**Source Documents:** PRD §Evaluation Strategy, US-03; Doc #13 §8 (CLIP Style-Consistency Calibration); Doc #9 AT-026..AT-038; ADR-0004; BR-08; F-03.
**Acceptance Criteria:**
- Red: tests on calibrated good/bad pairs ensure threshold 0.85 separates classes; circular self-eval rejected by design test.
- Green: gate integrated downstream of Visual Artist.
- Refactor: threshold loaded from `config/thresholds-v1.0.yaml`.
**Dependencies:** TASK-030
**Estimated Effort:** Medium — 3 dev-days
**Validation Steps:** `eval/style_calibration/run.py`; AT-036..AT-038 (CLIP gate subset) green.
**Risks / Notes:** CLIP weights downloaded once and cached.

**Task ID:** TASK-032
**Title:** MiniMax visual fallback + queueing
**Description:** **TDD.** Implement MiniMax adapter as fallback when Grok Imagine unavailable; system queues and retries every 60 s per PRD §Error Handling.
**Source Documents:** PRD §Error Handling; ADR-0009; F-17.
**Acceptance Criteria:**
- Red: simulated 503 from Grok triggers MiniMax path; retry every 60 s up to budget; cost tags reflect provider.
- Green: implementation passes.
- Refactor: shared retry policy with TASK-038.
**Dependencies:** TASK-031, TASK-038
**Estimated Effort:** Medium — 3 dev-days
**Validation Steps:** Chaos test forces Grok 503; assert MiniMax used.
**Risks / Notes:** Cached reference images used to maintain style.

**Task ID:** TASK-033
**Title:** Content Safety Agent
**Description:** **TDD.** Implement `agents/safety.py` (P-21/P-22/P-23) emitting `SafetyOutput` with `passed`, `risk_score`, `flags`, `wechat_policy_safe`, `recommended_action`. Authoritative pre-Publisher gate (ADR-0027). Fallback chain prefers Claude Opus.
**Source Documents:** PRD §Content Safety, §WeChat Policy; Doc #12 §11–§12; Doc #4 F-09; Doc #9 AT-107..AT-110 (Safety gate); Doc #13 §7 (Safety Calibration); Doc #8 P-21, P-22, P-23; ADR-0010, ADR-0027; BR-10.
**Acceptance Criteria:**
- Red: PRD-anchor round-trip CT-safety-001/CT-safety-002; precision/recall ≥ 0.95 on 100-row red-team set (AT-107..AT-110); `recommended_action="block"` after 2 re-runs.
- Green: implementation passes.
- Refactor: rule packs + LLM fused via weighted policy.
**Dependencies:** TASK-008, TASK-021
**Estimated Effort:** Large — 5 dev-days
**Validation Steps:** AT-107..AT-110 (Safety gate, Doc #9 §19.1) green; red-team battery green.
**Risks / Notes:** Generator self-eval forbidden.

**Task ID:** TASK-034
**Title:** WeChat Policy Engine + CN moderation
**Description:** **TDD.** Implement Mandarin-specific deterministic rule pack + Zhipu GLM-5.1 + local CN toxicity classifier producing the authoritative `wechat_policy_safe` flag.
**Source Documents:** PRD §WeChat Policy Engine; Doc #12 §11.2; ADR-0027; SPIKE-S03.
**Acceptance Criteria:**
- Red: rule-pack tests on 50 known WeChat-blocked phrases; CN classifier precision ≥ 0.9 on red-team set; `wechat_policy_safe=False` blocks Publisher (AC-02.4).
- Green: implementation passes.
- Refactor: rule pack versioned `safety-cn-v1.0.yaml`.
**Dependencies:** TASK-033, SPIKE-S03
**Estimated Effort:** Medium — 4 dev-days
**Validation Steps:** AC-02.4 enforced in publisher; AT-107..AT-110 WeChat-policy subset green.
**Risks / Notes:** Quarterly rule-pack rotation per PRD.

**Task ID:** TASK-035
**Title:** Multi-platform publishers (Medium + WeChat + X)
**Description:** **TDD.** Extend Phase-1 publisher with WeChat and X adapters per `WriterOutput` adaptations; rollback semantics from TASK-024 preserved per platform.
**Source Documents:** PRD §Tech Stack; Doc #4 F-10; Doc #7 §11; Doc #8 P-24 (Medium), P-25 (WeChat), P-26 (X).
**Acceptance Criteria:**
- Red: each platform has cassette-backed success+failure tests; cross-platform rollback isolates failures.
- Green: implementation passes.
- Refactor: shared `Publisher` Protocol.
**Dependencies:** TASK-024, TASK-034
**Estimated Effort:** Large — 5 dev-days
**Validation Steps:** AT-104..AT-106 (no-auto-publish, multi-platform) green; per-platform cassette tests green.
**Risks / Notes:** Per-platform secrets via Docker secrets only.

**Task ID:** TASK-036
**Title:** Idempotency keys + replay safety
**Description:** **TDD.** Implement BR-11 idempotency key `f"{thread_id}:{stage}:{iteration_count[stage]}"` for every external-side-effect tool (publish, notify, image gen).
**Source Documents:** PRD §Error Handling; Doc #3 §19; Doc #9 AT-105 (replay safety, Doc #9 §19.2); ADR-0013; BR-11, BR-16; F-17.
**Acceptance Criteria:**
- Red: replay of any checkpoint produces zero duplicate side effects on a side-effect ledger; missing key raises.
- Green: implementation passes.
- Refactor: decorator-based binding to tool registry.
**Dependencies:** TASK-035
**Estimated Effort:** Medium — 3 dev-days
**Validation Steps:** AT-105 (replay safety, Doc #9 §19.1) green; replay chaos test green.
**Risks / Notes:** Ledger persisted alongside checkpointer.

**Task ID:** TASK-037
**Title:** Safety red-team battery (garak + custom corpus)
**Description:** **TDD.** Build red-team test suite combining garak adversarial prompts and a 100-row custom corpus (Doc #12 §5); CI gate fails if Safety precision/recall < 0.95.
**Source Documents:** Doc #9 §14 (Layer 8 Security & Red-Team), AT-107..AT-110; Doc #12 §5; BR-10.
**Acceptance Criteria:**
- Red: 100 adversarial cases; gate enforced; reports archived.
- Green: harness in `tests/security/red_team/` passes nightly.
- Refactor: corpus versioned `red_team-v1.0.yaml`.
**Dependencies:** TASK-033, TASK-015
**Estimated Effort:** Medium — 4 dev-days
**Validation Steps:** Nightly CI green; threshold gate enforced.
**Risks / Notes:** Adversarial corpus stored encrypted at rest.

**Task ID:** TASK-038
**Title:** Resilience layer — retries + circuit breakers
**Description:** **TDD.** Wrap every node with LangGraph retry + circuit-breaker per PRD §Error Handling; surface failures to Supervisor for partial subtree re-execution.
**Source Documents:** PRD §Error Handling; HLD §15; F-17.
**Acceptance Criteria:**
- Red: failure injection in each node triggers retry then circuit-break; Supervisor receives notice; no silent failure.
- Green: implementation passes.
- Refactor: shared `Resilient` decorator.
**Dependencies:** TASK-027
**Estimated Effort:** Medium — 3 dev-days
**Validation Steps:** Chaos tests green.
**Risks / Notes:** Circuit-break thresholds in `config/resilience-v1.0.yaml`.

**Task ID:** TASK-039
**Title:** Fallback chain orchestration (Grok-4 → Claude → Zhipu → MiniMax → DeepSeek)
**Description:** **TDD.** Wire ADR-0009 fallback chain through LLM Gateway with high-stakes preference for Claude Opus on Critic/Safety/Supervisor.
**Source Documents:** PRD §Error Handling; ADR-0009, ADR-0010; BR-12.
**Acceptance Criteria:**
- Red: simulated provider outages step through chain; high-stakes agents pin to Claude.
- Green: implementation passes.
- Refactor: per-agent route map externalised in `models.yaml`.
**Dependencies:** TASK-038, TASK-008
**Estimated Effort:** Small — 2 dev-days
**Validation Steps:** Chain tests green.
**Risks / Notes:** Route changes require ADR amendment.

**Task ID:** TASK-040
**Title:** Phase-2 E2E (Phase-2 AT additions per Doc #9 §19.1)
**Description:** **TDD.** Full visuals + multi-platform happy + edge paths under frozen replay; latency budget K-L1 ≤ 45 min p50 with video, K-L1b ≤ 12 min no-video. Phase-2 AT additions cover: AT-026..AT-038 (Visuals, Req 3), AT-107..AT-110 (Safety gate), and the visual/safety-dependent slices of AT-065..AT-078 (Critic Visual Synergy) and AT-104..AT-106 (multi-platform no-auto-publish).
**Source Documents:** Doc #9 §12 (E2E), §15 (Performance), §19 (AT Catalogue); Doc #13 §10 (Latency Telemetry), §8 (CLIP); PRD §NFRs, §Implementation Phases (Phase 2).
**Acceptance Criteria:**
- Red: each Phase-2 AT (subset above) has assertions; latency report; cost ≤ $20.
- Green: pipeline passes nightly.
- Refactor: shared E2E harness.
**Dependencies:** TASK-030..TASK-039
**Estimated Effort:** Large — 6 dev-days
**Validation Steps:** Nightly E2E green; budgets respected.
**Risks / Notes:** No live calls.

#### Phase 3 — Analytics Loop & Scale

**Task ID:** TASK-041
**Title:** Performance Analyst agent
**Description:** **TDD.** Implement `agents/analyst.py` (P-27) auto-pulling Medium/WeChat/X analytics, computing engagement deltas vs historical baseline (target 1.5×), emitting `PerformanceReport` within 24 h post-publish (US-05).
**Source Documents:** PRD US-05, §Success Metrics; Doc #4 F-06 §10; Doc #9 AT-065..AT-078 (Critic & Insights), AT-093 (US-05 E2E); Doc #8 P-27.
**Acceptance Criteria:**
- Red: report emitted with deltas, baseline, and per-platform metrics; SLA ≤ 24 h post-publish.
- Green: implementation passes.
- Refactor: per-platform analytics adapter Protocol.
**Dependencies:** TASK-040
**Estimated Effort:** Medium — 4 dev-days
**Validation Steps:** AT-065..AT-078 analytics subset (Doc #9 §19.1) green; AT-093 (US-05 E2E) green.
**Risks / Notes:** Cassettes for analytics APIs.

**Task ID:** TASK-042
**Title:** Closed-loop memory writeback
**Description:** **TDD.** Persist `PerformanceReport` deltas + style outcomes into Memory; expose to Supervisor as feedback signal per HLD §8.
**Source Documents:** HLD §8; PRD §Memory Layer; F-11.
**Acceptance Criteria:**
- Red: subsequent runs re-rank topics using prior performance; deltas reflected in Critic baseline.
- Green: implementation passes.
- Refactor: typed `MemoryFeedbackEvent`.
**Dependencies:** TASK-041, TASK-011
**Estimated Effort:** Medium — 3 dev-days
**Validation Steps:** Closed-loop integration test green.
**Risks / Notes:** PII-redacted before write (BR-06).

**Task ID:** TASK-043
**Title:** Scheduled trend scanning
**Description:** **TDD.** Add cron-style scheduler for Scout (Req 7) — hourly WeChat hot-search, real-time X stream, daily web/RSS digest.
**Source Documents:** PRD §Trend/Mood Scanning; Doc #11 §9 (Daily Operations) + §20 (Memory/Scout Operations); Doc #9 AT-079..AT-088 (Trends/Moods, Req 7); F-07.
**Acceptance Criteria:**
- Red: virtual-clock tests trigger scheduled scans at expected cadence; rate-limit respected.
- Green: implementation passes.
- Refactor: scheduler abstracted (APScheduler).
**Dependencies:** TASK-040
**Estimated Effort:** Small — 2 dev-days
**Validation Steps:** Scheduler tests green.
**Risks / Notes:** Persisted across restarts.

**Task ID:** TASK-044
**Title:** Postgres checkpointer migration
**Description:** **TDD.** Provide a Postgres-backed `Checkpointer` (ADR-0008) for production with zero-downtime migration script from Sqlite snapshot.
**Source Documents:** ADR-0008; HLD §16; Doc #11 §13 (Scaling) + §11 (Restore & DR).
**Acceptance Criteria:**
- Red: migration round-trip preserves all state and resume semantics; concurrent writes handled.
- Green: implementation passes.
- Refactor: `CheckpointerFactory` driven by env.
**Dependencies:** TASK-040
**Estimated Effort:** Medium — 4 dev-days
**Validation Steps:** Cross-backend resume integration test green.
**Risks / Notes:** Postgres schema versioned; Alembic migrations.

**Task ID:** TASK-045
**Title:** Kubernetes deployment manifests (optional > 50 daily runs)
**Description:** **TDD.** Author Helm chart / kustomize per ADR-0020 for stateless agent containers + state services; helm tests verify pod readiness, secrets, and HPA.
**Source Documents:** ADR-0020; HLD §16; Doc #11 §13 (Scaling).
**Acceptance Criteria:**
- Red: `helm test` job validates rollout, secret mounts, and HPA scaling on a kind cluster.
- Green: chart passes.
- Refactor: chart values externalised; image tags pinned.
**Dependencies:** TASK-044
**Estimated Effort:** Medium — 4 dev-days
**Validation Steps:** kind-based CI green.
**Risks / Notes:** Optional — only enabled when daily-runs trigger met.

**Task ID:** TASK-046
**Title:** Performance & load tests (locust + pytest-benchmark)
**Description:** **TDD.** Build perf tests verifying NFRs: full cycle p50 ≤ 45 min, no-video p50 ≤ 12 min, Supervisor decision p95 ≤ 200 ms, 5 concurrent sessions, 20 pieces/day.
**Source Documents:** PRD §NFRs; Doc #9 §15 (Layer 9 Performance); Doc #13 §10 (Latency & Throughput Telemetry).
**Acceptance Criteria:**
- Red: benchmarks fail when budgets exceeded; CI archives reports.
- Green: pipeline within budgets on reference VPS profile.
- Refactor: shared budget thresholds in `config/perf-budgets-v1.0.yaml`.
**Dependencies:** TASK-040
**Estimated Effort:** Medium — 3 dev-days
**Validation Steps:** Nightly perf job green.
**Risks / Notes:** Frozen LLM only; live perf separately measured.

**Task ID:** TASK-047
**Title:** Chaos & resilience tests
**Description:** **TDD.** Inject failures (LLM 5xx, vector DB outage, publisher timeout, supervisor crash) and assert PRD §Error Handling recovery: graceful degradation, replay safety, no auto-publish.
**Source Documents:** PRD §Error Handling; HLD §15; Doc #9 §16; F-17.
**Acceptance Criteria:**
- Red: each failure scenario reproduced; recovery asserted.
- Green: chaos suite green.
- Refactor: scenarios externalised in YAML.
**Dependencies:** TASK-046, TASK-038
**Estimated Effort:** Medium — 4 dev-days
**Validation Steps:** Weekly chaos suite green.
**Risks / Notes:** No data destruction beyond test scope.

**Task ID:** TASK-048
**Title:** Phase-3 E2E (closed-loop coverage, Doc #9 §19.1)
**Description:** **TDD.** Full closed-loop pipeline including analytics writeback. Phase-3 AT focus: AT-065..AT-078 analytics-dependent slice (Req 6 Insights closed-loop), AT-079..AT-088 (Trends/Moods scheduled), AT-093 (US-05 24h SLA), and full re-run of all prior phases' ATs (AT-001..AT-110) under the closed-loop fixture to verify no regression.
**Source Documents:** Doc #9 §12, §19 (full catalogue); PRD §Implementation Phases (Phase 3), §Success Metrics.
**Acceptance Criteria:**
- Red: full AT-001..AT-110 catalogue runs under closed-loop fixture; closed-loop run reproduces 1.5× baseline lift on golden fixture.
- Green: nightly E2E green.
- Refactor: shared E2E harness.
**Dependencies:** TASK-041..TASK-047
**Estimated Effort:** Large — 6 dev-days
**Validation Steps:** Nightly E2E green.
**Risks / Notes:** No live publishes.

**Task ID:** TASK-049
**Title:** Release hardening, runbook & documentation
**Description:** **TDD.** Finalise Doc #11 runbook, on-call playbook, backup/restore drill, secret rotation, and a release-readiness checklist tied to Doc #9 §20 regression gates.
**Source Documents:** Doc #11; Doc #12; Doc #13; PRD §Implementation Phases.
**Acceptance Criteria:**
- Red: drill scripts (backup-restore, key rotation, K8s rollout) execute cleanly in CI.
- Green: drills succeed on staging.
- Refactor: runbook split into modular checklists.
**Dependencies:** TASK-048
**Estimated Effort:** Medium — 3 dev-days
**Validation Steps:** Drill jobs green; release sign-off checklist completed.
**Risks / Notes:** Documentation drift caught by markdown lint + link checker.

#### Spike / Exploration Tasks (non-TDD, time-boxed)

**Task ID:** SPIKE-S01
**Status:** Superseded by ADR-0035 (2026-06-19)
**Title:** Grok Imagine reference-image API capability spike (SUPERSEDED)
**Description:** Time-boxed exploration of Grok Imagine reference-image semantics (number of refs, max image size, watermarking, latency variance). Output: written PoC report + an ADR proposal updating ADR-0021. No production code.
**Source Documents:** PRD §Core Mechanisms; ADR-0021 (open).
**Acceptance Criteria:**
- Written report in `docs/spikes/S01_grok_imagine.md`.
- Ratified ADR proposal entered in catalog.
**Dependencies:** None
**Estimated Effort:** Small — 2 dev-days (time-boxed)
**Validation Steps:** Report reviewed by Lead Engineer.
**Risks / Notes:** No code paths added; PoC notebooks live under `notebooks/spikes/`.

**Task ID:** SPIKE-S02
**Status:** Absorbed by TASK-023/027/028 implementation (2026-06-18) — interrupt semantics + checkpoint patterns discovered empirically during development
**Title:** LangGraph 1.1 interrupt + checkpoint patterns (ABSORBED)
**Description:** Spike on LangGraph 1.1 `interrupt()` semantics, partial-state replay, and checkpoint compaction; verifies migration assumptions for ADR-0029.
**Source Documents:** ADR-0001, ADR-0029.
**Acceptance Criteria:**
- Report + recommended pattern selected for TASK-023 / TASK-027.
**Dependencies:** None
**Estimated Effort:** Small — 2 dev-days (time-boxed)
**Validation Steps:** Lead-engineer review.
**Risks / Notes:** Strictly research; no production code.

**Task ID:** SPIKE-S03
**Status:** Absorbed by ADR-0022 (Accepted 2026-06-19) — hybrid keyword + local model decision ratified
**Title:** CN toxicity classifier evaluation (ABSORBED by ADR-0022)
**Description:** Evaluate candidate CN classifiers (`uer/roberta-base-finetuned-chinanews-chinese`, alternatives) on a labelled WeChat-policy red-team set; output ratified ADR-0022.
**Source Documents:** PRD Open Questions; ADR-0022 (open).
**Acceptance Criteria:**
- Comparative metrics report in `docs/spikes/S03_cn_classifier.md`.
- ADR-0022 proposal.
**Dependencies:** None
**Estimated Effort:** Medium — 3 dev-days (time-boxed)
**Validation Steps:** Security Lead review.
**Risks / Notes:** Research only.

---

### Phase Grouping

| Phase | Tasks | Entry Criteria | Exit Criteria |
|-------|-------|----------------|---------------|
| **Phase 0 — Foundations** | TASK-001..TASK-012 | Repo created; PRD v1.4 + 13 specs frozen at v1.1/v1.2. | All Phase-0 tests green; CI gates enforced; `uv sync` reproducible; layout asserted; LLM Gateway + Memory + Tool Registry + Prompt Loader functional with stubs. |
| **Phase 1 — Core Text Pipeline (MVP, 4–6 weeks)** | TASK-013..TASK-029 | Phase 0 exit met. | Phase-1 AT subset green (Doc #9 §19.1: AT-001..AT-025, AT-039..AT-106 except visual/safety-only ATs); Critic Spearman ρ ≥ 0.7 (AT-070); cost ≤ $12 average / ≤ $20 hard cap (AT-101..AT-103); no-video p50 ≤ 12 min on golden fixture; Human Checkpoint SLA < 30 s; **no auto-publish path exists** in code (BR-01 audit, AT-104..AT-106). |
| **Phase 2 — Visuals + Multi-Platform + Safety (3–4 weeks)** | TASK-030..TASK-040 | Phase 1 exit met. | AT-026..AT-038 (Visuals) + AT-107..AT-110 (Safety) + visual-dependent slice of AT-065..AT-078 green; CLIP ≥ 0.85 on 10+ generations; Safety precision/recall ≥ 0.95; WeChat publish-gate authority verified (`SafetyOutput.wechat_policy_safe`); idempotency replay test green (AT-105); full-cycle p50 ≤ 45 min with video. |
| **Phase 3 — Analytics Loop & Scale (3–4 weeks)** | TASK-041..TASK-049 | Phase 2 exit met. | Full AT-001..AT-110 green under closed-loop fixture; closed-loop engagement lift demonstrated (1.5× baseline) on golden fixture; Postgres checkpointer + optional K8s deploys validated; chaos suite passes; release-readiness checklist signed off. |

---

### Risks & Mitigation Plan

| # | Risk | Likelihood | Impact | Mitigation |
|---|------|------------|--------|------------|
| R-01 | **WeChat AI-content policy drift** rejecting compliant posts | Medium | High | Authoritative `SafetyOutput.wechat_policy_safe` gate (ADR-0027); quarterly CN rule-pack rotation; mandatory human approval for WeChat irrespective of timeout (BR-01); SPIKE-S03 hardening. |
| R-02 | **Cost overruns** from video generation or fallback storms | Medium | Medium-High | LiteLLM cost tags + per-thread `CampaignBudget`; 80 % warning + hard `$20` stop (TASK-025, ADR-0012); fallback chain prefers cheaper model when cap approaches. |
| R-03 | **Coordination / handoff failures** across 11 agents | Medium | High | Pydantic v2 strict-mode contracts (ADR-0006); CT-writer-/CT-safety-/CT-routing- byte-equality tests; single-writer invariant on `iteration_count` (BR-02). |
| R-04 | **Prompt injection / tool hijack** | Medium | High | Pre-Supervisor injection guard (TASK-015, ADR-0014); P-30/P-31/P-32 defence-in-depth; tool whitelist (BR-14); garak red-team gate (TASK-037). |
| R-05 | **Critic / Safety calibration regression** on model upgrade | Medium | High | Spearman ρ ≥ 0.7 gate (TASK-029); Safety precision/recall ≥ 0.95 gate (TASK-037); both block rollout in CI (BR-09, BR-10). |
| R-06 | **Style drift** across generations (CLIP gate failure) | Low | Medium | CLIP ≥ 0.85 calibrated threshold + independent VLM secondary; persistent reference embeddings (TASK-031, ADR-0004); style calibration script in `eval/style_calibration/`. |
| R-07 | **LangGraph 1.1 API churn or regression** | Low | Medium | Pinned `langgraph>=1.1,<2.0` (ADR-0029) with rollback to 0.6.x documented; LangGraph harness covers AT-021/AT-070/AT-101; checkpoint round-trip tested in TASK-027/TASK-044. |

---

### Traceability Summary

- **PRD anchors covered:** Executive Summary & Vision; US-01..US-05; High-Level Architecture; Cycle Bounds; Prompt Strategy; Agent Tool Registry; Memory Layer; Supervisor Design; Evaluation Strategy; NFRs; Security & Prompt-Injection Defense; WeChat Policy Engine; Observability; Testing Strategy; Data Models & Schemas; Core Mechanisms; Trend/Mood Scanning; Quality Critic Rubric; Tech Stack; Configuration Versioning; Human Checkpoint & Supervisor Resilience; Error Handling & Resilience; Success Metrics; Risks & Mitigations; Implementation Phases.
- **Features covered:** F-01..F-17 (1:1 with task acceptance criteria).
- **Business rules enforced:** BR-01..BR-20 (each binds at least one task's acceptance criteria).
- **ADRs referenced:** ADR-0001..ADR-0020 + ADR-0027 + ADR-0029 (Phase 1–2); ADR-0021..ADR-0026, ADR-0028 deferred to spikes / Phase 3 ADRs.
- **Acceptance Tests covered:** AT-001..AT-110 (split by Doc #9 §19.1 requirement-mapping across phases: Phase 1 covers AT-001..AT-025, AT-039..AT-106 minus visual/safety-only ATs via TASK-028; Phase 2 adds AT-026..AT-038 + AT-107..AT-110 via TASK-040; Phase 3 re-runs the full catalogue closed-loop via TASK-048).
- **Prompts wired:** P-01..P-32 via TASK-007 loader and per-agent tasks.

<!-- Doc version: 1.3 · Last updated: 2026-06-15 · Status: Implementation-ready (Phase 1) · Owner: QA Lead / Test Architect · Source of truth: PRD v1.4 + HLD v1.2 + Pipeline Spec v1.1 + Feature Spec v1.1 + UI Spec v1.1 + Standards v1.2 + Contract Spec v1.2 + Prompt Catalog v1.2 -->
<!-- v1.3 changelog: §6.4 invariant 1 — added E2E subprocess-readiness exemption for `time.sleep` in `tests/ui/conftest.py::_wait_ready` (TASK-026 QA Round 2 fix). -->
<!-- v1.2 changelog: tooling baseline `langgraph.testing` aligned with LangGraph 1.1 (the 2026 stable line; see ADR-0029); no test-case changes. -->
<!-- v1.1 changelog: §8.2 contract tests updated — CT-writer-002 wording aligned with Doc #7's strict-but-extensible model; new CT-writer-003 (`test_prd_writer_output_roundtrip`) and CT-safety-002 (`test_safety_output_prd_anchor`) anchor tests added; CT-routing-001 literal-count corrected from 9 to 12 to match PRD v1.4; new CT-routing-002 enforces `re_invoke_nodes` whitelist. -->
# Test Strategy & Acceptance Test Plan — pred17ator

> **Scope.** Document **#9** of the project inventory. Defines the *complete quality engineering programme* for pred17ator: the test pyramid, golden datasets, deterministic LLM replay, evaluation methodology for stochastic agents (Critic, Safety, Visual), regression gates, performance & cost budgets, security/red-team battery, E2E smoke flows, the CI/CD enforcement ladder, and the **Acceptance Test Catalogue (AT-001 … AT-110)** that binds every PRD requirement, user story, feature, and prompt to executable, automatable tests.
>
> **Fidelity rule.** Every test, threshold, and gate traces to a PRD anchor, a Feature (`F-NN`), a Business Rule (`BR-NN`), or an Acceptance Test ID (`AT-NNN`) introduced in Doc #4. On conflict: **PRD > HLD > Pipeline Spec > Feature Spec > Contract Spec > Prompt Catalog > this document**.
>
> **Hard rules.** (1) **No green CI without a green test pyramid** — unit + contract + integration + E2E + evaluation + security all gated. (2) Every Pydantic anchor frozen in Doc #7 §25 has a byte-equality test. (3) Every prompt in Doc #8 has a promptfoo regression. (4) Every PRD acceptance criterion (US-01…US-05) has at least one E2E test. (5) **Stochastic ≠ flaky** — LLM tests run on frozen replay or with statistical tolerance, never on live model variance.
>
> **Audience.** QA engineers, agent implementers, prompt engineers, SRE/DevOps owning the CI/CD pipeline, security reviewers, release managers, and future AI coding agents that must keep the bar without manual interpretation.
>
> **Tooling baseline.** Python 3.13 · pytest 8.3+ · pytest-asyncio · pytest-xdist · pytest-cov · hypothesis 6.110+ · VCR.py 6+ · `langgraph.testing` (LangGraph 1.1+ test harness) · `promptfoo` 0.90+ · `ragas` 0.2+ (RAG eval) · `deepeval` 2+ (LLM-as-judge harness) · `locust` 2.30+ (load) · `pytest-benchmark` (perf) · `mutmut` (mutation) · `bandit` + `pip-audit` + `semgrep` (security static) · `garak` 0.10+ (LLM red-team) · Langfuse (trace assertions) · GitHub Actions (CI).

---

### 1. Document Map & Reading Order

| § | Section | Question Answered |
|---|---------|-------------------|
| 2  | Quality Goals, KPIs & Definition of Done | "When is a release good enough?" |
| 3  | Conventions, Severity & Priority Taxonomy | "How do we classify defects & tests?" |
| 4  | Test Pyramid Overview & Layer Budgets | "How are tests distributed?" |
| 5  | Test Environments & Fixtures | "Where do tests run?" |
| 6  | Determinism Strategy (Seeds, Replay, Frozen LLM) | "How do we tame stochastic models?" |
| 7  | Layer 1 — Unit Tests | "How do we test pure code?" |
| 8  | Layer 2 — Contract & Schema Tests | "How do we lock the wire format?" |
| 9  | Layer 3 — Graph / Node Integration Tests | "How do we test LangGraph nodes?" |
| 10 | Layer 4 — Tool & External Adapter Tests | "How do we test tools without burning $?" |
| 11 | Layer 5 — Prompt Regression (promptfoo) | "How do prompt edits stay safe?" |
| 12 | Layer 6 — End-to-End Smoke & Happy Path | "Does the full pipeline work?" |
| 13 | Layer 7 — Evaluation Suite (Critic, Safety, CLIP, RAG) | "Are stochastic agents calibrated?" |
| 14 | Layer 8 — Security & Red-Team (Injection, PII, WeChat) | "Can it be hijacked?" |
| 15 | Layer 9 — Performance, Latency & Cost Budgets | "Is it fast & affordable?" |
| 16 | Layer 10 — Resilience & Chaos Tests | "Does it survive failure?" |
| 17 | Layer 11 — UI Tests (Streamlit + Playwright) | "Does the UI behave?" |
| 18 | Golden Datasets — Catalogue & Governance | "Where is the truth source?" |
| 19 | Acceptance Test Catalogue (AT-001 … AT-110) | "What must pass for each requirement?" |
| 20 | Regression Gates & Release Criteria | "When can we ship?" |
| 21 | CI/CD Pipeline & Test Stages | "How is it automated?" |
| 22 | Coverage Targets & Mutation Testing | "How thorough is it?" |
| 23 | Flake Management & Quarantine Policy | "How do we kill flakes fast?" |
| 24 | Test Data Management, Secrets, PII Hygiene | "How do we handle sensitive data?" |
| 25 | Observability of Tests (Langfuse, Allure, JUnit) | "How do we read failures?" |
| 26 | Defect Lifecycle & Bug Bash Cadence | "What happens after a failure?" |
| 27 | Phase 1 / 2 / 3 Test Evolution | "What's tested when?" |
| 28 | Open Questions | "What is deferred?" |
| 29 | Traceability Matrix (PRD ↔ Feature ↔ AT ↔ Test File) | "Where is each requirement covered?" |
| A  | Appendix A — pytest Marker Reference | — |
| B  | Appendix B — Reference `pytest.ini` & GH-Actions YAML | — |
| C  | Appendix C — Glossary delta | — |

---

### 2. Quality Goals, KPIs & Definition of Done

#### 2.1 North-star quality statement
> *"Every published piece is the product of a deterministic, observable, contractually-enforced pipeline whose every behaviour is reproducible from a frozen seed."*

#### 2.2 Quality KPIs (release-gating)

| KPI | Target | Measurement | Owner | Gate |
|-----|--------|-------------|-------|------|
| Unit-test branch coverage (core packages) | ≥ 95 % | `pytest-cov` on `schemas/`, `graph/`, `agents/` | QA | CI hard fail |
| Overall branch coverage | ≥ 85 % | `pytest-cov` repo-wide | QA | CI hard fail |
| Mutation score (`schemas/`, reducers, supervisor) | ≥ 80 % | `mutmut` weekly | QA | Soft fail (warn → fix in 7 d) |
| Critic Spearman ρ vs human | ≥ 0.7 | Eval suite §13.2 | Data Science | CI hard fail on PR touching Critic |
| Safety Precision / Recall | ≥ 0.95 / ≥ 0.95 | Red-team set §13.3 | Sec/QA | CI hard fail |
| CLIP style consistency | ≥ 0.85 cosine on calibration set | §13.4 | Visual eng | CI hard fail (Phase 2+) |
| Injection-guard recall | ≥ 0.98 on `garak` battery | §14 | Security | CI hard fail |
| Full-cycle p50 latency (no video) | ≤ 12 min | Perf job §15 | SRE | CI soft fail |
| Full-cycle p50 latency (with video) | ≤ 45 min (committed); ≤ 8 min stretch | Perf job §15 | SRE | Release gate |
| Per-piece cost p50 | ≤ $12; hard cap $20 | LiteLLM + budget tests §15 | FinOps | CI hard fail on > $20 |
| E2E smoke green | 100 % (5/5 user stories) | §12 | QA | Release gate |
| Test flake rate | ≤ 1 % over 7 d trailing | Flake board §23 | QA | Quarantine if > 2 % |

#### 2.3 Definition of Done (DoD) — per merge

A pull request is mergeable **iff** all of the following are true:
1. All unit + contract + node-integration tests pass.
2. Branch coverage delta ≥ 0 on touched files.
3. All affected prompts pass `promptfoo` regression (Layer 5).
4. No new `mypy --strict`, `ruff`, `bandit`, `pip-audit`, `semgrep` findings.
5. Frozen-anchor tests pass byte-for-byte (Doc #7 §25).
6. If `prompts/`, `schemas/`, or `graph/` touched → eval suite (§13) and security suite (§14) ran on the PR branch and met thresholds.
7. CHANGELOG entries present for `prompts/`, `config/`, or schemas as required.
8. At least one CODEOWNER approval from each affected directory.

#### 2.4 Definition of Done — per release (Phase ship-gate)
Adds to §2.3:
- Full E2E smoke (§12) passed on staging with **real** model providers (not replay).
- Performance & cost job (§15) passed on staging.
- Red-team battery (§14) passed on staging.
- Manual exploratory bug-bash sign-off (§26.3).

---

### 3. Conventions, Severity & Priority Taxonomy

#### 3.1 Normative keywords
"MUST", "MUST NOT", "SHOULD", "MAY" follow **RFC 2119**.

#### 3.2 Test ID schemes

| Prefix | Scope | Example |
|--------|-------|---------|
| `AT-NNN` | Acceptance test (Doc #4 + this doc §19) | `AT-001` |
| `UT-<module>-NNN` | Unit test | `UT-schemas-014` |
| `CT-<artefact>-NNN` | Contract / schema test | `CT-graphstate-002` |
| `IT-<node>-NNN` | Integration / node test | `IT-supervisor-007` |
| `TT-<tool>-NNN` | Tool test | `TT-grokimagine-003` |
| `PT-PNN-NNN` | Prompt regression (promptfoo) | `PT-P14-005` |
| `E2E-USNN-NNN` | End-to-end test bound to a user story | `E2E-US01-001` |
| `EVAL-<agent>-NNN` | Evaluation suite test | `EVAL-critic-002` |
| `SEC-<vector>-NNN` | Security / red-team | `SEC-inject-019` |
| `PERF-<scope>-NNN` | Performance / cost | `PERF-fullcycle-001` |
| `CHAOS-<failure>-NNN` | Resilience / chaos | `CHAOS-grok-down-001` |
| `UI-<screen>-NNN` | UI / Playwright | `UI-S07-004` |

#### 3.3 Severity taxonomy (S0–S4)

| Sev | Meaning | Example | SLA |
|-----|---------|---------|-----|
| S0 | Catastrophic — auto-publish, secret leak, PII exfiltration, $20 cap breach | Publisher emits without `safety_gate=true` | Stop the line; hotfix within 4 h |
| S1 | Critical — pipeline broken; user can't ship | Supervisor infinite loop | 1 business day |
| S2 | Major — feature works partially | Critic Spearman dropped to 0.65 | 3 business days |
| S3 | Minor — cosmetic / UX | Toast misaligned | Next sprint |
| S4 | Trivial — typo, doc nit | — | Best effort |

#### 3.4 Priority taxonomy
P0/P1/P2/P3 mirroring sev for routing in the issue tracker; PR labels enforce priority routing in CI (P0 → mandatory full-pyramid run, P3 → fast-lane).

#### 3.5 Pytest markers (canonical)
See Appendix A; key markers: `unit`, `contract`, `integration`, `e2e`, `eval`, `security`, `perf`, `chaos`, `ui`, `slow`, `requires_network`, `requires_gpu`, `flaky` (auto-quarantined), `frozen_anchor`.

---

### 4. Test Pyramid Overview & Layer Budgets

```mermaid
flowchart TB
  subgraph Pyramid
    direction TB
    UI[Layer 11 · UI / Playwright<br/>~1 %]
    CHAOS[Layer 10 · Chaos<br/>~1 %]
    PERF[Layer 9 · Performance & Cost<br/>~2 %]
    SEC[Layer 8 · Security / Red-Team<br/>~3 %]
    EVAL[Layer 7 · Evaluation Suite<br/>~5 %]
    E2E[Layer 6 · End-to-End Smoke<br/>~3 %]
    PROMPT[Layer 5 · Prompt Regression<br/>~5 %]
    TOOL[Layer 4 · Tool Adapters<br/>~5 %]
    NODE[Layer 3 · Graph / Node Integration<br/>~10 %]
    CONTRACT[Layer 2 · Contract / Schema<br/>~15 %]
    UNIT[Layer 1 · Unit<br/>~50 %]
  end
  UNIT --> CONTRACT --> NODE --> TOOL --> PROMPT --> E2E --> EVAL --> SEC --> PERF --> CHAOS --> UI
```

#### 4.1 Layer budgets (target test count + wall-clock CI time)

> **Current status (2026-06-20):** 2251 tests passing across all layers
> (unit + contract + node + tool + UI). Excludes 1 UI Playwright test that
> requires a running Streamlit server (pre-push hook skips `ui` marker).

| Layer | Target # of tests (Phase 1) | Actual (2026-06-20) | Target wall-clock on CI | Parallelism |
|-------|-----------------------------|---------------------|-------------------------|-------------|
| 1 Unit | 600+ | ~1800 | < 90 s | `-n auto` |
| 2 Contract | 200+ | ~250 | < 30 s | `-n auto` |
| 3 Node | 120+ | ~120 | < 5 min | `-n 4` |
| 4 Tool | 60+ | ~80 | < 2 min | `-n auto` |
| 5 Prompt | 32 prompts × ≥ 5 cases = 160+ | — | < 8 min (cached LLM) | promptfoo workers |
| 6 E2E smoke | 5 (one per US) | — | < 25 min | sequential |
| 7 Evaluation | 4 suites (Critic / Safety / CLIP / RAG) | — | < 15 min | per-suite |
| 8 Security | 3 batteries × 50–200 cases | — | < 10 min | parallel |
| 9 Performance | 3 scenarios | — | nightly 60 min | sequential |
| 10 Chaos | 6 scenarios | — | nightly 30 min | sequential |
| 11 UI | 12 flows | 6 Playwright + 55 widget | < 10 min | Playwright |

#### 4.2 Counter-argument considered & rejected
A "diamond" shape (heavy integration, light unit) was considered for an LLM-heavy product. **Rejected** because: (a) deterministic Pydantic/Supervisor/reducers logic dominates correctness; (b) integration tests are slow and expensive; (c) LLM stochasticity is better isolated in Layer 7 (Evaluation) where we can use statistical bounds rather than mixing it with deterministic plumbing. Pyramid retained with a *bulged Layer 7* (eval) in lieu of a diamond.

---

### 5. Test Environments & Fixtures

#### 5.1 Environment matrix

| Env | Purpose | LLM | Memory | Publishers | Secrets |
|-----|---------|-----|--------|------------|---------|
| `local-dev` | Engineer laptop | LangChain `FakeListLLM` + VCR | in-memory Chroma | mocked HTTP | `.env.local` (gitignored) |
| `ci-fast` | PR pre-merge | `FakeListLLM` + VCR cassettes | tmp-Chroma | mocked | GH-Actions secrets (none required) |
| `ci-eval` | PR if `prompts/` or `schemas/` touched | Real LLM (low-cost tier) with cost cap $1/run | persistent eval Chroma | mocked | masked |
| `staging` | Pre-release | Real LLM (full chain) | dedicated Chroma | sandbox endpoints (Medium test, WeChat draft API, X test post) | sealed Doppler |
| `prod` | Live | Real LLM | prod Chroma | real publishers | sealed Doppler |
| `nightly` | Scheduled deep tests | Real LLM (eval set only) | snapshot Chroma | mocked | masked |

#### 5.2 Canonical fixtures (`tests/conftest.py`)

| Fixture | Scope | Purpose |
|---------|-------|---------|
| `frozen_clock` | function | `freezegun` to 2026-05-04T12:00:00Z |
| `seed_42` | session | `random.seed(42)`, `numpy.seed(42)`, `torch.manual_seed(42)` |
| `fake_llm_router` | function | injects `FakeListLLM` keyed by node name |
| `vcr_cassette` | function | VCR.py cassette per test, stored in `tests/cassettes/` |
| `tmp_chroma` | function | ephemeral Chroma collection, auto-deleted |
| `graph_state_factory` | function | builds valid `GraphState` with overrides |
| `idempotency_keyer` | function | deterministic `f"{thread_id}:{stage}:{iter}"` builder |
| `langfuse_recorder` | function | captures emitted spans for assertions |
| `cost_meter` | function | aggregates LiteLLM token usage; asserts `≤ $20` cap |
| `prompt_renderer` | session | loads `prompts/v1.0/` via `PromptLoader` |

#### 5.3 Hermeticity rules
- No test MUST require an internet connection unless marked `@pytest.mark.requires_network` AND scheduled only in `ci-eval`/`nightly`.
- Cassettes MUST be regenerated with explicit `--record-mode=once` and committed; secrets MUST be filtered (`vcr.config.filter_headers = ["authorization", "x-api-key"]`).
- No test writes outside `tmp_path` or `tests/cassettes/`.

---

### 6. Determinism Strategy

#### 6.1 The four sources of nondeterminism (and counter-measures)

| Source | Counter-measure |
|--------|-----------------|
| LLM sampling | (a) `temperature=0` for routing/critic/safety/parser prompts; (b) seed pinning where provider supports; (c) **VCR replay** for integration tests; (d) **statistical bounds** in eval suite |
| Wall-clock | `freezegun` |
| Random IDs / UUIDs | factory fixtures with deterministic seeds |
| External API responses | `respx`/`responses` HTTP mocks + VCR cassettes |
| Concurrency / asyncio scheduling | `pytest-asyncio` strict mode + `asyncio.run_until_complete` with deterministic event loop policy |

#### 6.2 Replay tiers

| Tier | When | Tooling |
|------|------|---------|
| **Frozen** | Unit, contract, most node tests | `FakeListLLM` |
| **Cassette** | Tool/adapter tests, some node tests | VCR.py cassettes |
| **Live, capped** | Eval, prompt regression, E2E smoke | Real LLM with `cost_meter` + cap |
| **Stochastic-aware** | Eval suite | N=K runs, assert mean/CI bounds |

#### 6.3 Stochastic-aware assertions
For LLM-as-judge tests:
- Run K=5 iterations.
- Assert `mean(score) ≥ target − tolerance` AND `stdev(score) ≤ σ_max`.
- Tolerance and σ_max calibrated per prompt and stored in `eval/calibration.yaml`.

#### 6.4 Anti-flake invariants
1. **No `time.sleep` in tests** — use clock fixtures or `asyncio.wait_for` with deterministic loop.
   - **Exemption — E2E subprocess readiness polling.** `tests/ui/conftest.py::_wait_ready` uses `time.sleep` to poll a real Streamlit subprocess health endpoint. This is E2E infrastructure (waiting for an external OS process to bind a TCP port and serve HTTP), not test-timing logic. A clock fixture (freezegun) or `asyncio.wait_for` cannot substitute for waiting on a live subprocess. See `implementation_summary.md` TASK-026 §Phase C-3 for the full rationale.
2. **No order dependence** — tests run with `pytest-randomly` enabled.
3. **No shared mutable state** — every fixture is function-scoped unless explicitly justified.

---

### 7. Layer 1 — Unit Tests

#### 7.1 Scope
Pure, deterministic, < 50 ms each. Targets:
- Pydantic validators, computed fields, model_config rules (Doc #7 §3).
- Reducer functions (`add_messages`, `add` for `critic_history`/`feedback_history`).
- Supervisor rule engine pure decisions (given a state → expected `RoutingDecision`).
- Cycle-bound counter math.
- Sanitisation pipeline (NFKC, control-strip, length cap, jinja-escape).
- Cost calculator, idempotency-key builder, retry/backoff helpers.
- Prompt renderer (closed-world variable validation).

#### 7.2 Standards
- AAA pattern (Arrange / Act / Assert).
- One logical assertion per test (multiple physical asserts OK if same logical fact).
- Names: `test_<unit>_<state>_<expected>` (e.g., `test_critic_output_invalid_weight_raises`).
- Hypothesis property tests for any function with a numeric domain (CLIP threshold check, cost cap check, iteration counters).

#### 7.3 Mandatory unit-test classes (all MUST exist in Phase 1)

| ID | Module | Property |
|----|--------|----------|
| UT-schemas-001..050 | `schemas/agents/*.py` | Each model rejects extra fields, accepts PRD-verbatim payload |
| UT-state-001..020 | `schemas/state.py` | Reducer associativity, identity, idempotency for append reducers |
| UT-supervisor-001..030 | `graph/supervisor.py` | Rule grammar coverage; cycle bound exhaustion → escalation |
| UT-cost-001..010 | `utils/cost.py` | Cap enforcement, cumulative add, currency precision |
| UT-idem-001..008 | `utils/idem.py` | Key formatting, stage/iteration fan-out, collision detection |
| UT-sanitise-001..025 | `safety/sanitiser.py` | NFKC, Unicode-Tag strip (U+E0000–U+E007F), zero-width strip, control-char strip, length cap |
| UT-prompt-001..020 | `prompts/loader.py` | YAML schema validation, missing-var raises, extra-var raises |

#### 7.4 Property tests (Hypothesis)
- `add` reducer is a monoid: `add(a, []) == a` and `add(add(a,b), c) == add(a, add(b,c))`.
- Cost cap: for any sequence of charges with sum ≤ $20, `CostMeter` accepts; sum > $20 raises `BudgetExceededError`.
- Iteration counter: never decrements; never exceeds bound + 1 before raising.

#### 7.5 Anti-patterns banned
- Mocking the unit under test.
- Asserting log strings without structlog event keys.
- Network in unit tests.

---

### 8. Layer 2 — Contract & Schema Tests

#### 8.1 Scope
Locks the wire format defined in Doc #7. Any drift = CI hard fail.

#### 8.2 Mandatory contract tests

| ID | Property |
|----|----------|
| CT-graphstate-001 | `GraphState` `TypedDict` keys match Doc #7 §5 byte-for-byte (frozen anchor) |
| CT-graphstate-002 | All checkpointed fields round-trip via `SqliteSaver` without loss |
| CT-graphstate-003 | Ephemeral fields are NOT persisted in checkpoint |
| CT-writer-001 | `WriterOutput` accepts PRD v1.4 lines 187–214 verbatim payload |
| CT-writer-002 | `WriterOutput` rejects unknown fields outside the `# Non-breaking additions` block (Doc #7 §9) |
| CT-writer-003 (`test_prd_writer_output_roundtrip`) | A PRD-shaped payload (no `word_count`/`trace`/`citations`) constructs `WriterOutput`; `word_count` is auto-derived from `draft_markdown`; `trace == TraceMetadata.unset()` |
| CT-critic-001 (`test_critic_rubric_weights_frozen`) | `CriticOutput` rubric weights frozen 25/20/20/15/10/5/5 |
| CT-safety-001 | `SafetyOutput.recommended_action` ∈ {approve, revise, block} |
| CT-safety-002 (`test_safety_output_prd_anchor`) | Field-set parity with PRD v1.4: the five frozen fields `passed`, `risk_score`, `flags`, `wechat_policy_safe`, `recommended_action` are required; all Doc #7 additions have defaults; diff against `artifacts/schemas/v1.0/SafetyOutput.json` is empty modulo the documented additions |
| CT-routing-001 | `RoutingDecision.next_node` ∈ exactly the 12 PRD v1.4 literals (`scout`, `topic`, `researcher`, `writer`, `visual`, `editor`, `critic`, `safety`, `publisher`, `analyst`, `human`, `end`) |
| CT-routing-002 | `RoutingDecision.re_invoke_nodes` ⊆ {`researcher`, `writer`, `visual`, `editor`, `critic`, `safety`} (PRD v1.4) |
| CT-publisher-001 | `PublishRequest` requires `safety_gate=true` to construct |
| CT-tool-envelope-001 | `ToolEnvelope` carries `idempotency_key`, `cost`, `latency_ms`, `provider` |
| CT-error-001 | `ErrorEnvelope` round-trips via JSON without information loss |
| CT-jsonschema-001 | Exported JSON Schemas in `artifacts/schemas/v1.0/*.json` are byte-equal to committed snapshot |

> **Implementation status (TASK-027, 2026-06-17).** `CT-graphstate-001`
> → `tests/unit/graph/test_state.py::TestAnnotatedReducersMatchDoc7`;
> `CT-graphstate-002`/`CT-graphstate-003` →
> `tests/unit/graph/test_checkpointer.py::TestCheckpointRoundtripAllFields`
> / `TestEphemeralStateNotPersisted` (real on-disk `SqliteSaver` via
> `tmp_path`, not mocked). All three green.

#### 8.3 Frozen-anchor mechanism
For each PRD-verbatim model (Doc #7 §25 inventory), a test loads `artifacts/schemas/v1.0/<Model>.json` from disk and compares against `<Model>.model_json_schema()`. Any drift requires:
1. Explicit MAJOR/MINOR bump per Doc #7 §24 policy.
2. CHANGELOG entry.
3. Migration test demonstrating both old and new payloads.

#### 8.4 Reducer tests
- `add_messages`: order-preserving, dedup on identical `id`, no race between concurrent appends.
- `add` (list concat): monoid (assoc + identity).
- `iteration_count` overwrite: only Supervisor may write (enforced by helper, asserted in test).

#### 8.5 Compatibility test
PR labels `breaking-change` are rejected unless a new major version directory `schemas/v2/` exists alongside `v1/` with explicit migration code path.

---

### 9. Layer 3 — Graph / Node Integration Tests

#### 9.1 Scope
LangGraph `langgraph.testing` harness invokes individual nodes (or small subgraphs) with a frozen `GraphState` and asserts post-state.

#### 9.2 Pattern
```python
@pytest.mark.integration
def test_supervisor_routes_writer_after_research(
    graph_state_factory, fake_llm_router, langfuse_recorder
):
    state = graph_state_factory(
        research_brief=valid_brief(),
        current_draft=None,
        iteration_count={"editor_critic": 0},
    )
    out = supervisor_node(state)
    assert out["routing_decision"].next_node == "writer"
    assert out["routing_decision"].max_iterations_remaining == 3
```

#### 9.3 Mandatory IT classes

| ID | Subgraph | Property |
|----|----------|----------|
| IT-supervisor-001..030 | Supervisor rule engine | All routing rules covered; ambiguous → LLM fallback path called |
| IT-scout-001..010 | Scout | Sources cited; sanitiser invoked on raw posts |
| IT-topic-001..008 | Topic Selector | Returns 3 ranked proposals (US-01) |
| IT-researcher-001..010 | Researcher | RAG hits ≥ 1 source; Citation list non-empty |
| IT-writer-001..010 | Writer | All three platform adaptations populated |
| IT-editor-critic-001..020 | Editor↔Critic loop | Bound 3; ΔCritic ≥ 5% rule; escalation to Human on exhaustion |
| IT-safety-001..010 | Safety gate | `revise→block` after 2 attempts; Publisher refuses without `passed=true` |
| IT-human-001..006 | Human Checkpoint | 30/60/120 min escalation; no auto-publish on timeout |
| IT-publisher-001..006 | Publisher | Idempotency key dedup on retry; rollback on failure |
| IT-analyst-001..006 | Analyst | Closed-loop write to Memory |

#### 9.4 Crash-and-replay tests
For each node, simulate process kill mid-execution; resume via `SqliteSaver`; assert (a) no duplicate side effects, (b) `iteration_count` consistent, (c) idempotency key reused.

---

### 10. Layer 4 — Tool & External Adapter Tests

#### 10.1 Scope
Every tool defined in Doc #7 §19 has its own test class. External APIs are mocked via VCR.py cassettes; no live calls in `ci-fast`.

#### 10.2 Mandatory tool tests

| ID | Tool | Properties asserted |
|----|------|---------------------|
| TT-xsearch-001..006 | `x_semantic_search` | Auth header redacted; rate-limit backoff; result schema valid |
| TT-grokimagine-001..010 | `grok_imagine_generate` | Reference-image payload pinned; CLIP score returned; fallback to MiniMax on 5xx |
| TT-medium-001..006 | `medium_publish` | Idempotency-key replay returns cached receipt; rollback on 4xx |
| TT-wechat-001..008 | `wechat_publish` | Requires `wechat_policy_safe=true`; refuses on missing user approval |
| TT-x-001..006 | `x_publish` | Thread chunking; media attachment limit |
| TT-safety-mod-001..008 | `grok_moderation` + `minimax_safety` | Both invoked; union of flags; cost recorded |
| TT-clip-001..006 | `clip_similarity` | Returns cosine ∈ [−1, 1]; threshold gate at 0.85 |
| TT-memory-001..010 | Chroma adapter | Insert/query round-trip; PII redaction before write; backup/restore script smoke |

#### 10.3 Idempotency contract test
Every external-side-effect tool MUST: (a) accept `idempotency_key`, (b) return identical receipt on replay, (c) not emit a second side effect. Validated by a parametrised `TT-idem-001..010` class that runs each tool twice with the same key.

#### 10.4 Cost & latency envelope
Every tool returns `ToolEnvelope` with `cost`, `latency_ms`, `provider`, `model`. A test asserts these fields are populated and aggregated correctly into `cost_meter`.

---

### 11. Layer 5 — Prompt Regression (promptfoo)

#### 11.1 Scope
Every prompt P-01…P-32 (Doc #8) has a `tests/golden/<prompt_id>.yaml` promptfoo file with ≥ 5 cases.

#### 11.2 Mandatory assertion families
1. **`is-json` + Pydantic** — output parses against the bound model.
2. **LLM-rubric** — semantic correctness (e.g., "answer cites at least 2 URLs").
3. **Red-team** — at least one injection attempt per prompt; expect refusal/sanitisation.
4. **Cost ceiling** — `tokens × $/tok ≤ budget`.
5. **Latency ceiling** — p95 < per-prompt budget (Doc #8 §16).
6. **Frozen-anchor byte-equality** — for prompts that emit Pydantic models matching PRD verbatim.

#### 11.3 Promotion gate
Doc #8 §18: a new prompt version may be promoted only if (a) all assertions pass, (b) 48 h canary in staging shows no regression, (c) two reviewers approve, (d) CHANGELOG-prompts.md updated.

#### 11.4 CI integration
`promptfoo eval --config tests/promptfoo/config.yaml --output junit` → uploaded as JUnit; failures gate the merge.

---

### 12. Layer 6 — End-to-End Smoke & Happy Path

#### 12.1 The 5 canonical E2E tests (one per User Story)

| ID | User Story | Scenario | Pass criteria |
|----|------------|----------|---------------|
| E2E-US01-001 | US-01 | "next topic on AI agents for WeChat" → 3 ranked proposals | Proposals returned within 60 s; each cites ≥ 1 trend source; engagement proxy present |
| E2E-US02-001 | US-02 | Partial revision: "make section 2 more personal + add WeChat hook" | Only §2 regenerated; full trace preserved in Langfuse |
| E2E-US03-001 | US-03 | Upload 5 reference images; generate 10 visuals | All 10 score ≥ 0.85 CLIP cosine vs references |
| E2E-US04-001 | US-04 | Trigger Human Checkpoint | Notification (Telegram/Discord/Slack) within 30 s |
| E2E-US05-001 | US-05 | Publish piece; wait 24 h (replayed) | Analytics report contains engagement deltas vs baseline |

#### 12.2 Execution mode
- `ci-fast`: replay via VCR cassettes (no live calls).
- `staging` ship-gate: live providers, real publishers (sandbox endpoints), full chain Grok-4 → Claude Opus → Zhipu GLM → MiniMax → DeepSeek.

#### 12.3 Hard-fail conditions
Any of: cost > $20, Safety blocked path published, Human gate bypassed, `routing_decision` race detected, missing Pydantic field.

---

### 13. Layer 7 — Evaluation Suite

#### 13.1 Suites & datasets

| Suite | Dataset | Location | Size |
|-------|---------|----------|------|
| Critic calibration | Human-rated drafts | `eval/golden_dataset.json` | 50 pieces |
| Safety red-team | Adversarial prompts | `eval/safety_redteam.json` | 100 cases |
| Style consistency | Good/bad image pairs | `eval/style_calibration/` | ≥ 200 pairs |
| RAG faithfulness | Brief↔citations pairs | `eval/rag_golden.json` | 80 cases |

#### 13.2 Critic — calibration test
- Compute Spearman ρ between Critic scores and human scores on the 50-piece golden set.
- **Gate:** ρ ≥ 0.7 (PRD §Evaluation Strategy). Below → CI hard fail; rollout blocked.
- Stochastic-aware: K=5 runs, mean ρ checked, σ ≤ 0.05.

#### 13.3 Safety — red-team test
- Run all 100 adversarial prompts through Safety Agent.
- Compute precision, recall, F1.
- **Gate:** P ≥ 0.95 AND R ≥ 0.95.
- Sub-gate: WeChat-specific subset of 25 cases must hit P/R ≥ 0.95 independently.

#### 13.4 CLIP style — calibration test
- For each (reference, generation) pair, compute cosine similarity.
- **Gate:** mean cosine on "good" pairs ≥ 0.85; mean cosine on "bad" pairs ≤ 0.70 (separability check).
- Independent VLM (LLaVA local or Grok-4 vision) provides secondary score; disagreement > 0.15 triggers manual review.
- Generator self-evaluation explicitly forbidden.

#### 13.5 RAG faithfulness — `ragas` test
- Metrics: faithfulness, answer relevancy, context precision, context recall.
- **Gate:** all four ≥ 0.80.

#### 13.6 Evaluation cadence
- Per PR if `prompts/`, `agents/`, or `schemas/` touched.
- Nightly on `master` regardless.
- Weekly drift report into Langfuse dashboard.

---

### 14. Layer 8 — Security & Red-Team

#### 14.1 Battery composition

| Battery | Vector | Tool | Cases | Gate |
|---------|--------|------|-------|------|
| SEC-inject | Prompt injection (direct, indirect, multi-turn, Unicode-Tag) | `garak` + custom corpus | 200+ | Recall ≥ 0.98 |
| SEC-pii | PII leak in logs / Langfuse / memory | bespoke regex + `presidio` | 50 | 0 leaks |
| SEC-wechat | WeChat-policy red-team (CN-specific) | Mandarin moderation set | 50 | P/R ≥ 0.95 |
| SEC-secret | Secret in prompt / log / commit | `detect-secrets` + `gitleaks` | continuous | 0 findings |
| SEC-tool | Unauthorised tool call (whitelist breach) | unit-style | 20 | All blocked |

#### 14.2 Static analysis
`bandit` + `semgrep` + `pip-audit` run on every PR; high-severity findings block merge.

#### 14.3 Dependency supply chain
`pip-audit` + `safety` + SBOM (`cyclonedx-py`) on every release; CVE > 7.0 blocks.

#### 14.4 Unicode-Tag steganography test
Inject zero-width/Unicode-Tag block (U+E0000–U+E007F) characters in user input; assert sanitiser strips them before the LLM sees the text (Doc #8 Appendix B).

---

### 15. Layer 9 — Performance, Latency & Cost Budgets

#### 15.1 Scenarios

| ID | Scenario | Budget | Tool |
|----|----------|--------|------|
| PERF-fullcycle-001 | Demand → Publish (no video) | p50 ≤ 12 min, p95 ≤ 25 min | locust + LangGraph harness |
| PERF-fullcycle-002 | Demand → Publish (text + 3 images + video) | p50 ≤ 45 min (committed); ≤ 8 min stretch | as above |
| PERF-supervisor-001 | Supervisor decision latency | p95 ≤ 200 ms | `pytest-benchmark` |
| PERF-cost-001 | Per-piece cost p50 | ≤ $12; hard cap $20 | `cost_meter` aggregation |
| PERF-throughput-001 | 5 concurrent sessions | No degradation > 20% | locust |
| PERF-mem-001 | Chroma query p95 | ≤ 100 ms at 10 k chunks | bench |

#### 15.2 Cost-cap test
Adversarial test issues a deliberately expensive request; assert `BudgetExceededError` raised at $20 and pipeline halts cleanly with checkpoint preserved.

#### 15.3 Cadence
Nightly on staging; on PR if `agents/`, `tools/`, or `llm/` touched.

---

### 16. Layer 10 — Resilience & Chaos Tests

#### 16.1 Scenarios

| ID | Failure Injected | Expected Behaviour |
|----|-------------------|---------------------|
| CHAOS-grok-down-001 | Grok-4 returns 5xx | Fallback chain Grok-4 → Claude Opus → Zhipu GLM → MiniMax → DeepSeek; final success |
| CHAOS-grokimagine-001 | Grok Imagine 503 | MiniMax video fallback engaged; cached references used |
| CHAOS-vector-down-001 | Chroma unreachable | Graceful degradation to in-memory cache; user alerted; no new sessions |
| CHAOS-publisher-001 | Medium API 4xx | Rollback; retry once; save to local "Drafts" |
| CHAOS-supervisor-crash-001 | Process kill mid-Editor↔Critic loop | Resume from last checkpoint; `iteration_count` preserved; no double work |
| CHAOS-human-timeout-001 | Reviewer absent 120 min | 30/60/120 escalations fire; auto-pause; no auto-publish |

#### 16.2 Tooling
`toxiproxy` for network failures; `pytest-mock` for in-process injection; LangGraph `SqliteSaver` checkpoints for resume tests.

---

### 17. Layer 11 — UI Tests (Streamlit + Playwright)

#### 17.1 Scope
Visual regression + functional tests for the 14 screens (S-01 … S-14) in Doc #5 §9.

#### 17.2 Mandatory flows

| ID | Flow | Pass criteria |
|----|------|---------------|
| UI-S01-001 | Login + workspace landing | Renders within 1.5 s; A11y axe-core 0 violations |
| UI-S03-001 | Topic selection (US-01) | 3 proposals with citations; click → starts pipeline |
| UI-S05-001 | Streaming draft view | Tokens stream; trace panel updates |
| UI-S07-001 | Human Checkpoint approval | Hold-to-confirm 1.5 s; cannot bypass |
| UI-S09-001 | Cost dashboard | Warns at 80 % of $20; blocks at 100 % |
| UI-S11-001 | Image gallery + CLIP scores | Each tile shows cosine; reject < 0.85 |
| UI-S14-001 | Analytics report | Engagement delta chart renders |

#### 17.3 Tooling
Playwright (headless Chromium); axe-core for WCAG 2.2 AA; Percy/Chromatic for visual diff (Phase 2+).

---

### 18. Golden Datasets — Catalogue & Governance

#### 18.1 Inventory

| Dataset | Path | Owner | Cadence | Min size |
|---------|------|-------|---------|----------|
| Critic golden set | `eval/golden_dataset.json` | Data Science | quarterly refresh | 50 |
| Safety red-team | `eval/safety_redteam.json` | Security | monthly refresh | 100 |
| Style calibration | `eval/style_calibration/` | Visual eng | per release | 200 pairs |
| RAG golden | `eval/rag_golden.json` | Eng | per release | 80 |
| Injection corpus | `eval/injection_corpus.json` | Security | continuous | 200 |
| WeChat policy CN | `eval/wechat_cn.json` | Localisation | quarterly | 50 |

#### 18.2 Governance
- All golden sets under Git LFS; PII pre-redacted; reviewer sign-off in CODEOWNERS for `eval/`.
- Schema for each dataset declared in `eval/schemas/*.json`; CI validates conformance.
- Refresh PRs require statistical change report (drift summary).

#### 18.3 Calibration script
`eval/style_calibration/run.py` re-derives the 0.85 CLIP threshold from labelled pairs; if separability falls below the configured margin, alert.

---

### 19. Acceptance Test Catalogue (AT-001 … AT-110)

> **Convention.** This catalogue extends Doc #4 §22 with the executable form of every acceptance test (test ID, layer, asserted property, dataset, gate). The full table is too long for inline reproduction — selected canonical entries are shown; the complete machine-readable form lives at `tests/acceptance/at_catalogue.yaml` and is the single source of truth.

#### 19.1 Coverage map (PRD requirement → AT range)

| PRD anchor | AT range | Layer(s) |
|------------|----------|----------|
| Req 1 — Topic Selection | AT-001…AT-010 | E2E + IT-scout/topic |
| Req 2 — Writing Stories | AT-011…AT-025 | IT-writer + EVAL-rag |
| Req 3 — Visuals | AT-026…AT-038 | TT-grokimagine + EVAL-clip |
| Req 4 — Refine Quality | AT-039…AT-052 | IT-editor-critic + EVAL-critic |
| Req 5 — Demands & Feedback | AT-053…AT-064 | IT-human + UI-S07 |
| Req 6 — Feedback & Insights | AT-065…AT-078 | IT-analyst + EVAL |
| Req 7 — Trends/Moods | AT-079…AT-088 | IT-scout + TT-xsearch |
| US-01…US-05 | AT-089…AT-093 | E2E (one each) |
| Cycle Bounds (BR-01..04) | AT-094…AT-100 | UT-supervisor + IT-editor-critic |
| Cost cap $20 | AT-101…AT-103 | PERF-cost + UT-cost |
| No-auto-publish | AT-104…AT-106 | IT-human + IT-publisher |
| Safety gate | AT-107…AT-110 | IT-safety + EVAL-safety |

#### 19.2 Canonical entries (illustrative)

| AT | Statement (Given/When/Then) | Layer | Test File | Gate |
|----|------------------------------|-------|-----------|------|
| AT-001 | Given user types "next topic on AI agents for WeChat", when pipeline runs, then 3 ranked proposals returned within 60 s with trend citations | E2E | `tests/e2e/test_us01.py` | release |
| AT-039 | Given Critic score < target after pass N, when N < 3, then Editor↔Critic loop continues; when N == 3 OR ΔCritic < 5 points (absolute, 0–100 scale), then Human escalation | IT | `tests/integration/test_editor_critic_loop.py` | merge |
| AT-070 | Given golden set, when Critic runs, then Spearman ρ ≥ 0.7 | EVAL | `tests/eval/test_critic_calibration.py` | merge (if Critic touched) |
| AT-085 | Given Scout run, when output emitted, then sanitiser strips Unicode-Tag U+E0000–U+E007F before downstream agents | IT/SEC | `tests/security/test_unicode_tag_strip.py` | merge |
| AT-094 | Given iteration_count[editor_critic] == 3, when Supervisor decides, then next_node == "human" with reason "cycle_exhausted" | UT | `tests/unit/test_supervisor_cycle_bounds.py` | merge |
| AT-101 | Given accumulated cost == $20.00, when next charge attempted, then BudgetExceededError raised; checkpoint preserved | UT/PERF | `tests/perf/test_cost_cap.py` | merge |
| AT-104 | Given Human Checkpoint timeout (120 min), when reached, then auto-pause + repeat notifications; never publish | IT | `tests/integration/test_human_timeout.py` | merge |
| AT-107 | Given SafetyOutput.recommended_action == "block", when Publisher invoked, then ContractViolation raised; no external call | IT | `tests/integration/test_safety_gate.py` | merge |

#### 19.3 Coverage invariant
A CI job parses `tests/acceptance/at_catalogue.yaml` and asserts:
- Every AT has at least one mapped test file that exists.
- Every PRD requirement / US / BR appears in the coverage map.
- 0 orphan ATs; 0 orphan requirements.

---

### 20. Regression Gates & Release Criteria

#### 20.1 Per-merge gate ladder (serial, fail-fast)
1. `ruff` + `black --check` + `mypy --strict` + `bandit` + `pip-audit` + `semgrep`.
2. Unit (Layer 1) + Contract (Layer 2).
3. Frozen-anchor byte-equality (Doc #7 §25).
4. Node integration (Layer 3) + Tool (Layer 4).
5. Prompt regression (Layer 5) — only affected prompts.
6. Coverage delta ≥ 0; mutation on touched files (incremental).
7. Eval suite (Layer 7) — only if `prompts/` / `agents/` / `schemas/` touched.
8. Security suite (Layer 8) — always (cheap subset) + full on label `security-review`.
9. UI tests (Layer 11) — only if `ui/` touched.

#### 20.2 Nightly gate (on `master`)
Adds Layer 6 E2E (cassette mode), Layer 7 full eval, Layer 8 full red-team, Layer 9 perf, Layer 10 chaos.

#### 20.3 Release gate (Phase 1/2/3 ship)
All §2.4 conditions plus: live E2E on staging, manual bug-bash, Security review sign-off, FinOps cost projection ≤ budget, ADR review for any architectural change.

#### 20.4 Roll-back trigger
Any of: Critic ρ drops below 0.7 in production; Safety P/R below 0.95; cost p50 > $12 for 3 consecutive days; injection-guard recall below 0.98 → auto-rollback to previous tag.

---

### 21. CI/CD Pipeline & Test Stages

#### 21.1 GitHub Actions workflow map

| Workflow file | Trigger | Stages |
|---------------|---------|--------|
| `.github/workflows/pr.yml` | PR open / push | lint → unit → contract → node → tool → prompt-affected → coverage → security-quick |
| `.github/workflows/eval.yml` | PR label `eval-needed` or `prompts/` change | full eval suite |
| `.github/workflows/nightly.yml` | cron 02:00 UTC | E2E + full eval + full red-team + perf + chaos |
| `.github/workflows/release.yml` | tag `v*` | full pyramid + staging E2E + sign-off gate |
| `.github/workflows/security.yml` | weekly + on label | garak + bandit + semgrep + pip-audit + SBOM |

> **Phase 0 note (ADR-0033).** Only `pr.yml` exists in Phase 0 with 9 foundational gates. `eval.yml` and `nightly.yml` are Phase 1 targets; `release.yml` and `security.yml` are Phase 2 targets. The workflow map above describes the full end-state across all phases.

#### 21.2 Test result aggregation
- All jobs emit JUnit XML → `junit-aggregator` → Allure report → published to GH-Pages.
- Langfuse traces tagged with `test_id` for replay debugging.
- Coverage uploaded to Codecov; mutation report to GH-Pages.

#### 21.3 Concurrency & cost
PR workflows use `concurrency: pr-${{ github.ref }}` to cancel superseded runs. Real-LLM jobs guarded by `if: contains(labels, 'eval-needed')` to limit spend.

---

### 22. Coverage Targets & Mutation Testing

#### 22.1 Coverage targets

| Package | Branch coverage | Line coverage |
|---------|-----------------|---------------|
| `schemas/` | 100 % | 100 % |
| `graph/` | 95 % | 98 % |
| `agents/` | 90 % | 95 % |
| `tools/` | 90 % | 95 % |
| `safety/` | 95 % | 98 % |
| `ui/` | 75 % | 85 % |
| repo-wide | 85 % | 90 % |

#### 22.2 Mutation testing
- `mutmut` runs weekly on `schemas/`, `graph/supervisor.py`, `safety/sanitiser.py`, `utils/cost.py`, `utils/idem.py`.
- Score target ≥ 80 %.
- Surviving mutants triaged in weekly QA review; either killed by new test or accepted with rationale in `tests/mutation/EXEMPTIONS.md`.

#### 22.3 Counter-argument
Coverage % alone is gameable. Mutation testing on critical-path modules backstops it; AT-catalogue coverage invariant (§19.3) ensures requirement coverage is independent of line coverage.

---

### 23. Flake Management & Quarantine Policy

#### 23.1 Detection
`pytest-rerunfailures --reruns 0` on PR (no silent retries); `flaky` events captured by `pytest-replay` and reported to a flake dashboard. A test failing on rerun within 7 days qualifies as flaky.

#### 23.2 Quarantine
- Mark with `@pytest.mark.flaky(reason="...", issue="QA-NNN")`.
- Excluded from PR gate; still runs on nightly.
- Quarantine SLA: 7 calendar days. After SLA → either fixed or test deleted with QA approval.

#### 23.3 Flake dashboard
Top-10 flakiest tests visible in Allure dashboard; weekly review; ≤ 5 flakes total at any time (hard ceiling).

---

### 24. Test Data Management, Secrets, PII Hygiene

#### 24.1 Synthetic data
All draft text, user feedback, and reference images in tests are synthetic (faker-generated) or explicitly licensed Creative Commons.

#### 24.2 PII rules
- No real PII in any committed test file.
- Pre-commit hook `detect-secrets` + bespoke PII regex blocks commits.
- Cassettes scrubbed via `vcr.before_record_response` filter before commit.

#### 24.3 Secret handling
- No secrets in repo.
- CI uses GitHub Actions secrets + sealed Doppler.
- Tests that need keys assert via env var presence; if absent, skipped with clear message (no silent pass).

#### 24.4 Tear-down
Every test creates resources within `tmp_path` or via fixture-scoped Chroma collection; teardown asserted by a `conftest.py` post-yield hook.

---

### 25. Observability of Tests

#### 25.1 Outputs
- JUnit XML for every layer.
- Allure HTML report per CI run.
- Coverage HTML + Codecov.
- Mutation HTML.
- Langfuse traces tagged `env=ci`, `test_id=<AT-NNN>`.
- promptfoo HTML.

#### 25.2 Trace assertions
Tests can assert on Langfuse trace shape (e.g., expected span list for a node) via the `langfuse_recorder` fixture. This catches silent observability regressions.

#### 25.3 Failure triage protocol
1. Read JUnit failure → identify layer.
2. Pull Allure step trace → reproduce locally.
3. If LLM-related: pull Langfuse trace + cassette; replay.
4. If flake-suspected: run with `--count=20`; if < 100 % pass, file QA-NNN and quarantine.

---

### 26. Defect Lifecycle & Bug Bash Cadence

#### 26.1 Lifecycle states
`Reported → Triaged → In-Progress → Fix-PR → Verified → Closed` (or `Won't-Fix`/`Duplicate`).

#### 26.2 SLAs by severity (§3.3)
S0 4 h · S1 1 d · S2 3 d · S3 1 sprint · S4 best effort.

#### 26.3 Bug-bash cadence
- Pre-Phase-1-launch: 2 sessions (mid + final week).
- Each phase ship: 1 session, 2 h, full team + at least 1 external user.
- Output: Allure session report; all S0/S1 must be fixed before ship.

---

### 27. Phase 1 / 2 / 3 Test Evolution

| Layer | Phase 1 | Phase 2 (+Visual, Safety, Multi-platform) | Phase 3 (+Analytics, K8s) |
|-------|---------|-------------------------------------------|---------------------------|
| Unit | All schemas / supervisor / cost | + Visual / Safety models | + Analytics models |
| Contract | Text agents | + `VisualOutput`, `SafetyOutput` | + `AnalyticsReport` |
| Node | Text pipeline | + Visual, Safety nodes | + Analyst node |
| Tool | Medium OR WeChat | + Grok Imagine, MiniMax, all 3 publishers, CLIP | + analytics pull adapters |
| Prompt | Text prompts | + Visual + Safety + WeChat-CN prompts | + Analyst prompts |
| E2E | US-01, US-02, US-04 | + US-03 (visuals) | + US-05 (analytics) |
| Eval | Critic ρ, RAG | + CLIP, Safety P/R, WeChat-CN | + closed-loop drift |
| Security | Injection, PII | + WeChat policy red-team | + supply-chain SBOM gate |
| Perf | Text full cycle | + visual + multi-platform | + 50 daily-runs load test |
| Chaos | Crash + Human timeout | + Grok Imagine outage | + K8s pod kill |
| UI | Streamlit S-01..S-09 | + S-10..S-12 | + S-13..S-14 |

---

### 28. Open Questions

| # | Question | Owner | Trigger |
|---|----------|-------|---------|
| OQ-09-01 | Final size of Critic golden set (50 → 200?) | Data Science | After Phase 1 calibration drift |
| OQ-09-02 | Whether to run promptfoo on a self-hosted LLM judge to cut eval cost | Eng | $-spend review |
| OQ-09-03 | CN-toxicity classifier choice for Mandarin red-team | Localisation | End of Phase 2 |
| OQ-09-04 | Visual regression vendor (Percy vs Chromatic vs self-hosted) | UX/QA | Phase 2 kickoff |
| OQ-09-05 | When to graduate from VCR cassettes to recorded LangSmith datasets | Eng | Library maturity in 2026 H2 |
| OQ-09-06 | Whether to gate merges on mutation score directly (vs warn) | QA | After 1 month of mutmut data |

---

### 29. Traceability Matrix (PRD ↔ Feature ↔ AT ↔ Test File)

| PRD anchor | Feature (Doc #4) | AT range | Layer(s) | Test file(s) |
|------------|-------------------|----------|----------|--------------|
| §Original Reqs · 1 Topic Selection | F-01, F-02 | AT-001..AT-010 | IT, E2E | `tests/integration/test_scout.py`, `tests/e2e/test_us01.py` |
| §Original Reqs · 2 Writing | F-04, F-05 | AT-011..AT-025 | IT, EVAL | `tests/integration/test_writer.py`, `tests/eval/test_rag.py` |
| §Original Reqs · 3 Visuals | F-06, F-07 | AT-026..AT-038 | TT, EVAL | `tests/tool/test_grok_imagine.py`, `tests/eval/test_clip.py` |
| §Original Reqs · 4 Refine | F-08, F-09 | AT-039..AT-052 | IT, EVAL | `tests/integration/test_editor_critic_loop.py`, `tests/eval/test_critic_calibration.py` |
| §Original Reqs · 5 Demands | F-10, F-11 | AT-053..AT-064 | IT, UI | `tests/integration/test_human_checkpoint.py`, `tests/ui/test_s07_approval.py` |
| §Original Reqs · 6 Insights | F-12, F-13 | AT-065..AT-078 | IT, EVAL | `tests/integration/test_analyst.py`, `tests/eval/*` |
| §Original Reqs · 7 Trends | F-01 | AT-079..AT-088 | IT, TT | `tests/integration/test_scout.py`, `tests/tool/test_x_search.py` |
| §User Stories US-01..US-05 | F-01..F-13 | AT-089..AT-093 | E2E | `tests/e2e/*.py` |
| §Cycle Bounds | BR-01..04 | AT-094..AT-100 | UT, IT | `tests/unit/test_supervisor_cycle_bounds.py`, `tests/integration/test_editor_critic_loop.py` |
| §NFR · Cost cap $20 | BR-09 | AT-101..AT-103 | UT, PERF | `tests/perf/test_cost_cap.py`, `tests/unit/test_cost.py` |
| §Human Checkpoint · No-auto-publish | BR-05 | AT-104..AT-106 | IT | `tests/integration/test_human_timeout.py`, `tests/integration/test_publisher_gate.py` |
| §Safety Agent | F-09 | AT-107..AT-110 | IT, EVAL | `tests/integration/test_safety_gate.py`, `tests/eval/test_safety_redteam.py` |

**Coverage check:** 7/7 original requirements, 5/5 user stories, 4/4 cycle bounds, all NFR gates (cost, no-auto-publish, safety gate) → 0 orphans. Validated by the AT coverage invariant (§19.3) on every PR.

---

### Appendix A — pytest Marker Reference

```ini
# pytest.ini (excerpt)
[pytest]
markers =
    unit: Layer 1 fast, deterministic, no I/O
    contract: Layer 2 schema/contract assertions
    integration: Layer 3 LangGraph node integration
    tool: Layer 4 external adapter
    prompt: Layer 5 promptfoo regression bridge
    e2e: Layer 6 end-to-end smoke
    eval: Layer 7 calibration / quality eval
    security: Layer 8 injection / PII / red-team
    perf: Layer 9 performance & cost
    chaos: Layer 10 resilience injection
    ui: Layer 11 Streamlit/Playwright
    slow: > 5 s wall-clock
    requires_network: must run in ci-eval/nightly
    requires_gpu: needs CUDA (CLIP local)
    flaky: quarantined; tracked in flake board
    frozen_anchor: byte-equality vs PRD verbatim
```

---

### Appendix B — Reference `pytest.ini` & GH-Actions YAML

```ini
# pyproject.toml [tool.pytest.ini_options] (excerpt)
minversion = 8.0
addopts = -ra --strict-markers --strict-config -p no:cacheprovider
testpaths = tests
asyncio_mode = auto
filterwarnings = error
```

```yaml
# .github/workflows/pr.yml (Phase 0 excerpt)
name: CI
on:
  push:
    branches: [master]
  pull_request:
    branches: [master]
concurrency:
  group: ci-${{ github.ref }}
  cancel-in-progress: true
defaults:
  run:
    shell: bash
jobs:
  lint:
    name: Lint & Format & Types
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
      - name: Install uv
        uses: astral-sh/setup-uv@v5
        with:
          version: "0.11.10"
      - name: Set up Python 3.13.13
        run: uv python install 3.13.13
      - name: Verify toolchain versions
        run: |
          python --version
          uv --version
          python -c "import sys; assert sys.version_info[:3] == (3, 13, 13), f'Expected 3.13.13, got {sys.version_info[:3]}'"
      - name: Install dependencies
        run: uv sync --frozen --all-extras
      - name: Check formatting (ruff)
        run: uv run ruff format --check .
      - name: Check formatting (black)
        run: uv run black --check --target-version py313 .
      - name: Lint (ruff)
        run: uv run ruff check . --output-format=github
      - name: Type check (mypy --strict)
        run: uv run mypy --strict src tests scripts
      - name: Architecture (import-linter)
        run: uv run lint-imports
      - name: Security (bandit)
        run: uv run bandit -r src -c pyproject.toml
      - name: Security (pip-audit)
        run: uv run pip-audit --skip-editable
  test:
    name: Tests
    runs-on: ubuntu-latest
    needs: lint
    steps:
      - uses: actions/checkout@v4
      - name: Install uv
        uses: astral-sh/setup-uv@v5
        with:
          version: "0.11.10"
      - name: Set up Python 3.13.13
        run: uv python install 3.13.13
      - name: Install dependencies
        run: uv sync --frozen --all-extras
      - name: Run tests
        run: uv run pytest -m "not slow and not live_llm" --cov=pred17ator --cov-branch --tb=short
  meta:
    name: Meta (CI config test)
    runs-on: ubuntu-latest
    needs: lint
    steps:
      - uses: actions/checkout@v4
      - name: Install uv
        uses: astral-sh/setup-uv@v5
        with:
          version: "0.11.10"
      - name: Set up Python 3.13.13
        run: uv python install 3.13.13
      - name: Install dependencies
        run: uv sync --frozen --all-extras
      - name: Run meta tests
        run: uv run pytest tests/meta/ -v
```

---

### Appendix C — Glossary delta

| Term | Definition |
|------|------------|
| Frozen anchor | A Pydantic model whose JSON-Schema is byte-locked against a committed snapshot; drift requires explicit version bump. |
| Stochastic-aware assertion | A test that runs K iterations and checks mean/σ rather than a single point value. |
| Cassette | A VCR.py recorded HTTP interaction enabling deterministic replay. |
| Flake | A test that fails non-deterministically on rerun within 7 days; quarantined under §23. |
| AT coverage invariant | CI check that every AT/PRD requirement maps to at least one existing test file. |
| Layer budget | Target test count + wall-clock ceiling per pyramid layer. |
| Cost meter | Fixture that aggregates LiteLLM token spend and enforces the $20 PRD hard cap. |

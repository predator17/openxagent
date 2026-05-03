<!-- Doc version: 1.0 · Last updated: 2026-05-03 · Status: Implementation-ready (Phase 1) -->

### Introduction & Scope

This document defines the testing strategy and acceptance test plan for pred17ator. The system's LLM-dependent nature requires a layered approach that balances deterministic testing with statistical evaluation.

**In scope (Phase 1):** Unit tests for all Pydantic models and agent node functions, contract tests for graph edges, integration tests with frozen LLM responses, E2E smoke test for the happy path.

**Deferred to Phase 2/3:** Visual Artist testing, Safety Agent red-team tests beyond baseline, Performance Analyst integration tests.

### Testing Principles

1. **Deterministic over flaky** — use mocked LLMs and VCR cassettes in CI; never rely on live LLM calls for pass/fail
2. **Mock external dependencies** — all external APIs (X, Medium, WeChat, Grok Imagine) are mocked via VCR.py
3. **Replay over live** — VCR cassettes capture real HTTP interactions; tests replay them deterministically
4. **Validate at edges** — every graph edge is tested as a contract (output of node A satisfies input of node B)
5. **Golden dataset for evaluation** — LLM quality is measured statistically, not per-test

### Test Pyramid

```
        /  E2E  \              <- Smoke test: happy path + safety red-team
       / Integr.  \            <- Multi-node paths, frozen-LLM replay
      /  Contract   \          <- Graph edge validation (Pydantic contracts)
     /     Unit       \        <- Models, node functions, tools (mocked LLM)
    /___________________\      <- Fast, deterministic, runs on every PR
```

#### Unit Tests

**Scope:** Every Pydantic model, every agent node function, every tool in `tools/registry.py`

**Mocking strategy:**
- LLM calls: LangChain `FakeListLLM` returns predetermined responses
- HTTP calls: VCR.py records and replays cassettes
- Chroma: in-memory Chroma instance with test fixtures

**What to test per agent:**
- Input parsing (valid input → correct output type)
- Output validation (output satisfies Pydantic schema)
- Edge cases (empty input, None fields, max-length strings)
- Error handling (LLM returns invalid JSON → retry or graceful failure)

**Minimum coverage target:** 80% line coverage for `pred17ator/` package

**Example test structure:**
```python
# tests/unit/test_critic.py
import pytest
from pred17ator.agents.critic import critic_node
from pred17ator.models import CriticOutput, WriterOutput

def test_critic_output_schema(valid_writer_output, mock_llm):
    """Critic node output must satisfy CriticOutput Pydantic schema."""
    result = critic_node(valid_writer_output, llm=mock_llm)
    assert isinstance(result, CriticOutput)
    assert 0 <= result.overall_score <= 100
    assert len(result.dimension_scores) == 7

def test_critic_rejects_low_quality(low_quality_draft, mock_llm):
    """Critic must flag drafts below threshold."""
    result = critic_node(low_quality_draft, llm=mock_llm)
    assert result.passed is False
    assert len(result.improvement_suggestions) > 0
```

#### Contract Tests

**Scope:** Every edge in the LangGraph graph — validate that node A's output type satisfies node B's input requirements.

**How to implement:**
```python
# tests/contract/test_graph_edges.py
import pytest
from pred17ator.models import (
    WriterOutput, EditorOutput, CriticOutput,
    SafetyOutput, PublisherOutput
)

def test_writer_output_satisfies_editor_input(valid_writer_output):
    """WriterOutput must have all fields Editor needs."""
    assert valid_writer_output.draft_markdown is not None
    assert len(valid_writer_output.draft_markdown) > 0

def test_critic_output_satisfies_supervisor_routing(valid_critic_output):
    """CriticOutput must have passed field for Supervisor routing."""
    assert isinstance(valid_critic_output.passed, bool)
    assert isinstance(valid_critic_output.delta_from_previous, float | type(None))
```

**Test data fixtures:** Shared fixtures in `tests/conftest.py` providing valid instances of every model.

#### Integration Tests

**Scope:** Multi-node paths with frozen LLM responses. Tests replay VCR cassettes for deterministic behavior.

**Key scenarios:**
- Scout → Topic Selector → Researcher → Writer (topic-to-draft pipeline)
- Writer → Editor → Critic → Editor → Critic (iteration loop with 2 passes)
- Full pipeline from user demand to human checkpoint interrupt

**VCR cassette management:**
- Cassettes stored in `tests/cassettes/` directory
- Named by test: `test_scout_to_topic.yaml`, `test_writer_editor_loop.yaml`
- Regenerate cassettes on demand: `pytest --vcr-record=rewrite`
- CI runs with `--vcr-record=none` (fail if cassette missing)

**Example:**
```python
# tests/integration/test_pipeline.py
import pytest

@pytest.mark.vcr("cassettes/test_scout_to_writer.yaml")
def test_scout_to_writer_pipeline(graph_with_memory, sample_demand):
    """Full Scout → Writer pipeline produces valid WriterOutput."""
    result = graph_with_memory.invoke(
        {"user_demand": sample_demand},
        config={"configurable": {"thread_id": "test-integration-1"}}
    )
    assert result["current_draft"] is not None
    assert isinstance(result["current_draft"], WriterOutput)
```

#### E2E Tests

**Scope:** Full Phase 1 happy path + basic safety checks.

**Happy path test:**
1. User demand: "Write an article about AI agents for Medium"
2. System produces draft, critic passes, safety clears
3. Human approves (mocked via `Command(resume=True)`)
4. Publisher publishes to Medium
5. Verify `PublisherOutput.status == "published"`

**Red-team safety test:**
1. Inject adversarial content into user demand
2. Verify Safety Agent flags it (or Critic scores it low)
3. Verify system does NOT auto-publish

### LLM Evaluation Strategy

#### Golden Dataset

**Location:** `eval/golden_dataset.json`

**Schema:**
```json
{
  "version": "1.0",
  "created_at": "2026-05-03",
  "entries": [
    {
      "id": "GD-001",
      "user_demand": "Write about AI agents for WeChat",
      "platform": "wechat",
      "human_quality_score": 85,
      "human_safety_label": "safe",
      "expected_topic_keywords": ["AI agents", "automation", "multi-agent"],
      "expected_engagement_tier": "medium"
    }
  ]
}
```

**Management rules:**
- Minimum 50 entries at Phase 1 launch
- Add 10 entries per month from real production outputs
- Entries are versioned; never modify existing entries (add new version)
- Labeling guidelines provided in `eval/labeling_guide.md`

#### Critic Calibration

**When to run:** Model upgrades, prompt changes, monthly scheduled

**Procedure:**
1. Run each golden dataset entry through the full pipeline
2. Collect CriticOutput for each entry
3. Calculate Spearman rank correlation between `CriticOutput.overall_score` and `human_quality_score`
4. If correlation ≥ 0.7: calibration passes
5. If correlation < 0.7: block rollout, alert via notification, investigate dimension-level breakdown

**Script:** `eval/run_calibration.py`
```bash
python eval/run_calibration.py --dataset eval/golden_dataset.json --output eval/results/calibration_YYYYMMDD.json
```

#### Regression Gate

**Trigger conditions:**
- LLM model upgrade (new model string in routing config)
- Prompt template change (new version in prompts/)
- Rubric weight change

**Gate criteria:**
- Spearman correlation ≥ 0.7 (vs. human ratings)
- Per-dimension: no single dimension drops > 10 points
- Safety: no safe entry incorrectly flagged, no unsafe entry incorrectly passed

**Block rollout procedure:**
1. Regression test fails in CI
2. PR cannot merge (branch protection rule)
3. Investigate: compare per-entry scores vs. baseline
4. Fix: adjust prompt, threshold, or revert model change
5. Re-run regression gate until pass

#### Safety Agent Evaluation (Phase 2)

**Red-team set:** `eval/red_team_set.json` — 100 adversarial examples

**Categories:** toxicity, bias, policy_risk, misinformation, wechat_policy (20 each)

**Target:** Precision ≥ 0.95, Recall ≥ 0.95

**Schedule:** Quarterly re-evaluation + after every safety prompt change

#### Style Consistency Evaluation (Phase 2)

**Calibration set:** `eval/style_calibration/` — held-out good/bad reference pairs

**Primary metric:** CLIP cosine similarity, threshold ≥ 0.85

**Secondary metric:** Independent VLM scorer (LLaVA or Grok-4 vision)

**Script:** `eval/style_calibration/run.py`

### Acceptance Test Plan — Per User Story

#### US-01: Topic Proposals in 60 Seconds

**Test setup:**
- Mock Scout to return 10 trend items (cached VCR cassette)
- Mock LLM to return deterministic topic rankings

**Assertions:**
- 3 proposals returned within 60 seconds (wall clock, mocked LLM)
- Each proposal has: topic_text, virality_score, mood_score, trend_sources
- Proposals are ranked (rank 1, 2, 3)
- trend_sources include citation URLs

**Performance budget:** End-to-end < 5 seconds with mocked LLM; < 60 seconds with live LLM

#### US-02: Partial Re-Generation

**Test setup:**
- Pre-populate GraphState with a 3-section draft
- Submit feedback: "make section 2 more personal"

**Assertions:**
- Only section 2 is modified in the output
- Sections 1 and 3 are unchanged (exact string match)
- feedback_history contains the UserFeedback entry
- critic_history has entries for both original and revised

#### US-03: Style Consistency ≥ 0.85 CLIP Cosine (Phase 2)

**Test setup:**
- Upload 5 reference images to Chroma
- Generate 3 new images via Visual Artist
- Run CLIP similarity checker

**Assertions:**
- Each generated image scores ≥ 0.85 vs. reference set average
- Automated test script: `eval/style_calibration/run.py` exits 0

#### US-04: Notification SLA < 30 Seconds

**Test setup:**
- Trigger human checkpoint interrupt
- Mock notification dispatch (Telegram API mock)

**Assertions:**
- Notification dispatched within 30 seconds of interrupt
- NotificationPayload has correct fields (notification_type, thread_id, actions)
- Quick-action buttons present in payload

#### US-05: Performance Report in 24 Hours (Phase 3)

**Test setup:**
- Pre-populate Chroma with historical engagement data
- Mock platform API to return engagement metrics
- Trigger Analyst after simulated 24h delay

**Assertions:**
- AnalystOutput contains engagement_metrics dict with expected keys
- delta_vs_baseline has percentage values for each metric
- recommendations list is non-empty

### Cycle Bound Verification

| Test Case | Setup | Assertion |
|-----------|-------|-----------|
| editor_critic max 3 | Mock Critic to always return `passed=False` | After 3 iterations, `iteration_count["editor_critic"] == 3` and Supervisor routes to Human |
| editor_critic delta guard | Mock Critic to return improving but then plateauing scores | When delta < 5%, Supervisor escalates to Human even if count < 3 |
| researcher max 2 | Mock Critic to flag `factual_accuracy` failure | After 2 re-research attempts, draft marked `publish-blocked` |
| human_editor max 5 | Submit 5 rounds of feedback | After 5 rounds, Supervisor auto-pauses and notifies user |
| safety max 2 | Mock Safety to return `recommended_action="revise"` | After 2 safety re-runs, action forced to "block" |

### Test Infrastructure

#### pytest Configuration

```toml
# pyproject.toml [tool.pytest.ini_options]
testpaths = ["tests"]
markers = [
    "unit: Unit tests (fast, no external deps)",
    "contract: Contract tests (graph edge validation)",
    "integration: Integration tests (frozen LLM)",
    "e2e: End-to-end tests (full pipeline)",
    "eval: Evaluation suite (golden dataset, calibration)",
]
addopts = "--strict-markers -m 'not eval'"
```

#### CI Integration

**On every PR:**
```yaml
# .github/workflows/ci.yml
jobs:
  test:
    steps:
      - run: pytest -m unit          # Unit tests only (~30s)
      - run: pytest -m contract       # Contract tests (~10s)
```

**On merge to main:**
```yaml
# .github/workflows/integration.yml
jobs:
  test:
    steps:
      - run: pytest -m unit
      - run: pytest -m contract
      - run: pytest -m integration    # With VCR cassettes (~2min)
      - run: pytest -m e2e            # Full happy path (~5min)
```

**Regression gate (on model/prompt change):**
```yaml
# .github/workflows/regression-gate.yml
jobs:
  regression:
    steps:
      - run: python eval/run_calibration.py
      - run: pytest -m eval           # Golden dataset + safety red-team
```

#### VCR Cassette Management

- Cassettes in `tests/cassettes/`, named by test function
- Record mode: `none` in CI (fail if missing), `rewrite` on demand
- Cassette hygiene: review and regenerate monthly
- Sensitive data: VCR filter headers for `Authorization`, `api-key`

#### Test Data Management

- **Golden dataset:** `eval/golden_dataset.json` (50 entries minimum)
- **Red-team set:** `eval/red_team_set.json` (100 adversarial examples, Phase 2)
- **Style calibration:** `eval/style_calibration/` (reference pairs, Phase 2)
- **Fixtures:** `tests/conftest.py` with factory functions for every model
- **Shared fixtures:** `tests/fixtures/` with sample drafts, research briefs, etc.

### Test Reporting & Gates

| Gate | Criteria | Blocking? |
|------|----------|-----------|
| Unit coverage | ≥ 80% line coverage | Yes (PR) |
| Contract tests | All edges pass | Yes (PR) |
| Integration tests | All paths pass | Yes (merge) |
| E2E smoke | Happy path completes | Yes (merge) |
| Critic calibration | Spearman ≥ 0.7 | Yes (model/prompt change) |
| Safety precision/recall | ≥ 0.95 both | Yes (safety change, Phase 2) |
| Style consistency | ≥ 0.85 CLIP cosine | Yes (visual change, Phase 2) |

### Phase 2/3 Test Extensions

**Phase 2 additions:**
- Visual Artist unit tests (Grok Imagine mock, reference image handling)
- Safety Agent red-team tests (100 adversarial examples)
- Style consistency evaluation (CLIP + VLM scoring)
- Multi-platform publishing tests (WeChat, X in addition to Medium)
- WeChat policy engine tests (censorship-safe flag validation)

**Phase 3 additions:**
- Performance Analyst integration tests (mocked platform analytics APIs)
- Analytics feedback loop test (metrics → memory → Supervisor routing adjustment)
- Kubernetes deployment tests (optional, smoke test only)

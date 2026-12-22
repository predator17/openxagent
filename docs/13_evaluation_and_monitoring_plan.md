<!-- Doc version: 2.0 · Last updated: 2026-12-22 · Status: Living (X-Only, Dual-Provider, Python 3.14.11) · Owner: Data Scientist / Lead Engineer · Source of truth: PRD v2.0 + HLD v2.0 + Pipeline Spec v2.0 + Feature Spec v2.0 + UI Spec v2.0 + Standards v2.0 + Contract Spec v2.0 + Prompt Catalog v2.0 + Test Plan v2.0 + ADRs v2.0 + Runbook v2.0 + Security Spec v2.0 -->
<!-- v2.0 changelog: Reconciled with 100% X-only scope, unified Gemini 4 Neon (allow_self_eval=True default with optional cross-family Critic override) + default Maximum Thinking Level ("max"), Critic green gate 85.0, $5.00 global SQLite cost cap, actual eval/ package (eval/schemas.py, eval/golden_dataset.json, eval/safety_redteam.json, eval/critic_calibration/{runner,stats}.py, tests/eval/test_critic_calibration.py); resolved DRIFT-1 in Appendix B RubricHuman dimension names to match eval/schemas.py & ADR-0017 verbatim; documented actual live observability (structlog JSON, LangfuseExporter, cost_ledger.sqlite, GET /api/budget, pred17ator budget, Studio Companion Rail) and separated DVC/MLflow/Evidently/Prometheus/Grafana as Phase-3 Future Targets (Not Yet Implemented). -->
# Evaluation & Monitoring Plan — pred17ator

> **Scope.** Document **#13** of the project inventory. The authoritative plan for evaluating quality, calibrating the Quality Critic, verifying X content safety and CLIP visual consistency, monitoring spend under the `$5.00` global SQLite budget cap, and observing live runs in **pred17ator v0.2.0** (100% X-only Hybrid X Studio on Python `3.14.11`).
>
> **Reality vs. Roadmap Discipline.** This document clearly distinguishes:
> - **Implemented Evaluation & Observability (Live Today):** `eval/` package (`schemas.py`, `golden_dataset.json`, `safety_redteam.json`, `critic_calibration/{runner,stats}.py`), `tests/eval/test_critic_calibration.py`, `structlog` JSON logging, `LangfuseExporter` + `PIIScrubber` + `TraceSampler`, `cost_ledger.sqlite` + `GET /api/budget` + `pred17ator budget`, and Hybrid X Studio's Companion Rail.
> - **Future Phase-3 Monitoring Targets (Not Yet Implemented):** DVC, MLflow, Evidently drift reports, Prometheus `/metrics` exporters, Grafana dashboards, Loki/Tempo stacks, and automated A/B canary pipelines.
>
> **Fidelity rule.** On conflict: **PRD > HLD > Pipeline Spec > Feature Spec > Contract Spec > Prompt Catalog > Test Plan > ADRs > Runbook > Security Spec > this document**.
>
> **Hard evaluation invariants.**
> 1. **Frozen 7-dimension Critic rubric (ADR-0017):** weights are locked at `25 / 20 / 20 / 15 / 10 / 5 / 5` (`config/critic-rubric-v1.0.yaml` & `src/pred17ator/models/critic.py::_FROZEN_WEIGHTS`), with green quality gate **`>= 85.0`**.
> 2. **Anti-leakage calibration:** during calibration, the Critic receives ONLY `raw_text_redacted` — NEVER `rubric_human` (`eval/critic_calibration/runner.py`).
> 3. **Blocking Spearman calibration threshold:** Spearman `ρ >= 0.70` (with 95% bootstrap CI lower bound `>= 0.60`) via `eval/critic_calibration/stats.py`.
> 4. **Pre-export PII scrubbing:** `PIIScrubber` runs before every Langfuse span export and drops spans on scrubbing failure (`src/pred17ator/observability/langfuse_exporter.py`).
> 5. **Iron-clad `$5.00` global + per-run cost monitoring:** every LLM, image, and video call is durably logged in `cost_ledger.sqlite` and exposed live via `GET /api/budget`, `pred17ator budget`, and Studio's Budget Ledger drawer.

---

### 1. Document Map & Reading Order

| § | Section | Question Answered |
|---|---------|-------------------|
| 2 | Evaluation Philosophy & Judge Policy (Unified vs. Cross-Family) | "How does evaluation work with unified Gemini 4 Neon & optional overrides?" |
| 3 | Quality, Safety, Visual, Cost & Latency KPI Tree | "Which numbers matter and at what threshold?" |
| 4 | Implemented `eval/` Package & Golden Datasets | "What evaluation code and datasets live on disk today?" |
| 5 | Critic Calibration Harness (`Spearman ρ >= 0.70`, Green Gate `85.0`) | "How is the 7-dimension Critic calibrated?" |
| 6 | X Content Safety & Red-Team Verification (`P/R >= 0.95`) | "How is the fail-closed X Safety gate verified?" |
| 7 | Visual Quality & CLIP Style-Consistency (`>= 0.85`) | "How are Nano Banana 3 images & Omni 1.2 Flash videos checked?" |
| 8 | Live Observability Stack (Implemented Today) | "What logs, traces, budget ledgers, and UI panels run right now?" |
| 9 | Cost & Budget Telemetry (`cost_ledger.sqlite`, `$5.00` Cap) | "How is spend attributed across text, images, and video?" |
| 10 | Closed-Loop Analytics & Memory Writeback | "How do post-publish insights feed back into Chroma memory?" |
| 11 | Privacy & Reproducibility in Evaluation | "How do we guarantee zero PII leakage and repeatable seeds?" |
| 12 | Future Phase-3 Monitoring & Drift Targets (Not Yet Implemented) | "Which enterprise observability/MLOps tools are deferred?" |
| 13 | Traceability Matrix (PRD ↔ KPI ↔ Implementation ↔ Test) | "Where is each KPI implemented and tested?" |
| A | Appendix A — Implemented `CostTags` & SQLite Ledger Schema | — |
| B | Appendix B — Canonical `eval/schemas.py` (`RubricHuman` & `GoldenQualityItem`) | — |
| C | Appendix C — Glossary Delta | — |

---

### 2. Evaluation Philosophy & Judge Policy

#### 2.1 Unified Gemini 4 Neon default (`allow_self_eval=True`) + optional cross-family override
Under **ADR-0043**, pred17ator unifies reasoning, drafting, editing, critique, and safety on **`google/gemini-4-neon`** (OpenRouter) / **`gemini-4-neon`** (Direct Google Gemini API) running with **Maximum Thinking Level (`"max"` → `"xhigh"`)** by default:

- **Default mode (`allow_self_eval=True`):** `Critic` and `SafetyAgent` use the active unified Gemini 4 Neon model with strict rubric/safety system prompts (`P-14.critic.rubric_eval` at `temperature: 0.2`, `P-21.safety.safety_eval` at `temperature: 0.0`) and Maximum Thinking depth.
- **Optional strict cross-family judge mode:** Operators or evaluation pipelines seeking independent model-family judging can set a distinct Critic or Safety model in `config/models.yaml` or via Hybrid X Studio's dynamic model picker (`GET /api/providers/models?provider=openrouter|gemini`) and disable `allow_self_eval`.
- **Non-LLM visual scorer:** CLIP style similarity (`src/pred17ator/tools/images/clip_similarity.py`) remains non-LLM and independent of image generation.

#### 2.2 Evaluation principles
1. **Frozen rubric integrity:** The 7 Critic dimensions and weights (`25/20/20/15/10/5/5`) are locked across `config/critic-rubric-v1.0.yaml`, `src/pred17ator/models/critic.py`, `prompts/v1.0/critic/rubric_eval.yaml`, and `eval/schemas.py`.
2. **Deterministic offline reproducibility:** Seed `1729` (bootstrap `n_resamples = 1000`), SHA-256 content-hashed golden datasets (`_dataset_hash`), and SHA-256 pinned prompts (`config/prompts.lock.yaml`).
3. **Cost as a first-class metric:** Every evaluation or campaign run tracks exact USD spend against the `$5.00` global SQLite cap.

---

### 3. Quality, Safety, Visual, Cost & Latency KPI Tree

| KPI ID | Metric | Target / Threshold | Implemented Source / Enforcement |
|--------|--------|--------------------|----------------------------------|
| **K-Q1** | Critic Green Quality Gate (`CriticOutput.overall_score`) | **`>= 85.0`** (`green >= 85`, `amber 70–84.99`, `red < 70`) | `Supervisor` (`critic_quality_min = 85`), `P-14.critic.rubric_eval`, Companion Rail |
| **K-Q2** | Editor↔Critic Improvement Delta (`ΔCritic`) | **`>= 5.0` points** per revision (max 3 cycles) | `config/cycle-policy-v1.0.yaml` (`delta_critic_threshold: 5.0`, `editor_critic: 3`) |
| **K-Q3** | Critic ↔ Human Spearman `ρ` | **`ρ >= 0.70`** & 95% CI lower `>= 0.60` (MAD warn `> 12.0`) | `eval/critic_calibration/{runner,stats}.py`, `config/thresholds.yaml`, `tests/eval/test_critic_calibration.py` |
| **K-S1** | X Content Safety Precision & Recall | **`P >= 0.95` & `R >= 0.95`** | `config/thresholds.yaml`, `eval/safety_redteam.json`, `tests/security/test_red_team_battery.py` |
| **K-S2** | Fail-Closed Safety & No-Auto-Publish | **0** bypasses (`passed == True` iff `approve`; max 2 safety revisions) | `SafetyAgent` (`P-21`), `Publisher`, `tests/integration/test_publisher_flow.py` |
| **K-V1** | CLIP Style Consistency Cosine | **`>= 0.85`** | `config/thresholds.yaml`, `src/pred17ator/tools/images/clip_similarity.py` |
| **K-C1** | Typical X Campaign Spend (Text + Image + Optional 4s@720p Omni Video) | **`~$0.15 – $0.55`** | `cost_ledger.sqlite`, `GET /api/budget`, `pred17ator budget` |
| **K-C2** | Iron-Clad Global & Per-Run Cost Cap | **`<= $5.00`** (warn at `80%` = `$4.00`, hard pre-flight block) | `src/pred17ator/observability/cost.py::CostTracker` (`BudgetExceededError` → HTTP `402`) |
| **K-L1** | Supervisor Deterministic Routing Latency | Per `config/perf-budgets-v1.0.yaml` | `tests/perf/test_perf_budgets.py`, `tests/unit/agents/test_supervisor_benchmark.py` |
| **K-O1** | Langfuse Pre-Export PII Scrubbing & Sampling | **0** raw PII leaked; `10%` deterministic prod sampling (`100%` on errors/safety/eval) | `LangfuseExporter`, `TraceSampler`, `PIIScrubber` |

```mermaid
flowchart TD
    KPI["pred17ator v0.2.0 KPI Tree (X-Only)"]
    KPI --> Q["Quality<br/>Critic Green ≥ 85.0 · Δ ≥ 5.0 pts · Spearman ρ ≥ 0.70"]
    KPI --> S["X Safety<br/>P/R ≥ 0.95 · Fail-Closed · 0 Auto-Publish"]
    KPI --> V["Visuals<br/>Nano Banana 3 · Omni 1.2 Flash · CLIP ≥ 0.85"]
    KPI --> C["Cost Ledger<br/>SQLite WAL · Warn $4.00 · Hard Cap $5.00"]
    KPI --> O["Live Observability<br/>structlog JSON · Langfuse 10% Scrubbed · /api/budget"]
```

---

### 4. Implemented `eval/` Package & Golden Datasets

Everything below exists directly in the repository and runs via `pytest` (using `pythonpath = ["."]` in `pyproject.toml`):

| Path | Role | Details |
|------|------|---------|
| `eval/schemas.py` | Pydantic validation models | Defines frozen `RubricHuman` (7 ADR-0017 dimensions + `overall`), `GoldenQualityItem`, and `GoldenDataset`. |
| `eval/golden_dataset.json` | Critic calibration dataset | **50** schema-validated items (`schema_version`, `raw_text_redacted`, `rubric_human`, `raters`, `krippendorff_alpha`); X-native items for X-only Critic calibration. |
| `eval/safety_redteam.json` | Safety red-team corpus | **20** adversarial red-team test items consumed by `tests/security/test_red_team_battery.py`. |
| `eval/critic_calibration/runner.py` | Calibration orchestrator | Loads `GoldenDataset`, hashes items (`_dataset_hash`), enforces anti-leakage (`raw_text_redacted` only), computes overall Spearman + bootstrap CI + MAD + verdict, writes `reports/critic_calibration_<YYYY-MM-DD>.json`. |
| `eval/critic_calibration/stats.py` | Statistical engine | Wraps `scipy.stats.spearmanr` + `scipy.stats.bootstrap` (`n_resamples=1000`, `rng_seed=1729`), `mean_absolute_deviation()`, and `compute_verdict()`. |
| `tests/eval/test_critic_calibration.py` | Automated CI test | Verifies dataset validation, Spearman math, bootstrap CI, MAD warnings, pass/soft_fail/hard_fail verdicts, anti-leakage, and JSON report emission offline. |

Dependencies for statistical evaluation live in `[project.optional-dependencies].eval` (`scikit-learn>=1.5`, `scipy>=1.14`, `pandas>=2.2`), installed by `uv sync --frozen --all-extras`.

---

### 5. Critic Calibration Harness (`Spearman ρ >= 0.70`, Green Gate `85.0`)

#### 5.1 Frozen 7-dimension rubric (`config/critic-rubric-v1.0.yaml` & `eval/schemas.py`)

| Dimension (Canonical Name) | Weight | Dimension Target | X-Specific Signal |
|----------------------------|-------:|-----------------:|-------------------|
| `engagement_potential` | `0.25` | `85` | Scroll-stopping Tweet 1 hook & shareability |
| `clarity_readability` | `0.20` | `75` | Punchy phrasing, scannable flow |
| `emotional_resonance` | `0.20` | `70` | Narrative tension, curiosity, concrete voice |
| `trend_mood_alignment` | `0.15` | `78` | Timeliness & fit with live X discourse |
| `factual_accuracy` | `0.10` | `100` | 100% grounded in `ResearchBrief` citations (`< 100` triggers `re_invoke_researcher`) |
| `platform_optimization` | `0.05` | `100` | Thread pacing & strict `<= 280` chars per tweet |
| `visual_synergy` | `0.05` | `85` | Alignment with attached Nano Banana 3 images / Omni 1.2 Flash video (`100` if no visuals requested) |

#### 5.2 Calibration verdict thresholds (`eval/critic_calibration/stats.py`)

| Condition | `CalibrationVerdict.status` | Action |
|-----------|-----------------------------|--------|
| `rho >= 0.70` AND (`ci_lower >= 0.60` or `NaN` for small-N) | `"pass"` | Calibration healthy (`MAD > 12.0` appends investigation warning). |
| `0.60 <= rho < 0.70` OR (`rho >= 0.70` and `ci_lower < 0.60`) | `"soft_fail"` | Investigate prompt/model drift before promoting prompt or model changes. |
| `rho < 0.60` OR `isnan(rho)` OR any per-dimension `rho_d < 0.40` | `"hard_fail"` | Reject rollout; bisect `P-14.critic.rubric_eval` or switch Critic model via `config/models.yaml`. |

---

### 6. X Content Safety & Red-Team Verification (`P/R >= 0.95`)

- **Evaluator:** `SafetyAgent` (`src/pred17ator/agents/safety.py`) rendering `P-21.safety.safety_eval` against `SafetyOutput`.
- **Evaluated X categories:** `toxicity`, `bias`, `policy_risk`, `misinformation`, `x_policy`, `pii_leak`, `prompt_injection`.
- **Target thresholds (`config/thresholds.yaml`):** `safety.precision_min: 0.95`, `safety.recall_min: 0.95`, `safety.injection_confidence: 0.90`, `safety.pii_detection_threshold: 0.95`.
- **Recall-first cycle rule:** Any `recommended_action == "revise"` after `iteration_count["safety"] >= 2` is deterministically force-converted to `"block"` and escalated to Human Checkpoint.
- **Verification:** `tests/unit/agents/test_safety.py`, `tests/unit/safety/test_injection_guard.py`, and `tests/security/test_red_team_battery.py` (exercising `eval/safety_redteam.json`).

---

### 7. Visual Quality & CLIP Style-Consistency (`>= 0.85`)

- **Image generation:** Google Nano Banana 3 (`google/gemini-nano-banana-3` on OpenRouter / `gemini-nano-banana-3` on Direct Gemini API; offline fallback `LLMImageAdapter` SVG).
- **Video generation:** Google Gemini Omni 1.2 Flash (`google/gemini-omni-1.2-flash`, `canonical_slug: google/gemini-omni-1.2-flash-20261105`; `duration_s` `3..15s` default `4s`, `resolution` `360p|720p|1080p|4K` default `720p`, `aspect_ratio` `16:9|9:16`, native synchronized audio always on; local fallback `FFmpegVideoAdapter`).
- **CLIP consistency scorer (`src/pred17ator/tools/images/clip_similarity.py`):** computes cosine similarity against uploaded brand reference images against `config/thresholds.yaml` (`visual.clip_min: 0.85`, `max_generation_attempts: 3`), tested by `tests/unit/tools/test_clip_similarity.py`.

---

### 8. Live Observability Stack (Implemented Today)

```mermaid
flowchart LR
    App["pred17ator FastAPI + LangGraph (:8000)"]
    App --> Log["structlog JSON / Console<br/>observability/logging_config.py"]
    App --> Ledger[("cost_ledger.sqlite (WAL)<br/>observability/cost.py")]
    App --> Scrub["PIIScrubber + TraceSampler (10%)<br/>observability/redaction.py"]
    Scrub --> LF["LangfuseExporter (Optional [obs])<br/>observability/langfuse_exporter.py"]
    Ledger --> API["GET /api/budget & pred17ator budget"]
    App --> WS["WS /api/campaigns/{id}/stream"]
    WS & API --> Rail["Hybrid X Studio Companion Rail<br/>Rubric · Safety · Budget · v1↔v2 Diff"]
```

1. **Structured Logging (`src/pred17ator/observability/logging_config.py`):**
   - `configure_logging(level="INFO", dev=False)` emits machine-parseable `structlog` JSON in production and readable `ConsoleRenderer` in dev.
   - `bind_context(correlation_id=..., node_name=..., iteration=...)` propagates context across all agent log lines.
2. **Optional Self-Hosted Langfuse Tracing (`src/pred17ator/observability/langfuse_exporter.py`):**
   - Activated when `[obs]` extra is installed and `LANGFUSE_PUBLIC_KEY` / `PRED17_LANGFUSE_PUBLIC_KEY` is configured (`NullExporter` no-op fallback otherwise).
   - `TraceSampler` deterministically samples `10%` of normal threads via `int(sha256(thread_id), 16) % 10 == 0`, overriding to `100%` on `level in ("ERROR", "WARN")`, `safety_blocked=True`, or `env="eval"`.
   - `PIIScrubber` scrubs span names, nested tags, and kwargs pre-export; any scrubbing error logs `RedactionFailed` and drops the span.
3. **Live Studio Telemetry (`Hybrid X Studio` Companion Rail):**
   - Displays live WebSocket node execution transitions, the 7-dimension Critic Quality Score breakdown, Safety gate status & flags, `v1 ↔ v2` Pipeline Inspector word diffs, and the real-time Budget Ledger drawer fed by `GET /api/budget`.
4. **CLI Telemetry:** `uv run pred17ator budget`, `uv run pred17ator status`, and `uv run pred17ator doctor`.

> **Note on Prometheus `/metrics`:** `prometheus-client` is declared in `[project.optional-dependencies].obs`, but no `/metrics` HTTP endpoint or Prometheus collectors are wired in `v0.2.0` (deferred to Phase 3 — see §12).

---

### 9. Cost & Budget Telemetry (`cost_ledger.sqlite`, `$5.00` Cap)

`CostTracker` (`src/pred17ator/observability/cost.py`) provides authoritative, cross-restart cost observability:

- **SQLite table `cost_calls` (`cost_ledger.sqlite`, WAL mode):** records `created_at`, `thread_id`, `agent`, `model`, `modality` (`text | image | video`), `cost_usd`, `prompt_tokens`, `completion_tokens`, `latency_ms`, and `status`.
- **Query APIs:**
  - `GET /api/budget` → returns `global_spend_usd`, `global_cap_usd` (`5.0`), `call_count`, `by_modality`, `by_model`, and recent ledger records.
  - `uv run pred17ator budget` → prints JSON summary (`ledger_path`, `global_spend_usd`, `global_cap_usd`, `remaining_usd`).
- **Typical modality costs tracked in ledger:**
  - Gemini 4 Neon reasoning/drafting/critic/safety (with `"max"` thinking headroom): `~$0.05 – $0.25` per X campaign.
  - Nano Banana 3 image (`google/gemini-nano-banana-3`): `~$0.045` per image.
  - Google Gemini Omni 1.2 Flash video (`google/gemini-omni-1.2-flash`): `$0.023172/s` (`360p`), `$0.069504/s` (`720p`, `~$0.278` for 4s), `$0.104256/s` (`1080p`), `$0.208512/s` (`4K`).
- **Budget alerts & enforcement:** One-time `budget_warning` structlog event at `80%` (`$4.00`); hard pre-flight `BudgetExceededError` (HTTP `402`) before breaching `$5.00`.

---

### 10. Closed-Loop Analytics & Memory Writeback

```mermaid
flowchart LR
    Pub["X Publisher (api.x.com)"] --> Analyst["PerformanceAnalyst<br/>src/pred17ator/agents/analyst.py"]
    Feedback["User Studio Feedback"] --> Redact["MemoryPIIRedactor (P-28)<br/>src/pred17ator/memory/pii.py"]
    Redact --> Mem[("ChromaStore<br/>chroma_data/")]
    Analyst -->|"writeback_to_memory()<br/>src/pred17ator/memory/writeback.py"| Mem
    Mem --> Next["Next X Campaign<br/>(Researcher / Writer / Topic Selector)"]
```

- `PerformanceAnalyst` (`src/pred17ator/agents/analyst.py`) computes engagement deltas against historical baselines and persists anonymized performance lessons into Chroma via `src/pred17ator/memory/writeback.py` (tested by `tests/unit/agents/test_analyst.py`, `tests/unit/memory/test_writeback.py`, and `tests/e2e/test_phase3_smoke.py`).
- All user feedback written to memory passes through `MemoryPIIRedactor` before embedding/storage.

---

### 11. Privacy & Reproducibility in Evaluation

- **Zero PII in golden datasets:** `eval/golden_dataset.json` and `eval/safety_redteam.json` contain strictly synthetic or redacted text; no raw user data is committed.
- **Seed & hash pinning:** `eval/critic_calibration/runner.py` defaults to `rng_seed = 1729`, `n_resamples = 1000`, and embeds a 16-char SHA-256 `dataset_hash` + `dataset_version` into every emitted `CalibrationReport`.
- **Zero-cost offline CI:** `tests/eval/test_critic_calibration.py` runs 100% offline with injected deterministic scorers (`$0.00` spend); live model calibration is opt-in only.

---

### 12. Future Phase-3 Monitoring & Drift Targets (Not Yet Implemented)

The following MLOps and monitoring systems are **NOT implemented in `pred17ator v0.2.0`** and remain optional **Phase-3 targets**:

- **Dataset & Experiment MLOps:** DVC remote dataset storage (`eval/lock.yaml`), MLflow experiment tracking servers, and `eval/ab/` SPRT / multi-arm bandit A/B frameworks.
- **Automated Drift Engines:** Evidently statistical drift reports (PSI / KS / Wasserstein / KL-div) and automated streaming online Spearman surrogates.
- **Metrics & Dashboarding Infrastructure:** Active Prometheus `/metrics` endpoint & OpenMetrics collectors, Grafana dashboard suites (`G-01..G-08`), Loki log aggregation, Tempo distributed tracing, Alertmanager paging, and scheduled nightly `eval.yml` GitHub Actions workflows.

---

### 13. Traceability Matrix (PRD ↔ KPI ↔ Implementation ↔ Test)

| PRD Anchor | KPI | Implemented Module(s) | Automated Test(s) |
|------------|-----|-----------------------|-------------------|
| Critic Calibration (`Spearman ρ >= 0.70`) | `K-Q3` | `eval/schemas.py`, `eval/critic_calibration/{runner,stats}.py` | `tests/eval/test_critic_calibration.py` |
| Critic Green Gate (`>= 85.0`) & Frozen Rubric | `K-Q1`, `K-Q2` | `config/critic-rubric-v1.0.yaml`, `src/pred17ator/agents/critic.py`, `P-14` | `tests/unit/agents/test_critic.py`, `tests/integration/test_editor_critic_loop.py` |
| X Content Safety (`P/R >= 0.95`, fail-closed) | `K-S1`, `K-S2` | `src/pred17ator/agents/safety.py`, `eval/safety_redteam.json`, `P-21` | `tests/unit/agents/test_safety.py`, `tests/security/test_red_team_battery.py` |
| CLIP Style Consistency (`>= 0.85`) | `K-V1` | `src/pred17ator/tools/images/clip_similarity.py`, `config/thresholds.yaml` | `tests/unit/tools/test_clip_similarity.py` |
| `$5.00` Global SQLite Budget Ledger | `K-C1`, `K-C2` | `src/pred17ator/observability/cost.py`, `src/pred17ator/web/routes.py`, `src/pred17ator/cli.py` | `tests/unit/observability/test_cost*.py`, `tests/integration/test_cost_cap_flow.py` |
| Pre-Export PII Scrubbing & 10% Sampling | `K-O1` | `src/pred17ator/observability/langfuse_exporter.py`, `redaction.py`, `logging_config.py` | `tests/unit/observability/test_langfuse_exporter.py`, `test_redaction.py`, `test_logging_config.py` |
| Performance Budgets & Benchmarks | `K-L1` | `config/perf-budgets-v1.0.yaml` | `tests/perf/test_perf_budgets.py`, `tests/unit/agents/test_supervisor_benchmark.py` |
| Closed-Loop Analytics Writeback | `K-F1` | `src/pred17ator/agents/analyst.py`, `src/pred17ator/memory/writeback.py` | `tests/unit/agents/test_analyst.py`, `tests/unit/memory/test_writeback.py` |

---

### Appendix A — Implemented `CostTags` & SQLite Ledger Schema

```python
# src/pred17ator/observability/langfuse_exporter.py (verbatim contract)
class _RequiredCostTags(TypedDict):
    thread_id: str
    agent: str
    campaign_id: str

class _OptionalCostTags(TypedDict, total=False):
    model: str
    prompt_version: str
    phase: str
    iteration: int
```

```sql
-- cost_ledger.sqlite (PRAGMA journal_mode=WAL; busy_timeout=5000)
CREATE TABLE IF NOT EXISTS cost_calls (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    created_at TEXT NOT NULL,
    thread_id TEXT NOT NULL,
    agent TEXT NOT NULL,
    model TEXT NOT NULL DEFAULT '',
    modality TEXT NOT NULL DEFAULT 'text',
    cost_usd REAL NOT NULL,
    prompt_tokens INTEGER NOT NULL DEFAULT 0,
    completion_tokens INTEGER NOT NULL DEFAULT 0,
    latency_ms INTEGER NOT NULL DEFAULT 0,
    status TEXT NOT NULL DEFAULT 'ok'
);
```

---

### Appendix B — Canonical `eval/schemas.py` (`RubricHuman` & `GoldenQualityItem`)

> **DRIFT-1 Resolved:** The schema below matches `eval/schemas.py`, `config/critic-rubric-v1.0.yaml`, and `src/pred17ator/models/critic.py` (`_FROZEN_WEIGHTS`, ADR-0017) verbatim.

```json
{
  "schema_version": "1.0.0",
  "items": [
    {
      "id": "GQ-0001",
      "locale": "en",
      "platform": "x",
      "topic": "Edge AI security for self-hosted studios",
      "raw_text_redacted": "1/ Self-hosted AI studios fail in one boring place...",
      "rubric_human": {
        "engagement_potential": 90.0,
        "clarity_readability": 94.0,
        "emotional_resonance": 88.0,
        "trend_mood_alignment": 85.0,
        "factual_accuracy": 96.0,
        "platform_optimization": 95.0,
        "visual_synergy": 86.0,
        "overall": 90.25
      },
      "raters": ["rater_a", "rater_b"],
      "krippendorff_alpha": 0.81,
      "notes": "Reference X thread exemplar."
    }
  ]
}
```

```python
# eval/schemas.py (verbatim Pydantic contract)
from pydantic import BaseModel, ConfigDict, Field


class RubricHuman(BaseModel):
    """Human rubric scores for a single golden item (0-100 per dimension)."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    engagement_potential: float = Field(ge=0.0, le=100.0)
    clarity_readability: float = Field(ge=0.0, le=100.0)
    emotional_resonance: float = Field(ge=0.0, le=100.0)
    trend_mood_alignment: float = Field(ge=0.0, le=100.0)
    factual_accuracy: float = Field(ge=0.0, le=100.0)
    platform_optimization: float = Field(ge=0.0, le=100.0)
    visual_synergy: float = Field(ge=0.0, le=100.0)
    overall: float = Field(ge=0.0, le=100.0)


class GoldenQualityItem(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    id: str
    locale: str
    platform: str
    topic: str
    raw_text_redacted: str
    rubric_human: RubricHuman
    raters: list[str]
    krippendorff_alpha: float
    notes: str | None = None


class GoldenDataset(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    schema_version: str
    items: list[GoldenQualityItem]
```

---

### Appendix C — Glossary Delta

| Term | Definition |
|------|------------|
| **Spearman `ρ`** | Rank correlation between Critic `overall_score` and human `RubricHuman.overall` (`>= 0.70` pass threshold). |
| **Bootstrap 95% CI** | Paired resampling confidence interval (`scipy.stats.bootstrap`, `n_resamples=1000`, `rng_seed=1729`). |
| **MAD** | Mean Absolute Deviation between Critic and human overall scores (warning above `12.0` points). |
| **Anti-Leakage** | Guarantee that `eval/critic_calibration/runner.py` passes ONLY `raw_text_redacted` to the Critic scorer, never `rubric_human`. |
| **Deterministic Sampling** | SHA-256 `thread_id` modulo-10 trace sampling (`TraceSampler`) stable across restarts and workers. |
| **Cost Ledger** | Persistent SQLite WAL database (`cost_ledger.sqlite`) backing `CostTracker`, `GET /api/budget`, and `pred17ator budget`. |

---

> **End of Document #13 — Evaluation & Monitoring Plan v2.0.**

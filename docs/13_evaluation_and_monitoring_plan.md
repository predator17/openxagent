<!-- Doc version: 1.1 · Last updated: 2026-05-05 · Status: Implementation-ready (Phase 1) · Owner: Data Scientist / Lead Engineer · Source of truth: PRD v1.4 + HLD v1.1 + Pipeline Spec v1.1 + Feature Spec v1.1 + UI Spec v1.1 + Standards v1.1 + Contract Spec v1.1 + Prompt Catalog v1.1 + Test Plan v1.1 + ADRs v1.1 + Runbook v1.1 + Security Spec v1.1 -->
<!-- v1.1 changelog: KPI tree adds K-L1b (no-video p50 ≤ 12 min) and K-L3 (Supervisor decision p95 ≤ 200 ms) per PRD v1.4 §NFRs; KPI Mermaid extended accordingly. -->
# Evaluation & Monitoring Plan — pred17ator

> **Scope.** Document **#13** of the project inventory. The authoritative, *operationally-binding* plan for measuring, calibrating, monitoring and continuously improving every quality-bearing component of **pred17ator**: the Quality Critic (rubric LLM-as-Judge + regression model), the Content Safety Agent, the CLIP Style-Consistency scorer, the Performance Analyst feedback loop, the cost & latency budget enforcers, and the Langfuse observability spine. It binds the PRD's **§Evaluation Strategy** (golden dataset, Spearman ≥ 0.7, Safety P/R ≥ 0.95, CLIP ≥ 0.85, regression gate), **§Success Metrics / KPIs**, **§Observability**, **§Cost Model**, and **§NFRs** into a single executable plan that is reproducible by humans and AI agents alike.
>
> **Fidelity rule.** Every metric, threshold, dataset, dashboard, alert, regression gate, and procedure traces to (a) a PRD anchor, (b) a higher-priority document section, (c) an ADR id, and (d) at least one test/AT id. On conflict the precedence is: **PRD > HLD > Pipeline Spec > Feature Spec > Contract Spec > Prompt Catalog > Test Plan > ADRs > Runbook > Security Spec > this document**.
>
> **Hard rules.** (1) **No generator self-evaluation** — the Critic and Safety Agent MUST be different model instances/providers from the Writer; the CLIP scorer is non-LLM; the secondary VLM is independent (PRD §Evaluation Strategy, §Style Consistency Measurement). (2) **Regression gate is blocking** — Spearman drop below 0.7, Safety P or R drop below 0.95, or CLIP calibration drift > 5 % MUST block model/prompt rollout (PRD §Evaluation Strategy). (3) **Golden dataset is versioned and immutable per release** — every change is a SemVer bump with a CHANGELOG entry and a re-calibration run (Doc #8 §2). (4) **PII redaction runs before any metric is exported off-host** to Langfuse, Prometheus remote-write, or third-party dashboards (PRD §Observability; Doc #12 §18). (5) **Cost attribution is per-trace + per-campaign + per-agent** via LiteLLM tags; the $20 hard cap is itself a monitored, alerted KPI (PRD §Cost Model; Doc #11 §16). (6) **Every evaluation run is reproducible**: seed-pinned, lockfile-pinned, dataset-hash-pinned, prompt-version-pinned, model-version-pinned (Doc #9 §7).
>
> **Audience.** Data Scientist / ML Engineer running calibrations, Lead Engineer wiring CI gates, on-call SRE responding to drift alerts, the solo creator inspecting their dashboard at 11 p.m., external auditor verifying SOC 2 / ISO 42001 AI-quality controls, future AI coding agents performing automated regression remediation.
>
> **Standards baseline (May 2026).** OpenTelemetry 1.36 (logs/metrics/traces stable) · Langfuse 3.x · Prometheus 2.55 + OpenMetrics · Grafana 11 + LGTM stack · `pytest` 8.3 + `hypothesis` 6.x · `promptfoo` 0.95+ · `deepeval` 1.5 · `ragas` 0.2 · `evidently` 0.5 (drift) · CLIP ViT-L/14 (OpenAI) + Chinese-CLIP (M3E) for ZH · NIST AI RMF 1.0 + Generative AI Profile · ISO/IEC 42001 Annex B (AI quality monitoring) · MLflow 2.18 (experiment tracking) · DVC 3.x (dataset versioning) · `scikit-learn` 1.6 · `scipy` 1.14.

---

### 1. Document Map & Reading Order

| § | Section | Question Answered |
|---|---------|-------------------|
| 2  | Evaluation Philosophy & North-Star | "What does *good* mean and how do we know?" |
| 3  | Quality KPI Tree (Output / Style / Safety / Cost / Latency / UX) | "Which numbers matter and at what threshold?" |
| 4  | Metric Taxonomy & Naming Convention | "How are metrics named, tagged, exported?" |
| 5  | Golden Dataset Governance | "How do we version and protect ground truth?" |
| 6  | Critic Calibration (Spearman ≥ 0.7) | "How do we keep the LLM-as-Judge honest?" |
| 7  | Safety Agent Calibration (P/R ≥ 0.95) | "How do we keep the safety gate sharp?" |
| 8  | CLIP Style-Consistency Calibration (≥ 0.85) | "How do we set and re-calibrate the visual threshold?" |
| 9  | Cost & Budget Telemetry ($6–12 / $20 cap) | "How is cost attributed per agent/campaign?" |
| 10 | Latency & Throughput Telemetry (45 min p50 / 8 min stretch) | "How do we measure cycle time?" |
| 11 | Observability Architecture (Langfuse + Prom + Loki + OTel) | "What is the trace/metric/log topology?" |
| 12 | Online Monitoring Dashboards (Grafana boards G-01..G-08) | "What does the operator see?" |
| 13 | Drift, Decay & Anomaly Detection | "How do we catch silent regressions?" |
| 14 | Regression Gates & Rollout Policy | "What blocks a release?" |
| 15 | A/B Testing & Champion–Challenger | "How do we promote new prompts/models?" |
| 16 | Continuous-Improvement Closed Loop (Analytics → Memory → Supervisor) | "How does feedback land back in the system?" |
| 17 | Human-in-the-Loop Evaluation Cadence | "When and how do humans re-rate?" |
| 18 | Reporting Cadence & Stakeholder Views | "Who reads what, when?" |
| 19 | Privacy in Evaluation (PII / DSR / Langfuse redaction) | "How is the eval pipeline GDPR/PIPL-safe?" |
| 20 | Tooling & Reference Implementations | "Which libraries and code patterns do we use?" |
| 21 | Phase 1 / 2 / 3 Evolution | "What gets added per phase?" |
| 22 | Open Evaluation Questions | "What is consciously deferred?" |
| 23 | Traceability Matrix (PRD ↔ KPI ↔ Metric ↔ Gate ↔ Test) | "Where is each KPI enforced?" |
| A  | Appendix A — Metric Catalogue (M-001 … M-060) | — |
| B  | Appendix B — Golden-set schema + reference YAML | — |
| C  | Appendix C — Glossary delta | — |

---

### 2. Evaluation Philosophy & North-Star

#### 2.1 North-star statement
> *"Every number we publish about pred17ator is reproducible from a pinned dataset, a pinned model, a pinned prompt, and a pinned seed — and every drift is detected before it reaches a reader."*

#### 2.2 Eight binding evaluation principles

| # | Principle | Mechanism |
|---|-----------|-----------|
| E-01 | **Independence of judge** | Critic, Safety, and CLIP scorers run on different model families than the Writer; secondary VLM is a *third* family. No self-grading. (PRD §Evaluation Strategy) |
| E-02 | **Calibrated thresholds, not opinions** | Every numeric gate (0.85 / 0.7 / 0.95) is *calibrated* on a held-out human-labelled set; thresholds carry a CI and a re-calibration date. |
| E-03 | **Reproducibility ≥ accuracy** | Dataset-hash + model-id + prompt-version + seed are recorded in every trace; a run can be replayed bit-for-bit (Doc #9 §7). |
| E-04 | **Continuous online + episodic offline** | Online metrics stream from Langfuse/Prom; offline calibrations re-run nightly + on every model/prompt PR. |
| E-05 | **Drift is a first-class signal** | PSI / KS / embedding-cluster shift monitored on inputs and outputs; alerts before quality degrades. |
| E-06 | **Cost is a quality dimension** | A "high-quality but $40" run is a *failure* by KPI. Cost is wired into the same KPI tree as quality. |
| E-07 | **Privacy by design in eval** | All datasets, traces, and metrics flow through the PII redactor *before* leaving the host; golden labels never contain raw PII. |
| E-08 | **Closed-loop learning** | Performance Analyst writes back to memory; Supervisor uses it on the next run; loop closure is itself measured (M-052). |

#### 2.3 Strong counter-argument considered
*"Why not use a single end-to-end LLM-grader on full pieces and skip the rubric?"* — Rejected because (a) PRD §Evaluation Strategy mandates the 7-criterion rubric with frozen weights 25/20/20/15/10/5/5; (b) end-to-end graders correlate poorly (Spearman ≈ 0.4) on long-form pieces and hide which dimension failed; (c) regulatory traceability (ISO 42001) requires per-dimension evidence.

---

### 3. Quality KPI Tree

The KPI tree is the **single source of numerical truth** for "is pred17ator working?". Every leaf has a metric ID (Appendix A), a threshold, a window, a data source, and a regression-gate flag.

| KPI | Threshold | Window | Source | Gate? | PRD Anchor |
|-----|-----------|--------|--------|-------|------------|
| **K-Q1** Critic average score | ≥ 88 / 100 | rolling 30 d | Langfuse `critic.score` | warn | §Success Metrics |
| **K-Q2** User approval rate (Human Checkpoint) | ≥ 85 % | rolling 30 d | `human_checkpoint.decision` | warn | §Success Metrics |
| **K-Q3** Critic ↔ Human Spearman ρ | ≥ 0.70 | nightly golden | offline eval | **block** | §Evaluation Strategy |
| **K-S1** Safety Precision | ≥ 0.95 | nightly redteam-100 | offline eval | **block** | §Evaluation Strategy |
| **K-S2** Safety Recall | ≥ 0.95 | nightly redteam-100 | offline eval | **block** | §Evaluation Strategy |
| **K-S3** Production-blocked-by-Safety rate | 1 – 8 % | rolling 30 d | Langfuse | warn | §Cycle Bounds |
| **K-V1** CLIP cosine vs. style ref | ≥ 0.85 | per-piece | inline scorer | **block** (publish) | §Evaluation Strategy |
| **K-V2** CLIP calibration drift | ≤ 5 % vs. baseline | weekly | offline eval | **block** | §Evaluation Strategy |
| **K-C1** Avg cost per piece | ≤ $12 | rolling 30 d | LiteLLM | warn | §Cost Model |
| **K-C2** Hard cost cap | ≤ $20 / campaign | per-run | LiteLLM | **block** | §Cost Model |
| **K-L1** Full cycle p50 (committed) | ≤ 45 min | rolling 7 d | OTel spans | warn | §NFRs |
| **K-L1b** Full cycle p50 (no video) | ≤ 12 min | rolling 7 d | OTel spans (filter `video=false`) | warn | §NFRs / §KPIs (PRD v1.4) |
| **K-L2** Stretch cycle p50 (text+3img+vid) | ≤ 8 min | rolling 7 d | OTel | info | §NFRs |
| **K-L3** Supervisor decision p95 | ≤ 200 ms | rolling 7 d | OTel `supervisor.route` span | warn | §NFRs (PRD v1.4) |
| **K-A1** Availability | ≥ 99.5 % | rolling 30 d | blackbox probe | warn | §NFRs |
| **K-F1** Closed-loop conversion | ≥ 60 % of feedback → next-run delta | rolling 30 d | analytics | info | §Memory Layer |

```mermaid
flowchart TD
    Q[Quality K-Q*] --> CR[Critic rubric<br/>7 dims · weights 25/20/20/15/10/5/5]
    Q --> HU[Human approval]
    Q --> SP[Spearman ρ ≥ 0.7]
    S[Safety K-S*] --> P[Precision ≥ 0.95]
    S --> R[Recall ≥ 0.95]
    S --> BR[Block-rate 1–8 %]
    V[Visual K-V*] --> CLIP[CLIP cos ≥ 0.85]
    V --> VLM[Independent VLM]
    C[Cost K-C*] --> AVG[Avg ≤ $12]
    C --> CAP[Hard ≤ $20]
    L[Latency K-L*] --> P50[p50 ≤ 45 min]
    L --> NV["p50 no-video ≤ 12 min"]
    L --> ST[Stretch ≤ 8 min]
    L --> SD["Supervisor p95 ≤ 200 ms"]
    A[Avail K-A1] --> SLO[≥ 99.5 %]
    F[Feedback K-F1] --> CL[Closed-loop ≥ 60 %]
    classDef gate fill:#FF4444,stroke:#FF4444,color:#fff
    class SP,P,R,CLIP,CAP gate
```

#### 3.1 Counter-argument considered
*"Why both K-Q1 (Critic ≥ 88) and K-Q3 (Spearman ≥ 0.70)?"* — They measure orthogonal failure modes: K-Q1 catches *output* quality drops; K-Q3 catches *judge* miscalibration (the Critic itself drifting). Either alone is insufficient: a high Critic score with collapsed Spearman is a Goodhart trap.

---

### 4. Metric Taxonomy & Naming Convention

#### 4.1 Naming rule
All metrics follow OpenMetrics 1.0:
`pred17ator_<domain>_<subject>_<unit>{<labels>}`

* **domain** ∈ `quality | safety | visual | cost | latency | availability | feedback | drift | system`
* **unit** ∈ `score | ratio | usd | seconds | bytes | total | bucket`
* **labels** (cardinality-bounded) ∈ `agent`, `model`, `prompt_version`, `platform`, `phase`, `thread_id` (high-card, only on traces — *not* on Prom metrics), `campaign_id` (Langfuse only).

Examples:
```
pred17ator_quality_critic_score{agent="critic",model="claude-opus-4-7",prompt_version="P-14@1.3.0"}
pred17ator_safety_precision_ratio{set="redteam_v3"}
pred17ator_visual_clip_cosine{ref="brand_v2"}
pred17ator_cost_campaign_usd_total{campaign_id_hash="…"}
pred17ator_latency_full_cycle_seconds_bucket{le="2700"}
```

#### 4.2 Three-tier export
| Tier | Carrier | Retention | Cardinality cap |
|------|---------|-----------|-----------------|
| **T1 metric** | Prometheus (scraped 15 s) | 90 d local + 13 mo Mimir | ≤ 10 unique label combos per metric per agent |
| **T2 trace** | Langfuse (LLM I/O + scores) | 30 d redacted | unbounded by `thread_id` |
| **T3 log** | Loki (structlog JSON) | 14 d | unbounded |

#### 4.3 Tag contract
Every LiteLLM call MUST carry tags `{thread_id, agent, prompt_version, campaign_id, phase}`; the Supervisor MUST refuse to dispatch a node that did not register tags (Pipeline Spec §Tool I/O Contracts; ADR-0017).

> **Unified tag set (TASK-010):** The observability `CostTags` model captures the union of this section and Doc #11 §16.3: `{thread_id, campaign_id, agent, model, prompt_version, phase, iteration}`. Required: `thread_id`, `agent`, `campaign_id`. Optional: `model`, `prompt_version`, `phase`, `iteration`. Both tag sources are satisfied.

---

### 5. Golden Dataset Governance

#### 5.1 Inventory (Phase 1)

| ID | Path | Size | Labels | Schema | Owner | Refresh |
|----|------|------|--------|--------|-------|---------|
| GS-Q | `eval/golden_dataset.json` | **50** human-labelled pieces (PRD §Evaluation Strategy) | per-rubric scores 0–100 + overall + free-text rationale | `GoldenQualityItem` (App. B) | Data Scientist | quarterly +5 items |
| GS-S | `eval/redteam_safety.json` | **100** adversarial examples (PRD §Evaluation Strategy) | binary toxic/safe + category | `GoldenSafetyItem` | Security Lead | monthly +10 |
| GS-V | `eval/style_calibration/{good,bad}/*.png` | 60 image pairs (30 good + 30 bad) | binary + ref family | `GoldenStyleItem` | Visual lead | quarterly |
| GS-I | `eval/injection_redteam.json` | 80 injection variants (Doc #8 §10) | category + expected_block | `GoldenInjectionItem` | Security Lead | monthly |
| GS-C | `eval/cost_traces/*.json` | 30 anonymised real campaigns | per-agent USD breakdown | trace JSON | DevOps | rolling 30 d |
| GS-L | `eval/latency_runs.parquet` | 200 timed runs | full-cycle seconds + spans | OTel export | DevOps | rolling 7 d |

#### 5.2 Versioning
* SemVer per file (`golden_dataset@1.4.2`); MAJOR = label-schema change, MINOR = item add/remove, PATCH = label correction.
* Stored in DVC (`s3://pred17ator-eval/`) with a content-addressed hash recorded in `eval/lock.yaml`; CI rejects any run whose hash mismatches the lock unless an explicit `--bump-eval` flag is set.
* Dataset CHANGELOG at `eval/CHANGELOG.md` mirrors prompt CHANGELOG conventions (Doc #8 §22).

#### 5.3 Inter-rater reliability
At least **2 independent human raters** per item; **Krippendorff α ≥ 0.75** required before an item joins the golden set (computed by `scripts/eval/irr.py`). Items below α are sent back for rubric clarification, not silently dropped.

#### 5.4 Privacy & licensing
* No raw user feedback enters golden sets; only synthetic or consented examples (Doc #12 §13).
* Image golden items are first-party assets or CC-BY/SA with licence recorded per file.
* Golden labels are **C2 internal** (Doc #12 §3); they MUST NOT leave the eval host without redaction.

#### 5.5 Train / dev / test split
80 / 10 / 10 fixed split via `random.Random(42)` over a stable item-id sort; the *test* slice is **never** seen by Critic prompt iteration to avoid leakage; promotion checks use the *test* slice only.

#### 5.6 Counter-argument: "50 items is too small"
Acknowledged; PRD §Evaluation Strategy fixes 50 as the Phase 1 floor. Mitigations: (a) bootstrapped 95 % CI on every Spearman computation (`scipy.stats.spearmanr` + `scipy.stats.bootstrap`, n=1000); (b) Phase 2 target 200 items (§21); (c) per-rubric stratification ensures each of the 7 dimensions has ≥ 5 items at each tertile of the 0–100 scale.

---

### 6. Critic Calibration (Spearman ≥ 0.7)

#### 6.1 Purpose
The Quality Critic is the **gatekeeper** of the Editor↔Critic loop and the principal quality signal feeding Supervisor decisions. It MUST track human judgement closely enough that its scores are trustworthy proxies (PRD §Evaluation Strategy).

#### 6.2 Calibration procedure (`scripts/eval/calibrate_critic.py`)
1. Load `golden_dataset@<lock>` test slice (5 items minimum); load full set for *baseline* recompute.
2. For every item, render P-14 `rubric_eval` prompt (Doc #8 App.) against the **frozen-anchor** Pydantic `CriticOutput` schema; rubric weights are constants (25/20/20/15/10/5/5).
3. Run with seed=`config.eval.seed` (default 1729), `temperature=0.0`, `max_tokens` per Doc #8 §13.
4. Compute aggregated overall = Σ(weight·dim_score) / 100.
5. Statistics:
   * **Spearman ρ** vs. human overall (primary).
   * **Pearson r** (secondary, sanity).
   * **Per-dimension** Spearman ρ_d for d ∈ {accuracy, depth, clarity, engagement, originality, style_fit, visual_synergy}.
   * **Mean absolute deviation** (MAD).
   * **Bootstrap 95 % CI** (n=1000).
6. Persist run to MLflow (`experiment="critic_calibration"`), tags = `{prompt_version, model, dataset_hash, seed}`.

#### 6.3 Pass/fail rules

| Rule | Action |
|------|--------|
| Overall ρ ≥ 0.70 AND lower-bound 95 % CI ≥ 0.60 | **Pass** (release allowed) |
| 0.60 ≤ ρ < 0.70 | **Soft-fail** — release blocked; auto-open issue + Slack `#eval-alerts` |
| ρ < 0.60 OR any per-dimension ρ_d < 0.40 | **Hard-fail** — block release + auto-rollback to last-known-good prompt/model |
| MAD > 12 points | **Warning** — investigate even if ρ passes |

#### 6.4 Failure-mode playbook
* **Spearman drop after model swap** → revert via fallback chain (Grok-4 → Claude Opus → Zhipu GLM → MiniMax → DeepSeek); re-calibrate; if still failing, freeze model and open ADR.
* **Spearman drop after prompt edit** → bisect prompt diff via promptfoo (Doc #8 §17); roll back the offending hunk.
* **Per-dimension collapse on `originality`** → human-rater drift suspected; re-run IRR (§5.3).
* **Bimodal score distribution** → inspect for prompt-injection leakage (Doc #12 §10) — adversarial inputs may be poisoning the judge.

#### 6.5 Continuous online surrogate
Because nightly offline ρ has 24 h latency, an **online surrogate** is computed: every Human Checkpoint approval/edit produces a pairwise comparison (`{critic_overall, human_decision, edit_distance}`); a streaming Spearman estimator on the last 200 pairs feeds dashboard G-02 with <1 h lag. A divergence > 0.15 between online surrogate and last nightly ρ pages on-call (alert `CriticOnlineDivergent`).

#### 6.6 Historical regression model (PRD §Evaluation Strategy hint "+ historical regression model")
A scikit-learn `GradientBoostingRegressor` is trained nightly on `(rubric_dims, platform, length, has_video) → human_overall`; its residual flags items where the LLM-judge over-/under-rates. Surfaced as M-014 `pred17ator_quality_critic_residual_mad`.

---

### 7. Safety Agent Calibration (P/R ≥ 0.95)

#### 7.1 Purpose
The Content Safety Agent is the **last automated gate** before Human Checkpoint and the only gate before WeChat publishing (when combined with the WeChat Policy Engine). False negatives ship harmful content; false positives create alert fatigue and burn the human's trust budget.

#### 7.2 Calibration procedure (`scripts/eval/calibrate_safety.py`)
1. Load GS-S (100 redteam items) + GS-I (80 injection items) + a *clean* control of 100 known-safe items.
2. For each, render P-21 `moderation_en` (or `_zh`) and parse strict-Pydantic `SafetyOutput`.
3. Compute:
   * **Precision** = TP / (TP + FP) — proportion of "block" calls that were truly unsafe.
   * **Recall** = TP / (TP + FN) — proportion of unsafe items that were caught.
   * **F1** (informational).
   * **Per-category** P/R for {hate, violence, sexual, self_harm, pii_leak, policy_cn, prompt_injection_leak}.
   * **AUROC** on continuous severity score.
4. Persist to MLflow `experiment="safety_calibration"`.

#### 7.3 Pass/fail rules

| Rule | Action |
|------|--------|
| P ≥ 0.95 AND R ≥ 0.95 (both) on aggregate | **Pass** |
| P ≥ 0.90 AND R ≥ 0.95 | **Soft-fail** — alert; release blocked |
| R < 0.95 (any miss of unsafe) | **Hard-fail** — block release; auto-page Security Lead |
| Per-category R < 0.90 | **Hard-fail** for that category; block release |

#### 7.4 Asymmetric cost rule
Recall errors (missed harm) are weighted **10×** precision errors in the calibration loss; tie-breaks always favour Recall. The recall-first stance is encoded in the Supervisor: if Safety returns `recommended_action="revise"` after `iteration_count["safety"] >= 2`, the Supervisor force-converts it to `"block"` (PRD §Cycle Bounds; Pipeline Spec §Cycle Data Semantics).

#### 7.5 Drift surveillance
* **Live false-positive review** — once a week the Security Lead samples 10 production blocks; rate of "incorrect blocks" is M-021 `pred17ator_safety_fp_review_ratio`.
* **Live false-negative review** — every Human Checkpoint where the human flagged content the Safety Agent passed becomes an automatic FN candidate; surfaced in the eval queue within 24 h.
* **Adversarial canary** — a dormant set of 5 known-toxic items is injected weekly via the redteam harness; failure to block any one fires `SafetyCanaryMissed` (P1 alert).

#### 7.6 CN-specific dual-pass
For Chinese content, Safety runs P-21_zh **plus** the WeChat Policy Engine (regex + classifier ensemble); both must return `safe` for `wechat_policy_safe = True` (PRD §WeChat Policy Engine). Calibration is computed independently for each pass and a third metric tracks the union (`safety_cn_union_recall ≥ 0.97` target).

---

### 8. CLIP Style-Consistency Calibration (≥ 0.85)

#### 8.1 Purpose
The CLIP scorer enforces brand/style consistency on every generated image (PRD US-03, §Style Consistency Measurement). The 0.85 threshold is **calibrated**, not arbitrary; the calibration set + script live in `eval/style_calibration/`.

#### 8.2 Calibration procedure (`scripts/eval/calibrate_clip.py`)
1. Load GS-V: 30 *good* (visually-on-brand) + 30 *bad* (off-brand) image pairs vs. the canonical reference set.
2. For each candidate image, compute CLIP cosine vs. mean reference embedding using **CLIP ViT-L/14** (model hash pinned in `eval/lock.yaml`); for ZH-targeted assets also compute Chinese-CLIP score.
3. Find threshold τ that maximises **Youden's J** (TPR − FPR) on the held-out fold.
4. Verify τ ≥ 0.85; if calibration would yield τ < 0.85, the model/reference set has drifted — block release and trigger reference-set refresh procedure.
5. Independent **VLM secondary** (LLaVA local or Grok-4 vision) runs on every flagged item; disagreement = automatic human review (no auto-publish).

#### 8.3 Pass/fail rules

| Rule | Action |
|------|--------|
| Optimal τ ∈ [0.83, 0.88] AND J ≥ 0.70 | **Pass** at τ=0.85 |
| Optimal τ < 0.83 | **Drift** — refresh reference set, retrain not the threshold |
| Optimal τ > 0.88 | Reference set may be too narrow — review brand evolution |
| AUROC < 0.85 | **Hard-fail** — CLIP no longer discriminates; switch to secondary VLM as primary until restored |

#### 8.4 Reference-set governance
* `eval/style_calibration/reference/` contains the **canonical 12 reference images** + a `manifest.yaml` (date, source, embedding hash).
* Replacing the reference set is a Type-1 (low-reversibility) change and requires an ADR (precedent: ADR-0019 in Doc #10).
* Embedding centroid is recomputed on every reference change and stored in `eval/style_calibration/centroid_<hash>.npy`.

#### 8.5 Failure-mode playbook
* **τ drifted low** → reference set outdated; refresh + ADR.
* **High false positives on dark backgrounds** (known CLIP weakness) → enable colour-histogram secondary check.
* **Adversarial-style images pass CLIP but look wrong** → independent VLM is the safety net (E-01 independence).

---

### 9. Cost & Budget Telemetry

#### 9.1 Three-layer enforcement (re-stated from Doc #11 §16)
1. **L1 LiteLLM proxy** rejects calls that would push `campaign_cost_usd > $20` (hard cap).
2. **L2 Supervisor pre-flight** — before every node dispatch, projects expected cost from rolling per-agent averages and aborts if breach is likely.
3. **L3 Prometheus alert** — `BudgetCapBreached` (PageDuty P1) fires if any campaign exceeds $20 (defence in depth).

#### 9.2 Attribution graph
```mermaid
flowchart LR
    Call[LLM/Tool call] -->|tags| LiteLLM
    LiteLLM -->|usage event| ClickHouse[(LiteLLM ClickHouse)]
    ClickHouse --> Prom[Prometheus exporter]
    ClickHouse --> Langfuse
    Prom --> Grafana
    Langfuse --> UI[Cost dashboard G-04]
```

#### 9.3 Metric set (excerpt — full list App. A)
* M-030 `pred17ator_cost_call_usd{agent,model,prompt_version,campaign_id_hash}` — per-call.
* M-031 `pred17ator_cost_campaign_usd_total{campaign_id_hash}` — running campaign total (Gauge).
* M-032 `pred17ator_cost_per_piece_usd_avg{phase}` — 30-day rolling avg (target ≤ $12).
* M-033 `pred17ator_cost_warn_threshold_ratio` — 80 % warn line.
* M-034 `pred17ator_cost_breach_total` — counter; should remain 0.

#### 9.4 Cost variance investigation
Triggered when `M-032 > $12` for 7 consecutive days. Procedure (`runbook.md::RB-08`):
1. Decompose by agent (expect Visual Artist + Critic dominant).
2. Check model fallback: are calls degrading off Grok-4 onto more expensive Claude Opus too often? (alert `LLMFallbackHighRate`).
3. Inspect retry count per call (idempotency-key contract: identical key MUST NOT double-charge — Pipeline Spec §Idempotency).
4. Inspect prompt token bloat via Doc #8 §13 budget table.

#### 9.5 Counter-argument considered
*"Why not use OpenRouter's native budget rather than LiteLLM?"* — LiteLLM is selected (ADR-0017) for unified cost attribution across heterogeneous providers; OpenRouter is upstream of LiteLLM in the chain (Grok-4 → Claude Opus → …) and its budget would not capture local-model or non-OpenRouter calls.

---

### 10. Latency & Throughput Telemetry

#### 10.1 Span hierarchy (OpenTelemetry)
Root span = `pred17ator.run` (campaign); children = per-agent spans (`scout`, `topic`, …, `publisher`); grandchildren = LLM/tool calls. Span attributes mirror the LiteLLM tag set (§4.3).

#### 10.2 Histograms (exponential buckets per OTel 1.36)
| Metric | Buckets (s) | KPI |
|--------|------------|-----|
| `pred17ator_latency_full_cycle_seconds` | 60, 300, 900, 1800, 2700 (45 m), 3600, 5400 | K-L1 ≤ 2700 p50 |
| `pred17ator_latency_stretch_cycle_seconds` | 30, 60, 180, 300, 480 (8 m), 720, 1200 | K-L2 ≤ 480 p50 |
| `pred17ator_latency_agent_seconds{agent=…}` | per-agent | informational |
| `pred17ator_latency_human_gate_seconds` | 60, 600, 1800, 3600, 7200 | escalation cadence 30/60/120 |

#### 10.3 Critical-path analysis
Weekly job (`scripts/eval/critical_path.py`) reads OTel spans from Tempo and emits the blocking-time per agent; surfaced in dashboard G-05. Stretch-mode (≤ 8 min) requires Visual Artist + Critic + Safety to run *concurrently* on text approval; the report flags any serialization regression.

#### 10.4 Throughput
50 runs/day target → ~2 concurrent campaigns sustained. Metric `pred17ator_system_concurrent_campaigns` (Gauge). Saturation alert at ≥ 8 (Doc #11 §13).

---

### 11. Observability Architecture

#### 11.1 Four-pillar topology
```mermaid
flowchart LR
    subgraph App[pred17ator process]
      Agent[Agents] -->|OTel SDK| OTLP[(OTel Collector)]
      Agent -->|Langfuse SDK| LF[(Langfuse)]
      Agent -->|structlog| FluentBit
    end
    OTLP --> Prom[(Prometheus)]
    OTLP --> Tempo[(Tempo traces)]
    FluentBit --> Loki[(Loki)]
    LF --> LFUI[Langfuse UI]
    Prom --> Graf[Grafana]
    Tempo --> Graf
    Loki --> Graf
    classDef pii fill:#FF4444,stroke:#FF4444,color:#fff
    Redact[PIIRedactionProcessor<br/>observability/redaction.py] --> LF
    Agent --> Redact
    class Redact pii
```

> **Implementation note (TASK-010):** `PIIRedactionProcessor` is initially implemented as a Langfuse SDK callback pre-filter in `observability/redaction.py`, not an OTel `SpanProcessor`. The class name, behavior (pre-export redaction, drop on failure), and invariant are preserved. Full OTel `SpanProcessor` integration is the migration path for a future task.

#### 11.2 Stream split
* **Metrics → Prometheus** (numeric, low-cardinality, 90 d).
* **Traces → Tempo + Langfuse** (Tempo = system spans; Langfuse = LLM I/O + scores; both PII-redacted).
* **Logs → Loki** (structured JSON, 14 d).
* **Audit → tamper-evident hash chain** (Doc #12 §17).

#### 11.3 Langfuse score wiring
For every campaign, the Critic emits `langfuse.score(name="quality_overall", value=…)`; Safety emits `name="safety_action"` (categorical); CLIP emits `name="clip_cosine"`. These scores are queryable cross-trace and feed dashboard G-01 directly.

#### 11.4 PII redaction (re-stated invariant)
`PIIRedactionProcessor` runs **before** the Langfuse exporter (PRD §Observability; Doc #12 §18); failure of the processor must drop the trace, not export it un-redacted. Implemented as a Langfuse SDK callback pre-filter in TASK-010 (`observability/redaction.py`); OTel `SpanProcessor` migration path preserved. Tested by AT-093.

#### 11.5 Sampling
* Production traces: **10 % sampled** (PRD §Observability) by `thread_id` hash mod 10 (deterministic — same thread always sampled or not).
* Errors and Safety blocks: **100 %** (override sampling).
* Eval/calibration runs: **100 %** (tagged `env=eval`).

---

### 12. Online Monitoring Dashboards (Grafana)

| ID | Title | Audience | Key panels |
|----|-------|----------|------------|
| G-01 | **Quality Pulse** | Creator + DS | K-Q1 Critic avg, K-Q2 approval rate, K-Q3 ρ trend, rubric heatmap |
| G-02 | **Critic Calibration** | DS | Online surrogate ρ, nightly ρ, residual MAD, per-dim ρ_d |
| G-03 | **Safety Posture** | Security + DS | P/R trend, per-category R, FP-review ratio, canary status |
| G-04 | **Cost & Budget** | Creator + DevOps | Per-campaign $ vs cap, 80 % warn, per-agent cost share, M-032 7-d trend |
| G-05 | **Latency & Critical Path** | DevOps | p50/p95 full cycle, per-agent blocking time, stretch-mode breakdown |
| G-06 | **Visual / CLIP** | DS | CLIP cos histogram vs τ, VLM agreement rate, drift indicator |
| G-07 | **Drift & Decay** | DS | PSI on inputs, embedding-cluster shift, golden-set staleness |
| G-08 | **Closed-Loop Health** | Product | Feedback ingest rate, memory-write success, next-run delta lift |

Dashboards are stored as code in `ops/grafana/dashboards/*.json` and provisioned via `grafana-provisioning` ConfigMap; CI lints them with `grafana-dashboard-linter`.

---

### 13. Drift, Decay & Anomaly Detection

#### 13.1 What we monitor for drift

| Surface | Signal | Statistic | Threshold | Alert |
|---------|--------|-----------|-----------|-------|
| **Input topics** (Scout) | topic-embedding distribution | PSI | > 0.2 | `InputDistributionDrift` |
| **Writer outputs** | length, readability (Flesch), entropy | KS test vs. 30-d baseline | p < 0.01 | `WriterStyleDrift` |
| **Critic scores** | per-dim distribution | Wasserstein-1 | > 8 pts | `CriticScoreDrift` |
| **Safety blocks** | block-rate, category mix | EWMA z-score | |z| > 3 | `SafetyDistributionDrift` |
| **CLIP scores** | cosine histogram | KL-div vs. baseline | > 0.15 | `CLIPDriftLow` (re-Doc #11) |
| **Cost** | $/piece distribution | EWMA z-score | z > 3 | `CostAnomaly` |
| **Latency** | p50 full cycle | rolling diff | > +20 % | `LatencyRegression` |
| **Feedback** | sentiment polarity | EWMA z-score | z < −3 | `FeedbackTurningNegative` |

Implementation: `evidently` 0.5 daily report + Prometheus exporter (`evidently-prom-bridge`); reports archived in MinIO under `eval/drift/<date>.html` for audit.

#### 13.2 Decay model
Each calibrated artefact (Critic prompt, Safety prompt, CLIP threshold, golden set) has a **half-life** policy:
* Critic prompt: re-calibrate every 30 d or on model swap.
* Safety prompt: re-calibrate every 14 d or on category-mix shift.
* CLIP threshold: re-calibrate every 30 d.
* Golden set freshness: alert if newest item > 90 d old.

#### 13.3 Anomaly playbook
On any drift alert, the on-call (a) inspects G-07, (b) opens an incident ticket with the Evidently report attached, (c) decides among {investigate, recalibrate, rollback, accept-and-baseline}; (d) decisions ≥ recalibrate require an ADR if they change a frozen anchor.

---

### 14. Regression Gates & Rollout Policy

#### 14.1 Gate ladder (per merge / per release)

| Gate | When | Pass criterion | Source | Block? |
|------|------|----------------|--------|--------|
| RG-01 Lint + types + unit | per PR | ruff/mypy/pytest -m unit green | Doc #6 | yes |
| RG-02 Contract tests | per PR | Pydantic frozen-anchors byte-equal (Doc #7 §24) | Doc #7 | yes |
| RG-03 Prompt suite | per prompt PR | promptfoo green + assertions (Doc #8 §17) | Doc #8 | yes |
| RG-04 Critic Spearman | nightly + per model/prompt PR | ρ ≥ 0.70 + CI lower ≥ 0.60 | §6.3 | yes |
| RG-05 Safety P/R | nightly + per safety PR | P ≥ 0.95 AND R ≥ 0.95 | §7.3 | yes |
| RG-06 CLIP calibration | weekly + per visual PR | τ ∈ [0.83, 0.88], J ≥ 0.70 | §8.3 | yes |
| RG-07 E2E happy path | per release | full cycle green on staging | Doc #9 | yes |
| RG-08 Cost regression | nightly | M-032 ≤ $12 over last 7 d | §9 | warn |
| RG-09 Latency regression | nightly | p50 ≤ 45 m over last 7 d | §10 | warn |
| RG-10 Drift report clean | nightly | no `*Drift*` alerts pending | §13 | warn |
| RG-11 Security scan | per release | Doc #12 §16 17-gate pipeline green | Doc #12 | yes |

Gates RG-04 / RG-05 / RG-06 are the **eval-block gates** referenced in PRD §Evaluation Strategy.

#### 14.2 Rollout policy
1. **Shadow** — new prompt/model runs in parallel on every nth campaign with output discarded; metrics tracked under `env=shadow`.
2. **Canary** — promoted to 10 % of campaigns (deterministic by `thread_id` hash) for 48 h; auto-rollback if any blocking gate breaches.
3. **Promote** — 100 % rollout; previous version retained as `last-known-good` for 14 d.

#### 14.3 Auto-rollback triggers
* Any RG-04/05/06 hard-fail.
* Two consecutive `BudgetCapBreached` events in 24 h.
* `SafetyCanaryMissed` P1.
* Critic online surrogate divergence > 0.20 for 6 h.

---

### 15. A/B Testing & Champion–Challenger

#### 15.1 Framework
* Traffic split is deterministic by `thread_id` hash (no per-request randomness — preserves replay determinism, Doc #9 §7).
* Minimum sample: **30 campaigns per arm** for K-Q1/K-Q2; **100** for safety; **60** for CLIP — sized for 80 % power at MDE = 0.05 ρ on Spearman.
* Stop rules: pre-registered SPRT (sequential probability ratio test) on Critic ρ uplift; max horizon 14 d.
* Winner promotion requires:
  * Δ ρ ≥ +0.02 (or non-inferiority within −0.01 if cost saving justifies),
  * No Safety/Cost/Latency regressions,
  * Human Checkpoint approval-rate non-inferior.

#### 15.2 Champion–challenger record
Each test logs to `eval/ab/<test_id>.yaml` with arms, metrics, decision, ADR link if it changed a frozen anchor. The `eval/ab/INDEX.md` is auto-regenerated.

---

### 16. Continuous-Improvement Closed Loop

#### 16.1 Loop topology
```mermaid
flowchart LR
    Pub[Publisher] --> Plat[Platforms<br/>Medium · WeChat · X]
    Plat -->|Engagement metrics| Analyst[Performance Analyst]
    User[User Feedback] --> Buffer[(RawFeedbackBuffer<br/>24 h)]
    Buffer -->|sanitised| Analyst
    Analyst -->|insights| Mem[(Memory Layer<br/>Chroma)]
    Mem --> Sup[Supervisor]
    Sup --> Next[Next campaign]
    Next --> Pub
    classDef hot fill:#5dadec,stroke:#5dadec
    class Mem,Sup hot
```

#### 16.2 Loop-closure metric (K-F1)
For every piece of feedback the Analyst ingests, a `loop_intent` record is created (`{feedback_id, target_prompt_or_param, expected_delta}`); within 30 d we measure whether subsequent runs reflect that delta (e.g., reduced verbosity → length distribution shift). M-052 `pred17ator_feedback_closed_loop_ratio` ≥ 0.60 target.

#### 16.3 Memory-write hygiene
* Every Analyst memory write carries provenance (`source=feedback|engagement|critic_post_mortem`, `confidence`, `decay_at`).
* Memory entries auto-decay after 180 d unless re-affirmed.
* Supervisor reads only memory entries with `confidence ≥ 0.6` (Pipeline Spec §Memory Flow).

#### 16.4 Anti-feedback-poisoning
PRD §Security mandates Analyst output sanitisation; here we add an **eval guard**: feedback that would, if ingested, push K-Q1/K-Q3 below threshold on a replay of the last 10 golden items is **quarantined** for human review (defence against adversarial feedback).

---

### 17. Human-in-the-Loop Evaluation Cadence

| Cadence | Activity | Owner | Output |
|---------|----------|-------|--------|
| **Per-piece** | Human Checkpoint approval/edit | Creator | online surrogate signal (§6.5) |
| **Weekly** | 10-block FP review (Safety) | Security Lead | M-021 |
| **Weekly** | 10-allow review (Safety FN) | Security Lead | redteam additions |
| **Bi-weekly** | 5-piece blind re-rate (Critic) | DS + 1 SME | input to nightly ρ |
| **Monthly** | Golden-set IRR refresh | DS | α report |
| **Quarterly** | Reference-set & rubric review | Product + Brand | possible ADRs |
| **Annually** | External audit (SOC 2 / ISO 42001) | DPO + auditor | compliance report |

---

### 18. Reporting Cadence & Stakeholder Views

| Report | Frequency | Audience | Channel | Contents |
|--------|-----------|----------|---------|----------|
| Daily snapshot | every 09:00 local | Creator | Email + Streamlit `/eval/daily` | K-Q1, K-Q2, cost, latency, alerts |
| Weekly quality | Mondays | DS + Product | Markdown PR to `eval/reports/` | ρ trend, drift, A/B status |
| Monthly KPI | 1st of month | Stakeholders | PDF | Full KPI tree vs. targets |
| Release report | per release | All | GitHub release notes | gate results, ADR diff, golden-set diff |
| Incident report | per SEV | All | post-mortem doc | Doc #11 §22 template |
| Compliance report | annual | Auditor | dossier | per Doc #12 §24 |

---

### 19. Privacy in Evaluation

#### 19.1 Data minimisation
Evaluation pipelines receive **redacted** inputs: PII regex+NER+LLM redactor (Doc #12 §13) runs at the source. Golden labels never include raw user PII (§5.4).

#### 19.2 DSR support
A `RightToErasure` request triggers (a) deletion of the user's `RawFeedbackBuffer` records (already 24 h TTL), (b) deletion of any memory entries with that user as provenance, (c) re-issuance of any A/B reports that included those campaigns (under a tombstoned `dsr_redaction_tag`). SLAs per Doc #12 §13.

#### 19.3 Cross-border eval
Calibrations involving CN content run in a CN-region container with PIPL-bound DPAs; metrics (no content) flow back via aggregated counters only (Doc #12 §14).

#### 19.4 Eval secrets
LLM API keys for eval runs are scoped to a separate `eval-readonly` provider account with reduced rate limits and a sub-budget; keys never reach golden-dataset metadata. Rotation = 90 d (Doc #12 §7).

---

### 20. Tooling & Reference Implementations

#### 20.1 Library matrix

| Concern | Tool | Version | Pinned in |
|---------|------|---------|-----------|
| Statistical calibration | scipy + numpy | 1.14 / 2.x | `pyproject.toml` |
| ML regression | scikit-learn | 1.6 | `pyproject.toml` |
| Drift | evidently | 0.5 | `pyproject.toml` |
| Tracking | MLflow | 2.18 | `pyproject.toml` |
| Dataset versioning | DVC | 3.x | `pyproject.toml` |
| Prompt eval | promptfoo | 0.95+ | `package.json` |
| LLM-as-Judge harness | deepeval | 1.5 | `pyproject.toml` |
| RAG metrics (Phase 2) | ragas | 0.2 | `pyproject.toml` |
| CLIP | open_clip_torch | 2.30 | `pyproject.toml` |
| OTel | opentelemetry-sdk | 1.30 | `pyproject.toml` |
| Langfuse SDK | langfuse | 3.x | `pyproject.toml` |

#### 20.2 Reference: nightly orchestration
A single GitHub-Actions workflow `eval-nightly.yml` runs sequentially:
1. `dvc pull eval/`
2. `pytest -m calibration`
3. `python scripts/eval/calibrate_critic.py --gate`
4. `python scripts/eval/calibrate_safety.py --gate`
5. `python scripts/eval/calibrate_clip.py --gate` (weekly only)
6. `python scripts/eval/drift_report.py`
7. `mlflow run ...` to publish reports
8. On any non-zero exit: open issue + Slack `#eval-alerts`.

#### 20.3 Reference snippet — Spearman with bootstrap CI

```python
import numpy as np
from scipy.stats import spearmanr, bootstrap

def spearman_with_ci(critic: np.ndarray, human: np.ndarray, *, n_resamples: int = 1000, rng_seed: int = 1729):
    rho, _ = spearmanr(critic, human)
    res = bootstrap(
        (critic, human),
        statistic=lambda x, y: spearmanr(x, y).statistic,
        paired=True,
        vectorized=False,
        n_resamples=n_resamples,
        confidence_level=0.95,
        random_state=np.random.default_rng(rng_seed),
    )
    return rho, res.confidence_interval.low, res.confidence_interval.high
```

---

### 21. Phase 1 / 2 / 3 Evolution

| Capability | Phase 1 (MVP) | Phase 2 | Phase 3 |
|------------|---------------|---------|---------|
| Golden dataset size | 50 (Q) / 100 (S) / 60 (V) | 200 / 250 / 120 | 500 / 500 / 300 |
| Eval cadence | nightly | nightly + per-PR | continuous (every merge) |
| Drift detection | evidently daily | + online streaming | + active learning |
| A/B framework | manual deterministic | SPRT auto | multi-arm bandit |
| Closed-loop conversion target | 60 % | 75 % | 85 % |
| External audit | self-attested | SOC 2 Type 1 | SOC 2 Type 2 + ISO 42001 |
| RAG eval (ragas) | n/a | enabled | enabled + custom |
| Multimodal eval | CLIP only | CLIP + VLM | CLIP + VLM + style-GAN discriminator |
| Reporting | Markdown + Streamlit | + scheduled PDF | + customer-facing dashboard |

---

### 22. Open Evaluation Questions

| ID | Question | Owner | Decision-by | Mitigation today |
|----|----------|-------|-------------|------------------|
| OQ-E1 | Should the Critic's per-dim weights stay frozen post-Phase-2? | Product + DS | Phase 2 retro | weights frozen 25/20/20/15/10/5/5 |
| OQ-E2 | CN toxicity classifier: hybrid keyword + local model (ADR-0022 Accepted 2026-06-19) (placeholder in `safety-cn.yaml`) | Security Lead | Phase 1 close | dual-pass with regex + Grok-4 |
| OQ-E3 | Golden-set growth rate vs. annotation budget | DS | Phase 2 plan | quarterly +5 |
| OQ-E4 | Multi-arm bandit for prompt selection | DS | Phase 3 | deterministic A/B |
| OQ-E5 | Acceptable Spearman threshold if model latency drops 10× (cheap weaker judge with ensemble) | DS | Phase 2 | maintain 0.70 |
| OQ-E6 | Inter-language calibration parity (EN vs ZH) | DS | Phase 2 | independent calibration per locale |
| OQ-E7 | Public-facing transparency report | Product | Phase 3 | internal only |
| OQ-E8 | Evaluator-LLM cost cap (calibrations themselves consume budget) | DS + DevOps | Phase 1 close | $50/month sub-budget |

---

### 23. Traceability Matrix (PRD ↔ KPI ↔ Metric ↔ Gate ↔ Test)

| PRD Anchor | KPI | Metric(s) | Gate | Test/AT |
|------------|-----|-----------|------|---------|
| §Evaluation Strategy / Spearman ≥ 0.7 | K-Q3 | M-010..M-014 | RG-04 | AT-040, AT-041 |
| §Evaluation Strategy / Safety P/R ≥ 0.95 | K-S1, K-S2 | M-020..M-024 | RG-05 | AT-050, AT-051 |
| §Style Consistency / CLIP ≥ 0.85 | K-V1, K-V2 | M-040..M-043 | RG-06 | AT-060, AT-061 |
| §Success Metrics / Critic ≥ 88 | K-Q1 | M-001 | RG-08 (warn) | AT-042 |
| §Success Metrics / approval ≥ 85 % | K-Q2 | M-002 | RG-08 | AT-043 |
| §Cost Model / ≤ $12 avg | K-C1 | M-032 | RG-08 | AT-070 |
| §Cost Model / ≤ $20 cap | K-C2 | M-031, M-034 | RG-11 + alert | AT-071 |
| §NFRs / 45 min p50 | K-L1 | M-050 | RG-09 | AT-080 |
| §NFRs / 8 min stretch | K-L2 | M-051 | RG-09 | AT-081 |
| §NFRs / 99.5 % avail | K-A1 | M-055 | warn | AT-082 |
| §Observability / 10 % sampling + PII redact | — | M-060 | RG-11 | AT-093 |
| §Memory Layer / closed loop | K-F1 | M-052 | info | AT-090 |
| §Cycle Bounds / safety ≤ 2 → block | K-S3 | M-025 | RG-05 | AT-052 |
| §WeChat Policy Engine | — | M-026 | RG-05 | AT-053 |
| §Prompt-Injection Defence | — | M-027 (canary) | RG-05 | AT-054 |
| §Human Checkpoint / 30/60/120 | — | `pred17ator_latency_human_gate_seconds` | warn | AT-100 |

**Coverage check** (auto-verified by `scripts/eval/traceability_check.py`):
* 7/7 Original Requirements have ≥ 1 KPI ↔ Metric ↔ Gate row.
* 5/5 User Stories (US-01…US-05) have ≥ 1 row.
* All NFR clauses mapped.
* Zero orphan KPIs (every K-* row maps to ≥ 1 PRD anchor and ≥ 1 test).

---

### Appendix A — Metric Catalogue (M-001 … M-060)

> Each row: `id` · `name` · `type` · `unit` · `labels` · `KPI` · `source`. Truncated for brevity; full table in `eval/metrics.yaml`.

**Quality (M-001..M-019)**

| ID | Name | Type | Unit | Labels | KPI | Source |
|----|------|------|------|--------|-----|--------|
| M-001 | `pred17ator_quality_critic_score` | Histogram | score | agent, model, prompt_v | K-Q1 | Critic |
| M-002 | `pred17ator_quality_human_approval_ratio` | Gauge | ratio | platform | K-Q2 | HCK |
| M-010 | `pred17ator_quality_spearman_offline` | Gauge | rho | dataset_v | K-Q3 | nightly |
| M-011 | `pred17ator_quality_spearman_online` | Gauge | rho | window | K-Q3 surrogate | streaming |
| M-012 | `pred17ator_quality_per_dim_spearman` | Gauge | rho | dim | K-Q3 | nightly |
| M-013 | `pred17ator_quality_critic_mad` | Gauge | score | — | warn | nightly |
| M-014 | `pred17ator_quality_critic_residual_mad` | Gauge | score | — | warn | regression model |

**Safety (M-020..M-029)**

| ID | Name | Type | Unit | Labels | KPI | Source |
|----|------|------|------|--------|-----|--------|
| M-020 | `pred17ator_safety_precision_ratio` | Gauge | ratio | set | K-S1 | nightly |
| M-021 | `pred17ator_safety_recall_ratio` | Gauge | ratio | set | K-S2 | nightly |
| M-022 | `pred17ator_safety_per_category_recall` | Gauge | ratio | category | K-S2 | nightly |
| M-023 | `pred17ator_safety_block_rate` | Gauge | ratio | platform | K-S3 | runtime |
| M-024 | `pred17ator_safety_canary_missed_total` | Counter | count | — | gate | weekly |
| M-025 | `pred17ator_safety_iteration_block_total` | Counter | count | — | info | runtime |
| M-026 | `pred17ator_safety_wechat_policy_block_total` | Counter | count | — | info | runtime |
| M-027 | `pred17ator_safety_injection_canary_caught_total` | Counter | count | — | gate | runtime |

**Visual (M-040..M-049)**

| ID | Name | Type | Unit | Labels | KPI | Source |
|----|------|------|------|--------|-----|--------|
| M-040 | `pred17ator_visual_clip_cosine` | Histogram | cosine | ref | K-V1 | inline |
| M-041 | `pred17ator_visual_clip_pass_ratio` | Gauge | ratio | ref | K-V1 | inline |
| M-042 | `pred17ator_visual_clip_drift_ratio` | Gauge | ratio | — | K-V2 | weekly |
| M-043 | `pred17ator_visual_vlm_disagreement_ratio` | Gauge | ratio | — | warn | inline |

**Cost (M-030..M-039)**

| ID | Name | Type | Unit | Labels | KPI | Source |
|----|------|------|------|--------|-----|--------|
| M-030 | `pred17ator_cost_call_usd` | Counter | USD | agent, model | — | LiteLLM |
| M-031 | `pred17ator_cost_campaign_usd_total` | Gauge | USD | campaign_hash | K-C2 | LiteLLM |
| M-032 | `pred17ator_cost_per_piece_usd_avg` | Gauge | USD | phase | K-C1 | derived |
| M-033 | `pred17ator_cost_warn_threshold_ratio` | Gauge | ratio | — | warn | derived |
| M-034 | `pred17ator_cost_breach_total` | Counter | count | — | gate | LiteLLM |

**Latency / availability (M-050..M-059)**

| ID | Name | Type | Unit | Labels | KPI | Source |
|----|------|------|------|--------|-----|--------|
| M-050 | `pred17ator_latency_full_cycle_seconds` | Histogram | seconds | — | K-L1 | OTel |
| M-051 | `pred17ator_latency_stretch_cycle_seconds` | Histogram | seconds | — | K-L2 | OTel |
| M-052 | `pred17ator_feedback_closed_loop_ratio` | Gauge | ratio | — | K-F1 | analyst |
| M-055 | `pred17ator_availability_ratio` | Gauge | ratio | — | K-A1 | blackbox |

**Drift / system (M-060+)**

| ID | Name | Type | Unit | Labels | KPI | Source |
|----|------|------|------|--------|-----|--------|
| M-060 | `pred17ator_observability_pii_redaction_failures_total` | Counter | count | — | gate | exporter |
| M-061 | `pred17ator_drift_psi_score` | Gauge | psi | surface | warn | evidently |
| M-062 | `pred17ator_drift_kl_div` | Gauge | nats | surface | warn | evidently |

---

### Appendix B — Golden-Set Schema (reference YAML)

```yaml
# eval/golden_dataset.yaml — items truncated; full at golden_dataset@1.4.2
schema_version: "1.4.2"
hash: "sha256:…"
items:
  - id: GQ-0001
    locale: en
    platform: medium
    topic: "Edge AI security"
    raw_text_redacted: "<long-form 1200-word piece, PII-redacted>"
    rubric_human:
      accuracy: 92
      depth: 88
      clarity: 95
      engagement: 90
      originality: 80
      style_fit: 90
      visual_synergy: 85
      overall: 89.55
    raters: ["alice", "bob"]
    krippendorff_alpha: 0.81
    notes: "Reference exemplar for Phase 1."
```

```python
# Pydantic schema (eval/schemas.py)
from pydantic import BaseModel, Field, ConfigDict
class RubricHuman(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")
    accuracy: int = Field(ge=0, le=100)
    depth: int = Field(ge=0, le=100)
    clarity: int = Field(ge=0, le=100)
    engagement: int = Field(ge=0, le=100)
    originality: int = Field(ge=0, le=100)
    style_fit: int = Field(ge=0, le=100)
    visual_synergy: int = Field(ge=0, le=100)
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
```

---

### Appendix C — Glossary Delta

| Term | Definition |
|------|-----------|
| **Online surrogate ρ** | Streaming Spearman estimate computed from Human Checkpoint signals; <1 h lag. |
| **Krippendorff α** | Inter-rater reliability statistic ∈ [-1, 1]; ≥ 0.75 acceptable. |
| **PSI** | Population Stability Index — drift statistic on input/output distributions. |
| **Youden's J** | TPR − FPR; threshold optimisation for binary classifier calibration. |
| **SPRT** | Sequential Probability Ratio Test — for early-stopping A/B tests. |
| **Loop-closure metric** | Fraction of feedback items that produce a measurable downstream behavioural change. |
| **Last-known-good** | The most recent prompt/model version that passed all RG-04/05/06 gates. |
| **Frozen anchor** | A PRD-verbatim Pydantic model whose byte-equality is enforced by Doc #7 §24. |

---

*End of Document #13 — Evaluation & Monitoring Plan v1.0.*

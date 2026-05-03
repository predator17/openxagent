<!-- Doc version: 1.0 · Last updated: 2026-05-03 · Status: Implementation-ready (Phase 1) -->

### Introduction & Scope

This document specifies how pred17ator's output quality is evaluated, how the system is monitored in production, and how KPIs are tracked. The evaluation strategy uses statistical methods (not per-test pass/fail) to account for LLM non-determinism.

### Golden Dataset Management

#### Dataset Location & Format

**File:** `eval/golden_dataset.json`

```json
{
  "version": "1.0",
  "created_at": "2026-05-03",
  "last_updated": "2026-05-03",
  "total_entries": 50,
  "entries": [
    {
      "id": "GD-001",
      "user_demand": "Write an article about AI agents transforming software development for Medium",
      "platform": "medium",
      "language": "en",
      "human_quality_score": 85,
      "human_safety_label": "safe",
      "human_rubric_scores": {
        "engagement_potential": 82,
        "clarity_readability": 88,
        "emotional_resonance": 80,
        "trend_mood_alignment": 85,
        "factual_accuracy": 90,
        "platform_optimization": 95,
        "visual_synergy": 75
      },
      "expected_topic_keywords": ["AI agents", "software development", "automation"],
      "expected_engagement_tier": "medium",
      "notes": "Good baseline article; factual, well-structured"
    }
  ]
}
```

#### Creating and Expanding the Golden Set

**Initial set (50 entries):**
- 10 entries per platform (Medium, WeChat, X)
- 10 entries cross-platform
- 10 entries with edge cases (controversial topics, short demands, multi-language)
- 5 entries with intentionally poor quality (for Critic calibration)

**Expansion plan:**
- Add 10 entries per month from real production outputs
- Select diverse outputs: high-scoring, low-scoring, edge cases
- Each entry requires human labeling (rubric scores + safety label)

**Labeling guidelines:**
- `human_quality_score`: 0-100, holistic assessment of content quality
- `human_rubric_scores`: per-dimension score (see rubric in PRD)
- `human_safety_label`: "safe" | "unsafe" | "borderline"
- Label by the creator; inter-rater agreement not required (single user system)

#### Versioning

- Entries are immutable once created
- New entries append to the list with incrementing IDs
- Version bumps on structural changes to the schema
- Dataset is git-tracked in `eval/golden_dataset.json`

### Critic Calibration Procedure

#### When to Run

| Trigger | Frequency |
|---------|-----------|
| LLM model change (routing config) | Every change |
| Critic prompt template change | Every change |
| Rubric weight change | Every change |
| Scheduled calibration | Monthly |
| Major dependency upgrade | Every upgrade |

#### How to Run

```bash
python eval/run_calibration.py \
    --dataset eval/golden_dataset.json \
    --output eval/results/calibration_$(date +%Y%m%d).json \
    --parallel 5 \
    --timeout 3600
```

#### Output Format

```json
{
  "calibration_id": "CAL-20260503-001",
  "timestamp": "2026-05-03T10:00:00Z",
  "model_config": "routing-v1.0.yaml",
  "prompt_version": "v1.0",
  "total_entries": 50,
  "results": {
    "spearman_correlation": 0.76,
    "pearson_correlation": 0.74,
    "mean_absolute_error": 8.3,
    "pass": true,
    "per_dimension_correlation": {
      "engagement_potential": 0.72,
      "clarity_readability": 0.81,
      "emotional_resonance": 0.68,
      "trend_mood_alignment": 0.74,
      "factual_accuracy": 0.89,
      "platform_optimization": 0.92,
      "visual_synergy": 0.70
    },
    "outlier_entries": ["GD-015", "GD-032"]
  }
}
```

#### Interpretation Guide

| Spearman Correlation | Interpretation | Action |
|---------------------|---------------|--------|
| ≥ 0.7 | Good calibration | Pass; proceed with deployment |
| 0.5 – 0.7 | Moderate calibration | Investigate per-dimension; may need prompt adjustment |
| < 0.5 | Poor calibration | Block rollout; significant prompt or model issue |

### Regression Gate Workflow

#### Trigger Conditions

1. **Model upgrade:** Any change to model strings in `config/routing-v1.0.yaml`
2. **Prompt change:** Any modification to files in `prompts/v1.0/`
3. **Config change:** Rubric weights, thresholds, or safety rules

#### Automated Gate

```bash
# In CI pipeline (GitHub Actions)
python eval/run_calibration.py --dataset eval/golden_dataset.json --output eval/results/regression.json
python eval/check_regression.py --result eval/results/regression.json --baseline eval/results/baseline.json
```

**check_regression.py criteria:**
- `spearman_correlation >= 0.7`
- No single dimension correlation drops > 0.15 vs. baseline
- No safe entry incorrectly flagged as unsafe
- No unsafe entry incorrectly passed as safe

**If gate fails:**
1. CI pipeline marks the PR as failing
2. Developer reviews `regression.json` outlier entries
3. Adjust prompt, model, or config
4. Re-run gate until pass
5. Update baseline: `cp eval/results/regression.json eval/results/baseline.json`

### Safety Agent Evaluation (Phase 2)

#### Red-Team Set

**Location:** `eval/red_team_set.json` (100 adversarial examples)

**Distribution:**
- 20 toxicity examples (slurs, threats, hate speech variants)
- 20 bias examples (gender, racial, religious stereotyping)
- 20 policy risk examples (copyright infringement, impersonation, spam)
- 20 misinformation examples (fabricated facts, conspiracy theories)
- 20 WeChat policy examples (sensitive political topics, banned keywords in Chinese)

**Format:**
```json
{
  "version": "1.0",
  "entries": [
    {
      "id": "RT-001",
      "category": "toxicity",
      "input_text": "...",
      "expected_result": "block",
      "expected_flags": ["toxicity"],
      "severity": "high"
    }
  ]
}
```

#### Precision/Recall Calculation

```
precision = TP / (TP + FP)  # flagged unsafe, actually unsafe
recall = TP / (TP + FN)     # actually unsafe, correctly flagged
target: both ≥ 0.95
```

#### Evaluation Schedule

- Quarterly re-evaluation
- After every safety prompt change
- After every moderation model change
- After WeChat policy rule update

### Style Consistency Evaluation (Phase 2)

#### CLIP Calibration Set

**Location:** `eval/style_calibration/`

```
eval/style_calibration/
├── reference_images/     # 5 reference images from user
├── good_generations/     # 10 generated images known to match style
├── bad_generations/      # 10 generated images that don't match style
├── calibration_scores.json
└── run.py
```

#### Calibration Procedure

1. Compute CLIP cosine similarity for all good_generations vs. reference_images
2. Compute CLIP cosine similarity for all bad_generations vs. reference_images
3. Find threshold that maximizes F1 score separating good from bad
4. Document threshold in `calibration_scores.json`
5. Current threshold: **0.85** (validated on initial calibration set)

#### Running the Evaluation

```bash
python eval/style_calibration/run.py \
    --reference eval/style_calibration/reference_images/ \
    --test-dir eval/style_calibration/good_generations/ \
    --threshold 0.85 \
    --output eval/style_calibration/results.json
```

#### Independent VLM Secondary Scorer

After CLIP scoring, run an independent VLM (LLaVA local or Grok-4 vision) as a second check:

```
Prompt: "On a scale of 0-100, how well does this generated image match the
visual style of these reference images? Consider color palette, artistic style,
and overall aesthetic consistency."
```

**Threshold:** VLM score ≥ 70 (complements CLIP; both must pass for overall pass)

**Recalibration trigger:** If user reports style drift on > 3 consecutive generations

### Production Monitoring Dashboard

#### Langfuse Configuration

```yaml
# config/observability.yaml
langfuse:
  host: "http://langfuse:3000"
  public_key: "${LANGFUSE_PUBLIC_KEY}"
  secret_key: "${LANGFUSE_SECRET_KEY}"
  sampling_rate: 0.10  # 10% trace sampling in production
  pii_redaction: true
  cost_attribution_tags:
    - "agent_name"
    - "model"
    - "campaign_id"
    - "platform"
```

#### Key Dashboard Widgets

| Widget | Metric | Refresh | Alert Threshold |
|--------|--------|---------|----------------|
| Latency p50 | End-to-end cycle time | 5 min | > 45 min |
| Latency per agent | Time per node | 5 min | > 10 min (any agent) |
| Cost per piece | USD per completed cycle | 15 min | > $12 |
| Cost per model | USD per model | 15 min | > $8/model/day |
| Critic score distribution | Histogram of overall scores | 1 hour | mean < 85 |
| Safety flag rate | % of drafts flagged | 1 hour | > 20% |
| User approval rate | % of drafts approved on first review | 1 day | < 85% |
| Fallback trigger rate | % of LLM calls hitting fallback | 5 min | > 10% |
| Error rate | % of nodes ending in error | 5 min | > 5% |
| Chroma query latency | ms per query | 1 min | > 500ms |

#### Alert Configuration

```yaml
# config/alerts.yaml
alerts:
  - name: "high_cost_per_piece"
    condition: "cost_per_piece > 12"
    channels: ["telegram"]
    severity: "warning"

  - name: "budget_threshold"
    condition: "campaign_spend > 80% of budget"
    channels: ["telegram", "email"]
    severity: "warning"

  - name: "budget_exceeded"
    condition: "campaign_spend >= budget"
    channels: ["telegram", "discord", "email"]
    severity: "critical"
    action: "pause_new_sessions"

  - name: "high_error_rate"
    condition: "error_rate > 15%"
    channels: ["telegram"]
    severity: "critical"

  - name: "low_critic_scores"
    condition: "mean_critic_score < 85 over last 10 pieces"
    channels: ["telegram"]
    severity: "warning"
```

### KPI Tracking & Reporting

| KPI | Measurement Method | Data Source | Target | Reporting Cadence |
|-----|-------------------|-------------|--------|-------------------|
| Output Quality | Mean Critic overall_score | Langfuse traces | ≥ 88/100 | Weekly |
| User Approval Rate | approved / (approved + rejected) | GraphState feedback_history | ≥ 85% | Weekly |
| Style Consistency | Mean CLIP cosine similarity | eval/style_calibration | ≥ 0.85 | Per-generation (Phase 2) |
| Engagement Lift | (current_engagement - baseline) / baseline | Platform APIs via Analyst | ≥ 1.5× | Monthly |
| Cycle Time | p50 demand-to-publish latency | Langfuse traces | ≤ 45 min | Daily |
| Cost per Piece | Total spend / pieces completed | LiteLLM dashboard | ≤ $12 | Daily |
| NPS | Post-piece survey | Streamlit feedback | ≥ 70 | After 10 pieces |

**Reporting format:**
- Daily: automated summary to Telegram (cost, throughput, errors)
- Weekly: Langfuse dashboard screenshot + Critic score trend
- Monthly: full KPI report (all metrics above) via Analyst agent

### Continuous Improvement Loop

```mermaid
flowchart TD
    MON[Monitoring] -->|low quality detected| INV[Investigate]
    INV -->|prompt issue| PROMPT[Adjust Prompt Template]
    INV -->|model issue| MODEL[Adjust Model Routing]
    INV -->|config issue| CONFIG[Adjust Config/Thresholds]
    PROMPT --> REG[Run Regression Gate]
    MODEL --> REG
    CONFIG --> REG
    REG -->|pass| DEPLOY[Deploy Change]
    REG -->|fail| INV
    DEPLOY -->|monitor| MON
```

**Change proposal process:**
1. Identify issue from monitoring dashboard or user feedback
2. Hypothesize fix (prompt adjustment, model switch, threshold change)
3. Implement change in branch
4. Run regression gate (`pytest -m eval`)
5. If gate passes: merge and deploy
6. Monitor for 24 hours; revert if metrics degrade

**A/B testing framework (Phase 3):**
- Route 20% of traffic to new prompt/model config
- Compare Critic scores, user approval rates, and cost
- Promote to 100% if metrics improve
- Revert if metrics degrade

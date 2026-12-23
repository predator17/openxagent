# Changelog — `config/`

All notable changes to active YAML configuration files in `config/` are tracked here.
Format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/).

This file is validated at runtime by `pred17ator.config.loader.validate_changelog()`
(`uv run pred17ator doctor`): every active `config/*.yaml` identifier must have a
matching `## [<config-id>]` heading below.

---

## [default] - 2026-12-23

### Changed
- Standardized on 100% X-only runtime defaults (`cost.per_run_cap_usd: 5.0`, `warn_pct: 0.80`), unified `llm_fallback_chain` on `google/gemini-4-neon`, and preserved frozen cycle bounds (`editor_critic: 3`, `researcher: 2`, `human_editor: 5`, `safety: 2`).

---

## [models] - 2026-12-23

### Changed
- Unified defaults and all agent entries (`supervisor`, `scout`, `topic_selector`, `researcher`, `writer`, `visual_artist`, `editor`, `critic`, `safety`, `publisher`, `analyst`, `memory_pii`) on `google/gemini-4-neon` with Dual-Provider support (`openrouter` and direct Google `gemini` API) and default `"max"` thinking depth.

---

## [visual-providers] - 2026-12-23

### Changed
- Upgraded to `version: "2.0"` with OpenRouter and Direct Google Gemini API adapters for **`google/gemini-nano-banana-3`** (images) and **`google/gemini-omni-1.2-flash`** (default video with native synchronized audio; `google/veo-3.1-lite` used only as fallback when OpenRouter video storage is off), alongside offline `llm.image_gen` (SVG) and local `ffmpeg.video` fallbacks.

---

## [routing-v1.0] - 2026-12-23

### Changed
- Finalized strictly descending priority rules (`100` down to `5`) covering `scout`, `topic`, `topic_checkpoint`, `researcher` (including Critic-triggered `P-07` citation repair), `writer`, `visual`, `critic`, `editor`, `safety`, `human`, `publisher`, and `phase3_enabled`-gated `analyst` -> `end`.

---

## [cycle-policy-v1.0] - 2026-12-23

### Changed
- Confirmed externalized cycle limits loaded by `graph/cycle_bounds.py` (`editor_critic: 3`, `researcher: 2`, `human_editor: 5`, `safety: 2`), `delta_critic_threshold: 5.0`, and per-counter exhaustion targets (`human` for `editor_critic`/`researcher`/`safety`, `end` for `human_editor`).

---

## [thresholds] - 2026-12-23

### Changed
- Maintained quality thresholds across `visual` (`clip_min: 0.85`), `critic` (`spearman_min: 0.70`, `min_factual_accuracy: 0.90`), `safety` (`precision_min: 0.95`, `recall_min: 0.95`), `writer` (`min_readability_score`, `max_repetition_ratio`), and `topic_selector` (`weight_virality: 0.5`, `weight_mood_alignment: 0.3`, `weight_novelty: 0.2`, `num_proposals: 3`).

### Removed
- Removed obsolete long-form article `min_word_count` and `max_word_count` fields from `writer` (100% X-only).

---

## [pii-rules-v1.0] - 2026-12-23

### Changed
- Maintained externalized PII redaction rules (`email`, `phone`, `api_key`, Luhn-validated `credit_card`, `government_id`, `date_of_birth`, `ipv4`, `mac`, `ipv6`) and redaction tokens loaded by `memory/pii_rules.py`.

---

## [resilience-v1.0] - 2026-12-23

### Changed
- Maintained retry (`max_attempts: 3`, exponential backoff `1000ms` to `30000ms`) and circuit-breaker (`failure_threshold: 5`, `recovery_timeout_ms: 60000`, `half_open_max_calls: 1`) policies loaded by `tools/resilience.py`.

---

## [prompts.lock] - 2026-12-23

### Changed
- Pinned all 16 active `prompts/v1.0/**/*.yaml` templates by version and `sha256:` digest for fail-closed `PromptLoader` verification (removed dead `P-30.guardrails.injection_check`; `InjectionGuard` is deterministic).

### Removed
- Removed deprecated config entries for deleted `critic-rubric-v1.0.yaml` (frozen directly in `models/critic.py`) and `perf-budgets-v1.0.yaml` (unused in runtime `src/`).

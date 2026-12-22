# Changelog — config/

All notable changes to configuration files in `config/` are documented here.
Format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/).

This file is governed by **BR-19**: every config change must have a corresponding
entry here and a semver-bumped filename (for versioned configs).

---

## [default / models / visual-providers / routing-v1.0] - 2026-12-22 (Round 2: Dual Provider, Max Thinking Level & Google Omni 1.2 Flash)

### Added
- `models.yaml` / `default.yaml`: added Dual-Provider support (`openrouter` and direct Google `gemini` API), `thinking_level` defaulting to `"max"` (dynamically resolving `"xhigh"` on `gemini-4-neon`/`hydrogen`, `"high"` on `gemini-4-carbon`/`argon`/`gemini-3*`, and `"max"` via `extra_body` on OpenRouter models supporting it), and auto-bumped `max_tokens >= 16384` / `timeout_s >= 180s` under high reasoning effort.
- `visual-providers.yaml` (bumped to `v2.0`): added direct Google Gemini API adapters (`gemini.image` for `gemini-nano-banana-3`, `gemini.video` via Interactions API for `gemini-omni-1.2-flash`) and upgraded default video model from `google/veo-3.1-lite` to **`google/gemini-omni-1.2-flash`** (`google/gemini-omni-1.2-flash-20261105`, default `4s` @ `720p` `16:9` with native synchronized audio always on; pricing `$0.023172/s` 360p, `$0.069504/s` 720p, `$0.104256/s` 1080p, `$0.208512/s` 4K).
- `prompts.lock.yaml`: refreshed SHA-256 digest for `P-13.visual_artist.image_prompt` after Omni 1.2 Flash prompt update.
- `routing-v1.0.yaml` / `thresholds.yaml`: standardized Critic green quality gate cleanly at `85.0` (`critic_quality_min`).

---

## [default] - 2026-12-22 (X-only & Gemini Neon unification)

### Changed
- `default.yaml`: lowered `cost.per_run_cap_usd` to `5.0`, removed `wechat_always_requires_approval`, unified `llm_fallback_chain` to `google/gemini-4-neon`.
- `models.yaml`: unified all 12 agents and defaults to `google/gemini-4-neon`.
- `visual-providers.yaml`: replaced legacy providers with `openrouter.image` (`google/gemini-nano-banana-3`), `openrouter.video` (`google/veo-3.1-lite`), and explicit offline fallbacks (`llm.image_gen`, `ffmpeg.video`).
- `routing-v1.0.yaml`: fixed priority inversions (`P65`/`P50`/`P45`/`P8`/`P4`/`P35`/`P3`) and added `topic_checkpoint`, `visual`, `safety`, and `critic -> researcher` rules.
- `prompts.lock.yaml`: removed `P-10` (`draft_wechat`), replaced `P-09`/`P-24` with X-only variants (`draft_x`, `x_format`), added `P-13` (`visual_artist.image_prompt`) and `P-21` (`safety.safety_eval`), fixed `P-12`, and added SHA-256 hashes.

### Removed
- `safety-cn-v1.0.yaml`: removed WeChat/China safety config (system is 100% X-only).

---

## [default] - 2026-06-19 (integrity audit)

### Changed
- `default.yaml` `cycle_bounds` -- keys realigned to the authoritative Doc #7
  §12.2 frozen set (`editor_critic: 3`, `researcher: 2`, `human_editor: 5`,
  `safety: 2`). Removed the drifted `visual_artist` / `writer_safety` keys
  (which never existed in the runtime `IterationKey` Literal) and the
  contract-violating `researcher: 5` (limit is 2). `config/models.py`
  `CycleBoundsConfig` updated to match.

## [routing-v1.0] - 2026-06-19 (integrity audit)

### Changed
- `routing-v1.0.yaml` -- the `published -> analyst` rule (priority 3) is now
  gated on `phase3_enabled == true` so it can never mask the Phase-1/2
  `published -> end` termination rule. The Supervisor exposes a new
  `phase3_enabled` state var (defaults False).

## [default] - 2026-05-17

### Added
- `default.yaml` `human_checkpoint` section -- added `wechat_always_requires_approval: true` (BR-01, FR-08.4) and `notification_sla_seconds: 30` (BR-13) fields for TASK-023 Human Checkpoint implementation.
- `config/models.py` `HumanCheckpointConfig` -- added `wechat_always_requires_approval: bool = True` and `notification_sla_seconds: int = 30` fields.

## [routing-v1.0] - 2026-05-17

### Changed
- `routing-v1.0.yaml` -- replaced simplified editor/critic cycle rules with
  HLD §7.1-specified rules using `last_node`, `delta_critic_pct`, and
  `critic_has_run` conditions. Fixes priority ordering so Critic runs before
  Editor in the E↔C cycle. Source: TASK-022 D1.

## [cycle-policy-v1.0] - 2026-05-17

### Added
- `cycle-policy-v1.0.yaml` -- externalized cycle policy config. Contains
  CYCLE_LIMITS, delta_critic_threshold, and cycle exhaustion behaviors,
  previously hardcoded in `cycle_bounds.py`. Source: TASK-022 §2.4 step 4a.

## [critic-rubric-v1.0] - 2026-05-17

### Added
- `critic-rubric-v1.0.yaml` -- frozen 7-dimension Quality Critic rubric
  weights (engagement 0.25, clarity 0.20, emotional 0.20, trend 0.15,
  factual 0.10, platform 0.05, visual 0.05), per-dimension targets,
  version 1.0, and change-control metadata (ADR-0017).
  Source: TASK-021, Doc #3 S20, Doc #7 S10.

## [prompts.lock] - 2026-05-17

### Changed
- `prompts.lock.yaml` -- added P-14 (critic/rubric_eval) and P-15
  (critic/delta_explain) version pins for Quality Critic agent prompts.
  Source: TASK-021, Doc #8 P-14, P-15.

---

## [models] - 2026-05-15

### Added
- `models.yaml` -- memory_pii: new agent entry with model `x-ai/grok-4.3`,
  temperature 0.0, max_tokens 800, timeout 30s. Single source of truth for
  LLM moderation model. Source: TASK-017.8 D7.

### Changed
- `models.yaml` -- scout: hardcoded defaults aligned to temperature 0.5,
  max_tokens 4096 (matching models.yaml). Source: TASK-017.8 D8.
- `models.yaml` -- supervisor LLM fallback: temperature 0.0, max_tokens 2048
  (matching models.yaml supervisor entry). Source: TASK-017.8 D9.
- `pii_redact.yaml` -- fallback_chain updated from `anthropic/claude-sonnet-4-6`
  to `x-ai/grok-4.3` (matching models.yaml memory_pii entry). Source: TASK-017.8 F10.
- `signal_extract.yaml` -- temperature 0.3 to 0.5, max_output_tokens 2048 to
  4096 (matching models.yaml scout entry). Source: TASK-017.8 F6.

---

## [models] - 2026-05-14

### Changed
- `models.yaml` -- supervisor: model changed from `x-ai/grok-4` to
  `anthropic/claude-opus-4-7`, temperature from 0.3 to 0.0, fallback chain
  reordered with Claude Opus primary. Aligns with Doc #7 §20.1 (MUST),
  HLD §4.1, Doc #8 §15, PRD (high-stakes agents). Source: TASK-017.5 C2.
- `models.yaml` -- topic_selector: model changed from `x-ai/grok-4` to
  `deepseek/deepseek-chat`, temperature from 0.4 to 0.5, fallback chain
  reordered with DeepSeek primary. Aligns with HLD §4.1 "DeepSeek
  (cost-tier)". Source: TASK-017.5 C3.
- `models.yaml` -- defaults fallback chain: `minimax/maximize` changed to
  `minimax/abab7-chat` to match Doc #8 §15 and OpenRouter model ID.
  Source: TASK-017.5 pre-implementation fix.

---

## [thresholds] - 2026-05-13

### Added
- `thresholds.yaml` — Topic Selector ranking weights section
  (`weight_virality`, `weight_mood_alignment`, `weight_novelty`,
  `default_novelty`, `num_proposals`). Source: Doc #4 FR-01.4, TASK-017.

---

## [default] - 2026-05-09

### Added
- `default.yaml` — baseline runtime config with cycle bounds, thresholds,
  cost cap, human checkpoint escalation, and LLM fallback chain.
  Source: Doc #6 section 18.1.

## [routing-v1.0] - 2026-05-09

### Added
- `routing-v1.0.yaml` — Supervisor deterministic routing rules.
  Source: PRD Supervisor Design; Doc #4 FR-12.1.

## [safety-cn-v1.0] - 2026-05-09

### Added
- `safety-cn-v1.0.yaml` — WeChat/China-specific safety thresholds.
  Source: Doc #4 AC-09.4.

## [thresholds] - 2026-05-09

### Added
- `thresholds.yaml` — quality thresholds for visual, critic, safety,
  and writer evaluation stages.
  Source: Doc #6 section 18.1; PRD NFRs.

## [models] - 2026-05-09

### Added
- `models.yaml` -- per-agent model routing with primary model, temperature,
  and token limits.
  Source: Doc #8 section 15.

## [prompts.lock] - 2026-05-10

### Added
- `prompts.lock.yaml` -- prompt version pinning lockfile for fail-closed
  prompt loading (TASK-007). Maps prompt IDs to approved versions.
  Source: Doc #8 section 6.

## [models] - 2026-05-10

### Changed
- `models.yaml` -- migrated to full OpenRouter model slugs (e.g. `x-ai/grok-4`,
  `anthropic/claude-opus-4-7`, `zhipu/glm-4-plus`, `minimax/maximize`,
  `deepseek/deepseek-chat`). Added per-agent `fallback_chain` field per
  ADR-0009 (frozen chain order) and ADR-0010 (high-stakes model preference).
  Source: TASK-008 drift resolution.

## [pii-rules-v1.0] - 2026-05-11

### Added
- `pii-rules-v1.0.yaml` -- externalized PII rule definitions for the
  memory-level redaction pipeline. Regex patterns, redaction tokens,
  NER entity mappings per Doc #12 ss13.1.
  Source: TASK-012.

### Added
- `ModelRoutingEntry.fallback_chain` -- optional per-agent fallback chain
  list in `config/models.py`. Defaults to empty (uses global default chain).

## [resilience-v1.0] - 2026-06-18

### Added
- `resilience-v1.0.yaml` -- retry + circuit-breaker thresholds (HLD §15, TASK-038). Contains `retry` block (max_attempts=3, exponential backoff) and `circuit_breaker` block (failure_threshold=5, recovery_timeout_ms=60000).

## [perf-budgets-v1.0] - 2026-06-19

### Added
- `perf-budgets-v1.0.yaml` -- NFR performance budgets for TASK-046 (full cycle p50 ≤ 45min, no-video ≤ 12min, Supervisor decision p95 ≤ 200ms, 5 concurrent sessions, 20 pieces/day).

## [visual-providers] - 2026-06-19

### Added
- `visual-providers.yaml` -- ADR-0035 available diffusion model providers (Google Imagen 3, Grok Imagine, Flux, MiniMax Video). User-selectable via Streamlit UI.

## [models-v2.0] - 2026-06-20

### Changed
- All agents switched to `anthropic/claude-fable-5` (user preference, ADR-0035).
- Fallback chain updated: Fable 5 → `x-ai/grok-4.3` → `z-ai/glm-5.2` → `deepseek/deepseek-v4-pro`.
- Model IDs verified against OpenRouter API.

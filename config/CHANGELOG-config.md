# Changelog — config/

All notable changes to configuration files in `config/` are documented here.
Format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/).

This file is governed by **BR-19**: every config change must have a corresponding
entry here and a semver-bumped filename (for versioned configs).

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

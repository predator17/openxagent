# Prompt Changelog

All notable changes to prompt YAML files are documented here.
Format follows [Keep a Changelog](https://keepachangelog.com/).

## [1.0.3] - 2026-05-18

### Added
- P-24.publisher.medium_format v1.0 -- Medium-specific pre-publish formatting
  prompt. Takes approved WriterOutput draft markdown, title, and tags; returns
  formatted JSON ready for Medium API adapter. Source: TASK-024.

## [1.0.2] - 2026-05-17

### Added
- P-27.human_checkpoint.notification v1.0 -- Jinja2 notification template for
  Human Checkpoint interrupt. Renders draft summary, critic score, safety verdict,
  escalation tier, and action links (approve/reject/feedback). Source: TASK-023.

## [1.0.1] - 2026-05-17

### Added
- P-12.writer.partial_regen v1.0 -- Writer partial section regeneration prompt.
  Triggered when Critic flags a section as un-fixable; Editor dispatches P-12
  to regenerate only the flagged section rather than the full draft.
  Source: TASK-022 D1 (P-12 deferral chain from TASK-019/TASK-020).

## [1.0.0] - 2026-05-10

### Added
- P-01.scout.signal_extract v1.0 -- Trend & Mood Scout signal extraction prompt.
- P-03.supervisor.route v1.0 -- Supervisor LLM fallback routing prompt.
- P-05.topic.select v1.0 -- Topic Selector ranking prompt.
- P-09.writer.draft_medium v1.0 -- Writer Medium article draft prompt.
- P-30.guardrails.injection_check v1.0 -- Pre-Supervisor injection guard prompt.
- Initial prompt directory structure under `prompts/v1.0/`.
- `_macros/` directory for future Jinja2 macro templates.

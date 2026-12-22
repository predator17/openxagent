# Prompt Changelog

All notable changes to prompt YAML files are documented here.
Format follows [Keep a Changelog](https://keepachangelog.com/).

## [1.2.0] - 2026-12-22

### Changed
- `P-13.visual_artist.image_prompt` v1.0 refreshed & SHA-256 re-locked in `config/prompts.lock.yaml` for **Google Nano Banana 3** (`google/gemini-nano-banana-3`) and **Google Omni 1.2 Flash** (`google/gemini-omni-1.2-flash`, native synchronized audio, 3–15s, 360p–4K) across both OpenRouter and Direct Google Gemini API.
- Documented server-side `<thinking>...</thinking>` stripping in `LLMGateway` / `_json_fixer.py` under default Maximum (`"max"`) Thinking Level.

## [1.1.0] - 2026-12-22

### Added
- `P-09.writer.draft_x` v1.0 — X-native single post and connected thread drafting prompt.
- `P-13.visual_artist.image_prompt` v1.0 — Visual Director prompt for Google Nano Banana 3 images and Google Veo 3.1 Lite short clips.
- `P-21.safety.safety_eval` v1.0 — X content safety & policy evaluation prompt.
- `P-24.publisher.x_format` v1.0 — X pre-publish formatting verification prompt.

### Changed
- Fixed `P-12.writer.partial_regen` v1.0 to conform strictly to `PromptFile` schema (list-formatted `variables`, required metadata fields).
- Unified all prompt `fallback_chain` entries to `google/gemini-4-neon` and removed double `| tojson` encoding.
- Updated `P-15.critic.delta_explain` to accept `current_critic` alongside `previous_critic`.

### Removed
- `P-09.writer.draft_medium`, `P-10.writer.draft_wechat`, `P-24.publisher.medium_format` (system is 100% X-only).

## [1.0.3] - 2026-05-18

### Added
- P-24.publisher.medium_format v1.0, P-27.human_checkpoint.notification v1.0, P-12.writer.partial_regen v1.0.

## [1.0.0] - 2026-05-10

### Added
- Initial prompt catalog (`P-01`, `P-03`, `P-05`, `P-06`, `P-07`, `P-08`, `P-08b`, `P-14`, `P-15`, `P-28`, `P-30`).

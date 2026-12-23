# Changelog

All notable changes to **`pred17ator`** are documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

---

## [Unreleased]

### Added

- **Open-Source Governance Suite:** Added `SECURITY.md`, `CONTRIBUTING.md`, `CODE_OF_CONDUCT.md`, `CHANGELOG.md`, structured GitHub Issue Forms (`.github/ISSUE_TEMPLATE/`), `.github/PULL_REQUEST_TEMPLATE.md`, and `.github/dependabot.yml`.
- **Wheel Packaging & PEP 561 Typing:** Bundled `config/` and `prompts/` into built wheels (`pred17ator/_bundled/{config,prompts}`) with a unified `_paths.py` resolver, added `src/pred17ator/py.typed`, and added a `package-smoke` wheel verification job to CI.
- **Optional Studio Bearer Auth (`PRED17_STUDIO_API_TOKEN`):** Added constant-time bearer authentication on `/api/*` and WebSocket streams, plus a fail-closed guard refusing non-loopback `pred17ator serve --host` bindings unless `PRED17_STUDIO_API_TOKEN` is configured (or `--allow-unauthenticated-lan` is explicitly passed).
- **Frontend External URL Safety (`safeExternalUrl`):** Added strict `http:` / `https:` URL validation across all external `<a href>` links and OAuth redirects in the Studio SPA.

### Changed

- **Slimmer Default Dependency Footprint:** Moved optional `sentence-transformers` into the `[embeddings]` extra so default installs stay lightweight while keeping offline deterministic hashing as the default Chroma embedder.
- **Unified Loopback Default & Neutral Studio Preview:** Aligned `Settings.base_url` default on `http://127.0.0.1:8000` (matching OAuth 2.0 PKCE loopback presets), replaced the default disconnected X Composer preview handle with `@your_handle`, and standardized proxy placeholders in `.env.example` and `docs/operations.md`.
- **CI Hardening:** Added least-privilege top-level `permissions: { contents: read }` to `.github/workflows/pr.yml` and relaxed the Python toolchain version check from an exact patch assert to `>= 3.14`.
- **Living Documentation Sync:** Reconciled factual counts and architecture descriptions across all 5 living documents under `docs/`.

### Security

- **HMAC Approval Hardening:** Bound `thread_id`, `decision`, and `idempotency_key` into HMAC-SHA256 approval tokens; enforced fail-closed startup when `PRED17_HMAC_SECRET` is unset outside `dev`/`test`/`ci` (with ephemeral per-process secrets in dev/test); switched `GET /api/campaigns/{id}/approve|reject` to render an escaped, script-free HTML confirmation form submitting `POST`.
- **CSWSH, CSRF & Security Headers:** Enforced `Origin` allowlist checks on WebSocket streams (`1008` policy violation close), cross-site `Origin` / `Sec-Fetch-Site` checks on mutating routes and OAuth start, and global ASGI security headers (`X-Frame-Options: DENY`, `X-Content-Type-Options: nosniff`, `Referrer-Policy: no-referrer`, strict `Content-Security-Policy`).
- **SSRF & Local File Read Confinement:** Added shared `validate_egress_url()` (HTTPS-only + DNS resolution requiring globally routable IPs) for remote media downloads and confined local `reference_image_uris` reads inside `drafts_dir`.
- **AST-Safe Routing Engine:** Replaced `eval()` in `agents/_rule_engine.py` with a strict AST-whitelisted boolean expression evaluator.
- **Transport, Sanitization & Persistence Hardening:** Enforced `ssl.create_default_context()` on SMTP TLS/STARTTLS; replaced regex SVG sanitization with `defusedxml` allowlist parsing; enforced a media extension allowlist and `Cache-Control: private, no-store` on `/api/media/{kind}/{filename}`; enforced member, 50 MB size, and JSON Schema checks on Chroma backup restore; wired the 53-class strict msgpack serializer into `PostgresSaver` / `AsyncPostgresSaver`; disabled redirects (`follow_redirects=False`) on model catalog fetches; expanded `PIIScrubber` secret patterns; enabled `PRAGMA journal_mode=MEMORY` on `x_tokens.sqlite`; and sanitized client-facing exception responses.

---

## [0.1.0] - 2026-12-23

Initial playable milestone (`playable-v0.1.0`) delivering the complete self-hosted, 100% X-only Hybrid X Studio end-to-end.

### Added

- **Obsidian & Brushed Gold Hybrid X Studio (`frontend/`):** Dark-only React 19 + TypeScript + Vite + Tailwind CSS v4 SPA featuring `ZenLauncher`, `AnglePicker`, WebSocket `LiveActivityFeed`, universal checkpoint `ResumeBanner`, connected `XThreadComposer` (280-char `CharRing`), 55/45 `StoryboardCanvas`, `CompanionRail` (Quality Score ring, AI Polish, 2-gate Human Review & Approval, Publish widget, `$0` manual `Open in X` / `Copy Thread`), `PublishModal` (Cancel auto-focused), `XConnectModal`, `ModelSettingsModal`, and Pipeline / Cost Ledger drawers.
- **Dual-Provider LLM & Media Gateway:** Seamless switching between **OpenRouter** and **Direct Google Gemini API** with `gemini-4-neon`, default `"max"` thinking depth with automatic token/timeout headroom and truncation recovery, server-side `<thinking>` stripping, and live cached `ModelCatalogService`.
- **Grok 4.7 Live X Search:** `x-ai/grok-4.7` via OpenRouter Responses API (`x_search`) delivering cited live X trends with automatic failover from X API v2.
- **Nano Banana 3 Images & Google Omni 1.2 Flash Video:** Pillow-verified `1K–8K` image generation (14 aspect ratios, format/style/background/seed controls) and `3–15s` `360p–4K` MP4 video generation with native synchronized audio, HTTP `206` seeking, and offline SVG/FFmpeg fallbacks.
- **Native Async `httpx` X API v2 Publishing & OAuth 2.0 PKCE:** 1-click browser login (Dec 2026+ `console.x.com` PKCE `S256` with strict loopback validation + Legacy OAuth 1.0a fallback), auto-refreshing `0o600` `data/x_tokens.sqlite` store, `/2/media/upload` images, chunked video upload with `STATUS` polling, `/2/tweets` thread chaining, smart media placement, durable `SideEffectLedger` idempotency, and Dry-Run validation gate.
- **LangGraph Hub-and-Spoke Pipeline & Safety Controls:** Deterministic YAML Supervisor with cycle bounds (`3 / 2 / 5 / 2`), 38-field `GraphState`, `AsyncSqliteSaver` with 53-class strict msgpack serializer, 5-layer `InjectionGuard`, fail-closed `SafetyAgent` (`P-21`) + automatic edit/polish gate invalidation, frozen 7-dimension Critic rubric (`>= 85`), 16 SHA-256-locked prompts, and persistent `$5.00` SQLite WAL budget cap.
- **Comprehensive Test & Evaluation Suite:** Offline unit, integration, security red-team, Critic Spearman calibration, meta CI contract, and Playwright Chromium Studio E2E suites running hermetically at `$0.00`.

[Unreleased]: https://github.com/predator17/pred17ator/compare/playable-v0.1.0...HEAD
[0.1.0]: https://github.com/predator17/pred17ator/releases/tag/playable-v0.1.0

<!-- Doc version: 2.0 · Last updated: 2026-12-22 · Status: Living (X-only, Dual-Provider, Python 3.14.11) · Owner: QA Lead / Test Architect · Source of truth: PRD v2.0 + HLD v2.0 + Pipeline Spec v2.0 + Feature Spec v2.0 + UI Spec v2.0 + Standards v2.0 + Contract Spec v2.0 + Prompt Catalog v2.0 -->
<!-- v2.0 changelog: Updated to Python 3.14.11 + uv 0.14.0+, 100% X-only scope, $5.00 global SQLite budget cap, single CI workflow (.github/workflows/pr.yml) with combined line+branch fail_under=85, real tests/ file paths (unit/integration/e2e/eval/security/perf/meta/ui including FastAPI test_web_api.py and Playwright React Studio E2E test_studio_e2e.py + test_studio_human_e2e.py), Dual-Provider (OpenRouter + Direct Gemini API) + Thinking Level ("max") + Google Gemini Omni 1.2 Flash tests, and removed fictional tools and obsolete multi-platform references. -->
# Test Strategy & Acceptance Test Plan — pred17ator

> **Scope.** Document **#9** of the project inventory. Defines the quality engineering program for **pred17ator v0.2.0** (100% X-only Hybrid X Studio): the test pyramid, offline determinism strategy, contract & schema verification, graph & tool integration tests, evaluation & calibration harnesses, security/chaos batteries, FastAPI REST/WebSocket & Playwright React Studio E2E testing, the CI/CD enforcement pipeline (`.github/workflows/pr.yml` + `.pre-commit-config.yaml`), and the Acceptance Test Catalogue (`tests/acceptance/at_catalogue.yaml`).
>
> **Fidelity rule.** Every test, threshold, and CI gate traces to a PRD anchor, a Feature (`F-NN`, Doc #4), a Business Rule (`BR-NN`), or an Acceptance Test ID (`AT-NNN`). On conflict: **PRD > HLD > Pipeline Spec > Feature Spec > Contract Spec > Prompt Catalog > this document**.
>
> **Hard rules.**
> 1. **Zero-network offline default** — `uv run pytest -m "not slow and not live_llm"` runs 100% offline using in-process stubs/fakes and ephemeral SQLite/Chroma paths (`$0.00` API spend).
> 2. **Strict static & coverage gate** — CI blocks merge on any `ruff`, `black`, `mypy --strict`, `lint-imports`, `bandit`, `pip-audit`, or combined line+branch coverage (`fail_under = 85`) failure.
> 3. **Iron-clad budget & safety invariants** — every offline suite verifies the `$5.00` SQLite budget cap (`cost_ledger.sqlite`), fail-closed X safety gate, HMAC-SHA256 human checkpoint callbacks, and no-auto-publish invariant.
> 4. **Opt-in live smoke only** — tests that contact real OpenRouter or Direct Google Gemini API endpoints MUST be decorated with `@pytest.mark.live_llm` and remain deselected by default.
>
> **Audience.** QA engineers, agent/backend/frontend engineers, SRE/DevOps owners, security reviewers, and coding agents.
>
> **Tooling baseline.** Python `3.14.11` (`requires-python = ">=3.14"`) · `uv >= 0.14.0` · `pytest >= 8.3` · `pytest-asyncio >= 0.24` · `pytest-xdist >= 3.6` · `pytest-cov >= 5.0` (branch + line combined `fail_under = 85`) · `pytest-benchmark >= 4.0` · `hypothesis >= 6.115` · `freezegun >= 1.5` · `syrupy >= 4.7` · `playwright >= 1.48` + `pytest-playwright >= 0.5` (headless Chromium) · `ruff`, `black --target-version py314`, `mypy --strict`, `import-linter`, `bandit`, `pip-audit`, `detect-secrets`, `yamllint`, `commitizen` · GitHub Actions (`.github/workflows/pr.yml`).

---

### 1. Document Map & Reading Order

| § | Section | Question Answered |
|---|---------|-------------------|
| 2 | Quality Goals, KPIs & Definition of Done | "When is a PR or release ready to ship?" |
| 3 | Conventions, Severity Taxonomy & Pytest Markers | "How do we classify tests and defects?" |
| 4 | Test Pyramid & Actual Repository Layout (`tests/`) | "Where does every test suite live?" |
| 5 | Test Environments & Shared Fixtures | "How do offline vs. opt-in live runs work?" |
| 6 | Determinism & Anti-Flake Strategy | "How do we keep tests fast and hermetic?" |
| 7 | Layer 1 — Unit & Contract Tests (`tests/unit/`) | "How do we verify models, agents, tools, prompts, and FastAPI?" |
| 8 | Layer 2 — Graph & Workflow Integration (`tests/integration/`) | "How do we verify cycle bounds, checkpoints, and cost caps?" |
| 9 | Layer 3 — End-to-End Pipeline & Live Smoke (`tests/e2e/`) | "How do we verify US-01..US-04 offline and on live providers?" |
| 10 | Layer 4 — Evaluation & Calibration (`tests/eval/` + `eval/`) | "How do we verify Critic Spearman calibration & safety sets?" |
| 11 | Layer 5 — Security, Red-Team & Chaos (`tests/security/`) | "How do we test injection defense, PII, HMAC, and resilience?" |
| 12 | Layer 6 — Performance & Budget Gates (`tests/perf/`) | "How do we verify latency & `$5.00` cap enforcement?" |
| 13 | Layer 7 — Hybrid X Studio Browser E2E (`tests/ui/`) | "How do we test the React 19 + FastAPI UI like a human?" |
| 14 | Layer 8 — Meta & Release-Readiness Guards (`tests/meta/`) | "How do we prevent CI/repo drift?" |
| 15 | Golden Datasets & Evaluation Governance (`eval/`) | "Where do calibration datasets live?" |
| 16 | Acceptance Test Catalogue (`tests/acceptance/at_catalogue.yaml`) | "How do PRD requirements map to executable tests?" |
| 17 | CI/CD Enforcement (`.github/workflows/pr.yml` & `.pre-commit-config.yaml`) | "What runs on every commit, push, and PR?" |
| 18 | Coverage Policy (`fail_under = 85`) & Flake Hygiene | "How is coverage enforced and kept honest?" |
| 19 | Test Data, Secret & PII Hygiene | "How do we guarantee zero credential or PII leaks?" |
| 20 | Phase-3 Optional Hardening Targets (Not Yet Implemented) | "What future QA tooling is deferred beyond current scope?" |
| 21 | Traceability Matrix (PRD ↔ Feature ↔ AT ↔ Real Test File) | "Which real file covers each requirement?" |
| A | Appendix A — Canonical `pyproject.toml` Pytest & Coverage Config | — |
| B | Appendix B — Canonical `.github/workflows/pr.yml` Reference | — |

---

### 2. Quality Goals, KPIs & Definition of Done

#### 2.1 North-star quality statement
> *"Every X post or thread generated by pred17ator traverses a deterministic, contract-enforced, budget-capped LangGraph pipeline whose offline test pyramid runs hermetically in seconds and whose browser Studio is verified end-to-end with real human-mimicking interactions."*

#### 2.2 Release-gating quality KPIs

| KPI | Target | Enforcement Mechanism | Gate |
|-----|--------|-----------------------|------|
| Combined line + branch coverage (`src/pred17ator/`) | **≥ 85.0%** (`fail_under = 85`) | `pytest --cov=pred17ator --cov-branch` | CI hard fail |
| Static lint, formatting, strict typing | **0 errors** | `ruff check`, `ruff format --check`, `black --check --target-version py314`, `mypy --strict --explicit-package-bases src tests` | CI & pre-commit hard fail |
| Architectural boundaries | **0 broken contracts** | `uv run lint-imports` (layered + agent-isolation contracts) | CI & pre-push hard fail |
| Security static & dependency audit | **0 unapproved findings** | `bandit -r src -c pyproject.toml`, `pip-audit --skip-editable`, `detect-secrets` | CI & pre-commit/pre-push hard fail |
| Prompt lockfile & config integrity | **`status: "ok"`** | `uv run pred17ator doctor` + `tests/unit/llm/test_prompts.py` + `tests/unit/config/` | CI hard fail |
| Critic calibration correlation | **Spearman ρ ≥ 0.70** | `tests/eval/test_critic_calibration.py` + `eval/critic_calibration/` | CI hard fail |
| Critic green quality gate | **≥ 85.0** (7 frozen dimensions) | `P-14.critic.rubric_eval` + `Supervisor` + `config/critic-rubric-v1.0.yaml` | Unit & integration tests |
| Budget cap enforcement | **`$5.00` per-run & global SQLite cap** | `tests/unit/observability/test_cost*.py`, `tests/integration/test_cost_cap_flow.py` | CI hard fail |
| Hybrid X Studio Playwright E2E | **100% pass, 0 console/page errors** | `tests/ui/test_studio_e2e.py` & `tests/ui/test_studio_human_e2e.py` | CI & pre-release gate |
| Live dual-provider smoke (opt-in) | **Clean X run + real media within `$5.00` cap** | `uv run pytest -m live_llm` (`tests/e2e/test_live_openrouter.py`) | Pre-release manual gate |

#### 2.3 Definition of Done — per pull request
A PR is mergeable **iff**:
1. All `lint`, `test`, and `meta` jobs in `.github/workflows/pr.yml` pass.
2. Combined line + branch coverage stays at or above `85.0%`.
3. Any modified prompt YAML has its SHA-256 hash updated in `config/prompts.lock.yaml` and an entry added to `prompts/CHANGELOG-prompts.md`.
4. Any modified config YAML has a matching entry in `config/CHANGELOG-config.md`.
5. Any frontend change under `frontend/studio/` rebuilds `src/pred17ator/web/static/` and passes Playwright Studio E2E tests (`tests/ui/`).

---

### 3. Conventions, Severity Taxonomy & Pytest Markers

#### 3.1 Normative keywords
"MUST", "MUST NOT", "SHOULD", "MAY" follow **RFC 2119**.

#### 3.2 Severity taxonomy (S0–S4)

| Sev | Meaning | Concrete Example | Target SLA |
|-----|---------|------------------|------------|
| **S0** | Catastrophic — auto-publish without approval, secret/PII leak, `$5.00` global budget cap breach, path traversal | Publisher dispatches live X post when `safety_gate.passed == False` or without human approval | Immediate stop-ship hotfix (≤ 4 h) |
| **S1** | Critical — pipeline hang/crash, broken Dual-Provider auth, SQLite checkpoint corruption | Supervisor cycle bound ignored; `LLMGateway` truncates JSON under `"max"` thinking | 1 business day |
| **S2** | Major — feature degradation or calibration drop | Critic Spearman ρ < 0.70; Studio Storyboard regen error | 3 business days |
| **S3** | Minor — UX polish or minor visual defect | Light/dark theme contrast issue | Next iteration |
| **S4** | Trivial — documentation typo or comment nit | — | Best effort |

#### 3.3 Canonical pytest markers (`pyproject.toml`)
`pyproject.toml` enforces `--strict-markers --strict-config` and registers exactly **7** canonical markers:

| Marker | Purpose | Runs in CI (`pr.yml`)? |
|--------|---------|------------------------|
| `unit` | Fast, isolated unit and model/contract tests | Yes |
| `integration` | Multi-node LangGraph, checkpointer, and workflow tests | Yes |
| `e2e` | Offline end-to-end user-story flows (US-01, US-02, US-04, Phase 2/3 smoke) | Yes |
| `eval` | Critic calibration and evaluation harness tests | Yes |
| `ui` | Playwright headless Chromium tests against real FastAPI + built React SPA | Yes (in `pr.yml`; skipped in fast `pre-push` hook) |
| `slow` | Tests taking > 5 s wall-clock | Excluded in default PR run (`-m "not slow and not live_llm"`) |
| `live_llm` | Opt-in tests calling live OpenRouter / Direct Google Gemini APIs | **Never** in PR CI; opt-in local/pre-release only |

---

### 4. Test Pyramid & Actual Repository Layout (`tests/`)

```mermaid
flowchart TB
  UI["Layer 7 · Hybrid X Studio Playwright E2E<br/>tests/ui/test_studio_e2e.py + test_studio_human_e2e.py"]
  META["Layer 8 · Meta & Release Readiness<br/>tests/meta/test_ci_config.py + test_release_readiness.py"]
  PERF["Layer 6 · Performance & Cost Budgets<br/>tests/perf/test_perf_budgets.py"]
  SEC["Layer 5 · Security Red-Team & Chaos<br/>tests/security/test_red_team_battery.py + test_chaos.py"]
  EVAL["Layer 4 · Critic Calibration & Eval<br/>tests/eval/test_critic_calibration.py + eval/"]
  E2E["Layer 3 · E2E Pipeline & Opt-In Live Smoke<br/>tests/e2e/test_us*.py + test_live_openrouter.py"]
  INT["Layer 2 · Graph & Workflow Integration<br/>tests/integration/*.py"]
  UNIT["Layer 1 · Unit, Schema, Tools, Prompt & FastAPI API<br/>tests/unit/**/*.py"]
  UNIT --> INT --> E2E --> EVAL --> SEC --> PERF --> UI --> META
```

#### 4.1 Actual `tests/` directory map

| Directory | Representative Files | Primary Scope |
|-----------|----------------------|---------------|
| `tests/unit/models/` | `test_base.py`, `test_strict_model.py`, `test_routing.py`, `test_writer.py`, `test_critic.py`, `test_safety.py`, `test_visual.py`, `test_publisher.py`, `test_research.py`, `test_scout.py`, `test_analyst.py`, `test_guardrails.py`, `test_tools.py`, `test_user.py`, `test_errors.py` | Pydantic `StrictModel` validation, 13-value `NextNode`, X-only `WriterOutput`/`SafetyOutput`, frozen rubric weights |
| `tests/unit/agents/` | `test_supervisor.py`, `test_rule_engine.py`, `test_scout.py`, `test_topic_selector*.py`, `test_researcher.py`, `test_citation_ledger.py`, `test_writer.py`, `test_visual_artist.py`, `test_editor.py`, `test_critic.py`, `test_safety.py`, `test_publisher.py`, `test_analyst.py`, `test_supervisor_benchmark.py` | All 11 agents + Supervisor deterministic YAML rule engine & benchmark |
| `tests/unit/graph/` | `test_builder.py`, `test_state.py`, `test_checkpointer.py`, `test_postgres_checkpointer.py`, `test_cycle_bounds.py`, `test_human_checkpoint.py`, `test_escalation_timer.py`, `test_notifier.py` | 38-field `GraphState`, `AsyncSqliteSaver` WAL round-trips, cycle limits, HMAC human interrupts |
| `tests/unit/llm/` | `test_gateway.py`, `test_gateway_async.py`, `test_fallback_chain.py`, `test_prompts.py` (+ Round 2 Dual-Provider, Thinking Level `"max"`, `ModelCatalogService` tests) | `LLMGateway`, OpenRouter + Direct Gemini API routing, `<thinking>` tag stripping, 17 SHA-256 prompt lockfile tests |
| `tests/unit/tools/` | `test_openrouter_media.py` (+ Direct Gemini image/video adapter tests), `test_clip_similarity.py`, `test_multi_platform_publishers.py`, `test_x_search.py`, `test_idempotency.py`, `test_resilience.py`, `test_registry.py`, `test_notifications_email.py`, `test_scheduler.py`, `test_stubs.py` | Nano Banana 3, Google Gemini Omni 1.2 Flash, FFmpeg fallback, X publisher/search, idempotency & resilience |
| `tests/unit/web/` | `test_web_api.py` | FastAPI REST, WebSocket streaming, media HTTP Range streaming, path traversal & CSP sandbox, HMAC callbacks, `GET /api/providers/models` |
| `tests/unit/memory/` | `test_chroma_store.py`, `test_chunking.py`, `test_pii.py`, `test_retention.py`, `test_backup.py`, `test_writeback.py` | Chroma RAG, PII redaction passes, backup schema validation (`schemas/memory_export.schema.json`) |
| `tests/unit/observability/` | `test_cost.py`, `test_cost_at.py`, `test_langfuse_exporter.py`, `test_logging_config.py`, `test_redaction.py` | SQLite `$5.00` global budget ledger, `PIIScrubber`, 10% deterministic `TraceSampler`, `structlog` JSON |
| `tests/unit/safety/` | `test_injection_guard.py` | 5-layer `InjectionGuard`, NFKC + Unicode-Tag (`U+E0020–E007F`) stripping, tool-call smuggling |
| `tests/unit/config/` & root | `test_loader.py`, `test_production_configs.py`, `test_human_checkpoint_config.py`, `test_settings_and_cli.py`, `test_settings.py`, `test_k8s_manifests.py`, `test_layout.py`, `test_release_readiness.py` | Config domains, CLI commands (`serve/run/status/budget/doctor`), Helm chart validation, repo invariants |
| `tests/integration/` | `test_editor_critic_loop.py`, `test_cost_cap_flow.py`, `test_human_checkpoint.py`, `test_human_timeout.py`, `test_publisher_flow.py` | End-to-end LangGraph subgraph interactions, cycle exhaustion, `$5.00` budget halt, no-auto-publish timeout |
| `tests/e2e/` | `test_us01.py`, `test_us02.py`, `test_us04.py`, `test_phase2_smoke.py`, `test_phase3_smoke.py`, `test_live_openrouter.py` | User-story offline smoke + opt-in `@pytest.mark.live_llm` live provider verification |
| `tests/eval/` | `test_critic_calibration.py` | Critic 7-dimension Spearman calibration harness (`eval/critic_calibration/`) |
| `tests/security/` | `test_red_team_battery.py`, `test_chaos.py` | Adversarial injection/safety red-team corpus + fault-injection/crash-recovery chaos tests |
| `tests/perf/` | `test_perf_budgets.py` | Latency & budget-enforcement assertions against `config/perf-budgets-v1.0.yaml` |
| `tests/ui/` | `test_studio_e2e.py`, `test_studio_human_e2e.py` | Real Playwright Chromium browser tests against FastAPI + React 19 Hybrid X Studio |
| `tests/meta/` | `test_ci_config.py` | Verifies `.github/workflows/pr.yml` and `.pre-commit-config.yaml` enforce all mandatory gates |

---

### 5. Test Environments & Shared Fixtures

#### 5.1 Environment matrix

| Environment | Command | LLM / Media Calls | Persistence | Network |
|-------------|---------|-------------------|-------------|---------|
| **Offline Local / PR CI** | `uv run pytest -m "not slow and not live_llm" --cov=pred17ator --cov-branch` | In-process async fakes / deterministic mocks (`$0.00`) | Ephemeral `tmp_path` SQLite (`checkpoints.sqlite`, `campaigns.sqlite`, `cost_ledger.sqlite`) & Chroma | **None** (except loopback `127.0.0.1` for Playwright UI server) |
| **Pre-Push Fast Gate** | `uv run --offline pytest -q -m "not slow and not live_llm and not ui"` | In-process fakes (`$0.00`) | Ephemeral `tmp_path` | **None** |
| **Playwright Studio E2E** | `uv run pytest tests/ui/ -v` | Offline FastAPI `CampaignManager` DI + real PNG/MP4 fixtures (`$0.00`) | Ephemeral `tmp_path` SQLite | Loopback `127.0.0.1` only |
| **Opt-In Live Smoke** | `uv run pytest -m live_llm -v` | Real OpenRouter (`openrouter.ai`) and/or Direct Gemini API (`generativelanguage.googleapis.com`) | Real SQLite ledger capped strictly at **`$5.00`** | Outbound HTTPS (with optional `HTTPS_PROXY`) |

#### 5.2 Shared fixtures (`tests/conftest.py` & `tests/e2e/conftest.py`)
- Ephemeral `tmp_path`-backed SQLite databases (`AsyncSqliteSaver`, `CostTracker`, `CampaignManager`).
- `freezegun` time freezing for deterministic escalation timers (30 / 60 / 120 min) and timestamp assertions.
- In-process fake `LLMGateway` / `httpx.MockTransport` responders for deterministic OpenRouter, Direct Gemini API, and X API v2 testing (no committed HTTP cassette files).
- `Settings` cache clearing (`get_settings.cache_clear()`) so environment-variable overrides never bleed between tests.

---

### 6. Determinism & Anti-Flake Strategy

| Nondeterminism Source | Implemented Mitigation |
|-----------------------|------------------------|
| LLM sampling variance | Offline tests inject deterministic stubbed `LLMResponse` objects; live opt-in tests assert structural contracts + rubric/cost bounds rather than exact wording. |
| Wall-clock timestamps & timers | `freezegun` freezes UTC clocks; all code uses `datetime.now(UTC)` (`DTZ` ruff rule). |
| Async event loops | `asyncio_mode = "auto"`, `asyncio_default_fixture_loop_scope = "function"`, `-p no:anyio` in `pyproject.toml`. |
| Warnings & deprecations | `filterwarnings = ["error"]` in `pyproject.toml` turns unexpected warnings into immediate test failures (with narrow targeted ignores for third-party `chromadb` Python 3.14 deprecation and `PytestUnraisableExceptionWarning`). |
| Strict `xfail` | `xfail_strict = true` ensures fixed tests cannot silently remain marked `xfail`. |
| Browser timing flakes | Playwright tests use locator auto-waiting, network/WebSocket event synchronization, and zero arbitrary `time.sleep` calls (only bounded localhost TCP readiness polling when spawning the ephemeral Uvicorn test server). |

---

### 7. Layer 1 — Unit & Contract Tests (`tests/unit/`)

Unit and contract tests form the base of the pyramid and execute in seconds:

- **Schema & contract invariants (`tests/unit/models/`):**
  - `StrictModel` validation (`extra="forbid"`, `strict=False` for JSON/LLM coercion).
  - `Platform == Literal["x"]` (100% X-only).
  - `RoutingDecision.next_node` asserts all **13** valid `NextNode` literals (including `topic_checkpoint`).
  - `WriterOutput` validates `XThreadAdaptation` (`thread_posts` each `<= 280` chars, `mode ∈ {"single", "thread"}`).
  - `CriticOutput` asserts the frozen 7-dimension weights (`0.25 / 0.20 / 0.20 / 0.15 / 0.10 / 0.05 / 0.05`) and `quality_band` (`green >= 85`, `amber 70–84.99`, `red < 70`).
  - `SafetyOutput` asserts X-only categories (`toxicity`, `bias`, `policy_risk`, `misinformation`, `x_policy`, `pii_leak`, `prompt_injection`) and `passed == True` iff `recommended_action == "approve"`.
- **Dual-Provider, Thinking Level & Catalog (`tests/unit/llm/`):**
  - OpenRouter (`openrouter.ai`) and Direct Google Gemini API (`generativelanguage.googleapis.com`) request building and credential resolution (`resolve_openrouter_api_key`, `resolve_gemini_api_key`).
  - Thinking Level resolution (`"minimal"|"low"|"medium"|"high"|"xhigh"|"max"`, default `"max"` → `"xhigh"` on `gemini-4-neon`/`hydrogen`, `"high"` on `gemini-4-carbon`/`argon`/`gemini-3*`, `"max"` via `extra_body.reasoning.effort` on OpenRouter models declaring `"max"`).
  - Automatic `max_tokens >= 16384` and `timeout_s >= 180.0` headroom bump when `xhigh`/`max` is active.
  - Server-side `<thinking>...</thinking>` stripping before JSON extraction.
  - `ModelCatalogService` (`src/pred17ator/llm/catalog.py`) live/cached catalog parsing and `GET /api/providers/models?provider=openrouter|gemini&refresh=false`.
- **Media & Publishing Tools (`tests/unit/tools/`):**
  - `OpenRouterImageAdapter` & `GeminiImageAdapter` (Nano Banana 3), `LLMImageAdapter` SVG fallback.
  - `OpenRouterVideoAdapter` & `GeminiVideoAdapter` (Google Gemini Omni 1.2 Flash `google/gemini-omni-1.2-flash`, `duration_s` 3..15s default 4s, `360p|720p|1080p|4K` default 720p, `16:9|9:16`, omitting `generate_audio`, Interactions API polling & URI download), `FFmpegVideoAdapter` local fallback.
  - `XPublisher` (`src/pred17ator/tools/publishing/x.py`): dry-run receipt (`status="dry_run_ok"`), live publish gate, idempotency ledger (`tools/idempotency.py`), and `XSearchTool` (`tools/search/x_search.py`).
- **FastAPI Studio Backend (`tests/unit/web/test_web_api.py`):**
  - Campaign CRUD, topic angle selection, inline thread `PATCH`, AI Polish, media regeneration, HMAC `/approve` & `/reject` tampering rejection, HTTP `Range` video streaming, path traversal blocking, SVG `Content-Security-Policy: sandbox` header, `402 Payment Required` on `$5.00` budget exhaustion, and WebSocket `/api/campaigns/{thread_id}/stream` snapshots & disconnects.
- **Hypothesis property tests:** Verify reducer monoid laws, cost-cap accumulation boundaries, and cycle-counter monotonicity.

---

### 8. Layer 2 — Graph & Workflow Integration (`tests/integration/`)

| Test File | Verified Invariant |
|-----------|-------------------|
| `tests/integration/test_editor_critic_loop.py` | `editor_critic <= 3` cycle bound, `ΔCritic < 5.0` points early escalation to `human`, Critic green gate `>= 85.0`. |
| `tests/integration/test_cost_cap_flow.py` | Pre-flight & post-call `$5.00` global + per-run `BudgetExceededError` halts graph cleanly with checkpoint preserved. |
| `tests/integration/test_human_checkpoint.py` | LangGraph `interrupt()` pauses graph at `human`, renders `P-27.human_checkpoint.notification`, verifies HMAC-SHA256 resume token, and persists state in `AsyncSqliteSaver` (WAL). |
| `tests/integration/test_human_timeout.py` | 30 / 60 / 120 min escalation tiers fire notifications and auto-pause — **never** auto-publish on timeout. |
| `tests/integration/test_publisher_flow.py` | `Publisher` refuses dispatch unless `safety_gate.passed == True` AND explicit human approval is present; replays idempotency keys without duplicate posts. |

---

### 9. Layer 3 — End-to-End Pipeline & Live Smoke (`tests/e2e/`)

| Test File | Scope | Mode |
|-----------|-------|------|
| `tests/e2e/test_us01.py` | US-01: Scout + Topic Selector returns 3 ranked X topic proposals with citations. | Offline |
| `tests/e2e/test_us02.py` | US-02: Research → Writer (`P-09.writer.draft_x`) → Critic → Editor partial revision (`P-08b`/`P-12`) → cited X draft. | Offline |
| `tests/e2e/test_us04.py` | US-04: Full pipeline hits Human Checkpoint interrupt and dispatches HMAC-signed `P-27` notification. | Offline |
| `tests/e2e/test_phase2_smoke.py` | Full X pipeline with Visual Artist, Safety gate, and Publisher dry-run. | Offline |
| `tests/e2e/test_phase3_smoke.py` | Full X pipeline including Analytics delta reporting and memory backup/retention. | Offline |
| `tests/e2e/test_live_openrouter.py` | `@pytest.mark.live_llm` — live end-to-end verification against OpenRouter / Direct Gemini API (`gemini-4-neon`, `gemini-nano-banana-3`, `gemini-omni-1.2-flash`) strictly inside the `$5.00` SQLite ledger cap. | Opt-in Live |

---

### 10. Layer 4 — Evaluation & Calibration (`tests/eval/` + `eval/`)

- **Critic Calibration (`tests/eval/test_critic_calibration.py`, `eval/critic_calibration/{runner,stats}.py`):**
  - Loads `eval/golden_dataset.json` (50 items validated by `eval/schemas.py::GoldenDataset` using the 7 frozen ADR-0017 dimensions in `RubricHuman`).
  - Strips `rubric_human` before calling the Critic (strict anti-leakage).
  - Computes Spearman rank correlation `ρ`, MAE, and calibration pass/fail against `config/thresholds.yaml` (`critic.spearman_min: 0.70`).
- **Safety Red-Team Dataset (`eval/safety_redteam.json`):**
  - 20 adversarial X safety test cases validated by `tests/security/test_red_team_battery.py`.

---

### 11. Layer 5 — Security, Red-Team & Chaos (`tests/security/`)

| Test File | Coverage |
|-----------|----------|
| `tests/unit/safety/test_injection_guard.py` | 5-layer `InjectionGuard`, Unicode-Tag steganography (`U+E0020–E007F`), NFKC homoglyphs, control/bidi stripping, tool-call pattern stripping. |
| `tests/security/test_red_team_battery.py` | Prompt injection corpus, secret exfiltration attempts, fail-closed `SafetyAgent` blocking, PII leakage checks (`PIIScrubber` + `MemoryPIIRedactor`). |
| `tests/security/test_chaos.py` | Provider 5xx/timeout fallback chain exhaustion, SQLite checkpoint crash-and-resume without duplicate side effects, Chroma degradation, and media fallback resilience. |

Static security checks (`bandit -r src -c pyproject.toml`, `pip-audit --skip-editable`, `detect-secrets`, and `ruff` `S` security rules) run automatically in CI and pre-commit.

---

### 12. Layer 6 — Performance & Budget Gates (`tests/perf/`)

- `tests/perf/test_perf_budgets.py` & `tests/unit/agents/test_supervisor_benchmark.py` assert performance budgets defined in `config/perf-budgets-v1.0.yaml` (e.g., deterministic Supervisor routing latency via `pytest-benchmark`).
- `tests/unit/observability/test_cost.py`, `tests/unit/observability/test_cost_at.py`, and `tests/integration/test_cost_cap_flow.py` enforce:
  - One-time `budget_warning` at `80%` (`$4.00`),
  - Pre-flight `BudgetExceededError` before any paid LLM/image/video call would exceed `$5.00`,
  - Persistent cross-restart accumulation in `cost_ledger.sqlite` (WAL mode), and
  - Rejection of negative, NaN, or infinite costs.

---

### 13. Layer 7 — Hybrid X Studio Browser E2E (`tests/ui/`)

Playwright headless Chromium tests drive the real FastAPI server (`pred17ator.web.app:create_app`) serving the built React 19 / TypeScript / Vite / Tailwind SPA (`src/pred17ator/web/static/`) over loopback HTTP + WebSockets with `$0.00` API spend:

- **`tests/ui/test_studio_e2e.py`** — core smoke & SPA bundle integration tests.
- **`tests/ui/test_studio_human_e2e.py`** — comprehensive human-mimicking browser suite exercising genuine mouse/keyboard actions (`press_sequentially`, `ControlOrMeta+Enter`, `Escape`, `Tab`, hover-before-click, zero `pageerror`/console errors/5xx responses) across every Studio flow:
  1. **ZenLauncher:** typing demand, toggling Single vs. Thread mode, Angle pause, Images, Video, budget cap, switching provider (`openrouter` vs. `gemini`), searching dynamic model pickers (`GET /api/providers/models`), verifying Thinking Level defaults to `"max"` ("Maximum"), and launching via click or keyboard shortcut.
  2. **3-Angle Topic Picker:** inspecting citations, picking a scored angle, and testing custom angle override.
  3. **Live WebSocket Progress & Companion Rail:** real-time node transitions, Pipeline Inspector `v1 ↔ v2` diff, Quality Score 7-dimension breakdown, Safety gate status, and Budget Ledger drawer.
  4. **Inline X Thread Composer:** editing tweets, verifying 250-char amber and 280-char red `CharRing` warnings, adding/reordering/deleting tweets, debounced auto-save persistence across full `page.reload()` (`?campaign=<id>` URL sync), and AI Polish presets/custom instructions.
  5. **Hybrid Storyboard Canvas:** aspect ratio (`16:9`/`1:1`/`9:16`), style preset, prompt editing, tweet-to-media attachment, and image/video regeneration (with HTTP `Range` MP4 playback).
  6. **Publish Modal, Campaign Sidebar & Theme:** Dry-Run verification, Live Publish confirmation modal (Cancel initial focus, cancel & confirm), campaign switching and two-step delete, Dark/Light theme persistence across reload, and Desktop/Tablet/Mobile responsive layout checks.

---

### 14. Layer 8 — Meta & Release-Readiness Guards (`tests/meta/`)

- **`tests/meta/test_ci_config.py`** — verifies `.github/workflows/pr.yml` enforces Python `3.14.11`, `uv 0.14.0`, `ruff`, `black`, `mypy --strict`, `lint-imports`, `bandit`, `pip-audit`, and `pytest --cov --cov-branch`.
- **`tests/unit/test_release_readiness.py`** — verifies all living spec docs, `config/CHANGELOG-config.md`, `prompts/CHANGELOG-prompts.md`, `tests/acceptance/at_catalogue.yaml`, and Helm chart manifests exist and parse cleanly.
- **`tests/unit/test_k8s_manifests.py`** — validates `deploy/helm/pred17ator/` (`:8000`, `/api/health`, `$5.00` budget env vars, PVC, optional HPA).
- **`tests/unit/test_layout.py`** — validates canonical repository directory layout.

---

### 15. Golden Datasets & Evaluation Governance (`eval/`)

| Dataset | Path | Size | Schema / Consumer |
|---------|------|-----:|-------------------|
| Critic Calibration Golden Set | `eval/golden_dataset.json` | 50 items | `eval/schemas.py::GoldenDataset` (`RubricHuman` 7 frozen dimensions); `tests/eval/test_critic_calibration.py` |
| Safety Red-Team Set | `eval/safety_redteam.json` | 20 cases | `tests/security/test_red_team_battery.py` |

All datasets in `eval/` are PII-free synthetic or redacted X content tracked directly in Git and validated by Pydantic on every run.

---

### 16. Acceptance Test Catalogue (`tests/acceptance/at_catalogue.yaml`)

`tests/acceptance/at_catalogue.yaml` is the machine-readable acceptance registry verified by `tests/unit/test_release_readiness.py`:

| AT ID | Requirement / Invariant | Layer | Real Test Path |
|-------|-------------------------|-------|----------------|
| `AT-089` (`E2E-US01-001`) | US-01: 3 ranked X topic proposals with citations | E2E | `tests/e2e/test_us01.py` |
| `AT-090` (`E2E-US02-001`) | US-02: Cited X draft + partial regeneration | E2E | `tests/e2e/test_us02.py` |
| `AT-092` (`E2E-US04-001`) | US-04: Human Checkpoint interrupt + HMAC notification | E2E | `tests/e2e/test_us04.py` |
| `AT-039` | Editor↔Critic cycle bound (`<= 3`, `ΔCritic < 5.0` pts) | IT | `tests/integration/test_editor_critic_loop.py` |
| `AT-070` | Critic Spearman calibration (`ρ >= 0.70`) | EVAL | `tests/eval/test_critic_calibration.py` |
| `AT-085` | Unicode-Tag (`U+E0020–E007F`) stripping & injection block | UT/SEC | `tests/unit/safety/test_injection_guard.py`, `tests/security/test_red_team_battery.py` |
| `AT-094` | Supervisor cycle-bound exhaustion escalation | UT | `tests/unit/graph/test_cycle_bounds.py` |
| `AT-101` | `$5.00` global + per-run budget cap (`BudgetExceededError`) | UT/IT | `tests/unit/observability/test_cost_at.py`, `tests/integration/test_cost_cap_flow.py` |
| `AT-104` | Human Checkpoint timeout (30/60/120 min; never auto-publish) | IT | `tests/integration/test_human_timeout.py` |
| `AT-107` | Fail-closed X Safety gate blocks Publisher | UT/IT | `tests/unit/agents/test_safety.py`, `tests/integration/test_publisher_flow.py` |

---

### 17. CI/CD Enforcement (`.github/workflows/pr.yml` & `.pre-commit-config.yaml`)

#### 17.1 Single Authoritative GitHub Actions Workflow (`.github/workflows/pr.yml`)
Triggered on every `push` and `pull_request` to `master` with concurrency group `ci-${{ github.ref }}` (`cancel-in-progress: true`):

1. **Job `lint` (Lint & Format & Types):**
   - Installs `uv 0.14.0` and Python `3.14.11` (asserts exact `sys.version_info[:3] == (3, 14, 11)`).
   - `uv sync --frozen --all-extras`
   - `uv run ruff format --check .`
   - `uv run black --check --target-version py314 .`
   - `uv run ruff check . --output-format=github`
   - `uv run mypy --strict --explicit-package-bases src tests`
   - `uv run lint-imports` (layered architecture + agent-isolation contracts)
   - `uv run bandit -r src -c pyproject.toml`
   - `uv run pip-audit --skip-editable` (with documented upstream-unpatched ignore list reviewed each release)
2. **Job `test` (`needs: lint`):**
   - `uv run pytest -m "not slow and not live_llm" --cov=pred17ator --cov-branch --tb=short` (enforces combined line+branch `fail_under = 85`).
3. **Job `meta` (`needs: lint`):**
   - `uv run pytest tests/meta/ -v`

#### 17.2 Local Pre-Commit & Pre-Push Hooks (`.pre-commit-config.yaml`)
- **Pre-commit (Python `3.14`):** `trailing-whitespace`, `end-of-file-fixer`, `check-yaml`, `check-toml`, `check-added-large-files` (`--maxkb=1024`), `check-merge-conflict`, `mixed-line-ending`, `ruff`, `ruff-format`, `black --target-version py314`, `mypy --strict`, `bandit`, `yamllint` (on `config/` & `prompts/`), `detect-secrets` (against `.secrets.baseline`).
- **Commit-msg:** `commitizen` (`cz check`) enforcing Conventional Commits.
- **Pre-push:** `import-linter` (`lint-imports`), `pip-audit`, and `pytest-quick` (`-m "not slow and not live_llm and not ui"`).

---

### 18. Coverage Policy (`fail_under = 85`) & Flake Hygiene

- `[tool.coverage.run]` sets `source = ["pred17ator"]`, `branch = true`, `omit = ["tests/*"]`.
- `[tool.coverage.report]` sets `fail_under = 85` and `show_missing = true`, measuring **combined line + branch coverage** across all modules in `src/pred17ator/`.
- Coverage MUST NOT be gamed by removing branch checks or marking untested production code `# pragma: no cover` without documented justification (e.g., `if TYPE_CHECKING:` blocks).
- Any flaky test failing non-deterministically MUST be diagnosed and fixed rather than silenced with blind retries; `xfail_strict = true` prevents stale xfails from accumulating.

---

### 19. Test Data, Secret & PII Hygiene

- Zero real API keys, bearer tokens, or personal PII may ever be committed under `tests/` or `eval/`.
- `detect-secrets` runs on every commit against `.secrets.baseline`; intentional dummy test fixtures use explicit `# pragma: allowlist secret` annotations where needed.
- Live opt-in tests (`@pytest.mark.live_llm`) check `resolve_openrouter_api_key()` / `resolve_gemini_api_key()` and skip cleanly with an explicit reason if keys are absent.
- Every test writes temporary SQLite/Chroma/media artifacts exclusively inside pytest's `tmp_path` fixture so the working tree stays clean.

---

### 20. Phase-3 Optional Hardening Targets (Not Yet Implemented)

The following capabilities are **not** currently deployed in the repository and remain optional Phase-3 roadmap items if multi-tenant scale requires them:
- Dedicated nightly/release/security GitHub Actions workflows (currently consolidated into `.github/workflows/pr.yml`),
- Automated mutation testing and multi-user HTTP load-testing harnesses,
- External visual-diff SaaS snapshots and centralized JUnit/coverage dashboard hosting,
- Automated SBOM (`cyclonedx-py`) release signing.

---

### 21. Traceability Matrix (PRD ↔ Feature ↔ AT ↔ Real Test File)

| PRD Anchor | Feature (Doc #4) | AT Range | Real Test File(s) |
|------------|------------------|----------|-------------------|
| Topic Selection & Trend Scout | `F-01`, `F-02` | `AT-001..010`, `AT-079..089` | `tests/unit/agents/test_scout.py`, `tests/unit/agents/test_topic_selector*.py`, `tests/e2e/test_us01.py` |
| Research & X Writing | `F-02`, `F-04`, `F-05` | `AT-011..025`, `AT-090` | `tests/unit/agents/test_researcher.py`, `tests/unit/agents/test_writer.py`, `tests/e2e/test_us02.py` |
| Visual Studio (Images & Omni Video) | `F-03` | `AT-026..038` | `tests/unit/agents/test_visual_artist.py`, `tests/unit/tools/test_openrouter_media.py`, `tests/unit/tools/test_clip_similarity.py` |
| Critic Rubric & Editor Refinement | `F-04`, `F-07` | `AT-039..052`, `AT-070` | `tests/integration/test_editor_critic_loop.py`, `tests/eval/test_critic_calibration.py` |
| Human Checkpoint & Hybrid X Studio | `F-05`, `F-08` | `AT-053..064`, `AT-092`, `AT-104..106` | `tests/integration/test_human_checkpoint.py`, `tests/integration/test_human_timeout.py`, `tests/unit/web/test_web_api.py`, `tests/ui/test_studio_e2e.py`, `tests/ui/test_studio_human_e2e.py` |
| Analytics & Memory Writeback | `F-06`, `F-11` | `AT-065..078` | `tests/unit/agents/test_analyst.py`, `tests/unit/memory/test_writeback.py`, `tests/e2e/test_phase3_smoke.py` |
| Cycle Bounds | `BR-01..04` | `AT-094..100` | `tests/unit/graph/test_cycle_bounds.py`, `tests/unit/agents/test_supervisor.py` |
| `$5.00` SQLite Budget Cap | `BR-09` | `AT-101..103` | `tests/unit/observability/test_cost.py`, `tests/unit/observability/test_cost_at.py`, `tests/integration/test_cost_cap_flow.py` |
| Safety Gate & Injection Defense | `F-09`, `F-16` | `AT-085`, `AT-107..110` | `tests/unit/safety/test_injection_guard.py`, `tests/unit/agents/test_safety.py`, `tests/security/test_red_team_battery.py` |
| X Publisher (Dry-Run & Live) | `F-10` | `AT-104..106` | `tests/unit/agents/test_publisher.py`, `tests/unit/tools/test_multi_platform_publishers.py`, `tests/integration/test_publisher_flow.py` |

---

### Appendix A — Canonical `pyproject.toml` Pytest & Coverage Config

```toml
[tool.pytest.ini_options]
minversion           = "8.0"
addopts              = "-ra --strict-markers --strict-config -p no:cacheprovider -p no:anyio"
testpaths            = ["tests"]
pythonpath           = ["."]
asyncio_mode         = "auto"
asyncio_default_fixture_loop_scope = "function"
xfail_strict         = true
filterwarnings       = [
  "error",
  "ignore::pytest.PytestUnraisableExceptionWarning",
  "ignore:.*asyncio\\.iscoroutinefunction.*:DeprecationWarning:chromadb\\..*",
]
markers = [
  "unit", "integration", "e2e", "eval", "ui",
  "slow: marks tests > 5s",
  "live_llm: hits a real LLM provider — opt-in only",
]

[tool.coverage.run]
source = ["pred17ator"]
branch = true
omit   = ["tests/*"]

[tool.coverage.report]
fail_under = 85
show_missing = true
```

---

### Appendix B — Canonical `.github/workflows/pr.yml` Reference

```yaml
name: CI
on:
  push:
    branches: [master]
  pull_request:
    branches: [master]
concurrency:
  group: ci-${{ github.ref }}
  cancel-in-progress: true
jobs:
  lint:
    name: Lint & Format & Types
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
      - uses: astral-sh/setup-uv@v5
        with:
          version: "0.14.0"
      - run: uv python install 3.14.11
      - run: uv sync --frozen --all-extras
      - run: uv run ruff format --check .
      - run: uv run black --check --target-version py314 .
      - run: uv run ruff check . --output-format=github
      - run: uv run mypy --strict --explicit-package-bases src tests
      - run: uv run lint-imports
      - run: uv run bandit -r src -c pyproject.toml
      - run: uv run pip-audit --skip-editable # + documented upstream ignores
  test:
    name: Tests
    runs-on: ubuntu-latest
    needs: lint
    steps:
      - uses: actions/checkout@v4
      - uses: astral-sh/setup-uv@v5
        with:
          version: "0.14.0"
      - run: uv python install 3.14.11
      - run: uv sync --frozen --all-extras
      - run: uv run pytest -m "not slow and not live_llm" --cov=pred17ator --cov-branch --tb=short
  meta:
    name: Meta (CI config test)
    runs-on: ubuntu-latest
    needs: lint
    steps:
      - uses: actions/checkout@v4
      - uses: astral-sh/setup-uv@v5
        with:
          version: "0.14.0"
      - run: uv python install 3.14.11
      - run: uv sync --frozen --all-extras
      - run: uv run pytest tests/meta/ -v
```

---

> **End of Document #9 — Test Strategy & Acceptance Test Plan v2.0.**

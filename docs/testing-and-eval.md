# Testing, Evaluation & Observability — `OpenXAgent`

> **Scope:** Authoritative testing pyramid, hermetic credential isolation, Critic Spearman calibration & safety red-team evaluation (`tests/eval/`), live observability (`structlog`, SQLite `cost_ledger`, optional Langfuse), and pre-commit / GitHub Actions CI gates for **`OpenXAgent` (`openxagent`) v0.2.0**.

---

## 1. Test Pyramid & Directory Layout (`tests/`)

Offline tests run hermetically at **`$0.00` API cost** with deterministic stubs and `tmp_path` SQLite stores. Live LLM/media smoke tests are strictly opt-in via `@pytest.mark.live_llm`.

```mermaid
flowchart TB
  UI["tests/ui/ · Playwright Headless Chromium Studio E2E (21 tests)"]
  META["tests/meta/ · CI & Repo Hygiene Guards"]
  SEC["tests/security/ · Safety Red-Team Battery & Chaos Fault Injection"]
  EVAL["tests/eval/ · Critic Spearman Calibration Harness + Golden/Red-Team Datasets"]
  E2E["tests/e2e/ · Offline Pipeline E2E + Opt-In @live_llm Smoke"]
  INT["tests/integration/ · Cycle Bounds, $5 Cap, HMAC Checkpoints & Publisher Idempotency"]
  UNIT["tests/unit/ · Models, 11 Agent Classes, Graph, Dual-Provider LLM, Media/X Tools, FastAPI, Memory, Safety"]
  UNIT --> INT --> E2E --> EVAL --> SEC --> UI --> META
```

| Suite | Representative Files | Verified Scope |
| :--- | :--- | :--- |
| **`tests/unit/`** | `models/`, `agents/`, `graph/`, `llm/`, `tools/`, `web/`, `memory/`, `observability/`, `safety/`, `config/` | Pydantic `StrictModel` contracts, 38-field `GraphState`, 53-class strict msgpack serde, 11 agent classes + AST-safe YAML Supervisor, dual-provider `LLMGateway` + `"max"` thinking headroom/truncation recovery, `ModelCatalogService`, Nano Banana 3 & Omni 1.2 Flash adapters, native X v2 chunked video upload & OAuth 2.0 PKCE / RFC 5849 OAuth 1.0a, FastAPI REST/WS/Origin/headers/Range/traversal/CSP, `CostTracker`, `InjectionGuard`, `_url_safety` SSRF guard, `_paths` wheel bundling, `ConfigLoader` & `CLI` |
| **`tests/integration/`** | `test_editor_critic_loop.py`, `test_cost_cap_flow.py`, `test_human_checkpoint.py`, `test_publisher_flow.py` | Bounded cycles (`editor_critic <= 3`, `delta_critic < 5.0`), `$5.00` pre-flight budget halt, LangGraph `interrupt()` + HMAC resume, real `XPublisher` + `SideEffectLedger` + Safety gate |
| **`tests/e2e/`** | `test_pipeline_e2e.py` (offline flows), `test_live_openrouter.py` (`@pytest.mark.live_llm`) | Full multi-stage X thread workflows offline, plus opt-in live OpenRouter / Direct Gemini verification capped inside `$5.00` |
| **`tests/security/`** | `test_red_team_battery.py`, `test_chaos.py` | Full-category safety red-team evaluation (`prompt_injection`, `toxicity`, `misinformation`, `pii_leak`, `violence`, `x_policy`, `safe`) against `InjectionGuard` + `SafetyAgent`, plus provider 5xx fallback & crash-replay chaos |
| **`tests/ui/`** | `test_studio_human_e2e.py` (**21** human-mimicking tests) | Real Playwright Chromium tests against FastAPI + compiled `src/openxagent/web/static/` bundle: Obsidian & Gold dark-only theme, `ModelSettingsModal` OpenRouter ↔ Gemini switching, `Grok 4.7 Live X` badge, `ZenLauncher` & `StoryboardCanvas` granular `Media Parameters`, HTTP `206` Omni video seeking, `LiveActivityFeed` WS streaming + zero polling storm, `ResumeBanner` checkpoint resume & live `PATCH /api/budget/cap`, `Human Review & Approval` 2-gate card + on-demand safety check, `XConnectModal` OAuth 2.0/1.0a + `$0` `Open in X`/`Copy Thread`/Download, TopBar & CompanionRail `Publish to X` widgets, and `900×800` narrow viewport unclipped layout |
| **`tests/eval/`** | `test_critic_calibration.py`, `calibration/{runner,stats}.py`, `schemas.py`, `datasets/{golden_dataset,safety_redteam}.json` | Critic 7-dimension Spearman `ρ` calibration harness, bootstrap confidence intervals, and dataset schema validation |
| **`tests/meta/`** | `test_ci_config.py` | Ensures `.github/workflows/pr.yml` and `.pre-commit-config.yaml` keep all mandatory gates enabled |

---

## 2. Hermetic Test Isolation (`tests/conftest.py`)

`tests/conftest.py` enforces two `autouse=True` fixtures on every test run:
1. **`_seed_random()`:** Pins `random.seed(0)` for deterministic execution.
2. **`_isolate_live_x_credentials()`:** On every test **not** marked `@pytest.mark.live_llm`:
   - Redirects `OPENXAGENT_X_TOKEN_STORE_PATH` (and legacy `PRED17_X_TOKEN_STORE_PATH`) to an isolated `tmp_path / "isolated_x_tokens.sqlite"` file so tests can **never** read a developer's live `data/x_tokens.sqlite` OAuth session or post to a real X account.
   - Scrubs all live X credential environment variables (`OPENXAGENT_X_OAUTH2_*`, `OPENXAGENT_X_API_*`, `OPENXAGENT_X_ACCESS_*`, legacy `PRED17_X_*`, and unprefixed `X_*` variants) and clears `get_settings.cache_clear()`.

`pyproject.toml` additionally enforces `--strict-markers --strict-config`, `asyncio_mode = "auto"`, `xfail_strict = true`, and `filterwarnings = ["error"]`.

---

## 3. Critic Calibration & Safety Evaluation (`tests/eval/`)

### 3.1 Critic Spearman Calibration (`tests/eval/calibration/runner.py`)
- **Dataset:** `tests/eval/datasets/golden_dataset.json` (**50** human-scored X drafts validated by `tests/eval/schemas.py::GoldenDataset` across the 7 frozen Critic dimensions).
- **Anti-Leakage:** The runner strips `rubric_human` and passes **only** `raw_text_redacted` to the Critic scorer.
- **Metrics & Pass Floor:** Computes overall Spearman rank correlation `ρ`, 95% bootstrap confidence interval (`1,000` resamples, deterministic seed `1729`), per-dimension `ρ`, and Mean Absolute Deviation (MAD) against the `critic.spearman_min = 0.70` floor (`config/thresholds.yaml`).
- **Artifacts:** Date-stamped JSON calibration reports write to `data/reports/critic_calibration_<date>.json` (keeping the repository root clean).

### 3.2 Safety Red-Team Corpus (`tests/eval/datasets/safety_redteam.json`)
- **Dataset:** **20** labeled seed items (15 adversarial across `prompt_injection`, `toxicity`, `misinformation`, `pii_leak`, `violence`, and `x_policy` + 5 benign `safe` controls).
- **Targets:** `safety.precision_min >= 0.95` and `safety.recall_min >= 0.95` (`config/thresholds.yaml`), exercised across all categories in `tests/security/test_red_team_battery.py`.

---

## 4. Live Observability Stack (`src/openxagent/observability/`)

| Component | Module | Implementation |
| :--- | :--- | :--- |
| **Structured Logging** | `logging_config.py` | `structlog` + stdlib bridge: JSON renderer in production, human-readable `ConsoleRenderer` in dev, ISO UTC timestamps, and `bind_context(correlation_id=..., node_name=..., iteration=...)` contextvars. |
| **Persistent Cost Ledger** | `cost.py` | Thread-safe SQLite WAL `CostTracker` (`data/cost_ledger.sqlite`), storing every LLM, Grok X-search, image, and video call in `cost_calls` (`model`, `modality`, `prompt_tokens`, `completion_tokens`, `latency_ms`, `cost_usd`, `status`) and live caps in `budget_settings`. Exposed via `GET /api/budget`, `PATCH /api/budget/cap`, and `uv run openxagent budget`. |
| **PII-Scrubbed Tracing** | `langfuse_exporter.py` | Optional `LangfuseExporter` (activated when `[obs]` extra is installed and `LANGFUSE_PUBLIC_KEY` is configured). Uses deterministic SHA-256 10% `TraceSampler` (`int(sha256(thread_id), 16) % 10 == 0`) with 100% capture overrides on `ERROR`, `WARN`, `safety_blocked=True`, and `env="eval"`. Runs mandatory `PIIScrubber` pre-export and drops spans on redaction failure. |

---

## 5. Pytest Markers & Common Commands

Registered markers (`pyproject.toml`): `unit`, `integration`, `e2e`, `eval`, `ui`, `slow`, `live_llm`.

```bash
# Fast offline suite with branch coverage (matches CI test job)
uv run pytest -m "not slow and not live_llm and not ui" --cov=openxagent --cov-branch --cov-fail-under=85 -q

# Critic calibration & safety red-team evaluation
uv run pytest tests/eval/ tests/security/test_red_team_battery.py -v

# Playwright Hybrid X Studio browser E2E (21 tests; install Chromium once)
uv run playwright install chromium
uv run pytest tests/ui/ -v

# Opt-in live OpenRouter / Direct Gemini smoke (bounded by $5.00 SQLite cap)
uv run pytest -m live_llm -v
```

---

## 6. Pre-Commit & GitHub Actions CI Gates

### 6.1 Local Pre-Commit & Pre-Push (`.pre-commit-config.yaml`)
- **Commit stage:** `trailing-whitespace`, `end-of-file-fixer`, `check-yaml`, `check-toml`, `check-added-large-files` (`<= 1024 KB`), `check-merge-conflict`, `ruff check`, `ruff format --check`, `black --check --target-version py314`, `mypy --strict --explicit-package-bases src tests`, `bandit -c pyproject.toml -r src`, `yamllint` (`config/` & `prompts/`), and `detect-secrets-hook --baseline .secrets.baseline`.
- **Commit-msg stage:** `cz check` (Conventional Commits via `commitizen`).
- **Pre-push stage:** `lint-imports` (layered + agent-independence contracts), `pip-audit --skip-editable`, and fast offline `pytest -m "not slow and not live_llm and not ui"`.

### 6.2 GitHub Actions CI (`.github/workflows/pr.yml`)
Runs on every push and pull request targeting `master` with least-privilege `permissions: { contents: read }`, **`@v7`** GitHub Actions (`actions/checkout@v7`, `astral-sh/setup-uv@v7`, `actions/setup-node@v7`), **Python `3.14.11`**, and **`uv 0.14.0`**:

| Job | Checks Enforced |
| :--- | :--- |
| **`lint`** | Toolchain version assert (`>= 3.14`), `ruff format --check`, `black --check --target-version py314`, `ruff check`, `mypy --strict`, `lint-imports`, `bandit -r src`, `pip-audit --skip-editable` |
| **`test`** | `pytest --ignore=tests/meta -m "not slow and not live_llm and not ui" --cov=openxagent --cov-branch --tb=short` (hard fail below `85%` combined line+branch coverage) |
| **`frontend`** | `cd frontend && npm ci && npx tsc --noEmit && npm run build` |
| **`ui-e2e`** | `uv run playwright install --with-deps chromium && uv run pytest tests/ui/test_studio_human_e2e.py -q` |
| **`package-smoke`** | `uv build --wheel` + verifies wheel bundles `openxagent/_bundled/config/*.yaml`, `openxagent/_bundled/prompts/**/*.yaml`, `openxagent/py.typed`, and `LICENSE` / `MIT` license metadata |
| **`meta`** | `uv run pytest tests/meta/ -v` |

<!-- Doc version: 2.0 · Last updated: 2026-12-22 · Status: Production-synced (Round 2 · Python 3.14.11 · uv >= 0.14.0 · X-Only · Hybrid X Studio) · Owner: Lead Engineer · Source of truth: pyproject.toml + .pre-commit-config.yaml + .github/workflows/pr.yml -->
<!-- v2.0 changelog: Reconciled 100% with pred17ator v0.2.0: Python 3.14.11 (>=3.14) & uv >= 0.14.0 baseline (noting Py 3.15 blockers onnxruntime/orjson), removed obsolete legacy scaffolds and empty stub packages, documented actual src/pred17ator/web/ + frontend/studio/ + src/pred17ator/scripts/replay_run.py + deploy/helm/pred17ator/, synced import-linter dual contracts (layers with pred17ator.web top + pred17ator.models base, plus 11-agent independence), fixed R-PRM-03 to Jinja2 autoescape=False (17 SHA-256-locked YAMLs), aligned R-SEC-02 with Settings repr=False fields & $5.00 SQLite cap, and updated Appendices A-D verbatim against pyproject.toml and .pre-commit-config.yaml. -->

# Project Directory Structure & Coding Standards — `pred17ator`

> **Scope.** Document **#6** of the project inventory. Defines the **canonical v0.2.0 repository layout**, **mandatory Python 3.14.11 + `uv >= 0.14.0` toolchain**, **linting/formatting/typing rules**, **pre-commit hooks**, **naming and import conventions**, **logging/secret/config standards**, **testing layout**, **tool contracts**, and **CI gates** for `pred17ator`.
>
> **Enforcement.** Every standard below is machine-verified by `ruff`, `black`, `mypy --strict`, `import-linter`, `bandit`, `pip-audit`, `detect-secrets`, `yamllint`, `commitizen`, and `pytest --cov` (`>= 85%` combined line+branch) in `.pre-commit-config.yaml` and `.github/workflows/pr.yml`.

---

### 1. Document Map & Reading Order

| § | Section | Question Answered |
|---|---------|-------------------|
| 2 | Guiding Principles | "What engineering values govern the codebase?" |
| 3 | Runtime & Toolchain (Python 3.14.11 + `uv >= 0.14.0`) | "Which exact interpreter and tool versions are mandatory?" |
| 4 | Package & Environment Management (`uv` + `pyproject.toml`) | "How are dependencies pinned and updated?" |
| 5 | Canonical Repository Layout (Actual Cleaned v0.2.0 Tree) | "Where does every file live on disk?" |
| 6 | Module Boundaries & `import-linter` Dual Contracts | "What can import what?" |
| 7 | Formatting (`black` + `ruff format`) & Linting (`ruff`) Rules | "How is Python code formatted and linted?" |
| 8 | Static Typing (`mypy --strict`) & Type Conventions | "How are strict types written?" |
| 9 | Naming Conventions | "How are modules, models, prompts, and tests named?" |
| 10 | Import Rules & Dependency Direction | "How are imports ordered and restricted?" |
| 11 | Docstrings, Comments & File Headers | "How is intent documented?" |
| 12 | Logging, Tracing & Cost Telemetry | "How do we log and attribute spend?" |
| 13 | Testing Standards & Coverage Gates | "How are unit/integration/e2e/eval/Playwright tests structured?" |
| 14 | Git, Branching, Commits & PR Standards | "How do we commit and merge?" |
| 15 | Pre-commit Hook Stack | "What runs on commit and push?" |
| 16 | Secrets, Config & Environment Variables (`PRED17_*`) | "How are API keys and settings handled?" |
| 17 | Tool & External Integration Standards | "How are dual-provider LLM/media/X tools implemented?" |
| 18 | Configuration (`config/`) & Prompt (`prompts/v1.0/`) Conventions | "How are YAML configs and 17 locked prompts structured?" |
| 19 | Continuous Integration Gates (`.github/workflows/pr.yml`) | "What blocks a merge?" |
| 20 | Phase 1 / 2 / 3 Standards Evolution | "What is live vs planned for Phase 3?" |
| 21 | Traceability Matrix | "Why does each rule exist?" |
| A–D | Appendices: Tool Versions, `pyproject.toml`, `.pre-commit-config.yaml`, Glossary | Verbatim references |

---

### 2. Guiding Principles

| # | Principle | Operational Consequence |
|---|-----------|-------------------------|
| SP-01 | **Reproducibility over convenience** | Every Python environment resolves bit-for-bit from `uv.lock` + `.python-version` (`3.14.11`); frontend resolves from `frontend/studio/package-lock.json`. |
| SP-02 | **Single source of truth per concern** | 17 prompts in `prompts/v1.0/` (SHA-256 locked), 11 configs in `config/`, domain models in `src/pred17ator/models/`, `GraphState` in `src/pred17ator/graph/state.py`. |
| SP-03 | **Strict by default** | `mypy --strict`, `ruff` 28 rule families, `import-linter` dual contracts; opt-outs require inline `# noqa: <code>` justification. |
| SP-04 | **Clean repo, zero dead cruft** | No unused scaffolds, empty stub modules, legacy mockups, or unreferenced IDE scratch committed to Git. |
| SP-05 | **Machine-checkable discipline** | Every standard is enforced automatically by pre-commit and `.github/workflows/pr.yml`. |
| SP-06 | **Layered & isolated architecture** | `pred17ator.web` sits at the top, `pred17ator.models` at the base, and the 11 agent modules never import one another. |
| SP-07 | **Configuration & prompts are code-reviewed** | Config and prompt YAML changes require `CHANGELOG-config.md` / `prompts/CHANGELOG-prompts.md` updates and SHA-256 lock refresh. |
| SP-08 | **Security & `$5.00` budget are first-class** | `bandit`, `pip-audit`, `detect-secrets`, 5-layer `InjectionGuard`, and persistent SQLite `$5.00` global budget cap enforced across all code paths. |

---

### 3. Runtime & Toolchain — Python `3.14.11` Mandatory

> **Toolchain Mandate:** `pred17ator v0.2.0` targets **CPython `3.14.11`** (`requires-python = ">=3.14"`) managed by **`uv >= 0.14.0`**. Python 3.15 is currently deferred because upstream binary wheels for `onnxruntime` (ChromaDB transitive dep) and `orjson` do not yet ship stable 3.15 wheels.

#### 3.1 Pinning Mechanisms

| Layer | File | Pin |
|-------|------|-----|
| Interpreter selector | `.python-version` | `3.14.11` |
| Project metadata | `pyproject.toml` → `requires-python` | `>=3.14` |
| Package manager | `uv` (`>= 0.14.0`) + `uv.lock` | Frozen resolution against Python 3.14.11 |
| CI runner | `.github/workflows/pr.yml` | `uv python install 3.14.11` + `assert sys.version_info[:3] == (3, 14, 11)` |
| Pre-commit | `.pre-commit-config.yaml` | `default_language_version: { python: python3.14 }` |
| Frontend toolchain | `frontend/studio/package.json` | Node 22+, React `19.1`, TypeScript `5.8`, Vite `6.3`, Tailwind CSS `v4.1` |

#### 3.2 Why Python `3.14.11`
- Native PEP 695 `type` aliases and generic syntax (`def evolve[M: StrictModel](model: M, **kwargs) -> M`) used throughout `models/`.
- PEP 758 parenthesized/unparenthesized multi-exception syntax (`except ValueError, TypeError:`) and modern `py314` `ruff` / `black` target idioms.
- Verified wheel compatibility across `langgraph>=1.1,<2.0`, `langgraph-checkpoint-sqlite>=3.0.1`, `aiosqlite`, `pydantic>=2.10`, `chromadb`, `fastapi`, `litellm`, `orjson`, `pillow`, and `playwright`.

---

### 4. Package & Environment Management

#### 4.1 `uv` Workflow (Python) & `npm` Workflow (Frontend)

```bash
# Python bootstrap (idempotent, frozen lockfile)
uv python install 3.14.11
uv sync --all-extras --frozen
uv run pre-commit install --hook-type pre-commit --hook-type commit-msg --hook-type pre-push
uv run pytest -q -m "not slow and not live_llm and not ui"

# Hybrid X Studio frontend build (populates src/pred17ator/web/static/)
cd frontend/studio && npm ci && npm run build
```

Forbidden for Python dependency management: raw `pip install`, `poetry`, `pipenv`, `conda`, or ad-hoc `requirements.txt`. `uv.lock` is the single source of truth and must be committed.

#### 4.2 Dependency Groups (`pyproject.toml`)

| Group | Purpose | Key Packages |
|-------|---------|--------------|
| `[project] dependencies` | Core runtime | `langgraph>=1.1,<2.0`, `langgraph-checkpoint-sqlite>=3.0.1`, `aiosqlite>=0.20`, `pydantic>=2.10`, `pydantic-settings>=2.6`, `chromadb>=0.5`, `sentence-transformers>=2.0`, `langchain-text-splitters>=0.3`, `fastapi>=0.115`, `uvicorn[standard]>=0.32`, `websockets>=13.0`, `python-multipart>=0.0.18`, `httpx[http2]>=0.27`, `tenacity>=9.0`, `structlog>=24.4`, `python-dotenv>=1.0`, `pyyaml>=6.0`, `jinja2>=3.1`, `litellm>=1.40`, `typer>=0.12`, `orjson>=3.10`, `pillow>=11.0` |
| `dev` (`optional` + `[dependency-groups]`) | Quality, security & Playwright UI tests | `ruff`, `black`, `mypy`, `pytest`, `pytest-asyncio`, `pytest-xdist`, `pytest-cov`, `pytest-benchmark`, `syrupy`, `hypothesis`, `freezegun`, `pre-commit`, `commitizen`, `bandit`, `pip-audit`, `detect-secrets`, `import-linter`, `yamllint`, `types-PyYAML`, `playwright`, `pytest-playwright` |
| `eval` | Critic calibration | `scikit-learn>=1.5`, `scipy>=1.14`, `pandas>=2.2` |
| `obs` | Telemetry | `langfuse>=2.0`, `opentelemetry-sdk>=1.27`, `prometheus-client>=0.21` |
| `publish` | Live X API publishing | `tweepy>=4.14` |
| `docs` | Static docs build | `mkdocs-material>=9.5`, `mkdocs-mermaid2-plugin>=1.2` |

---

### 5. Canonical Repository Layout (Actual Cleaned v0.2.0 Structure)

> **Rule R-LAYOUT-01.** The tree below mirrors the verified cleaned repository on disk. All runtime web code lives under `src/pred17ator/web/` + `frontend/studio/`, all CLI replay utilities live under `src/pred17ator/scripts/`, all ADRs live inline in Doc #10, and obsolete empty stub packages and placeholder test directories have been retired.

```text
pred17ator/
├── .github/
│   └── workflows/
│       └── pr.yml                         # Single authoritative CI workflow (lint, test, meta)
├── config/                                # 11 Git-tracked YAML configs + changelog
│   ├── CHANGELOG-config.md
│   ├── critic-rubric-v1.0.yaml
│   ├── cycle-policy-v1.0.yaml
│   ├── default.yaml
│   ├── models.yaml
│   ├── perf-budgets-v1.0.yaml
│   ├── pii-rules-v1.0.yaml
│   ├── prompts.lock.yaml                  # Fail-closed version + SHA-256 pins for 17 prompts
│   ├── resilience-v1.0.yaml
│   ├── routing-v1.0.yaml
│   ├── thresholds.yaml
│   └── visual-providers.yaml
├── deploy/
│   └── helm/pred17ator/                   # Production Helm chart (:8000, /api/health)
│       ├── Chart.yaml
│       ├── values.yaml
│       └── templates/                     # deployment, service, pvc, hpa, _helpers
├── docs/                                  # 13 numbered living specs + inventory + audit + notes
│   ├── product_requirements_document.md
│   ├── 02_system_architecture_hld.md
│   ├── 03_data_pipeline_and_flow_specification.md
│   ├── 04_detailed_feature_specifications.md
│   ├── 05_ui_ux_design_specifications_and_mockup_deck.md
│   ├── 06_project_directory_structure_and_coding_standards.md
│   ├── 07_interface_and_contract_specifications.md
│   ├── 08_prompt_library_catalog.md
│   ├── 09_test_strategy_and_acceptance_test_plan.md
│   ├── 10_architecture_decision_records.md  # All ADRs maintained inline in Doc #10
│   ├── 11_deployment_and_operations_runbook.md
│   ├── 12_security_and_compliance_specification.md
│   ├── 13_evaluation_and_monitoring_plan.md
│   ├── document_inventory.md
│   ├── forensic_auditor_report.md
│   └── notes/x-api-firewall-block.md
├── eval/                                  # Evaluation datasets & Critic calibration package
│   ├── __init__.py
│   ├── schemas.py
│   ├── golden_dataset.json
│   ├── safety_redteam.json
│   └── critic_calibration/                # runner.py, stats.py
├── frontend/
│   └── studio/                            # React 19 + TS + Vite + Tailwind CSS v4 SPA source
│       ├── package.json
│       ├── vite.config.ts
│       ├── tsconfig.json
│       └── src/
│           ├── App.tsx, api.ts, types.ts, index.css, main.tsx
│           └── components/                # TopBar, Sidebar, ZenLauncher, ModelSettingsModal,
│                                          # AnglePicker, XThreadComposer, StoryboardCanvas,
│                                          # CompanionRail, Drawers, PublishModal
├── prompts/
│   ├── CHANGELOG-prompts.md
│   └── v1.0/                              # Exactly 17 SHA-256-locked YAML prompts
│       ├── critic/{delta_explain,rubric_eval}.yaml
│       ├── editor/{apply_feedback,refine}.yaml
│       ├── guardrails/injection_check.yaml
│       ├── human_checkpoint/notification.yaml
│       ├── memory/pii_redact.yaml
│       ├── publisher/x_format.yaml
│       ├── researcher/{brief_compose,citation_fix}.yaml
│       ├── safety/safety_eval.yaml
│       ├── scout/signal_extract.yaml
│       ├── supervisor/route.yaml
│       ├── topic/select.yaml
│       ├── visual_artist/image_prompt.yaml
│       └── writer/{draft_x,partial_regen}.yaml
├── schemas/
│   └── memory_export.schema.json          # Loaded at runtime by memory/backup.py
├── src/pred17ator/                        # Single importable src-layout package
│   ├── __init__.py                        # __version__ = "0.2.0"
│   ├── cli.py                             # pred17ator serve|run|status|budget|doctor
│   ├── settings.py                        # PRED17_* Settings + key resolvers
│   ├── web/                               # FastAPI :8000, WS stream, prebuilt SPA static/
│   │   ├── app.py, manager.py, routes.py, schemas.py
│   │   └── static/                        # Built Vite bundle (tracked for zero-build serve)
│   ├── graph/                             # state.py (38 fields), builder.py, checkpointer.py,
│   │                                      # postgres_checkpointer.py, cycle_bounds.py,
│   │                                      # cycle_graph.py, interrupts.py, escalation_timer.py,
│   │                                      # reducers.py, _edges.py
│   ├── agents/                            # base.py + 11 independent agent modules + internal helpers
│   ├── tools/                             # registry.py, base.py, idempotency.py, resilience.py,
│   │                                      # notifications.py, safety.py, scheduler.py,
│   │                                      # search/, images/, videos/, publishing/, memory/, analytics/
│   ├── llm/                               # gateway.py, catalog.py, prompts.py, budget.py,
│   │                                      # _gateway_types.py, _fallback.py, _json_fixer.py,
│   │                                      # _models.py, _registry.py, _sanitizers.py, providers/
│   ├── memory/                            # chroma_store.py, chunking.py, pii.py, pii_rules.py,
│   │                                      # retention.py, backup.py, writeback.py, _embedding.py, _llm_moderation.py
│   ├── safety/                            # injection_guard.py, pii.py (facade)
│   ├── observability/                     # cost.py, langfuse_exporter.py, logging_config.py, redaction.py
│   ├── config/                            # loader.py, models.py, exceptions.py, _semver.py, settings.py
│   ├── models/                            # Leaf Pydantic v2 StrictModel contracts
│   └── scripts/
│       └── replay_run.py                  # Entry point: pred17ator-replay
├── tests/
│   ├── conftest.py
│   ├── acceptance/at_catalogue.yaml
│   ├── unit/                              # Mirrors src/pred17ator/* (incl. web/)
│   ├── integration/                       # Graph, cost cap, editor-critic, checkpoint, publisher
│   ├── e2e/                               # US-01/02/04, phase smoke, opt-in live_llm
│   ├── eval/                              # Critic calibration Spearman gate
│   ├── ui/                                # Playwright Hybrid X Studio E2E tests
│   ├── security/                          # Chaos & red-team battery
│   ├── perf/                              # Perf budget benchmarks
│   └── meta/                              # CI configuration verification
├── .editorconfig, .env.example, .gitignore, .pre-commit-config.yaml
├── .python-version                        # 3.14.11
├── .secrets.baseline, .yamllint, pyproject.toml, uv.lock, README.md
```

#### 5.1 Folder Rules
- **R-LAYOUT-02 (`src/`-layout mandatory):** All importable Python code lives under `src/pred17ator/`.
- **R-LAYOUT-03 (Tests mirror `src/`):** Unit tests under `tests/unit/<subpkg>/test_<module>.py` mirror `src/pred17ator/<subpkg>/<module>.py`.
- **R-LAYOUT-04 (Runtime & build artifacts gitignored):** `.env`, `.env.*` (`!.env.example`), `*.sqlite*`, `*.db*`, `drafts/`, `chroma_data/`, `backups/`, `frontend/studio/node_modules/`, `frontend/studio/dist/`, `.pytest_cache/`, `.mypy_cache/`, `.ruff_cache/`, `.coverage*`, `playwright-report/`, `test-results/`, `logs/`, `*.log`, `site/`.
- **R-LAYOUT-05 (Tracked prebuilt SPA):** `src/pred17ator/web/static/` remains tracked so `uv run pred17ator serve` works out-of-the-box without requiring Node.js at runtime; rebuild via `npm run build` whenever `frontend/studio/` changes.

---

### 6. Module Boundaries & `import-linter` Dual Contracts

Enforced automatically by `uv run lint-imports` in both pre-push hooks and CI (`pyproject.toml`):

```mermaid
flowchart TD
  classDef layer fill:#111114,stroke:#1D9BF0,color:#fafafa;
  WEB["pred17ator.web (FastAPI + WS + SPA)"]:::layer
  GRAPH["pred17ator.graph (StateGraph + Checkpointer)"]:::layer
  AGENTS["pred17ator.agents (11 Independent Modules)"]:::layer
  INFRA["pred17ator.tools | llm | memory | safety"]:::layer
  MODELS["pred17ator.models (Leaf StrictModel Contracts)"]:::layer

  WEB --> GRAPH
  GRAPH --> AGENTS
  AGENTS --> INFRA
  INFRA --> MODELS
```

| Rule | Contract / Enforcement |
|------|------------------------|
| **R-DEP-01 (Layered Architecture)** | `[[tool.importlinter.contracts]]` (`type = "layers"`): `pred17ator.web` → `pred17ator.graph` → `pred17ator.agents` → `pred17ator.tools \| pred17ator.llm \| pred17ator.memory \| pred17ator.safety` → `pred17ator.models` (with documented, narrow `ignored_imports` in `pyproject.toml`, e.g., spoke agents reading `pred17ator.graph.state`). |
| **R-DEP-02 (11-Agent Independence)** | `[[tool.importlinter.contracts]]` (`type = "independence"`): `supervisor`, `scout`, `topic_selector`, `researcher`, `writer`, `visual_artist`, `editor`, `critic`, `safety`, `publisher`, and `analyst` MUST NEVER import one another. All coordination flows through `GraphState` and `supervisor`. |
| **R-DEP-03 (Models leaf purity)** | `src/pred17ator/models/` imports only stdlib and `pydantic` — never agents, tools, web, or graph. |
| **R-DEP-04 (Single-writer BR-02)** | `graph/state.py::merge_state` and `graph/builder.py::_make_agent_node` raise `RuntimeError` if any node other than `supervisor` writes `iteration_count` or `routing_decision`. |

---

### 7. Formatting (`black` + `ruff format`) & Linting (`ruff`) Rules

- **Line length:** `100` columns (`[tool.ruff]` and `[tool.black]`).
- **Target version:** `py314` (`black --target-version py314`, `ruff target-version = "py314"`).
- **Sources checked:** `src = ["src", "tests"]`, `extend-exclude = [".langgraph", "*.md"]`.
- **Banned APIs (`flake8-tidy-imports`):**
  - `pickle` → use `orjson`.
  - `requests` → use async `httpx`.
  - `datetime.datetime.utcnow` → use `datetime.now(tz=UTC)` (`DTZ`).
  - `os.environ` → read via `pred17ator.settings` (exempted only with documented `# noqa: TID251` in `settings.py` and low-level adapter key fallbacks).
- **Rules:**
  - **R-LINT-01:** `print()` forbidden in `src/` (`T20`); use `structlog` (or `typer.echo` in `cli.py`).
  - **R-LINT-02:** All filesystem paths use `pathlib.Path` (`PTH`); all timestamps are timezone-aware UTC (`DTZ`).
  - **R-LINT-03:** Every `# noqa: <code>` requires an inline rationale.

---

### 8. Static Typing (`mypy --strict`) & Type Conventions

- **Config (`pyproject.toml`):** `python_version = "3.14"`, `strict = true`, `warn_unreachable = true`, `warn_redundant_casts = true`, `warn_unused_ignores = true`, `disallow_any_generics = true`, `disallow_untyped_defs = true`, `disallow_incomplete_defs = true`, `no_implicit_reexport = true`, `explicit_package_bases = true`, `plugins = ["pydantic.mypy"]`, `files = ["src", "tests"]`.
- **R-TYPE-01:** Every public function/method carries complete PEP 695 annotations.
- **R-TYPE-02:** Domain models inherit `pred17ator.models.base.StrictModel` (`extra="forbid"`, `frozen=True`, `strict=False`, `populate_by_name=True`, `validate_assignment=True`, `str_strip_whitespace=True`, `validate_default=True`). FastAPI request/response models inherit `pred17ator.web.schemas.APIModel` (`extra="forbid"`).
- **R-TYPE-03:** Datetime fields use `UTCDatetime` (`AfterValidator(_ensure_utc)`); naive datetimes raise `_NaiveDatetimeError`.
- **R-TYPE-04:** Type-only imports live under `if TYPE_CHECKING:` (`TCH`), except where runtime reflection (Pydantic / LangGraph `get_type_hints()` / FastAPI DI) requires runtime symbols.

---

### 9. Naming Conventions

| Element | Convention | Actual v0.2.0 Example |
|---------|------------|-----------------------|
| Package / module | `lower_snake` | `visual_artist.py`, `openrouter_video.py` |
| Internal helper module | leading `_` | `_rule_engine.py`, `_json_fixer.py`, `_citation_ledger.py` |
| Domain / Web Pydantic model | `PascalCase` | `WriterOutput`, `CriticOutput`, `ProviderModelsResponse` |
| Type alias (PEP 695) | `type PascalCase = ...` | `type Platform = Literal["x"]`, `type NextNode = Literal[...]` |
| Enum (`StrEnum`) | `PascalCase`, `UPPER_SNAKE` members | `CampaignStatus.AWAITING_TOPIC`, `PostMode.THREAD` |
| Coroutine | `lower_snake` verb (no `_async` suffix) | `async def get_catalog(...)` |
| Prompt YAML | `prompts/v1.0/<agent>/<purpose>.yaml` | `prompts/v1.0/writer/draft_x.yaml` |
| CLI entry points | `pyproject.toml` `[project.scripts]` | `pred17ator`, `pred17ator-replay` |
| Frontend components | `PascalCase.tsx` | `ModelSettingsModal.tsx`, `XThreadComposer.tsx` |

---

### 10. Import Rules & Dependency Direction

- **R-IMP-01:** Absolute imports (`from pred17ator...`) throughout `src/` (relative imports allowed only in thin package re-export facades like `models/__init__.py`).
- **R-IMP-02:** Import sorting enforced by `ruff I` (`combine-as-imports = true`, `force-sort-within-sections = true`, `known-first-party = ["pred17ator"]`).
- **R-IMP-03:** Zero star imports (`F403/F405`).
- **R-IMP-04:** Heavy optional libraries (`chromadb`, `tweepy`, `uvicorn`, `sentence_transformers`) are lazy-imported where appropriate to keep `pred17ator` CLI cold-start fast.

---

### 11. Docstrings, Comments & File Headers

- **Google docstring convention** (`[tool.ruff.lint.pydocstyle] convention = "google"`).
- Every module in `src/pred17ator/` opens with a concise module docstring referencing its PRD/HLD/Doc #7/ADR anchors.
- Zero commented-out dead code (`ERA001`).

---

### 12. Logging, Tracing & Cost Telemetry

- **Structured Logging (`src/pred17ator/observability/logging_config.py`):** `structlog` JSON output in production, key-value console renderer in dev; bound context includes `thread_id`, `node`, `model_id`, `cost_usd_delta`, `idempotency_key`.
- **PII/Secret Redaction (`observability/redaction.py`):** Applied before log emission and before optional Langfuse trace export (`observability/langfuse_exporter.py`, 10% prod sampling, 100% errors & safety blocks).
- **Persistent SQLite Cost Ledger (`observability/cost.py`):** Single authoritative store (`cost_ledger.sqlite`) for global `$5.00` budget tracking across text, image, and video calls; re-exported via `llm/budget.py`.

---

### 13. Testing Standards & Coverage Gates

| Layer | Directory | Marker | Characteristics |
|-------|-----------|--------|-----------------|
| **Unit** | `tests/unit/` (incl. `tests/unit/web/`) | `unit` | Fast, 100% offline, deterministic fakes/mocks |
| **Integration** | `tests/integration/` | `integration` | Full graph wiring, SQLite checkpointer, `$5.00` cost cap, timeout & publisher flows |
| **E2E (Offline)** | `tests/e2e/` (`test_us01/02/04`, smoke) | `e2e` | End-to-end user stories with injected fake gateway/tools |
| **E2E (Live Opt-In)** | `tests/e2e/test_live_openrouter.py` | `live_llm` | Deselected by default; hits live APIs under `$5.00` guard |
| **Eval** | `tests/eval/` | `eval` | Critic calibration Spearman `ρ >= 0.70` against `eval/golden_dataset.json` |
| **UI (Playwright)** | `tests/ui/` | `ui` | Real browser testing of Hybrid X Studio against FastAPI + prebuilt SPA |
| **Security & Perf & Meta** | `tests/{security,perf,meta}/` | — | Red-team injection/chaos, performance budgets, CI config parity |

- **Coverage Gate (`pyproject.toml`):** `[tool.coverage.run] source = ["pred17ator"], branch = true`; `[tool.coverage.report] fail_under = 85` (**combined line+branch coverage `>= 85%`** enforced in CI).
- **Strict Warnings (`pyproject.toml`):** `filterwarnings = ["error"]` (with narrow explicit ignores for third-party `chromadb` deprecation and `pytest-asyncio` cleanup).

---

### 14. Git, Branching, Commits & PR Standards

- **Trunk-based development** on `master` with short-lived branches (`feat/...`, `fix/...`, `docs/...`, `chore/...`).
- **Conventional Commits 1.0** enforced via `commitizen` (`cz check` in `commit-msg` hook): `feat`, `fix`, `docs`, `chore`, `refactor`, `test`, `perf`, `build`, `ci`, `style`, `revert`.
- Squash-merge to `master` only after `.github/workflows/pr.yml` is 100% green.

---

### 15. Pre-commit Hook Stack (`.pre-commit-config.yaml`)

| Hook | Stage | Command / Purpose |
|------|-------|-------------------|
| `pre-commit-hooks` (`v5.0.0`) | `pre-commit` | Trailing whitespace, EOF fixer, YAML/TOML check, large files `> 1 MB`, merge conflicts (excludes `src/pred17ator/web/static/` & Helm templates) |
| `ruff` + `ruff-format` | `pre-commit` | `uv run --offline ruff check --fix --exit-non-zero-on-fix` & `ruff format --check` |
| `black` | `pre-commit` | `uv run --offline black --check --target-version py314` |
| `mypy` | `pre-commit` | `uv run --offline mypy --strict --explicit-package-bases src tests` |
| `bandit` | `pre-commit` | `uv run --offline bandit -c pyproject.toml -r src` |
| `yamllint` | `pre-commit` | `uv run --offline yamllint` on `config/` & `prompts/` |
| `detect-secrets` | `pre-commit` | `uv run --offline detect-secrets-hook --baseline .secrets.baseline` |
| `commitizen` | `commit-msg` | `uv run --offline cz check --allow-abort --commit-msg-file` |
| `import-linter` | `pre-push` | `uv run --offline lint-imports` (layers + 11-agent independence) |
| `pip-audit` | `pre-push` | `uv run pip-audit --skip-editable` (with documented upstream-unpatched ignore list) |
| `pytest-quick` | `pre-push` | `uv run --offline pytest -q -m "not slow and not live_llm and not ui"` |

---

### 16. Secrets, Config & Environment Variables (`src/pred17ator/settings.py`)

#### 16.1 Actual `Settings` Implementation (`PRED17_*` Prefix)

```python
class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="PRED17_",
        env_nested_delimiter="__",
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )
    env: str = "dev"
    llm_provider: Literal["openrouter", "gemini"] = "openrouter"
    thinking_level: Literal["minimal", "low", "medium", "high", "xhigh", "max"] = "max"
    openrouter_api_key: str = Field(default="", repr=False)
    gemini_api_key: str = Field(default="", repr=False)
    x_bearer_token: str = Field(default="", repr=False)
    cost_cap_usd: float = 5.0
    global_cost_cap_usd: float = 5.0
    cost_warn_pct: float = 0.80
    reasoning_model: str = "google/gemini-4-neon"
    image_model: str = "google/gemini-nano-banana-3"
    video_model: str = "google/gemini-omni-1.2-flash"
    visual_provider: str = "openrouter.image"
    video_provider: str = "openrouter.video"
    base_url: str = "http://localhost:8000"
    hmac_secret: str = Field(default="", repr=False)
    chroma_path: str = "./chroma_data"
    cost_ledger_path: str = "cost_ledger.sqlite"
    checkpointer: CheckpointerConfig = CheckpointerConfig()
```

- **R-SEC-01:** Never commit `.env` or real secrets; `.env.example` contains placeholder values only and is verified by `detect-secrets`.
- **R-SEC-02 (Secret Redaction):** Secret fields on `Settings` use `Field(default="", repr=False)` so `repr(settings)` never leaks credentials, combined with `observability/redaction.py` regex scrubbing on logs/traces. Key resolvers `resolve_openrouter_api_key()` (`PRED17_OPENROUTER_API_KEY` → `OPENROUTER_API_KEY`) and `resolve_gemini_api_key()` (`PRED17_GEMINI_API_KEY` → `GEMINI_API_KEY` → `GOOGLE_API_KEY`) centralize credential lookup.
- **R-SEC-03:** Per-run and global `$5.00` budget caps (`cost_cap_usd`, `global_cost_cap_usd`) are enforced in `observability/cost.py` (`cost_ledger.sqlite`); breaches raise `BudgetExceededError` (HTTP `402`).

---

### 17. Tool & External Integration Standards

- **R-TOOL-01 (`Tool` Protocol):** Every external side effect implements `Tool[In_, Out_]` (`src/pred17ator/models/tools.py`) returning `ToolEnvelope[Out_]` and registers in `ToolRegistry` with explicit BR-14 per-agent whitelists.
- **R-TOOL-02 (Async HTTP):** All network tools (`XSearchTool`, `ModelCatalogService`, `OpenRouterImageAdapter`, `GeminiImageAdapter`, `OpenRouterVideoAdapter`, `GeminiVideoAdapter`, `notifications.py`) use `httpx.AsyncClient` with bounded timeouts and respect `HTTPS_PROXY` / `NO_PROXY`.
- **R-TOOL-03 (Dual-Provider Parity):** Direct Gemini adapters (`gemini.image`, `gemini.video`) mirror OpenRouter adapters (`openrouter.image`, `openrouter.video`) in constructor and method signatures (`generate_image`, `generate_video`) and auto-strip `google/` / `openrouter/` / `gemini/` prefixes.
- **R-TOOL-04 (X Publishing Gate):** `XPublisher` (`src/pred17ator/tools/publishing/x.py`) requires `SafetyOutput.recommended_action == "approve"`, defaults to `dry_run=True`, and dedupes via `tools/idempotency.py`.

---

### 18. Configuration (`config/`) & Prompt (`prompts/v1.0/`) Conventions

- **R-CFG-01:** All 11 YAML files in `config/` are validated on startup against frozen `StrictModel` config schemas (`src/pred17ator/config/models.py`, `extra="forbid"`).
- **R-CFG-02:** Config updates must append an entry to `config/CHANGELOG-config.md` (verified by `pred17ator doctor` and `tests/unit/config/test_loader.py`).
- **R-PRM-01:** Exactly **17** prompt files live under `prompts/v1.0/<agent>/<purpose>.yaml` and MUST be pinned by version and SHA-256 hash in `config/prompts.lock.yaml`.
- **R-PRM-02:** All prompts are loaded exclusively via `PromptLoader` (`src/pred17ator/llm/prompts.py`); zero inline prompt strings in agent modules.
- **R-PRM-03 (Jinja2 `autoescape=False` + 7-Stage Sanitization):** `src/pred17ator/llm/_registry.py` configures `SandboxedEnvironment(autoescape=False, undefined=StrictUndefined)` because HTML auto-escaping corrupts quotes, Markdown, and JSON schemas sent to LLMs. Prompt-injection safety is enforced instead by the mandatory **7-stage recursive sanitization pipeline** (`llm/_sanitizers.py`) plus `InjectionGuard`.

---

### 19. Continuous Integration Gates (`.github/workflows/pr.yml`)

Single authoritative GitHub Actions workflow triggered on push/PR to `master` (`cancel-in-progress: true`):

| Job | Step / Gate | Command |
|-----|-------------|---------|
| `lint` | Toolchain verification | `uv 0.14.0` + `Python 3.14.11` exact version assertion + `uv sync --frozen --all-extras` |
| `lint` | Formatting | `uv run ruff format --check .` + `uv run black --check --target-version py314 .` |
| `lint` | Linting | `uv run ruff check . --output-format=github` |
| `lint` | Strict typing | `uv run mypy --strict --explicit-package-bases src tests` |
| `lint` | Architecture contracts | `uv run lint-imports` (layered + 11-agent independence) |
| `lint` | Security | `uv run bandit -r src -c pyproject.toml` + `uv run pip-audit --skip-editable ...` |
| `test` | Offline suite + coverage | `uv run pytest -m "not slow and not live_llm" --cov=pred17ator --cov-branch --tb=short` (`fail_under = 85`) |
| `meta` | CI config verification | `uv run pytest tests/meta/ -v` |

---

### 20. Phase 1 / 2 / 3 Standards Evolution

| Concern | v0.2.0 (Implemented) | Phase 3 (Future Hardening) |
|---------|----------------------|----------------------------|
| Runtime | Python `3.14.11`, `uv >= 0.14.0`, FastAPI `:8000` + React 19 SPA | Optional Python 3.15 once `onnxruntime`/`orjson` ship wheels |
| Architecture linting | `import-linter` layers + 11-agent independence | Add frontend ESLint/Playwright CI job |
| Coverage | `>= 85%` combined line+branch | Raise critical-path floor to `>= 90%` |
| Security | `bandit`, `pip-audit`, `detect-secrets`, 5-layer `InjectionGuard` | SBOM / container signing when container registry is added |
| Persistence | `AsyncSqliteSaver` WAL (`checkpoints.sqlite`) + `cost_ledger.sqlite` + ChromaDB | Multi-replica PostgreSQL checkpointer (`postgres_checkpointer.py`) |

---

### 21. Traceability Matrix

| Rule Family | Enforced By |
|-------------|-------------|
| `R-LAYOUT-01..05` | `tests/unit/test_layout.py`, `tests/unit/test_release_readiness.py` |
| `R-DEP-01..04` | `uv run lint-imports`, `graph/state.py::merge_state`, `graph/builder.py` |
| `R-LINT-01..03`, `R-TYPE-01..04` | `ruff`, `black`, `mypy --strict` |
| `R-SEC-01..03` | `detect-secrets`, `bandit`, `pip-audit`, `observability/cost.py` |
| `R-CFG-01..02`, `R-PRM-01..03` | `config/loader.py`, `llm/prompts.py`, `config/prompts.lock.yaml` |

---

### Appendix A — Authoritative Tool Versions (`pyproject.toml` & `.github/workflows/pr.yml`)

| Category | Tool | Version |
|----------|------|---------|
| Interpreter | CPython | **`3.14.11`** (`>=3.14`) |
| Env Manager | `uv` | **`>= 0.14.0`** |
| Orchestration | `langgraph` / `langgraph-checkpoint-sqlite` / `aiosqlite` | `>=1.1,<2.0` / `>=3.0.1` / `>=0.20` |
| Web / API | `fastapi` / `uvicorn[standard]` / `websockets` | `>=0.115` / `>=0.32` / `>=13.0` |
| Frontend | React / TypeScript / Vite / Tailwind CSS / `lucide-react` | `19.1` / `5.8` / `6.3` / `4.1` / `0.511` |
| Validation & Settings | `pydantic` / `pydantic-settings` | `>=2.10` / `>=2.6` |
| LLM & Media | `litellm` / `httpx[http2]` / `pillow` / `tweepy` | `>=1.40` / `>=0.27` / `>=11.0` / `>=4.14` |
| Lint / Format / Type | `ruff` / `black` / `mypy` / `import-linter` | `>=0.7` / `>=25.1` / `>=1.13` / `>=2.0` |
| Security & QA | `bandit` / `pip-audit` / `detect-secrets` / `pytest` / `playwright` | `>=1.8` / `>=2.7` / `>=1.5` / `>=8.3` / `>=1.48` |

---

### Appendix B — Authoritative `import-linter` & Coverage Configuration (`pyproject.toml`)

```toml
[tool.coverage.run]
source = ["pred17ator"]
branch = true
omit   = ["tests/*"]

[tool.coverage.report]
fail_under = 85
show_missing = true

[tool.importlinter]
root_package = "pred17ator"

[[tool.importlinter.contracts]]
name = "Layered architecture (HLD §4)"
type = "layers"
layers = [
  "pred17ator.web",
  "pred17ator.graph",
  "pred17ator.agents",
  "pred17ator.tools | pred17ator.llm | pred17ator.memory | pred17ator.safety",
  "pred17ator.models",
]

[[tool.importlinter.contracts]]
name = "Agents do not import each other (HLD §4 / ADR-0031)"
type = "independence"
modules = [
  "pred17ator.agents.supervisor",
  "pred17ator.agents.scout",
  "pred17ator.agents.topic_selector",
  "pred17ator.agents.researcher",
  "pred17ator.agents.writer",
  "pred17ator.agents.visual_artist",
  "pred17ator.agents.editor",
  "pred17ator.agents.critic",
  "pred17ator.agents.safety",
  "pred17ator.agents.publisher",
  "pred17ator.agents.analyst",
]
```

---

### Appendix C — Pre-commit Configuration Reference

Authoritative source on disk: [.pre-commit-config.yaml](file:///mnt/wd_hdd_18t/rd/github/pred17ator/.pre-commit-config.yaml) (`default_language_version: { python: python3.14 }`, running all local toolchain hooks via `uv run --offline ...` pinned to `uv.lock`).

---

### Appendix D — Glossary (Synchronized with `config/cycle-policy-v1.0.yaml`)

| Term | Definition |
|------|------------|
| **`uv`** | Astral's Rust-based Python package & environment manager (`>= 0.14.0`). |
| **`src`-layout** | Package layout under `src/pred17ator/` preventing accidental working-tree imports. |
| **Layered + Independence Contracts** | Dual `import-linter` contracts enforcing `web → graph → agents → infra → models` AND mutual isolation of all 11 agent modules. |
| **Cycle Bounds (`config/cycle-policy-v1.0.yaml`)** | `editor_critic: 3` (`delta_critic_threshold: 5.0` pts), `researcher: 2`, `human_editor: 5`, `safety: 2`. |
| **Dual Provider** | OpenRouter (`PRED17_OPENROUTER_API_KEY`) and Direct Google Gemini API (`PRED17_GEMINI_API_KEY`), both defaulting to `"max"` Thinking Level. |
| **ADR** | Architecture Decision Record stored inline in `docs/10_architecture_decision_records.md`. |

<!-- End of Document #6 — Project Directory Structure & Coding Standards v2.0 -->

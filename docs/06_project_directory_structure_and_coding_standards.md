<!-- Doc version: 1.3 · Last updated: 2026-05-07 · Status: Implementation-ready (Phase 1) · Owner: Lead Engineer · Source of truth: PRD v1.4 + HLD v1.2 + Pipeline Spec v1.1 + Detailed Feature Spec v1.1 + UI/UX Spec v1.1 -->
<!-- v1.3 changelog: (a) Python version changed from 3.14.4 to 3.13 throughout (§3 pinning table, §3.2 rationale, §4.1 bootstrap, §7/§8 tool configs, §19 CI, Appendices A/B/C); (b) Agent module names aligned with PRD/HLD: strategist→supervisor, visual_director→visual_artist, quality_critic→critic, removed memory_curator, added scout.py and topic_selector.py (§5 tree, §9 naming, §10 example, §12 example); (c) schemas/→models/ cross-references normalized (§2 SP-02, §6 Mermaid, R-DEP-02, R-DEP-06, §13 coverage); (d) supervisor moved from graph/ to agents/ per HLD §4.2. -->
<!-- v1.2 changelog: LangGraph baseline upgraded from 0.6.x (the 2026 release line) to **LangGraph 1.1** (latest stable as of 2026-05-06; 1.0 GA was 2025-10-17 with a no-breaking-changes-until-2.0 commitment). Affected: §3 narrative, dep table (Orchestration row), Appendix B `pyproject.toml` pin (`langgraph>=1.1,<2.0`). Rationale captured in ADR-0029 (Doc #10). -->
# Project Directory Structure & Coding Standards — pred17ator

> **Scope.** Document **#6** of the project inventory. Defines the **canonical repository layout**, **mandatory Python toolchain (Python 3.13)**, **linting/formatting/typing rules**, **pre-commit hooks**, **naming and import conventions**, **logging/secret/config rules**, **testing layout**, **MCP/tool integration**, and **CI gates** for the pred17ator codebase. **Must be read before any production code is written.**
>
> **Fidelity rule.** Every rule traces to a PRD anchor, HLD §, Feature `F-NN`, or Acceptance Test `AT-NNN`. On conflict: **PRD > HLD > Pipeline Spec > Feature Spec > UI/UX Spec > this document**.
>
> **Audience.** All contributing engineers, prompt engineers, QA, DevOps, and any future AI coding agent (Junie, Cursor, Copilot, OpenHands, etc.) generating, refactoring, or reviewing code.
>
> **Enforcement.** Every rule below is **machine-checked** by `ruff`, `black`, `mypy --strict`, `pytest`, `bandit`, `pip-audit`, `pre-commit`, and CI. A change that breaks any gate is **blocked at PR time** (no override without an ADR).

---

### 1. Document Map & Reading Order

| § | Section                                                    | Question Answered |
|---|------------------------------------------------------------|-------------------|
| 2  | Guiding Principles                                         | "What philosophy drives the standards?" |
| 3  | Runtime & Toolchain (Python 3.13 enforcement)              | "Which versions are mandatory?" |
| 4  | Package & Environment Management (`uv` + `pyproject.toml`) | "How are dependencies pinned?" |
| 5  | Canonical Repository Layout                                | "Where does every file live?" |
| 6  | Module Boundaries & Layered Architecture                   | "What can import what?" |
| 7  | Formatting (`black`) & Linting (`ruff`) Rules              | "How is code shaped?" |
| 8  | Static Typing (`mypy --strict`) & Type Conventions         | "How are types written?" |
| 9  | Naming Conventions                                         | "How are things named?" |
| 10 | Import Rules & Dependency Direction                        | "How are modules wired?" |
| 11 | Docstrings, Comments & File Headers                        | "How is intent documented?" |
| 12 | Logging, Tracing & Observability Hooks                     | "How do we log?" |
| 13 | Testing Standards & Layout                                 | "How are tests organised?" |
| 14 | Git, Branching, Commits & PR Standards                     | "How do we collaborate?" |
| 15 | Pre-commit Hook Stack                                      | "What runs before every commit?" |
| 16 | Secrets, Config & Environment Variables                    | "How are secrets handled?" |
| 17 | MCP / Tool & External Integration Standards                | "How are tools wired?" |
| 18 | Configuration Files (`config/`, `prompts/`) Conventions    | "How are YAMLs structured?" |
| 19 | Continuous Integration Gates                               | "What blocks a merge?" |
| 20 | Phase 1 / 2 / 3 Standards Evolution                        | "What tightens over time?" |
| 21 | Open Questions                                             | "What is deferred?" |
| 22 | Traceability Matrix (Rule ↔ PRD/HLD/Feature)               | "Why does each rule exist?" |
| A  | Appendix A — Authoritative Tool Versions                   | — |
| B  | Appendix B — Reference `pyproject.toml` skeleton           | — |
| C  | Appendix C — Reference `.pre-commit-config.yaml`           | — |
| D  | Appendix D — Glossary                                      | — |

---

### 2. Guiding Principles

| # | Principle | Operational consequence |
|---|-----------|--------------------------|
| SP-01 | **Reproducibility over convenience** | Every environment is bit-for-bit reproducible from `uv.lock` + `.python-version` (3.13.13). |
| SP-02 | **One source of truth per concern** | Prompts in `prompts/`, thresholds in `config/`, models in `src/pred17ator/models/`, no duplication. |
| SP-03 | **Strict by default, permissive only with rationale** | `mypy --strict`, `ruff` ALL rule families enabled; opt-outs require an in-line `# noqa: <code>  # reason: …` justification. |
| SP-04 | **Boring tools, sharp edges** | `black`, `ruff`, `mypy`, `pytest`, `pre-commit` only — no bespoke linters. |
| SP-05 | **Determinism for AI-generated code** | All standards are machine-checkable so AI agents (Junie/Cursor) self-correct without human nudging. |
| SP-06 | **Layered architecture, dependency-inverted** | Agents depend on models + tools (interfaces), never on each other or on the graph runtime directly. |
| SP-07 | **Configuration is code-reviewed, prompts are versioned** | YAML under `config/` and `prompts/` is treated identically to `.py` (lint, test, semver). |
| SP-08 | **Security & cost are first-class** | `bandit`, `pip-audit`, secret-scanner, and the per-run `$20` cost cap (PRD §NFRs) are enforced at code-review time. |

---

### 3. Runtime & Toolchain — Python 3.13 Mandatory

> **Lead-Engineer Mandate (non-negotiable):** the project targets **CPython 3.13** exclusively. No 3.13, no 3.15-pre, no PyPy, no alternative interpreters. Free-threaded (no-GIL) builds are **not** supported in Phase 1 (LangGraph 2026 stable wheels still target the GIL build).

#### 3.1 Pinning mechanisms (defence-in-depth)

| Layer | File | Pin                                                               |
|-------|------|-------------------------------------------------------------------|
| Interpreter selector | `.python-version` | `3.13.13`                                                            |
| Project metadata | `pyproject.toml` → `[project] requires-python` | `>=3.13`                                                          |
| Environment manager | `uv` (≥ 0.11.10, ADR-0030) reading `uv.lock` | resolves only against 3.13                                        |
| CI runner | `.github/workflows/pr.yml` matrix | `python-version: ["3.13.13"]` (single entry, no matrix in Phase 1)   |
| Container | `Dockerfile` base image | `python:3.13.13-slim-bookworm` (digest-pinned)                       |
| Editor | `.idea/misc.xml` (PyCharm 2026.1) | SDK = `Python 3.13 (uv)`                                          |

#### 3.2 Why 3.13 specifically
- **PEP 701** (syntactic formalization of f-strings) — removes many f-string limitations; used in prompt template rendering.
- **PEP 702** (deprecation of `typing` re-exports) — aligns with Pydantic v2's use of `type` statements and modern typing.
- **`perf` tracer** (3.12+ improved in 3.13) — low-overhead profiling for agent node latency budgets.
- **Improved error messages** — better tracebacks for LangGraph node dispatch debugging.
- **Compatibility** — all project dependencies (LangGraph 1.1, Pydantic 2.10+, ChromaDB, LiteLLM, Langfuse) have verified Python 3.13 support with published wheels.

#### 3.3 Toolchain authoritative versions
See **Appendix A** for the exact pinned matrix. Summary:
- `uv` ≥ 0.11.10 (package & environment manager — replaces `pip`/`poetry`/`pip-tools`; ADR-0030)
- `ruff` ≥ 0.7.0 (linter + import sorter + auto-fix)
- `black` ≥ 25.1.0 (formatter, profile = default, 100-col)
- `mypy` ≥ 1.13.0 (type checker, `--strict`)
- `pytest` ≥ 8.3.0 + `pytest-asyncio` + `pytest-xdist` + `pytest-cov` + `syrupy`
- `pre-commit` ≥ 4.0.0
- `bandit` ≥ 1.8.0, `pip-audit` ≥ 2.7.0, `detect-secrets` ≥ 1.5.0
- `LangGraph` 1.1.x (the 2026 stable line; v1.0 GA 2025-10-17, latest stable 1.1.10 on 2026-04-27) + `LangGraph Studio` (PRD §Tech Stack; ADR-0001 amended by ADR-0029)

---

### 4. Package & Environment Management

#### 4.1 `uv` is the only supported workflow

```bash
# bootstrap a fresh checkout (one-liner, idempotent)
uv python install 3.13
uv sync --all-extras --frozen     # resolves from uv.lock; never mutates lock
uv run pre-commit install --hook-type pre-commit --hook-type commit-msg
uv run pytest -q                  # smoke-test the dev environment
```

Forbidden: `pip install` directly, `poetry`, `pipenv`, `conda`, ad-hoc `requirements.txt` editing. The lock file (`uv.lock`) is the single source of truth and **must be committed**.

#### 4.2 Dependency groups (declared in `pyproject.toml`)

| Group | Purpose | Examples |
|-------|---------|----------|
| `[project] dependencies` | Runtime — required to start any agent | `langgraph`, `pydantic>=2.10`, `chromadb`, `streamlit`, `httpx`, `tenacity`, `structlog`, `python-dotenv`, `pyyaml`, `jinja2` |
| `[project.optional-dependencies] dev` | Lint/format/type/test | `ruff`, `black`, `mypy`, `pytest*`, `pre-commit`, `bandit`, `pip-audit`, `detect-secrets`, `types-PyYAML` |
| `[project.optional-dependencies] eval` | Quality Critic + golden-set replay | `scikit-learn`, `scipy`, `pandas` |
| `[project.optional-dependencies] obs` | Tracing/metrics | `langfuse`, `opentelemetry-sdk`, `prometheus-client` |
| `[project.optional-dependencies] publish` | Multi-platform publishers | `tweepy`, `wechatpy`, `python-telegram-bot` |
| `[project.optional-dependencies] docs` | MkDocs material build | `mkdocs-material`, `mkdocs-mermaid2-plugin` |

#### 4.3 Adding a dependency (the only allowed flow)

```bash
uv add <pkg>                      # runtime
uv add --group dev <pkg>          # dev-only
uv add --group eval <pkg>         # eval-only
uv lock --upgrade-package <pkg>   # controlled upgrade
git add pyproject.toml uv.lock && git commit -m "deps: add <pkg> for <reason>"
```

Any PR adding a runtime dependency **must** include: (a) license check note, (b) `pip-audit` clean output, (c) ADR if it changes architecture (e.g., a new vector DB).

---

### 5. Canonical Repository Layout

> **Rule R-LAYOUT-01.** The layout below is **authoritative**. New top-level directories require an ADR. Existing top-levels may not be renamed without a deprecation period of one minor release.

```
pred17ator/
├── .github/
│   ├── workflows/
│   │   ├── pr.yml                     # lint + type + unit + meta (Phase 0)
│   │   ├── nightly-eval.yml          # golden-set replay (PRD §Evaluation)
│   │   └── release.yml               # tag → docker image → changelog
│   ├── ISSUE_TEMPLATE/
│   ├── PULL_REQUEST_TEMPLATE.md
│   └── CODEOWNERS
├── .idea/                            # PyCharm 2026.1 run configs (.run/*.xml only — no user-local files)
├── .junie/                           # Junie guidelines (read-only for agents unless explicitly editing)
├── .vscode/                          # FORBIDDEN — see SP-04 (PyCharm-only project)
├── docs/                             # All Markdown specs (#1 … #N from document_inventory.md)
│   ├── product_requirements_document.md
│   ├── 02_system_architecture_hld.md
│   ├── 03_data_pipeline_and_flow_specification.md
│   ├── 04_detailed_feature_specifications.md
│   ├── 05_ui_ux_design_specifications_and_mockup_deck.md
│   ├── 06_project_directory_structure_and_coding_standards.md   # this file
│   ├── adr/                          # 0001-use-langgraph.md, 0002-chroma-as-mvp.md, …
│   ├── images/                       # PRD/UX assets (qonXv.jpg, …)
│   └── document_inventory.md
├── src/
│   └── pred17ator/                   # the *only* importable package (src-layout)
│       ├── __init__.py               # exposes __version__, package metadata only
│       ├── app.py                    # Streamlit entry-point (UI shell)
│       ├── cli.py                    # Typer CLI (admin + replay + cost report)
│       ├── settings.py               # Pydantic-Settings; reads .env + config/*.yaml
│       ├── models/                  # Pydantic v2 models — single source of truth
│       │   ├── __init__.py
│       │   ├── graph_state.py        # GraphState (PRD verbatim) + reducers
│       │   ├── writer.py             # WriterOutput
│       │   ├── critic.py             # CriticOutput
│       │   ├── safety.py             # SafetyOutput
│       │   ├── routing.py            # RoutingDecision
│       │   ├── memory.py             # ChromaRecord, CollectionVersion (internal metadata)
│       │   └── enums.py              # Phase, ContentType, Platform, RouteAction
│       ├── graph/                    # LangGraph topology (HLD §5)
│       │   ├── __init__.py
│       │   ├── builder.py            # build_graph() factory — pure, no I/O
│       │   ├── reducers.py           # add_messages, append_critic_history, …
│       │   ├── checkpointer.py       # SqliteSaver (MVP) / PostgresSaver (prod)
│       │   └── interrupts.py         # human-checkpoint helpers
│       ├── agents/                   # one module per agent (HLD §4)
│       │   ├── __init__.py
│       │   ├── base.py               # AgentProtocol, BaseAgent ABC
│       │   ├── supervisor.py
│       │   ├── scout.py
│       │   ├── topic_selector.py
│       │   ├── researcher.py
│       │   ├── writer.py
│       │   ├── visual_artist.py
│       │   ├── editor.py
│       │   ├── critic.py
│       │   ├── safety.py
│       │   ├── publisher.py
│       │   └── analyst.py
│       ├── tools/                    # external side-effects + MCP shims (HLD §9)
│       │   ├── __init__.py
│       │   ├── base.py               # ToolProtocol, idempotency-key contract
│       │   ├── search/               # web_search (Tavily, Brave) + scrapers
│       │   ├── images/               # image_gen (Flux, Imagen-4), CLIP scorer
│       │   ├── publishing/           # twitter, linkedin, wechat, telegram
│       │   ├── memory/               # chroma_query, chroma_upsert
│       │   └── analytics/            # platform metrics ingestors
│       ├── llm/                      # LLM gateway (HLD §10)
│       │   ├── __init__.py
│       │   ├── gateway.py            # router + fallback chain (Grok-4 → Claude Opus → Zhipu GLM → MiniMax → DeepSeek)
│       │   ├── providers/            # one file per provider; uniform AsyncClient
│       │   ├── budget.py             # per-run $20 cap, 80% warn (PRD §NFRs)
│       │   └── prompts.py            # prompt loader (jinja2 + YAML front-matter)
│       ├── memory/                   # Chroma wrapper + retention policies
│       │   ├── __init__.py
│       │   ├── chroma_store.py
│       │   ├── chunking.py           # RecursiveCharacterTextSplitter wrapper (512 tokens)
│       │   ├── retention.py          # 90-day rolling window, weekly export
│       │   └── backup.py             # cron-invokable snapshot/restore
│       ├── safety/                   # PII redaction, injection guard, WeChat policy
│       │   ├── __init__.py
│       │   ├── pii.py
│       │   ├── injection_guard.py
│       │   └── wechat_policy.py
│       ├── observability/            # structlog config, Langfuse exporter, OTel
│       │   ├── __init__.py
│       │   ├── logging_config.py
│       │   ├── tracing.py
│       │   └── metrics.py
│       ├── ui/                       # Streamlit components (UX Spec §18)
│       │   ├── __init__.py
│       │   ├── theme.py              # cyber-noir tokens
│       │   ├── components/           # atoms / molecules / organisms
│       │   ├── pages/                # 1_Console.py, 2_Dashboard.py, 3_Memory.py, …
│       │   └── state_binding.py      # GraphState → UI selectors
│       └── utils/                    # tiny, dependency-free helpers (≤ 200 LoC each)
│           ├── __init__.py
│           ├── ids.py                # idempotency-key builder
│           ├── retry.py              # tenacity wrappers + circuit breaker
│           └── time.py               # tz-aware now(), monotonic budgets
├── prompts/                          # YAML prompts (Git-tracked, per Doc #8 §3)
│   ├── v1.0/<agent>/<purpose>.yaml   # one file per prompt (e.g. writer/draft_medium.yaml)
│   ├── v1.0/_macros/                 # Jinja2 macros (injection_guard.j2, etc.)
│   ├── v1.0/_examples/              # few-shot example YAML files
│   └── CHANGELOG-prompts.md         # prompt changelog (BR-19 analogue)
├── config/                           # Runtime configuration (YAML; loaded by settings.py)
│   ├── default.yaml                  # cycle bounds 3/2/5/2, thresholds, fallback chain
│   ├── dev.yaml
│   ├── prod.yaml
│   ├── routing_rules.yaml            # Supervisor deterministic rules
│   └── safety_thresholds.yaml        # CLIP ≥ 0.85, Spearman ρ ≥ 0.7, P/R ≥ 0.95
├── tests/
│   ├── unit/                         # mirrors src/pred17ator/* one-to-one
│   ├── integration/                  # graph + tool + memory wiring
│   ├── e2e/                          # full happy path on golden seed
│   ├── eval/                         # Critic calibration, CLIP, regression
│   ├── golden/                       # frozen inputs/outputs (jsonl + snapshots)
│   ├── conftest.py
│   └── fixtures/
├── scripts/                          # ops one-shots (executable, `#!/usr/bin/env -S uv run python`)
│   ├── replay_run.py
│   ├── export_memory.py
│   ├── cost_report.py
│   └── seed_golden.py
├── backups/                          # gitignored — chroma snapshots, json exports
├── .env.example                      # committed; real .env is gitignored
├── .gitignore
├── .gitattributes
├── .editorconfig
├── .python-version                   # 3.13.13
├── .pre-commit-config.yaml
├── pyproject.toml                    # tool config + deps + entry-points
├── uv.lock                           # committed
├── Dockerfile
├── docker-compose.yaml
├── Makefile                          # thin wrapper around `uv run …` for muscle-memory
├── LICENSE
├── README.md
├── CHANGELOG.md                      # Keep-a-Changelog format
└── CONTRIBUTING.md
```

#### 5.1 Folder rules at a glance

| Rule | Statement |
|------|-----------|
| R-LAYOUT-02 | **`src/`-layout is mandatory** — prevents accidental imports of the working tree and forces installed-package testing. |
| R-LAYOUT-03 | **Single importable package** name `pred17ator` (lower-snake, no underscores, no dashes). All code lives under `src/pred17ator/`. |
| R-LAYOUT-04 | `tests/` mirrors `src/pred17ator/` 1:1 — `src/pred17ator/agents/writer.py` ↔ `tests/unit/agents/test_writer.py`. |
| R-LAYOUT-05 | Generated artefacts (`.coverage`, `dist/`, `__pycache__/`, `backups/`, `.langgraph/`, `*.sqlite`) are gitignored; never committed. |
| R-LAYOUT-06 | Binary assets > 1 MB live in `docs/images/` only; tracked via Git LFS once any single file exceeds 5 MB (Phase 2 trigger). |
| R-LAYOUT-07 | No top-level Python module outside `src/pred17ator/`. `scripts/` are CLIs, not importables. |

---

### 6. Module Boundaries & Layered Architecture

The package follows a **strict downward-only dependency rule** (Hexagonal / Clean Architecture flavour) — see HLD §4.

```mermaid
flowchart TD
  classDef layer fill:#0b1220,stroke:#22d3ee,color:#e2e8f0;
  UI[ui/]:::layer
  GRAPH[graph/]:::layer
  AGENTS[agents/]:::layer
  TOOLS[tools/]:::layer
  LLM[llm/]:::layer
  MEM[memory/]:::layer
  SAFE[safety/]:::layer
  OBS[observability/]:::layer
  MDL[models/]:::layer
  UTIL[utils/]:::layer

  UI --> GRAPH
  UI --> MDL
  GRAPH --> AGENTS
  GRAPH --> MDL
  AGENTS --> TOOLS
  AGENTS --> LLM
  AGENTS --> MEM
  AGENTS --> SAFE
  AGENTS --> MDL
  TOOLS --> MDL
  TOOLS --> UTIL
  LLM --> MDL
  LLM --> UTIL
  MEM --> MDL
  SAFE --> MDL
  OBS -.cross-cutting.-> AGENTS
  OBS -.cross-cutting.-> GRAPH
  OBS -.cross-cutting.-> TOOLS
  UTIL --> MDL
```

| Rule | Statement |
|------|-----------|
| R-DEP-01 | `agents/*` **must not** import from `agents/*` (no peer-to-peer agent calls — Supervisor only). Enforced via `ruff` `TID252` + custom `import-linter` contract. |
| R-DEP-02 | `models/` and `utils/` are **leaf** modules — they import nothing from this package except each other (and even that is one-way: `utils → models`, not reverse). |
| R-DEP-03 | `ui/` **never** imports `tools/`, `llm/`, or `memory/` directly. It reads `GraphState` via selectors in `ui/state_binding.py`. |
| R-DEP-04 | `observability/` is the only cross-cutting layer; it may be imported anywhere but must not import from any other project layer (use stdlib + `structlog` + OTel only). |
| R-DEP-05 | Circular imports are a **hard error**; `import-linter` runs in pre-commit. |
| R-DEP-06 | The **single-writer invariant** for `routing_decision` and `iteration_count` (PRD §GraphState, HLD §7) is enforced at the type level: only `agents/supervisor.py` exports `decide_route()`; `mypy` denies imports of supervisor internals from other agents. |

---

### 7. Formatting (`black`) & Linting (`ruff`) Rules

#### 7.1 Formatting (`black`)
- **Line length**: 100 columns (compromise between readability and Mermaid/YAML alignment).
- **Target version**: `py313`.
- **Magic trailing comma** is respected (use it to force vertical layout for long arg lists).
- **String normalisation**: double quotes; `black` rewrites singles unless they would require escaping.
- Forbidden: hand-formatting, `# fmt: off` blocks longer than 5 lines (require ADR), partial-file formatting.

#### 7.2 Linting (`ruff`) — enabled rule families
The configuration enables **all stable rule families** with explicit, documented opt-outs.

```toml
[tool.ruff]
target-version = "py313"
line-length    = 100
src            = ["src", "tests", "scripts"]
extend-exclude = ["docs/images", "backups", ".langgraph"]

[tool.ruff.lint]
select = [
  "E", "W",       # pycodestyle
  "F",            # pyflakes
  "I",            # isort
  "N",            # pep8-naming
  "D",            # pydocstyle (Google convention)
  "UP",           # pyupgrade (forces 3.13 idioms)
  "ANN",          # flake8-annotations
  "ASYNC",        # flake8-async (no blocking calls in async fns)
  "S",            # bandit-lite (security)
  "B",            # bugbear
  "A",            # builtins shadowing
  "COM",          # commas
  "C4",           # comprehensions
  "DTZ",          # tz-aware datetime only
  "T20",          # no print() in src/
  "RET",          # returns
  "SIM",          # simplify
  "TID",          # tidy-imports (banned imports)
  "TCH",          # type-checking (move to TYPE_CHECKING)
  "ARG",          # unused arguments
  "PTH",          # use pathlib
  "ERA",          # eradicate commented-out code
  "PL",           # pylint subset
  "TRY",          # try/except hygiene
  "FLY",          # f-string conversions
  "PERF",         # perf antipatterns
  "FURB",         # refurb
  "RUF",          # ruff-specific
]
ignore = [
  "D203", "D213",        # conflict with D211/D212 (Google docstring style)
  "COM812", "ISC001",    # conflict with `black`
  "PLR0913",             # arg-count: agents legitimately need many fields
]

[tool.ruff.lint.per-file-ignores]
"tests/**"    = ["S101", "D", "ANN", "PLR2004"]   # asserts and magic numbers OK in tests
"scripts/**"  = ["T201", "D"]                      # scripts may print
"src/pred17ator/ui/**" = ["T201"]                  # Streamlit st.write is not print

[tool.ruff.lint.isort]
known-first-party = ["pred17ator"]
combine-as-imports = true
force-sort-within-sections = true

[tool.ruff.lint.flake8-tidy-imports.banned-api]
"pickle".msg              = "Pickle is unsafe — use orjson or msgpack."
"requests".msg            = "Use httpx (async-first) instead."
"datetime.datetime.utcnow".msg = "Use datetime.datetime.now(tz=UTC) (DTZ rule)."
"os.environ".msg          = "Read via pred17ator.settings; never hit os.environ directly."

[tool.ruff.lint.pydocstyle]
convention = "google"
```

| Rule | Statement |
|------|-----------|
| R-LINT-01 | `ruff check --fix` runs in pre-commit; CI runs `ruff check --no-fix --output-format=github`. |
| R-LINT-02 | Every `# noqa: <code>` requires `# reason: <one-line justification>` on the same line. |
| R-LINT-03 | `print()` is forbidden in `src/`; use `structlog`. |
| R-LINT-04 | All `datetime` operations must be timezone-aware (`DTZ` family). |
| R-LINT-05 | All filesystem paths use `pathlib.Path` (`PTH` family). |

---

### 8. Static Typing (`mypy --strict`) & Type Conventions

```toml
[tool.mypy]
python_version           = "3.13"
strict                   = true
warn_unreachable         = true
warn_redundant_casts     = true
warn_unused_ignores      = true
disallow_any_generics    = true
disallow_untyped_defs    = true
disallow_incomplete_defs = true
no_implicit_reexport     = true
plugins                  = ["pydantic.mypy"]
mypy_path                = ["src"]
files                    = ["src", "tests", "scripts"]

[[tool.mypy.overrides]]
module = ["chromadb.*", "wechatpy.*", "tweepy.*"]
ignore_missing_imports = true
```

| Rule | Statement |
|------|-----------|
| R-TYPE-01 | **Every public function/method has full annotations** (PEP 695 generics where applicable: `def foo[T: BaseModel](x: T) -> T:`). |
| R-TYPE-02 | `Any` is **forbidden** in production code except inside narrow `# type: ignore[no-any-return]  # reason: …` islands. Allowed in `tests/` for fixtures only. |
| R-TYPE-03 | Use `typing.Protocol` for tool/agent contracts; ABCs only when shared state is needed. |
| R-TYPE-04 | All Pydantic models live in `models/`, inherit from `pred17ator.models.base.StrictModel` (which sets `model_config = ConfigDict(frozen=True, extra="forbid", populate_by_name=True)`). |
| R-TYPE-05 | `datetime` fields are `Annotated[datetime, AwareDatetime]`; never naive. |
| R-TYPE-06 | Heavy/optional imports (LangGraph runtime, tweepy, etc.) live behind `if TYPE_CHECKING:` blocks (`TCH` family). |
| R-TYPE-07 | Use `typing.assert_never` in exhaustive `match` statements over enums. |
| R-TYPE-08 | Public APIs return **immutable** containers (`tuple`, `frozenset`, `Mapping`) unless mutation is required by interface. |

---

### 9. Naming Conventions

| Element | Style | Example | Anti-pattern |
|---------|-------|---------|--------------|
| Package / module | `lower_snake` | `critic.py` | `qualityCritic.py`, `quality-critic.py` |
| Class | `PascalCase` | `WriterOutput`, `BaseAgent` | `writerOutput` |
| Pydantic model | `PascalCase`, suffix `Output` for agent outputs, `Record` for stored entities | `CriticOutput`, `FeedbackRecord` | `CriticResult`, `FeedbackData` |
| Enum | `PascalCase`; members `UPPER_SNAKE` | `class RouteAction(StrEnum): CONTINUE = "continue"` | `class routeAction` |
| Function / method | `lower_snake`; verbs | `decide_route()`, `score_image()` | `routeDecision()` |
| Coroutine | same as function — **no `_async` suffix** (caller infers from `await`) | `async def fetch_metrics()` | `fetch_metrics_async()` |
| Constant | `UPPER_SNAKE` at module top | `MAX_CRITIC_REVISIONS: Final[int] = 3` | `maxCriticRevisions` |
| Type alias | `PascalCase`, declared via `type` statement (PEP 695) | `type ThreadId = str` | `THREAD_ID = str` |
| Private | single leading underscore | `_internal_helper` | `__internal_helper` (name-mangling reserved) |
| Test function | `test_<unit>__<scenario>__<expectation>` | `test_supervisor__cycle_exceeded__escalates_to_human` | `test1`, `testWriter` |
| Fixture | `lower_snake`, noun | `golden_thread_state` | `getGoldenThread` |
| File-level singletons | `lower_snake` instance, `PascalCase` class | `settings = Settings()` | `Settings = Settings()` |
| Agent module file | matches agent name in PRD §High-Level Architecture exactly | `visual_artist.py` | `visualdirector.py` |
| Tool module file | `<verb>_<noun>.py` | `web_search.py`, `chroma_upsert.py` | `WebSearch.py` |
| Prompt YAML | `<agent>/<purpose>.yaml` under `prompts/v1.0/` | `prompts/v1.0/writer/draft_medium.yaml` | `prompts/writer_latest.yaml` |
| Config YAML keys | `lower_snake` | `cycle_bounds.editor_critic: 3` | `CycleBounds.EditorCritic` |
| Mermaid node ids | matches `RouteAction` / agent name (PascalCase) | `Supervisor`, `Critic` | `qc1`, `node_a` |
| Logger name | dotted package path | `logger = structlog.get_logger("pred17ator.agents.writer")` | `logger = structlog.get_logger("writer")` |

---

### 10. Import Rules & Dependency Direction

| Rule | Statement |
|------|-----------|
| R-IMP-01 | **Absolute imports only** within `pred17ator.*`. Relative imports (`from .x import y`) are forbidden — `ruff TID252`. |
| R-IMP-02 | Import order (enforced by `ruff I`): (1) stdlib, (2) third-party, (3) `pred17ator.*`, (4) tests/local. Single blank line between groups. |
| R-IMP-03 | One import per line; `from x import (a, b, c)` only when > 3 names; `combine-as-imports`. |
| R-IMP-04 | **No star imports** (`from x import *`) anywhere — `F403/F405`. |
| R-IMP-05 | **No top-level side-effects** in any `__init__.py` other than re-exports and `__version__`. |
| R-IMP-06 | Heavy imports (chromadb, langfuse, tweepy) live inside the function that uses them or under `TYPE_CHECKING` to keep CLI cold-start < 1 s. |
| R-IMP-07 | The `pred17ator.settings.settings` singleton is the **only** sanctioned reader of `os.environ` (R-LINT banned-api). |
| R-IMP-08 | `import-linter` contract enforces the layer arrows in §6 (CI fails on violation). |

Example reference layout in a typical agent module:

```python
"""Quality Critic agent — rubric-based LLM-as-Judge (HLD §4, F-09)."""

import asyncio
from collections.abc import Sequence
from typing import Final

import structlog

from pred17ator.llm.gateway import LLMGateway
from pred17ator.models.critic import CriticOutput
from pred17ator.models.graph_state import GraphState
from pred17ator.utils.retry import with_retry

_LOG: Final = structlog.get_logger("pred17ator.agents.critic")
_CRITIC_THRESHOLD: Final[float] = 0.70  # Spearman ρ floor (PRD §Evaluation)
```

---

### 11. Docstrings, Comments & File Headers

#### 11.1 Module header (mandatory for every `.py` in `src/`)

```python
"""Short one-line summary of the module's purpose.

Longer description (1-3 paragraphs). Reference the PRD anchor and feature ID
that justify this module's existence.

References:
    - PRD §<anchor>
    - HLD §<n>
    - Feature: F-<NN>
    - ATs: AT-<NNN>, AT-<NNN>
"""
```

#### 11.2 Public API docstrings — Google convention (`pydocstyle D` + `ruff D`)

```python
def decide_route(state: GraphState) -> RoutingDecision:
    """Compute the next routing action from graph state.

    Implements the deterministic Supervisor rules from HLD §7. The function is
    pure: no I/O, no logging side effects, no global state mutation. This is
    required for replay-correctness (Pipeline Spec §7).

    Args:
        state: Current GraphState. Reads only `iteration_count`, `critic_history`,
            and `safety_output`; never writes.

    Returns:
        A `RoutingDecision` whose `next_node` is one of the enum members and
        whose `reason` is human-readable for the Console UI.

    Raises:
        SupervisorInvariantError: if cycle bounds are corrupt (should never
            happen in production; indicates a reducer bug).
    """
```

| Rule | Statement |
|------|-----------|
| R-DOC-01 | Every public function/class/method has a docstring; private (`_`) is optional. |
| R-DOC-02 | Docstrings document **why**, not **what** the code already says. |
| R-DOC-03 | TODOs use the form `# TODO(<github-handle>, <issue#>): <description>` and are linted (`FIX002`). Untracked TODOs fail CI. |
| R-DOC-04 | No commented-out code (`ERA001`); use `git` history. |
| R-DOC-05 | All comments are in **English**. |
| R-DOC-06 | Mermaid diagrams in docstrings are escaped with raw triple-quoted blocks; never broken across lines. |

---

### 12. Logging, Tracing & Observability Hooks

> **Reference:** HLD §14 (Observability), Pipeline Spec §22 (Latency/Cost Budget).

#### 12.1 Logging
- **Library**: `structlog` configured in `observability/logging_config.py`. JSON output in prod, key-value renderer in dev.
- **Logger name**: dotted module path (`structlog.get_logger(__name__)`).
- **Levels**: `DEBUG` (dev only), `INFO` (state transitions), `WARNING` (retries, degradations), `ERROR` (handled failures), `CRITICAL` (budget breach, supervisor invariant violation).
- **Mandatory bound keys** on every log line: `thread_id`, `node`, `iteration_count`, `model_id` (when LLM call), `cost_usd_delta`, `idempotency_key` (for tools).

```python
log = structlog.get_logger(__name__).bind(
    thread_id=state.thread_id,
    node="critic",
    iteration_count=state.iteration_count.get("editor_critic", 0),
)
log.info("critic.scored", score=out.score, threshold=_CRITIC_THRESHOLD)
```

| Rule | Statement |
|------|-----------|
| R-LOG-01 | **Never log PII** — `safety/pii.py` redactors run before any string hits a logger; CI test ensures redaction. |
| R-LOG-02 | **Never log raw secrets** — `detect-secrets` baseline is committed; CI fails on new secret patterns. |
| R-LOG-03 | Exceptions are logged with `log.exception()`; never `print(traceback)`. |
| R-LOG-04 | Long-running steps emit a `*.start` and `*.end` event with `duration_ms` (used by latency budget tests). |

#### 12.2 Tracing
- **Backend**: Langfuse self-hosted (PRD §Tech Stack) + OpenTelemetry exporter for future Phoenix/Jaeger.
- **Span naming**: `pred17ator.<layer>.<operation>` (e.g., `pred17ator.agents.writer.compose`).
- **Sampling**: 100 % in dev, 10 % in prod (PRD §NFRs).
- Every LangGraph node is auto-instrumented by a `@traced_node` decorator in `observability/tracing.py`.

#### 12.3 Metrics (Prometheus)
- Counters: `pred17ator_node_invocations_total{node,outcome}`, `pred17ator_llm_calls_total{provider,model}`, `pred17ator_safety_blocks_total{rule}`.
- Histograms: `pred17ator_node_duration_seconds`, `pred17ator_run_cost_usd`.
- Gauges: `pred17ator_active_threads`, `pred17ator_memory_collection_size`.

---

### 13. Testing Standards & Layout

> **Reference:** Feature Spec §AT-001..AT-110, PRD §Testing & Validation Strategy.

#### 13.1 Test pyramid

| Layer | Folder | Speed budget | Tooling |
|-------|--------|--------------|---------|
| Unit | `tests/unit/` (mirrors `src/pred17ator/`) | < 30 s total | `pytest`, `pytest-asyncio`, `syrupy` (snapshot), no network |
| Integration | `tests/integration/` | < 3 min | LangGraph in-memory checkpointer, fake LLM gateway, real Chroma against tmpdir |
| E2E | `tests/e2e/` | < 10 min | full graph, recorded LLM responses (`vcr`-style under `tests/cassettes/`) |
| Eval | `tests/eval/` | nightly | golden dataset replay; reports CLIP, Spearman ρ, Safety P/R |

#### 13.2 Coverage gates
- **Branch coverage ≥ 85 %** for `src/pred17ator/` overall (CI hard fail).
- **Branch coverage ≥ 95 %** for `models/`, `agents/supervisor.py`, `safety/`, `llm/budget.py` (security/correctness-critical paths).
- Coverage measured with `pytest --cov=pred17ator --cov-branch --cov-fail-under=85`.

```toml
[tool.pytest.ini_options]
minversion           = "8.0"
addopts              = "-ra --strict-markers --strict-config -p no:cacheprovider"
testpaths            = ["tests"]
asyncio_mode         = "auto"
xfail_strict         = true
filterwarnings       = ["error"]
markers = [
  "unit", "integration", "e2e", "eval",
  "slow: marks tests > 5s",
  "live_llm: hits a real LLM provider — opt-in only",
]
```

| Rule | Statement |
|------|-----------|
| R-TEST-01 | Every Feature `F-NN` has at least one corresponding `AT-NNN` test (Feature Spec §22). CI fails if a new feature lands without an AT. |
| R-TEST-02 | Every bug fix lands with a regression test that fails before the fix (TDD red-green). |
| R-TEST-03 | No real LLM/network calls in unit/integration; use `tests/fixtures/fake_llm.py` (records canned responses). `live_llm` marker is opt-in (CI runs it weekly only). |
| R-TEST-04 | Snapshots (`syrupy`) are reviewed in PRs; auto-accepting (`--snapshot-update`) requires explicit reviewer sign-off. |
| R-TEST-05 | Tests are deterministic — set `random.seed(0)` and `numpy.random.seed(0)` in `conftest.py`; freeze time with `freezegun` where relevant. |
| R-TEST-06 | Property-based tests (`hypothesis`) are encouraged for reducers, idempotency-key builders, and PII redactors. |
| R-TEST-07 | Performance-sensitive tests (Supervisor decide_route, GraphState reducers) carry a `pytest-benchmark` budget; regressions > 20 % fail CI. |

---

### 14. Git, Branching, Commits & PR Standards

#### 14.1 Branching model — **trunk-based with short-lived branches**
- `master` is always green and deployable.
- Feature branches: `feat/<F-NN>-<short-slug>` (e.g., `feat/F-09-critic-rubric`).
- Fix branches: `fix/<issue#>-<short-slug>`.
- Chore: `chore/<topic>`. Docs: `docs/<topic>`. Refactor: `refactor/<topic>`.
- Branch lifetime ≤ 5 days. Rebase, don't merge, before opening PR.

#### 14.2 Commit messages — **Conventional Commits 1.0**
```
<type>(<scope>): <subject>          # 50 chars max, imperative mood

<body — wrapped at 72>              # the “why”, not the “what”

Refs: F-09, AT-067
Co-authored-by: Junie <junie@jetbrains.com>   # if AI-assisted
```
Types: `feat`, `fix`, `docs`, `chore`, `refactor`, `test`, `perf`, `build`, `ci`, `style`, `revert`. Scope: agent / module name.

| Rule | Statement |
|------|-----------|
| R-GIT-01 | `commitizen` runs in pre-commit (`commit-msg` hook); non-conforming messages are rejected. |
| R-GIT-02 | Every PR references at least one Feature ID (`F-NN`) or Issue ID. |
| R-GIT-03 | PR template (in `.github/PULL_REQUEST_TEMPLATE.md`) requires: summary, traceability (`F-`, `AT-`), test plan, screenshots for UI changes, cost-impact note, ADR link if architectural. |
| R-GIT-04 | Squash-merge to `master` (linear history); commit subject is the PR title. |
| R-GIT-05 | Tags are SemVer `vMAJOR.MINOR.PATCH`. `CHANGELOG.md` updated automatically by `release.yml` (Keep-a-Changelog format). |
| R-GIT-06 | `CODEOWNERS` requires architect review for `graph/`, `models/`, `safety/`, and any change touching cycle bounds or thresholds. |
| R-GIT-07 | Force-push to `master` is forbidden (branch-protected); force-push to feature branches is allowed. |

---

### 15. Pre-commit Hook Stack

> Run automatically on `git commit`; CI re-runs the same hooks in `--all-files` mode to guarantee parity.

| Hook | Purpose | Stage |
|------|---------|-------|
| `trailing-whitespace`, `end-of-file-fixer`, `check-yaml`, `check-toml`, `check-added-large-files (>1MB)` | Hygiene | `pre-commit` |
| `ruff check --fix` + `ruff format` | Lint + format | `pre-commit` |
| `black` (final pass) | Format guarantor | `pre-commit` |
| `mypy --strict` (changed files only via `mypy-pre-commit`) | Static types | `pre-commit` |
| `bandit -c pyproject.toml -r src/` | Security lint | `pre-commit` |
| `detect-secrets-hook --baseline .secrets.baseline` | Secret scan | `pre-commit` |
| `commitizen check --commit-msg-file` | Conventional commits | `commit-msg` |
| `import-linter --config pyproject.toml` | Layered architecture | `pre-push` |
| `pip-audit --skip-editable` | CVE scan on lock (local packages only; pred17ator not on PyPI) | `pre-push` |
| `pytest -q -m "not slow and not live_llm"` | Quick test gate | `pre-push` |
| `yamllint config/ prompts/` | YAML structure | `pre-commit` |
| `markdownlint docs/` | Docs style | `pre-commit` |

| Rule | Statement |
|------|-----------|
| R-HOOK-01 | The `.pre-commit-config.yaml` is committed and pinned to exact hook revisions. `pre-commit autoupdate` runs in a dedicated weekly PR. |
| R-HOOK-02 | Bypassing hooks (`git commit --no-verify`) is forbidden in CI; if a developer uses it locally, CI re-enforces every gate. |
| R-HOOK-03 | New hooks require an ADR; removed hooks require an ADR + reviewer sign-off. |

---

### 16. Secrets, Config & Environment Variables

> **Reference:** PRD §Security & Prompt-Injection Defense, HLD §17.

#### 16.1 Layering (highest priority wins)
1. Process env vars (set by Docker / Doppler / shell).
2. `.env` (local dev only; **gitignored**).
3. `config/<env>.yaml` (committed, environment-specific).
4. `config/default.yaml` (committed, baseline).
5. Hardcoded fallbacks in `pred17ator.settings` (only for non-secret defaults).

#### 16.2 Pydantic-Settings as the single reader

```python
# src/pred17ator/settings.py
class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_prefix="PRED17_",
        env_nested_delimiter="__",
        extra="forbid",
        secrets_dir="/run/secrets",   # Docker secrets in prod
    )
    openrouter_api_key: SecretStr
    chroma_path: Path = Path("./chroma")
    cycle_bounds: CycleBoundsConfig
    cost_cap_usd: float = 20.0
    cost_warn_pct: float = 0.80
```

| Rule | Statement |
|------|-----------|
| R-SEC-01 | **No secret** (API key, token, password, private URL with auth) appears in source, prompts, configs, logs, or test fixtures. `detect-secrets` enforces. |
| R-SEC-02 | Secrets are typed `pydantic.SecretStr`; `repr()` always redacts. |
| R-SEC-03 | `.env.example` is committed with **placeholder values only**; mirrors every key the app reads. |
| R-SEC-04 | Production secrets come from Docker secrets / Doppler; CI uses GitHub Actions encrypted secrets. |
| R-SEC-05 | Per-run `cost_cap_usd` (default $20, PRD §NFRs) is enforced in `llm/budget.py`; breach raises `BudgetExceededError` and routes to human checkpoint. |
| R-SEC-06 | PII redactor runs **before** any text crosses a layer boundary (logger, tracer, memory). Tested by `tests/unit/safety/test_pii_redactor.py`. |
| R-SEC-07 | Prompt-injection guard (HLD §9) wraps every external content fetch; outputs flagged are never fed verbatim into LLM context. |

---

### 17. MCP / Tool & External Integration Standards

> **Reference:** HLD §9 (Prompt & Tool Subsystems), Pipeline Spec §13 (Tool I/O Contracts).

#### 17.1 The `Tool` contract (every external side-effect)

```python
# src/pred17ator/models/tools.py
class Tool[I: BaseModel, O: BaseModel](Protocol):
    name: ClassVar[str]                # snake_case, globally unique
    version: ClassVar[str]              # semver of the tool
    input_model: ClassVar[type[I]]
    output_model: ClassVar[type[O]]
    idempotency_key_template: ClassVar[str]  # f"{thread_id}:{stage}:{iteration_count[stage]}"
    is_idempotent: bool                      # True if tool mutates external state

    async def __call__(self, payload: I, *, idempotency_key: str) -> ToolEnvelope[O]: ...
```

| Rule | Statement |
|------|-----------|
| R-TOOL-01 | Every tool conforms to `Tool` Protocol; input/output Pydantic models live alongside the tool file. |
| R-TOOL-02 | Every external side-effect call carries an **idempotency key** (Pipeline Spec §22) — replays must not double-publish, double-spend, or double-write Chroma. |
| R-TOOL-03 | Tools use **`httpx.AsyncClient`** (singleton per tool, configured timeouts, HTTP/2). Synchronous `requests` is banned (R-LINT). |
| R-TOOL-04 | Retries use `tenacity` with exponential backoff + jitter; max 3 attempts; **circuit-breaker** opens after 5 consecutive failures within 60 s (HLD §15). |
| R-TOOL-05 | All tool errors raise typed exceptions inheriting `pred17ator.tools.base.ToolError` — never bare `Exception`. |
| R-TOOL-06 | MCP servers (when used in Phase 2) live under `src/pred17ator/tools/mcp/` and are loaded via `mcp.client.stdio`/`sse`; their declared models are mirrored as Pydantic models for type safety. |
| R-TOOL-07 | LLM provider clients in `llm/providers/` share a uniform async interface (`LLMProvider` Protocol); the gateway iterates the **fallback chain** (Grok-4 → Claude Opus → Zhipu GLM → MiniMax → DeepSeek) on `RateLimitError` / `ProviderUnavailableError` (PRD §Tech Stack, HLD §10). |
| R-TOOL-08 | Tool-call traces include `name`, `version`, `idempotency_key`, `latency_ms`, `bytes_in/out`, `cost_usd_delta`. |

#### 17.2 Publishing tools — extra rules
- **Never auto-publish** (PRD §High-Level Architecture). Publishing is gated by `human_checkpoint.approved is True` AND `safety_output.allow is True`.
- Each platform publisher (`twitter.py`, `linkedin.py`, `wechat.py`) returns a `PublishReceipt` with `external_id`, `permalink`, `published_at` (UTC).

---

### 18. Configuration Files (`config/`, `prompts/`) Conventions

#### 18.1 `config/` (runtime thresholds & rules)

```yaml
# config/default.yaml
cycle_bounds:           # PRD §Cycle Bounds; Doc #7 §12.2 (authoritative frozen keys)
  editor_critic: 3
  researcher: 2
  human_editor: 5
  safety: 2

thresholds:
  clip_min: 0.85        # PRD §Evaluation
  critic_spearman_min: 0.70
  safety_precision_min: 0.95
  safety_recall_min: 0.95

cost:
  per_run_cap_usd: 20.0 # PRD §NFRs
  warn_pct: 0.80
  expected_per_run_min_usd: 6.0
  expected_per_run_max_usd: 12.0

human_checkpoint:
  escalation_minutes: [30, 60, 120]   # PRD §High-Level Architecture
  channels: ["telegram", "discord", "slack", "email"]

llm_fallback_chain:     # PRD §Tech Stack
  - grok-4
  - claude-opus
  - zhipu-glm
  - minimax
  - deepseek
```

| Rule | Statement |
|------|-----------|
| R-CFG-01 | Every threshold/limit has a **PRD anchor in the comment**. |
| R-CFG-02 | `config/*.yaml` is validated against a Pydantic schema at startup; unknown keys fail fast (`extra="forbid"`). |
| R-CFG-03 | Changes to `default.yaml` require an ADR if they alter user-visible behaviour or NFR commitments. |
| R-CFG-04 | `yamllint` rules: 2-space indent, max 120 cols, no duplicate keys, document-start `---`. |
| R-CFG-05 | Config versioning follows SemVer in `config/_meta.yaml`; migrations live in `scripts/migrations/`. |

#### 18.2 `prompts/` (versioned prompt library)

| Rule | Statement |
|------|-----------|
| R-PRM-01 | One prompt per file; filename `<purpose>.yaml` under `prompts/v1.0/<agent>/` (Doc #8 §3–§4). |
| R-PRM-02 | Each file carries metadata fields per Doc #8 §4 canonical schema: `id`, `version`, `agent`, `mode`, `output_schema`, `model_route`, `temperature`, `max_output_tokens`, `variables`, `messages`, `allowed_tools`, etc. |
| R-PRM-03 | Prompts use **Jinja2** templating with autoescape on; user-supplied content passes through the variable-sanitisation pipeline (Doc #8 §11: NFKC normalise → strip control → strip HTML → Jinja escape → length cap → injection guard → PII redact). |
| R-PRM-04 | Major version bump (`v1.x → v2.0`) requires an A/B comparison report (`docs/adr/00NN-prompt-vXX.md`) showing non-regression on the golden set. |
| R-PRM-05 | Prompts are loaded by `llm/prompts.py` exclusively via the `PromptLoader` class (Doc #8 §6); no inline f-strings building prompts in agent code. |

---

### 19. Continuous Integration Gates

> CI = `.github/workflows/pr.yml`. Every gate listed below is a hard fail; ordering minimises wasted compute.

| # | Gate | Command | Hard fail trigger |
|---|------|---------|--------------------|
| 1 | Toolchain check | `python --version`; `uv --version` | not 3.13.13 / `uv ≥ 0.11.10` (ADR-0030) |
| 2 | Lockfile integrity | `uv sync --frozen` | lockfile drift |
| 3 | Format | `uv run ruff format --check .` && `uv run black --check .` | any diff |
| 4 | Lint | `uv run ruff check . --output-format=github` | any rule violation |
| 5 | Types | `uv run mypy --strict src tests scripts` | any error |
| 6 | Layer contracts | `uv run lint-imports` | architecture violation |
| 7 | Security | `uv run bandit -r src -c pyproject.toml`; `uv run pip-audit --skip-editable`; `detect-secrets-hook` | any High severity / known CVE / new secret |
| 8 | Unit tests + coverage | `uv run pytest -m "unit" --cov=pred17ator --cov-branch --cov-fail-under=85` | < 85 % branch |
| 9 | Integration tests | `uv run pytest -m "integration"` | any failure |
| 10 | E2E (PR to master only) | `uv run pytest -m "e2e"` | any failure |
| 11 | YAML / Markdown lint | `yamllint config prompts`; `markdownlint docs` | any error |
| 12 | Docs build | `uv run mkdocs build --strict` | broken link / missing reference |
| 13 | Cost budget regression | `uv run scripts/cost_report.py --threshold 12` (PRD §NFRs upper bound) | regression > 20 % |
| 14 | Eval gates (nightly only) | `uv run pytest -m "eval"` | CLIP < 0.85 / ρ < 0.70 / Safety P/R < 0.95 |

| Rule | Statement |
|------|-----------|
| R-CI-01 | CI runs on every PR and every push to `master`. PR cannot merge until all green. |
| R-CI-02 | Concurrency: only one CI run per PR (cancel-in-progress); `master` runs are serial. |
| R-CI-03 | CI artefacts retained 30 days: coverage HTML, mypy report, eval scores, trace samples. |
| R-CI-04 | Renovate / Dependabot opens weekly PRs grouped by ecosystem; CI fully gates them. |
| R-CI-05 | Release workflow (`release.yml`) only triggers on tag push `v*`; produces a digest-pinned Docker image and updates `CHANGELOG.md`. |

---

### 20. Phase 1 / 2 / 3 Standards Evolution

| Concern | Phase 1 (MVP, single-user, local) | Phase 2 (multi-user, VPS) | Phase 3 (productised SaaS) |
|---------|-----------------------------------|---------------------------|-----------------------------|
| Coverage gate | ≥ 85 % branch | ≥ 90 % branch | ≥ 95 % branch + mutation testing (`mutmut`) |
| Type checking | `mypy --strict` | + `pyright` strict double-check | + runtime contract tests on public APIs |
| Security | `bandit` + `pip-audit` + `detect-secrets` | + SBOM (`cyclonedx-bom`), SLSA-3 provenance | + Sigstore-signed releases, fuzzing nightly |
| LLM providers | OpenRouter only | OpenRouter + 1 direct provider | full multi-provider matrix per PRD §Tech Stack |
| Memory | Chroma local + daily tar.gz | Chroma + Postgres metadata | Pinecone migration if QPS > threshold (PRD Open Q) |
| Pre-commit | full stack as in §15 | + `actionlint` for workflows | + custom `prompt-lint` (validates YAML front-matter) |
| Observability | Langfuse self-hosted | + Prometheus + Grafana dashboards | + Phoenix/Jaeger, SLO error budgets |
| ADR cadence | as needed | weekly review of pending ADRs | quarterly architecture review with public ADR archive |
| Release cadence | manual | weekly | continuous deployment with canary + auto-rollback |

---

### 21. Open Questions (deferred — track in `docs/adr/`)

| # | Question                                                                                   | Owner | Trigger to resolve |
|---|--------------------------------------------------------------------------------------------|-------|--------------------|
| OQ-STD-01 | When (if ever) to enable Python 3.13 free-threaded build for parallel agent execution?     | Lead Engineer | LangGraph 2026.x stable on no-GIL wheels. |
| OQ-STD-02 | Adopt `pyright` alongside `mypy` (Phase 2)?                                                | Lead Engineer | Mypy false-positive rate or speed becomes painful. |
| OQ-STD-03 | Move from `black` to `ruff format` only?                                                   | Lead Engineer | `ruff format` reaches feature parity; remove `black` to halve hook time. |
| OQ-STD-04 | When to introduce mutation testing?                                                        | QA Lead | After Phase-1 coverage stabilises ≥ 90 %. |
| OQ-STD-05 | Branch-protection `required-reviewers` count: 1 vs 2?                                      | Lead Engineer | When team size ≥ 3 reviewers. |
| OQ-STD-06 | Standardise on `uv workspaces` to split `pred17ator` into multiple distributable packages? | Architect | Phase-3 productisation. |

---

### 22. Traceability Matrix (Rule ↔ PRD/HLD/Feature)

| Rule ID | Statement (abbrev.) | Source / Justification |
|---------|---------------------|-------------------------|
| R-LAYOUT-01..07 | Authoritative repo layout, src-layout, tests mirror src | HLD §4 (logical architecture), Inventory #6 |
| R-DEP-01..06 | Layered architecture, single-writer invariant | HLD §5/§7, PRD §GraphState |
| R-LINT-01..05 | `ruff` rule families, no `print`, tz-aware time, pathlib | PRD §Security, HLD §14 |
| R-TYPE-01..08 | `mypy --strict`, Pydantic StrictModel, AwareDatetime | PRD §GraphState (verbatim Pydantic), HLD §6 |
| R-IMP-01..08 | Absolute imports, no star, banned APIs, layer linter | HLD §4 (modularity), this doc §6 |
| R-DOC-01..06 | Google docstrings, file headers with PRD refs, no commented code | Inventory #6 (referenceable structure) |
| R-LOG-01..04 | No PII / secrets in logs, structured events, span timings | PRD §Security & §Observability, HLD §14 |
| R-TEST-01..07 | Pyramid, AT linkage, deterministic, snapshot review | Feature Spec §22 (AT-001..AT-110), PRD §Testing |
| R-GIT-01..07 | Conventional Commits, PR template, CODEOWNERS | Inventory #6 |
| R-HOOK-01..03 | Pinned hooks, no-verify forbidden in CI, ADR for changes | this doc §15 |
| R-SEC-01..07 | SecretStr, .env.example, $20 cap, PII redactor, injection guard | PRD §Security, §NFRs, HLD §17 |
| R-TOOL-01..08 | Tool Protocol, idempotency keys, httpx async, fallback chain | HLD §9/§10, Pipeline Spec §13/§22 |
| R-CFG-01..05 | Pydantic-validated YAML, PRD anchors in comments, SemVer config | PRD §Configuration Versioning, HLD §18 |
| R-PRM-01..05 | Versioned prompts, Jinja2 autoescape, A/B on major bump | PRD §Prompts (`/prompts/`), HLD §9 |
| R-CI-01..05 | Hard gates, concurrency, signed releases | this doc §19 |

> **Coverage check.** Every required item in inventory entry #6 ("Exact folder layout, Python version, linting (ruff/black/mypy), pre-commit hooks, naming conventions, import rules") has at least one rule above. **0 orphans.**

---

### Appendix A — Authoritative Tool Versions (lock-time minimums)

| Category | Tool | Min version | Pin location |
|----------|------|-------------|--------------|
| Interpreter | CPython | **3.13.13** | `.python-version`, `pyproject.toml`, `Dockerfile` |
| Env mgr | `uv` | 0.11.10 | CI `setup-uv@v5` action, `Makefile` (ADR-0030) |
| Lint | `ruff` | 0.7.0 | `pyproject.toml` `[tool.uv] dev-dependencies` |
| Format | `black` | 25.1.0 | `pyproject.toml` |
| Types | `mypy` | 1.13.0 | `pyproject.toml` |
| Test | `pytest` | 8.3.0 | `pyproject.toml` |
| Test (async) | `pytest-asyncio` | 0.24.0 | `pyproject.toml` |
| Test (parallel) | `pytest-xdist` | 3.6.0 | `pyproject.toml` |
| Test (snapshot) | `syrupy` | 4.7.0 | `pyproject.toml` |
| Test (property) | `hypothesis` | 6.115.0 | `pyproject.toml` |
| Hook runner | `pre-commit` | 4.0.0 | `.pre-commit-config.yaml` |
| Sec lint | `bandit` | 1.8.0 | `pyproject.toml` |
| Sec audit | `pip-audit` | 2.7.0 | `pyproject.toml` |
| Secret scan | `detect-secrets` | 1.5.0 | `.pre-commit-config.yaml`, `.secrets.baseline` |
| Layer lint | `import-linter` | 2.0.0 | `pyproject.toml` |
| Commit lint | `commitizen` | 3.29.0 | `.pre-commit-config.yaml` |
| Logging | `structlog` | 24.4.0 | runtime dep |
| HTTP | `httpx` | 0.27.0 | runtime dep |
| Retry | `tenacity` | 9.0.0 | runtime dep |
| Settings | `pydantic` / `pydantic-settings` | 2.10.0 / 2.6.0 | runtime dep |
| Orchestration | `langgraph` / `langgraph-checkpoint-sqlite` | 1.1.x / 3.x | runtime dep |
| Vector DB | `chromadb` | 0.5.x | runtime dep |
| UI | `streamlit` | 1.40+ | runtime dep |
| Tracing | `langfuse` | 2.x | obs dep |
| Docs | `mkdocs-material` | 9.5+ | docs dep |

---

### Appendix B — Reference `pyproject.toml` skeleton

```toml
[project]
name            = "pred17ator"
version         = "0.1.0"
description     = "Stateful multi-agent content system (LangGraph) — pred17ator."
requires-python = ">=3.13"
authors         = [{ name = "pred17ator team" }]
license         = { text = "Proprietary — All rights reserved." }
readme          = "README.md"
dependencies = [
  "langgraph>=1.1,<2.0",
  "langgraph-checkpoint-sqlite>=3.0.1",
  "pydantic>=2.10",
  "pydantic-settings>=2.6",
  "chromadb>=0.5",
  "streamlit>=1.40",
  "httpx[http2]>=0.27",
  "tenacity>=9.0",
  "structlog>=24.4",
  "python-dotenv>=1.0",
  "pyyaml>=6.0",
  "jinja2>=3.1",
  "typer>=0.12",
  "orjson>=3.10",
]

[project.optional-dependencies]
dev = [
  "ruff>=0.7", "black>=25.1", "mypy>=1.13",
  "pytest>=8.3", "pytest-asyncio>=0.24", "pytest-xdist>=3.6",
  "pytest-cov>=5.0", "pytest-benchmark>=4.0",
  "syrupy>=4.7", "hypothesis>=6.115", "freezegun>=1.5",
  "pre-commit>=4.0", "commitizen>=3.29",
  "bandit>=1.8", "pip-audit>=2.7", "detect-secrets>=1.5",
  "import-linter>=2.0", "yamllint>=1.35",
  "types-PyYAML>=6.0",
]
eval     = ["scikit-learn>=1.5", "scipy>=1.14", "pandas>=2.2"]
obs      = ["langfuse>=2.0", "opentelemetry-sdk>=1.27", "prometheus-client>=0.21"]
publish  = ["tweepy>=4.14", "wechatpy>=1.8", "python-telegram-bot>=21.0"]
docs     = ["mkdocs-material>=9.5", "mkdocs-mermaid2-plugin>=1.2"]

[project.scripts]
pred17ator        = "pred17ator.cli:app"
pred17ator-replay = "pred17ator.scripts.replay_run:main"

[build-system]
requires      = ["hatchling>=1.25"]
build-backend = "hatchling.build"

[tool.hatch.build.targets.wheel]
packages = ["src/pred17ator"]

# … [tool.ruff], [tool.mypy], [tool.pytest.ini_options], [tool.coverage.run]
# (see §7, §8, §13)

[tool.importlinter]
root_package = "pred17ator"

[[tool.importlinter.contracts]]
name = "Layered architecture (HLD §4)"
type = "layers"
layers = [
  "pred17ator.ui",
  "pred17ator.graph",
  "pred17ator.agents",
  "pred17ator.tools | pred17ator.llm | pred17ator.memory | pred17ator.safety",
  "pred17ator.models | pred17ator.utils",
]

[[tool.importlinter.contracts]]
name = "Agents do not import each other"
type = "forbidden"
source_modules    = ["pred17ator.agents"]
forbidden_modules = ["pred17ator.agents"]
ignore_imports    = ["pred17ator.agents.base -> *"]
```

---

### Appendix C — Reference `.pre-commit-config.yaml` (skeleton)

```yaml
default_language_version:
  python: python3.13
repos:
  - repo: https://github.com/pre-commit/pre-commit-hooks
    rev: v5.0.0
    hooks:
      - id: trailing-whitespace
      - id: end-of-file-fixer
      - id: check-yaml
        args: ["--unsafe"]
      - id: check-toml
      - id: check-added-large-files
        args: ["--maxkb=1024"]
      - id: check-merge-conflict
      - id: mixed-line-ending

  - repo: https://github.com/astral-sh/ruff-pre-commit
    rev: v0.11.8
    hooks:
      - id: ruff
        args: ["--fix", "--exit-non-zero-on-fix"]
      - id: ruff-format

  - repo: https://github.com/psf/black-pre-commit-mirror
    rev: 25.1.0
    hooks:
      - id: black
        args: ["--target-version", "py313"]

  - repo: https://github.com/pre-commit/mirrors-mypy
    rev: v1.15.0
    hooks:
      - id: mypy
        additional_dependencies:
          - "pydantic>=2.10"
          - "types-PyYAML"
          - "pytest>=8.3"
        args: ["--strict", "--config-file=pyproject.toml"]

  - repo: https://github.com/PyCQA/bandit
    rev: 1.9.4
    hooks:
      - id: bandit
        args: ["-c", "pyproject.toml", "-r", "src"]
        additional_dependencies: ["bandit[toml]"]

  - repo: https://github.com/Yelp/detect-secrets
    rev: v1.5.0
    hooks:
      - id: detect-secrets
        args: ["--baseline", ".secrets.baseline"]
        exclude: package-lock\.json

  - repo: https://github.com/commitizen-tools/commitizen
    rev: v4.9.1
    hooks: [{ id: commitizen, stages: [commit-msg] }]

  - repo: https://github.com/adrienverge/yamllint
    rev: v1.37.0
    hooks: [{ id: yamllint, files: '^(config|prompts)/.*\.ya?ml$' }]

  - repo: https://github.com/igorshubovych/markdownlint-cli
    rev: v0.9.0
    hooks: [{ id: markdownlint, files: '^docs/.*\.md$' }]

  - repo: local
    hooks:
      - id: import-linter
        name: import-linter (layered architecture)
        entry: uv run lint-imports
        language: system
        pass_filenames: false
        stages: [pre-push]
      - id: pip-audit
        name: pip-audit (CVE scan)
        entry: uv run pip-audit --skip-editable
        language: system
        pass_filenames: false
        stages: [pre-push]
      - id: pytest-quick
        name: pytest (unit, no-network)
        entry: uv run pytest -q -m "not slow and not live_llm"
        language: system
        pass_filenames: false
        stages: [pre-push]
```

---

### Appendix D — Glossary (delta only — full terms in PRD §Glossary)

| Term | Meaning in this doc |
|------|---------------------|
| **`uv`** | Astral's Rust-based Python package & environment manager (replaces pip/poetry). |
| **`src`-layout** | Project layout where importable code lives under `src/<package>/`, preventing accidental working-tree imports. |
| **Layered architecture** | Dependency-direction discipline (UI → Graph → Agents → Tools/LLM/Memory/Safety → models/Utils). Enforced by `import-linter`. |
| **Idempotency key** | Deterministic string `f"{thread_id}:{stage}:{iteration_count[stage]}"` (Pipeline Spec §22) that guarantees replay-safe side effects. |
| **Single-writer invariant** | Only the Supervisor mutates `routing_decision` and `iteration_count` (PRD §GraphState). |
| **Cycle Bounds** | 3 / 2 / 5 / 2 — editor↔critic, visual artist, researcher, writer↔safety (PRD §High-Level Architecture). |
| **Fallback chain** | Grok-4 → Claude Opus → Zhipu GLM → MiniMax → DeepSeek (PRD §Tech Stack). |
| **AT-NNN / F-NN / BR-NN** | Acceptance Test / Feature / Business Rule IDs from Feature Spec (`docs/04_*`). |
| **ADR** | Architecture Decision Record under `docs/adr/`. |

<!-- End of doc 06 v1.0 — pred17ator coding standards -->

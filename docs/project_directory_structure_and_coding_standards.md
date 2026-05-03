# Project Directory Structure & Coding Standards

**pred17ator** -- Multi-Agent AI Research & Content System

This document is the authoritative reference for the project layout, naming conventions, coding style, tooling configuration, and Git workflow. Every contributor must follow these standards. When in doubt, refer here first.

---

## 1. Project Directory Structure

```
pred17ator/
├── pyproject.toml                  # Project metadata, dependencies, tool configs
├── README.md                       # Public-facing readme
├── CLAUDE.md                       # AI assistant context file
├── .pre-commit-config.yaml         # Pre-commit hook definitions
├── .github/
│   └── workflows/
│       ├── ci.yml                  # Lint, type-check, unit + contract tests
│       └── integration.yml         # Integration + e2e tests on merge to main
│
├── pred17ator/                     # Main Python package (src layout)
│   ├── __init__.py                 # Package init, explicit re-exports only
│   ├── graph.py                    # LangGraph StateGraph definition & compilation
│   ├── state.py                    # Shared Pydantic state models
│   ├── routing.py                  # Conditional-edge routing logic
│   ├── supervisor.py               # Supervisor orchestrator (top-level agent)
│   │
│   ├── agents/                     # One file per agent node
│   │   ├── __init__.py
│   │   ├── scout.py                # Trend-scouting & source-discovery agent
│   │   ├── topic_selector.py       # Topic ranking & selection agent
│   │   ├── researcher.py           # Deep-research & fact-gathering agent
│   │   ├── writer.py               # Draft-generation agent
│   │   ├── visual_artist.py        # Diagram / figure prompt agent
│   │   ├── editor.py               # Structural editing agent
│   │   ├── critic.py               # Quality-review & scoring agent
│   │   ├── safety.py               # Safety & policy compliance agent
│   │   ├── publisher.py            # Final formatting & output agent
│   │   ├── analyst.py              # Post-publish analytics agent
│   │   └── supervisor.py           # Graph-level orchestration agent
│   │
│   ├── tools/                      # LangGraph / LangChain tool implementations
│   │   ├── __init__.py
│   │   ├── registry.py             # Central tool registry (name → callable)
│   │   ├── web_search.py           # Web search tool
│   │   ├── vector_search.py        # Chroma DB similarity search tool
│   │   ├── content_fetcher.py      # URL content extraction tool
│   │   ├── citation_formatter.py   # Citation normalization tool
│   │   ├── image_generator.py      # Image/diagram generation tool
│   │   └── output_formatter.py     # Final output formatting tool
│   │
│   ├── prompts/                    # Versioned YAML + Jinja2 prompt templates
│   │   ├── CHANGELOG-prompts.md    # Prompt version history
│   │   └── v1.0/
│   │       ├── scout.yaml
│   │       ├── topic_selector.yaml
│   │       ├── researcher.yaml
│   │       ├── writer.yaml
│   │       ├── visual_artist.yaml
│   │       ├── editor.yaml
│   │       ├── critic.yaml
│   │       ├── safety.yaml
│   │       ├── publisher.yaml
│   │       ├── analyst.yaml
│   │       └── _shared/
│   │           ├── system_base.jinja2
│   │           ├── tone_guidelines.jinja2
│   │           └── output_schema.jinja2
│   │
│   ├── config/                     # Versioned configuration files
│   │   ├── agents.yaml             # Per-agent model mapping & parameters
│   │   ├── routing.yaml            # Graph edge routing rules
│   │   ├── safety_rules.yaml       # Safety policy thresholds & blocklists
│   │   ├── models.yaml             # LLM provider / model configuration
│   │   └── settings.yaml           # Global application settings
│   │
│   └── utils/                      # Shared internal utilities
│       ├── __init__.py
│       ├── logging_config.py       # Structured logging setup
│       ├── retry.py                # Retry / backoff helpers
│       ├── token_budget.py         # Token counting & budget allocation
│       └── yaml_loader.py          # YAML + Jinja2 prompt loader
│
├── eval/                           # Evaluation datasets & benchmarks
│   ├── golden_dataset.json         # Curated golden examples for eval
│   ├── style_calibration/          # Style reference samples
│   │   ├── tone_examples.json
│   │   └── style_scores.json
│   └── red_team_set/               # Adversarial test inputs
│       ├── safety_probes.json
│       └── edge_cases.json
│
├── tests/                          # Test suite mirroring source structure
│   ├── conftest.py                 # Shared fixtures (mock LLM, test graph)
│   ├── unit/
│   │   ├── agents/
│   │   │   ├── test_scout.py
│   │   │   ├── test_writer.py
│   │   │   └── ...
│   │   ├── tools/
│   │   │   ├── test_web_search.py
│   │   │   └── ...
│   │   └── utils/
│   │       ├── test_token_budget.py
│   │       └── ...
│   ├── contract/
│   │   ├── test_agent_contracts.py     # Agent I/O schema conformance
│   │   ├── test_tool_contracts.py      # Tool I/O schema conformance
│   │   └── test_prompt_rendering.py    # Prompt template rendering checks
│   ├── integration/
│   │   ├── test_research_pipeline.py   # Scout → Researcher → Writer flow
│   │   ├── test_review_pipeline.py     # Critic → Editor → Safety flow
│   │   └── test_full_graph.py          # End-to-end graph execution
│   └── e2e/
│       ├── test_streamlit_app.py       # Streamlit smoke tests
│       └── test_docker_build.py        # Container build & health checks
│
├── frontend/                       # Streamlit application
│   ├── app.py                      # Main Streamlit entry point
│   ├── pages/
│   │   ├── 01_Run_Agent.py
│   │   ├── 02_View_Results.py
│   │   └── 03_Evaluation.py
│   ├── components/
│   │   ├── sidebar.py
│   │   ├── result_display.py
│   │   └── progress_tracker.py
│   └── frontend_utils.py
│
├── docker/                         # Container configuration
│   ├── Dockerfile                  # Multi-stage production build
│   ├── Dockerfile.dev              # Development image with hot-reload
│   └── docker-compose.yml          # Service orchestration (app, chroma, etc.)
│
├── chroma_data/                    # Chroma vector DB persistent storage
│   └── .gitkeep
│
├── backups/                        # Local backup directory (gitignored)
│   └── .gitkeep
│
├── docs/                           # All project documentation
│   ├── product_requirements_document.md
│   ├── project_directory_structure_and_coding_standards.md   # <-- this file
│   └── images/                    # Diagrams & screenshots
│
└── scripts/                        # Utility & operational scripts
    ├── backup_chroma.py            # Backup Chroma DB to timestamped archive
    ├── migrate_prompts.py          # Migrate prompts between versions
    ├── seed_vector_db.py           # Seed Chroma with initial embeddings
    ├── run_eval.py                 # Run evaluation suite against golden dataset
    └── generate_agent_stubs.py     # Scaffold a new agent file from template
```

### Key Directories at a Glance

| Directory | Purpose | Version Controlled |
|---|---|---|
| `pred17ator/agents/` | Agent node implementations | Yes |
| `pred17ator/tools/` | Tool implementations & registry | Yes |
| `pred17ator/prompts/` | Versioned YAML + Jinja2 prompt templates | Yes |
| `pred17ator/config/` | YAML configuration files | Yes |
| `eval/` | Evaluation datasets & red-team sets | Yes |
| `tests/` | Full test suite (unit / contract / integration / e2e) | Yes |
| `frontend/` | Streamlit UI | Yes |
| `docker/` | Container build files | Yes |
| `chroma_data/` | Chroma DB persistent storage | No (gitignored) |
| `backups/` | Local backups | No (gitignored) |

---

## 2. Python Version & Environment

### Python Version

- **Minimum Python version: 3.11** (required for `ExceptionGroup`, `Self` type, and `TaskGroup`)
- **Recommended: 3.12+** for performance improvements
- All type hints use the modern lowercase syntax (`list[str]` not `List[str]`, `str | None` not `Optional[str]`).

### Dependency Management

Use **uv** (preferred) or **poetry**. The `pyproject.toml` is the single source of truth for all dependency declarations.

```toml
# pyproject.toml -- excerpts

[project]
name = "pred17ator"
version = "0.1.0"
description = "Multi-agent AI research and content generation system"
requires-python = ">=3.11"
license = {text = "MIT"}
readme = "README.md"

dependencies = [
    "langgraph>=0.2.0",
    "langgraph-sdk>=0.1.0",
    "langchain-core>=0.3.0",
    "langchain-openai>=0.2.0",
    "litellm>=1.40.0",
    "chromadb>=0.5.0",
    "sentence-transformers>=3.0.0",
    "pydantic>=2.7.0",
    "pyyaml>=6.0",
    "jinja2>=3.1.0",
    "streamlit>=1.38.0",
    "httpx>=0.27.0",
    "tenacity>=8.3.0",
    "structlog>=24.0.0",
]

[project.optional-dependencies]
dev = [
    "pytest>=8.0",
    "pytest-asyncio>=0.23",
    "pytest-cov>=5.0",
    "ruff>=0.5.0",
    "mypy>=1.10",
    "pre-commit>=3.7",
    "langgraph-sdk[cli]>=0.1.0",
]

[build-system]
requires = ["hatchling"]
build-backend = "hatchling.build"

[tool.hatch.build.targets.wheel]
packages = ["pred17ator"]
```

### Virtual Environment Setup

```bash
# Using uv (recommended)
uv venv --python 3.12
source .venv/bin/activate
uv pip install -e ".[dev]"

# Using poetry
poetry install --with dev
```

---

## 3. Linting & Formatting

### ruff -- Linter + Formatter

`ruff` replaces flake8, isort, and black. Configuration lives in `pyproject.toml` or a dedicated `ruff.toml`.

```toml
# ruff.toml

target-version = "py311"
line-length = 100

[lint]
select = [
    "E",    # pycodestyle errors
    "W",    # pycodestyle warnings
    "F",    # pyflakes
    "I",    # isort
    "N",    # pep8-naming
    "UP",   # pyupgrade
    "B",    # flake8-bugbear
    "SIM",  # flake8-simplify
    "TCH",  # flake8-type-checking
    "RUF",  # ruff-specific rules
    "D",    # pydocstyle (docstring style)
]
ignore = [
    "D100",  # Missing docstring in module (we use module-level comments)
    "D104",  # Missing docstring in package
    "D107",  # Missing docstring in __init__
]

[lint.pydocstyle]
convention = "google"

[lint.isort]
known-first-party = ["pred17ator"]
force-single-line = false
lines-after-imports = 2

[format]
quote-style = "double"
indent-style = "space"
docstring-code-format = true
```

### mypy -- Static Type Checking

Strict mode is enforced. No `# type: ignore` without an inline justification comment.

```toml
# pyproject.toml -- mypy section

[tool.mypy]
python_version = "3.11"
strict = true
warn_return_any = true
warn_unused_configs = true
disallow_untyped_decorators = true
disallow_any_generics = true

[[tool.mypy.overrides]]
module = [
    "chromadb.*",
    "sentence_transformers.*",
    "litellm.*",
    "streamlit.*",
]
ignore_missing_imports = true
```

---

## 4. Naming Conventions

| Element | Convention | Example |
|---|---|---|
| Files & directories | `snake_case` | `topic_selector.py`, `web_search.py` |
| Classes | `PascalCase` | `ScoutAgent`, `ResearchState` |
| Pydantic models (input) | `PascalCase` + `Input` suffix | `ScoutInput`, `WriterInput` |
| Pydantic models (output) | `PascalCase` + `Output` suffix | `ScoutOutput`, `WriterOutput` |
| Pydantic models (state) | `PascalCase` + `State` suffix | `GraphState`, `ResearchState` |
| Functions & methods | `snake_case` | `fetch_sources()`, `build_graph()` |
| Variables | `snake_case` | `topic_list`, `max_retries` |
| Constants | `UPPER_SNAKE_CASE` | `MAX_TOKEN_BUDGET`, `DEFAULT_MODEL` |
| Private members | Leading underscore | `_internal_routing()`, `_cache` |
| YAML config keys | `snake_case` | `model_name`, `max_tokens` |
| Prompt template files | `snake_case.yaml` | `topic_selector.yaml` |
| Test files | `test_` prefix + module name | `test_scout.py`, `test_web_search.py` |

### Pydantic Model Example

```python
from pydantic import BaseModel, Field


class ScoutInput(BaseModel):
    """Input schema for the Scout agent."""
    topic_hint: str = Field(description="Broad topic area to explore")
    max_sources: int = Field(default=10, ge=1, le=50)


class ScoutOutput(BaseModel):
    """Output schema for the Scout agent."""
    discovered_topics: list[str] = Field(description="Ranked list of discovered topics")
    source_urls: list[str] = Field(description="URLs of discovered sources")
    confidence_score: float = Field(ge=0.0, le=1.0, description="Overall confidence")
```

---

## 5. Import Rules

All files must follow a three-section import layout separated by blank lines:

1. **Standard library** imports
2. **Third-party** imports
3. **Local / first-party** imports

```python
# standard library
import asyncio
import json
from pathlib import Path
from typing import Any

# third-party
import structlog
from langchain_core.runnables import RunnableConfig
from langgraph.prebuilt import create_react_agent
from pydantic import BaseModel, Field

# local / first-party
from pred17ator.tools.registry import get_tool
from pred17ator.prompts import load_prompt
from pred17ator.state import GraphState
```

### Rules

- **No wildcard imports.** `from module import *` is forbidden everywhere.
- **Explicit re-exports only in `__init__.py`.** Use `__all__` when re-exporting.
- **Relative imports are discouraged.** Use absolute imports rooted at `pred17ator`.
- **Type-checking imports** should use `from __future__ import annotations` at the top of the file and place type-only third-party imports inside `if TYPE_CHECKING:` blocks.

```python
from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from langchain_core.tools import BaseTool
```

---

## 6. Code Style

### Docstrings

All public functions, classes, and methods must have Google-style docstrings. Keep them brief -- one summary line, followed by a short description only when necessary.

```python
def build_graph(config_path: Path) -> StateGraph:
    """Compile the multi-agent LangGraph state graph.

    Reads agent and routing configuration from the given YAML file,
    constructs all agent nodes, and wires the edges.

    Args:
        config_path: Path to the routing configuration YAML file.

    Returns:
        A compiled LangGraph StateGraph ready for invocation.

    Raises:
        ConfigError: If the configuration file is invalid or missing.
    """
    ...
```

### Type Hints

Type hints are **required** on all public functions, class methods, and Pydantic model fields. Use modern union syntax (`str | None`), generic syntax (`list[str]`), and `from __future__ import annotations`.

```python
async def run_agent(
    agent_name: str,
    state: GraphState,
    *,
    config: RunnableConfig | None = None,
    max_retries: int = 3,
) -> GraphState:
    ...
```

### No Hard-Coded Strings

Configuration values, prompt text, model names, and file paths must **never** be hard-coded in agent or tool source files. All such values must come from:

- YAML config files in `pred17ator/config/`
- Prompt templates in `pred17ator/prompts/`
- Environment variables (accessed via a settings model)

```python
# BAD -- hard-coded
model = "openai/gpt-4o"
prompt = "You are a research assistant..."

# GOOD -- from config
model = settings.get_model_for_agent("researcher")
prompt = load_prompt("researcher", version="v1.0")
```

### Async Patterns

All agent execution functions and tool calls must be `async`. Use `asyncio.gather` for concurrent operations. Never call synchronous I/O directly on the event loop -- wrap it with `asyncio.to_thread`.

```python
async def run_research_pipeline(state: GraphState) -> GraphState:
    """Execute the research pipeline concurrently where possible."""
    scout_result, topic_result = await asyncio.gather(
        run_agent("scout", state),
        run_agent("topic_selector", state),
    )
    # Sequential step that depends on prior results
    research_result = await run_agent("researcher", state)
    return research_result
```

### Pydantic v2 Patterns

Always use Pydantic v2 APIs. Never use v1 compatibility shims.

```python
from pydantic import BaseModel, Field, model_validator


class GraphState(BaseModel):
    """Shared state flowing through the LangGraph graph."""
    topic: str | None = None
    research_notes: list[str] = Field(default_factory=list)
    draft_content: str = ""
    iteration_count: int = Field(default=0, ge=0)
    safety_passed: bool = False

    model_config = {"frozen": False}

    @model_validator(mode="after")
    def validate_iteration_limit(self) -> GraphState:
        if self.iteration_count > 5:
            raise ValueError("Maximum iteration limit (5) exceeded")
        return self
```

---

## 7. Git Workflow

### Branch Naming

| Branch type | Prefix | Example |
|---|---|---|
| Feature | `feature/` | `feature/add-critic-agent` |
| Bug fix | `fix/` | `fix/scout-timeout-handling` |
| Documentation | `docs/` | `docs/update-eval-readme` |
| Refactor | `refactor/` | `refactor/extract-prompt-loader` |
| Evaluation | `eval/` | `eval/golden-dataset-v2` |
| Release | `release/` | `release/v0.2.0` |

### Commit Message Format

Follow [Conventional Commits](https://www.conventionalcommits.org/). All commit messages must use this format:

```
<type>(<scope>): <short description>

<optional long description>

<optional footer>
```

**Types:** `feat`, `fix`, `docs`, `refactor`, `test`, `chore`, `perf`, `ci`, `build`

**Examples:**

```
feat(agents): add critic agent with scoring rubric

Implements the critic agent that evaluates draft quality
against a configurable scoring rubric and returns structured
feedback for the editor agent.

Refs: #42
```

```
fix(tools): handle timeout in web_search gracefully

Closes #87
```

```
chore(deps): bump langgraph to 0.2.5
```

### Pull Request Template

Every PR must use the following template (stored at `.github/pull_request_template.md`):

```markdown
## Summary
<!-- 1-3 sentence description of what this PR does -->

## Type of Change
- [ ] feat: New feature
- [ ] fix: Bug fix
- [ ] refactor: Code refactoring (no behavior change)
- [ ] docs: Documentation update
- [ ] test: Test addition or update
- [ ] chore: Maintenance / tooling

## How Has This Been Tested?
<!-- Describe tests added / run -->

- [ ] Unit tests pass
- [ ] Contract tests pass
- [ ] Manually tested in LangGraph Studio

## Checklist
- [ ] Code follows project coding standards
- [ ] Type hints added to all public functions
- [ ] No hard-coded strings (config / prompts only)
- [ ] Pre-commit hooks pass
- [ ] New config or prompt files follow versioning convention
```

---

## 8. Pre-commit Hooks

Pre-commit hooks are mandatory. The configuration file is `.pre-commit-config.yaml` at the project root.

```yaml
# .pre-commit-config.yaml

repos:
  # Ruff -- lint and format
  - repo: https://github.com/astral-sh/ruff-pre-commit
    rev: v0.5.0
    hooks:
      - id: ruff
        args: [--fix, --exit-non-zero-on-fix]
      - id: ruff-format

  # Mypy -- static type checking
  - repo: https://github.com/pre-commit/mirrors-mypy
    rev: v1.10.0
    hooks:
      - id: mypy
        additional_dependencies:
          - pydantic>=2.7
          - langchain-core>=0.3
        args: [--strict, --ignore-missing-imports]

  # General file hygiene
  - repo: https://github.com/pre-commit/pre-commit-hooks
    rev: v4.6.0
    hooks:
      - id: trailing-whitespace
      - id: end-of-file-fixer
      - id: check-yaml
        args: [--unsafe]
      - id: check-json
      - id: check-toml
      - id: check-merge-conflict
      - id: check-added-large-files
        args: [--maxkb=500]
      - id: detect-private-key
      - id: no-commit-to-branch
        args: [--branch, main]

  # YAML validation for prompts and configs
  - repo: local
    hooks:
      - id: validate-prompts
        name: Validate prompt YAML + Jinja2 templates
        entry: python scripts/validate_prompts.py
        language: python
        files: ^pred17ator/prompts/
        pass_filenames: false
```

### Installation

```bash
pre-commit install
pre-commit install --hook-type commit-msg
```

To run all hooks manually against every file:

```bash
pre-commit run --all-files
```

---

## 9. CI/CD Pipeline

The project uses **GitHub Actions**. Two workflow files handle continuous integration.

### ci.yml -- Runs on Every Pull Request

```yaml
# .github/workflows/ci.yml

name: CI

on:
  pull_request:
    branches: [main]
  push:
    branches: [main]

jobs:
  lint-and-typecheck:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
      - uses: astral-sh/setup-uv@v3
      - run: uv venv --python 3.12 && source .venv/bin/activate
      - run: uv pip install -e ".[dev]"
      - run: ruff check .
      - run: ruff format --check .
      - run: mypy pred17ator/ --strict

  unit-tests:
    runs-on: ubuntu-latest
    needs: lint-and-typecheck
    steps:
      - uses: actions/checkout@v4
      - uses: astral-sh/setup-uv@v3
      - run: uv venv --python 3.12 && source .venv/bin/activate
      - run: uv pip install -e ".[dev]"
      - run: pytest tests/unit/ -v --tb=short -q
    env:
      OPENROUTER_API_KEY: ${{ secrets.OPENROUTER_API_KEY }}

  contract-tests:
    runs-on: ubuntu-latest
    needs: lint-and-typecheck
    steps:
      - uses: actions/checkout@v4
      - uses: astral-sh/setup-uv@v3
      - run: uv venv --python 3.12 && source .venv/bin/activate
      - run: uv pip install -e ".[dev]"
      - run: pytest tests/contract/ -v --tb=short -q
```

### integration.yml -- Runs on Merge to Main

```yaml
# .github/workflows/integration.yml

name: Integration Tests

on:
  push:
    branches: [main]

jobs:
  integration-tests:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
      - uses: astral-sh/setup-uv@v3
      - run: uv venv --python 3.12 && source .venv/bin/activate
      - run: uv pip install -e ".[dev]"
      - run: pytest tests/integration/ -v --tb=short

  e2e-tests:
    runs-on: ubuntu-latest
    needs: integration-tests
    steps:
      - uses: actions/checkout@v4
      - uses: astral-sh/setup-uv@v3
      - run: uv venv --python 3.12 && source .venv/bin/activate
      - run: uv pip install -e ".[dev]"
      # Build Docker image first
      - run: docker build -f docker/Dockerfile -t pred17ator-test .
      - run: pytest tests/e2e/ -v --tb=short

  eval-suite:
    runs-on: ubuntu-latest
    needs: integration-tests
    steps:
      - uses: actions/checkout@v4
      - uses: astral-sh/setup-uv@v3
      - run: uv venv --python 3.12 && source .venv/bin/activate
      - run: uv pip install -e ".[dev]"
      - run: python scripts/run_eval.py --dataset eval/golden_dataset.json
    env:
      OPENROUTER_API_KEY: ${{ secrets.OPENROUTER_API_KEY }}
```

### CI/CD Summary

| Trigger | Pipeline | What Runs |
|---|---|---|
| Every PR to `main` | `ci.yml` | ruff lint, ruff format, mypy, unit tests, contract tests |
| Every merge to `main` | `integration.yml` | integration tests, e2e tests, Docker build, eval suite |

No PR may be merged until the CI pipeline passes green. The `main` branch is protected and requires at least one approving review.

---

## Appendix: Quick Reference Checklist

Use this checklist when creating any new file or PR:

- [ ] File uses `snake_case` naming (no spaces, no camelCase in filenames)
- [ ] All public functions have type hints and Google-style docstrings
- [ ] No hard-coded strings -- all config and prompts come from YAML / templates
- [ ] Imports follow the three-section layout (stdlib, third-party, local)
- [ ] No wildcard imports
- [ ] Pydantic models use PascalCase with appropriate suffix (`Input`, `Output`, `State`)
- [ ] Async functions used for all agent and tool entry points
- [ ] New prompts are added under a versioned directory (`v1.0/`, `v1.1/`, etc.)
- [ ] Tests added in the corresponding `tests/` subdirectory
- [ ] Pre-commit hooks pass (`pre-commit run --all-files`)
- [ ] Commit message follows Conventional Commits format
- [ ] PR template filled out completely

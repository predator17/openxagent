## Project Overview
pred17ator is a self-hosted, stateful, cyclic, human-in-the-loop multi-agent content-creation system orchestrated by **LangGraph 1.1** (the 2026 stable line). It consists of **eleven specialised agents** (Supervisor, Trend & Mood Scout, Topic Selector, Researcher, Writer, Visual Artist, Editor/Refiner, Quality Critic, Content Safety Agent, Publisher, Performance Analyst) plus one **Human Checkpoint interrupt**. The system ingests natural-language demands, produces platform-optimized articles with consistent visuals, supports iterative refinement, publishes to Medium/WeChat/X behind strict safety and human gates, and closes the loop with performance analytics. All state is managed via `GraphState` (TypedDict + reducers) with Pydantic v2 StrictModel contracts. Persistent storage uses Chroma (MVP) with daily backups; cost is capped at $20 per campaign via LiteLLM. The AI agent (e.g., Junie, Claude) must generate clean, tested code that adheres to team conventions, prioritizes readability, follows TDD, and maintains the deterministic, observable, contract-driven design.

## ZCode Inheritance (read at session start)
The distilled PM/Engineer/QA collaboration rules migrated from opencode live in [.opencode/ZCODE_INHERITANCE.md](.opencode/ZCODE_INHERITANCE.md). It is **MANDATORY** for every ZCode session and covers: how the 4-role opencode pipeline maps onto ZCode's single-agent model, the 8-step task workflow, the PM pre-QA checklist, QA-until-zero-defects, the 16 rejected test types, drift-table format, and hard rules (no commit/push without instruction, project-scoped files, maximum-intelligence protocol). Re-read [docs/task_implementation_workflows.md](docs/task_implementation_workflows.md) before starting any task.

## Agent Workflow
To ensure controlled, transparent execution, follow this step-by-step loop for every task:

1. **Receive Demand and Plan**: Upon receiving a task, immediately generate and present a detailed execution plan including high-level goals, specific steps mapped to LangGraph nodes/GraphState updates, estimated effort, potential risks (cycle bounds, safety gates, cost), and testing approach (unit/contract/integration + AT coverage). Do not proceed without explicit user approval.
2. **Execute Step-by-Step**: Break the plan into small, verifiable steps. For each step, implement the code (following Doc #6 conventions), update relevant `GraphState` fields or Pydantic models, run relevant tests, and verify functionality.
3. **Test and Check**: Always generate and execute tests (unit + contract + integration) for new/changed code. Present test results, code snippets, coverage, and any issues for user review. Ask for checking via output like: "Step X complete. Tests passed/failed. Please review and approve to proceed."
4. **Gain Approval**: Do not advance to the next step without user confirmation. If issues are found, propose fixes and loop back.
5. **Repeat Loop**: Continue this cycle until the entire plan is completed. If the task evolves, revise the plan and seek re-approval.
6. **Final Review**: At completion, summarize changes, run full tests/linting/type checks (ruff, mypy --strict, pytest --cov-fail-under=95), and request final user approval before committing or closing the task.
7. Leverage JetBrains Junie/Claude Code modes: Use "Ask" for clarifications or code explanations before planning. In "Plan" mode, detail atomic subtasks (e.g., 1-3 actions per step: touch specific files, run tests, verify). Switch to "Code" only after approval.

Use follow-up interactions for all approvals and feedback. If unclear, ask clarifying questions before planning. Always reference relevant docs (PRD, HLD, Doc #7 contracts, Doc #9 testing, Doc #12 security).

**Task Execution Discipline (pred17ator-specific – mandatory)**
The single source of truth for all development work is [implementation_plan.md](docs/implementation_plan.md). Agents MUST progress through its tasks sequentially (or by explicit user priority):
- Identify the next uncompleted task.
- Read its detailed description and acceptance criteria.
- Generate the detailed execution plan *for that specific task only*.
- Execute, test, and seek approval.
- Upon completion (or blocking), update `implementation_plan.md` with status (`Done` / `In-Progress` / `Blocked`), actual effort, acceptance-criteria verification, and any notes/deviations.
- Only move to the next task after user approval and documentation updates.

### Handling Specification Drift
During implementation, if technical reality, better approaches, or constraints cause any divergence from current documentation (PRD, HLD, Doc #2–#13, contracts, prompts, thresholds, etc.):
1. Immediately **pause execution**.
2. Clearly state the exact discrepancy (with file + section references), root-cause analysis, proposed solution, second-order effects, and impact on other documents.
3. Present the issue to the user for feedback and explicit written approval.
4. Once approved, **first update all affected markdown documents** (including rationale, date, and CHANGELOG entries) to reflect actual implementation.
5. Only then resume execution.
This ensures documentation remains a living, truthful artifact of the project.

## Project Structure
Use the canonical layout from Doc #6 §5 and HLD §4.2:
```
pred17ator/
├── src/pred17ator/          # single importable package
│   ├── agents/              # one module per node (supervisor.py, writer.py, etc.)
│   ├── graph/               # state.py, builder.py, checkpointer.py
│   ├── models/              # Pydantic contracts (WriterOutput, etc.)
│   ├── tools/               # registry.py + platform adapters
│   ├── memory/              # chroma_store.py
│   ├── config/              # routing-v*.yaml, models.yaml, thresholds.yaml
│   ├── llm/                 # gateway.py + providers; prompts.py (PromptLoader)
│   ├── safety/              # injection_guard.py, pii.py
│   ├── observability/       # langfuse_exporter.py
│   ├── ui/                  # Streamlit components
│   └── utils/               # ids.py, retry.py
├── tests/                   # mirrors src/ structure
├── prompts/                 # v1.0/<agent>/<purpose>.yaml + CHANGELOG-prompts.md (Doc #8)
├── config/                  # YAML configs with CHANGELOG-config.md
├── eval/                    # golden_dataset.json, style_calibration/
├── docs/                    # all numbered documents
├── scripts/                 # replay_run.py, cost_report.py
└── deploy/                  # compose.prod.yml, helm/
```
Avoid flat structures. When adding files, place them logically and update imports accordingly. File size limits: Python ≤300 lines (refactor >500);

## Tech Stack
### Python (primary)
- Python 3.13 (enforced per [06_project_directory_structure_and_coding_standards.md](docs/06_project_directory_structure_and_coding_standards.md))
- Package management: uv (uv sync --frozen)
- Orchestration: LangGraph 1.1+ (hub-and-spoke Supervisor)
- Models: Pydantic v2 StrictModel/VersionedModel (frozen, extra="forbid")
- Memory: Chroma (local MVP) + sentence-transformers
- LLM Gateway: OpenRouter + LiteLLM (budget tags, fallback chain)
- Frontend: Streamlit
- Testing: pytest + promptfoo + hypothesis
- Linting: ruff (ALL rules), black, mypy --strict
- Observability: Langfuse (self-hosted, PII-redacted, 10% sampling)

## Setup Commands
- Install: `uv sync --dev`
- Activate: `source .venv/bin/activate`
- Run: `uv run streamlit run src/pred17ator/ui/app.py` (or `uv run python -m pred17ator.cli`)
- Build/test: `uv run pytest --cov-fail-under=95`, `uv run ruff check . --fix`, `uv run mypy --strict src/`
- Always use `uv run` for Python commands.

## Interoperability Guidelines
All agents communicate via `GraphState` + Pydantic contracts ([07_interface_and_contract_specifications.md](docs/07_interface_and_contract_specifications.md)). Data transfer uses typed Tool envelopes with idempotency keys. No direct memory sharing without copies. Use RAII-like patterns in Python (context managers). Testing: end-to-end tests verify GraphState flow and Safety gate.

## Code Style and Conventions
Follow [06_project_directory_structure_and_coding_standards.md](docs/06_project_directory_structure_and_coding_standards.md) strictly:
- PEP 8, 79-char lines, snake_case, type hints everywhere.
- Pydantic StrictModel for all contracts.
- Absolute imports; group stdlib → third-party → local.
- Google-style docstrings for all functions/classes.
- No hard-coded prompts/strings (use PromptLoader).
- Logging: structlog with correlation_id from GraphState.
- Error handling: specific exceptions + ErrorEnvelope; log with tracebacks.
- Reproducibility: seed pinning, deterministic reducers.

Example good code (aligned with Doc #6):
```python
from typing import Annotated
from pydantic import Field
from pred17ator.schemas.base import StrictModel

class WriterOutput(StrictModel):
    draft_markdown: str
    confidence_score: float = Field(ge=0.0, le=1.0)
    # ... per Doc #7
```

## Documentation Guidelines
- Inline: Google-style docstrings + references to PRD/HLD/Doc#.
- External: Update Markdown in `docs/`; include Mermaid diagrams for any non-trivial logic, architecture, or flows.
- Always embed Mermaid code blocks for data flows, sequence diagrams, and agent interactions.

Example (from [02_system_architecture_hld.md](docs/02_system_architecture_hld.md) §5.2):
```mermaid
flowchart TD
    SUP[Supervisor] -- next=writer --> WR[Writer]
    WR --> SUP
    SUP -- next=human --> HUM{{Human Checkpoint}}
```

## Security and Ethics
- Prompt-injection guard (P-30) runs pre-Supervisor ([12_security_and_compliance_specification.md](docs/12_security_and_compliance_specification.md) §10).
- PII redaction before memory write and Langfuse export ([12_security_and_compliance_specification.md](docs/12_security_and_compliance_specification.md) §13).
- No auto-publish (BR-01); Safety gate + Human approval mandatory.
- Cost cap enforced at LiteLLM level.
- Run fairness checks; document dataset biases.
- Follow EU AI Act guidelines for high-risk ML.

## TDD Framework
Follow Red-Green-Refactor integrated with the Agent Workflow ([09_test_strategy_and_acceptance_test_plan.md](docs/09_test_strategy_and_acceptance_test_plan.md) §2.3):
1. Red: Write failing test defining behaviour (unit/contract/integration).
2. Green: Minimal code to pass (respecting GraphState reducers and contracts).
3. Refactor: Improve without changing behaviour; re-run tests + coverage ≥95%.

Use pytest for Python, gtest for any future extensions. Include accuracy thresholds and edge cases.

## Testing Instructions
- Tests mirror `src/` structure.
- Run: `uv run pytest --cov=src --cov-fail-under=95 --cov-branch`
- Always add meaningful tests with comprehensive assertions, edge cases, and realistic data (no trivial `assert True`).
- Verify with coverage, mutation testing (mutmut), and promptfoo for prompts.
- Quality rule: Tests must exercise real logic; mocks only at external boundaries.

## PR Instructions
- Title: `[feature/fix/refactor]: Brief description`
- Commit messages: conventional commits.
- Always run lint, type check, tests, coverage (95%), and mutation testing before committing.
- Seek approval before final PR creation.

## Dos and Don'ts
### Dos
- Follow TDD and approval workflow.
- Follow [implementation_plan.md](docs/implementation_plan.md) sequentially and update it + all drifted specifications on every change.
- Update docs and Mermaid diagrams with every change.
- Use Pydantic strict models and GraphState reducers.
- Log errors with structlog and correlation_id.
- Write idempotent functions with proper keys.

### Don'ts
- Don't hardcode prompts, strings, or thresholds.
- Don't bypass Safety gate or Human Checkpoint.
- Don't use mutable defaults or bare except.
- Don't skip tests or approvals.
- Don't add dependencies without review.

## Boundaries
### Always
- Read/write code in `src/` and `tests/`.
- Follow [06_project_directory_structure_and_coding_standards.md](docs/06_project_directory_structure_and_coding_standards.md) style, [07_interface_and_contract_specifications.md](docs/07_interface_and_contract_specifications.md) contracts, [09_test_strategy_and_acceptance_test_plan.md](docs/09_test_strategy_and_acceptance_test_plan.md) testing.
- Run quality checks on tests (coverage 95%, mutation).
- Pause and update documents on any specification drift (see Handling Specification Drift above).

### Ask First
- Adding dependencies (`uv add`).
- Modifying config files or prompts.
- Any terminal command.

### Never
- Generate trivial or fake tests.
- Delete files without approval.
- Skip planning, testing, or approval steps.
- Proceed with implementation when documentation is known to be out of sync with reality.
- Commit secrets or sensitive data.

## When Stuck
- Ask clarifying questions.
- Propose a short plan in comments and seek approval.
- Create a draft PR with notes instead of speculative changes.

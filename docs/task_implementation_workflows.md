# Task Implementation Workflows

**Version:** 1.0
**Date:** 2026-05-12
**Status:** MANDATORY — applies to every task executed by the PM → Coordinator → Engineer → QA pipeline
**Source:** Distilled from `.opencode/AGENTS.md`, `.opencode/agents/*.md`, and `feedback_task_workflow.md` after TASK-015 learnings

---

## Overview

This document defines the exact step-by-step workflow for implementing any task from `implementation_plan.md`. Every agent in the pipeline (Project Manager, Coordinator, Engineer, QA Engineer) must follow these steps without deviation.

---

## Step 0: Pre-Planning Preparation

1. **Read the task** from `implementation_plan.md` — identify task ID, description, acceptance criteria, dependencies, and effort estimate.

2. **Read mandatory documents** (every task, no exceptions):
   - PRD Doc
   - Doc #2 — System Architecture HLD
   - Doc #3 — Data Model & State Management
   - Doc #4 — Agent Specifications
   - Doc #6 — Coding Standards
   - Doc #7 — Interface & Contract Specifications
   - Doc #9 — Test Strategy & Acceptance Test Plan
   - Doc #12 — Security & Compliance

3. **Read current codebase** — check what already exists in `src/`, `tests/`, `prompts/`, `config/` relevant to the task.

4. **Read `implementation_summary.md`** — check completed tasks for patterns and carry-over notes.

---

## Step 1: Write the Plan in implementation_summary.md

1. **Document the full execution plan** in `implementation_summary.md` using the mandatory section format:
   - **Section 1 — Task ID & Title**: e.g. "TASK-016: Trend & Mood Scout Agent"
   - **Section 2 — Scope**: what's in scope, what's deferred, dependency on prior tasks
   - **Section 3 — Execution Plan**: high-level phases (TDD Red, Green, Refactor), files to create/modify, implementation order
   - **Section 4 — Implementation Steps**: detailed table with columns: Step | Description | Files | Status
   - **Section 5 — Test Cases**: specific test names, assertions, contract test IDs (CT-xxx)
   - **Section 6 — Specification Drift**: drift table with status banner + "Docs Updated" column (initially: "No drifts identified")
   - **Section 7 — Risks & Mitigations**: technical risks (strict mode edge cases, circular imports, etc.)
   - **Section 8 — Acceptance Criteria Verification**: checklist from implementation_plan.md
   - **Section 9 — Critical Notes**: blank initially, filled during execution

2. **Present the plan to the user.** State: "Here is the execution plan in implementation_summary.md. Please review and approve before I proceed."

3. **Wait for explicit user approval.** Do NOT proceed to Step 2 without the user saying "go ahead", "approved", "yes", etc.

---

## Step 2: Handle Specification Drift (if discovered)

1. **If during planning or execution any divergence is discovered** between docs and reality:
   - **Immediately pause execution.**
   - State the exact discrepancy: file path, section number, what doc says vs what code/reality shows.
   - Provide root-cause analysis, proposed solution, second-order effects.
   - Present to user for **written approval**.
   - **Only after approval**: update ALL affected markdown documents FIRST (including CHANGELOG entries).
   - Then resume execution.

---

## Step 3: Dispatch to Coordinator, then Engineer

1. **PM invokes the Coordinator** with a clear handoff message containing:
   - Task ID and plan location (implementation_summary.md sections)
   - Implementation order and any constraints
   - Instruction to dispatch Engineer, then hand off to QA after implementation

2. **Coordinator dispatches Engineer.** Engineer reads all docs, then implements following TDD:
    - **TDD Red**: Write failing tests first
    - **TDD Green**: Write minimal code to pass tests
    - **TDD Refactor**: Clean up without changing behavior; re-run tests
    - Engineer updates `implementation_summary.md` Section 4 (step statuses) and Section 5 (test results) in real time

---

## Step 4: PM Pre-QA Review Checklist

1. **Before dispatching to QA, PM runs the mandatory checklist:**
    - All new files 300 lines or fewer?
    - `__init__.py` re-exports updated for all new public names?
    - No production integration tests mixed with unit tests?
    - YAML prompts and Pydantic models in sync?
    - Feature coverage: every acceptance criterion has at least one test?
    - `ruff check .` passes?
    - `black --check .` passes?
    - `mypy --strict src/` passes?
    - `pytest` all pass with coverage 95% or above?

2. **If checklist fails** — send back to Engineer via Coordinator with specific findings.

---

## Step 5: QA Review Loop

1. **Coordinator dispatches QA Engineer.** QA performs thorough review:
    - Implementation checked against ALL project documents
    - Defects and document violations identified
    - Test quality scrutinized: reject fake tests, hardcoded success, tests that do not exercise real logic
    - Document updates verified
    - YAML-to-Pydantic sync confirmed
    - Contract test IDs covered

2. **QA issues findings** by severity (HIGH / MEDIUM / LOW):
    - If ANY findings exist: QA sends back to Engineer via Coordinator with detailed instructions
    - Engineer fixes all findings
    - QA re-reviews
    - **Loop continues until QA issues zero findings of ANY severity**
    - No fixed round count — the loop runs as many times as needed

3. **QA issues formal PASS** only when zero findings remain across all severity levels.

---

## Step 6: Report to User

1. **Only after QA formal PASS**, PM reports to the user with:
    - Summary of what was implemented
    - Test results (all pass, coverage percentage)
    - Any drifts resolved
    - Commit-ready summary

2. **Ask user for approval to commit and push.** Do not commit without explicit instruction.

---

## Step 7: Commit and Push

1. **After user approves commit and push:**
    - Update `implementation_plan.md` — task status set to Done
    - Update `implementation_summary.md` — Section 4 all steps Done, Section 9 final notes
    - Run all pre-commit hooks: ruff, black, mypy, bandit, detect-secrets, import-linter, pip-audit, pytest
    - Commit with conventional commit message (e.g. `feat: TASK-016 Trend & Mood Scout agent`)
    - Push to remote
    - Provide commit hash to user

---

## Step 8: Compact

1. **Trigger `/compact`** after push to free context window for the next task.

---

## Strict Anti-Rules

These rules must NEVER be violated:

| Rule | Reason |
|------|--------|
| PM must never fix QA findings directly | Dispatch through Coordinator to Engineer |
| Never commit or push without user instruction | User must explicitly say "commit and push" |
| Never skip the QA loop | QA must issue formal PASS before user sees results |
| Never update memory in system scope (`~/.opencode/`) | Project scope only: `.opencode/agent-memory/<role>/` |
| Never dispatch Engineer or QA directly | Always through Coordinator |
| Never proceed without user plan approval | Explicit "go ahead" required at Step 1 |
| Never continue when docs are out of sync | Pause, present drift, get approval, update docs first |
| Never report to user before QA formal PASS | Anti-iteration rule: internal loops stay internal |

---

## Agent Dispatch Chain

```
User → PM (plans, documents in implementation_summary.md)
         ↓
      PM → Coordinator (dispatches Engineer)
              ↓
           Engineer (implements, TDD)
              ↓
           PM Pre-QA Checklist (gate)
              ↓
           Coordinator → QA Engineer (reviews)
              ↓ (if findings)
           QA → Coordinator → Engineer (fix loop)
              ↓ (zero findings)
           QA issues PASS
              ↓
           Coordinator → PM (reports to user)
              ↓
           User approves → PM commits, pushes, /compact
```

---

## Memory Locations

All agent memories must reside in project scope:

| Agent | Memory Path |
|-------|-------------|
| Project Manager | `.opencode/agent-memory/project-manager/` |
| Coordinator | `.opencode/agent-memory/coordinator/` |
| Engineer | `.opencode/agent-memory/engineer/` |
| QA Engineer | `.opencode/agent-memory/qa-engineer/` |

Never use system scope (`~/.opencode/projects/.../memory/`) for any agent memory.

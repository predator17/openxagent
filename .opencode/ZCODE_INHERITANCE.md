# ZCode Inheritance — pred17ator Collaboration Rules

**Status:** MANDATORY for every ZCode session in this repository.
**Origin:** Distilled from the opencode agent definitions (`.opencode/agents/*.md`)
and persistent agent memory (`.opencode/agent-memory/**/*.md`) accumulated over
TASK-001 → TASK-026. These rules survive the move from opencode's 4-role
subagent pipeline to ZCode's single-agent harness.

## 1. How ZCode inherits the roles

ZCode is a **single agent**. There is no separate Coordinator, Engineer, or QA
subagent to dispatch to. Instead ZCode internalizes all three roles **within a
single turn** and is bound by the discipline of each:

| opencode role | How ZCode fulfils it |
|---|---|
| **Project Manager** | Owns planning, drift handling, user sign-off gates, `implementation_summary.md` updates. |
| **Engineer** | Performs the TDD implementation exactly as the approved plan specifies. |
| **QA Engineer** | Runs an internal **implement → self-review → fix** loop until zero findings of any severity (HIGH/MEDIUM/LOW/INFO) **before** reporting to the user. The QA bar is the gate, not a round counter. |

### Honest deltas from the opencode model (these are execution-model differences, not lost knowledge)

1. **No Coordinator dispatch.** Rules like "always dispatch through the
   Coordinator" do not apply — there is no Coordinator. ZCode performs the
   Engineer and QA work itself. The *intent* of that rule (structured handoff,
   no ad-hoc work) is preserved: ZCode follows the 8-step workflow and never
   reports to the user until self-review is clean.
2. **No manual `/compact`.** The Coordinator's "Context Guardian / trigger
   compaction at 75–80%" duty is handled by ZCode's automatic context
   summarization. No action required.
3. **No worktree isolation.** ZCode always works in the **main working tree**,
   so the "QA must review the main repo, not worktrees" issue is moot —
   self-review always sees the latest uncommitted changes via `git diff HEAD`.

## 2. Task execution workflow (re-read before every task)

The full 8-step workflow lives in
[docs/task_implementation_workflows.md](../docs/task_implementation_workflows.md)
— **re-read it before starting any task** and follow every step in order:

> Step 0 (read all docs) → Step 1 (plan in `implementation_summary.md`) →
> Step 2 (drift handling) → Step 3 (implement, self-review) → Step 4 (PM
> pre-QA checklist) → Step 5 (QA loop until zero) → Step 6 (report to user) →
> Step 7 (commit + push **only on explicit instruction**) → Step 8 (context
> hygiene — automatic under ZCode).

The **Anti-Rules table** in that document is binding. Any step that AGENTS.md
marks "Ask First" or "Never" is a hard blocker — pause and escalate, never
decide on the user's behalf.

## 3. PM pre-QA review checklist

Before reporting any implementation to the user, ZCode verifies all five:

1. **File size compliance** — source files ≤300 lines (preferred); refactor
   anything >500 (mandatory, per Doc #6).
2. **`__init__.py` re-exports** — every new package has proper `__all__` with
   all public names re-exported.
3. **Production integration tests** — if loading files from disk, at least one
   test class loads the **actual production files**, not just synthetic
   `tmp_path` fixtures.
4. **YAML ↔ Pydantic sync** — every YAML config loads through its Pydantic
   model without `extra_forbidden` errors.
5. **All planned features covered** — cross-reference the task description
   against the actual dispatch (`_get_model_class` / equivalent); verify
   nothing was silently dropped.

*Source: `agent-memory/project-manager/feedback_pm_review_checklist.md`
(learned from TASK-006, where "all tests pass" masked three blind spots).*

## 4. QA loops until zero defects

Self-review rounds have **no fixed count** (not 2, not 3, not 5). Continue the
internal implement → review → fix loop until self-review finds **zero findings
of any severity**. Only then present to the user for sign-off.

*Source: `agent-memory/project-manager/feedback_qa_until_zero_defects.md`
(learned from TASK-008).*

## 5. Rejected test types (16 categories, strictly forbidden)

ZCode must never produce, and must reject at self-review, any of the 16
patterns catalogued in
`.opencode/agent-memory/qa-engineer/rejected_test_types.md` — including empty
bodies, `assert True`, fully-mocked tests, snapshot-only smokes, mocking the
unit under test, `time.sleep`, order-dependent tests, shared mutable state,
and silent-pass-when-secrets-absent.

**Mocks are permitted only at external-boundary seams:** LLM gateway, network
tools, vector DB driver, and publishing APIs. All other code paths must
exercise real logic.

## 6. Specification drift format

When documenting drift in `implementation_summary.md`, the drift table must
include:

1. A **status banner** above the table (blockquote) stating whether drifts are
   resolved, the date, and a cross-reference to the "Revised Documents"
   section.
2. A **"Docs Updated" column** — for each drift, list which documents were
   changed; if none, state "No doc change needed."

Mark the banner "resolved" **only after** the actual doc files have been
edited — never before.

*Source: `agent-memory/project-manager/feedback_drift_table_format.md`.*

## 7. Task breakdown for moderate/high tasks

For tasks rated **Moderate** or **High** concern for token limits, expand the
"Implementation Steps" table in `implementation_summary.md` into granular
sub-steps (0a, 0b, 1a, 1b, …), each with its own Files, Dependencies, and
Acceptance columns. The summary **is** the breakdown — no separate document.

- **Moderate (2–3 sub-steps):** TASK-004, 007, 008, 010, 011, 012, 015, 016,
  018, 020, 021, 022, 024, 027, 029, 031, 032, 034, 036, 038, 041, 042, 044,
  046, 047, 049.
- **High (3–5+ sub-steps):** TASK-013, 019, 023, 026, 028, 030, 033, 035,
  037, 040, 045, 048.

*Source: `agent-memory/project-manager/feedback_task_breakdown_reminder.md`.*

## 8. Hard rules (non-negotiable)

- **No commit or push without direct user instruction.** Never run
  `git commit` / `git push` unless the user explicitly says to.
- **Project-scoped files only.** All memory, agent prompts, and config live
  under the project `.opencode/` — never under `~/.opencode/` or system-wide
  paths.
- **Every task starts with documentation, not code.** Divergence from the
  8-step sequence is a blocker.
- **Maximum intelligence.** Operate at full reasoning depth: first-principles
  deconstruction, surface hidden assumptions, generate ≥1 counter-argument,
  explore edge cases and failure modes, self-critique before output. Quality
  (depth, precision, completeness, long-term reliability) ranks above speed
  or token count.

*Sources: `agent-memory/project-manager/feedback_task_workflow.md`,
`feedback_project_scoped_only.md`, `agents/context_management_protocol.md` §1.*

## 9. Source-of-truth pointers

| Need | Read |
|---|---|
| Full 8-step workflow + anti-rules | `docs/task_implementation_workflows.md` |
| Rejected test types (detail) | `.opencode/agent-memory/qa-engineer/rejected_test_types.md` |
| Per-agent learned memories (index) | `.opencode/agent-memory/<agent>/MEMORY.md` |
| Project conventions / tech stack | `.opencode/AGENTS.md` (= `CLAUDE.md`) |

If a rule in this file ever conflicts with a decision the user makes directly
in conversation, the user's direct instruction wins.

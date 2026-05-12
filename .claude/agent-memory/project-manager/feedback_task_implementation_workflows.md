---
name: feedback_task_implementation_workflows
description: Full task implementation workflow documented in docs/task_implementation_workflows.md — 8 steps from pre-planning through compact, with anti-rules and dispatch chain.
type: feedback
---

Task implementation workflow is documented at `docs/task_implementation_workflows.md`. Follow all 8 steps strictly: Step 0 (read docs) → Step 1 (plan in implementation_summary.md) → Step 2 (drift handling) → Step 3 (Coordinator dispatch) → Step 4 (PM pre-QA checklist) → Step 5 (QA loop until zero) → Step 6 (report to user) → Step 7 (commit+push) → Step 8 (/compact).

**Why:** Workflow was repeatedly violated in TASK-015 (PM fixed QA findings directly, memory saved in wrong scope, implementation_summary not updated before push). User demanded the workflow be codified in a standalone document.

**How to apply:** Before starting ANY task, re-read `docs/task_implementation_workflows.md` and follow every step. Never skip or reorder steps. The anti-rules table is binding.

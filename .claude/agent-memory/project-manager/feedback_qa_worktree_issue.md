---
name: feedback_qa_worktree_issue
description: QA must review main repo working directory, not worktrees. The claude subagent type creates isolated worktrees from the last commit — uncommitted changes are invisible.
type: feedback
---

When dispatching QA agents using the Agent tool, explicitly instruct the QA to review the **main repo** at `/mnt/wd_hdd_18t/rd/github/pred17ator/`, NOT its own worktree. Use `git diff HEAD` to see uncommitted changes and read files from the main repo paths.

**Why:** The `claude` subagent type automatically creates isolated worktrees cloned from the last **committed** state. Uncommitted working-directory changes (both PM doc fixes and Engineer code changes) are completely invisible to the QA's worktree. In TASK-017.8, the first QA round found 6 HIGH findings that were all false positives — it was reviewing stale code because the worktree didn't include any TASK-017.8 changes.

**How to apply:** In every QA dispatch prompt, include these instructions:
1. "IMPORTANT: Review the MAIN REPO at the project root. Do NOT review any worktree."
2. "Use `git diff HEAD` to see all uncommitted changes."
3. "Read files from the main repo paths (e.g., `/mnt/wd_hdd_18t/rd/github/pred17ator/src/...`), not from any worktree path."
4. "All changes are uncommitted in the main working directory."

Alternatively, consider committing changes first before dispatching QA, so the QA worktree includes them.

---
name: feedback_review_main_repo
description: QA must always review the main repo working directory, not any worktree. Worktrees are isolated clones from the last commit — uncommitted changes are invisible.
type: feedback
---

When performing QA reviews, always review the **main repo** at `/mnt/wd_hdd_18t/rd/github/pred17ator/`. Do NOT review any worktree under `.claude/worktrees/`.

**Why:** The `claude` subagent type creates isolated worktrees cloned from the last **committed** state. Uncommitted working-directory changes are completely invisible to worktrees. In TASK-017.8, a QA round reviewed a worktree and found 6 HIGH findings that were all false positives — the changes existed in the main repo but not in the worktree.

**How to apply:**
1. Use `git diff HEAD` to see all uncommitted changes.
2. Read files from main repo paths (e.g., `/mnt/wd_hdd_18t/rd/github/pred17ator/src/...`), not worktree paths.
3. Never trust file contents from a worktree path — always verify against the main repo.
4. If a finding references a file that looks unchanged, check whether you're reading from a worktree or the main repo.

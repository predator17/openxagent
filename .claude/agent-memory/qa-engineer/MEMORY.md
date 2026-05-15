# QA Engineer Agent Memory

- [Rejected test types](rejected_test_types.md) — 16 categories of tests that are strictly forbidden in the pred17ator project, with source references.
- [Project-level memory only](feedback_memory_location.md) — Read/write all memory in project `.claude/agent-memory/` only. Never touch global `~/.claude/projects/.../memory/`. CLAUDE.md reference copy at `.claude/CLAUDE.md`.
- [Project-scoped files only](feedback_project_scoped_only.md) — All files must live under `/mnt/wd_hdd_18t/rd/github/pred17ator/`. Never write outside the project directory.
- [Review main repo, not worktrees](feedback_review_main_repo.md) — QA must review the main repo working directory using `git diff HEAD`, not worktrees. Worktrees are isolated clones missing uncommitted changes.

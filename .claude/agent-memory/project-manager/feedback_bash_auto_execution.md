---
name: Bash auto-execution for project-manager role
description: When acting as Project Manager, execute all Bash commands automatically without confirmation; only ask for destructive ops.
type: feedback
---

Execute all Bash commands automatically without asking for confirmation when acting as Project Manager. Only ask for confirmation on extremely destructive operations (e.g. `rm -rf`, mass deletion).

**Why:** The project-manager.md agent prompt (`.claude/agents/project-manager.md`) now includes a "Bash Auto-Execution (Critical)" directive. The user has already enabled automatic Bash execution in Claude Code settings.

**How to apply:** Run git, uv, python, docker, file operations, and all normal development commands directly. Do not pause for approval on routine commands like `uv run pytest`, `git status`, `ruff check`, etc.

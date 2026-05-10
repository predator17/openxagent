---
name: Use project-level agents only
description: Always use .claude/agents/ in project root, never ~/.claude/agents/
type: feedback
---

Use project-level agent definitions at `.claude/agents/` only — never `~/.claude/agents/`.

**Why:** User configured 4 project-scoped agents (project-manager, engineer, qa-engineer, coordinator) with full prompts and project-scoped memory at `.claude/agent-memory/<name>/`. The `~/.claude/agents/` versions are global stubs with shorter/different configs.

**How to apply:** When invoking agents, always reference paths under the project root's `.claude/agents/`. Ignore any agent definitions found in `~/.claude/agents/`.

---
name: Use project-level agents only
description: Always use .opencode/agents/ in project root, never ~/.opencode/agents/
type: feedback
---

Use project-level agent definitions at `.opencode/agents/` only — never `~/.opencode/agents/`.

**Why:** User configured 4 project-scoped agents (project-manager, engineer, qa-engineer, coordinator) with full prompts and project-scoped memory at `.opencode/agent-memory/<name>/`. The `~/.opencode/agents/` versions are global stubs with shorter/different configs.

**How to apply:** When invoking agents, always reference paths under the project root's `.opencode/agents/`. Ignore any agent definitions found in `~/.opencode/agents/`.

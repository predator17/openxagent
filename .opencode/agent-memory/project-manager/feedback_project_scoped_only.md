---
name: Project-scoped files only
description: All memory files, agent prompts, and configuration must live under the project directory, never in system-wide locations.
type: feedback
---

All memory files, agent modifications, and configuration must be written to project-scoped paths only. The project root varies by machine — always use relative paths from the project root. Specifically:
- Agent memories: `.opencode/agent-memory/` (relative to project root)
- Agent prompts: `.opencode/agents/` (relative to project root)
- Never write to `~/.opencode/` or any path outside the project directory

**Why:** User explicitly instructed on 2026-05-10 after catching a file saved to a system-wide path instead of the project-scoped path. This is the second correction on this topic — the first was about agents (use `.opencode/agents/` in project root, never `~/.opencode/agents/`).

**How to apply:** Before any Write or Edit to a memory/agent file, verify the path ends with `.opencode/...` relative to the project root (e.g. `<project-root>/.opencode/agent-memory/<agent>/file.md`). Never hardcode absolute machine-specific paths like `/mnt/wd_hdd_18t/...` or `/mnt/d/...`.

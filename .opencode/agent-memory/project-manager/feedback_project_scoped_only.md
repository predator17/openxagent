---
name: Project-scoped files only
description: All memory files, agent prompts, and configuration must live under the project directory, never in system-wide locations.
type: feedback
---

All memory files, agent modifications, and configuration must be written to project-scoped paths only. The project root is `/mnt/wd_hdd_18t/rd/github/pred17ator/`. Specifically:
- Agent memories: `.opencode/agent-memory/` under the project root
- Agent prompts: `.opencode/agents/` under the project root
- Never write to `~/.opencode/` or any path outside the project directory

**Why:** User explicitly instructed on 2026-05-10 after catching a file saved to a system-wide path instead of the project-scoped path. This is the second correction on this topic — the first was about agents (use `.opencode/agents/` in project root, never `~/.opencode/agents/`).

**How to apply:** Before any Write or Edit to a memory/agent file, verify the path starts with `/mnt/wd_hdd_18t/rd/github/pred17ator/.opencode/`. If it doesn't, stop and correct the path.

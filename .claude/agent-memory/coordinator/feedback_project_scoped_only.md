---
name: Project-scoped files only
description: All memory files, agent prompts, and configuration must live under the project directory, never in system-wide (~/.claude/) locations.
type: feedback
---

All memory files, agent modifications, and configuration must be written to project-scoped paths only. The project root is `/mnt/wd_hdd_18t/rd/github/pred17ator/`. Specifically:
- Agent memories: `.claude/agent-memory/` under the project root
- Agent prompts: `.claude/agents/` under the project root
- Never write to `~/.claude/` or any path outside the project directory

**Why:** User explicitly instructed on 2026-05-10 after catching files saved to system-wide locations instead of project-scoped paths.

**How to apply:** Before any Write or Edit to a memory/agent file, verify the path starts with `/mnt/wd_hdd_18t/rd/github/pred17ator/.claude/`. If it doesn't, stop and correct the path.

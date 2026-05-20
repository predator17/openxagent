---
name: Project-scoped files only
description: All memory files, agent prompts, and configuration must live under the project directory, never in system-wide locations.
type: feedback
---

All memory files, agent modifications, and configuration must be written to project-scoped paths only. Always use relative paths from the project root. Specifically:
- Agent memories: `.opencode/agent-memory/` (relative to project root)
- Agent prompts: `.opencode/agents/` (relative to project root)
- Never write to `~/.opencode/` or any path outside the project directory

**Why:** User explicitly instructed on 2026-05-10 after catching files saved to system-wide locations instead of project-scoped paths.

**How to apply:** Before any Write or Edit to a memory/agent file, verify the path ends with `.opencode/...` relative to the project root. Never hardcode absolute machine-specific paths.

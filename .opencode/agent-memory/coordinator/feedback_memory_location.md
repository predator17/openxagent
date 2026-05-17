---
name: Always use project-level memory only
description: All memory files and AGENTS.md must be read from the current project's .opencode/ directory. Never rely on the global ~/.opencode/ memory.
type: feedback
---

**Rule:** Always read and write memory in the CURRENT PROJECT's `.opencode/` directory tree only:
- AGENTS.md: `.opencode/AGENTS.md` (canonical reference copy for agents)
- Agent memory: `.opencode/agent-memory/<agent-name>/`
- Agent prompts: `.opencode/agents/`
- Settings: `opencode.json`

**NEVER** read or write to the global `~/.opencode/.../memory/` directory. It is out of scope and should be ignored.

**Why:** The user established this rule on 2026-05-10. The global memory location was causing agents to miss project-specific rules and duplicate guidance.

**How to apply:** At the start of every session:
1. Read `.opencode/AGENTS.md` for binding rules
2. Read `.opencode/agents/coordinator.md` for your agent prompt
3. Read `.opencode/agent-memory/coordinator/` for your agent-specific memories
4. Never touch `~/.opencode/.../memory/`

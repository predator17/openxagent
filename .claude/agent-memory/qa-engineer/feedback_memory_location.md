---
name: Always use project-level memory only
description: All memory files and CLAUDE.md must be read from the current project's .claude/ directory. Never rely on the global ~/.claude/ memory.
type: feedback
---

**Rule:** Always read and write memory in the CURRENT PROJECT's `.claude/` directory tree only:
- CLAUDE.md: `.claude/CLAUDE.md` (canonical reference copy for agents)
- Agent memory: `.claude/agent-memory/<agent-name>/`
- Agent prompts: `.claude/agents/`
- Settings: `.claude/settings.json`

**NEVER** read or write to the global `~/.claude/projects/.../memory/` directory. It is out of scope and should be ignored.

**Why:** The user established this rule on 2026-05-10. The global memory location was causing agents to miss project-specific rules and duplicate guidance.

**How to apply:** At the start of every session:
1. Read `.claude/CLAUDE.md` for binding rules
2. Read `.claude/agents/qa-engineer.md` for your agent prompt
3. Read `.claude/agent-memory/qa-engineer/` for your agent-specific memories
4. Never touch `~/.claude/projects/.../memory/`

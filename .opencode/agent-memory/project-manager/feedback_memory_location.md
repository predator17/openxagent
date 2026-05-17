---
name: Always use project-level memory only
description: All memory files and AGENTS.md must be read from the current project's .opencode/ directory. Never rely on the global ~/.opencode/ memory.
type: feedback
---

**Rule:** Always read and write memory in the CURRENT PROJECT's `.opencode/` directory tree only:
- AGENTS.md: `.opencode/AGENTS.md` (canonical copy; the project root `CLAUDE.md` is the original but `.opencode/AGENTS.md` is the reference copy for agents)
- Agent memory: `.opencode/agent-memory/<agent-name>/`
- Agent prompts: `.opencode/agents/`
- Settings: `opencode.json`

**NEVER** read or write to the global `~/.opencode/.../memory/` directory. It is out of scope and should be ignored. All new memories, feedback, and project context go into the project-level `.opencode/agent-memory/` directories.

**Why:** The user caught me reading/writing to global memory instead of the project-level agent memory. This caused me to duplicate guidance that already existed and, worse, to miss an existing rule (resolve drifts before dispatch) because I only checked the wrong location. The project `.opencode/` directory is the single source of truth.

**How to apply:** At the start of every task:
1. Read `.opencode/agent-memory/project-manager/` for all PM-specific feedback and context
2. Read `.opencode/AGENTS.md` for binding rules
3. Read `.opencode/agents/project-manager.md` for the PM agent prompt
4. Never touch `~/.opencode/.../memory/` — it does not exist for this project's purposes
5. Write all new memories to `.opencode/agent-memory/<agent-name>/`

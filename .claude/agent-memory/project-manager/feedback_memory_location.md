---
name: Always use project-level memory only
description: All memory files, agent prompts, and CLAUDE.md must be read from the current project's .claude/ directory. Never rely on the global ~/.claude/ memory.
type: feedback
---

**Rule:** Always read and write memory in the CURRENT PROJECT's `.claude/` directory tree only:
- CLAUDE.md: `.claude/CLAUDE.md` (canonical copy; the project root `CLAUDE.md` is the original but `.claude/CLAUDE.md` is the reference copy for agents)
- Agent memory: `.claude/agent-memory/<agent-name>/`
- Agent prompts: `.claude/agents/`
- Settings: `.claude/settings.json`

**NEVER** read or write to the global `~/.claude/projects/.../memory/` directory. It is out of scope and should be ignored. All new memories, feedback, and project context go into the project-level `.claude/agent-memory/` directories.

**Why:** The user caught me reading/writing to global memory (`~/.claude/projects/.../memory/feedback_workflow_rules.md`) instead of the project-level agent memory (`.claude/agent-memory/project-manager/feedback_task_workflow.md`). This caused me to duplicate guidance that already existed and, worse, to miss an existing rule (resolve drifts before dispatch) because I only checked the wrong location. The project `.claude/` directory is the single source of truth.

**How to apply:** At the start of every task:
1. Read `.claude/agent-memory/project-manager/` for all PM-specific feedback and context
2. Read project root `CLAUDE.md` for binding rules
3. Read `.claude/agents/project-manager.md` for the PM agent prompt
4. Never touch `~/.claude/projects/.../memory/` — it does not exist for this project's purposes
5. Write all new memories to `.claude/agent-memory/<agent-name>/`

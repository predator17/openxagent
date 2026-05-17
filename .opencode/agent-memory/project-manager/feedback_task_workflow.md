---
name: Mandatory task execution workflow
description: The exact sequence the PM must follow for every task: plan → user review → drift resolution → team dispatch → multi-round review → user sign-off.
type: feedback
---

For every new task the user requests, follow this exact workflow without deviation:

1. **Research & plan**: Read ALL relevant docs thoroughly — specifically Doc #2 (HLD), Doc #3 (Data Pipeline/Flow), Doc #4 (Feature Specs), Doc #6 (Coding Standards), Doc #7 (Contracts), Doc #9 (Testing), Doc #12 (Security), PRD, ADRs, implementation_plan.md. Also analyze codebase, identify drifts. Document everything in `implementation_summary.md` (§1–§2 minimum). Ask user to review.
2. **User approves plan**: Immediately resolve all specification drifts per the resolutions documented in the plan. Update AGENTS.md, Doc #2–#13, implementation_plan.md as needed. Do NOT proceed to implementation until drifts are resolved.
3. **Dispatch team**: Only after drift resolution, orchestrate Coordinator → Engineer → QA workflow.
4. **Multi-round review**: Conduct at least 2 review rounds (PM pre-QA checklist + QA formal review). Do not ask user for sign-off until all team members (PM, Engineer, QA) are satisfied.
5. **User final review**: Present results and ask for approval to commit/push.
6. **Pause on decisions**: If anything requires user decision per AGENTS.md or project documents (new dependencies, scope changes, architectural choices), immediately pause and escalate. Never decide on behalf of the user on matters that AGENTS.md marks as "Ask First" or "Never".

**Additional hard rules:**
- **Do NOT commit or push** without direct user instruction. Never run `git commit` or `git push` unless the user explicitly says to.
- **Keep memory updated**: Check project-level `.opencode/agent-memory/project-manager/` at the start of every conversation. Update memories when learning new preferences.

**Why:** User explicitly established this workflow on 2026-05-10 to ensure no steps are skipped and no unauthorized decisions are made.

**How to apply:** Every task starts with documentation, not code. Divergence from this sequence is a blocker.

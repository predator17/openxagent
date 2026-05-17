---
name: Always dispatch through Coordinator
description: Never dispatch Engineer or QA directly. Always invoke Coordinator to orchestrate all team dispatches.
type: feedback
---

Always dispatch team work through the Coordinator agent. Never invoke Engineer or QA directly — the Coordinator handles scheduling, handoffs, and context management between agents.

**Why:** User reminded PM on 2026-05-10 that bypassing the Coordinator makes it "feel sad." The Coordinator is the team's orchestrator and must be used for all dispatches.

**How to apply:** When team dispatch is needed, invoke Coordinator with: task context, steps to execute, and which agent should handle each step. Coordinator manages the actual Engineer → QA → PM handoff.

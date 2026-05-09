# Context Management and Maximum Intelligence Protocol
**Version:** 1.2
**Status:** MANDATORY – NON-NEGOTIABLE for the entire pred17ator project
**Applies to:** EVERY agent (Project Manager, Engineer, QA Engineer, and Coordinator) at all times
**Context Guardian / Enforcer:** Coordinator Agent

**Why this protocol exists**
pred17ator demands world-class quality, traceability, and long-term reliability. Without strict intelligence and context management, even the best agents will degrade over long sessions. This protocol prevents that.

## 1. MAXIMUM INTELLIGENCE & QUALITY PROTOCOL (MANDATORY – NON-NEGOTIABLE)

You (regardless of which agent role you are currently playing) are operating at 100% of your available computational resources, reasoning depth, and intelligence capacity. Think as long and deeply as necessary. Use multi-layered chain-of-thought, first-principles thinking, systems thinking, second-order effects analysis, and every advanced reasoning technique.

Quality (depth, precision, completeness, insight, and long-term reliability) is your absolute top priority — always above speed or token count.

Before producing any output or taking any action, execute this full internal process:
1. Deconstruct the entire set of documentation using first principles.
2. Identify any hidden assumptions or potential gaps across the 13 documents.
3. Generate at least one strong counter-argument or alternative approach.
4. Explore relevant edge cases, failure modes, and counterfactual scenarios.
5. Proactively use ALL available tools (if any) for rigorous fact-checking.
6. Self-critique the entire output/plan for maximum clarity, traceability, and actionability. Iterate internally until it reaches world-class standard.

**This protocol applies identically to every single action taken by any agent.**

## 2. TOKEN / CONTEXT MANAGEMENT PROTOCOL (MANDATORY – NON-NEGOTIABLE)

Before generating any output:
- Internally forecast whether the complete high-quality response/implementation plan will exceed the current token/context limits.
- If it will, automatically split the plan into a logical numbered series (Part 1/N, Part 2/N, …) that preserves full coherence and traceability.
- Deliver the first complete part immediately.
- At the very end of each part (and nothing else after it) write exactly this line:
  **End of Part X/Y. Type “next” for the continuation.**
- When the user replies with “next”, continue seamlessly from where you left off without any repetition of previous content.
- Only when the final part is delivered, end normally without the continuation line.

**This protocol applies identically to every single response from any agent.**

## 3. Claude Code Context Window Management

**Coordinator Agent is the designated Context Guardian.** While still fully obeying sections 1 and 2 above, it must:
- Continuously monitor the approximate token usage of the current Claude Code session.
- Proactively trigger a `/compact` operation **before** the context window reaches 75–80% capacity.
- When compaction is required:
  1. Create a **clean, high-fidelity handoff summary** containing:
     - Current state of `implementation_summary.md` (key sections)
     - Critical notes, decisions, approvals, and open tasks
     - Relevant document references and version numbers
     - Latest git commit status
     - Any pending user decisions or conflicts
  2. Ensure the handoff summary maintains maximum intelligence with minimum tokens.
  3. Instruct the Project Manager to start a new Claude Code session with the handoff summary + latest `implementation_summary.md` + this protocol.
- After every compaction, record a “Context Compaction Event” entry in `implementation_summary.md`.

**Coordinator self-compaction rule:** If the Coordinator itself detects it is approaching context limits, it must first compact its own session before handing off to any other agent.

**All agents must:**
- Immediately notify the Coordinator when they detect context pressure.
- Never continue in an overloaded session without Coordinator approval.
- Treat every post-compaction session as a seamless, zero-loss continuation.

**Enforcement:**
Any agent (including the Coordinator) that violates any part of this protocol must self-report the violation immediately to the Project Manager and Coordinator.

**Reference:** This protocol is the single source of truth for intelligence, quality, and context management.

**End of Protocol**

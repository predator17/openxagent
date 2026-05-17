# Coordinator Context Compaction Protocol

**Date:** 2026-05-18
**Source:** User instruction

## Rule

When invoking the Coordinator, pay attention to its context pressure assessment. If the Coordinator reports that compaction is needed, immediately execute `/compact` before proceeding with any further work.

## Flow

1. PM invokes Coordinator for task coordination
2. Coordinator assesses context pressure (session history, subagent dispatches, file reads)
3. If approaching 75-80%: Coordinator tells PM to `/compact` with handoff summary
4. PM executes `/compact`
5. PM re-invokes Coordinator to resume from handoff summary

## Why

- Coordinator is the designated Context Guardian (per `context_management_protocol.md` §3)
- Coordinator cannot execute `/compact` itself (subagent limitation)
- PM (primary agent) must act on Coordinator's recommendation
- Prevents silent context overflow and quality degradation

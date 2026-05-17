---
name: Compact after every commit and push
description: Always ask Coordinator to trigger /compact after user approves commit and push to git.
type: feedback
---

After user approves commit and push, always ask the Coordinator to trigger `/compact` to free up context window. This is a mandatory step in the commit workflow: commit → push → coordinator triggers `/compact`.

**Why:** User explicitly requested this workflow on 2026-05-09. Context windows fill up during task execution (Engineer implementation + QA reviews). Compacting after each push ensures clean context for the next task.

**How to apply:** After `git push` succeeds, invoke Coordinator agent with instruction to trigger `/compact`.

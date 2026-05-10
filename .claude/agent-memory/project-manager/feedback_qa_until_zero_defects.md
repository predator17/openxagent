---
name: QA loops until zero defects
description: QA review rounds continue until QA finds zero findings of any severity — no fixed round count.
type: feedback
---

QA review loops have no fixed round count (not 2, not 3, not 5). QA must keep reviewing until it reports zero findings of any severity (HIGH, MEDIUM, LOW, INFO). Only then does the PM present to the user for sign-off.

**Why:** The user corrected the PM after TASK-008 for assuming 2 rounds was sufficient. Quality is the gate, not a round counter.

**How to apply:** After each QA round, if any findings exist (regardless of severity), fix them and dispatch QA again. Repeat until QA returns with zero findings. Then report to user.

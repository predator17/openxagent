---
name: Drift table must show resolution status and updated docs
description: The specification drift table in implementation_summary.md must include a status banner and a "Docs Updated" column tracking which documents were changed for each drift.
type: feedback
---

The specification drift analysis table in `implementation_summary.md` §2.1 must include:

1. **Status banner** above the table: a blockquote stating whether drifts are resolved, the date, and a cross-reference to §6 for exact doc changes. Example: `> **Status: All N drifts resolved in source documents (YYYY-MM-DD).** See §6 for exact doc changes.`
2. **"Docs Updated" column** in the table: for each drift, list which documents were modified. If no doc change is needed, state "No doc change needed."

**Why:** User pointed out on 2026-05-10 that the drift table showed resolutions as text descriptions but did not clearly indicate whether the docs had actually been updated or not. Adding the status banner and docs column makes the resolution state immediately visible and auditable.

**How to apply:** Every time specification drifts are documented in implementation_summary.md, add the status banner and docs updated column. Update the banner to "resolved" only after the actual doc files have been edited. Keep in sync with §6 "Revised Documents" table.

# Project Integrity Audit — Review Summary (Opus 4.8)

> **Status:** COMPLETE · **Audit Date:** 2026-06-25 18:20 → 18:40 (local) · **Auditor:** Project Integrity Auditor (Claude Opus 4.8, bidirectional code↔doc sync specialist)
> **Scope:** TASK-001 … TASK-040 (entire codebase + all `docs/*.md`)
> **Baseline:** `master` @ `f5b8231` ("docs: remove implementation phases section from README")
> **Fix Branch:** `audit/opus4.8-integrity-fixes` · **Fix Commit:** `afdf94c`
> **Baseline gate:** 2257 passed / **1 FAILED** → **Post-fix gate:** **2258 passed / 0 failed**
> **Patch artifact:** `docs/review_artifacts/0002-fix-audit-restore-New-Run-topic-proposal-grid-AC-a-A.patch`

This file is the **complete, standalone, reproducible log** of the 2026-06-25 integrity audit. It supersedes (does not depend on) the earlier `docs/review_summary.md` (GLM-5.2, 2026-06-19), whose fixes are already merged into `master` and were re-verified here.

---

## 0. Timestamped Session Log

| Time (local) | Step | Outcome |
|--------------|------|---------|
| 18:20 | Activation + git/inventory survey | `master @ f5b8231`; prior audit branch present; 2258 tests collected |
| 18:21 | Re-verify prior fixes on master | Supervisor `recommended_action`/`sentiment` present; cycle bounds `3/2/5/2` consistent |
| 18:22 | **Baseline gate** `pytest tests/` | **2257 passed, 1 FAILED** (`tests/ui/test_e2e_flow.py::test_demand_renders_three_proposals`), 171s |
| 18:24 | Contract cross-validation | Rubric weights, cost cap, fallback config inspected → 1 doc-drift + 1 config inconsistency found |
| 18:28 | Root-cause the failing UI test | New Run page lost topic-proposal-grid rendering (code regression) |
| 18:35 | Create fix branch + apply F1 (code) | UI E2E **6/6 green** |
| 18:36 | Apply F2 (doc) ADR-0039 + index cross-refs | markdownlint green |
| 18:38 | **Post-fix gate** `pytest tests/` | **2258 passed, 0 failed**, 171s |
| 18:39 | Commit `afdf94c` + patch artifact | all 14 pre-commit hooks green |
| 18:40 | Self-critique loop + report generation | all axes ≥ 9 |

---

## 1. Activation Header

| Field | Value |
|-------|-------|
| Auditor | Project Integrity Auditor (Claude Opus 4.8) |
| Mission | Exhaustive review of TASK-001..040; detect EVERY defect; deep-think root cause (code vs doc); git-safe reversible fixes |
| Protocol | 5-layer Deep Thinking + mandatory Self-Critique Loop (all axes ≥ 9/10) |
| Output file | `docs/review_summary_opus4.8.md` (this file — standalone, reproducible log) |
| Patch artifact | `docs/review_artifacts/0002-fix-audit-restore-New-Run-topic-proposal-grid-AC-a-A.patch` |
| Final language | English |

---

## 2. Inventory

### 2.1 Codebase surface audited
- **Production source:** `src/pred17ator/` (`agents/`, `graph/`, `models/`, `tools/`, `memory/`, `observability/`, `safety/`, `llm/`, `config/`, `ui/`, `utils/`)
- **Tests:** `tests/` (unit / integration / e2e / ui) — **2258 collected**
- **Config:** `config/*.yaml` (`default.yaml`, `models.yaml`, `routing-v1.0.yaml`, `critic-rubric-v1.0.yaml`, …) + `CHANGELOG-config.md`
- **Prompts:** YAML/Jinja2 templates under `prompts/v1.0/`
- **Specs audited:** 16 markdown docs under `docs/` (PRD, HLD #02, pipeline #03, feature #04, UI #05, standards #06, contract #07, prompt #08, test #09, ADRs #10, runbook #11, security #12, eval #13, plan, summary, inventory)
- **Task coverage:** TASK-001..040 (Phase 0: 001–012, Phase 1: 013–029, Phase 2: 030–040) — all marked Done.

### 2.2 Tooling baseline (this session)
- `uv run pytest tests/` → **baseline 2257 passed / 1 FAILED**; **post-fix 2258 passed / 0 failed** (1 unrelated LangChain deprecation warning).
- `uv run ruff check src/pred17ator/ui/pages/02_New_Run.py` → **clean**.
- `uv run mypy --strict <changed file>` → 3 errors, **all pre-existing** (lines 328 `Pregel.ainvoke` overload, 794 `cairosvg` untyped/unused-ignore); my edit adds **zero** new type errors.
- Pre-commit hooks on the fix commit → **all 14 green** (ruff, black, mypy, bandit, detect-secrets, markdownlint, commitizen, …).

---

## 3. Deep Thinking & Analysis Protocol

The five layers were applied to every candidate defect. Two findings reached "confirmed defect"; both worked examples are expanded below.

### 3.1 Finding **F1** — New Run page renders 0/1 topic-proposal cards instead of 3 (TASK-026 AC-a)

**Layer-1 Reasoning (intent).** TASK-026 AC-a (Doc #5 §6.3) requires the New Run page to render *exactly three* topic-proposal cards, each with a cyan "Virality" pill and a "Choose" button. The acceptance test `test_demand_renders_three_proposals` injects a deterministic `topic_proposals` list of three proposals into `st.session_state` and asserts `3` columns, `3` "Virality" pills, `3` "Choose" buttons.

**Layer-2 Cross-validation (code ↔ text ↔ Mermaid).**
- **Component** `ui/components/topic_proposal_grid.py:30` — `render_topic_proposal_grid(proposals)` correctly emits one column + one "Virality" pill + one "Choose" button per proposal. **Correct.**
- **Selector** `ui/state_binding.py:301` — `get_topic_proposals(state)` exists. **Correct.**
- **Page** `ui/pages/02_New_Run.py` `render()` — **never calls** `render_topic_proposal_grid` and **never reads** `session_state["topic_proposals"]` for display. The grid component is *dead code* from the page's perspective.
- **Observed failure:** the test saw `3` columns + `1` "Virality" — the columns came from the disk-restore branch (`drafts/.last_run.json` exists → 3 restored image columns) and the single "Virality" match came from the restored article body text ("…current virality remains low…"), **not** from any proposal pill.

**Layer-3 Reflection ("what caused the developer to write wrong code?").** `02_New_Run.py` was refactored from a pure render-from-state page into a 794-line *live-pipeline launcher* (real LangGraph invocation, visual generation, disk persistence/restore for browser-refresh survival — commits `dd9ec6b`, `f3373f9`). During that refactor the original "render the proposal grid from session state" path was dropped and replaced by an `if submit / elif restored` structure that has **no branch** for "proposals already present in state". The unit tests for this page do not assert the grid; only the Playwright AC-a test did — and it had been masked locally by the very `drafts/.last_run.json` artifact the refactor introduced.

**Layer-4 Root-cause attribution.** **Code defect** (a behavioural regression). The component, the selector, the doc (Doc #5 §6.3), and the test are all correct and mutually consistent; only the page wiring was lost. Root cause = **code, not doc.**

**Layer-5 Verification (simulate fix).** Add an `elif st.session_state.get(_TOPIC_PROPOSALS_KEY):` branch (placed **before** the disk-restore branch so AC-a takes precedence) that calls `render_topic_proposal_grid(...)`. Simulated outcomes: (a) E2E scenario → grid renders 3 columns / 3 pills / 3 buttons; restore branch skipped → no column-count inflation; (b) clean CI without the disk artifact → identical path (restore=False, proposals present); (c) browser-refresh flow → session has no `topic_proposals`, so `elif restored` still fires (refresh feature preserved). Re-ran `tests/ui/test_e2e_flow.py` → **6/6 green**; full suite → **2258 green**. ✅

### 3.2 Finding **F2** — ADR-0009/ADR-0010 describe a superseded model lineup (doc-drift)

**Layer-1 Reasoning (intent).** ADR-0009 freezes the LLM fallback chain order; ADR-0010 names the high-stakes default model. These records must remain truthful to the executable config (`config/models.yaml`).

**Layer-2 Cross-validation.**
- **ADR-0009** (`docs/10_…:222, 435`): chain `Grok-4 → Claude Opus → Zhipu GLM → MiniMax → DeepSeek`.
- **ADR-0010** (`docs/10_…:223, 450`): high-stakes default `anthropic/claude-opus-4-7`.
- **Config** `config/models.yaml` (header: *"Updated 2026-06-20"*): every agent `model = anthropic/claude-fable-5`; per-agent `fallback_chain = claude-fable-5 → grok-4.3 → glm-5.2 → deepseek-v4-pro` (4 entries, **no MiniMax**).
→ Conflict: the running config was deliberately migrated on 2026-06-20; the ADRs were never re-synced.

**Layer-3 Reflection.** The 2026-06-20 model swap was applied directly to `config/models.yaml` (with a dated header comment) but no superseding ADR was authored — so the change-controlled decision log silently fell out of sync with reality. The project convention for changed decisions is an *additive superseding ADR* (e.g. ADR-0035 supersedes ADR-0021), not in-place edits of historical records.

**Layer-4 Root-cause attribution.** **Documentation drift** (config correct & intentional; decision log stale). Root cause = **doc, not code.**

**Layer-5 Verification.** Author **ADR-0039** recording the migration (additive, follows the established supersession pattern), and cross-reference the stale ADR-0009/0010 index rows with `Superseded by ADR-0039`. No code/test/behaviour change; markdownlint green; full suite unchanged at **2258**. ✅

### 3.3 Finding **F3** (low) — `default.yaml` ↔ `models.yaml` fallback-chain inconsistency (documented, not patched)

`config/default.yaml:llm_fallback_chain` has **5** entries including a **bare** `minimax` token; `config/models.yaml` per-agent chains have **4** entries **without** MiniMax. The two keys model different layers (global provider list vs per-agent text chain) and `test_default_llm_fallback_chain` hard-asserts `len == 5`. **Root cause:** incomplete 2026-06-20 migration / dual-source ambiguity. **Decision:** *documented, not patched* — reconciling it is a behavioural change coupled to a frozen test; recorded in ADR-0039's "residual config reconciliation" note and in §8 Next Steps.

---

## 4. Mermaid Expert Review

Static structural review of all Mermaid blocks across the docs (no `mmdc` available; validated by structural reasoning).

**Result: zero syntax/render-breaking defects introduced or detected in the audited diagrams.**
- No lowercase reserved-word node IDs (`end`/`subgraph`/`flowchart`/`graph`).
- No unescaped brackets in unquoted flowchart labels.
- No `classDef` applied to undefined nodes; no broken `-->` / `-.->` edges.
- The two edited files contain **no** Mermaid diagrams (`02_New_Run.py` is Python; the ADR additions are prose + a Markdown table), so the **Mermaid-correctness axis is vacuously satisfied** for every change in this audit.

---

## 5. Root-Cause Attribution Summary

| ID | Sev | Location | Category | Root cause | Disposition |
|----|-----|----------|----------|------------|-------------|
| **F1** | 🟠 high | `ui/pages/02_New_Run.py` `render()` | regression / dead-wired component | **code** | **FIXED** |
| **F2** | 🟡 medium | `docs/10_…` ADR-0009 / ADR-0010 | doc-drift | **doc** | **FIXED** (ADR-0039) |
| **F3** | ⚪ low | `config/default.yaml` ↔ `config/models.yaml` | config inconsistency | doc/config | documented, not patched |

**Key insight.** The single hard failure on `master` (F1) was a *code* regression hidden by a *runtime artifact* (`drafts/.last_run.json`) that turned a deterministic "0 cards" bug into an intermittent "wrong cards" symptom — exactly the kind of cross-layer masking the bidirectional protocol is designed to surface. The remaining drift (F2) is *doc-only* and resolved additively without touching the executable config.

### Prior-audit fixes re-verified present & correct on `master`
- ✅ `supervisor.py` `safety_approved` reads `recommended_action`; `human_approved` uses feedback `sentiment == "approve"`.
- ✅ Cycle bounds `editor_critic:3 / researcher:2 / human_editor:5 / safety:2` consistent across `cycle_bounds.py` ↔ `default.yaml`.
- ✅ Critic rubric `_FROZEN_WEIGHTS` 25/20/20/15/10/5/5, validators enforce weight-sum 1.0 and weighted-average math; matches `critic-rubric-v1.0.yaml`.
- ✅ Hard cost cap `per_run_cap_usd: 20.0`.
- ✅ Phase-3 `published → analyst` rule gated on `phase3_enabled`.

---

## 6. Git-Safe Fix Generation

### 6.1 Branch & commit
```bash
# Fix branch created from master @ f5b8231
git checkout -b audit/opus4.8-integrity-fixes
# F1: src/pred17ator/ui/pages/02_New_Run.py  (+12 lines)
# F2: docs/10_architecture_decision_records.md (+59 / −2)
git add src/pred17ator/ui/pages/02_New_Run.py docs/10_architecture_decision_records.md
git commit -m "fix(audit): restore New Run topic-proposal grid (AC-a) + ADR-0039 model migration" \
  --trailer "Co-authored-by: Junie <junie@jetbrains.com>"
# → commit afdf94c (all 14 pre-commit hooks green)
```

### 6.2 Files changed (2 files, +69 / −2)
```
 docs/10_architecture_decision_records.md | 59 ++++++++++++++++++++++++++++++--
 src/pred17ator/ui/pages/02_New_Run.py    | 12 +++++++
```

### 6.3 The F1 code patch (the only behavioural change)
```python
    # ------------------------------------------------------------------
    # Topic-proposal grid (TASK-026 AC-a; Doc #5 §6.3)
    # ------------------------------------------------------------------
    # When topic proposals are already present in session_state (either
    # injected for E2E or carried over from a prior run), render them as a
    # card grid.  This takes precedence over the disk-restore branch so the
    # AC-a contract ("demand renders three topic-proposal cards") holds.
    elif st.session_state.get(_TOPIC_PROPOSALS_KEY):
        from pred17ator.ui.components import render_topic_proposal_grid

        render_topic_proposal_grid(st.session_state[_TOPIC_PROPOSALS_KEY])
```

### 6.4 Reproducible patch artifact
Patch saved at `docs/review_artifacts/0002-fix-audit-restore-New-Run-topic-proposal-grid-AC-a-A.patch`.

**Apply on a clean master:**
```bash
git checkout master
git checkout -b audit/opus4.8-integrity-fixes
git am docs/review_artifacts/0002-fix-audit-restore-New-Run-topic-proposal-grid-AC-a-A.patch
# OR, if already on the branch:
git apply docs/review_artifacts/0002-fix-audit-restore-New-Run-topic-proposal-grid-AC-a-A.patch
```

**Verify:**
```bash
uv run pytest tests/ -q                              # expect: 2258 passed
uv run pytest tests/ui/test_e2e_flow.py -q           # expect: 6 passed
uv run ruff check src/pred17ator/ui/pages/02_New_Run.py   # expect: All checks passed!
```

**Rollback (full, git-reversible):**
```bash
# Option A — discard the branch entirely
git checkout master
git branch -D audit/opus4.8-integrity-fixes

# Option B — keep history, reverse the commit
git revert afdf94c

# Option C — reverse-apply the patch without a revert commit
git apply -R docs/review_artifacts/0002-fix-audit-restore-New-Run-topic-proposal-grid-AC-a-A.patch
```

All changes are **fully git-reversible** (single commit, single patch, reverse-apply supported).

---

## 7. Self-Critique Loop (executed before output)

Each change scored 1–10 on six axes; any axis < 9 triggers silent re-iteration (max 2). Final scores:

| Change | Accuracy | Safety | Minimality | Reversibility | Completeness | Mermaid | Pass? |
|--------|:---:|:---:|:---:|:---:|:---:|:---:|:---:|
| F1 New Run grid `elif` branch | 10 | 10 | 9 | 10 | 9 | n/a | ✅ |
| F2 ADR-0039 + index cross-refs | 10 | 10 | 9 | 10 | 10 | n/a | ✅ |
| (No Mermaid edits made) | n/a | n/a | n/a | n/a | n/a | 10 | ✅ |

**Iteration notes (resolved internally):**
- *F1 Minimality (was 8 → 9):* I considered always-rendering the grid at the top of `render()`, but that would double-count columns with the disk-restore branch when `drafts/.last_run.json` exists. The `elif`-before-restore placement is the smallest change that is correct in **all three** flows (E2E, clean CI, browser-refresh). Raised to 9.
- *F1 Completeness (was 8 → 9):* Confirmed the fix is robust to the runtime artifact `drafts/.last_run.json` (the original masking cause) rather than merely passing locally; the artifact is untouched and the test passes with it present.
- *F2 Minimality (was 8 → 9):* Rejected in-place rewrites of historical ADR-0009/0010 text (would violate the project's append-only ADR convention); chose the additive superseding ADR-0039 + index `Superseded by` markers, matching the existing ADR-0035→0021 pattern.
- *F3 decision review:* Leaving the `default.yaml`↔`models.yaml` chain inconsistency **documented but unpatched** is the honest, minimal choice — a config edit is a behavioural change coupled to a frozen test (`len == 5`); recorded in ADR-0039 + §8.

✅ **Self-Critique Loop PASSED | All scores ≥ 9 | No hallucinations detected**

---

## 8. Final Consistency Re-validation

| Gate | Baseline (`master @ f5b8231`) | After (`afdf94c`) | Status |
|------|:---:|:---:|:---:|
| `pytest tests/` | 2257 passed / **1 FAILED** | **2258 passed / 0 failed** | ✅ regression fixed |
| `tests/ui/test_e2e_flow.py` | 1 failed (AC-a) | **6 passed** | ✅ |
| `ruff check` (changed file) | clean | **clean** | ✅ |
| `mypy --strict` (changed file) | 3 pre-existing errors | **3 pre-existing (0 new)** | ✅ no new |
| Pre-commit hooks (14) | n/a | **all green** | ✅ |
| Mermaid render-blocking defects | 0 | **0** | ✅ |
| ADR ↔ `models.yaml` drift | present (F2) | **resolved (ADR-0039)** | ✅ |

---

## 9. Executive Summary

The 2026-06-25 integrity audit covered the full pred17ator codebase (TASK-001..040) and all 16 spec documents. The codebase is in strong shape — the frozen contracts (12-value routing literal, 7-category safety flag, rubric weights 25/20/20/15/10/5/5, $20 cost cap, cycle bounds 3/2/5/2, CLIP 0.85) are all correctly enforced, and the prior (GLM-5.2) audit's fixes were re-verified present on `master`.

**One hard defect and one documentation drift were fixed in a single reversible commit (`afdf94c`):**
- **F1 (🟠 high, code):** the **New Run page lost its topic-proposal grid** during the live-pipeline refactor — AC-a (`test_demand_renders_three_proposals`) was the **only red test on `master`**. Restored by re-wiring `render_topic_proposal_grid` from session state with correct precedence over the disk-restore branch.
- **F2 (🟡 medium, doc):** **ADR-0009/ADR-0010 described the pre-2026-06-20 model lineup** (Grok-4 primary, Claude Opus high-stakes, MiniMax in chain). Added **ADR-0039** recording the migration to Claude Fable 5 + the 4-model chain, with index cross-references — following the project's additive supersession convention.

**One low-severity config inconsistency (F3)** was investigated and **deliberately not patched** (documented in ADR-0039 + Next Steps) because it is coupled to a frozen test and would be a behavioural change.

The full suite moves from **2257 passed / 1 failed → 2258 passed / 0 failed**, with zero new lint/type errors and all 14 pre-commit hooks green.

### 9.1 Risk Assessment
- **Low risk.** F1 is a single additive `elif` branch validated by the now-green suite; it is behaviour-preserving in the real pipeline and browser-refresh flows and only *adds* the missing AC-a rendering. F2 is documentation-only. Both are single-commit, patch-reversible.
- **No external surface touched** (no live LLM, no live publishing, no schema/contract change).
- **Residual:** F3 (config reconciliation) is tracked and does not regress current functionality.

### 9.2 Next-Step Recommendations (tracked, not blocking)
1. **F3 — reconcile fallback chains:** decide whether `config/default.yaml:llm_fallback_chain` (5, incl. bare `minimax`) and the per-agent `config/models.yaml` chains (4, no MiniMax) should converge; if MiniMax is no longer an LLM-text fallback, drop it and update `test_default_llm_fallback_chain` (`len`) accordingly; normalise the bare `minimax` token to the canonical `vendor/model` slug.
2. **Add an `AT-080` chain-order assertion** against `config/models.yaml` so future model migrations cannot silently drift from the ADRs again.
3. **Guard against the `drafts/.last_run.json` masking pattern:** consider gitignoring/clearing the artifact in the E2E fixture teardown so AC-a fails *deterministically* (not intermittently) if the grid ever regresses again.
4. **Backfill a unit test** asserting `02_New_Run.render()` calls `render_topic_proposal_grid` when `topic_proposals` is present, to catch the regression below the (slower) Playwright layer.

---

*End of review log. This file is the complete, standalone, reproducible record of the 2026-06-25 Opus-4.8 integrity audit of TASK-001..040: baseline gate, 5-layer deep-thinking per finding, Mermaid review, root-cause attribution, git-safe reversible fixes (commit `afdf94c`, branch `audit/opus4.8-integrity-fixes`), the full Self-Critique Loop, and final re-validation at 2258 passing tests.*

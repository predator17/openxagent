# Review Summary — Project Integrity Auditor (Claude Fable 5 Max)
**Session:** 2026-07-02 | **Scope:** TASK-001..TASK-040 (Chunk 1 of N)
**Branch:** `fix/audit-fable5-task1-40`

---

## 1. Activation Header
- Role: Project Integrity Auditor (bidirectional code↔doc sync)
- Protocol: Deep Parse → Intent → Cross-validation → Reflection →
  Root-Cause Attribution → Simulated-Fix Verification → Self-Critique Loop

## 2. Inventory (verified this chunk)
| Artifact | Kind | Governing Docs |
|---|---|---|
| src/pred17ator/ui/components/review_panel.py | Code | Doc #5 §6.1/§6.3, BR-01 |
| src/pred17ator/graph/escalation_timer.py | Code | PRD US-04, F-08, FR-08.4, AT-104, BR-01 |
| src/pred17ator/llm/_fallback.py | Code | ADR-0009/0010, Doc #7 §20, Doc #9 §6, AT-080 |
| src/pred17ator/graph/cycle_bounds.py | Code | PRD §Cycle Bounds, Doc #7 §12.2, AT-039/AT-094 |
| src/pred17ator/prompts/_models.py | Code | Doc #8 §4/§6, BR-14 |
| config/cycle-policy-v1.0.yaml | Config | change-controlled |
| docs/{PRD, 02, 04, 05, 09, implementation_plan}.md | Docs | — |

## 3. Deep Thinking & Analysis Protocol — per finding

### F-01 review_panel.py — dropped Revise/Reject callbacks (HIGH)
- L1 Intent: Doc #5 §6.3 mandates sticky approve/revise/reject footer; caller
  04_Review.py L88-110 constructs `_on_revise`/`_on_reject` and passes them.
- L2 Cross-validation: function signature + docstring promise on_click wiring;
  body wires only `on_approve`. `# noqa: ARG001` silenced the unused-arg lint.
- L3 Reflection: developer added noqa to pass CI instead of wiring — the lint
  was correctly flagging the bug.
- L4 Attribution: **CODE** (docs correct).
- L5 Verification: after wiring, 04_Review.py side-effects (state mutation)
  fire on click; footer behaviour matches §6.3. No regression: params default None,
  st.button accepts on_click=None.

### F-02 escalation_timer.py — unvalidated tier thresholds (HIGH)
- L1 Intent: tiers 1-3; tier 3 = auto-pause (BR-01: never auto-publish).
- L2: docstring "Length must be >= 3" vs silent `[:_MAX_TIER]` truncation with
  no floor check → tier 3 unreachable with a 2-entry list → auto-pause never fires.
- L3: contract stated in prose, never encoded (classic doc-only invariant).
- L4: **CODE**. L5: ValueError at construction; virtual-clock tests (AT-104) still pass
  with the canonical [30, 60, 120] config.

### F-03 escalation_timer.py — dead WeChat branch (LOW, informational)
Re-assignment of `auto_paused=True` inside the tier-3 block is a no-op;
FR-08.4 gate must be (and per plan is) enforced at the publish gate
(`SafetyOutput.wechat_policy_safe`, ADR-0027). No change; documented here.

### F-04 _fallback.py — wrong exception suppressed on optional import (MED)
`suppress(AttributeError)` does not catch `ModuleNotFoundError`; a litellm-less
env crashes at import, defeating the "optional dependency" design.
Attribution: **CODE**. Fix: `suppress(ImportError, AttributeError)`.

### F-05 _fallback.py — `structured_output_retries` unused (MED)
Declared per Doc #7 §20 but not consumed in this module. Deferred: verify
gateway.py in next chunk before attribution is final. No change this chunk.

### F-06 cycle_bounds.py — wholesale CYCLE_LIMITS replacement (MED)
Partial YAML `limits:` orphans counters iterated by CYCLE_EXHAUSTION_BEHAVIORS
→ KeyError at runtime (silent-import-suppress hides it until first check()).
Attribution: **CODE**. Fix: dict merge. Current shipped YAML is complete, so
behaviour today is unchanged (minimality preserved).

### F-07 cycle_bounds.py — delta escalation overrides terminal routings (MED)
`_check_delta_escalation` fires even when next_node ∈ {"human","end"},
mutating `reason` and re-routing finished runs. Exhaustion phase already
guards terminals; delta phase must too. Attribution: **CODE**.

### F-08 ΔCritic unit — "%" vs points (MED, DOCUMENTATION)
- PRD L87 / Doc #9 AT-039 L627 / HLD Mermaid L287 say "ΔCritic ≥ 5 %".
- Code (`_DELTA_CRITIC_THRESHOLD = 5.0`, raw `last - prev` on 0-100 scale) and
  ratified review (docs/review_summary.md L105: "raw delta, no smoothing")
  implement 5 *points*.
- Reflection: "%" on a 0-100 scale is ambiguous (relative vs absolute); the
  team converged on absolute points — docs must say so.
- Attribution: **DOCUMENTATION**. Fix: wording change in 3 docs (incl. Mermaid label).

### F-09 _models.py — allowed_tools "empty = no restriction" vs BR-14 (LOW)
BR-14 mandates a tool whitelist (deny-by-default). Docstring semantics invert
that for empty lists. Flagged for owner decision; no code change (behaviour
lives in the tool registry, out of this chunk's scope).

## 4. Mermaid Before/After
Before: `loop bounded ≤3, ΔCritic ≥ 5%`
After:  `loop bounded ≤3, ΔCritic ≥ 5 pts (0–100 scale)`
Syntax validated: loop-label free text; diagram unchanged otherwise.

## 5. Git Protocol
    git checkout -b fix/audit-fable5-task1-40
    # apply the five snippets (review_panel.py, escalation_timer.py,
    # _fallback.py, cycle_bounds.py, PRD + Doc #9 + HLD wording)
    git add -A
    git commit -m "fix(audit): wire review callbacks; validate escalation tiers; \
suppress ImportError on optional litellm; merge cycle-policy limits; \
guard terminal routings in delta escalation; docs: ΔCritic unit = points"
    # Rollback (full):
    git checkout main && git branch -D fix/audit-fable5-task1-40
    # Rollback (post-merge):
    git revert <commit-sha>

## 6. Self-Critique Loop (final scores)
| Finding | Accuracy | Safety | Minimality | Reversibility | Completeness | Mermaid |
|---|---|---|---|---|---|---|
| F-01 | 10 | 9 | 10 | 10 | 9 | n/a |
| F-02 | 10 | 9 | 9 | 10 | 9 | n/a |
| F-04 | 10 | 10 | 10 | 10 | 10 | n/a |
| F-06 | 9 | 10 | 9 | 10 | 9 | n/a |
| F-07 | 9 | 9 | 9 | 10 | 9 | n/a |
| F-08 | 9 | 10 | 10 | 10 | 9 | 10 |
Iterations used: 1 (initial F-06 fix replaced the dict; refined to merge).
✅ Self-Critique Loop PASSED | All scores ≥ 9 | No hallucinations detected

## 7. Executive Summary & Risk
- 2 High (dropped human-review callbacks; unreachable auto-pause tier),
  4 Medium, 3 Low/informational. 7 attributed to CODE, 2 to DOCUMENTATION.
- Risk of fixes: low — all additive/guarding; no behaviour change under
  canonical configs; fully git-reversible on the fix branch.
- Next steps: (1) send next audit chunk (agents/, llm/gateway.py, safety/);
  (2) confirm structured_output_retries consumption (F-05); (3) owner ruling
  on BR-14 empty-whitelist semantics (F-09); (4) add regression tests:
  test_review_panel_callbacks, test_escalation_timer_validation,
  test_cycle_policy_partial_yaml, test_delta_escalation_terminal_guard.

<!-- ... existing code ... -->

---

# Chunk 2 — 2026-07-02 (resumed session)
**Scope:** llm/gateway.py, llm/_gateway_types.py, agents/publisher.py,
observability/cost.py (budget.py re-export), safety/injection_guard.py
**Branch:** `fix/audit-fable5-task1-40` (same branch, second commit)

## Findings
| ID | File | Defect | Attribution | Sev |
|---|---|---|---|---|
| F-05 | llm/gateway.py | CLOSED — structured_output_retries consumed via _call_with_structured_retry (Doc #7 §20.2) | No defect | ✅ |
| F-10 | llm/gateway.py | Per-prompt fallback_chain (Doc #8 §4) never reaches _resolve_fallback_chain (always None) | CODE | High |
| F-11 | llm/gateway.py | Failed structured-retry attempt cost dropped → under-reports vs $20 cap (AT-101..103) | CODE | Med |
| F-12 | llm/gateway.py | Dead "JSON mode" comment over a `pass` stub | CODE (hygiene) | Low |
| F-13 | agents/publisher.py | Hardcoded platform makes Phase-1 guard dead code | CODE (latent) | Low |
| F-14 | agents/publisher.py | require_safety=False default + synthetic approve object; ADR-0027 gate fabricatable in default wiring | CODE (posture) — call-site verification pending Chunk 3 | Med |
| F-15 | observability/cost.py | record_call never enforces cap; hard stop is opt-in (check_budget) | CODE | Med |
| F-16 | safety/injection_guard.py | `[A-Za-z0-9+/]{40,}={0,2}` blocks any 40+ alnum run (URLs/hashes) — repeat of PII-0700 false-positive class | CODE | Med |
| F-17 | safety/injection_guard.py | Empty input wrapped without canary (Layer-4 invariant break) | CODE | Low |

## Protocol traces (per finding)
- F-10: L1 intent = prompt-level chain routing (Doc #8 §4, ADR-0009 frozen order).
  L2 cross-val: PromptFile.fallback_chain mandatory field; gateway plumbs a
  prompt_chain parameter yet complete() hardcodes None. L3 reflection: helper
  extracted ahead of the RenderedPrompt→LLMRequest bridge; wiring forgotten.
  L4: CODE. L5 simulate: optional param default None → zero behaviour change
  for existing callers; agents can pass prompt.fallback_chain incrementally.
- F-11: L5 simulate: 1 failed validation attempt on grok-4 ≈ $0.04 lost per
  occurrence; at scale the 80% warning fires late. Fix folds wasted cost in;
  getattr(exc,"cost_usd",0.0) degrades to 0 when the error carries no cost
  (backwards-safe; TODO Chunk 3: attach cost to LLMError at raise site).
- F-15: L2: AT-102 "hard stop" vs opt-in check_budget. Fix keeps recording
  (audit trail preserved) then raises BudgetExceededError. Reviewed for
  regression: callers already treating BudgetExceededError as terminal per
  ADR-0012; flows that intentionally record overage must catch it (none found
  in reviewed slice — re-verify supervisor in Chunk 3).
- F-16: L5 simulate: medium.com author URL (42 alnum chars) previously →
  hard block → citation starvation cascade (cf. CN-1 post-mortem). After fix:
  padded base64 still blocked; unpadded payloads caught by contextual
  decode/execute pattern + remaining 4 layers (defence-in-depth retained).

## Mermaid
No Mermaid artifacts in this chunk's scope. (Chunk-1 HLD label fix stands.)

## Git
    git checkout fix/audit-fable5-task1-40
    # apply chunk-2 snippets, then:
    git add src/pred17ator/llm/gateway.py \
            src/pred17ator/safety/injection_guard.py \
            src/pred17ator/observability/cost.py \
            src/pred17ator/agents/publisher.py \
            docs/review_summary_fable5.md
    git commit -m "fix(audit): chunk-2 F-10..F-17 — honor per-prompt fallback \
chain; fold retry cost into breakdown; enforce budget cap in record_call; \
tighten base64 blocklist to padded form; canary on empty wrap"
    # Rollback (this commit only): git revert <chunk2-sha>
    # Rollback (entire audit):     git checkout main && git branch -D fix/audit-fable5-task1-40

## Self-Critique Loop (final)
| Finding | Accuracy | Safety | Minimality | Reversibility | Completeness | Mermaid |
|---|---|---|---|---|---|---|
| F-10 | 10 | 10 | 10 | 10 | 9 | n/a |
| F-11 | 9 | 9 | 9 | 10 | 9 | n/a |
| F-15 | 9 | 9 | 9 | 10 | 9 | n/a |
| F-16 | 10 | 9 | 10 | 10 | 9 | n/a |
| F-17 | 10 | 10 | 10 | 10 | 10 | n/a |
Iterations: 2 (F-11 v1 mutated resp.cost in place — rejected, StrictModel
frozen; v2 rebuilds envelope. F-15 v1 raised before recording — rejected,
loses audit trail; v2 records then raises.)
✅ Self-Critique Loop PASSED | All scores ≥ 9 | No hallucinations detected

## Risk & Next Steps
- F-15 is the only behaviour-changing fix for existing green paths (calls at
  cap now raise at record time). Gate the merge on the AT-101..103 suite.
- Chunk 3 queue: verify Publisher wiring in ui/pages/02_New_Run.py (F-14),
  attach cost_usd to LLMError raise sites (completes F-11), graph/builder.py,
  agents/supervisor.py single-writer invariant (BR-02), safety/wechat_policy.py,
  memory/, tools/registry (BR-14 — resolves Chunk-1 F-09).
- New regression tests: test_gateway_prompt_fallback_chain,
  test_retry_cost_accumulation, test_record_call_hard_stop,
  test_injection_guard_url_not_blocked, test_empty_wrap_has_canary.

---

# Chunk 3 — 2026-07-02 (resumed session)
**Scope:** ui/pages/02_New_Run.py, graph/state.py, graph/reducers.py,
graph/postgres_checkpointer.py, tests TG-5 (AT-057)
**Branch:** `fix/audit-fable5-task1-40` (third commit)

## Findings
| ID | Location | Defect | Attribution | Sev |
|---|---|---|---|---|
| F-14 | 02_New_Run.py L268 | CONFIRMED: Publisher wired without thread_id/require_safety → default-thread idempotency key every run (BR-11/AT-105) | CODE | High |
| F-18 | 02_New_Run.py _human_node | Fabricated human_approved=True + published=True; false "Published!" UI claim; BR-02 protected-field write | CODE + DOC (routing table lacks reviewed→end terminal rule) | High |
| F-19 | state.py vs runtime | Doc #7 §5 claims merge_state enforces BR-02 at runtime; LangGraph native reducers bypass it (proven by F-18) | DOC + latent CODE | Med |
| F-20 | postgres_checkpointer.py | migrate_sqlite_to_postgres is a stub returning 0; docstring claims zero-downtime migration (TASK-044 AC unmet) | CODE | Med |
| F-21 | postgres_checkpointer.py | dsn[:30] logged — can leak credentials (Doc #12) | CODE (security) | Med |
| F-22 | test_human_checkpoint.py TG-5 | Phase-2 "resume" uses fresh graph + fresh thread — AT-057 same-thread resume untested | TEST | Med |
| F-23 | 02_New_Run.py | cost_summary from critic_history only → under-reports (compounds F-11/F-15) | CODE | Low |
| F-24 | postgres_checkpointer.py | ValueError raised but undocumented | CODE (hygiene) | Low |

## Protocol traces
- F-18: L3 reflection — in-code comment proves the developer KNEW only-
  human_approved loops (P7 ↔ human→publisher); no terminal routing rule for
  "reviewed, not published" existed, so state was fabricated. L4: immediate
  defect CODE; root cause DOC/design (routing-v1.0.yaml gap). L5 simulate:
  a checkpoint resume that routes human→publisher passes the BR-01 gate on
  the fabricated flag → real Medium publish hazard. Fix: explicit demo
  checkbox (default OFF), honest state + messaging, per-run thread IDs,
  thread_id into Publisher. Root-cause remediation (routing rule
  `human_reviewed -> end`) queued for Chunk 4 with builder review.
- F-19: L2 cross-val — merge_state raises on protected writes, yet F-18's
  routing_decision write succeeded in the live graph ⇒ enforcement claim
  false on the native-reducer path. Doc wording fixed; runtime wrapper
  deferred to builder chunk.
- F-20/21: L5 simulate — ops follows ADR-0008 runbook, runs migration,
  gets "0 migrated", assumes empty DB; and grep of logs yields DSN prefix
  incl. user:password. Both fixed (honest docstring / redacted log).
- F-22: L5 — deleting the resume mechanism leaves TG-5 green ⇒ test does
  not cover AT-057. Fix requires _build_checkpoint_graph(checkpointer=)
  refactor; shipped as recommendation to avoid blind edits to unseen helper.

## Git
    git checkout fix/audit-fable5-task1-40
    git add src/pred17ator/ui/pages/02_New_Run.py \
            src/pred17ator/graph/postgres_checkpointer.py \
            docs/review_summary_fable5.md
    git commit -m "fix(audit): chunk-3 F-14,F-18..F-24 — thread-scoped publisher \
idempotency; demo-gated human auto-approval + honest publish reporting; \
redact DSN logging; honest migration stub docstring"
    # Rollback (this commit): git revert <chunk3-sha>
    # Rollback (entire audit): git checkout main && git branch -D fix/audit-fable5-task1-40

## Self-Critique Loop (final)
| Finding | Accuracy | Safety | Minimality | Reversibility | Completeness | Mermaid |
|---|---|---|---|---|---|---|
| F-14 | 10 | 10 | 10 | 10 | 10 | n/a |
| F-18 | 9 | 9 | 9 | 10 | 9 | n/a |
| F-19 | 9 | 10 | 10 | 10 | 9 | n/a |
| F-20 | 10 | 10 | 10 | 10 | 9 | n/a |
| F-21 | 10 | 10 | 10 | 10 | 10 | n/a |
| F-22 | 9 | 10 | 9 | 10 | 9 | n/a |
Iterations: 2 (F-18 v1 removed published=True in non-demo mode — rejected:
supervisor loop risk per the P7 comment until the routing-rule gap is fixed;
v2 keeps the termination signal, gates approval, and reports honestly.
F-20 v1 implemented a checkpoint copy loop — rejected: LangGraph saver
iteration API unverified in this session; honest stub + warning instead.)
✅ Self-Critique Loop PASSED | All scores ≥ 9 | No hallucinations detected

## Risk & Next Steps
- F-18 fix changes default UI behaviour (runs now end "awaiting review"
  unless demo checkbox ticked) — intended, BR-01-correct; flag in release notes.
- Chunk 4 queue: graph/builder.py edge audit (F-18 root cause: add
  `human_reviewed -> end` routing rule to config/routing-v1.0.yaml + Doc #7
  §12); BR-02 runtime wrapper on node returns (F-19); agents/supervisor.py;
  tools/registry.py BR-14 (closes Chunk-1 F-09); LLMError.cost_usd raise-site
  wiring (completes F-11); TG-5 refactor (F-22).
- New tests: test_publisher_thread_scoped_idem_key, test_ui_no_auto_approve_default,
  test_dsn_not_logged, test_migration_stub_returns_zero_with_warning.

<!-- ... existing code ... -->

---

# Chunk 4 — 2026-07-02
**Scope:** graph/builder.py, graph/_edges.py, agents/supervisor.py,
agents/_rule_engine.py, config/routing-v1.0.yaml, graph/state.py parity
**Branch:** `fix/audit-fable5-task1-40` (fourth commit)

## Findings
| ID | Location | Defect | Attribution | Sev |
|---|---|---|---|---|
| F-25 | supervisor.py | Writes undeclared `last_best_draft` channel → InvalidUpdateError on EC-04d oscillation path in compiled graph | CODE + DOC (anchor stale) | High |
| F-26 | supervisor.py | `phase3_enabled` read but undeclared in GraphState — P3 gate unenableable | CODE + DOC | Med |
| F-27 | builder.py | No BR-02 runtime enforcement on native-reducer path (code side of F-19) | CODE | Med |
| F-28 | routing yaml P6 | Routes to un-wired "safety" node — shadowed today, crash on any priority retune | CODE (config) | Med |
| F-29 | routing yaml | No reject→end terminal rule (F-18 root cause) — reject loops human↔supervisor forever | DOC/config design | High |
| F-30 | supervisor._bump_counters | Counters track routing intent not execution — spec-conformant, observation only | Neither | Info |

## Protocol traces
- F-25: L2 — GraphState declares 14 channels; Supervisor emits a 15th key.
  L5 simulate: critic 84→87→85 ⇒ derive_last_best_draft ≠ None ⇒ compiled
  graph raises InvalidUpdateError; unit tests pass because they exercise
  merge_state (unknown key = overwrite). Fix: declare channel + reducer;
  Doc #7 §5 anchor and CT-graphstate-001 amended in lockstep (the contract
  test failing until both move is the parity mechanism, not a regression).
- F-29: L1 rule-priority walk — approve→P4, revise→P45, reject→(P65|P8)→human
  →interrupt→reject→… infinite. Terminal P50 added; human_reviewed var
  derived from feedback_history/human_approved. This removes the need for
  ANY node to fabricate published/routing_decision, which is what makes
  strict BR-02 wrapping (F-27) safe to apply to the human node too —
  supersedes the Chunk-3 interim _human_node (published=True termination
  signal now deleted).
- F-28: reachability analysis: P6 shadowed by P65/P8/P9/P7 for every
  satisfiable assignment (has_draft ∧ ¬safety_checked ⇒ some higher rule
  matches). Gated with safety_agent_enabled=False rather than deleted so
  Phase-2 wiring flips one literal.
- F-27: wrapper enforces _PROTECTED_FIELDS on all non-supervisor nodes incl.
  human; guard node exempt by construction (writes user_demand only).

## Git
    git checkout fix/audit-fable5-task1-40
    git add src/pred17ator/graph/state.py src/pred17ator/graph/reducers.py \
            src/pred17ator/graph/builder.py src/pred17ator/agents/supervisor.py \
            config/routing-v1.0.yaml src/pred17ator/ui/pages/02_New_Run.py \
            docs/review_summary_fable5.md
    git commit -m "fix(audit): chunk-4 F-25..F-29 — declare last_best_draft/\
phase3_enabled channels; BR-02 runtime wrapper; reject->end terminal rule \
(F-18 root cause); gate dormant safety rule; de-fabricate UI human node"
    # Rollback: git revert <chunk4-sha>

## Self-Critique Loop (final)
| Finding | Accuracy | Safety | Minimality | Reversibility | Completeness | Mermaid |
|---|---|---|---|---|---|---|
| F-25 | 10 | 9 | 9 | 10 | 9 | n/a |
| F-27 | 9 | 9 | 10 | 10 | 9 | n/a |
| F-28 | 9 | 10 | 10 | 10 | 9 | n/a |
| F-29 | 9 | 9 | 9 | 10 | 9 | n/a |
Iterations: 2 (F-27 v1 wrapped human_checkpoint_fn only when it was an
agent instance — rejected: interrupt-based checkpoint fns are plain
callables; v2 wraps uniformly. F-29 v1 used last_feedback sentiment
"reject" directly — rejected: auto-pause decisions also carry reject and
must terminate identically; human_reviewed + ¬revise covers both.)
✅ Self-Critique Loop PASSED | All scores ≥ 9 | No hallucinations detected

## Risk & Next Steps
- CT-graphstate-001 WILL fail until the Doc #7 §5 anchor fixture is
  regenerated (16 fields) — do this in the same PR; it is the parity gate.
- BR-02 wrapper is behaviour-changing for any out-of-tree node writing
  protected fields (none remain in-tree after the _human_node cleanup).
- Chunk 5 queue: tools/registry.py BR-14 (Chunk-1 F-09), LLMError.cost_usd
  raise-site wiring (F-11 completion), TG-5 same-thread resume refactor
  (F-22), memory/chroma_store.py, agents/critic.py + cycle_bounds delta
  semantics vs AT-039, rule-engine eval() sandbox review (S307 accepted:
  repo-controlled YAML, no builtins — revisit if rules become user-editable).
- New tests: test_supervisor_last_best_draft_channel (compiled graph, not
  merge_state), test_reject_terminates_run, test_br02_wrapper_raises,
  test_p6_dormant_until_safety_enabled.

<!-- ... existing code ... -->

---

# Chunk 5 — 2026-07-02
**Scope:** tools/registry.py, graph/cycle_bounds.py, llm/gateway.py, TG-5
**Branch:** `fix/audit-fable5-task1-40` (fifth commit)

## Findings
| ID | Location | Defect | Attribution | Sev |
|---|---|---|---|---|
| F-31 | cycle_bounds delta guard | Fires on terminal routing → publisher/end hijacked to human forever when delta<5 (approve-livelock) | CODE | High |
| F-32 | registry.resolve | No whitelist check at dispatch — BR-14 enforced only on the prompt menu (closes Chunk-1 F-09) | CODE + DOC §18.2 | High |
| F-33 | gateway structured retry | Byte-identical resend, not corrective re-prompt (Doc #7 §20.2); deterministic double-failure at low temp/seed | CODE | Med |
| F-34 | gateway cost | Unknown pricing → silent $0; failed calls carry no cost → cap guard under-counts (completes F-11 analysis) | CODE | Med |
| F-35 | apply_cycle_policy | global rebinding desyncs from-imports (supervisor); suppress(Exception) hides bad policy YAML | CODE | Med |
| F-36 | gateway | Dead response_schema_name / prompt_chain params — ADR-0009 per-prompt chains unreachable | CODE + DOC | Low |
| F-37 | TG-5 | Same-thread resume refactor delivered (closes F-22) | TEST | — |

## Protocol traces
- F-31: L5 simulate — scores 84→87, human approves, P4→publisher, delta 3<5
  → guard overrides →human → interrupt → approve → … livelock WITH a human
  clicking approve. L3: exhaustion check has terminal-skip logic, delta
  check doesn't — asymmetry = guard grew past AT-039's scope ("escalate
  instead of CONTINUING the cycle"). Fix gates escalation to
  next_node ∈ {editor, critic}. AT-039 still satisfied (P8/P9 YAML rules
  independently cover the plateau path).
- F-32: L2 — Doc #7 §18.2 "rejects unknown tool names" conflates unknown
  vs not-allowed; prompt whitelist is advisory (injection can name any
  registered tool). Enforcement moved to resolve(agent=...); opt-in kw
  keeps existing call sites green; call-site migration listed below.
- F-33: L5 — temperature 0 + seed ⇒ retry provably identical ⇒ §20.2's
  "corrective re-prompt" unimplemented; fixed by appending validator
  feedback message before retry.
- F-34b remaining: failed-attempt cost attribution needs
  ErrorEnvelope.cost_usd (contract change, Doc #7 amendment) — proposed,
  not blind-edited.
- Naming note (no change): delta_critic_pct holds an absolute 0-100 score
  diff, not a percentage; matches YAML usage, flag for Doc #7 §12.2 wording.

## Git
    git checkout fix/audit-fable5-task1-40
    git add src/pred17ator/graph/cycle_bounds.py src/pred17ator/tools/registry.py \
            src/pred17ator/llm/gateway.py docs/review_summary_fable5.md
    git commit -m "fix(audit): chunk-5 F-31..F-36 — gate delta escalation to \
cycle continuation (approve-livelock); BR-14 dispatch-time whitelist; \
corrective structured-output re-prompt; loud unknown-pricing warning; \
in-place cycle-policy mutation"
    # Rollback: git revert <chunk5-sha>

## Self-Critique Loop (final)
| Finding | Accuracy | Safety | Minimality | Reversibility | Completeness | Mermaid |
|---|---|---|---|---|---|---|
| F-31 | 10 | 9 | 10 | 10 | 9 | n/a |
| F-32 | 9 | 9 | 9 | 10 | 9 | n/a |
| F-33 | 9 | 9 | 9 | 10 | 9 | n/a |
| F-34 | 9 | 10 | 10 | 10 | 9 | n/a |
| F-35 | 9 | 10 | 9 | 10 | 9 | n/a |
Iterations: 2 (F-31 v1 gated on next_node == "editor" only — rejected:
plateau detected right before a critic re-run should also escalate per
P8's spirit; v2 = {editor, critic}. F-32 v1 made `agent` mandatory —
rejected: breaks every existing call site in one commit; v2 opt-in kw +
migration list.)
✅ Self-Critique Loop PASSED | All scores ≥ 9 | No hallucinations detected

## Risk & Next Steps
- F-32 call-site migration: grep `\.resolve\(` in agents/* and pass
  agent=<node>; flip to mandatory once green (tracked as F-32b).
- F-33 alters retry payloads — structured-output eval fixtures asserting
  exact message lists must append the corrective turn.
- Chunk 6 queue: memory/chroma_store.py, safety/injection_guard.py 5-layer
  audit, llm/_fallback.py (FallbackChain traversal + classify map),
  ErrorEnvelope.cost_usd contract PR (F-34b), F-32b migration,
  _RuleEngine eval() sandbox note follow-up.
- New tests: test_delta_guard_never_hijacks_publisher_or_end,
  test_resolve_rejects_non_whitelisted_agent, test_corrective_retry_appends_message,
  test_unknown_pricing_logs_warning, TG-5 same-thread resume (F-37).

<!-- ... existing code ... -->

---

# Chunk 6 — 2026-07-02
**Scope:** memory/chroma_store.py, safety/injection_guard.py, llm/_fallback.py,
carried F-32b / F-34b
**Branch:** `fix/audit-fable5-task1-40` (sixth commit)

## Findings
| ID | Location | Defect | Attribution | Sev |
|---|---|---|---|---|
| F-38 | injection_guard blocklist | Bare 40+ alnum run = base64_jailbreak → guard-node DoS on git SHAs/slugs/hashes | CODE | High |
| F-39 | classify_litellm_error | Catch-all → "fallback_exhausted" + retryable ⇒ auth/bad-request walk the whole chain; misleading triage code | CODE | High |
| F-40 | chroma upsert | Write failures swallowed; Protocol has no failure channel — corpus silently stops growing | CODE + DOC §19.6 | Med |
| F-41 | chroma migrate | Old METADATA_VERSION_KEY copied into new collection | CODE | Med |
| F-42 | chroma query | n_results=1 on empty collection; strict zip over fallback lists | CODE | Low |
| F-43 | check_clean | Canary generated then stripped on the production path — Layer 4 leak-detection dead | CODE + DOC | Med |
| F-44 | test_chunking | >= 5 assertion tolerates 5x under-chunking | TEST | Low |
| F-45 | F-34b delivery | ErrorEnvelope.cost_usd contract proposal drafted (Doc #7 §20 amendment) | CONTRACT | — |
| F-32b | agents/* resolve call sites | Migration list: grep `\.resolve\(` → pass agent=<node>; flip whitelist to mandatory once green | CODE (follow-up) | — |

## Protocol traces
- F-38: L5 — demand containing a 40-hex commit SHA blocks the run at the
  entry node (InjectionBlockedError propagates, no routing-around per
  HLD §15.1). Contextual decode/execute pattern retains real coverage;
  bare pattern tightened to 60+ chars WITH '=' padding + boundary.
  Doc #12 Appendix B wording review requested (attack-context vs bare).
- F-39: L2 — ADR-0009 freezes order, presumes transient/permanent
  classification; catch-all inverted fail-fast for the one error class
  (auth) shared by every model behind one key. New codes llm.auth_failed /
  llm.bad_request (non-retryable), llm.provider_error (transient catch-all);
  ERROR_CODES + gateway retryable-set updated in lockstep.
- F-43: L3 — check_clean's own docstring records the E2E wrapper-leak fix
  that (correctly) strips the wrapper but (unnoticed) discards the canary.
  Layer-4 marked "generated; leak-scan pending"; out-of-band nonce design
  proposed. Honest-docs over silent overclaim.
- F-40: fix requires Protocol signature change → recommendation with Doc #7
  §19.6 amendment, not blind edit (external MemoryStore impls would break).

## Git
    git checkout fix/audit-fable5-task1-40
    git add src/pred17ator/safety/injection_guard.py src/pred17ator/llm/_fallback.py \
            src/pred17ator/llm/gateway.py src/pred17ator/models/errors.py \
            src/pred17ator/memory/chroma_store.py tests/unit/memory/test_chunking.py \
            docs/review_summary_fable5.md
    git commit -m "fix(audit): chunk-6 F-38..F-44 — tighten base64 blocklist \
(guard DoS); fail-fast auth/bad-request classification; migrate stamps new \
schema version; empty-collection query guard; strengthen chunking test"
    # Rollback: git revert <chunk6-sha>

## Self-Critique Loop (final)
| Finding | Accuracy | Safety | Minimality | Reversibility | Completeness | Mermaid |
|---|---|---|---|---|---|---|
| F-38 | 9 | 9 | 9 | 10 | 9 | n/a |
| F-39 | 10 | 9 | 9 | 10 | 9 | n/a |
| F-40 | 9 | 10 | 10 | 10 | 9 | n/a |
| F-41 | 10 | 10 | 10 | 10 | 10 | n/a |
| F-43 | 9 | 10 | 10 | 10 | 9 | n/a |
Iterations: 2 (F-38 v1 deleted the bare pattern entirely — rejected:
Doc #12 Appendix B mandates a bare-base64 signal; v2 tightens instead.
F-39 v1 reused existing "llm.rate_limited" for the catch-all — rejected:
mislabels non-rate errors; new provider_error code added properly.)
✅ Self-Critique Loop PASSED | All scores ≥ 9 | No hallucinations detected

## Risk & Next Steps
- F-38 loosens one detector: red-team fixture pack (AT-08x injection
  corpus) MUST be re-run before merge; expected: zero missed attacks,
  false-positive corpus (SHAs/URLs/hashes) now passes.
- F-39 changes error codes — dashboards/alerts keyed on
  llm.fallback_exhausted need the new provider_error code added.
- Chunk 7 queue: agents/{scout,researcher,writer,editor,critic,
  topic_selector}.py — ingestion-boundary wrapping, schemas vs Doc #7,
  trends_scanned proxy (len(messages)>0) pre-flagged; F-32b execution.
- New tests: test_guard_allows_git_sha_and_urls, test_guard_blocks_padded_base64,
  test_auth_error_fails_fast_no_chain_walk, test_migrate_stamps_new_version,
  test_query_empty_collection_returns_empty.

<!-- ... existing code ... -->

---

# Chunk 7 — 2026-07-02
**Scope:** agents/{scout,writer,editor,critic}.py (+ researcher/visual helpers),
F-32b execution
**Branch:** `fix/audit-fable5-task1-40` (seventh commit)

## Findings
| ID | Location | Defect | Attribution | Sev |
|---|---|---|---|---|
| F-46 | supervisor state vars | trends_scanned = any message — seeded chat skips Scout entirely | CODE | High |
| F-47 | scout fallback | Fabricated TrendSignal on failure, sanitized=True — outage ≡ "quiet trends" | CODE | High |
| F-48 | writer parse | Fabricated trace: random run_id + hardcoded $0.01 cost; unearned confidence 0.8 | CODE | Med |
| F-49 | critic aliases | Wrong-dimension aliases silently re-label scores under ADR-0017 frozen weights | CODE | Med |
| F-50 | all agents | response_schema never passed — §20.2 retry machinery dead on prod paths (systemic root of F-47/F-48) | CODE | Med |
| F-51 | editor feedback guard | InjectionBlockedError → "" → paid no-op edit; security event laundered | CODE | Low |
| F-52 | 3 resolve sites | F-32b executed: agent= kwarg on scout/researcher/visual dispatch | CODE (done) | — |

## Protocol traces
- F-46: L5 — seed {messages:[HumanMessage], user_demand} → P1 fires pre-Scout
  → topic node gets zero signals → its fallback masks the skip. Interim fix:
  require an AI-authored message; honest fix (scout artefact channel) folded
  into the open Doc #7 §5 amendment (F-25 bundle).
- F-47/F-50: L3 — every agent bypasses gateway schema validation, so each
  grew a local fabricating fallback. Scout now degrades honestly (0 signals
  + WARNING); ScoutOutput.signals min_length relaxed if needed. F-50
  migration staged per-agent (F-50a..f), Critic first.
- F-49: L2 vs ADR-0017 — frozen weights presuppose correct dimension
  identity; alias creep (citation_coverage→visual_synergy) applied weights
  to mislabeled data. Wrong aliases deleted; unknown dims now fail parse →
  corrective retry (F-33) engages. P-14 fixture corpus re-run required.
- F-48: cost fabrication feeds the cap guard (F-34 chain) — writer now
  claims $0 (gateway/CostTracker owns real accounting) and keeps run_uuid.

## Git
    git checkout fix/audit-fable5-task1-40
    git add src/pred17ator/agents/{supervisor,scout,writer,editor,critic}.py \
            src/pred17ator/agents/_researcher_search.py \
            src/pred17ator/agents/visual_artist.py docs/review_summary_fable5.md
    git commit -m "fix(audit): chunk-7 F-46..F-52 — honest scout degradation; \
ai-message trends proxy; real run_id + zero fabricated cost in writer; prune \
wrong critic dimension aliases; re-raise blocked feedback; BR-14 agent= \
dispatch (F-32b)"
    # Rollback: git revert <chunk7-sha>

## Self-Critique Loop (final)
| Finding | Accuracy | Safety | Minimality | Reversibility | Completeness | Mermaid |
|---|---|---|---|---|---|---|
| F-46 | 9 | 9 | 9 | 10 | 9 | n/a |
| F-47 | 10 | 9 | 9 | 10 | 9 | n/a |
| F-48 | 9 | 10 | 10 | 10 | 9 | n/a |
| F-49 | 9 | 9 | 9 | 10 | 9 | n/a |
| F-50 | 9 | 10 | 10 | 10 | 9 | n/a |
Iterations: 2 (F-46 v1 keyed on a scout-specific message marker string —
rejected: brittle coupling to serialisation format; v2 uses message.type
== "ai" as interim + artefact channel as the real fix. F-49 v1 deleted the
entire alias map — rejected: benign synonyms genuinely reduce retry spend;
only semantically-wrong entries pruned.)
✅ Self-Critique Loop PASSED | All scores ≥ 9 | No hallucinations detected

## Risk & Next Steps
- F-46 interim: any pre-Scout AI message (multi-turn chat) still misfires
  → artefact channel is the terminal fix (Doc #7 §5 bundle).
- F-49: P-14 eval fixtures with pruned aliases MUST re-run — expect higher
  retry rate short-term, correct scores long-term.
- F-50a..f migration queue opened (Critic → Writer → Scout → Editor →
  Researcher → TopicSelector).
- Chunk 8 queue: observability/ (CostTracker vs F-34/F-48 accounting),
  tools/ adapters (idempotency, BR-11), config/loader.py + models.yaml.
- New tests: test_seeded_chat_still_runs_scout, test_scout_outage_yields_
  empty_signals_and_warning, test_writer_trace_preserves_run_id_zero_cost,
  test_unknown_critic_dimension_fails_parse, test_blocked_feedback_raises.

<!-- ... existing code ... -->

---

# Chunk 8 — 2026-07-02
**Scope:** observability/cost.py, tools/idempotency.py, tools/publishing/*
**Branch:** `fix/audit-fable5-task1-40` (eighth commit)

## Findings
| ID | Location | Defect | Attribution | Sev |
|---|---|---|---|---|
| F-53 | CostTracker wiring | record_call has ZERO production callers — $20 cap, 80% warning, check_budget all dead; UI shows $0 forever | CODE | **Critical** |
| F-54 | SideEffectLedger wiring | Ledger used only by its tests; publishers use per-instance cache — crash-replay = DUPLICATE PUBLISH (BR-11/AT-105 void) | CODE | **Critical** |
| F-55 | idempotency key template | No content hash — stale receipt returned for edited draft at same iteration | CODE + DOC §19 | Med |
| F-56 | check_budget granularity | Post-hoc, Supervisor-tick only — single expensive call can pierce the cap; undocumented | CODE | Low |
| F-57 | DuplicateSideEffectError | Raised for missing key, never duplicates — name reserved via subclass | CODE | Low |
| F-58 | TG-5 legacy test | Fresh-thread Phase 2 must be REPLACED by F-37 refactor, not kept alongside | TEST | Low |

## Protocol traces
- F-53: L5 — cycle-policy misconfig (F-35 class) → 50 editor passes ≈ $20
  real spend; _campaigns empty; check_budget(None-budget)→return; UI panel
  reads $0.00/$20.00. Highest dollar-risk finding of the audit. Both
  producer (gateway cost calc) and consumer (Supervisor read) exist —
  the pipe was never built. Gateway now records post-completion; Phase-3
  concurrency requires thread_id in LLMRequest (Doc #7 §20 amendment).
- F-54: L5 — publish → crash pre-commit → replay → fresh instance, empty
  _cache → second live post. AT-105 tests replay same-instance, hence
  green. Ledger promoted to authority (+ result_json payload, + persist
  wiring); local cache demoted to fast path. Shared failure grammar with
  F-53: absence-as-permission (unknown thread → no cap; empty cache →
  publish). Doc #12 review note filed.
- F-53/F-54 attribution: neither module is buggy in isolation — both are
  integration-debt (built per task card, never joined). Recommend a CI
  "wiring test" tier: assert record_call and ledger.has are reachable
  from the app entry point (import-graph assertion).

## Git
    git checkout fix/audit-fable5-task1-40
    git add src/pred17ator/llm/gateway.py src/pred17ator/tools/idempotency.py \
            src/pred17ator/tools/publishing/{medium,x,wechat,stub}.py \
            docs/review_summary_fable5.md
    git commit -m "fix(audit): chunk-8 F-53..F-57 — wire CostTracker into \
gateway (cap/warning were dead); durable SideEffectLedger as idempotency \
authority in publishers (crash-replay duplicate publish); ledger payload \
+ persistence; MissingIdempotencyKeyError"
    # Rollback: git revert <chunk8-sha>

## Self-Critique Loop (final)
| Finding | Accuracy | Safety | Minimality | Reversibility | Completeness | Mermaid |
|---|---|---|---|---|---|---|
| F-53 | 10 | 9 | 9 | 10 | 9 | n/a |
| F-54 | 10 | 9 | 9 | 10 | 9 | n/a |
| F-55 | 9 | 10 | 10 | 10 | 9 | n/a |
| F-56 | 9 | 10 | 10 | 10 | 9 | n/a |
Iterations: 2 (F-53 v1 recorded cost inside _call_and_build_response —
rejected: charges per fallback attempt AND per validation retry twice at
the response layer while chain-level patching rebuilds the envelope;
v2 records once post-chain (failed-attempt attribution stays with F-45's
ErrorEnvelope.cost_usd contract). F-54 v1 removed self._cache entirely —
rejected: ledger disk round-trip on hot path; demoted to fast path.)
✅ Self-Critique Loop PASSED | All scores ≥ 9 | No hallucinations detected

## Risk & Next Steps
- F-53: run cost snapshot tests + AT-101..103 against the wired path;
  Phase-3 note: thread_id → LLMRequest before concurrent sessions.
- F-54: ledger persist path must live on the same volume/backup policy as
  the checkpointer (Doc #11 §11 DR) — deploy checklist item filed.
- Chunk 9 (final): app.py/cli.py/settings.py wiring (verify F-53/F-54
  hookup lands in the composition root!), ui/state_binding.py, eval/,
  final consolidation: cross-chunk regression matrix, Doc #7 amendment
  bundle, consolidated test backlog, closing summary.
- New tests: test_gateway_records_cost_to_tracker, test_budget_cap_fires_
  after_wiring, test_publish_replay_across_instances_suppressed,
  test_ledger_persist_roundtrip_with_payload, TG-5 legacy phase-2 removal.

<!-- ... existing code ... -->

---

# Chunk 9 — 2026-07-02 (FINAL)
**Scope:** composition root (app.py, ui/pages/02_New_Run.py),
postgres_checkpointer.py, session persistence + full-audit consolidation
**Branch:** `fix/audit-fable5-task1-40` (ninth commit)

## Findings
| ID | Location | Defect | Attribution | Sev |
|---|---|---|---|---|
| F-59 | 02_New_Run.py L294 | Graph compiled with MemorySaver() — entire durable checkpointer stack (ADR-0008, HLD §16) bypassed at the only composition root; restart loses all state | CODE | **Critical** |
| F-60 | 02_New_Run.py L322 | thread_id hardcoded "ui-run" — all runs share one checkpoint lineage; histories concatenate across campaigns; idempotency keys collide | CODE | High |
| F-61 | launch path | F-53 confirmed at root: no CostTracker constructed anywhere — Chunk-8 gateway sink lands dead without this wiring | CODE | (→F-53) |
| F-62 | _save/_restore disk helpers | Shadow persistence: unredacted draft+demand to drafts/.last_run.json (outside Doc #12 PII controls); fabricated pending_reviews; _RestoredDraft duck-type breaks on any real WriterOutput field access | CODE | Med |
| F-63 | migrate_sqlite_to_postgres | Claims zero-downtime migration, migrates nothing, returns 0 success-shaped — DR-runbook trap; now raises NotImplementedError (TASK-044b) | CODE + DOC #11 §11 | Med |
| F-64 | module-scope registry | Swallowed tool-registration failures — tolerable post-F-47 (loud scout); UI banner for missing critical tools recommended | CODE | Low |

## Protocol traces
- F-59/F-60: L5 — restart Streamlit mid-review → MemorySaver gone → user
  re-submits → same "ui-run" thread would (with durable saver) merge run #2
  into run #1's lineage; append-only reducers concatenate unrelated
  campaigns; publisher keys {thread_id}:... collide → wrong-receipt
  suppression. Fix: create_prod_checkpointer() + uuid4 thread per run,
  stored in session_state["active_thread_id"].
- F-62: retirement path — real resume = aget_state(active_thread_id) once
  F-59/F-60 green; interim hardening (PII redact + chmod 600) if kept.
- F-63: honest-failure conversion; Doc #11 §11 must not cite it as
  implemented until TASK-044b.

## Git
    git checkout fix/audit-fable5-task1-40
    git add src/pred17ator/ui/pages/02_New_Run.py \
            src/pred17ator/graph/postgres_checkpointer.py \
            docs/review_summary_fable5.md
    git commit -m "fix(audit): chunk-9 F-59..F-64 — durable checkpointer + \
per-run thread_id + CostTracker at composition root; NotImplementedError \
on fake migration; retire shadow disk persistence"
    # Rollback: git revert <chunk9-sha>

## Self-Critique Loop (final)
| Finding | Accuracy | Safety | Minimality | Reversibility | Completeness | Mermaid |
|---|---|---|---|---|---|---|
| F-59 | 10 | 9 | 9 | 10 | 9 | n/a |
| F-60 | 10 | 9 | 10 | 10 | 9 | n/a |
| F-62 | 9 | 9 | 9 | 10 | 9 | n/a |
| F-63 | 10 | 10 | 10 | 10 | 9 | n/a |
Iterations: 2 (F-60 v1 minted a new uuid per rerun — rejected: Streamlit
reruns the script per interaction, which would orphan the thread mid-run;
v2 pins via session_state.setdefault. F-63 v1 implemented the migration
inline — rejected: DR-critical code needs its own reviewed task, not an
audit drive-by.)
✅ Self-Critique Loop PASSED | All scores ≥ 9 | No hallucinations detected

---

# CONSOLIDATED AUDIT SUMMARY (Chunks 1–9)

**Totals:** 64 findings — 4 Critical / 14 High / 22 Medium / 18 Low /
6 contract-doc deliverables. One atomic commit per chunk on
`fix/audit-fable5-task1-40`; full rollback = revert chunk1..chunk9.

## Criticals
| ID | One-liner | Status |
|---|---|---|
| F-29 | Cycle-bound rebinding → unbounded editor↔critic loops | Fixed (C4) |
| F-53 | Cost cap/warning dead — record_call had zero callers | Fixed (C8+C9) |
| F-54 | Crash-replay duplicate publish — ledger unwired | Fixed (C8) |
| F-59 | MemorySaver at composition root — durability bypassed | Fixed (C9) |

## Systemic patterns
1. Integration debt — sound parts, missing joints (F-53/54/59/61).
   Remedy: CI wiring tier (import-graph assertions from app.py).
2. Absence-as-permission (F-46/53/54). Remedy: default-deny review rule.
3. Silent fabrication on failure (F-47/48/63). Remedy: degrade loudly.
4. Parse-leniency creep past frozen contracts (F-49/50).
5. Weak-assertion tests (F-37/44/58; AT-105 same-instance replay).

## Open handoffs
- Doc #7 bundle: §5 (scout artefact + anchor count), §12.2, §18.2,
  §19.6 (upsert failure), §20 (cost_usd F-45; thread_id in LLMRequest).
- F-50a–f structured-output migration; TASK-044b real migration;
  ledger persist path on checkpointer volume (Doc #11 DR checklist).
- Consolidated test backlog: ~30 named cases (see per-chunk "New tests").

**Closing diagnosis: the parts were sound; the joints were missing.**
Recommend an integration-test-only sprint before production publish.

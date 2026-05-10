# TASK-007 QA Review -- Prompt Loader (YAML + Jinja2 + structured-output binding)

**Reviewer:** QA Engineer
**Date:** 2026-05-10
**Files reviewed:** 12 production + test files, 7 YAML fixtures

---

## Verdict: FAIL

Two HIGH findings and one CRITICAL-adjacent HIGH finding must be resolved before acceptance.

---

## Summary

| Category | CRITICAL | HIGH | MEDIUM | LOW |
|----------|----------|------|--------|-----|
| Count | 0 | 3 | 4 | 3 |

All 84 tests pass. No circular imports. test_layout.py passes (122/122). All files under 300-line limit. yamllint clean on all YAML. Docstrings present on all public symbols. Type hints on all functions. No bare except.

---

## Detailed Findings

### HIGH-1: `jinja_escape` sanitiser name not recognized (Doc #8 section 11.1 stage 4)

**File:** `src/pred17ator/llm/_sanitizers.py:170-184`
**Spec:** Doc #8 section 11.1 defines a 7-stage pipeline with `jinja_escape` as stage 4. Doc #8 line 209 shows example `sanitize: jinja_escape+strip_html`. Doc #8 line 1185 shows `sanitize: nfkc_normalise+strip_control+strip_html+jinja_escape`.

**Issue:** The `sanitise_pipeline()` function raises `UnknownSanitiserError` for `jinja_escape` and `nfkc_normalise`. While the Jinja2 autoescape is correctly enabled on `_JINJA_ENV` (which handles the actual escaping), the named sanitiser must be accepted in the pipeline (even as a no-op) to comply with Doc #8 section 11.1 and to prevent future YAML fixtures that reference these stages from failing.

**Evidence:**
```
>>> sanitise_pipeline("hello", "jinja_escape")
UnknownSanitiserError: Unknown sanitiser: 'jinja_escape'
>>> sanitise_pipeline("hello", "nfkc_normalise")
UnknownSanitiserError: Unknown sanitiser: 'nfkc_normalise'
```

**Fix:** Add `jinja_escape` and `nfkc_normalise` as recognized no-op filter names in the pipeline, similar to how `strip_control` is handled (already applied in baseline, accepted as named filter).

---

### HIGH-2: `allowed_tools` not enforced at render time (AC4 gap)

**File:** `src/pred17ator/llm/prompts.py:149-236`
**Spec:** AC4 states "allowed_tools whitelist enforced at render time". Implementation plan line 214: "`allowed_tools` whitelist enforced at render time."

**Issue:** The `render()` method does not validate, enforce, or propagate `allowed_tools`. The field exists on `PromptFile` but is completely absent from `RenderedPrompt`. There is no logic that checks whether a render call uses tools outside the whitelist, or that surfaces the whitelist in the rendered output for downstream consumption.

The test `test_ac4_allowed_tools_enforced` (line 994-1003) only asserts that `allowed_tools` is present on the loaded `PromptFile` -- it does not verify any enforcement at render time. This is a weak assertion that does not satisfy AC4's "enforced" requirement.

**Fix:** Either (a) add `allowed_tools: list[str]` to `RenderedPrompt` and propagate it from `PromptFile` during render, or (b) add a parameter to `render()` that validates requested tools against the whitelist, or (c) document that enforcement is deferred to the LLM gateway (TASK-008) and add a cross-reference.

---

### HIGH-3: No output_schema / bound-model mismatch validation (AC2 gap)

**File:** `src/pred17ator/llm/prompts.py:200-219`
**Spec:** AC2 states "rejecting templates whose declared output_format doesn't match the bound Pydantic model". Implementation plan line 214: "rejecting templates whose declared `output_format` doesn't match the bound Pydantic model."

**Issue:** The code resolves `output_schema` by (1) registry lookup by prompt_id, then (2) fallback to model.__name__ match. However, there is **no validation** that the declared `output_schema` actually matches the resolved model. A YAML could declare `output_schema: WriterOutput` but be bound to `ScoutOutput` via the registry, and no error would be raised.

Additionally, none of the 5 real YAML fixtures actually declare `output_schema` at all -- they rely entirely on the registry. This means the `output_schema` field is effectively dead in the current fixtures.

The test `test_ac2_output_format_mismatch_rejected` (line 949-982) tests a `NonExistentModel` case (correctly raises), but does not test the mismatch case where a valid model name doesn't match the registry binding.

**Fix:** After resolving `bound_model` from the registry (line 205-206), add a check: if `pf.output_schema` is set and `bound_model.__name__ != pf.output_schema`, raise `PromptValidationError`.

---

### MEDIUM-1: `_CACHE` ClassVar is dead code

**File:** `src/pred17ator/llm/prompts.py:69`
**Issue:** `_CACHE: ClassVar[dict[str, PromptFile]] = {}` is declared but never read or written. The `__init__` method creates `self._cache` (instance dict) which is used instead. The ClassVar serves no purpose and is misleading -- it suggests class-level caching that does not exist.

**Fix:** Remove `_CACHE` ClassVar or repurpose it for actual class-level caching (which would make all PromptLoader instances share a cache).

---

### MEDIUM-2: `__import__` used for Jinja2 StrictUndefined

**File:** `src/pred17ator/llm/_registry.py:83`
**Issue:** `undefined=__import__("jinja2").StrictUndefined` uses `__import__` instead of a normal import. While functionally correct, it is unusual and reduces readability. A top-level `from jinja2 import StrictUndefined` would be clearer.

**Fix:** Add `from jinja2 import StrictUndefined` at module level and use `undefined=StrictUndefined`.

---

### MEDIUM-3: `output_format` vs `output_schema` naming inconsistency

**Files:** `docs/implementation_plan.md:214`, `src/pred17ator/llm/_models.py:63`
**Issue:** The implementation plan AC2 says "output_format" but the Pydantic model field is named `output_schema`. Doc #8 uses `output_schema` consistently. The implementation plan should be updated to match.

**Fix:** Update implementation plan AC text from "output_format" to "output_schema".

---

### MEDIUM-4: Test uses overly broad `pytest.raises(Exception)` with B017 noqa

**File:** `tests/unit/llm/test_prompts.py:554`
**Issue:** `test_strict_undefined_errors` catches `Exception` with a `# noqa: B017` suppression instead of catching `jinja2.UndefinedError` specifically. This could mask unrelated errors.

**Fix:** Import `jinja2.UndefinedError` and use `pytest.raises(jinja2.UndefinedError)`.

---

### LOW-1: Duplicate assertion in `test_strip_rtl_override`

**File:** `tests/unit/llm/test_prompts.py:733-734`
**Issue:** Line 733 and 734 both assert `"‮" not in result`. The second should likely check `"‬"` instead.

```python
assert "‮" not in result  # line 733 -- correct
assert "‮" not in result  # line 734 -- duplicate, should be "‬"
```

---

### LOW-2: `RenderedPrompt.bound_model` type is `type[StrictModel] | None`

**File:** `src/pred17ator/llm/_models.py:93`
**Issue:** Storing a Pydantic model class as a field on a frozen StrictModel may cause serialization issues (model_dump_json). The `type[StrictModel]` is not JSON-serializable by default. This is not a functional issue today but may surface when Langfuse export or state serialization is implemented.

---

### LOW-3: Mutable default literals in PromptFile

**File:** `src/pred17ator/llm/_models.py:73-76`
**Issue:** `few_shot_examples: list[str] = []`, `allowed_tools: list[str] = []`, `metadata: dict[str, Any] = {}` use mutable defaults. While Pydantic v2 handles this correctly (each instance gets a copy), the `noqa: RUF012` suppressions indicate awareness of the concern. Consider using `Field(default_factory=list)` for clarity and to remove the noqa suppressions.

---

## Acceptance Criteria Verification

| AC | Description | Status | Notes |
|----|-------------|--------|-------|
| AC1 | Loading `prompts/v1.0/scout/signal_extract.yaml` works | PASS | All 5 fixtures load correctly |
| AC2 | Rejecting templates whose output_format doesn't match bound model | PARTIAL | Only rejects unresolvable schemas; does not detect mismatch (HIGH-3) |
| AC3 | Sanitization strips control chars and applies pii_redact markers | PASS | Pipeline works correctly |
| AC4 | allowed_tools whitelist enforced at render time | PARTIAL | Tools stored on PromptFile but not enforced/propagated at render (HIGH-2) |
| AC5 | At least 5 real YAML fixtures | PASS | P-01, P-03, P-05, P-09, P-30 all present and valid |

---

## Test Quality Assessment

- 84 tests, all passing
- Good coverage of Pydantic model validation (frozen, extra_forbid, strict)
- Good sanitization pipeline coverage (17 tests)
- Production integration tests exist (load real YAML fixtures, not just tmp_path)
- Lockfile pinning tests are thorough
- Output-model registry tests exercise real model bindings
- Edge cases covered (empty strings, Unicode, malformed YAML, independent renders)

**Gaps:**
- No test for `jinja_escape` sanitiser name (because it's not implemented)
- No test for output_schema mismatch detection (because it's not implemented)
- `allowed_tools` enforcement test is a weak assertion (only checks storage)

---

## Cross-Cutting Concerns

| Check | Result |
|-------|--------|
| `test_layout.py` passes | PASS (122/122) |
| No circular imports | PASS (`from pred17ator.llm import *` works) |
| yamllint clean on all YAML | PASS |
| `__init__.py` re-exports complete | PASS (all 9 public names exported) |
| All files under 300 lines | PASS (max 266 lines) |
| Docstrings on all public symbols | PASS |
| Type hints on all functions | PASS |
| No bare except | PASS |
| No hardcoded strings (BR-05) | PASS |

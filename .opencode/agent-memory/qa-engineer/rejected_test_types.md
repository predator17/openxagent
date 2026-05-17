---
name: Rejected test types
description: 16 categories of tests that are strictly forbidden in the pred17ator project
type: project
---

# Rejected Test Types

These 16 categories of tests are strictly forbidden in the pred17ator project.
Any PR containing one of these patterns must be rejected at review.

| # | Rejected Pattern | Source(s) |
|---|-----------------|-----------|
| 1 | **Empty test bodies** | `implementation_plan.md` test-quality rule |
| 2 | **`assert True` / trivial assertions** | `implementation_plan.md`, `AGENTS.md` |
| 3 | **Fully-mocked tests (no real logic exercised)** | `implementation_plan.md` test-quality rule; mocks only at external-boundary seams (LLM gateway, network tools, vector DB driver, publishing APIs) |
| 4 | **Snapshot-only smoke tests without behavioural assertions** | `implementation_plan.md` test-quality rule |
| 5 | **Placeholder tests** | `implementation_plan.md` test-quality rule |
| 6 | **Mocking the unit under test** | `Doc #9` Section 7.5 |
| 7 | **Network calls in unit tests** | `Doc #9` Section 7.5, `Doc #6` R-TEST-03 |
| 8 | **`time.sleep` in tests** | `Doc #9` Section 6.4; use clock fixtures instead |
| 9 | **Order-dependent tests** | `Doc #9` Section 6.4; tests run with `pytest-randomly` |
| 10 | **Shared mutable state between tests** | `Doc #9` Section 6.4; every fixture function-scoped |
| 11 | **Fake/trivial tests (general)** | `AGENTS.md`, QA Engineer agent prompt |
| 12 | **Hardcoded success tests** | QA Engineer agent prompt |
| 13 | **Log-string assertions without structlog event keys** | `Doc #9` Section 7.5 |
| 14 | **Diamond-shaped test distribution (heavy integration, light unit)** | `Doc #9` Section 4.2 |
| 15 | **Live-LLM variance in deterministic test layers** | `Doc #9` hard rules |
| 16 | **Silent pass when secrets/keys absent** | `Doc #9` Section 24.3 |

## Notes

- Mocks are permitted **only** at external-boundary seams: LLM gateway, network
  tools, vector DB driver, and publishing APIs. All other code paths must exercise
  real logic.
- Time-dependent tests must use clock fixtures, never `time.sleep`.
- Test order must not matter; the suite runs under `pytest-randomly`.
- Every fixture is function-scoped to prevent shared mutable state.
- Deterministic test layers must never call a live LLM; use VCR cassettes or
  canned responses instead.
- Missing secrets must cause an explicit failure, never a silent skip/pass.

---
name: PM pre-QA review checklist
description: Mandatory PM review checklist before dispatching to QA. Catches issues that automated tests miss.
type: feedback
---

Before dispatching any implementation to QA Engineer for formal review, the PM must personally verify:

1. **File size compliance**: All source files under 300 lines (preferred) / 500 lines (mandatory refactor threshold per Doc #6).
2. **`__init__.py` re-exports**: Every new package has proper `__all__` with all public names re-exported.
3. **Production integration tests**: If loading files from disk, at least one test class loads the actual production files (not just synthetic tmp_path fixtures).
4. **YAML ↔ Pydantic sync**: Every YAML config file can be loaded through the corresponding Pydantic model without `extra_forbidden` errors.
5. **All planned domains/features covered**: Cross-reference task description against actual `_get_model_class` or equivalent dispatch — verify nothing was silently dropped.

**Why:** In TASK-006, PM caught C-01 and H-01 before QA but missed H-03 (__init__.py re-exports), H-04 (543-line file), and C-02 (no production integration tests). Reliance on "all tests pass" masked a coverage blind spot — synthetic fixtures passed but production YAML crashed.

**How to apply:** After Engineer completes implementation and before QA dispatch, PM runs through this checklist explicitly. Only then dispatch QA.

"""Shared helpers for Streamlit page unit tests (TASK-026 Phase C-1/C-2).

Provides:
    - ``_load_page``: loads digit-prefixed Streamlit page modules via
      ``importlib`` (they cannot be imported with a normal ``import``).
    - ``_md_output``: concatenates every ``body`` passed to mocked
      ``st.markdown`` calls so a test can assert across the full
      rendered output.

References:
    - Doc #5 §3 (app shell), §7 (page list)
    - TASK-026 Phase C-1/C-2
    - KD-10 (component/page tests mock st.* calls)
"""

from __future__ import annotations

import importlib.util
from pathlib import Path
from typing import Any

import pred17ator

_PAGES_DIR = Path(pred17ator.__file__).resolve().parent / "ui" / "pages"


def _load_page(filename: str) -> Any:
    """Load a Streamlit page module by filename via ``importlib``.

    Page files (e.g. ``01_Home.py``) start with a digit and cannot be
    imported with a normal ``import`` statement.  This helper loads the
    module from its file path.  The module's ``__name__`` is set to a
    non-``"__main__"`` value so the ``if __name__ == "__main__"`` guard
    in each page is **not** triggered during tests.

    Args:
        filename: Page file name relative to ``ui/pages/``.

    Returns:
        The loaded module object.
    """
    page_path = _PAGES_DIR / filename
    mod_name = f"_test_page_{filename.removesuffix('.py')}"
    spec = importlib.util.spec_from_file_location(mod_name, page_path)
    assert spec is not None, f"Cannot create spec for {page_path}"
    assert spec.loader is not None, f"Missing loader for {page_path}"
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _md_output(mock_markdown: object) -> str:
    """Concatenate every ``body`` passed to mocked ``st.markdown`` calls.

    A page (and its sub-components) may call ``st.markdown`` many times.
    This helper joins all positional first arguments so a test can assert
    across the full rendered output.
    """
    parts: list[str] = []
    for call in getattr(mock_markdown, "call_args_list", []):
        args = getattr(call, "args", ())
        kwargs = getattr(call, "kwargs", {}) or {}
        if args:
            parts.append(str(args[0]))
        elif "body" in kwargs:
            parts.append(str(kwargs["body"]))
    return "\n".join(parts)

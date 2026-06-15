"""Unit tests for the Cost Dashboard page ``06_Cost.py`` (TASK-026).

Page modules use digit-prefixed filenames per Streamlit's multipage
convention and are loaded with ``importlib``.  All ``st.*`` calls are
mocked per KD-10 — no Streamlit server starts, no DOM is parsed.

References:
    - Doc #5 §7 S-13 (Cost Dashboard)
    - TASK-026 Phase C-1
    - KD-10 (component/page tests mock st.* calls)
"""

from __future__ import annotations

import copy
from typing import Any
from unittest.mock import MagicMock, patch

from ui._page_fixtures import _load_page, _md_output

# Read-only template — each test deep-copies via ``with patch(...)``
# so session_state is never shared across tests (Doc #9 §6.4 invariant 3).
_COST_DATA: dict[str, Any] = {
    "cost_summary": {
        "total_usd": 5.0,
        "cap_usd": 20.0,
        "agent_costs": {"writer": 3.0, "researcher": 2.0},
    },
}


class TestCostPage:
    """Cost page render() shows meter, breakdown, cap, and warnings."""

    @patch("streamlit.warning")
    @patch("streamlit.markdown")
    @patch("streamlit.subheader")
    def test_cost_page_renders_meter(
        self,
        mock_subheader: MagicMock,
        mock_markdown: MagicMock,
        mock_warning: MagicMock,
    ) -> None:
        """Page calls render_cost_meter with session_state cost data."""
        with patch("streamlit.session_state", new=copy.deepcopy(_COST_DATA)):
            page = _load_page("06_Cost.py")
            page.render()
        out = _md_output(mock_markdown)
        assert "$5.00" in out
        assert "$20.00" in out

    @patch("streamlit.warning")
    @patch("streamlit.markdown")
    @patch("streamlit.subheader")
    def test_cost_page_renders_breakdown(
        self,
        mock_subheader: MagicMock,
        mock_markdown: MagicMock,
        mock_warning: MagicMock,
    ) -> None:
        """Page renders a per-agent cost breakdown."""
        with patch("streamlit.session_state", new=copy.deepcopy(_COST_DATA)):
            page = _load_page("06_Cost.py")
            page.render()
        out = _md_output(mock_markdown).lower()
        assert "writer" in out
        assert "researcher" in out

    @patch("streamlit.warning")
    @patch("streamlit.markdown")
    @patch("streamlit.subheader")
    def test_cost_page_renders_cap_display(
        self,
        mock_subheader: MagicMock,
        mock_markdown: MagicMock,
        mock_warning: MagicMock,
    ) -> None:
        """Page explicitly shows the $20 cost cap."""
        with patch("streamlit.session_state", new=copy.deepcopy(_COST_DATA)):
            page = _load_page("06_Cost.py")
            page.render()
        out = _md_output(mock_markdown).lower()
        assert "cap" in out
        assert "$20" in out

    @patch("streamlit.warning")
    @patch("streamlit.markdown")
    @patch("streamlit.subheader")
    @patch(
        "streamlit.session_state",
        new={
            "cost_summary": {
                "total_usd": 16.0,
                "cap_usd": 20.0,
                "agent_costs": {},
            },
        },
    )
    def test_cost_page_warning_at_80pct(
        self,
        mock_subheader: MagicMock,
        mock_markdown: MagicMock,
        mock_warning: MagicMock,
    ) -> None:
        """Cost at >= 80% of cap shows a warning indicator."""
        page = _load_page("06_Cost.py")
        page.render()
        mock_warning.assert_called_once()
        warn_text = str(mock_warning.call_args.args[0]).lower()
        assert "budget" in warn_text or "cap" in warn_text

"""Unit tests for the Review page ``04_Review.py`` (TASK-026).

Page modules use digit-prefixed filenames per Streamlit's multipage
convention and are loaded with ``importlib``.  All ``st.*`` calls are
mocked per KD-10 — no Streamlit server starts, no DOM is parsed.

References:
    - Doc #5 S-06 (Human Review Checkpoint)
    - TASK-026 Phase C-2
    - KD-10 (component/page tests mock st.* calls)
"""

from __future__ import annotations

import copy
from typing import Any
from unittest.mock import MagicMock, patch

from ui._page_fixtures import _load_page, _md_output

# Read-only template — each test deep-copies via ``with patch(...)``
# so session_state is never shared across tests (Doc #9 §6.4 invariant 3).
_REVIEW_STATE: dict[str, Any] = {
    "current_draft": {
        "medium": {
            "title": "AI Trends 2026",
            "subtitle": "The future",
        },
        "wechat": {"title": "AI趋势", "summary": "..."},
        "x_thread": {"thread_posts": ["Post 1"]},
    },
    "critic_history": [{"overall_score": 85.0}],
    "safety_report": {
        "recommended_action": "approve",
        "passed": True,
    },
    "routing_decision": {
        "cost_so_far_usd": 5.0,
        "cost_cap_usd": 20.0,
        "next_node": "review",
    },
}


class TestReviewPage:
    """Review page render() shows draft, review panel, feedback box."""

    @patch("streamlit.text_area")
    @patch("streamlit.button", return_value=False)
    @patch("streamlit.tabs")
    @patch("streamlit.columns")
    @patch("streamlit.markdown")
    def test_review_renders_draft_preview(
        self,
        mock_markdown: MagicMock,
        mock_columns: MagicMock,
        mock_tabs: MagicMock,
        mock_button: MagicMock,
        mock_text_area: MagicMock,
    ) -> None:
        """Page shows draft content from session_state."""
        with patch("streamlit.session_state", new=copy.deepcopy(_REVIEW_STATE)):
            mock_columns.side_effect = lambda *a, **kw: [
                MagicMock()
                for _ in range((a[0] if a and isinstance(a[0], int) else len(a[0])) if a else 2)
            ]
            mock_tabs.return_value = [MagicMock() for _ in range(3)]
            page = _load_page("04_Review.py")
            page.render()
        out = _md_output(mock_markdown)
        assert "AI Trends 2026" in out

    @patch("streamlit.text_area")
    @patch("streamlit.button", return_value=False)
    @patch("streamlit.tabs")
    @patch("streamlit.columns")
    @patch("streamlit.markdown")
    @patch("pred17ator.ui.components.review_panel.render_review_panel")
    def test_review_renders_review_panel(
        self,
        mock_review_panel: MagicMock,
        mock_markdown: MagicMock,
        mock_columns: MagicMock,
        mock_tabs: MagicMock,
        mock_button: MagicMock,
        mock_text_area: MagicMock,
    ) -> None:
        """Page calls render_review_panel with critic+safety+cost data."""
        with patch("streamlit.session_state", new=copy.deepcopy(_REVIEW_STATE)):
            mock_columns.side_effect = lambda *a, **kw: [
                MagicMock()
                for _ in range((a[0] if a and isinstance(a[0], int) else len(a[0])) if a else 2)
            ]
            mock_tabs.return_value = [MagicMock() for _ in range(3)]
            page = _load_page("04_Review.py")
            page.render()
        mock_review_panel.assert_called_once()
        kwargs = mock_review_panel.call_args.kwargs
        critic = kwargs.get("critic_score")
        assert critic is not None
        assert critic.get("overall_score") == 85.0
        safety = kwargs.get("safety_status")
        assert safety is not None
        assert safety.get("action") == "approve"
        cost = kwargs.get("cost_summary")
        assert cost is not None
        assert cost.get("total_usd") == 5.0

    @patch("streamlit.text_area")
    @patch("streamlit.button", return_value=False)
    @patch("streamlit.tabs")
    @patch("streamlit.columns")
    @patch("streamlit.markdown")
    def test_review_renders_approve_button(
        self,
        mock_markdown: MagicMock,
        mock_columns: MagicMock,
        mock_tabs: MagicMock,
        mock_button: MagicMock,
        mock_text_area: MagicMock,
    ) -> None:
        """Page renders Approve button via review_panel."""
        with patch("streamlit.session_state", new=copy.deepcopy(_REVIEW_STATE)):
            mock_columns.side_effect = lambda *a, **kw: [
                MagicMock()
                for _ in range((a[0] if a and isinstance(a[0], int) else len(a[0])) if a else 2)
            ]
            mock_tabs.return_value = [MagicMock() for _ in range(3)]
            page = _load_page("04_Review.py")
            page.render()
        labels = [str(c.args[0]) if c.args else "" for c in mock_button.call_args_list]
        assert "✅ Approve" in labels

    @patch("streamlit.text_area")
    @patch("streamlit.button", return_value=False)
    @patch("streamlit.tabs")
    @patch("streamlit.columns")
    @patch("streamlit.markdown")
    def test_review_renders_revise_button(
        self,
        mock_markdown: MagicMock,
        mock_columns: MagicMock,
        mock_tabs: MagicMock,
        mock_button: MagicMock,
        mock_text_area: MagicMock,
    ) -> None:
        """Page renders Revise button via review_panel."""
        with patch("streamlit.session_state", new=copy.deepcopy(_REVIEW_STATE)):
            mock_columns.side_effect = lambda *a, **kw: [
                MagicMock()
                for _ in range((a[0] if a and isinstance(a[0], int) else len(a[0])) if a else 2)
            ]
            mock_tabs.return_value = [MagicMock() for _ in range(3)]
            page = _load_page("04_Review.py")
            page.render()
        labels = [str(c.args[0]) if c.args else "" for c in mock_button.call_args_list]
        assert "📝 Revise" in labels

    @patch("streamlit.text_area")
    @patch("streamlit.button", return_value=False)
    @patch("streamlit.tabs")
    @patch("streamlit.columns")
    @patch("streamlit.markdown")
    def test_review_renders_reject_button(
        self,
        mock_markdown: MagicMock,
        mock_columns: MagicMock,
        mock_tabs: MagicMock,
        mock_button: MagicMock,
        mock_text_area: MagicMock,
    ) -> None:
        """Page renders Reject button via review_panel."""
        with patch("streamlit.session_state", new=copy.deepcopy(_REVIEW_STATE)):
            mock_columns.side_effect = lambda *a, **kw: [
                MagicMock()
                for _ in range((a[0] if a and isinstance(a[0], int) else len(a[0])) if a else 2)
            ]
            mock_tabs.return_value = [MagicMock() for _ in range(3)]
            page = _load_page("04_Review.py")
            page.render()
        labels = [str(c.args[0]) if c.args else "" for c in mock_button.call_args_list]
        assert "❌ Reject" in labels

    @patch("streamlit.text_area")
    @patch("streamlit.button", return_value=False)
    @patch("streamlit.tabs")
    @patch("streamlit.columns")
    @patch("streamlit.markdown")
    def test_review_renders_feedback_box(
        self,
        mock_markdown: MagicMock,
        mock_columns: MagicMock,
        mock_tabs: MagicMock,
        mock_button: MagicMock,
        mock_text_area: MagicMock,
    ) -> None:
        """Page renders st.text_area for feedback input (AC-c)."""
        with patch("streamlit.session_state", new=copy.deepcopy(_REVIEW_STATE)):
            mock_columns.side_effect = lambda *a, **kw: [
                MagicMock()
                for _ in range((a[0] if a and isinstance(a[0], int) else len(a[0])) if a else 2)
            ]
            mock_tabs.return_value = [MagicMock() for _ in range(3)]
            page = _load_page("04_Review.py")
            page.render()
        labels = [str(c.args[0]).lower() if c.args else "" for c in mock_text_area.call_args_list]
        assert any("feedback" in lbl for lbl in labels), "No feedback text_area found"

    def test_review_feedback_stores_user_feedback(self) -> None:
        """When submit clicked, feedback stored in session_state."""
        ss: dict[str, Any] = copy.deepcopy(_REVIEW_STATE)
        with (
            patch("streamlit.session_state", new=ss),
            patch(
                "streamlit.text_area",
                return_value="Needs more depth",
            ),
            patch("streamlit.button", return_value=True),
            patch("streamlit.tabs") as mock_tabs,
            patch("streamlit.columns") as mock_cols,
            patch("streamlit.markdown"),
        ):
            mock_cols.side_effect = lambda *a, **kw: [
                MagicMock()
                for _ in range(
                    len(a[0])
                    if a and isinstance(a[0], list)
                    else (a[0] if a and isinstance(a[0], int) else 2)
                )
            ]
            mock_tabs.return_value = [MagicMock() for _ in range(3)]
            page = _load_page("04_Review.py")
            page.render()
        assert "user_feedback" in ss
        feedback = ss["user_feedback"]
        assert feedback["free_text"] == "Needs more depth"
        assert "sentiment" in feedback
        assert "section_targets" in feedback

    @patch("streamlit.text_area")
    @patch("streamlit.button", return_value=False)
    @patch("streamlit.tabs")
    @patch("streamlit.columns")
    @patch("streamlit.markdown")
    def test_review_renders_platform_tabs(
        self,
        mock_markdown: MagicMock,
        mock_columns: MagicMock,
        mock_tabs: MagicMock,
        mock_button: MagicMock,
        mock_text_area: MagicMock,
    ) -> None:
        """Page uses st.tabs for Medium/WeChat/X draft previews."""
        with patch("streamlit.session_state", new=copy.deepcopy(_REVIEW_STATE)):
            mock_columns.side_effect = lambda *a, **kw: [
                MagicMock()
                for _ in range((a[0] if a and isinstance(a[0], int) else len(a[0])) if a else 2)
            ]
            mock_tabs.return_value = [MagicMock() for _ in range(3)]
            page = _load_page("04_Review.py")
            page.render()
            tab_names = mock_tabs.call_args.args[0]
        for expected in ("Medium", "WeChat", "X"):
            assert expected in tab_names, f"Missing platform tab: {expected}"

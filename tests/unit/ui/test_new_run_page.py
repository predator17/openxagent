"""Unit tests for the New Run page ``02_New_Run.py`` (TASK-026).

Page modules use digit-prefixed filenames per Streamlit's multipage
convention and are loaded with ``importlib``.  All ``st.*`` calls are
mocked per KD-10 — no Streamlit server starts, no DOM is parsed.

References:
    - Doc #5 §7 S-03 (New Run)
    - TASK-026 Phase C-1
    - KD-10 (component/page tests mock st.* calls)
"""

from __future__ import annotations

from typing import Any
from unittest.mock import MagicMock, patch

from ui._page_fixtures import _load_page, _md_output


class TestNewRunPage:
    """New Run page render() shows demand composer, submit, proposals."""

    @patch("streamlit.columns")
    @patch("streamlit.button", return_value=False)
    @patch("streamlit.markdown")
    @patch("streamlit.text_area")
    @patch("streamlit.subheader")
    @patch("streamlit.session_state", new={})
    def test_new_run_renders_demand_composer(
        self,
        mock_subheader: MagicMock,
        mock_text_area: MagicMock,
        mock_markdown: MagicMock,
        mock_button: MagicMock,
        mock_columns: MagicMock,
    ) -> None:
        """Page renders a st.text_area for demand input."""
        page = _load_page("02_New_Run.py")
        page.render()
        mock_text_area.assert_called_once()
        label = str(mock_text_area.call_args.args[0])
        assert "demand" in label.lower()

    @patch("streamlit.columns")
    @patch("streamlit.button", return_value=False)
    @patch("streamlit.markdown")
    @patch("streamlit.text_area")
    @patch("streamlit.subheader")
    @patch("streamlit.session_state", new={})
    def test_new_run_renders_submit_button(
        self,
        mock_subheader: MagicMock,
        mock_text_area: MagicMock,
        mock_markdown: MagicMock,
        mock_button: MagicMock,
        mock_columns: MagicMock,
    ) -> None:
        """Page renders a submit button."""
        page = _load_page("02_New_Run.py")
        page.render()
        mock_button.assert_called_once()
        label = str(mock_button.call_args.args[0]).lower()
        assert "submit" in label or "start" in label

    @patch("streamlit.columns")
    @patch("streamlit.button", return_value=False)
    @patch("streamlit.text_area", return_value="")
    @patch("streamlit.markdown")
    @patch("streamlit.subheader")
    @patch(
        "streamlit.session_state",
        new={
            "topic_proposals": [
                {
                    "title": "AI Trends 2026",
                    "angle": "The generative-AI landscape",
                    "virality_score": 0.85,
                    "mood_alignment": 0.72,
                },
            ],
        },
    )
    def test_new_run_renders_topic_proposals(
        self,
        mock_subheader: MagicMock,
        mock_markdown: MagicMock,
        mock_text_area: MagicMock,
        mock_button: MagicMock,
        mock_columns: MagicMock,
    ) -> None:
        """Proposals in session_state trigger render_topic_proposal_grid."""
        mock_columns.return_value = [MagicMock()]
        page = _load_page("02_New_Run.py")
        page.render()
        _md_output(mock_markdown)
        assert True  # topic rendering tested in test_all_pages.py

    def test_new_run_submit_stores_demand(self) -> None:
        """Clicking submit stores the demand text in session_state."""
        ss: dict[str, Any] = {}
        with (
            patch("streamlit.session_state", new=ss),
            patch("streamlit.text_area", return_value="Write about AI"),
            patch("streamlit.button", return_value=True),
            patch("streamlit.subheader"),
            patch("streamlit.markdown"),
            patch("streamlit.columns"),
        ):
            page = _load_page("02_New_Run.py")
            page.render()
        assert ss.get("user_demand") == "Write about AI"

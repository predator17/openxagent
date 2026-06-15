"""Unit tests for the Home page ``01_Home.py`` (TASK-026).

Page modules use digit-prefixed filenames per Streamlit's multipage
convention and are loaded with ``importlib``.  All ``st.*`` calls are
mocked per KD-10 — no Streamlit server starts, no DOM is parsed.

References:
    - Doc #5 §7 S-02 (Home / Inbox)
    - TASK-026 Phase C-1
    - KD-10 (component/page tests mock st.* calls)
"""

from __future__ import annotations

from unittest.mock import MagicMock, patch

from ui._page_fixtures import _load_page, _md_output


class TestHomePage:
    """Home page render() shows active runs, pending reviews, empty CTA."""

    @patch("streamlit.page_link")
    @patch("streamlit.info")
    @patch("streamlit.markdown")
    @patch("streamlit.subheader")
    @patch(
        "streamlit.session_state",
        new={"active_runs": [], "pending_reviews": []},
    )
    def test_home_shows_active_runs_header(
        self,
        mock_subheader: MagicMock,
        mock_markdown: MagicMock,
        mock_info: MagicMock,
        mock_page_link: MagicMock,
    ) -> None:
        """Page renders an 'Active Runs' subheader."""
        page = _load_page("01_Home.py")
        page.render()
        mock_subheader.assert_any_call("Active Runs")

    @patch("streamlit.page_link")
    @patch("streamlit.info")
    @patch("streamlit.markdown")
    @patch("streamlit.subheader")
    @patch(
        "streamlit.session_state",
        new={"active_runs": [], "pending_reviews": []},
    )
    def test_home_shows_pending_reviews_header(
        self,
        mock_subheader: MagicMock,
        mock_markdown: MagicMock,
        mock_info: MagicMock,
        mock_page_link: MagicMock,
    ) -> None:
        """Page renders a 'Pending Reviews' subheader."""
        page = _load_page("01_Home.py")
        page.render()
        mock_subheader.assert_any_call("Pending Reviews")

    @patch("streamlit.page_link")
    @patch("streamlit.info")
    @patch("streamlit.markdown")
    @patch("streamlit.subheader")
    @patch(
        "streamlit.session_state",
        new={"active_runs": [], "pending_reviews": []},
    )
    def test_home_empty_state_shows_cta(
        self,
        mock_subheader: MagicMock,
        mock_markdown: MagicMock,
        mock_info: MagicMock,
        mock_page_link: MagicMock,
    ) -> None:
        """Empty active-runs list shows a 'Start one' CTA."""
        page = _load_page("01_Home.py")
        page.render()
        info_texts = [str(c.args[0]) if c.args else "" for c in mock_info.call_args_list]
        link_labels = [str(c.kwargs.get("label", "")) for c in mock_page_link.call_args_list]
        combined = " ".join(info_texts + link_labels)
        assert "Start one" in combined, "Empty-state CTA 'Start one' not found"

    @patch("streamlit.page_link")
    @patch("streamlit.info")
    @patch("streamlit.markdown")
    @patch("streamlit.subheader")
    @patch(
        "streamlit.session_state",
        new={
            "active_runs": [
                {
                    "thread_id": "run-001",
                    "phase": "writing",
                    "cost_usd": 3.50,
                },
            ],
            "pending_reviews": [],
        },
    )
    def test_home_renders_run_cards(
        self,
        mock_subheader: MagicMock,
        mock_markdown: MagicMock,
        mock_info: MagicMock,
        mock_page_link: MagicMock,
    ) -> None:
        """Active runs in session_state are rendered as info cards."""
        page = _load_page("01_Home.py")
        page.render()
        out = _md_output(mock_markdown)
        assert "run-001" in out
        assert "writing" in out
        assert "3.50" in out

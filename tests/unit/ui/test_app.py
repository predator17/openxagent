"""Unit tests for the Streamlit app entry point ``app.py`` (TASK-026).

Verifies that ``app.main()`` sets page config, injects theme CSS, and
renders the six-page navigation bar.

References:
    - Doc #5 §3 (app shell)
    - TASK-026 Phase C-1
"""

from __future__ import annotations

from unittest.mock import MagicMock, patch


class TestApp:
    """app.main() sets page config, injects theme CSS, renders navigation."""

    @patch("pred17ator.app.inject_theme_css")
    @patch("pred17ator.app.st")
    def test_app_sets_page_config(
        self,
        mock_st: MagicMock,
        mock_css: MagicMock,
    ) -> None:
        """main() calls st.set_page_config with layout='wide'."""
        from pred17ator.app import main

        main()
        mock_st.set_page_config.assert_called_once()
        kwargs = mock_st.set_page_config.call_args.kwargs
        assert kwargs.get("layout") == "wide"
        page_title = str(kwargs.get("page_title", ""))
        assert "pred17ator" in page_title.lower()

    @patch(
        "pred17ator.app.inject_theme_css",
        return_value="/*SENTINEL_CSS*/",
    )
    @patch("pred17ator.app.st")
    def test_app_injects_theme_css(
        self,
        mock_st: MagicMock,
        mock_css: MagicMock,
    ) -> None:
        """main() passes inject_theme_css() output to st.markdown."""
        from pred17ator.app import main

        main()
        bodies = [str(c.args[0]) for c in mock_st.markdown.call_args_list if c.args]
        has_css = any("SENTINEL_CSS" in b for b in bodies)
        assert has_css, "Theme CSS sentinel not found in st.markdown calls"

    @patch("pred17ator.app.inject_theme_css")
    @patch("pred17ator.app.st")
    def test_app_renders_navigation(
        self,
        mock_st: MagicMock,
        mock_css: MagicMock,
    ) -> None:
        """main() renders page_link for all six navigation pages."""
        from pred17ator.app import main

        main()
        labels = [str(c.kwargs.get("label", "")) for c in mock_st.page_link.call_args_list]
        for expected in (
            "Home",
            "New Run",
            "Cockpit",
            "Review",
            "Publish",
            "Cost",
        ):
            assert expected in labels, f"Missing navigation link: {expected}"

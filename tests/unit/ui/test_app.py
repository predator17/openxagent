"""Unit tests for the Streamlit app entry point ``app.py`` (TASK-026).

Verifies that ``app.main()`` sets page config, injects theme CSS, and
registers the six-page navigation via the modern ``st.Page`` +
``st.navigation`` API.  A contract test also pins the
``_NAV_PAGES_KEY`` shared between ``app.py`` and the Home page so the
two cannot silently drift.

References:
    - Doc #5 §7 (Navigation), §18.2 (Streamlit APIs)
    - TASK-026 Phase C-1
"""

from __future__ import annotations

from unittest.mock import MagicMock, patch

from ui._page_fixtures import _load_page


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
        """main() registers all six pages via st.Page + st.navigation.

        Replaces the legacy ``st.page_link`` assertions: the multipage
        nav now uses ``st.Page`` objects passed to ``st.navigation``,
        which is the only API that works for pages outside the
        auto-discovered ``pages/`` directory.
        """
        from pred17ator.app import main

        main()

        # st.Page registered once per nav entry with the right title.
        page_calls = mock_st.Page.call_args_list
        assert len(page_calls) == 6, f"Expected 6 st.Page registrations, got {len(page_calls)}"
        titles = [str(c.kwargs.get("title", "")) for c in page_calls]
        for expected in (
            "Home",
            "New Run",
            "Cockpit",
            "Review",
            "Publish",
            "Cost",
        ):
            assert expected in titles, f"Missing st.Page registration for: {expected}"

        # st.navigation invoked exactly once with the six page objects.
        mock_st.navigation.assert_called_once()
        nav_arg = mock_st.navigation.call_args.args[0]
        assert len(nav_arg) == 6, "st.navigation must receive all six page objects"
        # The page objects are also published to session_state for
        # page-internal links (e.g. Home → New Run CTA).
        assert mock_st.session_state.__setitem__.called

    @patch("pred17ator.app.inject_theme_css")
    @patch("pred17ator.app.st")
    def test_app_publishes_nav_pages_to_session_state(
        self,
        mock_st: MagicMock,
        mock_css: MagicMock,
    ) -> None:
        """main() stores the {label: Page} map under _NAV_PAGES_KEY."""
        from pred17ator.app import _NAV_PAGES_KEY, main

        main()
        setitem_calls = mock_st.session_state.__setitem__.call_args_list
        keys = [c.args[0] for c in setitem_calls]
        assert _NAV_PAGES_KEY in keys, f"{_NAV_PAGES_KEY} not published to st.session_state"

    def test_nav_pages_key_matches_home_page_constant(self) -> None:
        """Home page mirrors app._NAV_PAGES_KEY (drift contract).

        Page files cannot import the entry module without violating the
        layered architecture, so the shared session_state key is
        duplicated as a module constant in ``01_Home.py``.  This test
        pins the two literals together so a rename in one file is
        caught immediately.
        """
        from pred17ator.app import _NAV_PAGES_KEY

        home = _load_page("01_Home.py")
        assert home._NAV_PAGES_KEY == _NAV_PAGES_KEY, (
            "app.py and 01_Home.py disagree on the nav-pages "
            "session_state key — page-internal links will break."
        )

"""Streamlit entry point for pred17ator MVP UI (Doc #5, TASK-026).

Sets page configuration, injects the cyber-noir theme CSS, and renders
sidebar navigation links to every page in the MVP (Home, New Run,
Cockpit, Review, Publish, Cost).

Streamlit is imported at the module level because this file is executed
via ``streamlit run`` and never imported by application code.

References:
    - Doc #5 §3 (UI shell), §7 (Navigation)
    - Doc #5 §18.2 (Streamlit APIs)
    - ADR-0015 (Streamlit)
    - TASK-026 Phase C-1
"""

from __future__ import annotations

import streamlit as st
import structlog

from pred17ator.ui.theme import inject_theme_css

_log = structlog.get_logger(__name__)

# Sidebar navigation entries: (page_path, label, icon).
_NAV_LINKS: list[tuple[str, str, str]] = [
    (
        "src/pred17ator/ui/pages/01_Home.py",
        "Home",
        "🏠",
    ),
    (
        "src/pred17ator/ui/pages/02_New_Run.py",
        "New Run",
        "✨",
    ),
    (
        "src/pred17ator/ui/pages/03_Cockpit.py",
        "Cockpit",
        "🎛️",
    ),
    (
        "src/pred17ator/ui/pages/04_Review.py",
        "Review",
        "📋",
    ),
    (
        "src/pred17ator/ui/pages/05_Publish.py",
        "Publish",
        "🚀",
    ),
    (
        "src/pred17ator/ui/pages/06_Cost.py",
        "Cost",
        "💰",
    ),
]

_PAGE_TITLE = "pred17ator"
_PAGE_ICON = "🦁"
_HEADING = "pred17ator — AI Content Command Center"
_HINT = "Select an action from the sidebar to begin."


def main() -> None:
    """Render the pred17ator Streamlit app shell.

    Configures the page (wide layout, title, icon), injects the theme
    CSS, and populates the sidebar with navigation links.
    """
    st.set_page_config(
        page_title=_PAGE_TITLE,
        page_icon=_PAGE_ICON,
        layout="wide",
        initial_sidebar_state="expanded",
    )
    st.markdown(inject_theme_css(), unsafe_allow_html=True)

    with st.sidebar:
        st.title(_PAGE_TITLE)
        for path, label, icon in _NAV_LINKS:
            st.page_link(path, label=label, icon=icon)

    st.title(_HEADING)
    st.write(_HINT)
    _log.debug("app_rendered", nav_links=len(_NAV_LINKS))


if __name__ == "__main__":
    main()

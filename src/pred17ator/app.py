"""Streamlit entry point for pred17ator MVP UI (Doc #5, TASK-026).

Sets page configuration, injects the cyber-noir theme CSS, and registers
the six-page multipage navigation via the modern ``st.Page`` +
``st.navigation`` API (Streamlit >= 1.36).

The page files live under ``src/pred17ator/ui/pages/`` which is **not**
the Streamlit-auto-discovered ``pages/`` directory (that would have to
sit next to this entry script).  Auto-discovery therefore never
registered them, which made the previous ``st.page_link(<file path>)``
calls raise ``KeyError: 'url_pathname'``.  Registering each page
explicitly with ``st.Page`` resolves this.

The registered :class:`streamlit.navigation.streamlit.Page` objects are
published to ``st.session_state`` under :data:`_NAV_PAGES_KEY` so that
individual pages (e.g. the Home page's empty-state CTA) can build
``st.page_link`` affordances to sibling pages using the live Page
objects.

Streamlit is imported at the module level because this file is executed
via ``streamlit run`` and never imported by application code.

References:
    - Doc #5 §7 (Navigation), §18 (Streamlit Implementation Guidance), §18.2 (Streamlit APIs)
    - ADR-0015 (Streamlit)
    - TASK-026 Phase C-1
"""

from __future__ import annotations

import streamlit as st
import structlog

from pred17ator.ui.theme import inject_theme_css

_log = structlog.get_logger(__name__)

# Sidebar navigation entries: (page_path, label, icon).
#
# ``st.Page`` resolves the path RELATIVE TO THE MAIN SCRIPT'S PARENT
# DIRECTORY (``src/pred17ator/`` — see Streamlit ``navigation/page.py``
# ``main_script_parent``), not the current working directory.  The page
# files live at ``src/pred17ator/ui/pages/`` which, relative to this
# file's directory, is ``ui/pages/``.
_NAV_LINKS: list[tuple[str, str, str]] = [
    (
        "ui/pages/01_Home.py",
        "Home",
        "🏠",
    ),
    (
        "ui/pages/02_New_Run.py",
        "New Run",
        "✨",
    ),
    (
        "ui/pages/03_Cockpit.py",
        "Cockpit",
        "🎛️",
    ),
    (
        "ui/pages/04_Review.py",
        "Review",
        "📋",
    ),
    (
        "ui/pages/05_Publish.py",
        "Publish",
        "🚀",
    ),
    (
        "ui/pages/06_Cost.py",
        "Cost",
        "💰",
    ),
]

# ``st.session_state`` key under which the ``{label: StreamlitPage}``
# mapping is published for page-internal cross-links (e.g. Home → New
# Run).  The same literal is mirrored in ``01_Home.py`` and pinned by a
# contract test to prevent silent drift.
_NAV_PAGES_KEY = "_nav_pages"

_PAGE_TITLE = "pred17ator"
_PAGE_ICON = "🦁"


def main() -> None:
    """Render the pred17ator Streamlit app shell.

    Configures the page (wide layout, title, icon), injects the theme
    CSS, registers the six navigation pages via ``st.Page``, publishes
    them to ``st.session_state`` for page-internal links, and runs the
    active page via ``st.navigation``.

    The page objects are also kept in ``st.session_state`` so that pages
    can link to siblings via ``st.page_link(page_object, ...)`` — the
    only overload that works for non-auto-discovered pages.
    """
    st.set_page_config(
        page_title=_PAGE_TITLE,
        page_icon=_PAGE_ICON,
        layout="wide",
        initial_sidebar_state="expanded",
    )
    st.markdown(inject_theme_css(), unsafe_allow_html=True)

    pages = {label: st.Page(path, title=label, icon=icon) for path, label, icon in _NAV_LINKS}
    st.session_state[_NAV_PAGES_KEY] = pages

    with st.sidebar:
        st.title(_PAGE_TITLE)

    nav = st.navigation(list(pages.values()))
    nav.run()
    _log.debug("app_rendered", nav_pages=len(pages))


if __name__ == "__main__":
    main()

"""Home / Inbox page — active runs and pending reviews (Doc #5 S-02).

Displays two sections:
    1. **Active Runs** — one card per run showing thread id, phase, and
       cost.  When no runs exist, an empty-state CTA links to the New Run
       page.
    2. **Pending Reviews** — one card per review awaiting human approval.

Streamlit is imported lazily inside ``render()`` per TASK-026 KD-10.

References:
    - Doc #5 §7 S-02 (Home / Inbox)
    - TASK-026 Phase C-1
"""

from __future__ import annotations

from typing import Any

import structlog

_log = structlog.get_logger(__name__)

_ACTIVE_RUNS_KEY = "active_runs"
_PENDING_REVIEWS_KEY = "pending_reviews"

# session_state key + dict key under which ``app.py`` publishes the
# ``{label: StreamlitPage}`` navigation map.  Mirrored from
# ``pred17ator.app._NAV_PAGES_KEY`` and pinned by a contract test to
# prevent silent drift (page files cannot import the entry module
# without violating the layered architecture).
_NAV_PAGES_KEY = "_nav_pages"
_NEW_RUN_LABEL = "New Run"

_ACTIVE_RUNS_HEADER = "Active Runs"
_PENDING_REVIEWS_HEADER = "Pending Reviews"
_EMPTY_RUNS_MSG = "No active runs. Start one →"
_EMPTY_REVIEWS_MSG = "No pending reviews."
_START_CTA = "Start one"
_START_ICON = "✨"


def _render_run_card(run: dict[str, Any]) -> None:
    """Render a single active-run card.

    Args:
        run: Dict with ``thread_id``, ``phase``, and ``cost_usd`` keys.
    """
    import streamlit as st  # noqa: PLC0415 (lazy import per KD-10)

    thread_id = str(run.get("thread_id", "—"))
    phase = str(run.get("phase", "—"))
    cost = float(run.get("cost_usd", 0.0))
    st.markdown(f"**{thread_id}** · {phase} · ${cost:.2f}")


def _render_review_card(review: dict[str, Any]) -> None:
    """Render a single pending-review card.

    Args:
        review: Dict with ``thread_id`` key.
    """
    import streamlit as st  # noqa: PLC0415 (lazy import per KD-10)

    thread_id = str(review.get("thread_id", "—"))
    st.markdown(f"**{thread_id}** · awaiting review")


def render() -> None:
    """Render the Home / Inbox page.

    Reads ``active_runs`` and ``pending_reviews`` from
    ``st.session_state`` and renders cards or empty-state messages.
    """
    import streamlit as st  # noqa: PLC0415 (lazy import per KD-10)

    active_runs: list[dict[str, Any]] = st.session_state.get(
        _ACTIVE_RUNS_KEY,
        [],
    )
    pending_reviews: list[dict[str, Any]] = st.session_state.get(
        _PENDING_REVIEWS_KEY,
        [],
    )
    _log.debug(
        "home_render",
        active_runs=len(active_runs),
        pending_reviews=len(pending_reviews),
    )

    # --- Active Runs ---
    st.subheader(_ACTIVE_RUNS_HEADER)
    if active_runs:
        for run in active_runs:
            _render_run_card(run)
    else:
        nav_pages = st.session_state.get(_NAV_PAGES_KEY, {})
        new_run_page = nav_pages.get(_NEW_RUN_LABEL)
        if new_run_page is not None:
            # Production: app.py publishes the live StreamlitPage objects
            # so st.page_link can target the registered New Run page
            # (the file-path overload only works for auto-discovered
            # pages/, which does not apply here).
            st.page_link(new_run_page, label=_START_CTA, icon=_START_ICON)
        else:
            # Fallback (e.g. E2E fixture that renders the page in
            # isolation): show the plain empty-state message, whose text
            # still contains the "Start one" CTA wording.
            st.info(_EMPTY_RUNS_MSG)

    # --- Pending Reviews ---
    st.subheader(_PENDING_REVIEWS_HEADER)
    if pending_reviews:
        for review in pending_reviews:
            _render_review_card(review)
    else:
        st.info(_EMPTY_REVIEWS_MSG)


if __name__ == "__main__":
    render()

"""Human Review Checkpoint page (Doc #5 S-06).

Two-column layout:

    - **Left** — draft preview with per-platform tabs (Medium, WeChat, X).
    - **Right** — review panel (critic + safety + cost) with Approve /
      Revise / Reject buttons, plus a feedback text area with submit
      (AC-c).

When the Submit Feedback button is clicked, the feedback text is stored
in ``st.session_state["user_feedback"]`` as a dict with ``free_text``,
``sentiment``, and ``section_targets`` keys.

Streamlit is imported lazily inside ``render()`` per TASK-026 KD-10.

References:
    - Doc #5 §7 S-06 (Human Review Checkpoint)
    - Doc #5 §6.3 (ReviewPanel)
    - AC-c (feedback box)
    - BR-01 (no auto-publish behind safety gate)
    - TASK-026 Phase C-2
"""

from __future__ import annotations

from typing import Any, cast

import structlog

from pred17ator.ui.components.review_panel import render_review_panel
from pred17ator.ui.state_binding import (
    get_cost_summary,
    get_draft_preview,
    get_safety_status,
)

_log = structlog.get_logger(__name__)

# Column width ratio (left wider for draft preview).
_COL_RATIOS: list[int] = [3, 2]

# Platform tab labels (Doc #5 S-06 draft previews).
_PLATFORM_TABS: list[str] = ["Medium", "WeChat", "X"]

# Session-state keys.
_CRITIC_HISTORY_KEY: str = "critic_history"
_FEEDBACK_KEY: str = "user_feedback"

# UI text constants.
_FEEDBACK_LABEL: str = "Your feedback\u2026"
_SUBMIT_LABEL: str = "Submit Feedback"
_NO_DRAFT_MSG: str = "(no draft yet)"

_APPROVED_KEY: str = "human_approved"
_REVIEW_ACTION_KEY: str = "review_action"


def render() -> None:
    """Render the Human Review Checkpoint page.

    Reads draft, critic history, safety report, and cost data from
    ``st.session_state``.  Delegates the review panel to
    :func:`render_review_panel` and renders a feedback composer.
    """
    import streamlit as st

    # cast: SessionStateProxy behaves as a dict at runtime and in tests.
    state = cast("dict[str, Any]", st.session_state)

    # --- Derive data for review panel ---
    history: list[Any] = state.get(_CRITIC_HISTORY_KEY, [])
    critic_score: dict[str, Any] | None = history[-1] if history else None
    safety_status = get_safety_status(state)
    cost_summary = get_cost_summary(state)
    previews = get_draft_preview(state)

    _log.debug(
        "review_render",
        has_critic=critic_score is not None,
        safety_action=safety_status.get("action"),
        preview_count=len(previews),
    )

    # --- Callbacks ---
    def _on_approve() -> None:
        st.session_state[_APPROVED_KEY] = True

    def _on_revise() -> None:
        st.session_state[_REVIEW_ACTION_KEY] = "revise"

    def _on_reject() -> None:
        st.session_state[_REVIEW_ACTION_KEY] = "reject"

    # --- Two-column layout ---
    left_col, right_col = st.columns(_COL_RATIOS)

    # §1 Left — draft preview with platform tabs
    with left_col:
        tabs = st.tabs(_PLATFORM_TABS)
        _render_draft_tabs(tabs, previews)

    # §2 Right — review panel + feedback box
    with right_col:
        render_review_panel(
            critic_score=critic_score,
            safety_status=safety_status,
            cost_summary=cost_summary,
            on_approve=_on_approve,
            on_revise=_on_revise,
            on_reject=_on_reject,
        )

        # --- Feedback box (AC-c) ---
        feedback_text: str = st.text_area(_FEEDBACK_LABEL)
        if st.button(_SUBMIT_LABEL, type="primary"):
            st.session_state[_FEEDBACK_KEY] = {
                "free_text": feedback_text,
                "sentiment": "revise" if feedback_text.strip() else "approve",
                "section_targets": [],
            }
            st.session_state["review_action"] = "revise"
            st.session_state["human_approved"] = False
            _log.info(
                "feedback_stored",
                length=len(feedback_text),
            )
            st.toast("Feedback recorded. Re-run with revision from New Run page.")


def _render_draft_tabs(
    tabs: Any,
    previews: list[dict[str, Any]],
) -> None:
    """Populate the three platform draft-preview tabs.

    Args:
        tabs: Sequence of Streamlit tab context managers.
        previews: Output of :func:`get_draft_preview` — a list of
            per-platform preview dicts.

    References:
        Doc #5 S-06 (platform-specific draft previews).
    """
    import streamlit as st

    tab_map = dict(zip(_PLATFORM_TABS, tabs, strict=False))
    preview_map = {p["platform"]: p for p in previews if "platform" in p}

    for tab_name, platform_key in [
        ("Medium", "medium"),
        ("WeChat", "wechat"),
        ("X", "x"),
    ]:
        with tab_map[tab_name]:
            preview = preview_map.get(platform_key)
            if preview is None:
                st.markdown(_NO_DRAFT_MSG)
                continue
            title = str(preview.get("title", ""))
            st.markdown(
                f"**{title}**" if title else _NO_DRAFT_MSG,
            )
            subtitle = preview.get("subtitle")
            if subtitle:
                st.markdown(str(subtitle))
            summary = preview.get("summary")
            if summary:
                st.markdown(str(summary))
            posts = preview.get("thread_posts")
            if posts:
                for post in posts:
                    st.markdown(f"- {post}")


if __name__ == "__main__":
    render()

"""ReviewPanel organism — human-review screen (Doc #5 §6.3).

Composes three information sections — Critic rubric breakdown, Safety
verdict, and Cost summary — with a sticky action footer containing
Approve / Revise / Reject buttons.

When ``safety_status["action"] == "block"`` the Approve button is
disabled (BR-01: no auto-publish behind safety gate).

Streamlit is imported lazily inside the render function (TASK-026 KD-10).

References:
    - Doc #5 §6.3 (ReviewPanel)
    - Doc #5 §6.1 (review screen safety states)
    - BR-01 (no auto-publish)
    - TASK-026 Phase B continued
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

import structlog

if TYPE_CHECKING:
    from collections.abc import Callable

from pred17ator.ui.components.cost_meter import render_cost_meter
from pred17ator.ui.components.safety_banner import render_safety_banner
from pred17ator.ui.components.score_chip import render_score_chip
from pred17ator.ui.theme import DesignTokens

_log = structlog.get_logger(__name__)

# Safety action that forces the Approve button to be disabled.
_BLOCK_ACTION: str = "block"

# Default campaign budget cap (PRD §Cost).
_DEFAULT_CAP_USD: float = 20.0


def render_review_panel(
    critic_score: dict[str, Any] | None,
    safety_status: dict[str, Any],
    cost_summary: dict[str, Any],
    on_approve: Callable[..., Any] | None = None,
    on_revise: Callable[..., Any] | None = None,
    on_reject: Callable[..., Any] | None = None,
) -> None:
    """Render the human-review panel with critic, safety, cost, actions.

    The panel is divided into four regions:

    1. **Critic rubric** — when *critic_score* is ``None`` an
       ``"Awaiting review"`` placeholder is shown; otherwise the overall
       score chip and each rubric sub-score are rendered.
    2. **Safety banner** — delegates to :func:`render_safety_banner`
       using ``safety_status`` fields.
    3. **Cost summary** — delegates to :func:`render_cost_meter` using
       ``cost_summary`` fields.
    4. **Action footer** — Approve / Revise / Reject buttons.  The
       Approve button is disabled when the safety action is ``"block"``.

    Args:
        critic_score: Optional critic-output dict with ``overall_score``
            and ``rubric`` sub-score mapping.  ``None`` shows a
            placeholder.
        safety_status: Safety-verdict dict with ``action`` (``"block"``,
            ``"revise"``, ``"approve"``), optional ``passed``,
            ``flags``, and ``wechat_safe``.
        cost_summary: Cost dict with ``total_usd`` and ``cap_usd``.
        on_approve: Callback wired to the Approve button ``on_click``.
        on_revise: Callback wired to the Revise button ``on_click``.
        on_reject: Callback wired to the Reject button ``on_click``.

    References:
        Doc #5 §6.3 (ReviewPanel), §6.1 (safety states),
        BR-01 (no auto-publish).
    """
    import streamlit as st  # noqa: PLC0415 (lazy import per KD-10)

    safety_action = safety_status.get("action")
    _log.debug(
        "render_review_panel",
        has_critic=critic_score is not None,
        safety_action=safety_action,
    )

    # --- §1 Critic rubric breakdown ---
    _render_critic_section(critic_score)

    # --- §2 Safety verdict banner ---
    render_safety_banner(
        action=safety_action,
        passed=safety_status.get("passed"),
        flags=safety_status.get("flags"),
        wechat_safe=safety_status.get("wechat_safe"),
    )

    # --- §3 Cost summary ---
    render_cost_meter(
        total_usd=float(cost_summary.get("total_usd", 0.0)),
        cap_usd=float(cost_summary.get("cap_usd", _DEFAULT_CAP_USD)),
    )

    # --- §4 Action footer ---
    safety_blocked = safety_action == _BLOCK_ACTION
    col1, col2, col3 = st.columns(3)
    with col1:
        if st.button(
            "✅ Approve", on_click=on_approve, disabled=safety_blocked, use_container_width=True
        ):
            st.session_state["human_approved"] = True
            st.toast("Approved! Go to Publish page.")
    with col2:
        if st.button("📝 Revise", on_click=on_revise, use_container_width=True):
            st.session_state["review_action"] = "revise"
            st.session_state["human_approved"] = False
            st.toast("Marked for revision. Use the feedback box below.")
    with col3:
        if st.button("❌ Reject", on_click=on_reject, use_container_width=True):
            st.session_state["review_action"] = "reject"
            st.session_state["human_approved"] = False
            st.toast("Run rejected.")


def _render_critic_section(
    critic_score: dict[str, Any] | None,
) -> None:
    """Render the critic overall score and rubric sub-score rows.

    When *critic_score* is ``None`` an italic ``"Awaiting review"``
    placeholder is emitted instead.

    Args:
        critic_score: Critic-output dict or ``None``.

    References:
        Doc #5 §6.3 (ReviewPanel critic section).
    """
    import streamlit as st  # noqa: PLC0415 (lazy import per KD-10)

    if critic_score is None:
        st.markdown(
            f'<span style="color:'
            f'{DesignTokens.COLOR_TEXT_MUTED};font-style:italic;">'
            f"Awaiting review</span>",
            unsafe_allow_html=True,
        )
        return

    overall = critic_score.get("overall_score")
    if overall is not None:
        render_score_chip(float(overall))

    rubric = critic_score.get("rubric", {})
    if isinstance(rubric, dict):
        for criterion, score in rubric.items():
            st.markdown(
                f'<span style="color:'
                f'{DesignTokens.COLOR_TEXT_SECONDARY};">'
                f"**{criterion}**: {score}</span>",
                unsafe_allow_html=True,
            )

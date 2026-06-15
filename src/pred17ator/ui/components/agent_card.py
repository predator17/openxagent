"""AgentCard molecule — avatar + name + status dot + optional score chip.

Renders a compact card for one of the eleven specialised agents.  The
status dot colour follows the agent-state palette (Doc #5 §6.1 progress
dot).  When ``is_active`` is true the card receives the cyan glow ring
(``ELEV_GLOW_CYAN``) used to highlight the current node in the AgentSidebar
(Doc #5 §6.3).

Streamlit is imported lazily inside the render function (TASK-026 KD-10).

References:
    - Doc #5 §6.1 (progress dot, avatar), §6.2 (AgentCard), §6.3 (AgentSidebar)
    - Doc #5 §5.1 (colours), §5.5 (elevation glow)
    - TASK-026 Phase B
"""

from __future__ import annotations

import structlog

from pred17ator.ui.components.score_chip import render_score_chip
from pred17ator.ui.theme import DesignTokens

_log = structlog.get_logger(__name__)

# Agent status → semantic colour for the progress dot (Doc #5 §6.1).
_STATUS_COLOR: dict[str, str] = {
    "idle": DesignTokens.COLOR_TEXT_MUTED,
    "working": DesignTokens.COLOR_ACCENT_CYAN,
    "done": DesignTokens.COLOR_SEMANTIC_SUCCESS,
    "flagged": DesignTokens.COLOR_SEMANTIC_WARNING,
    "blocked": DesignTokens.COLOR_SEMANTIC_DANGER,
}

_VALID_STATUSES: frozenset[str] = frozenset(_STATUS_COLOR)


def render_agent_card(
    name: str,
    status: str,
    score: float | None = None,
    is_active: bool = False,
) -> None:
    """Render an agent card with name, status dot, optional score, and glow.

    Args:
        name: Human-readable agent label (e.g. ``"Writer"``).
        status: Agent state; one of ``"idle"``, ``"working"``, ``"done"``,
            ``"flagged"``, ``"blocked"`` (Doc #5 §6.1).
        score: Optional critic score; when provided a traffic-light
            :func:`render_score_chip` is emitted inside the card.
        is_active: When true, the card is highlighted with the cyan glow
            ring (``ELEV_GLOW_CYAN``) to mark the current node.

    Raises:
        ValueError: If ``status`` is not a recognised agent state.

    References:
        Doc #5 §6.2 (AgentCard), §5.5 (elevation glow), §6.1 (progress dot).
    """
    import streamlit as st  # noqa: PLC0415 (lazy import per KD-10)

    if status not in _VALID_STATUSES:
        msg = f"Unknown agent status: {status!r}"
        raise ValueError(msg)

    dot_color = _STATUS_COLOR[status]
    active_class = " agent-card--active-glow" if is_active else ""
    box_shadow = f"box-shadow:{DesignTokens.ELEV_GLOW_CYAN};" if is_active else ""
    _log.debug("render_agent_card", name=name, status=status, active=is_active)

    html = (
        f'<div class="agent-card{active_class}" '
        f'style="display:flex;align-items:center;gap:8px;padding:8px 12px;'
        f"border-radius:{DesignTokens.RADIUS_MD}px;"
        f"background:{DesignTokens.COLOR_BG_SURFACE_2};{box_shadow}"
        f'border:1px solid {DesignTokens.COLOR_BORDER_SUBTLE};">'
        f'<span class="agent-card__dot" style="width:8px;height:8px;'
        f'border-radius:50%;background:{dot_color};"></span>'
        f'<span class="agent-card__name" '
        f'style="color:{DesignTokens.COLOR_TEXT_PRIMARY};'
        f'font-weight:600;">{name}</span>'
        f'<span class="agent-card__status" '
        f'style="color:{DesignTokens.COLOR_TEXT_MUTED};'
        f'font-size:13px;">{status}</span>'
        f"</div>"
    )
    st.markdown(html, unsafe_allow_html=True)

    if score is not None:
        render_score_chip(score)

"""CycleMeter molecule — iteration counter with guard-rail coloring.

Shows ``"label current/max"`` with ``current`` filled segments and the
remaining empty segments.  The fill colour shifts as the counter
approaches its guard (Doc #5 §6.2):

    - ``current < max-1`` → cyan (``COLOR_ACCENT_CYAN``)
    - ``current ≥ max-1`` → amber (``COLOR_SEMANTIC_WARNING``)
    - ``current ≥ max``   → red (``COLOR_SEMANTIC_DANGER``)

Streamlit is imported lazily inside the render function (TASK-026 KD-10).

References:
    - Doc #5 §6.2 (CycleMeter)
    - Doc #5 §5.1 (colours)
    - HLD §8 (cycle bounds)
    - TASK-026 Phase B
"""

from __future__ import annotations

import structlog

from pred17ator.ui.theme import DesignTokens

_log = structlog.get_logger(__name__)


def cycle_color(current: int, max: int) -> str:  # noqa: A002 (max mirrors Doc #5 §6.2 contract)
    """Return the semantic colour for a cycle counter.

    Args:
        current: Current iteration count.
        max: Guard-rail maximum for this cycle key.

    Returns:
        A hex colour string: cyan (normal), amber (at guard-1),
        or red (at/over guard).

    References:
        Doc #5 §6.2 (CycleMeter colour shifts).
    """
    if current >= max:
        return DesignTokens.COLOR_SEMANTIC_DANGER
    if current >= max - 1:
        return DesignTokens.COLOR_SEMANTIC_WARNING
    return DesignTokens.COLOR_ACCENT_CYAN


def render_cycle_meter(
    label: str,
    current: int,
    max: int,  # noqa: A002 (mirrors Doc #5 §6.2 CycleMeterProps)
) -> None:
    """Render a cycle meter with filled/empty segments and guard coloring.

    Args:
        label: Cycle key (e.g. ``"editor_critic"``).
        current: Current iteration count (always ``>= 0``).
        max: Guard-rail maximum for this cycle key.

    References:
        Doc #5 §6.2 (CycleMeter), §5.1 (colours).
    """
    import streamlit as st  # noqa: PLC0415 (lazy import per KD-10)

    safe_max = max if max > 0 else 1
    filled = min(current, safe_max)
    empty = safe_max - filled
    color = cycle_color(current, safe_max)
    _log.debug(
        "render_cycle_meter",
        label=label,
        current=current,
        max=safe_max,
    )

    segments = [
        f'<span class="seg-filled" style="flex:1;height:6px;'
        f"border-radius:{DesignTokens.RADIUS_SM}px;background:{color};"
        f'"></span>'
        for _ in range(filled)
    ]
    segments.extend(
        f'<span class="seg-empty" style="flex:1;height:6px;'
        f"border-radius:{DesignTokens.RADIUS_SM}px;"
        f"background:{DesignTokens.COLOR_BG_SURFACE_3};"
        f'"></span>'
        for _ in range(empty)
    )

    html = (
        f'<div class="cycle-meter" '
        f'style="display:flex;flex-direction:column;gap:4px;">'
        f'<span class="cycle-meter__label" '
        f'style="color:{DesignTokens.COLOR_TEXT_SECONDARY};font-size:13px;">'
        f"{label} {current}/{safe_max}</span>"
        f'<div class="cycle-meter__bar" '
        f'style="display:flex;gap:4px;">{"".join(segments)}</div>'
        f"</div>"
    )
    st.markdown(html, unsafe_allow_html=True)

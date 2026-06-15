"""CostMeter molecule — campaign budget bar with status and breakdown.

Renders a horizontal bar from ``0`` to the cost cap and colours it by the
budget-consumption status (Doc #5 §6.2, mirroring
``state_binding._cost_status``):

    - ``pct < 0.80``  → normal  (cyan, ``COLOR_ACCENT_CYAN``)
    - ``pct ≥ 0.80``  → warning (amber, ``COLOR_SEMANTIC_WARNING``)
    - ``pct ≥ 1.0``   → over    (red,   ``COLOR_SEMANTIC_DANGER``)

When an ``agent_costs`` mapping is supplied a per-agent breakdown line is
rendered beneath the bar.

Streamlit is imported lazily inside the render function (TASK-026 KD-10).

References:
    - Doc #5 §6.2 (CostMeter)
    - Doc #5 §5.1 (colours)
    - PRD §Cost (LiteLLM budget cap)
    - TASK-026 Phase B
"""

from __future__ import annotations

import structlog

from pred17ator.ui.theme import DesignTokens

_log = structlog.get_logger(__name__)

# Warning threshold as a fraction of cap (named constant for PLR2004).
_WARN_PCT: float = 0.80

# Status → semantic colour token (Doc #5 §5.1).
_STATUS_COLOR: dict[str, str] = {
    "normal": DesignTokens.COLOR_ACCENT_CYAN,
    "warning": DesignTokens.COLOR_SEMANTIC_WARNING,
    "over": DesignTokens.COLOR_SEMANTIC_DANGER,
}


def cost_status(pct: float) -> str:
    """Map a budget-consumption fraction to a status label.

    Args:
        pct: ``total_usd / cap_usd`` (may exceed ``1.0``).

    Returns:
        ``"normal"`` (< 0.80), ``"warning"`` (≥ 0.80), or ``"over"`` (≥ 1.0).

    References:
        Doc #5 §6.2 (CostMeter), state_binding._cost_status.
    """
    if pct >= 1.0:
        return "over"
    if pct >= _WARN_PCT:
        return "warning"
    return "normal"


def render_cost_meter(
    total_usd: float,
    cap_usd: float = 20.0,
    agent_costs: dict[str, float] | None = None,
) -> None:
    """Render the campaign cost meter with optional per-agent breakdown.

    Args:
        total_usd: Cumulative spend in USD.
        cap_usd: Campaign budget cap in USD (default ``20.0`` per PRD).
        agent_costs: Optional ``{agent_name: usd}`` breakdown rendered as a
            line beneath the bar.

    References:
        Doc #5 §6.2 (CostMeter), §5.1 (colours).
    """
    import streamlit as st  # noqa: PLC0415 (lazy import per KD-10)

    pct = total_usd / cap_usd if cap_usd > 0 else 0.0
    status = cost_status(pct)
    color = _STATUS_COLOR[status]
    fill_pct = min(max(pct, 0.0), 1.0) * 100
    _log.debug(
        "render_cost_meter",
        total_usd=total_usd,
        cap_usd=cap_usd,
        pct=pct,
        status=status,
    )

    bar = (
        f'<div class="cost-meter__track" '
        f'style="width:100%;height:8px;border-radius:'
        f"{DesignTokens.RADIUS_SM}px;background:"
        f'{DesignTokens.COLOR_BG_SURFACE_3};">'
        f'<div class="cost-meter__fill" style="width:{fill_pct:.0f}%;'
        f"height:100%;border-radius:"
        f'{DesignTokens.RADIUS_SM}px;background:{color};"></div>'
        f"</div>"
    )
    label = (
        f'<span class="cost-meter__label" '
        f'style="color:{DesignTokens.COLOR_TEXT_SECONDARY};font-size:13px;">'
        f"${total_usd:.2f} / ${cap_usd:.2f} · {status} · "
        f"{pct * 100:.0f}%</span>"
    )

    breakdown = ""
    if agent_costs:
        items = ", ".join(f"{name}: ${amount:.2f}" for name, amount in agent_costs.items())
        breakdown = (
            f'<div class="cost-meter__breakdown" '
            f'style="color:{DesignTokens.COLOR_TEXT_MUTED};'
            f'font-size:13px;">{items}</div>'
        )

    html = (
        f'<div class="cost-meter" '
        f'style="display:flex;flex-direction:column;gap:4px;">'
        f"{label}{bar}{breakdown}</div>"
    )
    st.markdown(html, unsafe_allow_html=True)

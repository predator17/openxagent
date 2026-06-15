"""Cost Dashboard page — budget meter and breakdown (Doc #5 S-13).

Displays the campaign cost meter (via :func:`render_cost_meter`), a
per-agent cost breakdown, the explicit ``$20`` budget cap, and a
warning indicator when spend reaches ≥ 80 % of the cap.

Streamlit is imported lazily inside ``render()`` per TASK-026 KD-10.

References:
    - Doc #5 §7 S-13 (Cost Dashboard)
    - Doc #5 §6.2 (CostMeter)
    - PRD §Cost (LiteLLM budget cap, $20/campaign)
    - TASK-026 Phase C-1
"""

from __future__ import annotations

from typing import Any

import structlog

from pred17ator.ui.components.cost_meter import render_cost_meter

_log = structlog.get_logger(__name__)

_COST_SUMMARY_KEY = "cost_summary"
_DEFAULT_CAP_USD: float = 20.0
_WARN_PCT: float = 0.80

_HEADER = "Cost Dashboard"
_BREAKDOWN_HEADER = "**Per-agent breakdown**"
_CAP_LABEL = "**Campaign budget cap: ${cap:.0f}**"
_WARNING_MSG = "⚠️ Approaching budget cap!"


def render() -> None:
    """Render the Cost Dashboard page.

    Reads ``cost_summary`` from ``st.session_state``, delegates the bar
    visual to :func:`render_cost_meter`, renders a per-agent breakdown,
    shows the cap explicitly, and emits a warning at ≥ 80 %.
    """
    import streamlit as st  # noqa: PLC0415 (lazy import per KD-10)

    cost: dict[str, Any] = st.session_state.get(_COST_SUMMARY_KEY, {})
    total = float(cost.get("total_usd", 0.0))
    cap = float(cost.get("cap_usd", _DEFAULT_CAP_USD))
    agent_costs: dict[str, Any] = cost.get("agent_costs", {})

    _log.debug("cost_render", total=total, cap=cap, agents=len(agent_costs))

    st.subheader(_HEADER)
    render_cost_meter(
        total_usd=total,
        cap_usd=cap,
        agent_costs=agent_costs,
    )

    # --- Cap display ---
    st.markdown(_CAP_LABEL.format(cap=cap))

    # --- Per-agent breakdown ---
    if agent_costs:
        st.markdown(_BREAKDOWN_HEADER)
        for name, amount in agent_costs.items():
            st.markdown(f"- {name}: ${float(amount):.2f}")

    # --- Warning at ≥ 80 % of cap ---
    pct = total / cap if cap > 0 else 0.0
    if pct >= _WARN_PCT:
        st.warning(_WARNING_MSG)


if __name__ == "__main__":
    render()

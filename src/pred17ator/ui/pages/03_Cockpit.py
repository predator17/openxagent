"""Active Run Cockpit page — three-pane live view (Doc #5 S-04).

Displays the currently running campaign in a three-column layout:

    1. **Left pane** — AgentSidebar: one AgentCard per agent; the
       active agent (from ``routing_decision.next_node``) receives the
       cyan glow highlight.
    2. **Center pane** — ChatLane: human-feedback conversation messages.
    3. **Right pane** — Artefact deck with tabs for Draft, Visuals,
       Critique, Safety, Cost, and Trace.

A row of CycleMeter widgets sits above the panes, one per iteration
counter (``editor_critic``, ``researcher``, ``safety``, ``human_editor``).

Streamlit is imported lazily inside ``render()`` per TASK-026 KD-10.

References:
    - Doc #5 §7 S-04 (Active Run Cockpit)
    - Doc #5 §6.2 (CycleMeter, AgentCard), §6.3 (ChatLane)
    - TASK-026 Phase C-2
"""

from __future__ import annotations

import os
from typing import Any, cast

import structlog

from pred17ator.ui.components.agent_card import render_agent_card
from pred17ator.ui.components.chat_lane import render_chat_lane
from pred17ator.ui.components.cycle_meter import render_cycle_meter
from pred17ator.ui.state_binding import get_active_agent, get_cycle_meters

_log = structlog.get_logger(__name__)

# Column width ratio for the three panes (Doc #5 S-04 layout).
_COL_RATIOS: list[int] = [1, 2, 2]

# Artefact deck tab labels (Doc #5 S-04 right pane).
_TAB_LABELS: list[str] = [
    "Draft",
    "Visuals",
    "Critique",
    "Safety",
    "Cost",
    "Trace",
]

_AGENTS_KEY: str = "agents"
_CHAT_KEY: str = "chat_messages"
_DRAFT_KEY: str = "current_draft"

_ACTIVE_PLACEHOLDER: str = "(no artefact yet)"
_DRAFT_PLACEHOLDER: str = "(no draft yet)"


def render() -> None:
    """Render the Active Run Cockpit page.

    Reads agents, chat messages, routing decision, iteration counters,
    and current draft from ``st.session_state``.  Delegates visual
    rendering to :func:`render_agent_card`, :func:`render_chat_lane`,
    :func:`render_cycle_meter`, and Streamlit layout primitives.
    """
    import streamlit as st

    # cast: SessionStateProxy behaves as a dict at runtime and in tests.
    state = cast("dict[str, Any]", st.session_state)

    # --- Cycle meters row (top) ---
    meters = get_cycle_meters(state)
    for meter in meters:
        render_cycle_meter(
            label=meter["label"],
            current=meter["current"],
            max=meter["max"],
        )

    active_agent = get_active_agent(state)
    agents: list[dict[str, Any]] = state.get(_AGENTS_KEY, [])
    messages: list[dict[str, Any]] = state.get(_CHAT_KEY, [])
    draft: dict[str, Any] | None = state.get(_DRAFT_KEY)

    _log.debug(
        "cockpit_render",
        agents=len(agents),
        messages=len(messages),
        active_agent=active_agent,
        meters=len(meters),
    )

    # --- Three-pane layout ---
    left, center, right = st.columns(_COL_RATIOS)

    # §1 Left pane — Agent sidebar
    with left:
        for agent in agents:
            name = str(agent.get("name", ""))
            status = str(agent.get("status", "idle"))
            is_active = active_agent is not None and name.lower() == active_agent
            render_agent_card(
                name,
                status,
                is_active=is_active,
            )

    # §2 Center pane — Chat lane
    with center:
        render_chat_lane(messages)

    # §3 Right pane — Artefact deck
    with right:
        tabs = st.tabs(_TAB_LABELS)
        _render_artefact_tabs(tabs, draft)


def _render_artefact_tabs(
    tabs: Any,
    draft: dict[str, Any] | None,
) -> None:
    """Populate the six artefact tabs with content from session_state."""
    import streamlit as st

    tab_map = dict(zip(_TAB_LABELS, tabs, strict=False))

    # --- Draft ---
    with tab_map["Draft"]:
        if draft is not None:
            markdown = (
                draft.get("draft_markdown")
                if isinstance(draft, dict)
                else getattr(draft, "draft_markdown", None)
            )
            title = (
                getattr(getattr(draft, "medium", None), "title", "")
                if not isinstance(draft, dict)
                else ""
            )
            if not title and isinstance(draft, dict):
                title = (
                    draft.get("medium", {}).get("title", "")
                    if isinstance(draft.get("medium"), dict)
                    else ""
                )
            st.markdown(f"**{title}**" if title else _DRAFT_PLACEHOLDER)
            if markdown:
                st.markdown(markdown)
        else:
            st.markdown(_DRAFT_PLACEHOLDER)

    # --- Visuals ---
    with tab_map["Visuals"]:
        visuals = st.session_state.get("visual_assets")
        if visuals:
            st.write(f"Provider: {getattr(visuals, 'fallback_used', 'N/A')}")
            st.write(f"Avg CLIP: {getattr(visuals, 'avg_clip_similarity', 'N/A')}")
        else:
            st.markdown("(visual generation skipped — stub)")

    # --- Critique ---
    with tab_map["Critique"]:
        critic_history = st.session_state.get("critic_history") or []
        if critic_history:
            last = critic_history[-1]
            score = getattr(last, "overall_score", "?")
            band = getattr(last, "quality_band", "?")
            st.write(f"**Score:** {score}/100 ({band})")
            rubric = getattr(last, "rubric", [])
            if rubric:
                for r in rubric:
                    dim = getattr(r, "dimension", "?")
                    sc = getattr(r, "score", "?")
                    st.write(f"- {dim}: {sc}")
        else:
            st.markdown("(no critique yet)")

    # --- Safety ---
    with tab_map["Safety"]:
        safety = st.session_state.get("safety_report")
        if safety:
            action = getattr(safety, "recommended_action", "?")
            risk = getattr(safety, "risk_score", "?")
            passed = getattr(safety, "passed", "?")
            st.write(f"**Action:** {action}")
            st.write(f"**Risk score:** {risk}")
            st.write(f"**Passed:** {passed}")
        else:
            st.markdown("(safety not evaluated)")

    # --- Cost ---
    with tab_map["Cost"]:
        cost = st.session_state.get("cost_summary", {})
        total = cost.get("total_usd", 0.0)
        cap = float(os.environ.get("PRED17_COST_CAP_USD", "20.0"))
        pct = (total / cap * 100) if cap > 0 else 0
        st.write(f"**Total:** ${total:.4f} / ${cap:.2f} ({pct:.1f}%)")

    # --- Trace ---
    with tab_map["Trace"]:
        result = st.session_state.get("pipeline_result")
        if result:
            rd = result.get("routing_decision")
            if rd:
                st.write(f"**Last route:** {getattr(rd, 'next_node', '?')}")
            ic = result.get("iteration_count", {})
            if ic:
                st.write("**Iteration counts:**")
                for k, v in ic.items():
                    st.write(f"- {k}: {v}")
        else:
            st.markdown("(no trace data)")


if __name__ == "__main__":
    render()

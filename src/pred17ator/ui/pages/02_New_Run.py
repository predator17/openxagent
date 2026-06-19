"""New Run page — demand composer and topic proposals (Doc #5 S-03).

Provides a text-area where the user enters a natural-language content
demand, a submit button that stores the demand into ``session_state``,
and — when topic proposals exist in ``session_state`` — delegates to
:func:`render_topic_proposal_grid`.

Streamlit is imported lazily inside ``render()`` per TASK-026 KD-10.

References:
    - Doc #5 §7 S-03 (New Run)
    - TASK-026 Phase C-1
"""

from __future__ import annotations

from typing import Any

import structlog

from pred17ator.ui.components.topic_proposal_grid import (
    render_topic_proposal_grid,
)

_log = structlog.get_logger(__name__)

_DEMAND_PROMPT = "Enter your content demand…"
_SUBMIT_LABEL = "Submit"
_USER_DEMAND_KEY = "user_demand"
_TOPIC_PROPOSALS_KEY = "topic_proposals"
_HEADER = "New Run"


def render() -> None:
    """Render the New Run page.

    Shows a demand composer (``st.text_area``), a submit button that
    stores the entered text into ``session_state["user_demand"]``, and
    any topic proposals via :func:`render_topic_proposal_grid`.
    """
    import streamlit as st  # noqa: PLC0415 (lazy import per KD-10)

    st.subheader(_HEADER)

    # ADR-0035: user-selectable diffusion model.
    _visual_provider_key = "visual_provider"
    _default_provider = "google.imagen-3"
    st.selectbox(
        "Diffusion Model (for visuals):",
        options=[
            "google.imagen-3",
            "grok.imagine",
            "flux.local",
        ],
        index=0,
        help="Select the diffusion model for image generation (ADR-0035).",
        key=_visual_provider_key,
    )
    # Propagate to env for the VisualArtist agent to read (ADR-0035).
    import os  # noqa: PLC0415

    os.environ["PRED17_VISUAL_PROVIDER"] = st.session_state.get(  # noqa: TID251
        _visual_provider_key, _default_provider
    )

    demand: str = st.text_area(_DEMAND_PROMPT)

    if st.button(_SUBMIT_LABEL):
        st.session_state[_USER_DEMAND_KEY] = demand
        _log.info("demand_stored", length=len(demand))

    proposals: list[dict[str, Any]] = st.session_state.get(
        _TOPIC_PROPOSALS_KEY,
        [],
    )
    if proposals:
        render_topic_proposal_grid(proposals)


if __name__ == "__main__":
    render()

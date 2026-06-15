"""TopicProposalGrid organism — topic-selection card grid (Doc #5 §6.3).

Renders up to three topic-proposal cards in a Streamlit ``st.columns``
layout.  Each card shows the proposal title, angle, a cyan virality pill,
a violet mood-alignment pill, and a "Choose" button.  An empty proposal
list yields an ``st.info`` placeholder.

Streamlit is imported lazily inside the render function (TASK-026 KD-10).

References:
    - Doc #5 §6.3 (TopicProposalGrid)
    - Doc #5 §5.1 (accent colours for pills)
    - TASK-026 Phase B continued
"""

from __future__ import annotations

from typing import Any

import structlog

from pred17ator.ui.theme import DesignTokens

_log = structlog.get_logger(__name__)

# Maximum number of proposal columns (Doc #5 §6.3 grid layout).
_MAX_COLS: int = 3


def render_topic_proposal_grid(
    proposals: list[dict[str, Any]],
) -> None:
    """Render up to three topic-proposal cards in a column grid.

    Each card displays the proposal ``title``, ``angle``, a cyan
    ``virality_score`` pill, a violet ``mood_alignment`` pill, and a
    ``Choose`` button.  When *proposals* is empty an ``st.info``
    placeholder is shown instead.

    Args:
        proposals: List of proposal dicts, each expected to contain
            ``title``, ``angle``, ``virality_score`` and
            ``mood_alignment`` keys.  Missing keys fall back to
            sensible defaults.

    References:
        Doc #5 §6.3 (TopicProposalGrid), §5.1 (accent colours).
    """
    import streamlit as st  # noqa: PLC0415 (lazy import per KD-10)

    if not proposals:
        st.info("No proposals yet")
        _log.debug("render_topic_proposal_grid", count=0)
        return

    n = min(len(proposals), _MAX_COLS)
    cols = st.columns(n)
    _log.debug("render_topic_proposal_grid", count=len(proposals), cols=n)

    for idx, (col, proposal) in enumerate(zip(cols, proposals, strict=False)):
        title = str(proposal.get("title", "Untitled"))
        angle = str(proposal.get("angle", ""))
        virality = float(proposal.get("virality_score", 0.0))
        mood = float(proposal.get("mood_alignment", 0.0))

        with col:
            # --- Title ---
            st.markdown(f"**{title}**")

            # --- Angle (secondary text) ---
            if angle:
                st.markdown(
                    f'<span style="color:'
                    f"{DesignTokens.COLOR_TEXT_SECONDARY};"
                    f'font-size:13px;">{angle}</span>',
                    unsafe_allow_html=True,
                )

            # --- Virality pill (cyan) ---
            st.markdown(
                f'<span class="pill pill--virality" '
                f'style="display:inline-block;padding:2px 8px;'
                f"border-radius:{DesignTokens.RADIUS_PILL}px;"
                f"background:{DesignTokens.COLOR_ACCENT_CYAN};"
                f"color:{DesignTokens.COLOR_BG_CANVAS};"
                f'font-weight:600;">'
                f"Virality {virality:.0%}</span>",
                unsafe_allow_html=True,
            )

            # --- Mood pill (violet) ---
            st.markdown(
                f'<span class="pill pill--mood" '
                f'style="display:inline-block;padding:2px 8px;'
                f"border-radius:{DesignTokens.RADIUS_PILL}px;"
                f"background:{DesignTokens.COLOR_ACCENT_VIOLET};"
                f"color:{DesignTokens.COLOR_BG_CANVAS};"
                f'font-weight:600;">'
                f"Mood {mood:.0%}</span>",
                unsafe_allow_html=True,
            )

            # --- Choose button ---
            st.button("Choose", key=f"topic-choose-{idx}")

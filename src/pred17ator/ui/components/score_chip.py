"""ScoreChip atom — renders a critic score with traffic-light coloring.

The chip displays the numeric 0-100 score on a coloured pill whose band
follows the quality-band thresholds shared with the pure selector
``state_binding._band_for_score`` (Doc #7 §10):

    - ``< 70``  → red   (``COLOR_SEMANTIC_DANGER``)
    - ``70-84`` → amber (``COLOR_SEMANTIC_WARNING``)
    - ``≥ 85``  → green (``COLOR_SEMANTIC_SUCCESS``)

Streamlit is imported lazily inside the render function so that importing
this module never initialises the Streamlit runtime (TASK-026 KD-10).

References:
    - Doc #5 §6.1 (Score chip atom), §5.1 (semantic colours)
    - Doc #7 §10 (quality bands)
    - TASK-026 Phase B
"""

from __future__ import annotations

import structlog

from pred17ator.ui.theme import DesignTokens

_log = structlog.get_logger(__name__)

# Quality-band thresholds (Doc #7 §10).  Kept as named constants to satisfy
# ruff PLR2004 (no magic values in comparisons).
_BAND_RED_CEIL: float = 70.0
_BAND_AMBER_CEIL: float = 85.0

# Band → semantic colour token (Doc #5 §5.1).
_BAND_COLOR: dict[str, str] = {
    "red": DesignTokens.COLOR_SEMANTIC_DANGER,
    "amber": DesignTokens.COLOR_SEMANTIC_WARNING,
    "green": DesignTokens.COLOR_SEMANTIC_SUCCESS,
}


def band_for_score(score: float) -> str:
    """Map a 0-100 score to a traffic-light band.

    Args:
        score: Critic overall score in the range ``[0, 100]``.

    Returns:
        One of ``"red"`` (< 70), ``"amber"`` (70-84), ``"green"`` (≥ 85).

    References:
        Doc #5 §6.1, Doc #7 §10.
    """
    if score < _BAND_RED_CEIL:
        return "red"
    if score < _BAND_AMBER_CEIL:
        return "amber"
    return "green"


def render_score_chip(score: float) -> None:
    """Render a critic score chip with traffic-light coloring.

    Emits a single ``<span>`` via ``st.markdown(unsafe_allow_html=True)``
    whose background uses the semantic colour for the score's band and
    whose text is the rounded integer score.

    Args:
        score: Critic overall score in the range ``[0, 100]``.

    References:
        Doc #5 §6.1 (Score chip), §5.1 (semantic colours).
    """
    import streamlit as st  # noqa: PLC0415 (lazy import per KD-10)

    band = band_for_score(score)
    color = _BAND_COLOR[band]
    display = f"{score:.0f}"
    _log.debug("render_score_chip", score=score, band=band)
    html = (
        f'<span class="score-chip score-chip-{band}" '
        f'style="display:inline-block;padding:2px 10px;'
        f"border-radius:{DesignTokens.RADIUS_PILL}px;"
        f"background:{color};color:{DesignTokens.COLOR_BG_CANVAS};"
        f'font-weight:600;">{display}</span>'
    )
    st.markdown(html, unsafe_allow_html=True)

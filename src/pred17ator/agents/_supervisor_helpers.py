"""Supervisor helper functions -- best-draft derivation and utilities.

Extracted from supervisor.py to keep file sizes within Doc #6 limits.

References:
    - PRD EC-04d (score oscillation)
    - HLD S7
    - Doc #7 S12.2
"""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from pred17ator.graph.state import GraphState
    from pred17ator.models.writer import WriterOutput


def derive_last_best_draft(
    state: GraphState,
) -> WriterOutput | None:
    """Find the draft with the highest critic score (EC-04d).

    Each entry in ``draft_history`` corresponds to the same index in
    ``critic_history`` (each edit produces one critic evaluation).
    Returns the ``draft_history`` entry whose matching
    ``critic_history`` entry has the highest ``overall_score``.

    Args:
        state: Current GraphState.

    Returns:
        Best-scoring ``WriterOutput`` or ``None`` when insufficient
        data exists.
    """
    critic_history = state.get("critic_history", [])
    draft_history = state.get("draft_history", [])

    if not critic_history or not draft_history:
        return None

    # Find the index of the best-scoring critic entry that has a
    # corresponding draft.
    best_idx: int | None = None
    best_score: float = -1.0
    for i, critic in enumerate(critic_history):
        if i < len(draft_history) and critic.overall_score > best_score:
            best_score = critic.overall_score
            best_idx = i

    if best_idx is not None and best_idx < len(draft_history):
        return draft_history[best_idx]

    return None

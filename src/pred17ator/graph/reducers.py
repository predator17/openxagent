"""GraphState reducers — add_messages, operator.add, and overwrite dispatch.

References:
    - PRD §Data Models — GraphState
    - HLD §6.1 (GraphState verbatim)
    - BR-02, BR-15
"""

from __future__ import annotations

import operator
from typing import TYPE_CHECKING, Any

from langgraph.graph.message import add_messages

if TYPE_CHECKING:
    from collections.abc import Callable

_BAD_RIGHT_TYPE_MSG = "messages reducer expects a list, got {}"


def _messages_reducer(left: Any, right: Any) -> Any:  # noqa: ANN401
    """Thin wrapper around ``add_messages`` with input validation.

    LangGraph's ``add_messages`` requires both arguments to be non-None.
    In an initial state the left side may be ``None``; coerce to ``[]``.

    The right-hand side must be a list (of BaseMessage or compatible
    objects).  A bare string or other non-list scalar is rejected with
    TypeError to catch programming errors early.
    """
    if left is None:
        left = []
    if not isinstance(right, list):
        raise TypeError(_BAD_RIGHT_TYPE_MSG.format(type(right).__name__))
    return add_messages(left, right)


def _overwrite(_old: Any, new: Any) -> Any:  # noqa: ANN401
    """Overwrite reducer — returns *new*, discarding *old*."""
    return new


# REDUCERS maps every GraphState field name to its reducer function.
# Append fields use _messages_reducer (messages) or operator.add (histories).
# Overwrite fields use the identity _overwrite function.
REDUCERS: dict[str, Callable[[Any, Any], Any]] = {
    # Group A: Conversation & user intent
    "messages": _messages_reducer,
    "user_demand": _overwrite,
    # Group B: Current artefacts (overwrite per pass)
    "topic_proposal": _overwrite,
    "research_brief": _overwrite,
    "current_draft": _overwrite,
    "visual_assets": _overwrite,
    "safety_report": _overwrite,
    "human_approved": _overwrite,
    "published": _overwrite,
    "last_best_draft": _overwrite,
    "phase3_enabled": _overwrite,
    # Group C: Append-only histories
    "critic_history": operator.add,
    "feedback_history": operator.add,
    "draft_history": operator.add,
    # Group D: Routing & cycle control (overwrite, BR-02 protected)
    "routing_decision": _overwrite,
    "iteration_count": _overwrite,
}

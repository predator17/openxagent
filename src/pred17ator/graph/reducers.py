"""GraphState reducers — add_messages, operator.add, and overwrite dispatch.

References:
    - PRD §Data Models — GraphState
    - HLD §6.1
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
    """Thin wrapper around ``add_messages`` with input validation."""
    if left is None:
        left = []
    if not isinstance(right, list):
        raise TypeError(_BAD_RIGHT_TYPE_MSG.format(type(right).__name__))
    return add_messages(left, right)


def _overwrite(_old: Any, new: Any) -> Any:  # noqa: ANN401
    """Overwrite reducer — returns *new*, discarding *old*."""
    return new


# REDUCERS maps every GraphState field name to its reducer function.
REDUCERS: dict[str, Callable[[Any, Any], Any]] = {
    # Group A: Conversation & run configuration
    "messages": _messages_reducer,
    "user_demand": _overwrite,
    "thread_id": _overwrite,
    "post_mode": _overwrite,
    "llm_provider": _overwrite,
    "reasoning_model": _overwrite,
    "image_model": _overwrite,
    "video_model": _overwrite,
    "thinking_level": _overwrite,
    # Group B: Current artefacts & control flags (overwrite per pass)
    "topic_proposal": _overwrite,
    "topic_alternatives": _overwrite,
    "selected_topic_index": _overwrite,
    "topic_confirmed": _overwrite,
    "pause_for_topic_selection": _overwrite,
    "research_brief": _overwrite,
    "current_draft": _overwrite,
    "edited_thread_posts": _overwrite,
    "visual_assets": _overwrite,
    "visual_references": _overwrite,
    "visual_attempted": _overwrite,
    "generate_images": _overwrite,
    "generate_video": _overwrite,
    "image_count": _overwrite,
    "safety_report": _overwrite,
    "safety_agent_enabled": _overwrite,
    "human_approved": _overwrite,
    "revision_requested": _overwrite,
    "last_notified_draft_hash": _overwrite,
    "dry_run": _overwrite,
    "published": _overwrite,
    "analytics_report": _overwrite,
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

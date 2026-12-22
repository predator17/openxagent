"""GraphState TypedDict + reducers — single source of truth for graph state.

All fields written by any node (including checkpoints, VisualArtist, Safety,
and PerformanceAnalyst) are explicitly declared here so LangGraph never
silently drops state channels.

References:
    - PRD §Data Models — GraphState
    - HLD §6.1, §4.3
    - BR-02, BR-15
"""

from __future__ import annotations

import operator
from typing import Annotated, Any, Literal, TypedDict

# Runtime imports required for LangGraph StateGraph's get_type_hints().
from langchain_core.messages import BaseMessage  # noqa: TC002
from langgraph.graph.message import add_messages

from pred17ator.graph.reducers import REDUCERS
from pred17ator.models.analyst import AnalyticsReport  # noqa: TC001
from pred17ator.models.base import _ITERATION_KEY_VALUES as _ITERATION_KEYS
from pred17ator.models.critic import CriticOutput  # noqa: TC001
from pred17ator.models.research import ResearchBrief  # noqa: TC001
from pred17ator.models.routing import RoutingDecision  # noqa: TC001
from pred17ator.models.safety import SafetyOutput  # noqa: TC001
from pred17ator.models.scout import TopicProposal  # noqa: TC001
from pred17ator.models.user import UserFeedback  # noqa: TC001
from pred17ator.models.visual import VisualOutput  # noqa: TC001
from pred17ator.models.writer import WriterOutput  # noqa: TC001

# ---------------------------------------------------------------------------
# Type aliases
# ---------------------------------------------------------------------------

IterationCounters = dict[str, int]

DEFAULT_ITERATION_COUNT: IterationCounters = dict.fromkeys(_ITERATION_KEYS, 0)

# BR-02 protected fields — only Supervisor may mutate these.
_PROTECTED_FIELDS: frozenset[str] = frozenset(
    {"iteration_count", "routing_decision"},
)


class GraphState(TypedDict, total=False):
    """LangGraph checkpoint state — X-only full pipeline."""

    # --- Group A: Conversation & run intent (checkpointed) ---
    messages: Annotated[list[BaseMessage], add_messages]
    user_demand: str | None
    thread_id: str | None
    post_mode: Literal["thread", "single"] | None
    llm_provider: Literal["openrouter", "gemini"] | None
    reasoning_model: str | None
    image_model: str | None
    video_model: str | None
    thinking_level: str | None

    # --- Group B: Current artefacts & run flags (overwrite per pass) ---
    topic_proposal: TopicProposal | None
    topic_alternatives: list[TopicProposal]
    selected_topic_index: int | None
    topic_confirmed: bool | None
    pause_for_topic_selection: bool | None
    research_brief: ResearchBrief | None
    current_draft: WriterOutput | None
    edited_thread_posts: list[str] | None
    visual_assets: VisualOutput | None
    visual_references: list[str]
    visual_attempted: bool | None
    generate_images: bool | None
    generate_video: bool | None
    image_count: int | None
    safety_report: SafetyOutput | None
    safety_agent_enabled: bool | None
    human_approved: bool | None
    revision_requested: bool | None
    last_notified_draft_hash: str | None
    dry_run: bool | None
    published: bool | None
    analytics_report: AnalyticsReport | None
    last_best_draft: WriterOutput | None
    phase3_enabled: bool | None

    # --- Group C: Append-only histories (reducer = list concat) ---
    critic_history: Annotated[list[CriticOutput], operator.add]
    feedback_history: Annotated[list[UserFeedback], operator.add]
    draft_history: Annotated[list[WriterOutput], operator.add]

    # --- Group D: Routing & cycle control (BR-02 Supervisor-only) ---
    routing_decision: RoutingDecision | None
    iteration_count: IterationCounters


class EphemeralState(TypedDict, total=False):
    """Non-checkpointed transient state — rebuilt on graph resume."""

    tool_cache: dict[str, object]
    prompt_render_buffer: dict[str, str]


def _apply_reducer(
    field: str,
    prev_value: Any,  # noqa: ANN401
    new_value: Any,  # noqa: ANN401
) -> Any:  # noqa: ANN401
    """Apply the correct reducer for *field* to merge *prev* and *new*."""
    reducer = REDUCERS.get(field)
    if reducer is None:
        return new_value
    if prev_value is None:
        prev_value = []
    return reducer(prev_value, new_value)


def merge_state(
    prev: GraphState,
    partial: dict[str, object],
    *,
    caller: str,
) -> GraphState:
    """Merge *partial* into *prev* using reducer dispatch with BR-02 enforcement."""
    if caller != "supervisor":
        violations = set(partial.keys()) & _PROTECTED_FIELDS
        if violations:
            violation_names = ", ".join(sorted(violations))
            _msg = (
                f"BR-02 violation: caller '{caller}' attempted to mutate "
                f"protected field(s): {violation_names}. "
                f"Only 'supervisor' may write these fields."
            )
            raise RuntimeError(_msg)

    result: dict[str, object] = dict(prev)
    for field, new_value in partial.items():
        prev_value = result.get(field)
        result[field] = _apply_reducer(field, prev_value, new_value)

    return result  # type: ignore[return-value]

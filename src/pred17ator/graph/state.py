"""GraphState TypedDict + reducers — single source of truth for graph state.

References:
    - PRD §Data Models — GraphState
    - HLD §6.1 (GraphState verbatim), §4.3 (allowed reads/writes)
    - Doc #7 §5 (GraphState frozen anchor — Annotated reducers,
      byte-for-byte parity asserted by CT-graphstate-001)
    - BR-02, BR-15
    - ATs: AT-094..AT-100
"""

from __future__ import annotations

import operator
from typing import Annotated, Any, TypedDict

# Runtime imports required for LangGraph StateGraph's get_type_hints().
# These cannot be in TYPE_CHECKING because LangGraph resolves annotations
# at runtime to build its channel schema.
from langchain_core.messages import BaseMessage  # noqa: TC002
from langgraph.graph.message import add_messages

from pred17ator.graph.reducers import REDUCERS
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

# Default iteration_count with all IterationKey keys zeroed.
# Keys are imported from models/base.py (_ITERATION_KEY_VALUES).
DEFAULT_ITERATION_COUNT: IterationCounters = dict.fromkeys(_ITERATION_KEYS, 0)

# BR-02 protected fields — only Supervisor may mutate these.
_PROTECTED_FIELDS: frozenset[str] = frozenset(
    {"iteration_count", "routing_decision"},
)


class GraphState(TypedDict, total=False):
    """LangGraph checkpoint state — 16 fields per HLD §6.1 + Doc #7 §5.

    All fields are optional (``total=False``) because nodes populate
    incrementally; initial state is an empty dict.

    Reducer rules (declared via ``Annotated[type, reducer]`` so LangGraph
    reads them natively from the type hints — Doc #7 §5 frozen anchor;
    CT-graphstate-001 asserts byte-for-byte parity):

        * ``messages``            -> ``Annotated[..., add_messages]``
        * ``critic_history``      -> ``Annotated[..., operator.add]``
        * ``feedback_history``    -> ``Annotated[..., operator.add]``
        * ``draft_history``       -> ``Annotated[..., operator.add]``
        * All other fields -> overwrite (last-write-wins; bare types).
        * ``iteration_count``, ``routing_decision`` -> BR-02 single-writer
          (Supervisor only; enforced by ``merge_state`` on the manual-merge
          path and by the BR-02 runtime wrapper in ``graph/builder.py`` on
          the LangGraph native-reducer path — audit F-19/F-27).
    """

    # --- Group A: Conversation & user intent (checkpointed) ---
    messages: Annotated[list[BaseMessage], add_messages]
    user_demand: str | None

    # --- Group B: Current artefacts (checkpointed; overwrite per pass) ---
    topic_proposal: TopicProposal | None
    research_brief: ResearchBrief | None
    current_draft: WriterOutput | None
    visual_assets: VisualOutput | None
    safety_report: SafetyOutput | None
    human_approved: bool | None
    published: bool | None
    # EC-04d (score oscillation): best-scoring draft snapshot, written by
    # Supervisor. NOTE: extends the Doc #7 §5 anchor (14 -> 16 fields);
    # CT-graphstate-001 and Doc #7 §5 MUST be amended in lockstep
    # (audit F-25 — Supervisor already wrote this key; without the channel
    # LangGraph raises InvalidUpdateError on the oscillation path).
    last_best_draft: WriterOutput | None
    # Phase-3 gate read by routing rule P3 (audit F-26 — previously read
    # but undeclared, so the analyst gate could never be enabled).
    phase3_enabled: bool | None

    # --- Group C: Append-only histories (checkpointed; reducer = list concat) ---
    critic_history: Annotated[list[CriticOutput], operator.add]
    feedback_history: Annotated[list[UserFeedback], operator.add]
    draft_history: Annotated[list[WriterOutput], operator.add]

    # --- Group D: Routing & cycle control (checkpointed) ---
    routing_decision: RoutingDecision | None
    iteration_count: IterationCounters


class EphemeralState(TypedDict, total=False):
    """Non-checkpointed transient state — rebuilt on graph resume.

    Fields:
        tool_cache: In-memory tool result cache (avoids redundant calls).
        prompt_render_buffer: Rendered prompts awaiting LLM dispatch.
    """

    tool_cache: dict[str, object]
    prompt_render_buffer: dict[str, str]


def _apply_reducer(
    field: str,
    prev_value: Any,  # noqa: ANN401
    new_value: Any,  # noqa: ANN401
) -> Any:  # noqa: ANN401
    """Apply the correct reducer for *field* to merge *prev* and *new*.

    Uses the ``REDUCERS`` dispatch table from :mod:`pred17ator.graph.reducers`.
    For append fields (``messages``, ``critic_history``,
    ``feedback_history``, ``draft_history``),
    a ``None`` previous value is coerced to ``[]`` before dispatch.
    """
    reducer = REDUCERS.get(field)
    if reducer is None:
        # Unknown field — overwrite semantics (new value wins).
        return new_value
    # Append semantics — coerce None prev to empty list.
    if prev_value is None:
        prev_value = []
    return reducer(prev_value, new_value)


def merge_state(
    prev: GraphState,
    partial: dict[str, object],
    *,
    caller: str,
) -> GraphState:
    """Merge *partial* into *prev* using reducer dispatch.

    This mirrors LangGraph's Annotated reducer semantics at runtime:

    * Append fields (``messages``, ``critic_history``,
      ``feedback_history``, ``draft_history``)
      are concatenated via their reducers (``add_messages`` or
      ``operator.add``).
    * All other fields use last-write-wins (overwrite).
    * BR-02: if *caller* is not ``"supervisor"`` and *partial* contains
      ``iteration_count`` or ``routing_decision``, raises
      :class:`RuntimeError`.

    Args:
        prev: Previous GraphState (may be empty dict for initial state).
        partial: Partial update to apply.
        caller: Name of the calling agent node (e.g. ``"supervisor"``,
            ``"writer"``).

    Returns:
        New GraphState dict with *partial* merged into *prev*.

    Raises:
        RuntimeError: BR-02 violation — non-Supervisor attempted to mutate
            a protected field.
    """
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

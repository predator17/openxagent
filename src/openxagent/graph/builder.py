"""Full X-only hub-and-spoke StateGraph builder (HLD §5.2).

Wires Guard, Supervisor, Scout, TopicSelector, Topic Selection Checkpoint,
Researcher, Writer, VisualArtist, Editor, Critic, SafetyAgent, Human Checkpoint,
X Publisher, and optional PerformanceAnalyst into a single LangGraph StateGraph
backed by ``AsyncSqliteSaver`` (or any injected ``BaseCheckpointSaver``).

Fixes audit C-06: ``visual``, ``safety``, ``analyst``, and ``topic_checkpoint``
are first-class wired nodes rather than dead code raising
``PhaseNotImplementedError``.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable, Coroutine
from typing import TYPE_CHECKING, Any, cast

from langgraph.graph import END, StateGraph

from openxagent.graph._edges import (
    ALL_SPOKE_NODES,
    CORE_SPOKE_NODES,
    GUARD_NODE,
    OPTIONAL_SPOKE_NODES,
    PHASE1_SPOKE_NODES,
    PHASE2_3_NODES,
    SUPERVISOR_NODE,
)
from openxagent.graph.cycle_graph import build_cycle_graph
from openxagent.graph.interrupts import topic_checkpoint
from openxagent.graph.state import GraphState
from openxagent.models.errors import PhaseNotImplementedError

if TYPE_CHECKING:
    from langgraph.checkpoint.base import BaseCheckpointSaver
    from langgraph.graph.state import CompiledStateGraph

    from openxagent.safety.injection_guard import InjectionGuard

__all__ = [
    "ALL_SPOKE_NODES",
    "CORE_SPOKE_NODES",
    "GUARD_NODE",
    "OPTIONAL_SPOKE_NODES",
    "PHASE1_SPOKE_NODES",
    "PHASE2_3_NODES",
    "SUPERVISOR_NODE",
    "build_cycle_graph",
    "build_graph",
]

_NodeFn = Callable[[GraphState], Coroutine[Any, Any, dict[str, Any]]]


# ---------------------------------------------------------------------------
# Node adapters
# ---------------------------------------------------------------------------


def _make_guard_node(
    guard: InjectionGuard,
) -> _NodeFn:
    """Wrap ``InjectionGuard.check`` as the entry LangGraph node."""

    async def _node(state: GraphState) -> dict[str, Any]:
        demand = state.get("user_demand") or ""
        from openxagent.safety.injection_guard import strip_untrusted_wrapper  # noqa: PLC0415

        clean = strip_untrusted_wrapper(guard.check(demand, source="user_input"))
        return {"user_demand": clean}

    return _node


def _make_agent_node(
    agent: Callable[[GraphState], Awaitable[dict[str, Any]]],
    node_name: str | None = None,
) -> _NodeFn:
    """Wrap an async agent/checkpoint callable with runtime BR-02 enforcement."""
    from openxagent.graph.state import _PROTECTED_FIELDS  # noqa: PLC0415

    async def _node(state: GraphState) -> dict[str, Any]:
        delta = await agent(state)
        if node_name is not None and node_name != SUPERVISOR_NODE:
            violations = set(delta) & _PROTECTED_FIELDS
            if violations:
                _msg = (
                    f"BR-02 violation: node '{node_name}' attempted to write "
                    f"protected field(s): {', '.join(sorted(violations))}."
                )
                raise RuntimeError(_msg)
        return delta

    return _node


# ---------------------------------------------------------------------------
# Routing
# ---------------------------------------------------------------------------


def _make_route_fn(wired_spokes: frozenset[str]) -> Callable[[GraphState], str]:
    """Build conditional-edge router aware of the actually wired spoke set."""

    def _route_after_supervisor(state: GraphState) -> str:
        routing = state.get("routing_decision")
        if routing is None:
            return str(END)

        node = routing.next_node
        if node == "end":
            return str(END)
        if node in wired_spokes:
            return node
        if node in OPTIONAL_SPOKE_NODES:
            raise PhaseNotImplementedError(node)
        return str(END)

    return _route_after_supervisor


def _route_after_supervisor(state: GraphState) -> str:
    """Default router over core spoke nodes (preserved for unit test imports)."""
    return _make_route_fn(CORE_SPOKE_NODES)(state)


# ---------------------------------------------------------------------------
# Builder
# ---------------------------------------------------------------------------


def build_graph(
    *,
    supervisor: Callable[[GraphState], Awaitable[dict[str, Any]]],
    scout: Callable[[GraphState], Awaitable[dict[str, Any]]],
    topic_selector: Callable[[GraphState], Awaitable[dict[str, Any]]],
    researcher: Callable[[GraphState], Awaitable[dict[str, Any]]],
    writer: Callable[[GraphState], Awaitable[dict[str, Any]]],
    editor: Callable[[GraphState], Awaitable[dict[str, Any]]],
    critic: Callable[[GraphState], Awaitable[dict[str, Any]]],
    publisher: Callable[[GraphState], Awaitable[dict[str, Any]]],
    guard: InjectionGuard,
    human_checkpoint_fn: Callable[[GraphState], Awaitable[dict[str, Any]]],
    visual_artist: Callable[[GraphState], Awaitable[dict[str, Any]]] | None = None,
    safety: Callable[[GraphState], Awaitable[dict[str, Any]]] | None = None,
    analyst: Callable[[GraphState], Awaitable[dict[str, Any]]] | None = None,
    topic_checkpoint_fn: Callable[[GraphState], Awaitable[dict[str, Any]]] | None = None,
    checkpointer: BaseCheckpointSaver[Any] | None = None,
) -> CompiledStateGraph[Any, Any, Any, Any]:
    """Build the hub-and-spoke X pipeline StateGraph.

    Core nodes (guard, supervisor, scout, topic, topic_checkpoint, researcher,
    writer, editor, critic, human, publisher) are always registered. Optional
    agents (``visual_artist``, ``safety``, ``analyst``) are wired whenever
    supplied; routing to an omitted optional node raises
    ``PhaseNotImplementedError`` loudly.
    """
    graph = StateGraph(GraphState)

    # --- Core nodes ---
    graph.add_node(GUARD_NODE, cast("Any", _make_guard_node(guard)))
    graph.add_node(SUPERVISOR_NODE, cast("Any", _make_agent_node(supervisor, SUPERVISOR_NODE)))

    topic_cp = topic_checkpoint_fn or topic_checkpoint
    spokes: dict[str, Callable[[GraphState], Awaitable[dict[str, Any]]]] = {
        "scout": scout,
        "topic": topic_selector,
        "topic_checkpoint": topic_cp,
        "researcher": researcher,
        "writer": writer,
        "editor": editor,
        "critic": critic,
        "publisher": publisher,
        "human": human_checkpoint_fn,
    }
    if visual_artist is not None:
        spokes["visual"] = visual_artist
    if safety is not None:
        spokes["safety"] = safety
    if analyst is not None:
        spokes["analyst"] = analyst

    for name, fn in spokes.items():
        graph.add_node(name, cast("Any", _make_agent_node(fn, name)))

    # --- Entry & hub-and-spoke edges ---
    graph.set_entry_point(GUARD_NODE)
    graph.add_edge(GUARD_NODE, SUPERVISOR_NODE)
    for name in sorted(spokes):
        graph.add_edge(name, SUPERVISOR_NODE)

    wired = frozenset(spokes.keys())
    route_map: dict[Any, str] = {name: name for name in wired}
    route_map[END] = str(END)
    graph.add_conditional_edges(SUPERVISOR_NODE, _make_route_fn(wired), route_map)

    return graph.compile(checkpointer=checkpointer)

"""Full Phase-1 graph builder — hub-and-spoke StateGraph (HLD §5.2).

Wires every Phase-1 node (Supervisor + 8 specialised agents + Guard +
Human Checkpoint interrupt) into a single ``StateGraph`` with the
hub-and-spoke topology mandated by HLD §5.2: the Supervisor is the sole
router, every spoke returns to the Supervisor, and the Human Checkpoint
is an ``interrupt()`` node that resumes through the Supervisor (no
direct HUM->PUB edge, per the HLD v1.1 changelog).

The checkpointer is injected (ADR-0008) so callers control the backend
(SqliteSaver for MVP, Postgres for prod). When omitted the graph is
still runnable but cannot resume across process boundaries.

``build_cycle_graph`` (the 3-node Editor<->Critic micro-graph) is
re-exported unchanged for backward compatibility with existing tests.

References:
    - HLD §5.2 (implementation view — authoritative topology)
    - HLD §5.2 v1.1 changelog (HUM->PUB via SUP, not direct)
    - PRD §Implementation Phases (Phase-1 node set)
    - ADR-0001 / ADR-0029 (LangGraph 1.1 baseline)
    - ADR-0008 (SqliteSaver -> Postgres checkpointer)
    - Doc #7 §12 (RoutingDecision / Supervisor I/O contract)
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from typing import TYPE_CHECKING, Any

from langgraph.graph import END, StateGraph

from pred17ator.graph._edges import (
    GUARD_NODE,
    PHASE1_SPOKE_NODES,
    PHASE2_3_NODES,
    SUPERVISOR_NODE,
    UNCONDITIONAL_EDGES,
)
from pred17ator.graph.cycle_graph import build_cycle_graph
from pred17ator.graph.state import GraphState
from pred17ator.models.errors import PhaseNotImplementedError

if TYPE_CHECKING:
    from langgraph.checkpoint.base import BaseCheckpointSaver
    from langgraph.graph.state import CompiledStateGraph

    from pred17ator.safety.injection_guard import InjectionGuard

__all__ = ["build_cycle_graph", "build_graph"]

# Re-export the edge-table constants for tests and consumers that need
# to introspect the declared Phase-1 topology (AC a/b tests use these).
__all__ += [
    "GUARD_NODE",
    "PHASE1_SPOKE_NODES",
    "PHASE2_3_NODES",
    "SUPERVISOR_NODE",
]


# Type alias for an async graph node (state -> partial state delta).
_NodeFn = Callable[[GraphState], Awaitable[dict[str, Any]]]


# ---------------------------------------------------------------------------
# Node adapters
# ---------------------------------------------------------------------------


def _make_guard_node(
    guard: InjectionGuard,
) -> _NodeFn:
    """Wrap an ``InjectionGuard.check`` callable as a LangGraph node.

    The guard's native API takes a raw string and returns a sanitised
    string (raising ``InjectionBlockedError`` on detection); it is not
    shaped as a graph node. This adapter reads ``state['user_demand']``,
    runs the guard, and returns the sanitised demand as a state delta.

    Per HLD §15.1 a blocked input rejects the demand; the raised
    ``InjectionBlockedError`` propagates through LangGraph (the graph is
    not expected to route around a blocked input).
    """

    async def _node(state: GraphState) -> dict[str, Any]:
        demand = state.get("user_demand") or ""
        # Run the full 5-layer guard, returning CLEAN text (no
        # <untrusted> wrapper) so the provenance tags never leak into
        # agent outputs, topic titles, or idempotency keys.
        from pred17ator.safety.injection_guard import strip_untrusted_wrapper  # noqa: PLC0415

        clean = strip_untrusted_wrapper(guard.check(demand, source="user_input"))
        return {"user_demand": clean}

    return _node


def _make_agent_node(
    agent: Callable[[GraphState], Awaitable[dict[str, Any]]],
    node_name: str | None = None,
) -> _NodeFn:
    """Wrap an agent instance (``async __call__(state)``) as a node.

    All Phase-1 agents share the ``async def __call__(self, state) ->
    dict`` contract, so the instance is directly callable. This wrapper
    preserves the async signature LangGraph expects and, when
    *node_name* is provided and is not the Supervisor, enforces BR-02
    at runtime on the native-reducer path (audit F-19/F-27): only the
    Supervisor may write ``routing_decision`` / ``iteration_count``.
    """
    from pred17ator.graph.state import _PROTECTED_FIELDS  # noqa: PLC0415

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


def _route_after_supervisor(state: GraphState) -> str:
    """Conditional-edge router mapping ``routing_decision.next_node``.

    Phase-1 spokes map to themselves; ``"end"`` maps to ``END``. Phase-2/3
    targets (visual/safety/analyst) are not wired and raise
    ``PhaseNotImplementedError`` so the misconfiguration surfaces loudly
    rather than dead-ending the graph.

    Args:
        state: GraphState after the Supervisor has set routing_decision.

    Returns:
        Node name for LangGraph's conditional edge (or ``END``).

    Raises:
        PhaseNotImplementedError: If next_node targets an un-wired
            Phase-2/3 node.
    """
    routing = state.get("routing_decision")
    if routing is None:
        return str(END)

    node = routing.next_node
    if node in PHASE2_3_NODES:
        raise PhaseNotImplementedError(node)
    if node == "end":
        return str(END)
    # Phase-1 spokes route to themselves; any other value is treated as
    # terminal (defensive — the RoutingDecision Literal is already
    # constrained to the 12 valid values).
    if node in PHASE1_SPOKE_NODES:
        return node
    return str(END)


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
    checkpointer: BaseCheckpointSaver | None = None,
) -> CompiledStateGraph:
    """Build the full Phase-1 hub-and-spoke StateGraph (HLD §5.2).

    Topology (HLD §5.2 implementation view)::

        __start__ -> guard -> supervisor
        supervisor -- conditional (route_fn) --> each Phase-1 spoke + END
        each spoke --> supervisor (unconditional return)
        human --> supervisor (via Command(resume=...) after interrupt)

    The Supervisor is the sole conditional router (AC b). Phase-2/3
    nodes (visual/safety/analyst) are NOT registered; routing to them
    raises ``PhaseNotImplementedError``.

    Args:
        supervisor: Supervisor agent instance (sole writer of
            routing_decision / iteration_count, BR-02).
        scout: Scout agent instance (async ``(state) -> partial dict``).
        topic_selector: Topic Selector agent instance.
        researcher: Researcher agent instance.
        writer: Writer agent instance.
        editor: Editor/Refiner agent instance.
        critic: Quality Critic agent instance.
        publisher: Publisher agent instance.
        guard: ``InjectionGuard`` instance (wrapped by the guard adapter
            node).
        human_checkpoint_fn: async Human Checkpoint node function (the
            ``interrupt()`` caller). Passed as a pre-bound callable so
            the caller controls the ``channel_registry`` dependency.
        checkpointer: Optional ``BaseCheckpointSaver`` (SqliteSaver for
            MVP). When provided, the graph supports resume across
            process boundaries (AC c). When ``None`` the graph runs
            in-memory only.

    Returns:
        A compiled LangGraph ready for ``invoke`` / ``ainvoke``.

    References:
        - HLD §5.2 (authoritative topology)
        - PRD §Implementation Phases (Phase-1 node set)
    """
    graph = StateGraph(GraphState)

    # --- Nodes ---
    graph.add_node(GUARD_NODE, _make_guard_node(guard))
    graph.add_node(SUPERVISOR_NODE, _make_agent_node(supervisor, SUPERVISOR_NODE))
    graph.add_node("scout", _make_agent_node(scout, "scout"))
    graph.add_node("topic", _make_agent_node(topic_selector, "topic"))
    graph.add_node("researcher", _make_agent_node(researcher, "researcher"))
    graph.add_node("writer", _make_agent_node(writer, "writer"))
    graph.add_node("editor", _make_agent_node(editor, "editor"))
    graph.add_node("critic", _make_agent_node(critic, "critic"))
    graph.add_node("publisher", _make_agent_node(publisher, "publisher"))
    graph.add_node("human", _make_agent_node(human_checkpoint_fn, "human"))

    # --- Entry: __start__ -> guard -> supervisor ---
    graph.set_entry_point(GUARD_NODE)

    # --- Edges from the externalised table (_edges.py) ---
    # AC (a): every HLD §5.2 Phase-1 edge is declared in one place.
    # AC (b): the Supervisor is the only conditional router.
    for src, dst in UNCONDITIONAL_EDGES:
        graph.add_edge(src, dst)

    # Supervisor conditional routing to every spoke + END. The route_map
    # mixes str keys with END (a sentinel) so its inferred key type widens
    # to object/Hashable, matching add_conditional_edges' signature.
    route_map: dict[object, str] = {node: node for node in PHASE1_SPOKE_NODES}
    route_map[END] = str(END)
    graph.add_conditional_edges(SUPERVISOR_NODE, _route_after_supervisor, route_map)

    return graph.compile(checkpointer=checkpointer)

"""Minimal Editor-Critic cycle StateGraph -- hub-and-spoke via Supervisor.

Builds a LangGraph StateGraph with three agent nodes (supervisor, editor,
critic) and conditional edges that route through the Supervisor's
routing_decision. Used by integration tests to exercise the full
Editor-Critic bounded cycle with real routing rules, real cycle bounds,
and mocked LLM calls.

References:
    - HLD S5 (hub-and-spoke topology)
    - PRD SCycle Bounds
    - Doc #7 S12.2 (differentiated exhaustion)
    - AT-039, AT-094
"""

from __future__ import annotations

from collections.abc import Callable, Coroutine  # noqa: TC003
from typing import TYPE_CHECKING, Any

from langgraph.graph import END, StateGraph

if TYPE_CHECKING:
    from pred17ator.agents.critic import Critic
    from pred17ator.agents.editor import Editor
    from pred17ator.agents.supervisor import Supervisor

from pred17ator.graph.state import GraphState


def _make_supervisor_node(
    supervisor: Supervisor,
) -> Callable[[GraphState], Coroutine[Any, Any, dict[str, Any]]]:
    """Create an async node function for the Supervisor.

    Returns a proper async function (not a lambda) so LangGraph can
    correctly detect and await it.

    Args:
        supervisor: Supervisor agent instance.

    Returns:
        Async node function for StateGraph.add_node().
    """

    async def _node(state: GraphState) -> dict[str, Any]:
        return await supervisor(state)

    return _node


def _make_editor_node(
    editor: Editor,
) -> Callable[[GraphState], Coroutine[Any, Any, dict[str, Any]]]:
    """Create an async node function for the Editor.

    Args:
        editor: Editor agent instance.

    Returns:
        Async node function for StateGraph.add_node().
    """

    async def _node(state: GraphState) -> dict[str, Any]:
        return await editor(state)

    return _node


def _make_critic_node(
    critic: Critic,
) -> Callable[[GraphState], Coroutine[Any, Any, dict[str, Any]]]:
    """Create an async node function for the Critic.

    Args:
        critic: Critic agent instance.

    Returns:
        Async node function for StateGraph.add_node().
    """

    async def _node(state: GraphState) -> dict[str, Any]:
        return await critic(state)

    return _node


def _route_after_supervisor(state: GraphState) -> str:
    """Conditional edge: route based on routing_decision.next_node.

    Maps supervisor output to the next node name. Only nodes present
    in the cycle graph are routed to; others map to END.

    Args:
        state: Current GraphState after supervisor execution.

    Returns:
        Node name string for LangGraph conditional edge.
    """
    routing = state.get("routing_decision")
    if routing is None:
        return str(END)

    node = routing.next_node

    # Only route to nodes that exist in the cycle graph.
    cycle_nodes = {"editor", "critic"}
    if node in cycle_nodes:
        return node

    # Human, end, and all other nodes terminate the cycle sub-graph.
    return str(END)


def build_cycle_graph(
    supervisor: Supervisor,
    editor: Editor,
    critic: Critic,
) -> StateGraph:  # type: ignore[type-arg]
    """Build a minimal Editor-Critic cycle StateGraph.

    Creates a hub-and-spoke graph with three nodes:
    - ``supervisor``: routes to editor/critic/END
    - ``editor``: always returns to supervisor
    - ``critic``: always returns to supervisor

    The Supervisor's routing_decision determines which node runs next.
    The graph terminates when the Supervisor routes to any node outside
    the cycle (human, end, etc.).

    Args:
        supervisor: Supervisor agent instance.
        editor: Editor agent instance.
        critic: Critic agent instance.

    Returns:
        Compiled LangGraph StateGraph ready for execution.
    """
    graph = StateGraph(GraphState)

    # Add nodes with proper async closures.
    graph.add_node("supervisor", _make_supervisor_node(supervisor))  # type: ignore[call-overload]
    graph.add_node("editor", _make_editor_node(editor))  # type: ignore[call-overload]
    graph.add_node("critic", _make_critic_node(critic))  # type: ignore[call-overload]

    # Conditional edges from supervisor.
    graph.add_conditional_edges(
        "supervisor",
        _route_after_supervisor,
        {
            "editor": "editor",
            "critic": "critic",
            END: END,
        },
    )

    # Editor and critic always return to supervisor.
    graph.add_edge("editor", "supervisor")
    graph.add_edge("critic", "supervisor")

    # Entry point.
    graph.set_entry_point("supervisor")

    return graph.compile()  # type: ignore[return-value]

"""Unit tests for the full Phase-1 graph builder (TASK-027).

Covers the four TASK-027 acceptance criteria on the *topology* side:
    * AC (a) — every HLD §5.2 Phase-1 edge is present in the compiled
      graph's edge set.
    * AC (b) — only the Supervisor node has outgoing *conditional* edges
      to specialised agents (hub-and-spoke invariant).
    * Phase-2/3 routing guard — routing to ``visual`` / ``safety`` /
      ``analyst`` (not wired in Phase 1) raises ``PhaseNotImplementedError``
      rather than silently dead-ending.

Mock policy (Doc #9 §7.5):
    * Agent nodes are lightweight async fakes returning canned state
      deltas. The agents are not the unit under test (legitimate
      boundary); the *graph topology* is. Fakes carry call counters so a
      future AC (c) coupling test could detect re-execution.
    * The ``InjectionGuard`` is a real instance (its ``.check()`` is
      pure / deterministic; no external call), wrapped by the builder's
      guard adapter — but here we feed a trivial fake guard callable to
      keep the test focused on wiring.

Determinism (Doc #9 §6.4): no ``time.sleep``; every fixture is
function-scoped; the suite runs under ``pytest-randomly``.

References:
    - HLD §5.2 (hub-and-spoke implementation view — authoritative)
    - HLD §5.2 v1.1 changelog (HUM->PUB is via SUP, not direct)
    - PRD §Implementation Phases (Phase-1 node set)
    - ADR-0001 / ADR-0029 (LangGraph 1.1 baseline)
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

import pytest

from openxagent.graph.builder import (
    PHASE1_SPOKE_NODES,
    PHASE2_3_NODES,
    build_graph,
)
from openxagent.models.errors import PhaseNotImplementedError
from openxagent.models.routing import RoutingDecision

if TYPE_CHECKING:
    from openxagent.graph.state import GraphState

# ---------------------------------------------------------------------------
# Fakes — lightweight node callables
# ---------------------------------------------------------------------------


class _FakeAgent:
    """Minimal async agent: records calls, returns a canned state delta.

    Real agents are ``async def __call__(state) -> dict``; this matches
    that contract without exercising LLM logic (not the unit under test).
    """

    def __init__(self, name: str, *, delta: dict[str, Any] | None = None) -> None:
        self.name = name
        self.delta = delta or {}
        self.calls = 0

    async def __call__(self, state: GraphState) -> dict[str, Any]:
        self.calls += 1
        return dict(self.delta)


def _fake_supervisor(next_node: str) -> _FakeAgent:
    """Supervisor fake that routes to *next_node* and owns iteration_count."""
    return _FakeAgent(
        "supervisor",
        delta={
            "routing_decision": RoutingDecision(
                next_node=next_node,
                reason="fake",
                max_iterations_remaining=3,
            ),
            "iteration_count": {
                "editor_critic": 0,
                "researcher": 0,
                "human_editor": 0,
                "safety": 0,
            },
        },
    )


def _fake_guard() -> Any:
    """Fake guard callable matching the InjectionGuard.check signature.

    Returns the input unchanged (sanitised passthrough). Real guard
    behaviour is tested in tests/unit/safety/; here we only need a
    callable the builder's guard adapter can wrap.
    """

    def check(text: str, source: str = "user_input") -> str:  # noqa: ARG001
        return text

    return type("FakeGuard", (), {"check": check})()


def _fake_human_fn() -> Any:
    """Fake human-checkpoint node function (async, returns delta)."""

    async def _human(state: GraphState) -> dict[str, Any]:  # noqa: ARG001
        return {"human_approved": True}

    return _human


def _build_default_graph(
    *,
    supervisor_next: str = "end",
    checkpointer: Any = None,
) -> Any:
    """Assemble a build_graph() call with fakes for every Phase-1 node."""
    return build_graph(
        supervisor=_fake_supervisor(supervisor_next),
        scout=_FakeAgent("scout"),
        topic_selector=_FakeAgent("topic"),
        researcher=_FakeAgent("researcher"),
        writer=_FakeAgent("writer"),
        editor=_FakeAgent("editor"),
        critic=_FakeAgent("critic"),
        publisher=_FakeAgent("publisher"),
        guard=_fake_guard(),
        human_checkpoint_fn=_fake_human_fn(),
        checkpointer=checkpointer,
    )


# ---------------------------------------------------------------------------
# AC (a) — every HLD §5.2 Phase-1 edge present
# ---------------------------------------------------------------------------


class TestHld52Phase1EdgesPresent:
    """AC (a) — the compiled graph must contain every Phase-1 edge that
    HLD §5.2 declares. Edges are read from ``compiled.get_graph().edges``.
    """

    @staticmethod
    def _edge_set(compiled: Any) -> set[tuple[str, str]]:
        return {(e.source, e.target) for e in compiled.get_graph().edges}

    def test_entry_edge_start_to_guard(self) -> None:
        """START -> guard (first node after the structural __start__)."""
        compiled = _build_default_graph()
        assert ("__start__", "guard") in self._edge_set(compiled)

    def test_guard_to_supervisor_edge(self) -> None:
        """GUARD -> supervisor."""
        compiled = _build_default_graph()
        assert ("guard", "supervisor") in self._edge_set(compiled)

    @pytest.mark.parametrize("spoke", list(PHASE1_SPOKE_NODES))
    def test_supervisor_to_each_phase1_spoke(self, spoke: str) -> None:
        """SUP -- conditional --> each Phase-1 spoke (scout/topic/
        researcher/writer/editor/critic/publisher/human)."""
        compiled = _build_default_graph()
        msg = f"missing SUP->sup spoke edge to '{spoke}'"
        assert ("supervisor", spoke) in self._edge_set(compiled), msg

    @pytest.mark.parametrize("spoke", list(PHASE1_SPOKE_NODES))
    def test_each_spoke_returns_to_supervisor(self, spoke: str) -> None:
        """Hub-and-spoke invariant: every spoke -> supervisor."""
        compiled = _build_default_graph()
        msg = f"missing spoke->SUP edge from '{spoke}'"
        assert (spoke, "supervisor") in self._edge_set(compiled), msg

    def test_supervisor_can_route_to_end(self) -> None:
        """SUP -- conditional --> END."""
        compiled = _build_default_graph()
        assert ("supervisor", "__end__") in self._edge_set(compiled)

    def test_all_phase1_edges_superset(self) -> None:
        """AC (a) consolidated: the complete Phase-1 edge set per HLD §5.2.

        ``__start__ -> guard -> supervisor``; supervisor conditionally
        reaches every Phase-1 spoke + END; every spoke returns to
        supervisor. No direct spoke->spoke or human->publisher edge
        (HUM->PUB is dispatched via supervisor per the v1.1 changelog).
        """
        compiled = _build_default_graph()
        edges = self._edge_set(compiled)

        required: set[tuple[str, str]] = {("__start__", "guard")}
        required |= {("guard", "supervisor")}
        required |= {("supervisor", s) for s in PHASE1_SPOKE_NODES}
        required |= {("supervisor", "__end__")}
        required |= {(s, "supervisor") for s in PHASE1_SPOKE_NODES}

        missing = required - edges
        assert not missing, f"missing HLD §5.2 Phase-1 edges: {sorted(missing)}"

    def test_no_direct_spoke_to_spoke_edges(self) -> None:
        """Hub-and-spoke: spokes never talk to each other directly."""
        compiled = _build_default_graph()
        edges = self._edge_set(compiled)
        spokes = set(PHASE1_SPOKE_NODES)
        for src in spokes:
            for dst in spokes:
                if src != dst:
                    assert (src, dst) not in edges, f"illegal direct spoke->spoke edge {src}->{dst}"

    def test_no_direct_human_to_publisher_edge(self) -> None:
        """HLD v1.1 changelog: HUM->PUB is via SUP, never direct."""
        compiled = _build_default_graph()
        edges = self._edge_set(compiled)
        assert ("human", "publisher") not in edges


# ---------------------------------------------------------------------------
# AC (b) — only Supervisor has outgoing conditional edges
# ---------------------------------------------------------------------------


class TestSupervisorSoleConditionalRouter:
    """AC (b) — the Supervisor is the sole router. Only it may have
    *conditional* outgoing edges to specialised agents. Every spoke's
    return edge is unconditional (always goes back to supervisor).
    """

    def test_only_supervisor_has_conditional_outgoing_edges(self) -> None:
        compiled = _build_default_graph()
        conditional_sources = {
            e.source
            for e in compiled.get_graph().edges
            if e.conditional and e.source != "__start__"
        }
        # __start__ is the entry pseudo-edge (conditional in some versions);
        # every other conditional source must be the supervisor.
        non_start_conditional = conditional_sources - {"__start__"}
        msg = f"non-supervisor conditional routers found: {non_start_conditional}"
        assert non_start_conditional == {"supervisor"}, msg

    def test_spoke_edges_are_unconditional(self) -> None:
        """Every spoke->supervisor return edge is unconditional."""
        compiled = _build_default_graph()
        spoke_edges = [e for e in compiled.get_graph().edges if e.source in PHASE1_SPOKE_NODES]
        assert spoke_edges, "expected spoke->supervisor edges"
        for e in spoke_edges:
            assert not e.conditional, f"spoke edge {e.source}->{e.target} must be unconditional"
            assert e.target == "supervisor"


# ---------------------------------------------------------------------------
# Phase-2/3 routing guard (Step 1e)
# ---------------------------------------------------------------------------


class TestPhase23RoutingRaises:
    """Phase-2/3 nodes (visual/safety/analyst) are not wired in Phase 1.
    If the Supervisor's ``RoutingDecision.next_node`` targets one, the
    route function must raise ``PhaseNotImplementedError`` rather than
    silently dead-ending or routing to a missing node.
    """

    @pytest.mark.parametrize("node", list(PHASE2_3_NODES))
    def test_routing_to_unwired_node_raises(self, node: str) -> None:
        from openxagent.graph import builder as builder_mod

        route_fn = builder_mod._route_after_supervisor
        state: GraphState = {
            "routing_decision": RoutingDecision(
                next_node=node,
                reason="attempt phase2/3",
                max_iterations_remaining=1,
            )
        }
        with pytest.raises(PhaseNotImplementedError, match=node):
            route_fn(state)

    @pytest.mark.parametrize("node", list(PHASE1_SPOKE_NODES))
    def test_routing_to_phase1_spoke_does_not_raise(self, node: str) -> None:
        """Sanity: Phase-1 spokes route normally (return node name, not raise)."""
        from openxagent.graph import builder as builder_mod

        route_fn = builder_mod._route_after_supervisor
        state: GraphState = {
            "routing_decision": RoutingDecision(
                next_node=node,
                reason="phase1 routing",
                max_iterations_remaining=1,
            )
        }
        assert route_fn(state) == node


# ---------------------------------------------------------------------------
# Build-graph smoke: node registry + entry point
# ---------------------------------------------------------------------------


class TestBuildGraphStructure:
    """Sanity checks on the compiled graph's node registry and entry."""

    def test_all_phase1_nodes_registered(self) -> None:
        compiled = _build_default_graph()
        nodes = set(compiled.get_graph().nodes.keys())
        expected = {"__start__", "__end__", "guard", "supervisor"} | set(PHASE1_SPOKE_NODES)
        assert expected <= nodes, f"missing nodes: {expected - nodes}"

    def test_phase2_3_nodes_not_registered(self) -> None:
        """visual/safety/analyst must NOT be registered as graph nodes."""
        compiled = _build_default_graph()
        nodes = set(compiled.get_graph().nodes.keys())
        leaked = nodes & set(PHASE2_3_NODES)
        assert not leaked, f"Phase-2/3 nodes leaked into Phase-1 graph: {leaked}"

    def test_entry_point_is_guard(self) -> None:
        """HLD §5.2: START -> guard -> supervisor."""
        compiled = _build_default_graph()
        # The structural entry: __start__ must reach guard first.
        edges = {(e.source, e.target) for e in compiled.get_graph().edges}
        assert ("__start__", "guard") in edges


class TestOptionalPhase23Wiring:
    """Audit C-06: build_graph() wires visual_artist, safety, analyst, and topic_checkpoint."""

    def test_full_pipeline_wires_all_optional_spokes(self) -> None:
        compiled = build_graph(
            supervisor=_fake_supervisor("end"),
            scout=_FakeAgent("scout"),
            topic_selector=_FakeAgent("topic"),
            researcher=_FakeAgent("researcher"),
            writer=_FakeAgent("writer"),
            editor=_FakeAgent("editor"),
            critic=_FakeAgent("critic"),
            publisher=_FakeAgent("publisher"),
            guard=_fake_guard(),
            human_checkpoint_fn=_fake_human_fn(),
            visual_artist=_FakeAgent("visual"),
            safety=_FakeAgent("safety"),
            analyst=_FakeAgent("analyst"),
        )
        nodes = set(compiled.get_graph().nodes.keys())
        edges = {(e.source, e.target) for e in compiled.get_graph().edges}
        for spoke in ("topic_checkpoint", "visual", "safety", "analyst"):
            assert spoke in nodes
            assert ("supervisor", spoke) in edges
            assert (spoke, "supervisor") in edges

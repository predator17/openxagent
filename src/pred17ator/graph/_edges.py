"""Edge-declaration table for the Phase-1 graph (HLD §5.2).

Externalises the hub-and-spoke edge set so the topology is declared in
one place (TASK-027 refactor criterion) and the builder consumes it
rather than hard-coding node names inline. This is the single source of
truth for which nodes exist in Phase 1 and how they connect.

References:
    - HLD §5.2 (implementation view — authoritative topology)
    - HLD §5.2 v1.1 changelog (HUM->PUB via SUP, not direct)
    - PRD §Implementation Phases (Phase-1 node set)
"""

from __future__ import annotations

# Node-name constants ------------------------------------------------------

#: The Supervisor router node (sole conditional router; BR-02 single-writer
#: for routing_decision / iteration_count).
SUPERVISOR_NODE: str = "supervisor"

#: The Prompt-Injection Guard node (HLD §5.2: __start__ -> guard -> supervisor).
GUARD_NODE: str = "guard"

#: Phase-1 spoke nodes — every specialised agent that is NOT the Supervisor
#: and NOT the Guard. Each has a SUP->spoke conditional edge and a
#: spoke->SUP unconditional return edge.
PHASE1_SPOKE_NODES: frozenset[str] = frozenset(
    {
        "scout",
        "topic",
        "researcher",
        "writer",
        "editor",
        "critic",
        "publisher",
        "human",
    }
)

#: Nodes declared in HLD §5.2 but deferred to Phase 2/3 (no agent impl yet).
#: Routing to any of these raises PhaseNotImplementedError in the builder.
PHASE2_3_NODES: frozenset[str] = frozenset({"visual", "safety", "analyst"})

# Edge-declaration table ---------------------------------------------------
#
# Each entry is (source, target, conditional). The builder materialises
# these via StateGraph.add_edge / add_conditional_edges. The Supervisor
# is the only node with conditional outgoing edges (AC b).

#: Unconditional edges (source, target).
UNCONDITIONAL_EDGES: tuple[tuple[str, str], ...] = (
    (GUARD_NODE, SUPERVISOR_NODE),
    # Hub-and-spoke: every spoke returns unconditionally to the Supervisor.
    *((spoke, SUPERVISOR_NODE) for spoke in sorted(PHASE1_SPOKE_NODES)),
)

#: Nodes the Supervisor reaches via its single conditional edge.
#: Maps each routable target to its node name; END terminates the graph.
SUPERVISOR_CONDITIONAL_TARGETS: frozenset[str] = frozenset(PHASE1_SPOKE_NODES)

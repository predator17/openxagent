"""Edge-declaration table for the full X-only hub-and-spoke graph (HLD §5.2).

Single source of truth for all nodes and hub-and-spoke edges.
"""

from __future__ import annotations

SUPERVISOR_NODE: str = "supervisor"
GUARD_NODE: str = "guard"

#: Core spoke nodes always registered by build_graph.
CORE_SPOKE_NODES: frozenset[str] = frozenset(
    {
        "scout",
        "topic",
        "topic_checkpoint",
        "researcher",
        "writer",
        "editor",
        "critic",
        "publisher",
        "human",
    }
)

#: Optional spoke nodes wired when provided to build_graph.
OPTIONAL_SPOKE_NODES: frozenset[str] = frozenset({"visual", "safety", "analyst"})

#: Full spoke set supported by the graph topology.
ALL_SPOKE_NODES: frozenset[str] = CORE_SPOKE_NODES | OPTIONAL_SPOKE_NODES

# Backward-compatible aliases.
PHASE1_SPOKE_NODES: frozenset[str] = CORE_SPOKE_NODES
PHASE2_3_NODES: frozenset[str] = OPTIONAL_SPOKE_NODES

UNCONDITIONAL_EDGES: tuple[tuple[str, str], ...] = (
    (GUARD_NODE, SUPERVISOR_NODE),
    *((spoke, SUPERVISOR_NODE) for spoke in sorted(CORE_SPOKE_NODES)),
)

SUPERVISOR_CONDITIONAL_TARGETS: frozenset[str] = ALL_SPOKE_NODES

"""Graph builder — StateGraph factory with hub-and-spoke topology.

Re-exports build_cycle_graph from cycle_graph for convenience.

References:
    - HLD §5
    - PRD §High-Level Architecture
    - ADR-0001, ADR-0029
"""

from pred17ator.graph.cycle_graph import build_cycle_graph

__all__ = ["build_cycle_graph"]

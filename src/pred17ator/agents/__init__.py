"""Agent modules -- one module per LangGraph node.

Public API:
    Supervisor -- deterministic YAML routing + LLM fallback (BR-02).
    Scout -- Trend & Mood Scout agent (signal extraction).
"""

from pred17ator.agents.scout import Scout
from pred17ator.agents.supervisor import Supervisor

__all__ = ["Scout", "Supervisor"]

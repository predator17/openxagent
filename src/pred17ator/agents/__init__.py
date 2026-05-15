"""Agent modules -- one module per LangGraph node.

Public API:
    Supervisor -- deterministic YAML routing + LLM fallback (BR-02).
    Scout -- Trend & Mood Scout agent (signal extraction).
    TopicSelector -- 3 ranked TopicProposals from ScoutOutput signals.
    Researcher -- RAG over Memory with 100% cited claims (P-06/P-07).
"""

from pred17ator.agents.researcher import Researcher
from pred17ator.agents.scout import Scout
from pred17ator.agents.supervisor import Supervisor
from pred17ator.agents.topic_selector import TopicSelector

__all__ = ["Researcher", "Scout", "Supervisor", "TopicSelector"]

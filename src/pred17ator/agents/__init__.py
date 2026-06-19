"""Agent modules -- one module per LangGraph node.

Public API:
    Supervisor -- deterministic YAML routing + LLM fallback (BR-02).
    Scout -- Trend & Mood Scout agent (signal extraction).
    TopicSelector -- 3 ranked TopicProposals from ScoutOutput signals.
    Researcher -- RAG over Memory with 100% cited claims (P-06/P-07).
    Critic -- 7-dimension rubric scoring with frozen weights (P-14/P-15).
    Editor -- section-targeted edits from Critic/User feedback (P-08/P-08b).
    Writer -- platform-adapted drafts (Medium/WeChat/X, P-09).
    Publisher -- platform adapters with rollback (P-24, Phase 1 Medium).
VisualArtist -- Grok Imagine reference-image binding (P-13, Phase 2).
"""

from pred17ator.agents.analyst import PerformanceAnalyst
from pred17ator.agents.critic import Critic
from pred17ator.agents.editor import Editor
from pred17ator.agents.publisher import Publisher
from pred17ator.agents.researcher import Researcher
from pred17ator.agents.safety import SafetyAgent
from pred17ator.agents.scout import Scout
from pred17ator.agents.supervisor import Supervisor
from pred17ator.agents.topic_selector import TopicSelector
from pred17ator.agents.visual_artist import VisualArtist
from pred17ator.agents.writer import Writer

__all__ = [
    "Critic",
    "Editor",
    "PerformanceAnalyst",
    "Publisher",
    "Researcher",
    "SafetyAgent",
    "Scout",
    "Supervisor",
    "TopicSelector",
    "VisualArtist",
    "Writer",
]

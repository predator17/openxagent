"""Agent modules -- one module per LangGraph node (X-only, Gemini Neon).

Public API:
    Supervisor -- deterministic YAML routing + LLM fallback (BR-02).
    Scout -- Trend & Mood Scout agent (X signal extraction).
    TopicSelector -- 3 ranked X TopicProposals from ScoutOutput signals.
    Researcher -- RAG over Memory with verified cited claims (P-06/P-07).
    Writer -- X-native single post / thread drafts (P-09).
    VisualArtist -- Google Nano Banana 3 images & Gemini Omni 1.2 Flash video (P-13).
    Editor -- targeted X edits from Critic/User feedback (P-08/P-08b/P-12).
    Critic -- 7-dimension rubric scoring with frozen weights (P-14/P-15).
    SafetyAgent -- fail-closed X safety & PII gate (P-21).
    Publisher -- X-only publisher with Dry-Run + live API v2 (P-24).
    PerformanceAnalyst -- honest X engagement analytics.
"""

from pred17ator.agents.analyst import PerformanceAnalyst
from pred17ator.agents.base import DEFAULT_REASONING_MODEL, AgentProtocol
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
    "DEFAULT_REASONING_MODEL",
    "AgentProtocol",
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

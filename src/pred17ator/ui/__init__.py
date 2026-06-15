"""pred17ator UI package — Streamlit MVP components and pages.

References:
    - Doc #5 §3-§18, TASK-026
"""

from pred17ator.ui.state_binding import (
    get_active_agent,
    get_cost_summary,
    get_critic_score,
    get_cycle_meters,
    get_draft_preview,
    get_safety_status,
    get_topic_proposals,
)
from pred17ator.ui.theme import DesignTokens, inject_theme_css

__all__ = [
    "DesignTokens",
    "get_active_agent",
    "get_cost_summary",
    "get_critic_score",
    "get_cycle_meters",
    "get_draft_preview",
    "get_safety_status",
    "get_topic_proposals",
    "inject_theme_css",
]

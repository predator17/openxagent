"""Writer message builders -- P-09 LLM message assembly.

Builds the LLM message list for Writer draft composition (P-09).
Extracted from writer.py to keep file sizes within Doc #6 limits.

References:
    - Doc #8 P-09
"""

from __future__ import annotations

from typing import TYPE_CHECKING

import structlog

if TYPE_CHECKING:
    from pred17ator.llm.prompts import PromptLoader
    from pred17ator.models.research import ResearchBrief
    from pred17ator.models.scout import TopicProposal

logger = structlog.get_logger(__name__)

_P09_PROMPT_ID = "P-09.writer.draft_medium"


def build_p09_messages(
    prompt_loader: PromptLoader,
    proposal: TopicProposal,
    research_brief: ResearchBrief,
    style_context: str,
    feedback_history: str,
) -> list[dict[str, str]]:
    """Build P-09 LLM message list for Writer draft composition.

    Args:
        prompt_loader: PromptLoader for rendering P-09 prompt.
        proposal: TopicProposal from GraphState.
        research_brief: ResearchBrief from Researcher.
        style_context: RAG-retrieved style guide context.
        feedback_history: RAG-retrieved user feedback history.

    Returns:
        List of message dicts with role/content keys.

    Raises:
        Exception: Re-raises if prompt rendering fails.
    """
    try:
        rendered = prompt_loader.render(
            _P09_PROMPT_ID,
            topic_proposal=proposal.model_dump_json(),
            research_brief=research_brief.model_dump_json(),
            style_context=style_context,
            feedback_history=feedback_history,
            locale="en",
        )
    except Exception:
        logger.warning(
            "prompt_render_failed",
            prompt_id=_P09_PROMPT_ID,
        )
        raise
    return [{"role": m.role, "content": m.content} for m in rendered.messages]

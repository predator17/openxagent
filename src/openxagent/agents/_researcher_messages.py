"""Researcher message builders -- P-06 and P-07 LLM message assembly.

Builds the LLM message lists for brief composition (P-06) and
citation fix (P-07) paths. Extracted from researcher.py to keep
file sizes within Doc #6 limits.

References:
    - Doc #8 P-06, P-07
"""

from __future__ import annotations

from typing import TYPE_CHECKING

import structlog

if TYPE_CHECKING:
    from openxagent.llm.prompts import PromptLoader
    from openxagent.models.research import ResearchBrief
    from openxagent.models.scout import TopicProposal

logger = structlog.get_logger(__name__)

_P06_PROMPT_ID = "P-06.researcher.brief_compose"
_P07_PROMPT_ID = "P-07.researcher.citation_fix"


def build_p06_messages(
    prompt_loader: PromptLoader,
    proposal: TopicProposal,
    rag_context: str,
    search_context: str,
) -> list[dict[str, str]]:
    """Build P-06 LLM message list for initial brief composition.

    Args:
        prompt_loader: PromptLoader for rendering P-06 prompt.
        proposal: TopicProposal from Scout.
        rag_context: RAG retrieval context string.
        search_context: Web search context string.

    Returns:
        List of message dicts with role/content keys.

    Raises:
        Exception: Re-raises if prompt rendering fails.
    """
    try:
        rendered = prompt_loader.render(
            _P06_PROMPT_ID,
            topic_proposal=proposal.model_dump_json(),
            rag_context=rag_context,
            web_context=search_context,
        )
    except Exception:
        logger.warning(
            "prompt_render_failed",
            prompt_id=_P06_PROMPT_ID,
        )
        raise
    return [{"role": m.role, "content": m.content} for m in rendered.messages]


def build_p07_messages(
    prompt_loader: PromptLoader,
    existing: ResearchBrief,
    critic_flags: str,
    search_context: str,
) -> list[dict[str, str]]:
    """Build P-07 LLM message list for citation fix / delta patch.

    Args:
        prompt_loader: PromptLoader for rendering P-07 prompt.
        existing: Current ResearchBrief to patch.
        critic_flags: Extracted critic feedback for targeted fixes.
        search_context: Web search context string.

    Returns:
        List of message dicts with role/content keys.

    Raises:
        Exception: Re-raises if prompt rendering fails.
    """
    try:
        rendered = prompt_loader.render(
            _P07_PROMPT_ID,
            existing_brief=existing.model_dump_json(),
            critic_flags=critic_flags,
            web_context=search_context,
        )
    except Exception:
        logger.warning(
            "prompt_render_failed",
            prompt_id=_P07_PROMPT_ID,
        )
        raise
    return [{"role": m.role, "content": m.content} for m in rendered.messages]

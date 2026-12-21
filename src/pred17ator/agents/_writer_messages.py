"""Writer message builders -- P-09 X post/thread LLM message assembly."""

from __future__ import annotations

from typing import TYPE_CHECKING

import structlog

if TYPE_CHECKING:
    from pred17ator.llm.prompts import PromptLoader
    from pred17ator.models.research import ResearchBrief
    from pred17ator.models.scout import TopicProposal

logger = structlog.get_logger(__name__)

_P09_PROMPT_ID = "P-09.writer.draft_x"


def build_p09_messages(
    prompt_loader: PromptLoader,
    proposal: TopicProposal,
    research_brief: ResearchBrief,
    style_context: str,
    feedback_history: str,
    *,
    post_mode: str = "thread",
    locale: str = "en",
) -> list[dict[str, str]]:
    """Build P-09 LLM message list for X draft composition."""
    try:
        rendered = prompt_loader.render(
            _P09_PROMPT_ID,
            topic_proposal=proposal.model_dump_json(),
            research_brief=research_brief.model_dump_json(),
            post_mode=post_mode,
            style_context=style_context,
            feedback_history=feedback_history,
            locale=locale,
        )
    except Exception:
        logger.warning(
            "prompt_render_failed",
            prompt_id=_P09_PROMPT_ID,
        )
        raise
    return [{"role": m.role, "content": m.content} for m in rendered.messages]

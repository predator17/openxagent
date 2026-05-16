"""Writer platform post-processors -- constraint enforcement.

Validates and enforces platform-specific constraints on WriterOutput,
including auto-truncation with confidence penalty per Doc #8 ss13.6.

References:
    - Doc #8 ss13.6 (platform char-limit truncation)
    - Doc #7 ss9 (WriterOutput contract)
    - FR-02.4 (platform constraints)
"""

from __future__ import annotations

from typing import TYPE_CHECKING

import structlog

from pred17ator.models.base import evolve

if TYPE_CHECKING:
    from pred17ator.models.writer import WriterOutput

logger = structlog.get_logger(__name__)

_TRUNCATION_PENALTY = 0.85
_MEDIUM_MAX_TAGS = 5
_WECHAT_MAX_HOOKS = 5
_WECHAT_TITLE_CHAR_LIMIT = 64

# Must match XThreadAdaptation._within_x_limit in models/writer.py
_X_POST_CHAR_LIMIT = 280


def validate_and_enforce_platform_constraints(
    output: WriterOutput,
) -> WriterOutput:
    """Validate platform constraints, truncating if necessary.

    Checks Medium tags (1-5), WeChat hooks (1-5), and X thread
    post char limits. Returns a new WriterOutput with enforced
    constraints. If any truncation occurs, the confidence_score
    is penalized by 0.85 per Doc #8 ss13.6.

    Args:
        output: Raw WriterOutput from LLM.

    Returns:
        New WriterOutput with enforced platform constraints.
    """
    truncated = False

    # Medium tags constraint (max 5)
    medium = output.medium
    if len(medium.tags) > _MEDIUM_MAX_TAGS:
        logger.debug(
            "writer_truncating_medium_tags",
            original_count=len(medium.tags),
            max=_MEDIUM_MAX_TAGS,
        )
        medium = evolve(
            medium,
            tags=medium.tags[:_MEDIUM_MAX_TAGS],
        )
        truncated = True

    # WeChat hooks constraint (max 5)
    wechat = output.wechat
    if len(wechat.wechat_friendly_hooks) > _WECHAT_MAX_HOOKS:
        logger.debug(
            "writer_truncating_wechat_hooks",
            original_count=len(wechat.wechat_friendly_hooks),
            max=_WECHAT_MAX_HOOKS,
        )
        wechat = evolve(
            wechat,
            wechat_friendly_hooks=wechat.wechat_friendly_hooks[:_WECHAT_MAX_HOOKS],
        )
        truncated = True

    # WeChat title constraint (max 64 chars per FR-02.4)
    if len(wechat.title) > _WECHAT_TITLE_CHAR_LIMIT:
        logger.debug(
            "writer_truncating_wechat_title",
            original_length=len(wechat.title),
            max=_WECHAT_TITLE_CHAR_LIMIT,
        )
        wechat = evolve(
            wechat,
            title=wechat.title[: _WECHAT_TITLE_CHAR_LIMIT - 3] + "...",
        )
        truncated = True

    # X thread posts constraint (max 280 chars each)
    x_thread = output.x_thread
    truncated_posts: list[str] = []
    for post in x_thread.thread_posts:
        if len(post) > _X_POST_CHAR_LIMIT:
            truncated_posts.append(post[: _X_POST_CHAR_LIMIT - 3] + "...")
            truncated = True
        else:
            truncated_posts.append(post)
    if truncated:
        x_thread = evolve(
            x_thread,
            thread_posts=truncated_posts,
        )

    result = evolve(
        output,
        medium=medium,
        wechat=wechat,
        x_thread=x_thread,
    )

    if truncated:
        result = apply_truncation_penalty(result)

    return result


def apply_truncation_penalty(output: WriterOutput) -> WriterOutput:
    """Apply confidence penalty for truncation per Doc #8 ss13.6.

    Multiplies confidence_score by 0.85 when platform constraints
    required truncation.

    Args:
        output: WriterOutput that was truncated.

    Returns:
        New WriterOutput with penalized confidence_score.
    """
    penalized_score = round(
        output.confidence_score * _TRUNCATION_PENALTY,
        4,
    )
    # Clamp to [0.0, 1.0]
    penalized_score = max(0.0, min(1.0, penalized_score))
    logger.debug(
        "writer_truncation_penalty",
        original_confidence=output.confidence_score,
        penalized_confidence=penalized_score,
    )
    return evolve(output, confidence_score=penalized_score)

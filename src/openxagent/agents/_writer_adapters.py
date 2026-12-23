"""Writer X platform post-processors -- 280-char constraint enforcement.

Validates and enforces X thread constraints on raw posts and WriterOutput,
including auto-truncation with confidence penalty (0.85) per Doc #8 §13.6.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

import structlog

from openxagent.models.base import evolve

if TYPE_CHECKING:
    from openxagent.models.writer import WriterOutput

logger = structlog.get_logger(__name__)

_TRUNCATION_PENALTY = 0.85
_X_POST_CHAR_LIMIT = 280
_X_MAX_THREAD_POSTS = 25


def enforce_x_post_limits(
    posts: list[str],
    *,
    mode: str = "thread",
) -> tuple[list[str], bool]:
    """Clamp raw X posts to <= 280 chars and <= 25 posts BEFORE validation.

    Returns ``(clamped_posts, was_truncated)``. Fixes audit M-04 where
    post-validation truncation was unreachable because ``WriterOutput``
    rejected >280-char posts first.
    """
    truncated = False
    cleaned = [p.strip() for p in posts if p and p.strip()]
    if mode == "single" and len(cleaned) > 1:
        cleaned = cleaned[:1]
        truncated = True
    elif len(cleaned) > _X_MAX_THREAD_POSTS:
        cleaned = cleaned[:_X_MAX_THREAD_POSTS]
        truncated = True

    result: list[str] = []
    for post in cleaned:
        if len(post) > _X_POST_CHAR_LIMIT:
            result.append(post[: _X_POST_CHAR_LIMIT - 3].rstrip() + "...")
            truncated = True
        else:
            result.append(post)
    return result, truncated


def validate_and_enforce_platform_constraints(
    output: WriterOutput,
    *,
    already_truncated: bool = False,
) -> WriterOutput:
    """Validate X thread constraints, truncating and applying penalty if needed."""
    posts, truncated = enforce_x_post_limits(
        list(output.x_thread.thread_posts),
        mode=output.x_thread.mode,
    )
    was_truncated = truncated or already_truncated

    x_thread = output.x_thread
    if truncated and posts:
        x_thread = evolve(x_thread, thread_posts=posts)

    result = evolve(output, x_thread=x_thread)
    if was_truncated:
        result = apply_truncation_penalty(result)
    return result


def apply_truncation_penalty(output: WriterOutput) -> WriterOutput:
    """Multiply confidence_score by 0.85 when truncation occurred."""
    penalized_score = round(output.confidence_score * _TRUNCATION_PENALTY, 4)
    penalized_score = max(0.0, min(1.0, penalized_score))
    logger.debug(
        "writer_truncation_penalty",
        original_confidence=output.confidence_score,
        penalized_confidence=penalized_score,
    )
    return evolve(output, confidence_score=penalized_score)

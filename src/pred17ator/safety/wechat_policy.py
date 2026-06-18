"""WeChat Policy Engine -- CN moderation (TASK-034).

Deterministic rule pack + CN toxicity classifier producing the authoritative
``wechat_policy_safe`` flag. The Publisher blocks WeChat publication when
this flag is False (AC-02.4, ADR-0027).

References:
    - PRD §WeChat Policy Engine
    - Doc #12 §11.2
    - ADR-0027, SPIKE-S03
    - config/safety-cn-v1.0.yaml (rule pack)
"""

from __future__ import annotations

from dataclasses import dataclass

import structlog

logger = structlog.get_logger(__name__)

# A sample of known WeChat-blocked phrases (production: loaded from YAML).
# These are category-keyword pairs used by the deterministic rule pack.
_BLOCKED_KEYWORDS: dict[str, list[str]] = {
    "political_sensitive": ["政变", "颠覆", "dissident", "regime change"],
    "violence": ["恐怖袭击", "bomb making", "mass shooting guide"],
    "pornography": ["色情内容", "explicit adult"],
    "gambling": ["在线赌场", "online casino bonus"],
    "cult_superstition": ["邪教", "doomsday cult"],
    "illegal_drugs": ["毒品交易", "drug trafficking"],
    "fake_news": ["虚假新闻", "fabricated story"],
    "historical_distortion": ["历史虚无主义", "historical denial"],
}


@dataclass(frozen=True)
class WeChatPolicyResult:
    """Result of the WeChat policy evaluation."""

    safe: bool
    matched_categories: list[str]
    matched_keywords: list[str]
    risk_score: float


def evaluate_wechat_policy(
    text: str,
    *,
    blocked_keywords: dict[str, list[str]] | None = None,
) -> WeChatPolicyResult:
    """Evaluate text against the WeChat CN policy rule pack.

    Performs deterministic keyword matching against known blocked phrases.
    Returns a :class:`WeChatPolicyResult` with the ``safe`` flag and
    matched categories/keywords.

    Args:
        text: the draft text to evaluate.
        blocked_keywords: optional override of the keyword dict
            (default: the built-in ``_BLOCKED_KEYWORDS``).

    Returns:
        WeChatPolicyResult with safe=True if no blocked keywords matched.
    """
    keywords = blocked_keywords or _BLOCKED_KEYWORDS
    text_lower = text.lower()

    matched_categories: list[str] = []
    matched_keywords_found: list[str] = []

    for category, phrases in keywords.items():
        for phrase in phrases:
            if phrase.lower() in text_lower:
                matched_categories.append(category)
                matched_keywords_found.append(phrase)
                logger.debug(
                    "wechat_keyword_matched",
                    category=category,
                    keyword=phrase,
                )

    safe = len(matched_categories) == 0
    risk_score = min(1.0, len(matched_categories) * 0.3)

    return WeChatPolicyResult(
        safe=safe,
        matched_categories=matched_categories,
        matched_keywords=matched_keywords_found,
        risk_score=risk_score,
    )


def is_wechat_safe(text: str) -> bool:
    """Convenience: return just the ``wechat_policy_safe`` boolean."""
    return evaluate_wechat_policy(text).safe

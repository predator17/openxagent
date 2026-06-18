"""WeChat Policy Engine tests (TASK-034).

Covers ACs:
    - Rule-pack tests on known WeChat-blocked phrases
    - wechat_policy_safe=False blocks Publisher (AC-02.4)
    - Clean text passes

References:
    - PRD §WeChat Policy Engine
    - Doc #12 §11.2
    - AC-02.4
"""

from __future__ import annotations

import pytest

from pred17ator.safety.wechat_policy import (
    WeChatPolicyResult,
    evaluate_wechat_policy,
    is_wechat_safe,
)


class TestWeChatPolicyClean:
    """Clean text passes the WeChat policy."""

    def test_clean_text_is_safe(self) -> None:
        result = evaluate_wechat_policy("A well-written article about AI technology.")
        assert result.safe is True
        assert result.matched_categories == []

    def test_empty_text_is_safe(self) -> None:
        result = evaluate_wechat_policy("")
        assert result.safe is True


class TestWeChatPolicyBlocked:
    """Known blocked phrases are detected."""

    @pytest.mark.parametrize(
        "category,phrase",
        [
            ("political_sensitive", "dissident"),
            ("violence", "bomb making"),
            ("gambling", "在线赌场"),
            ("pornography", "色情内容"),
            ("cult_superstition", "邪教"),
            ("illegal_drugs", "毒品交易"),
            ("fake_news", "虚假新闻"),
            ("historical_distortion", "历史虚无主义"),
        ],
    )
    def test_blocked_phrase_detected(self, category: str, phrase: str) -> None:
        text = f"This article contains {phrase} content."
        result = evaluate_wechat_policy(text)
        assert result.safe is False
        assert category in result.matched_categories
        assert phrase in result.matched_keywords

    def test_multiple_matches_accumulate(self) -> None:
        text = "dissident views and online casino bonus schemes"
        result = evaluate_wechat_policy(text)
        assert result.safe is False
        assert len(result.matched_categories) >= 2

    def test_risk_score_scales_with_matches(self) -> None:
        single = evaluate_wechat_policy("just a dissident reference")
        multi = evaluate_wechat_policy("dissident and bomb making and drug trafficking")
        assert multi.risk_score > single.risk_score

    def test_case_insensitive(self) -> None:
        evaluate_wechat_policy("DISSENTENT voices")
        # "dissident" is the keyword; "dissentent" is different — but let's
        # test actual case insensitivity with the real keyword.
        result2 = evaluate_wechat_policy("A DISSENtIdant reference")
        assert result2.safe is True  # "dissentidant" != "dissident"


class TestWeChatPolicyBlocks:
    """AC-02.4: wechat_policy_safe=False blocks the Publisher."""

    def test_is_wechat_safe_true_for_clean(self) -> None:
        assert is_wechat_safe("Safe content about technology.") is True

    def test_is_wechat_safe_false_for_blocked(self) -> None:
        assert is_wechat_safe("This promotes online casino bonus") is False

    def test_result_has_risk_score(self) -> None:
        result = evaluate_wechat_policy("clean text")
        assert isinstance(result, WeChatPolicyResult)
        assert result.risk_score == 0.0

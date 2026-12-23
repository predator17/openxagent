"""Tests for UserFeedback and HumanCheckpointDecision.

References:
    - Doc #7 §17 (UserFeedback, HumanCheckpointDecision)
"""

from __future__ import annotations

from datetime import UTC, datetime

from pydantic import ValidationError
import pytest

from openxagent.models.user import (
    HumanCheckpointDecision,
    TopicSelectionDecision,
    UserFeedback,
)

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _utc_now() -> datetime:
    return datetime.now(UTC)


def _make_feedback(**overrides: object) -> UserFeedback:
    defaults = {
        "free_text": "Looks good, minor edits needed",
        "sentiment": "revise",
        "received_at": _utc_now(),
    }
    defaults.update(overrides)
    return UserFeedback(**defaults)


# ---------------------------------------------------------------------------
# UserFeedback
# ---------------------------------------------------------------------------


class TestUserFeedback:
    @pytest.mark.parametrize("sentiment", ["approve", "revise", "reject"])
    def test_sentiment_three_values(self, sentiment: str) -> None:
        uf = _make_feedback(sentiment=sentiment)
        assert uf.sentiment == sentiment

    def test_invalid_sentiment_rejected(self) -> None:
        with pytest.raises(ValidationError, match="literal"):
            _make_feedback(sentiment="unknown")

    def test_free_text_max_length(self) -> None:
        with pytest.raises(ValidationError, match="at most 4000"):
            _make_feedback(free_text="x" * 4001)

    def test_free_text_at_max_ok(self) -> None:
        uf = _make_feedback(free_text="x" * 4000)
        assert len(uf.free_text) == 4000

    def test_is_pii_redacted_default_true(self) -> None:
        uf = _make_feedback()
        assert uf.is_pii_redacted is True

    def test_section_targets_default_empty(self) -> None:
        uf = _make_feedback()
        assert uf.section_targets == []

    def test_requested_re_invokes_default_empty(self) -> None:
        uf = _make_feedback()
        assert uf.requested_re_invokes == []

    def test_received_at_naive_rejected(self) -> None:
        with pytest.raises(ValidationError, match="timezone"):
            _make_feedback(
                received_at=datetime(2026, 1, 1, 12, 0, 0),  # noqa: DTZ001
            )

    def test_extra_rejected(self) -> None:
        with pytest.raises(ValidationError, match="Extra inputs"):
            _make_feedback(extra=True)

    def test_requested_re_invokes_valid_subset(self) -> None:
        uf = _make_feedback(
            requested_re_invokes=["writer", "editor"],
        )
        assert uf.requested_re_invokes == ["writer", "editor"]

    def test_requested_re_invokes_invalid_rejected(self) -> None:
        with pytest.raises(ValidationError, match="invalid nodes"):
            _make_feedback(
                requested_re_invokes=["supervisor", "publisher"],
            )

    @pytest.mark.parametrize("node", ["writer", "visual", "editor", "researcher"])
    def test_requested_re_invokes_four_valid_values(self, node: str) -> None:
        uf = _make_feedback(requested_re_invokes=[node])
        assert uf.requested_re_invokes == [node]

    def test_free_text_min_length_1(self) -> None:
        with pytest.raises(ValidationError, match="at least 1"):
            _make_feedback(free_text="")

    def test_free_text_single_char_ok(self) -> None:
        uf = _make_feedback(free_text="A")
        assert uf.free_text == "A"

    def test_versioned_model_defaults(self) -> None:
        uf = _make_feedback()
        assert uf.schema_version == "1.0"
        assert uf.correlation_id is not None

    def test_json_roundtrip(self) -> None:
        uf = _make_feedback()
        json_str = uf.model_dump_json()
        restored = UserFeedback.model_validate_json(json_str)
        assert restored.sentiment == uf.sentiment
        assert restored.free_text == uf.free_text
        assert restored.is_pii_redacted is True
        assert restored.section_targets == []
        assert restored.requested_re_invokes == []
        assert restored.schema_version == "1.0"


# ---------------------------------------------------------------------------
# HumanCheckpointDecision
# ---------------------------------------------------------------------------


class TestHumanCheckpointDecision:
    def test_not_approved_requires_feedback(self) -> None:
        with pytest.raises(ValidationError, match="approved=False requires feedback"):
            HumanCheckpointDecision(
                approved=False,
                feedback=None,
            )

    def test_not_approved_with_feedback_ok(self) -> None:
        hcd = HumanCheckpointDecision(
            approved=False,
            feedback=_make_feedback(),
        )
        assert hcd.approved is False
        assert hcd.feedback is not None

    def test_approved_no_feedback_ok(self) -> None:
        hcd = HumanCheckpointDecision(
            approved=True,
            feedback=None,
        )
        assert hcd.approved is True

    def test_auto_paused_only_tier_3(self) -> None:
        with pytest.raises(
            ValidationError,
            match="auto_paused only valid at timeout_tier == 3",
        ):
            HumanCheckpointDecision(
                approved=False,
                feedback=_make_feedback(),
                timeout_tier=1,
                auto_paused=True,
            )

    def test_auto_paused_at_tier_3_ok(self) -> None:
        hcd = HumanCheckpointDecision(
            approved=False,
            feedback=_make_feedback(),
            timeout_tier=3,
            auto_paused=True,
        )
        assert hcd.auto_paused is True

    def test_approved_and_auto_paused_mutually_exclusive(self) -> None:
        with pytest.raises(ValidationError, match="mutually exclusive"):
            HumanCheckpointDecision(
                approved=True,
                feedback=_make_feedback(),
                timeout_tier=3,
                auto_paused=True,
            )

    def test_timeout_tier_strict_mode_string_rejected(self) -> None:
        with pytest.raises(ValidationError, match="Input should be"):
            HumanCheckpointDecision(
                approved=True,
                timeout_tier="0",
            )

    @pytest.mark.parametrize("tier", [0, 1, 2, 3])
    def test_timeout_tier_values(self, tier: int) -> None:
        hcd = HumanCheckpointDecision(approved=True, timeout_tier=tier)
        assert hcd.timeout_tier == tier

    def test_timeout_tier_invalid_rejected(self) -> None:
        with pytest.raises(ValidationError, match="literal"):
            HumanCheckpointDecision(approved=True, timeout_tier=4)

    @pytest.mark.parametrize("channel", ["telegram", "discord", "slack", "email", "ui"])
    def test_channel_five_values(self, channel: str) -> None:
        hcd = HumanCheckpointDecision(approved=True, channel=channel)
        assert hcd.channel == channel

    def test_channel_default_ui(self) -> None:
        hcd = HumanCheckpointDecision(approved=True)
        assert hcd.channel == "ui"

    def test_auto_paused_default_false(self) -> None:
        hcd = HumanCheckpointDecision(approved=True)
        assert hcd.auto_paused is False

    def test_extra_rejected(self) -> None:
        with pytest.raises(ValidationError, match="Extra inputs"):
            HumanCheckpointDecision(approved=True, extra=True)  # type: ignore[call-arg]

    def test_versioned_model_defaults(self) -> None:
        hcd = HumanCheckpointDecision(approved=True)
        assert hcd.schema_version == "1.0"
        assert hcd.correlation_id is not None

    def test_json_roundtrip(self) -> None:
        hcd = HumanCheckpointDecision(
            approved=False,
            feedback=_make_feedback(),
            timeout_tier=2,
            channel="slack",
        )
        json_str = hcd.model_dump_json()
        restored = HumanCheckpointDecision.model_validate_json(json_str)
        assert restored.approved == hcd.approved
        assert restored.channel == "slack"
        assert restored.timeout_tier == 2
        assert restored.feedback is not None
        assert restored.feedback.sentiment == "revise"
        assert restored.auto_paused is False
        assert restored.schema_version == "1.0"

    def test_edited_posts_optional(self) -> None:
        hcd = HumanCheckpointDecision(
            approved=True,
            edited_posts=["Edited hook 1/2", "Edited body 2/2"],
        )
        assert hcd.edited_posts == ["Edited hook 1/2", "Edited body 2/2"]


class TestTopicSelectionDecision:
    def test_defaults(self) -> None:
        d = TopicSelectionDecision()
        assert d.selected_index == 0
        assert d.custom_title is None
        assert d.custom_angle is None

    def test_custom_overrides(self) -> None:
        d = TopicSelectionDecision(
            selected_index=2,
            custom_title="Refined Title",
            custom_angle="Contrarian X angle",
        )
        assert d.selected_index == 2
        assert d.custom_title == "Refined Title"
        assert d.custom_angle == "Contrarian X angle"

    def test_negative_index_rejected(self) -> None:
        with pytest.raises(ValidationError, match="greater than or equal to 0"):
            TopicSelectionDecision(selected_index=-1)

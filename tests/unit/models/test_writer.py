"""Tests for WriterOutput and platform adaptation models.

References:
    - Doc #7 §9 (WriterOutput, MediumAdaptation, WeChatAdaptation, XThreadAdaptation)
    - Doc #9 CT-writer-001..003 (PRD anchor tests)
    - PRD §Data Models lines 187-214
"""

from __future__ import annotations

from pydantic import ValidationError
import pytest

from pred17ator.models.base import TraceMetadata
from pred17ator.models.writer import (
    MediumAdaptation,
    WeChatAdaptation,
    WriterOutput,
    XThreadAdaptation,
)

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _make_medium() -> MediumAdaptation:
    return MediumAdaptation(
        title="Test Title",
        subtitle="Test Subtitle",
        tags=["ai", "python"],
    )


def _make_wechat() -> WeChatAdaptation:
    return WeChatAdaptation(
        title="Test Title",
        summary="Test summary",
        wechat_friendly_hooks=["hook1"],
        censorship_safe=True,
    )


def _make_x_thread() -> XThreadAdaptation:
    return XThreadAdaptation(
        thread_posts=["Short post"],
    )


# ---------------------------------------------------------------------------
# MediumAdaptation
# ---------------------------------------------------------------------------


class TestMediumAdaptation:
    def test_construction(self) -> None:
        m = _make_medium()
        assert m.title == "Test Title"
        assert m.subtitle == "Test Subtitle"
        assert m.tags == ["ai", "python"]

    def test_tags_min_length_1(self) -> None:
        with pytest.raises(ValidationError, match="at least 1"):
            MediumAdaptation(title="T", subtitle="S", tags=[])

    def test_tags_max_length_5(self) -> None:
        with pytest.raises(ValidationError, match="at most 5"):
            MediumAdaptation(
                title="T",
                subtitle="S",
                tags=["a", "b", "c", "d", "e", "f"],
            )

    def test_canonical_url_optional(self) -> None:
        m = MediumAdaptation(title="T", subtitle="S", tags=["tag"])
        assert m.canonical_url is None

    def test_canonical_url_with_value(self) -> None:
        m = MediumAdaptation(
            title="T",
            subtitle="S",
            tags=["tag"],
            canonical_url="https://example.com/post",
        )
        assert m.canonical_url == "https://example.com/post"

    def test_medium_adaptation_title_empty_ok(self) -> None:
        """MediumAdaptation accepts empty title (no min_length on title)."""
        m = MediumAdaptation(title="", subtitle="sub", tags=["tag"])
        assert m.title == ""

    def test_extra_rejected(self) -> None:
        with pytest.raises(ValidationError, match="Extra inputs"):
            MediumAdaptation(title="T", subtitle="S", tags=["a"], extra=True)  # type: ignore[call-arg]


# ---------------------------------------------------------------------------
# WeChatAdaptation
# ---------------------------------------------------------------------------


class TestWeChatAdaptation:
    def test_construction(self) -> None:
        w = _make_wechat()
        assert w.censorship_safe is True
        assert w.title == "Test Title"
        assert w.summary == "Test summary"

    def test_hooks_min_length_1(self) -> None:
        with pytest.raises(ValidationError, match="at least 1"):
            WeChatAdaptation(
                title="T",
                summary="S",
                wechat_friendly_hooks=[],
                censorship_safe=True,
            )

    def test_hooks_max_length_5(self) -> None:
        with pytest.raises(ValidationError, match="at most 5"):
            WeChatAdaptation(
                title="T",
                summary="S",
                wechat_friendly_hooks=["h1", "h2", "h3", "h4", "h5", "h6"],
                censorship_safe=True,
            )

    def test_censorship_safe_false_ok(self) -> None:
        w = WeChatAdaptation(
            title="T",
            summary="S",
            wechat_friendly_hooks=["h"],
            censorship_safe=False,
        )
        assert w.censorship_safe is False

    def test_wechat_adaptation_summary_empty_ok(self) -> None:
        """WeChatAdaptation accepts empty summary (no min_length on summary)."""
        w = WeChatAdaptation(
            title="t",
            summary="",
            wechat_friendly_hooks=["h"],
            censorship_safe=True,
        )
        assert w.summary == ""

    def test_extra_rejected(self) -> None:
        with pytest.raises(ValidationError, match="Extra inputs"):
            WeChatAdaptation(
                title="T",
                summary="S",
                wechat_friendly_hooks=["h"],
                censorship_safe=True,
                extra=True,  # type: ignore[call-arg]
            )


# ---------------------------------------------------------------------------
# XThreadAdaptation
# ---------------------------------------------------------------------------


class TestXThreadAdaptation:
    def test_construction(self) -> None:
        x = _make_x_thread()
        assert x.thread_posts == ["Short post"]
        assert x.media_attachments == []

    def test_thread_posts_min_length_1(self) -> None:
        with pytest.raises(ValidationError, match="at least 1"):
            XThreadAdaptation(thread_posts=[])

    def test_thread_posts_max_length_25(self) -> None:
        with pytest.raises(ValidationError, match="at most 25"):
            XThreadAdaptation(thread_posts=[f"Post {i}" for i in range(26)])

    def test_x_post_280_char_limit(self) -> None:
        with pytest.raises(ValidationError, match="exceeds 280 chars"):
            XThreadAdaptation(thread_posts=["x" * 281])

    def test_x_post_at_280_chars_ok(self) -> None:
        x = XThreadAdaptation(thread_posts=["x" * 280])
        assert len(x.thread_posts[0]) == 280

    def test_x_post_empty_string_rejected(self) -> None:
        with pytest.raises(ValidationError, match="must not be empty"):
            XThreadAdaptation(thread_posts=[""])

    def test_media_attachments_default_empty(self) -> None:
        x = XThreadAdaptation(thread_posts=["post"])
        assert x.media_attachments == []

    def test_media_attachments_with_values(self) -> None:
        x = XThreadAdaptation(
            thread_posts=["post"],
            media_attachments=["https://img.example.com/1.png"],
        )
        assert len(x.media_attachments) == 1

    def test_x_thread_media_attachments_empty_strings(self) -> None:
        """XThreadAdaptation accepts media_attachments with empty strings (no URL validation)."""
        x = XThreadAdaptation(
            thread_posts=["post"],
            media_attachments=["", "http://example.com/img.png"],
        )
        assert len(x.media_attachments) == 2
        assert x.media_attachments[0] == ""
        assert x.media_attachments[1] == "http://example.com/img.png"

    def test_extra_rejected(self) -> None:
        with pytest.raises(ValidationError, match="Extra inputs"):
            XThreadAdaptation(thread_posts=["post"], extra=True)  # type: ignore[call-arg]


# ---------------------------------------------------------------------------
# WriterOutput
# ---------------------------------------------------------------------------


class TestWriterOutput:
    def test_prd_verbatim_payload_ct_writer_001(self) -> None:
        """CT-writer-001: WriterOutput accepts PRD v1.4 lines 187-214 verbatim payload."""
        wo = WriterOutput(
            draft_markdown="# Hello World\nSome content.",
            medium=_make_medium(),
            wechat=_make_wechat(),
            x_thread=_make_x_thread(),
            confidence_score=0.85,
            sources=["https://example.com"],
        )
        assert wo.draft_markdown == "# Hello World\nSome content."
        assert wo.confidence_score == 0.85
        assert len(wo.sources) == 1

    def test_extra_field_rejected_ct_writer_002(self) -> None:
        """CT-writer-002: WriterOutput rejects unknown fields."""
        with pytest.raises(ValidationError, match="Extra inputs"):
            WriterOutput(
                draft_markdown="# Test",
                medium=_make_medium(),
                wechat=_make_wechat(),
                x_thread=_make_x_thread(),
                confidence_score=0.5,
                sources=[],
                unknown_field="bad",  # type: ignore[call-arg]
            )

    def test_auto_derive_word_count_ct_writer_003(self) -> None:
        """CT-writer-003: word_count auto-derived; trace defaults to unset."""
        wo = WriterOutput(
            draft_markdown="one two three four five",
            medium=_make_medium(),
            wechat=_make_wechat(),
            x_thread=_make_x_thread(),
            confidence_score=0.9,
            sources=[],
        )
        assert wo.word_count == 5
        assert wo.trace == TraceMetadata.unset()

    def test_word_count_empty_string_stays_zero(self) -> None:
        wo = WriterOutput(
            draft_markdown="",
            medium=_make_medium(),
            wechat=_make_wechat(),
            x_thread=_make_x_thread(),
            confidence_score=0.9,
            sources=[],
        )
        assert wo.word_count == 0

    def test_word_count_whitespace_only_stays_zero(self) -> None:
        """Whitespace-only markdown yields 0 words after str_strip_whitespace."""
        wo = WriterOutput(
            draft_markdown="   \n\t  ",
            medium=_make_medium(),
            wechat=_make_wechat(),
            x_thread=_make_x_thread(),
            confidence_score=0.9,
            sources=[],
        )
        assert wo.word_count == 0

    def test_explicit_word_count_zero_preserved(self) -> None:
        """Explicit word_count=0 should NOT be overridden by auto-derivation."""
        wo = WriterOutput(
            draft_markdown="one two three",
            medium=_make_medium(),
            wechat=_make_wechat(),
            x_thread=_make_x_thread(),
            confidence_score=0.9,
            sources=[],
            word_count=0,
        )
        assert wo.word_count == 0

    def test_word_count_negative_rejected(self) -> None:
        with pytest.raises(ValidationError, match="greater than or equal to 0"):
            WriterOutput(
                draft_markdown="text",
                medium=_make_medium(),
                wechat=_make_wechat(),
                x_thread=_make_x_thread(),
                confidence_score=0.9,
                sources=[],
                word_count=-5,
            )

    def test_word_count_single_word(self) -> None:
        wo = WriterOutput(
            draft_markdown="hello",
            medium=_make_medium(),
            wechat=_make_wechat(),
            x_thread=_make_x_thread(),
            confidence_score=0.9,
            sources=[],
        )
        assert wo.word_count == 1

    def test_explicit_word_count_preserved(self) -> None:
        wo = WriterOutput(
            draft_markdown="one two three",
            medium=_make_medium(),
            wechat=_make_wechat(),
            x_thread=_make_x_thread(),
            confidence_score=0.9,
            sources=[],
            word_count=42,
        )
        assert wo.word_count == 42

    def test_word_count_explicit_one_preserved(self) -> None:
        """Explicit word_count=1 is preserved (not overridden by auto-derive)."""
        wo = WriterOutput(
            draft_markdown="one two three four five six",
            medium=_make_medium(),
            wechat=_make_wechat(),
            x_thread=_make_x_thread(),
            confidence_score=0.9,
            sources=[],
            word_count=1,
        )
        assert wo.word_count == 1

    def test_confidence_score_upper_bound(self) -> None:
        with pytest.raises(ValidationError, match="less than or equal to 1"):
            WriterOutput(
                draft_markdown="text",
                medium=_make_medium(),
                wechat=_make_wechat(),
                x_thread=_make_x_thread(),
                confidence_score=1.5,
                sources=[],
            )

    def test_confidence_score_negative_rejected(self) -> None:
        with pytest.raises(ValidationError, match="greater than or equal to 0"):
            WriterOutput(
                draft_markdown="text",
                medium=_make_medium(),
                wechat=_make_wechat(),
                x_thread=_make_x_thread(),
                confidence_score=-0.1,
                sources=[],
            )

    def test_confidence_score_zero_ok(self) -> None:
        wo = WriterOutput(
            draft_markdown="text",
            medium=_make_medium(),
            wechat=_make_wechat(),
            x_thread=_make_x_thread(),
            confidence_score=0.0,
            sources=[],
        )
        assert wo.confidence_score == 0.0

    def test_confidence_score_one_ok(self) -> None:
        wo = WriterOutput(
            draft_markdown="text",
            medium=_make_medium(),
            wechat=_make_wechat(),
            x_thread=_make_x_thread(),
            confidence_score=1.0,
            sources=[],
        )
        assert wo.confidence_score == 1.0

    def test_frozen_anchor_six_prd_fields(self) -> None:
        """PRD-frozen: draft_markdown, medium, wechat, x_thread, confidence_score, sources."""
        fields = WriterOutput.model_fields
        required_fields = (
            "draft_markdown",
            "medium",
            "wechat",
            "x_thread",
            "confidence_score",
            "sources",
        )
        for name in required_fields:
            assert name in fields, f"Missing PRD-frozen field: {name}"
        assert fields["draft_markdown"].annotation is str
        assert fields["confidence_score"].annotation is float

    def test_citations_default_empty(self) -> None:
        wo = WriterOutput(
            draft_markdown="text",
            medium=_make_medium(),
            wechat=_make_wechat(),
            x_thread=_make_x_thread(),
            confidence_score=0.9,
            sources=[],
        )
        assert wo.citations == []

    @pytest.mark.parametrize("lang", ["en", "zh-CN", "zh-TW"])
    def test_primary_language_three_values(self, lang: str) -> None:
        wo = WriterOutput(
            draft_markdown="text",
            medium=_make_medium(),
            wechat=_make_wechat(),
            x_thread=_make_x_thread(),
            confidence_score=0.9,
            sources=[],
            primary_language=lang,  # type: ignore[arg-type]
        )
        assert wo.primary_language == lang

    def test_primary_language_default_en(self) -> None:
        wo = WriterOutput(
            draft_markdown="text",
            medium=_make_medium(),
            wechat=_make_wechat(),
            x_thread=_make_x_thread(),
            confidence_score=0.9,
            sources=[],
        )
        assert wo.primary_language == "en"

    def test_trace_default_unset(self) -> None:
        wo = WriterOutput(
            draft_markdown="text",
            medium=_make_medium(),
            wechat=_make_wechat(),
            x_thread=_make_x_thread(),
            confidence_score=0.9,
            sources=[],
        )
        assert wo.trace == TraceMetadata.unset()

    def test_versioned_model_defaults(self) -> None:
        wo = WriterOutput(
            draft_markdown="text",
            medium=_make_medium(),
            wechat=_make_wechat(),
            x_thread=_make_x_thread(),
            confidence_score=0.9,
            sources=[],
        )
        assert wo.schema_version == "1.0"
        assert wo.correlation_id is not None

    def test_json_roundtrip(self) -> None:
        wo = WriterOutput(
            draft_markdown="# Hello",
            medium=_make_medium(),
            wechat=_make_wechat(),
            x_thread=_make_x_thread(),
            confidence_score=0.75,
            sources=["https://example.com"],
        )
        json_str = wo.model_dump_json()
        restored = WriterOutput.model_validate_json(json_str)
        assert restored.draft_markdown == wo.draft_markdown
        assert restored.confidence_score == wo.confidence_score
        assert restored.word_count == wo.word_count
        assert restored.primary_language == wo.primary_language
        assert restored.sources == wo.sources
        assert restored.schema_version == "1.0"

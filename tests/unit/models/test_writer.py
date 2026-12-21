"""Tests for X-only WriterOutput and XThreadAdaptation models.

References:
    - Doc #7 §9 (WriterOutput, XThreadAdaptation)
    - Doc #9 CT-writer-001..003
"""

from __future__ import annotations

from pydantic import ValidationError
import pytest

from pred17ator.models.base import TraceMetadata
from pred17ator.models.writer import (
    WriterOutput,
    XThreadAdaptation,
)

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _make_x_thread(**overrides: object) -> XThreadAdaptation:
    defaults: dict[str, object] = {"thread_posts": ["Short post"]}
    defaults.update(overrides)
    return XThreadAdaptation(**defaults)


# ---------------------------------------------------------------------------
# XThreadAdaptation
# ---------------------------------------------------------------------------


class TestXThreadAdaptation:
    def test_construction(self) -> None:
        x = _make_x_thread()
        assert x.thread_posts == ["Short post"]
        assert x.media_attachments == []
        assert x.hashtags == []
        assert x.mode == "thread"

    def test_single_mode_supported(self) -> None:
        x = _make_x_thread(mode="single", hashtags=["#AI", "#X"])
        assert x.mode == "single"
        assert x.hashtags == ["#AI", "#X"]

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

    def test_extra_rejected(self) -> None:
        with pytest.raises(ValidationError, match="Extra inputs"):
            XThreadAdaptation(thread_posts=["post"], extra=True)  # type: ignore[call-arg]


# ---------------------------------------------------------------------------
# WriterOutput X-only contract tests
# ---------------------------------------------------------------------------


class TestWriterOutput:
    def test_x_only_payload_ct_writer_001(self) -> None:
        wo = WriterOutput(
            draft_markdown="# Hello World\nSome content.",
            x_thread=_make_x_thread(),
            confidence_score=0.85,
            sources=["https://example.com"],
        )
        assert wo.draft_markdown == "# Hello World\nSome content."
        assert wo.confidence_score == 0.85
        assert len(wo.sources) == 1

    def test_legacy_medium_or_wechat_fields_rejected(self) -> None:
        with pytest.raises(ValidationError, match="Extra inputs"):
            WriterOutput(
                draft_markdown="# Test",
                x_thread=_make_x_thread(),
                confidence_score=0.5,
                sources=[],
                medium={"title": "T", "subtitle": "S", "tags": ["a"]},  # type: ignore[call-arg]
            )
        with pytest.raises(ValidationError, match="Extra inputs"):
            WriterOutput(
                draft_markdown="# Test",
                x_thread=_make_x_thread(),
                confidence_score=0.5,
                sources=[],
                wechat={"title": "T"},  # type: ignore[call-arg]
            )

    def test_extra_field_rejected_ct_writer_002(self) -> None:
        with pytest.raises(ValidationError, match="Extra inputs"):
            WriterOutput(
                draft_markdown="# Test",
                x_thread=_make_x_thread(),
                confidence_score=0.5,
                sources=[],
                unknown_field="bad",  # type: ignore[call-arg]
            )

    def test_auto_derive_word_count_ct_writer_003(self) -> None:
        wo = WriterOutput(
            draft_markdown="one two three four five",
            x_thread=_make_x_thread(),
            confidence_score=0.9,
            sources=[],
        )
        assert wo.word_count == 5
        assert wo.trace == TraceMetadata.unset()

    def test_word_count_empty_string_stays_zero(self) -> None:
        wo = WriterOutput(
            draft_markdown="",
            x_thread=_make_x_thread(),
            confidence_score=0.9,
            sources=[],
        )
        assert wo.word_count == 0

    def test_word_count_whitespace_only_stays_zero(self) -> None:
        wo = WriterOutput(
            draft_markdown="   \n\t  ",
            x_thread=_make_x_thread(),
            confidence_score=0.9,
            sources=[],
        )
        assert wo.word_count == 0

    def test_explicit_word_count_zero_preserved(self) -> None:
        wo = WriterOutput(
            draft_markdown="one two three",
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
                x_thread=_make_x_thread(),
                confidence_score=0.9,
                sources=[],
                word_count=-5,
            )

    def test_explicit_word_count_preserved(self) -> None:
        wo = WriterOutput(
            draft_markdown="one two three",
            x_thread=_make_x_thread(),
            confidence_score=0.9,
            sources=[],
            word_count=42,
        )
        assert wo.word_count == 42

    def test_confidence_score_bounds(self) -> None:
        with pytest.raises(ValidationError, match="less than or equal to 1"):
            WriterOutput(
                draft_markdown="text",
                x_thread=_make_x_thread(),
                confidence_score=1.5,
                sources=[],
            )
        with pytest.raises(ValidationError, match="greater than or equal to 0"):
            WriterOutput(
                draft_markdown="text",
                x_thread=_make_x_thread(),
                confidence_score=-0.1,
                sources=[],
            )

    def test_x_only_core_fields_present(self) -> None:
        fields = WriterOutput.model_fields
        for name in ("draft_markdown", "x_thread", "confidence_score", "sources"):
            assert name in fields
        assert "medium" not in fields
        assert "wechat" not in fields

    def test_citations_default_empty(self) -> None:
        wo = WriterOutput(
            draft_markdown="text",
            x_thread=_make_x_thread(),
            confidence_score=0.9,
            sources=[],
        )
        assert wo.citations == []

    @pytest.mark.parametrize("lang", ["en", "zh-CN", "zh-TW"])
    def test_primary_language_three_values(self, lang: str) -> None:
        wo = WriterOutput(
            draft_markdown="text",
            x_thread=_make_x_thread(),
            confidence_score=0.9,
            sources=[],
            primary_language=lang,
        )
        assert wo.primary_language == lang

    def test_primary_language_default_en(self) -> None:
        wo = WriterOutput(
            draft_markdown="text",
            x_thread=_make_x_thread(),
            confidence_score=0.9,
            sources=[],
        )
        assert wo.primary_language == "en"

    def test_json_roundtrip(self) -> None:
        wo = WriterOutput(
            draft_markdown="# Hello",
            x_thread=_make_x_thread(hashtags=["#AI"]),
            confidence_score=0.75,
            sources=["https://example.com"],
        )
        json_str = wo.model_dump_json()
        restored = WriterOutput.model_validate_json(json_str)
        assert restored.draft_markdown == wo.draft_markdown
        assert restored.confidence_score == wo.confidence_score
        assert restored.word_count == wo.word_count
        assert restored.x_thread.hashtags == ["#AI"]
        assert restored.schema_version == "1.0"

"""Unit tests for D9 CoercedStrList across all LLM-output Pydantic models."""

from __future__ import annotations

from datetime import UTC, datetime
from uuid import uuid4

from pydantic import ValidationError
import pytest

from openxagent.models.base import Citation, coerce_str_list
from openxagent.models.critic import CriticOutput, RubricScore
from openxagent.models.research import ResearchBrief, ResearchClaim
from openxagent.models.routing import RoutingDecision
from openxagent.models.safety import SafetyOutput
from openxagent.models.scout import TrendSignal
from openxagent.models.writer import WriterOutput, XThreadAdaptation

_FROZEN_DIMENSIONS = [
    ("engagement_potential", 0.25),
    ("clarity_readability", 0.20),
    ("emotional_resonance", 0.20),
    ("trend_mood_alignment", 0.15),
    ("factual_accuracy", 0.10),
    ("platform_optimization", 0.05),
    ("visual_synergy", 0.05),
]


def _make_claim(text: str) -> ResearchClaim:
    return ResearchClaim(
        claim=text,
        confidence=0.9,
        citations=[
            Citation(
                url="https://x.com/user/status/123",
                title="Post",
                accessed_at=datetime.now(UTC),
                snippet="snippet",
                source_type="x",
            )
        ],
    )


def _make_rubric() -> list[RubricScore]:
    return [
        RubricScore(dimension=dim, weight=w, score=80.0, rationale="Solid draft quality overall.")
        for dim, w in _FROZEN_DIMENSIONS
    ]


class TestCoerceStrListHelper:
    """Direct unit tests for coerce_str_list."""

    def test_none_and_blank_strings_become_empty_list(self) -> None:
        assert coerce_str_list(None) == []
        assert coerce_str_list("") == []
        assert coerce_str_list("   \n\t  ") == []

    def test_bare_string_wraps_as_single_item(self) -> None:
        assert coerce_str_list("  Punchy and data-driven  ") == ["Punchy and data-driven"]

    def test_multiline_bullets_and_numbered_lists_split(self) -> None:
        assert coerce_str_list("- Sharp hook\n- Cite sources\n- Keep under 240 chars") == [
            "Sharp hook",
            "Cite sources",
            "Keep under 240 chars",
        ]
        assert coerce_str_list("1. First\n2. Second") == ["First", "Second"]
        assert coerce_str_list("\u2022 Alpha\n\u2022 Beta") == ["Alpha", "Beta"]

    def test_list_drops_none_but_preserves_strings(self) -> None:
        assert coerce_str_list(["a", None, "b"]) == ["a", "b"]
        assert coerce_str_list(["", "keep"]) == ["", "keep"]

    def test_non_string_non_list_passed_through_for_validation_error(self) -> None:
        assert coerce_str_list(42) == 42
        assert coerce_str_list({"a": 1}) == {"a": 1}


class TestCoercedStrListAcrossAllLLMOutputSchemas:
    """Verify all 11 LLM-output list[str] fields coerce strings/None and reject invalid types."""

    def test_trend_signal_sample_posts(self) -> None:
        sig = TrendSignal(
            keyword="Grok 4.7",
            virality_score=0.8,
            sentiment_score=0.4,
            sample_posts="- Post A\n- Post B",
        )
        assert sig.sample_posts == ["Post A", "Post B"]
        sig_none = TrendSignal(
            keyword="Grok 4.7",
            virality_score=0.8,
            sentiment_score=0.4,
            sample_posts=None,
        )
        assert sig_none.sample_posts == []

    def test_research_brief_style_tone_hints_and_open_questions(self) -> None:
        claims = [_make_claim("A"), _make_claim("B"), _make_claim("C")]
        brief = ResearchBrief(
            topic_id=uuid4(),
            summary="Detailed summary",
            key_facts=claims,
            open_questions="What happens next?",
            style_tone_hints="- Conversational\n- Data-backed\n- Zero fluff",
        )
        assert brief.open_questions == ["What happens next?"]
        assert brief.style_tone_hints == ["Conversational", "Data-backed", "Zero fluff"]

        brief_none = ResearchBrief(
            topic_id=uuid4(),
            summary="Detailed summary",
            key_facts=claims,
            open_questions=None,
            style_tone_hints="",
        )
        assert brief_none.open_questions == []
        assert brief_none.style_tone_hints == []

        with pytest.raises(ValidationError):
            ResearchBrief(
                topic_id=uuid4(),
                summary="Detailed summary",
                key_facts=claims,
                style_tone_hints={"tone": "sharp"},
            )
        with pytest.raises(ValidationError):
            ResearchBrief(
                topic_id=uuid4(),
                summary="Detailed summary",
                key_facts=claims,
                style_tone_hints=123,
            )

    def test_writer_output_and_x_thread_fields(self) -> None:
        thread = XThreadAdaptation(
            thread_posts="Single punchy X post!",
            media_attachments="file:///tmp/hero.png",
            hashtags="#AI",
            mode="single",
        )
        assert thread.thread_posts == ["Single punchy X post!"]
        assert thread.media_attachments == ["file:///tmp/hero.png"]
        assert thread.hashtags == ["#AI"]

        wo = WriterOutput(
            draft_markdown="Draft body",
            x_thread=thread,
            confidence_score=0.9,
            sources="https://x.com/user/status/123",
        )
        assert wo.sources == ["https://x.com/user/status/123"]

        wo_none = WriterOutput(
            draft_markdown="Draft body",
            x_thread=XThreadAdaptation(
                thread_posts="- Post 1\n- Post 2",
                media_attachments=None,
                hashtags=None,
            ),
            confidence_score=0.9,
            sources=None,
        )
        assert wo_none.x_thread.thread_posts == ["Post 1", "Post 2"]
        assert wo_none.x_thread.media_attachments == []
        assert wo_none.x_thread.hashtags == []
        assert wo_none.sources == []

    def test_critic_output_rubric_failures_and_revise_suggestions(self) -> None:
        co = CriticOutput(
            overall_score=80.0,
            weighted_average=80.0,
            rubric=_make_rubric(),
            rubric_failures="factual_accuracy",
            revise_suggestions="- Tighten hook\n- Add metric",
            quality_band="amber",
        )
        assert co.rubric_failures == ["factual_accuracy"]
        assert co.revise_suggestions == ["Tighten hook", "Add metric"]

    def test_safety_output_moderation_models(self) -> None:
        so = SafetyOutput(
            passed=True,
            risk_score=0.05,
            recommended_action="approve",
            moderation_models="google/gemini-4-neon",
        )
        assert so.moderation_models == ["google/gemini-4-neon"]

    def test_routing_decision_re_invoke_nodes(self) -> None:
        rd = RoutingDecision(
            next_node="writer",
            reason="Revise with citations",
            max_iterations_remaining=2,
            re_invoke_nodes="- researcher\n- writer",
        )
        assert rd.re_invoke_nodes == ["researcher", "writer"]

        rd_single = RoutingDecision(
            next_node="writer",
            reason="Re-run writer",
            max_iterations_remaining=2,
            re_invoke_nodes="writer",
        )
        assert rd_single.re_invoke_nodes == ["writer"]

        with pytest.raises(ValidationError, match="invalid nodes"):
            RoutingDecision(
                next_node="writer",
                reason="Invalid node",
                max_iterations_remaining=2,
                re_invoke_nodes="publisher",
            )

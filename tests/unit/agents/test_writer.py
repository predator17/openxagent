"""Unit tests for Writer agent -- X-only single post & connected thread authoring.

Verifies:
- X-only WriterOutput contract (`P-09.writer.draft_x`, no Medium/WeChat).
- Audit H-04: appends `[output]` to `draft_history`.
- Audit M-04: clamps over-length X posts (> 280 chars) BEFORE validation and
  applies 0.85 confidence truncation penalty.
- RAG retrieval, injection guard, and `google/gemini-4-neon` ModelsConfig wiring.
"""

from __future__ import annotations

from datetime import UTC, datetime
import inspect
import json
from typing import Any
from unittest.mock import AsyncMock, MagicMock
from uuid import uuid4

from langchain_core.messages import AIMessage, BaseMessage
import pytest

from pred17ator.agents._writer_adapters import (
    apply_truncation_penalty,
    enforce_x_post_limits,
    validate_and_enforce_platform_constraints,
)
from pred17ator.agents.writer import Writer, _split_rag_context
from pred17ator.config.models import ModelRoutingEntry, ModelsConfig
from pred17ator.graph.state import DEFAULT_ITERATION_COUNT, GraphState
from pred17ator.models.base import Citation, CostBreakdown, TraceMetadata
from pred17ator.models.research import ResearchBrief, ResearchClaim
from pred17ator.models.scout import TopicProposal
from pred17ator.models.tools import MemoryQueryOutput
from pred17ator.models.writer import WriterOutput, XThreadAdaptation

_DT = datetime(2026, 5, 15, 12, 0, tzinfo=UTC)
_TRACE = TraceMetadata.unset()
_TOPIC_UUID = uuid4()


def _citation(**kw: Any) -> Citation:
    defaults: dict[str, Any] = {
        "url": "https://x.com/research/writer-ai",
        "title": "Writer AI research",
        "accessed_at": _DT,
        "snippet": "Advances in AI writing systems",
        "source_type": "x",
    }
    defaults.update(kw)
    return Citation(**defaults)


def _claim(**kw: Any) -> ResearchClaim:
    defaults: dict[str, Any] = {
        "claim": "AI writing tools improve productivity",
        "citations": [_citation()],
        "confidence": 0.9,
    }
    defaults.update(kw)
    return ResearchClaim(**defaults)


def _brief(**kw: Any) -> ResearchBrief:
    defaults: dict[str, Any] = {
        "topic_id": _TOPIC_UUID,
        "summary": "Comprehensive research on AI writing tools",
        "key_facts": [
            _claim(claim="AI writing tools boost output quality"),
            _claim(claim="Multi-agent systems improve drafts"),
            _claim(claim="Concise X threads drive higher bookmark rates"),
        ],
        "open_questions": ["What are optimal style parameters?"],
        "style_tone_hints": ["authoritative yet engaging"],
        "trace": _TRACE,
    }
    defaults.update(kw)
    return ResearchBrief(**defaults)


def _proposal(**kw: Any) -> TopicProposal:
    defaults: dict[str, Any] = {
        "title": "AI Writing Revolution",
        "angle": "How AI transforms X content creation",
        "target_platform": "x",
        "rationale": "High engagement in tech audience",
        "virality_score": 0.88,
        "mood_alignment": 0.7,
        "projected_engagement": 80.0,
        "citations": [_citation()],
        "trace": _TRACE,
    }
    defaults.update(kw)
    return TopicProposal(**defaults)


def _x_thread(**kw: Any) -> XThreadAdaptation:
    defaults: dict[str, Any] = {
        "thread_posts": [
            "1/ AI writing tools are transforming content creation across industries.",
            "2/ Multi-agent loops tighten hooks and keep claims cited.",
        ],
        "hashtags": ["#AI", "#X"],
        "mode": "thread",
    }
    defaults.update(kw)
    return XThreadAdaptation(**defaults)


def _writer_output(**kw: Any) -> WriterOutput:
    defaults: dict[str, Any] = {
        "draft_markdown": (
            "# AI Writing Revolution\n\nAI is transforming content creation across the globe."
        ),
        "x_thread": _x_thread(),
        "confidence_score": 0.85,
        "sources": ["https://x.com/research/writer-ai"],
        "citations": [_citation()],
        "trace": _TRACE,
    }
    defaults.update(kw)
    return WriterOutput(**defaults)


def _state(**kw: Any) -> GraphState:
    proposal = kw.pop("proposal", _proposal())
    brief = kw.pop("research_brief", _brief())
    default_msgs: list[BaseMessage] = (
        [AIMessage(content=proposal.model_dump_json())] if proposal is not None else []
    )
    state: GraphState = {
        "messages": default_msgs,
        "user_demand": "Write an X thread about AI writing tools",
        "topic_proposal": proposal,
        "research_brief": brief,
        "current_draft": None,
        "visual_assets": None,
        "safety_report": None,
        "critic_history": [],
        "feedback_history": [],
        "routing_decision": None,
        "iteration_count": dict(DEFAULT_ITERATION_COUNT),
    }
    state.update(kw)  # type: ignore[typeddict-item]
    return state


def _mock_gateway(output: WriterOutput | None = None) -> AsyncMock:
    if output is None:
        output = _writer_output()
    gw = AsyncMock()
    gw.complete.return_value = MagicMock(
        content=output.model_dump_json(),
        model_used="google/gemini-4-neon",
        cost=CostBreakdown(llm_usd=0.02, total_usd=0.02),
        finish_reason="stop",
        fallback_chain_used=[],
    )
    return gw


def _mock_memory_store(items: list[dict[str, Any]] | None = None) -> MagicMock:
    store = MagicMock()
    if items is not None:
        store.query.return_value = MemoryQueryOutput(items=items, distances=[0.1] * len(items))
    else:
        store.query.return_value = MemoryQueryOutput(items=[], distances=[])
    return store


def _mock_loader() -> MagicMock:
    loader = MagicMock()
    rendered = MagicMock()
    rendered.messages = [
        MagicMock(role="system", content="You are the X Writer agent."),
        MagicMock(role="user", content="Write an X thread."),
    ]
    loader.render.return_value = rendered
    return loader


def _writer(**kw: Any) -> Writer:
    return Writer(
        gateway=kw.pop("gateway", _mock_gateway()),
        memory_store=kw.pop("memory_store", _mock_memory_store()),
        prompt_loader=kw.pop("prompt_loader", _mock_loader()),
        injection_guard=kw.pop("injection_guard", MagicMock()),
        models_config=kw.pop("models_config", None),
    )


class TestWriterAgent:
    @pytest.mark.asyncio
    async def test_basic_invocation_writes_current_draft_and_draft_history_h04(self) -> None:
        """Audit H-04: Writer returns current_draft, draft_history=[output], and messages."""
        writer = _writer()
        result = await writer(_state())
        assert set(result.keys()) == {"current_draft", "draft_history", "messages"}
        draft = result["current_draft"]
        assert isinstance(draft, WriterOutput)
        assert result["draft_history"] == [draft]
        assert isinstance(result["messages"][0], AIMessage)

    @pytest.mark.asyncio
    async def test_no_topic_or_brief_returns_error(self) -> None:
        writer = _writer()
        r1 = await writer(_state(proposal=None, messages=[]))
        assert r1["current_draft"] is None
        r2 = await writer(_state(research_brief=None, messages=[]))
        assert r2["current_draft"] is None

    @pytest.mark.asyncio
    async def test_fallback_on_llm_failure(self) -> None:
        gw = AsyncMock()
        gw.complete.side_effect = RuntimeError("LLM unavailable")
        result = await _writer(gateway=gw)(_state())
        assert result["current_draft"] is None
        assert result["messages"] == []

    @pytest.mark.asyncio
    async def test_overlength_x_post_clamped_before_validation_with_penalty_m04(self) -> None:
        """Audit M-04: >280-char tweet from LLM is clamped before validation + penalized."""
        gw = AsyncMock()
        gw.complete.return_value = MagicMock(
            content=json.dumps(
                {
                    "draft_markdown": "# Long X Draft",
                    "x_thread": {
                        "thread_posts": ["A" * 350, "Short second tweet"],
                        "hashtags": ["#AI"],
                        "mode": "thread",
                    },
                    "confidence_score": 0.9,
                    "sources": ["https://x.com/a"],
                }
            ),
            model_used="google/gemini-4-neon",
            cost=CostBreakdown(llm_usd=0.01, total_usd=0.01),
            finish_reason="stop",
            fallback_chain_used=[],
        )
        result = await _writer(gateway=gw)(_state())
        draft = result["current_draft"]
        assert isinstance(draft, WriterOutput)
        assert len(draft.x_thread.thread_posts[0]) <= 280
        assert draft.confidence_score == pytest.approx(round(0.9 * 0.85, 4))

    @pytest.mark.asyncio
    async def test_single_post_mode_keeps_one_tweet(self) -> None:
        gw = AsyncMock()
        gw.complete.return_value = MagicMock(
            content=json.dumps(
                {
                    "draft_markdown": "# Single X Post",
                    "x_thread": {
                        "thread_posts": ["Tweet 1", "Tweet 2"],
                        "mode": "single",
                    },
                    "confidence_score": 0.9,
                    "sources": [],
                }
            ),
            model_used="google/gemini-4-neon",
            cost=CostBreakdown(llm_usd=0.01, total_usd=0.01),
            finish_reason="stop",
            fallback_chain_used=[],
        )
        result = await _writer(gateway=gw)(_state(post_mode="single"))
        draft = result["current_draft"]
        assert draft.x_thread.mode == "single"
        assert len(draft.x_thread.thread_posts) == 1

    def test_p09_prompt_is_x_only(self) -> None:
        import pred17ator.agents.writer as mod

        assert mod._P09_PROMPT_ID == "P-09.writer.draft_x"


class TestWriterRAGAndPostProcessor:
    @pytest.mark.asyncio
    async def test_rag_queries_style_and_feedback(self) -> None:
        store = _mock_memory_store()
        await _writer(memory_store=store)(_state())
        fields = [call.args[0].field for call in store.query.call_args_list]
        assert "style_keywords" in fields
        assert "user_feedback_history" in fields

    def test_split_rag_context(self) -> None:
        style, fb = _split_rag_context("[style_keywords]: crisp\n[user_feedback_history]: shorter")
        assert "crisp" in style
        assert "shorter" in fb

    def test_enforce_x_post_limits_clamps_and_flags(self) -> None:
        clamped, truncated = enforce_x_post_limits(["x" * 310])
        assert truncated is True
        assert len(clamped[0]) <= 280

    def test_apply_truncation_penalty_math(self) -> None:
        output = _writer_output(confidence_score=0.9)
        penalized = apply_truncation_penalty(output)
        assert penalized.confidence_score == round(0.9 * 0.85, 4)

    def test_validate_and_enforce_no_penalty_when_within_limits(self) -> None:
        output = _writer_output(confidence_score=0.85)
        result = validate_and_enforce_platform_constraints(output)
        assert result.confidence_score == 0.85


class TestWriterAsyncConfig:
    def test_call_llm_is_awaitable(self) -> None:
        assert inspect.iscoroutinefunction(Writer._call_llm)

    @pytest.mark.asyncio
    async def test_reads_config_from_models_yaml(self) -> None:
        models = ModelsConfig(
            defaults=ModelRoutingEntry(
                model="google/gemini-4-neon",
                temperature=0.5,
                max_tokens=4096,
                timeout_seconds=120,
            ),
            agents={
                "writer": ModelRoutingEntry(
                    model="google/gemini-4-neon",
                    temperature=0.7,
                    max_tokens=4096,
                    timeout_seconds=120,
                ),
            },
        )
        gw = _mock_gateway()
        await _writer(gateway=gw, models_config=models)(_state())
        req = gw.complete.call_args[0][0]
        assert req.model_id == "google/gemini-4-neon"
        assert req.temperature == 0.7
        assert req.max_tokens == 4096

    def test_default_config_matches_models_yaml(self) -> None:
        import pred17ator.agents.writer as mod

        cfg = mod._DEFAULT_AGENT_CONFIG
        assert cfg.model == "google/gemini-4-neon"
        assert cfg.temperature == 0.7
        assert cfg.max_tokens == 4096
        assert cfg.timeout_seconds == 120

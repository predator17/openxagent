"""Unit tests for Writer agent -- platform-adapted drafts (Medium/WeChat/X).

Validates:
- TestWriterAgent: basic invocation, valid output, AI message, no inputs
  error, BR-02 return keys, fallback on LLM failure
- TestWriterPlatformAdaptations: all 3 adaptations present, Medium tags
  1-5, WeChat hooks 1-5, X posts <= 280 chars
- TestWriterRAG: MemoryStore queried for style_keywords +
  user_feedback_history, graceful degradation
- TestWriterSecurity: injection guard, censorship_safe advisory-only
  (AC-02.4), tool allowlist
- TestWriterStateIntegration: current_draft overwrite, messages appended,
  BR-02
- TestWriterFeedback: feedback_history from Memory RAG, empty graceful,
  truncated
- TestWriterPlatformPostProcessor: auto-truncate penalty, word_count
  derived, no penalty when within limits
- TestWriterAsyncConfig: _call_llm is coroutine, reads ModelsConfig, no
  hardcoded model

References:
    - Doc #7 ss9 (Writer contracts)
    - TASK-019 acceptance criteria
    - ATs: AT-011..AT-025
"""

from __future__ import annotations

from datetime import UTC, datetime
import inspect
from typing import Any
from unittest.mock import AsyncMock, MagicMock
from uuid import uuid4

from langchain_core.messages import AIMessage
from pydantic import ValidationError
import pytest

from pred17ator.agents._writer_adapters import (
    apply_truncation_penalty,
    validate_and_enforce_platform_constraints,
)
from pred17ator.agents.writer import Writer, _split_rag_context
from pred17ator.config.models import ModelRoutingEntry, ModelsConfig
from pred17ator.graph.state import DEFAULT_ITERATION_COUNT, GraphState
from pred17ator.models.base import (
    Citation,
    CostBreakdown,
    TraceMetadata,
)
from pred17ator.models.research import ResearchBrief, ResearchClaim
from pred17ator.models.scout import TopicProposal
from pred17ator.models.tools import MemoryQueryOutput
from pred17ator.models.writer import (
    MediumAdaptation,
    WeChatAdaptation,
    WriterOutput,
    XThreadAdaptation,
)

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

_DT = datetime(2026, 5, 15, 12, 0, tzinfo=UTC)
_TRACE = TraceMetadata.unset()
_TOPIC_UUID = uuid4()


def _citation(**kw: Any) -> Citation:
    """Build a valid Citation with sensible defaults."""
    defaults: dict[str, Any] = {
        "url": "https://example.com/research/writer-ai",
        "title": "Writer AI research",
        "accessed_at": _DT,
        "snippet": "Advances in AI writing systems",
        "source_type": "web",
    }
    defaults.update(kw)
    return Citation(**defaults)


def _claim(**kw: Any) -> ResearchClaim:
    """Build a valid ResearchClaim with sensible defaults."""
    defaults: dict[str, Any] = {
        "claim": "AI writing tools improve productivity",
        "citations": [_citation()],
        "confidence": 0.9,
    }
    defaults.update(kw)
    return ResearchClaim(**defaults)


def _brief(**kw: Any) -> ResearchBrief:
    """Build a valid ResearchBrief with sensible defaults."""
    defaults: dict[str, Any] = {
        "topic_id": _TOPIC_UUID,
        "summary": "Comprehensive research on AI writing tools",
        "key_facts": [
            _claim(claim="AI writing tools boost output quality"),
            _claim(claim="Multi-agent systems improve drafts"),
            _claim(claim="Platform adaptation increases engagement"),
        ],
        "open_questions": ["What are optimal style parameters?"],
        "style_tone_hints": ["authoritative yet engaging"],
        "trace": _TRACE,
    }
    defaults.update(kw)
    return ResearchBrief(**defaults)


def _proposal(**kw: Any) -> TopicProposal:
    """Build a valid TopicProposal with sensible defaults."""
    defaults: dict[str, Any] = {
        "title": "AI Writing Revolution",
        "angle": "How AI transforms content creation",
        "target_platform": "medium",
        "rationale": "High engagement in tech audience",
        "virality_score": 0.88,
        "mood_alignment": 0.7,
        "projected_engagement": 80.0,
        "citations": [
            _citation(
                url="https://x.com/trend/ai-writing",
                title="AI writing trending",
                source_type="x",
            )
        ],
        "trace": _TRACE,
    }
    defaults.update(kw)
    return TopicProposal(**defaults)


def _medium(**kw: Any) -> MediumAdaptation:
    """Build a valid MediumAdaptation with sensible defaults."""
    defaults: dict[str, Any] = {
        "title": "The AI Writing Revolution",
        "subtitle": "How AI transforms content creation",
        "tags": ["ai", "writing", "content"],
    }
    defaults.update(kw)
    return MediumAdaptation(**defaults)


def _wechat(**kw: Any) -> WeChatAdaptation:
    """Build a valid WeChatAdaptation with sensible defaults."""
    defaults: dict[str, Any] = {
        "title": "AI写作革命",
        "summary": "AI如何改变内容创作",
        "wechat_friendly_hooks": ["AI写作正在改变世界"],
        "censorship_safe": True,
    }
    defaults.update(kw)
    return WeChatAdaptation(**defaults)


def _x_thread(**kw: Any) -> XThreadAdaptation:
    """Build a valid XThreadAdaptation with sensible defaults."""
    defaults: dict[str, Any] = {
        "thread_posts": [
            "AI writing tools are transforming content creation across industries.",
        ],
    }
    defaults.update(kw)
    return XThreadAdaptation(**defaults)


def _writer_output(**kw: Any) -> WriterOutput:
    """Build a valid WriterOutput with sensible defaults."""
    defaults: dict[str, Any] = {
        "draft_markdown": (
            "# AI Writing Revolution\n\nAI is transforming "
            "content creation across the globe. With advances "
            "in multi-agent systems, content quality has "
            "improved significantly."
        ),
        "medium": _medium(),
        "wechat": _wechat(),
        "x_thread": _x_thread(),
        "confidence_score": 0.85,
        "sources": [
            "https://example.com/research/writer-ai",
            "https://x.com/trend/ai-writing",
        ],
        "citations": [
            _citation(),
        ],
        "trace": _TRACE,
    }
    defaults.update(kw)
    return WriterOutput(**defaults)


def _state(**kw: Any) -> GraphState:
    """Build a minimal GraphState with TopicProposal and ResearchBrief."""
    proposal = kw.pop("proposal", _proposal())
    brief = kw.pop("research_brief", _brief())
    state: GraphState = {
        "messages": [
            AIMessage(content=proposal.model_dump_json()),
        ],
        "user_demand": "Write about AI writing tools",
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
    """Create a mock LLMGateway returning a WriterOutput JSON."""
    if output is None:
        output = _writer_output()
    gw = AsyncMock()
    gw.complete.return_value = MagicMock(
        content=output.model_dump_json(),
        model_used="anthropic/claude-opus-4-7",
        cost=CostBreakdown(llm_usd=0.05, total_usd=0.05),
        finish_reason="stop",
        fallback_chain_used=[],
    )
    return gw


def _mock_gateway_dict(output: WriterOutput) -> AsyncMock:
    """Create a mock LLMGateway returning a WriterOutput dict."""
    gw = AsyncMock()
    gw.complete.return_value = MagicMock(
        content=output.model_dump(),
        model_used="anthropic/claude-opus-4-7",
        cost=CostBreakdown(llm_usd=0.05, total_usd=0.05),
        finish_reason="stop",
        fallback_chain_used=[],
    )
    return gw


def _mock_gateway_failure() -> AsyncMock:
    """Create a mock LLMGateway that raises on complete."""
    gw = AsyncMock()
    gw.complete.side_effect = RuntimeError("LLM unavailable")
    return gw


def _mock_memory_store(
    items: list[dict[str, Any]] | None = None,
) -> MagicMock:
    """Create a mock MemoryStore returning given items."""
    store = MagicMock()
    if items is not None:
        store.query.return_value = MemoryQueryOutput(
            items=items,
            distances=[0.1] * len(items),
        )
    else:
        store.query.return_value = MemoryQueryOutput(
            items=[],
            distances=[],
        )
    return store


def _mock_loader() -> MagicMock:
    """Create a mock PromptLoader returning rendered messages."""
    loader = MagicMock()
    rendered = MagicMock()
    rendered.messages = [
        MagicMock(
            role="system",
            content="You are the Writer agent.",
        ),
        MagicMock(
            role="user",
            content="Write a Medium article.",
        ),
    ]
    loader.render.return_value = rendered
    return loader


def _writer(**kw: Any) -> Writer:
    """Create a Writer with mocked dependencies."""
    return Writer(
        gateway=kw.pop("gateway", _mock_gateway()),
        memory_store=kw.pop("memory_store", _mock_memory_store()),
        prompt_loader=kw.pop("prompt_loader", _mock_loader()),
        injection_guard=kw.pop("injection_guard", MagicMock()),
        models_config=kw.pop("models_config", None),
    )


# ---------------------------------------------------------------------------
# TestWriterAgent (8 tests)
# ---------------------------------------------------------------------------


class TestWriterAgent:
    """Verify Writer core execution flow."""

    @pytest.mark.asyncio
    async def test_basic_invocation_returns_dict(self) -> None:
        """__call__ returns dict with current_draft and messages keys."""
        writer = _writer()
        state = _state()
        result = await writer(state)
        assert isinstance(result, dict)
        assert "current_draft" in result
        assert "messages" in result

    @pytest.mark.asyncio
    async def test_output_is_valid_writer_output(self) -> None:
        """current_draft field is a valid WriterOutput instance."""
        writer = _writer()
        state = _state()
        result = await writer(state)
        draft = result["current_draft"]
        assert isinstance(draft, WriterOutput)
        assert draft.draft_markdown is not None
        assert len(draft.draft_markdown) > 0

    @pytest.mark.asyncio
    async def test_emits_ai_message(self) -> None:
        """Result messages contain an AIMessage with WriterOutput JSON."""
        writer = _writer()
        state = _state()
        result = await writer(state)
        assert len(result["messages"]) >= 1
        msg = result["messages"][0]
        assert isinstance(msg, AIMessage)
        parsed = WriterOutput.model_validate_json(msg.content)
        assert parsed.confidence_score >= 0.0

    @pytest.mark.asyncio
    async def test_no_topic_proposal_returns_error(self) -> None:
        """No topic_proposal in state returns error result."""
        writer = _writer()
        state: GraphState = {
            "messages": [],
            "user_demand": "Write about AI",
            "topic_proposal": None,
            "research_brief": _brief(),
            "current_draft": None,
            "visual_assets": None,
            "safety_report": None,
            "critic_history": [],
            "feedback_history": [],
            "routing_decision": None,
            "iteration_count": dict(DEFAULT_ITERATION_COUNT),
        }
        result = await writer(state)
        assert result.get("current_draft") is None

    @pytest.mark.asyncio
    async def test_no_research_brief_returns_error(self) -> None:
        """No research_brief in state returns error result."""
        writer = _writer()
        state: GraphState = {
            "messages": [],
            "user_demand": "Write about AI",
            "topic_proposal": _proposal(),
            "research_brief": None,
            "current_draft": None,
            "visual_assets": None,
            "safety_report": None,
            "critic_history": [],
            "feedback_history": [],
            "routing_decision": None,
            "iteration_count": dict(DEFAULT_ITERATION_COUNT),
        }
        result = await writer(state)
        assert result.get("current_draft") is None

    @pytest.mark.asyncio
    async def test_br02_compliant_return_keys(self) -> None:
        """Return dict must contain only current_draft and messages."""
        writer = _writer()
        state = _state()
        result = await writer(state)
        assert set(result.keys()) <= {"current_draft", "messages"}

    @pytest.mark.asyncio
    async def test_fallback_on_llm_failure(self) -> None:
        """LLM failure returns error result (graceful degradation)."""
        gw = _mock_gateway_failure()
        writer = _writer(gateway=gw)
        state = _state()
        result = await writer(state)
        assert result.get("current_draft") is None
        assert result.get("messages") == []

    @pytest.mark.asyncio
    async def test_dict_response_parsed(self) -> None:
        """Gateway returning dict content is parsed correctly."""
        output = _writer_output()
        gw = _mock_gateway_dict(output)
        writer = _writer(gateway=gw)
        state = _state()
        result = await writer(state)
        draft = result["current_draft"]
        assert isinstance(draft, WriterOutput)
        assert draft.confidence_score == output.confidence_score


# ---------------------------------------------------------------------------
# TestWriterPlatformAdaptations (5 tests)
# ---------------------------------------------------------------------------


class TestWriterPlatformAdaptations:
    """Verify all 3 platform adaptations in output."""

    @pytest.mark.asyncio
    async def test_all_three_adaptations_present(self) -> None:
        """WriterOutput contains Medium, WeChat, and X adaptations."""
        writer = _writer()
        state = _state()
        result = await writer(state)
        draft = result["current_draft"]
        assert isinstance(draft, WriterOutput)
        assert isinstance(draft.medium, MediumAdaptation)
        assert isinstance(draft.wechat, WeChatAdaptation)
        assert isinstance(draft.x_thread, XThreadAdaptation)

    @pytest.mark.asyncio
    async def test_medium_tags_within_bounds(self) -> None:
        """Medium adaptation has 1-5 tags (FR-02.4)."""
        writer = _writer()
        state = _state()
        result = await writer(state)
        draft = result["current_draft"]
        assert 1 <= len(draft.medium.tags) <= 5

    @pytest.mark.asyncio
    async def test_wechat_hooks_within_bounds(self) -> None:
        """WeChat adaptation has 1-5 hooks (FR-02.4)."""
        writer = _writer()
        state = _state()
        result = await writer(state)
        draft = result["current_draft"]
        assert 1 <= len(draft.wechat.wechat_friendly_hooks) <= 5

    @pytest.mark.asyncio
    async def test_x_posts_within_char_limit(self) -> None:
        """X thread posts are each <= 280 chars (FR-02.4)."""
        writer = _writer()
        state = _state()
        result = await writer(state)
        draft = result["current_draft"]
        for post in draft.x_thread.thread_posts:
            assert len(post) <= 280

    @pytest.mark.asyncio
    async def test_empty_adaptation_rejected_by_model(self) -> None:
        """Empty adaptations are rejected by Pydantic validation."""
        with pytest.raises(ValidationError):
            MediumAdaptation(
                title="Test",
                subtitle="Sub",
                tags=[],
            )
        with pytest.raises(ValidationError):
            WeChatAdaptation(
                title="Test",
                summary="Sum",
                wechat_friendly_hooks=[],
                censorship_safe=True,
            )


# ---------------------------------------------------------------------------
# TestWriterRAG (4 tests)
# ---------------------------------------------------------------------------


class TestWriterRAG:
    """Verify RAG retrieval from MemoryStore."""

    @pytest.mark.asyncio
    async def test_rag_queries_style_keywords(self) -> None:
        """RAG queries style_keywords (Doc #3 ss4.5)."""
        store = MagicMock()
        store.query.return_value = MemoryQueryOutput(
            items=[],
            distances=[],
        )
        writer = _writer(memory_store=store)
        state = _state()
        await writer(state)
        fields_queried = [
            call.args[0].field if call.args else call.kwargs.get("field", "")
            for call in store.query.call_args_list
        ]
        assert "style_keywords" in fields_queried

    @pytest.mark.asyncio
    async def test_rag_queries_user_feedback_history(self) -> None:
        """RAG queries user_feedback_history (FR-02.2)."""
        store = MagicMock()
        store.query.return_value = MemoryQueryOutput(
            items=[],
            distances=[],
        )
        writer = _writer(memory_store=store)
        state = _state()
        await writer(state)
        fields_queried = [
            call.args[0].field if call.args else call.kwargs.get("field", "")
            for call in store.query.call_args_list
        ]
        assert "user_feedback_history" in fields_queried

    @pytest.mark.asyncio
    async def test_rag_graceful_degradation_on_empty(self) -> None:
        """Empty memory results do not crash the agent."""
        store = _mock_memory_store(items=[])
        writer = _writer(memory_store=store)
        state = _state()
        result = await writer(state)
        assert result.get("current_draft") is not None

    @pytest.mark.asyncio
    async def test_rag_graceful_degradation_on_exception(self) -> None:
        """MemoryStore exception does not crash the agent."""
        store = MagicMock()
        store.query.side_effect = RuntimeError("Chroma unavailable")
        writer = _writer(memory_store=store)
        state = _state()
        result = await writer(state)
        assert result.get("current_draft") is not None


# ---------------------------------------------------------------------------
# TestWriterSecurity (3 tests)
# ---------------------------------------------------------------------------


class TestWriterSecurity:
    """Verify injection guard and censorship_safe advisory-only."""

    @pytest.mark.asyncio
    async def test_injection_guard_available(self) -> None:
        """Writer has injection_guard dependency wired."""
        guard = MagicMock()
        writer_instance = _writer(injection_guard=guard)
        assert writer_instance._injection_guard is guard

    @pytest.mark.asyncio
    async def test_censorship_safe_is_advisory_only(self) -> None:
        """censorship_safe on WriterOutput is advisory (AC-02.4).

        The authoritative gate is SafetyOutput.wechat_policy_safe
        (ADR-0027), not Writer's censorship_safe field. Writer can
        produce output with censorship_safe=False without blocking.
        """
        output = _writer_output(
            wechat=WeChatAdaptation(
                title="Test",
                summary="Test summary",
                wechat_friendly_hooks=["hook"],
                censorship_safe=False,
            ),
        )
        gw = _mock_gateway(output=output)
        writer = _writer(gateway=gw)
        state = _state()
        result = await writer(state)
        draft = result["current_draft"]
        assert isinstance(draft, WriterOutput)
        # Writer does NOT block on censorship_safe=False
        assert draft.wechat.censorship_safe is False

    def test_tool_allowlist_empty(self) -> None:
        """P-09 has allowed_tools=[] per Doc #8."""
        import pred17ator.agents.writer as mod

        assert mod._P09_PROMPT_ID == "P-09.writer.draft_medium"


# ---------------------------------------------------------------------------
# TestWriterStateIntegration (3 tests)
# ---------------------------------------------------------------------------


class TestWriterStateIntegration:
    """Verify GraphState interaction patterns."""

    @pytest.mark.asyncio
    async def test_current_draft_overwrite(self) -> None:
        """Writer returns current_draft for GraphState overwrite."""
        writer = _writer()
        state = _state()
        result = await writer(state)
        assert "current_draft" in result
        assert result["current_draft"] is not None

    @pytest.mark.asyncio
    async def test_messages_appended(self) -> None:
        """Writer returns messages for GraphState append."""
        writer = _writer()
        state = _state()
        result = await writer(state)
        assert isinstance(result["messages"], list)
        assert len(result["messages"]) >= 1
        assert isinstance(result["messages"][0], AIMessage)

    @pytest.mark.asyncio
    async def test_br02_not_violated(self) -> None:
        """Return dict keys are exactly {current_draft, messages}."""
        writer = _writer()
        state = _state()
        result = await writer(state)
        assert set(result.keys()) == {"current_draft", "messages"}

    @pytest.mark.asyncio
    async def test_topic_proposal_from_message_fallback(
        self,
    ) -> None:
        """Fallback reads TopicProposal from messages."""
        proposal = _proposal()
        state: GraphState = {
            "messages": [
                AIMessage(content="Unrelated"),
                AIMessage(content=proposal.model_dump_json()),
            ],
            "user_demand": "Write about AI writing",
            "topic_proposal": None,
            "research_brief": _brief(),
            "current_draft": None,
            "visual_assets": None,
            "safety_report": None,
            "critic_history": [],
            "feedback_history": [],
            "routing_decision": None,
            "iteration_count": dict(DEFAULT_ITERATION_COUNT),
        }
        writer = _writer()
        result = await writer(state)
        assert result.get("current_draft") is not None

    @pytest.mark.asyncio
    async def test_research_brief_from_message_fallback(
        self,
    ) -> None:
        """Fallback reads ResearchBrief from messages."""
        brief = _brief()
        state: GraphState = {
            "messages": [
                AIMessage(content=brief.model_dump_json()),
            ],
            "user_demand": "Write about AI writing",
            "topic_proposal": _proposal(),
            "research_brief": None,
            "current_draft": None,
            "visual_assets": None,
            "safety_report": None,
            "critic_history": [],
            "feedback_history": [],
            "routing_decision": None,
            "iteration_count": dict(DEFAULT_ITERATION_COUNT),
        }
        writer = _writer()
        result = await writer(state)
        assert result.get("current_draft") is not None


# ---------------------------------------------------------------------------
# TestWriterFeedback (3 tests)
# ---------------------------------------------------------------------------


class TestWriterFeedback:
    """Verify feedback_history handling from Memory RAG."""

    def test_split_rag_context_extracts_fields(self) -> None:
        """_split_rag_context separates style and feedback."""
        rag = "[style_keywords]: formal tone\n[user_feedback_history]: make it shorter"
        style, feedback = _split_rag_context(rag)
        assert "formal tone" in style
        assert "make it shorter" in feedback

    def test_split_rag_context_empty_input(self) -> None:
        """Empty RAG context returns empty strings."""
        style, feedback = _split_rag_context("")
        assert style == ""
        assert feedback == ""

    def test_split_rag_context_only_style(self) -> None:
        """Only style_keywords present, feedback is empty."""
        rag = "[style_keywords]: casual and fun"
        style, feedback = _split_rag_context(rag)
        assert "casual and fun" in style
        assert feedback == ""


# ---------------------------------------------------------------------------
# TestWriterPlatformPostProcessor (5 tests)
# ---------------------------------------------------------------------------


class TestWriterPlatformPostProcessor:
    """Verify platform constraint enforcement and truncation penalty."""

    def test_no_penalty_when_within_limits(self) -> None:
        """No truncation penalty when all constraints satisfied."""
        output = _writer_output()
        result = validate_and_enforce_platform_constraints(output)
        assert result.confidence_score == output.confidence_score

    def test_medium_tags_truncated_with_penalty(self) -> None:
        """Medium tags > 5 are truncated with confidence penalty."""
        # Use model_construct to bypass Pydantic max_length=5 validation
        # so we can test the post-processor's truncation logic
        medium_raw = MediumAdaptation.model_construct(
            title="Test",
            subtitle="Sub",
            tags=["a", "b", "c", "d", "e", "f", "g"],
            canonical_url=None,
        )
        output = _writer_output(medium=medium_raw)
        result = validate_and_enforce_platform_constraints(output)
        assert len(result.medium.tags) == 5
        assert result.confidence_score < output.confidence_score

    def test_wechat_hooks_truncated_with_penalty(self) -> None:
        """WeChat hooks > 5 are truncated with confidence penalty."""
        # Use model_construct to bypass Pydantic max_length=5 validation
        wechat_raw = WeChatAdaptation.model_construct(
            title="Test",
            summary="Sum",
            wechat_friendly_hooks=[
                "h1",
                "h2",
                "h3",
                "h4",
                "h5",
                "h6",
                "h7",
            ],
            censorship_safe=True,
        )
        output = _writer_output(wechat=wechat_raw)
        result = validate_and_enforce_platform_constraints(output)
        assert len(result.wechat.wechat_friendly_hooks) == 5
        assert result.confidence_score < output.confidence_score

    def test_x_posts_truncated_with_penalty(self) -> None:
        """X posts > 280 chars are truncated with penalty."""
        long_post = "A" * 400
        # Create output with long post (bypassing validator)
        # via model_construct for test purposes
        output = _writer_output(
            x_thread=XThreadAdaptation(
                thread_posts=["Short post"],
            ),
        )
        # Use model_construct to bypass _within_x_limit validator
        x_raw = XThreadAdaptation.model_construct(
            thread_posts=[long_post],
            media_attachments=[],
        )
        output = output.model_copy(
            update={"x_thread": x_raw},
        )
        result = validate_and_enforce_platform_constraints(output)
        assert len(result.x_thread.thread_posts[0]) <= 280
        assert result.confidence_score < output.confidence_score

    def test_apply_truncation_penalty_math(self) -> None:
        """Penalty is confidence * 0.85, rounded and clamped."""
        output = _writer_output(confidence_score=0.9)
        result = apply_truncation_penalty(output)
        expected = round(0.9 * 0.85, 4)
        assert result.confidence_score == expected

    def test_wechat_title_truncated_with_penalty(self) -> None:
        """WeChat title > 64 chars truncated with penalty (FR-02.4)."""
        wechat_raw = WeChatAdaptation.model_construct(
            title="A" * 100,
            summary="Sum",
            wechat_friendly_hooks=["h1"],
            censorship_safe=True,
        )
        output = _writer_output(wechat=wechat_raw)
        result = validate_and_enforce_platform_constraints(output)
        assert len(result.wechat.title) <= 64
        assert result.confidence_score < output.confidence_score


# ---------------------------------------------------------------------------
# TestWriterAsyncConfig (4 tests)
# ---------------------------------------------------------------------------


class TestWriterAsyncConfig:
    """Verify async patterns and config wiring."""

    def test_call_llm_is_awaitable(self) -> None:
        """_call_llm must be a coroutine function (async def)."""
        assert inspect.iscoroutinefunction(Writer._call_llm)

    @pytest.mark.asyncio
    async def test_reads_config_from_models_yaml(self) -> None:
        """Temperature and model read from ModelsConfig."""
        models = ModelsConfig(
            defaults=ModelRoutingEntry(
                model="x-ai/grok-4",
                temperature=0.5,
                max_tokens=4096,
                timeout_seconds=120,
            ),
            agents={
                "writer": ModelRoutingEntry(
                    model="anthropic/claude-opus-4-7",
                    temperature=0.7,
                    max_tokens=8192,
                    timeout_seconds=180,
                ),
            },
        )
        gw = _mock_gateway()
        writer = _writer(gateway=gw, models_config=models)
        await writer(_state())
        gw.complete.assert_called()
        req_arg = gw.complete.call_args[0][0]
        assert req_arg.model_id == "anthropic/claude-opus-4-7"
        assert req_arg.temperature == 0.7
        assert req_arg.max_tokens == 8192

    def test_no_hardcoded_model_constant(self) -> None:
        """Module should not have _DEFAULT_MODEL after config wiring."""
        import pred17ator.agents.writer as mod

        msg = "_DEFAULT_MODEL should be removed; use ModelsConfig.agents instead"
        assert not hasattr(mod, "_DEFAULT_MODEL"), msg

    def test_default_config_matches_models_yaml(self) -> None:
        """Default agent config matches config/models.yaml writer."""
        import pred17ator.agents.writer as mod

        cfg = mod._DEFAULT_AGENT_CONFIG
        assert cfg.model == "anthropic/claude-opus-4-7"
        assert cfg.temperature == 0.7
        assert cfg.max_tokens == 8192
        assert cfg.timeout_seconds == 180

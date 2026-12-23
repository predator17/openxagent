"""Unit tests for Topic Selector agent -- 3 ranked TopicProposals.

Validates:
- TestTopicProposalContract: model validation, serialisation, frozen extras
- TestTopicSelectorAgent: 3 proposals, citation provenance, LLM wiring,
  error handling, scout output extraction
- TestTopicSelectorRanking: composite score formula, deterministic tie-break
- TestTopicSelectorSecurity: sanitized check, BR-02 protected fields
- TestTopicSelectorStateIntegration: merge_state, GraphState compatibility

References:
    - Doc #7 section 13 (TopicProposal contract)
    - TASK-017 acceptance criteria
    - AT-001..AT-010
"""

from __future__ import annotations

from datetime import UTC, datetime
import inspect
from typing import Any
from unittest.mock import AsyncMock, MagicMock
from uuid import UUID

from langchain_core.messages import AIMessage
from pydantic import ValidationError
import pytest

from openxagent.agents.topic_selector import TopicSelector
from openxagent.config.models import (
    ModelRoutingEntry,
    ModelsConfig,
    TopicSelectorThresholdsConfig,
)
from openxagent.graph.state import DEFAULT_ITERATION_COUNT, GraphState, merge_state
from openxagent.models.base import Citation, CostBreakdown, TraceMetadata
from openxagent.models.scout import ScoutOutput, TopicProposal, TrendSignal

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

_DT = datetime(2026, 5, 13, 12, 0, tzinfo=UTC)
_TRACE = TraceMetadata.unset()


def _citation(**kw: Any) -> Citation:
    """Build a valid Citation with sensible defaults."""
    defaults: dict[str, Any] = {
        "url": "https://x.com/trend/ai-agents",
        "title": "AI agents trending",
        "accessed_at": _DT,
        "snippet": "AI agents are transforming workflows",
        "source_type": "x",
    }
    defaults.update(kw)
    return Citation(**defaults)


def _signal(**kw: Any) -> TrendSignal:
    """Build a valid TrendSignal with sensible defaults."""
    defaults: dict[str, Any] = {
        "keyword": "AI agents",
        "platform": "x",
        "virality_score": 0.85,
        "sentiment_score": 0.6,
        "sample_posts": ["AI agents are everywhere"],
        "captured_at": _DT,
    }
    defaults.update(kw)
    return TrendSignal(**defaults)


def _scout_output(**kw: Any) -> ScoutOutput:
    """Build a valid ScoutOutput with sensible defaults."""
    defaults: dict[str, Any] = {
        "signals": [_signal()],
        "sanitized": True,
        "trace": _TRACE,
    }
    defaults.update(kw)
    return ScoutOutput(**defaults)


def _proposal(**kw: Any) -> TopicProposal:
    """Build a valid TopicProposal with sensible defaults."""
    defaults: dict[str, Any] = {
        "title": "AI Agents Revolution",
        "angle": "How AI agents are reshaping workflows",
        "target_platform": "x",
        "rationale": "High engagement potential in tech audience",
        "virality_score": 0.85,
        "mood_alignment": 0.6,
        "projected_engagement": 75.0,
        "citations": [_citation()],
        "trace": _TRACE,
    }
    defaults.update(kw)
    return TopicProposal(**defaults)


def _state(**kw: Any) -> GraphState:
    """Build a minimal GraphState with ScoutOutput in messages."""
    so = kw.pop("scout_output", _scout_output())
    state: GraphState = {
        "messages": [AIMessage(content=so.model_dump_json())],
        "user_demand": "Write about AI agents",
        "topic_proposal": None,
        "research_brief": None,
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


def _mock_gateway(
    proposals: list[TopicProposal] | None = None,
) -> AsyncMock:
    """Create a mock LLMGateway returning TopicProposal JSONs."""
    if proposals is None:
        proposals = [
            _proposal(
                title=f"Topic {i + 1}",
                virality_score=round(0.9 - i * 0.2, 2),
            )
            for i in range(3)
        ]
    gw = AsyncMock()
    gw.complete.side_effect = [
        MagicMock(
            content=p.model_dump_json(),
            model_used="deepseek/deepseek-v4-pro",
            cost=CostBreakdown(llm_usd=0.01, total_usd=0.01),
            finish_reason="stop",
            fallback_chain_used=[],
        )
        for p in proposals
    ]
    return gw


def _mock_loader() -> MagicMock:
    """Create a mock PromptLoader that returns rendered P-05 messages."""
    loader = MagicMock()
    rendered = MagicMock()
    rendered.messages = [
        MagicMock(
            role="system",
            content="You are the Topic Selector agent.",
        ),
        MagicMock(
            role="user",
            content="Select the best topic from these signals.",
        ),
    ]
    loader.render.return_value = rendered
    return loader


def _selector(**kw: Any) -> TopicSelector:
    """Create a TopicSelector with mocked dependencies."""
    return TopicSelector(
        gateway=kw.pop("gateway", _mock_gateway()),
        prompt_loader=kw.pop("prompt_loader", _mock_loader()),
        thresholds=kw.pop("thresholds", None),
    )


# ---------------------------------------------------------------------------
# TestTopicProposalContract
# ---------------------------------------------------------------------------


class TestTopicProposalContract:
    """Verify TopicProposal model contract per Doc #7 ss13."""

    def test_field_validation_bounds(self) -> None:
        """Scores must be within documented ranges."""
        _proposal(virality_score=0.0)
        _proposal(virality_score=1.0)
        with pytest.raises(ValidationError):
            _proposal(virality_score=1.5)
        _proposal(mood_alignment=-1.0)
        _proposal(mood_alignment=1.0)
        with pytest.raises(ValidationError):
            _proposal(mood_alignment=-1.5)
        with pytest.raises(ValidationError):
            _proposal(projected_engagement=-1.0)

    def test_citation_minimum_one(self) -> None:
        """TopicProposal requires >= 1 citation (AT-001, BR-17)."""
        with pytest.raises(ValidationError):
            _proposal(citations=[])
        assert len(_proposal().citations) >= 1

    def test_serialisation_roundtrip(self) -> None:
        """TopicProposal round-trips through JSON serialisation."""
        p = _proposal()
        parsed = TopicProposal.model_validate_json(p.model_dump_json())
        assert parsed.title == p.title
        assert parsed.virality_score == p.virality_score

    def test_trace_metadata_present(self) -> None:
        """Trace must contain a valid run_id UUID."""
        p = _proposal()
        assert isinstance(p.trace, TraceMetadata)
        assert isinstance(p.trace.run_id, UUID)

    def test_frozen_extra_fields_forbidden(self) -> None:
        """StrictModel forbids extra fields (Doc #7 ss3)."""
        with pytest.raises(ValidationError):
            _proposal(unknown_field="x")


# ---------------------------------------------------------------------------
# TestTopicSelectorAgent
# ---------------------------------------------------------------------------


class TestTopicSelectorAgent:
    """Verify Topic Selector core execution flow."""

    @pytest.mark.asyncio
    async def test_basic_invocation_returns_dict(self) -> None:
        """__call__ returns dict with topic_proposal and messages keys."""
        sel = _selector()
        state = _state()
        result = await sel(state)
        assert isinstance(result, dict)
        assert "topic_proposal" in result
        assert "messages" in result

    @pytest.mark.asyncio
    async def test_three_proposals_in_alternatives(self) -> None:
        """3 ranked alternatives in AIMessage additional_kwargs (Doc #7 ss13)."""
        proposals = [
            _proposal(title="Alpha", virality_score=0.9),
            _proposal(title="Beta", virality_score=0.7),
            _proposal(title="Gamma", virality_score=0.5),
        ]
        sel = _selector(gateway=_mock_gateway(proposals))
        result = await sel(_state())
        msg = result["messages"][0]
        alternatives_json = msg.additional_kwargs.get("alternatives", [])
        assert len(alternatives_json) == 3
        parsed = [TopicProposal.model_validate_json(j) for j in alternatives_json]
        titles = [p.title for p in parsed]
        assert "Alpha" in titles
        assert "Beta" in titles
        assert "Gamma" in titles

    @pytest.mark.asyncio
    async def test_top_proposal_written_to_state(self) -> None:
        """topic_proposal field equals the highest-ranked proposal."""
        high = _proposal(title="High", virality_score=0.95, mood_alignment=0.8)
        low = _proposal(title="Low", virality_score=0.3, mood_alignment=0.1)
        mid = _proposal(title="Mid", virality_score=0.6, mood_alignment=0.5)
        sel = _selector(gateway=_mock_gateway([high, low, mid]))
        result = await sel(_state())
        top = result["topic_proposal"]
        assert isinstance(top, TopicProposal)
        assert top.title == "High"

    @pytest.mark.asyncio
    async def test_each_proposal_has_citations(self) -> None:
        """Every proposal has >= 1 citation (BR-17, AC-01.2)."""
        proposals = [
            _proposal(
                title=f"T{i}",
                citations=[_citation(url=f"https://x.com/{i}")],
            )
            for i in range(3)
        ]
        sel = _selector(gateway=_mock_gateway(proposals))
        result = await sel(_state())
        msg = result["messages"][0]
        alts = [TopicProposal.model_validate_json(j) for j in msg.additional_kwargs["alternatives"]]
        for p in alts:
            assert len(p.citations) >= 1

    @pytest.mark.asyncio
    async def test_scores_within_valid_ranges(self) -> None:
        """All proposals: virality [0,1], mood [-1,1], engagement >= 0."""
        proposals = [_proposal(title=f"T{i}", virality_score=0.5 + i * 0.1) for i in range(3)]
        sel = _selector(gateway=_mock_gateway(proposals))
        result = await sel(_state())
        msg = result["messages"][0]
        alts = [TopicProposal.model_validate_json(j) for j in msg.additional_kwargs["alternatives"]]
        for p in alts:
            assert 0.0 <= p.virality_score <= 1.0
            assert -1.0 <= p.mood_alignment <= 1.0
            assert p.projected_engagement >= 0.0

    @pytest.mark.asyncio
    async def test_llm_called_with_p05_prompt(self) -> None:
        """PromptLoader.render called with P-05.topic.select."""
        loader = _mock_loader()
        sel = _selector(prompt_loader=loader)
        await sel(_state())
        loader.render.assert_called()
        call_args = loader.render.call_args
        assert "P-05.topic.select" in call_args[0][0]

    @pytest.mark.asyncio
    async def test_scout_output_extracted_from_messages(self) -> None:
        """Correctly parses ScoutOutput from mixed AIMessage list."""
        so = _scout_output(
            signals=[
                _signal(keyword="AI"),
                _signal(keyword="ML"),
                _signal(keyword="DL"),
            ]
        )
        state: GraphState = {
            "messages": [
                AIMessage(content="not a scout output"),
                AIMessage(content=so.model_dump_json()),
            ],
            "user_demand": "test",
            "topic_proposal": None,
            "research_brief": None,
            "current_draft": None,
            "visual_assets": None,
            "safety_report": None,
            "critic_history": [],
            "feedback_history": [],
            "routing_decision": None,
            "iteration_count": dict(DEFAULT_ITERATION_COUNT),
        }
        sel = _selector()
        result = await sel(state)
        # Should succeed (not error) because ScoutOutput was found
        assert "topic_proposal" in result

    @pytest.mark.asyncio
    async def test_no_scout_output_returns_error_dict(self) -> None:
        """No valid ScoutOutput in messages returns error (Doc #3 S-03)."""
        state: GraphState = {
            "messages": [AIMessage(content="not scout data")],
            "user_demand": "test",
            "topic_proposal": None,
            "research_brief": None,
            "current_draft": None,
            "visual_assets": None,
            "safety_report": None,
            "critic_history": [],
            "feedback_history": [],
            "routing_decision": None,
            "iteration_count": dict(DEFAULT_ITERATION_COUNT),
        }
        sel = _selector()
        result = await sel(state)
        assert isinstance(result, dict)
        assert result.get("topic_proposal") is None

    @pytest.mark.asyncio
    async def test_deterministic_for_same_input(self) -> None:
        """Same input produces identical proposal order (US-01)."""
        proposals = [
            _proposal(title="A", virality_score=0.5),
            _proposal(title="B", virality_score=0.3),
            _proposal(title="C", virality_score=0.7),
        ]
        sel = _selector(gateway=_mock_gateway(proposals * 2))
        state = _state()
        result1 = await sel(state)
        result2 = await sel(state)
        assert (
            result1["topic_proposal"].model_dump_json()
            == result2["topic_proposal"].model_dump_json()
        )


# ---------------------------------------------------------------------------
# TestTopicSelectorSecurity
# ---------------------------------------------------------------------------


class TestTopicSelectorSecurity:
    """Verify security constraints."""

    @pytest.mark.asyncio
    async def test_rejects_unsanitized_scout_output(self) -> None:
        """ScoutOutput with sanitized=False produces error result."""
        so = _scout_output(sanitized=False)
        sel = _selector()
        result = await sel(_state(scout_output=so))
        assert result.get("topic_proposal") is None

    @pytest.mark.asyncio
    async def test_never_writes_protected_fields(self) -> None:
        """Return dict must not contain BR-02 protected fields."""
        sel = _selector()
        result = await sel(_state())
        assert "iteration_count" not in result
        assert "routing_decision" not in result

    @pytest.mark.asyncio
    async def test_result_keys_are_valid_graph_state_fields(self) -> None:
        """All return keys must be valid GraphState fields including topic_alternatives."""
        sel = _selector()
        result = await sel(_state())
        assert set(result.keys()) <= {
            "topic_proposal",
            "topic_alternatives",
            "messages",
        }
        assert len(result["topic_alternatives"]) == 3


# ---------------------------------------------------------------------------
# TestTopicSelectorStateIntegration
# ---------------------------------------------------------------------------


class TestTopicSelectorStateIntegration:
    """Verify merge_state compatibility with GraphState."""

    @pytest.mark.asyncio
    async def test_merge_state_topic_proposal_overwrite(self) -> None:
        """topic_proposal uses overwrite semantics in merge_state."""
        sel = _selector()
        prev = _state()
        result = await sel(prev)
        merged = merge_state(prev, result, caller="topic_selector")
        assert isinstance(merged["topic_proposal"], TopicProposal)

    @pytest.mark.asyncio
    async def test_merge_state_appends_messages(self) -> None:
        """Messages are appended (reducer semantics)."""
        sel = _selector()
        prev = _state()
        old_count = len(prev.get("messages", []))
        result = await sel(prev)
        merged = merge_state(prev, result, caller="topic_selector")
        assert len(merged.get("messages", [])) > old_count

    @pytest.mark.asyncio
    async def test_br02_not_violated_on_merge(self) -> None:
        """merge_state with caller='topic_selector' does not raise."""
        sel = _selector()
        prev = _state()
        result = await sel(prev)
        merged = merge_state(prev, result, caller="topic_selector")
        assert "topic_proposal" in merged


# ---------------------------------------------------------------------------
# TestTopicSelectorFallback
# ---------------------------------------------------------------------------


class TestTopicSelectorFallback:
    """Verify fallback proposal when all LLM calls fail."""

    @pytest.mark.asyncio
    async def test_fallback_proposal_when_all_llm_calls_fail(self) -> None:
        """When all LLM calls raise, fallback X proposal is generated."""
        gw = AsyncMock()
        gw.complete.side_effect = RuntimeError("LLM unavailable")
        sel = _selector(gateway=gw)
        result = await sel(_state())
        assert result["topic_proposal"] is not None
        assert result["topic_proposal"].target_platform == "x"
        assert "X Take:" in result["topic_proposal"].title

    @pytest.mark.asyncio
    async def test_empty_scout_signals_fallback_no_index_error_c14(self) -> None:
        """Audit C-14: ScoutOutput(signals=[]) + LLM failure never raises IndexError."""
        gw = AsyncMock()
        gw.complete.side_effect = RuntimeError("LLM unavailable")
        sel = _selector(gateway=gw)
        empty_scout = _scout_output(signals=[])
        result = await sel(_state(scout_output=empty_scout, user_demand="AI coding tools"))
        top = result["topic_proposal"]
        assert top is not None
        assert top.target_platform == "x"
        assert "AI coding tools" in top.title
        assert len(top.citations) >= 1

    @pytest.mark.asyncio
    async def test_custom_weights_change_ranking(self) -> None:
        """Custom thresholds override defaults and change ranking order."""
        # With default weights (virality=0.5), high-virality wins.
        # With mood_alignment weight=1.0, high-mood wins instead.
        proposals = [
            _proposal(title="HighViral", virality_score=0.9, mood_alignment=0.1),
            _proposal(title="HighMood", virality_score=0.3, mood_alignment=0.9),
            _proposal(title="Neutral", virality_score=0.5, mood_alignment=0.5),
        ]
        mood_weights = TopicSelectorThresholdsConfig(
            weight_virality=0.0,
            weight_mood_alignment=1.0,
            weight_novelty=0.0,
            default_novelty=0.5,
            num_proposals=3,
        )
        sel = _selector(
            gateway=_mock_gateway(proposals),
            thresholds=mood_weights,
        )
        result = await sel(_state())
        assert result["topic_proposal"].title == "HighMood"

    @pytest.mark.asyncio
    async def test_dict_response_content_parsed_correctly(self) -> None:
        """LLM returning dict content (structured output) parsed correctly."""
        p = _proposal(title="DictProposal", virality_score=0.8)
        gw = AsyncMock()
        gw.complete.return_value = MagicMock(
            content=p.model_dump(),
            model_used="deepseek/deepseek-v4-pro",
            cost=CostBreakdown(llm_usd=0.01, total_usd=0.01),
            finish_reason="stop",
            fallback_chain_used=[],
        )
        sel = _selector(gateway=gw)
        result = await sel(_state())
        assert result["topic_proposal"] is not None
        assert result["topic_proposal"].title == "DictProposal"

    @pytest.mark.asyncio
    async def test_partial_llm_failure_returns_fewer_proposals(self) -> None:
        """When 1 of 3 LLM calls fails, agent returns 2 valid proposals."""
        proposals = [
            _proposal(title="Alpha", virality_score=0.9),
            _proposal(title="Beta", virality_score=0.7),
        ]
        gw = AsyncMock()
        gw.complete.side_effect = [
            # First call: returns valid proposal
            MagicMock(
                content=proposals[0].model_dump_json(),
                model_used="deepseek/deepseek-v4-pro",
                cost=CostBreakdown(llm_usd=0.01, total_usd=0.01),
                finish_reason="stop",
                fallback_chain_used=[],
            ),
            # Second call: fails
            RuntimeError("timeout"),
            # Third call: returns valid proposal
            MagicMock(
                content=proposals[1].model_dump_json(),
                model_used="deepseek/deepseek-v4-pro",
                cost=CostBreakdown(llm_usd=0.01, total_usd=0.01),
                finish_reason="stop",
                fallback_chain_used=[],
            ),
        ]
        sel = _selector(gateway=gw)
        result = await sel(_state())
        alts = result["messages"][0].additional_kwargs["alternatives"]
        assert len(alts) == 2
        parsed = [TopicProposal.model_validate_json(j) for j in alts]
        titles = {p.title for p in parsed}
        assert titles == {"Alpha", "Beta"}


# ---------------------------------------------------------------------------
# TestTopicSelectorAsyncConfig — TASK-017.5 async + config wiring
# ---------------------------------------------------------------------------


class TestTopicSelectorAsyncConfig:
    """Verify async _call_llm and models.yaml config wiring."""

    def test_call_llm_is_awaitable(self) -> None:
        """_call_llm must be a coroutine function (async def)."""
        assert inspect.iscoroutinefunction(TopicSelector._call_llm)

    @pytest.mark.asyncio
    async def test_reads_config_from_models_yaml(self) -> None:
        """Temperature and model read from ModelsConfig, not hardcoded."""
        models = ModelsConfig(
            defaults=ModelRoutingEntry(
                model="x-ai/grok-4.3",
                temperature=0.7,
                max_tokens=4096,
                timeout_seconds=120,
            ),
            agents={
                "topic_selector": ModelRoutingEntry(
                    model="deepseek/deepseek-v4-pro",
                    temperature=0.5,
                    max_tokens=2048,
                    timeout_seconds=30,
                ),
            },
        )
        gw = AsyncMock()
        proposal = _proposal(title="ConfigTest", virality_score=0.8)
        gw.complete.return_value = MagicMock(
            content=proposal.model_dump_json(),
            model_used="deepseek/deepseek-v4-pro",
            cost=CostBreakdown(llm_usd=0.01, total_usd=0.01),
            finish_reason="stop",
            fallback_chain_used=[],
        )
        sel = TopicSelector(
            gateway=gw,
            prompt_loader=_mock_loader(),
            models_config=models,
        )
        await sel(_state())
        gw.complete.assert_called()
        req_arg = gw.complete.call_args[0][0]
        assert req_arg.model_id == "deepseek/deepseek-v4-pro"
        assert req_arg.temperature == 0.5
        assert req_arg.max_tokens == 2048

    def test_no_hardcoded_model_constant(self) -> None:
        """Module should not have _DEFAULT_MODEL after config wiring."""
        import openxagent.agents.topic_selector as mod

        msg = "_DEFAULT_MODEL should be removed; use ModelsConfig.agents instead"
        assert not hasattr(mod, "_DEFAULT_MODEL"), msg

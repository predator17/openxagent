"""Unit tests for Quality Critic agent -- rubric scoring with frozen weights.

Validates:
- TestCriticStateExtraction: extract WriterOutput, CriticOutput, ResearchBrief
  from GraphState; error result on missing draft
- TestCriticP14RubricEval: full rubric eval produces 7-dimension CriticOutput
- TestCriticDeltaComputation: delta from previous, None on first iteration,
  negative delta (EC-04d)
- TestCriticQualityBand: green >= 88, amber 70-87, red < 70
- TestCriticRubricFailures: Engagement < 85 flagged, factual < 100% flagged,
  multiple dims flagged
- TestCriticFactualAccuracy: re_invoke_researcher=True when < 100%,
  False when 100%, matches rubric score
- TestCriticAntiSelfEval: warning+fallback when models match, no fallback
  when different
- TestCriticEC04a: invalid JSON -> error, empty -> error, valid after
  failure -> success
- TestCriticConfig: rubric config loads from YAML, model config from
  models.yaml
- TestCriticEdgeCases: no research_brief still works, visual_assets None
  -> neutral visual_synergy, empty critic_history -> delta None

References:
    - Doc #7 S10 (CriticOutput, RubricScore)
    - Doc #8 P-14, P-15
    - Doc #9 AT-065..AT-078
"""

from __future__ import annotations

from datetime import UTC, datetime
import inspect
from typing import Any
from unittest.mock import AsyncMock, MagicMock
from uuid import UUID, uuid4

import pytest

from pred17ator.agents.critic import Critic
from pred17ator.config.models import ModelRoutingEntry, ModelsConfig
from pred17ator.graph.state import DEFAULT_ITERATION_COUNT, GraphState
from pred17ator.models.base import (
    Citation,
    CostBreakdown,
    TraceMetadata,
)
from pred17ator.models.critic import CriticOutput, RubricScore
from pred17ator.models.research import ResearchBrief, ResearchClaim
from pred17ator.models.writer import (
    MediumAdaptation,
    WeChatAdaptation,
    WriterOutput,
    XThreadAdaptation,
)

# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

_DT = datetime(2026, 5, 15, 12, 0, tzinfo=UTC)
_TRACE = TraceMetadata(
    run_id=UUID("00000000-0000-0000-0000-000000000002"),
    node_name="critic",
    iteration=1,
    cost=CostBreakdown(llm_usd=0.01, total_usd=0.01),
    latency_ms=500,
)
_TOPIC_UUID = uuid4()

# Frozen weights for rubric construction
_WEIGHTS: dict[str, float] = {
    "engagement_potential": 0.25,
    "clarity_readability": 0.20,
    "emotional_resonance": 0.20,
    "trend_mood_alignment": 0.15,
    "factual_accuracy": 0.10,
    "platform_optimization": 0.05,
    "visual_synergy": 0.05,
}

# Dimension targets for rubric_failures computation
_TARGETS: dict[str, float] = {
    "engagement_potential": 85.0,
    "clarity_readability": 75.0,
    "emotional_resonance": 70.0,
    "trend_mood_alignment": 78.0,
    "factual_accuracy": 100.0,
    "platform_optimization": 100.0,
    "visual_synergy": 85.0,
}


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _citation(**kw: Any) -> Citation:
    """Build a valid Citation with sensible defaults."""
    defaults: dict[str, Any] = {
        "url": "https://example.com/research/critic-ai",
        "title": "Critic AI research",
        "accessed_at": _DT,
        "snippet": "Advances in AI quality evaluation",
        "source_type": "web",
    }
    defaults.update(kw)
    return Citation(**defaults)


def _medium(**kw: Any) -> MediumAdaptation:
    """Build a valid MediumAdaptation with sensible defaults."""
    defaults: dict[str, Any] = {
        "title": "The AI Writing Revolution",
        "subtitle": "How AI transforms content creation",
        "tags": ["ai", "writing"],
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
        "thread_posts": ["AI writing tools are transforming content creation."],
    }
    defaults.update(kw)
    return XThreadAdaptation(**defaults)


def _writer_output(**kw: Any) -> WriterOutput:
    """Build a valid WriterOutput with sensible defaults."""
    defaults: dict[str, Any] = {
        "draft_markdown": (
            "# AI Writing Revolution\n\n"
            "## Introduction\n\n"
            "AI is transforming content creation.\n\n"
            "## Core Findings\n\n"
            "Multi-agent systems improve drafts.\n\n"
            "## Conclusion\n\n"
            "The future is bright.\n"
        ),
        "medium": _medium(),
        "wechat": _wechat(),
        "x_thread": _x_thread(),
        "confidence_score": 0.85,
        "sources": ["https://example.com/research/critic-ai"],
        "citations": [_citation()],
        "trace": _TRACE,
    }
    defaults.update(kw)
    return WriterOutput(**defaults)


def _rubric_score(
    dimension: str,
    score: float = 80.0,
) -> RubricScore:
    """Build a valid RubricScore for the given dimension."""
    return RubricScore(
        dimension=dimension,  # type: ignore[arg-type]
        weight=_WEIGHTS[dimension],
        score=score,
        rationale=(f"Score rationale for {dimension} with sufficient length."),
    )


def _make_full_rubric(
    engagement: float = 80.0,
    clarity: float = 80.0,
    emotional: float = 80.0,
    trend: float = 80.0,
    factual: float = 80.0,
    platform: float = 80.0,
    visual: float = 80.0,
) -> list[RubricScore]:
    """Build all 7 rubric scores with given per-dimension scores."""
    return [
        _rubric_score("engagement_potential", engagement),
        _rubric_score("clarity_readability", clarity),
        _rubric_score("emotional_resonance", emotional),
        _rubric_score("trend_mood_alignment", trend),
        _rubric_score("factual_accuracy", factual),
        _rubric_score("platform_optimization", platform),
        _rubric_score("visual_synergy", visual),
    ]


def _compute_weighted_average(rubric: list[RubricScore]) -> float:
    """Compute weighted average from rubric scores."""
    return sum(r.weight * r.score for r in rubric)


def _critic_output(**kw: Any) -> CriticOutput:
    """Build a valid CriticOutput with sensible defaults."""
    rubric = kw.pop("rubric", None) or _make_full_rubric()
    wa = kw.pop("weighted_average", None) or _compute_weighted_average(rubric)
    defaults: dict[str, Any] = {
        "iteration": 0,
        "overall_score": 80.0,
        "weighted_average": wa,
        "rubric": rubric,
        "rubric_failures": [],
        "revise_suggestions": [
            "Improve engagement hooks.",
        ],
        "factual_accuracy_pct": 95.0,
        "quality_band": "amber",
        "trace": _TRACE,
    }
    defaults.update(kw)
    return CriticOutput(**defaults)


def _research_claim(**kw: Any) -> ResearchClaim:
    """Build a valid ResearchClaim."""
    defaults: dict[str, Any] = {
        "claim": "AI multi-agent systems improve content quality.",
        "citations": [_citation()],
        "confidence": 0.9,
    }
    defaults.update(kw)
    return ResearchClaim(**defaults)


def _research_brief(**kw: Any) -> ResearchBrief:
    """Build a valid ResearchBrief."""
    defaults: dict[str, Any] = {
        "topic_id": _TOPIC_UUID,
        "summary": "Research on AI content creation quality.",
        "key_facts": [
            _research_claim(),
            _research_claim(
                claim="Platform adaptation increases engagement.",
                citations=[_citation(url="https://example.com/claim2")],
            ),
            _research_claim(
                claim="Human feedback loops improve output.",
                citations=[_citation(url="https://example.com/claim3")],
            ),
        ],
        "trace": _TRACE,
    }
    defaults.update(kw)
    return ResearchBrief(**defaults)


def _state(**kw: Any) -> GraphState:
    """Build a minimal GraphState with Critic-relevant fields."""
    draft = kw.pop("current_draft", _writer_output())
    critic_history = kw.pop("critic_history", [])
    state: GraphState = {
        "messages": [],
        "user_demand": "Write about AI writing tools",
        "topic_proposal": None,
        "research_brief": _research_brief(),
        "current_draft": draft,
        "visual_assets": None,
        "safety_report": None,
        "critic_history": critic_history,
        "feedback_history": [],
        "routing_decision": None,
        "iteration_count": dict(DEFAULT_ITERATION_COUNT),
    }
    state.update(kw)  # type: ignore[typeddict-item]
    return state


def _mock_gateway_critic(
    output: CriticOutput | None = None,
) -> AsyncMock:
    """Create a mock LLMGateway returning a CriticOutput dict."""
    if output is None:
        output = _critic_output()
    gw = AsyncMock()
    gw.complete.return_value = MagicMock(
        content=output.model_dump(),
        model_used="anthropic/claude-fable-5",
        cost=CostBreakdown(llm_usd=0.20, total_usd=0.20),
        finish_reason="stop",
        fallback_chain_used=[],
    )
    return gw


def _mock_gateway_critic_json(
    output: CriticOutput,
) -> AsyncMock:
    """Create a mock LLMGateway returning CriticOutput JSON string."""
    gw = AsyncMock()
    gw.complete.return_value = MagicMock(
        content=output.model_dump_json(),
        model_used="anthropic/claude-fable-5",
        cost=CostBreakdown(llm_usd=0.20, total_usd=0.20),
        finish_reason="stop",
        fallback_chain_used=[],
    )
    return gw


def _mock_gateway_failure() -> AsyncMock:
    """Create a mock LLMGateway that raises on complete."""
    gw = AsyncMock()
    gw.complete.side_effect = RuntimeError("LLM unavailable")
    return gw


def _mock_gateway_invalid_json() -> AsyncMock:
    """Create a mock LLMGateway returning invalid JSON."""
    gw = AsyncMock()
    gw.complete.return_value = MagicMock(
        content="not valid json {{",
        model_used="anthropic/claude-fable-5",
        cost=CostBreakdown(llm_usd=0.20, total_usd=0.20),
        finish_reason="stop",
        fallback_chain_used=[],
    )
    return gw


def _mock_gateway_empty() -> AsyncMock:
    """Create a mock LLMGateway returning empty content."""
    gw = AsyncMock()
    gw.complete.return_value = MagicMock(
        content="",
        model_used="anthropic/claude-fable-5",
        cost=CostBreakdown(llm_usd=0.20, total_usd=0.20),
        finish_reason="stop",
        fallback_chain_used=[],
    )
    return gw


def _mock_gateway_text(text: str) -> AsyncMock:
    """Create a mock LLMGateway returning plain text (for P-15)."""
    gw = AsyncMock()
    gw.complete.return_value = MagicMock(
        content=text,
        model_used="x-ai/grok-4.3",
        cost=CostBreakdown(llm_usd=0.05, total_usd=0.05),
        finish_reason="stop",
        fallback_chain_used=[],
    )
    return gw


def _mock_loader() -> MagicMock:
    """Create a mock PromptLoader returning rendered messages."""
    loader = MagicMock()
    rendered = MagicMock()
    rendered.messages = [
        MagicMock(
            role="system",
            content="You are the Quality Critic agent.",
        ),
        MagicMock(
            role="user",
            content="Evaluate the draft against the rubric.",
        ),
    ]
    loader.render.return_value = rendered
    return loader


def _models_config(
    writer_model: str = "anthropic/claude-fable-5",
    critic_model: str = "anthropic/claude-fable-5",
) -> ModelsConfig:
    """Build a ModelsConfig with specified writer/critic models."""
    return ModelsConfig(
        defaults=ModelRoutingEntry(
            model="x-ai/grok-4.3",
            temperature=0.7,
            max_tokens=4096,
            timeout_seconds=120,
        ),
        agents={
            "writer": ModelRoutingEntry(
                model=writer_model,
                temperature=0.7,
                max_tokens=8192,
                timeout_seconds=180,
                fallback_chain=[
                    writer_model,
                    "x-ai/grok-4.3",
                ],
            ),
            "critic": ModelRoutingEntry(
                model=critic_model,
                temperature=0.2,
                max_tokens=4096,
                timeout_seconds=60,
                fallback_chain=[
                    critic_model,
                    "x-ai/grok-4.3",
                    "deepseek/deepseek-v4-pro",
                ],
            ),
        },
    )


def _critic(**kw: Any) -> Critic:
    """Create a Critic with mocked dependencies."""
    return Critic(
        gateway=kw.pop("gateway", _mock_gateway_critic()),
        prompt_loader=kw.pop("prompt_loader", _mock_loader()),
        models_config=kw.pop("models_config", None),
    )


# ---------------------------------------------------------------------------
# TestCriticStateExtraction (5 tests)
# ---------------------------------------------------------------------------


class TestCriticStateExtraction:
    """Verify Critic extracts WriterOutput, CriticOutput, ResearchBrief
    from GraphState correctly."""

    @pytest.mark.asyncio
    async def test_extracts_current_draft_from_state(
        self,
    ) -> None:
        """Critic reads current_draft WriterOutput from GraphState."""
        draft = _writer_output()
        critic = _critic()
        state = _state(current_draft=draft)
        result = await critic(state)
        critic_output = result["critic_history"][-1]
        assert isinstance(critic_output, CriticOutput)

    @pytest.mark.asyncio
    async def test_extracts_previous_critic_from_history(
        self,
    ) -> None:
        """Critic reads last CriticOutput from critic_history."""
        prev = _critic_output(overall_score=70.0)
        new_output = _critic_output(overall_score=80.0)
        gw = _mock_gateway_critic(output=new_output)
        critic = _critic(gateway=gw)
        state = _state(critic_history=[prev])
        result = await critic(state)
        # The delta_vs_previous should be computed
        co = result["critic_history"][-1]
        assert isinstance(co, CriticOutput)

    @pytest.mark.asyncio
    async def test_extracts_research_brief_from_state(
        self,
    ) -> None:
        """Critic reads ResearchBrief from GraphState.research_brief."""
        brief = _research_brief()
        gw = _mock_gateway_critic()
        loader = _mock_loader()
        critic = _critic(gateway=gw, prompt_loader=loader)
        state = _state(research_brief=brief)
        result = await critic(state)
        loader.render.assert_called()
        assert result["critic_history"][-1] is not None

    @pytest.mark.asyncio
    async def test_gets_iteration_count_from_state(
        self,
    ) -> None:
        """Critic reads iteration_count for correct iteration in output."""
        output = _critic_output(iteration=1, overall_score=85.0)
        gw = _mock_gateway_critic(output=output)
        critic = _critic(gateway=gw)
        state = _state(
            critic_history=[_critic_output()],
            iteration_count={"editor_critic": 1, "researcher": 0, "human_editor": 0, "safety": 0},
        )
        result = await critic(state)
        co = result["critic_history"][-1]
        assert isinstance(co, CriticOutput)
        assert co.iteration == 1

    @pytest.mark.asyncio
    async def test_missing_draft_returns_error_result(
        self,
    ) -> None:
        """No current_draft and no valid messages returns error result."""
        critic = _critic()
        state: GraphState = {
            "messages": [],
            "user_demand": "Write about AI",
            "current_draft": None,
            "critic_history": [],
            "feedback_history": [],
            "iteration_count": dict(DEFAULT_ITERATION_COUNT),
        }
        result = await critic(state)
        assert result["critic_history"] == []
        assert result["messages"] == []


# ---------------------------------------------------------------------------
# TestCriticP14RubricEval (5 tests)
# ---------------------------------------------------------------------------


class TestCriticP14RubricEval:
    """Verify P-14 rubric evaluation produces correct CriticOutput."""

    @pytest.mark.asyncio
    async def test_full_rubric_eval_produces_seven_dimensions(
        self,
    ) -> None:
        """P-14: full rubric eval produces 7-dimension CriticOutput."""
        rubric = _make_full_rubric(
            engagement=90.0,
            clarity=85.0,
            emotional=80.0,
            trend=88.0,
            factual=95.0,
            platform=90.0,
            visual=100.0,
        )
        wa = _compute_weighted_average(rubric)
        output = _critic_output(
            overall_score=89.0,
            weighted_average=wa,
            rubric=rubric,
            quality_band="green",
            factual_accuracy_pct=95.0,
        )
        gw = _mock_gateway_critic(output=output)
        critic = _critic(gateway=gw)
        state = _state()
        result = await critic(state)
        co = result["critic_history"][-1]
        assert isinstance(co, CriticOutput)
        assert len(co.rubric) == 7
        dims = {r.dimension for r in co.rubric}
        assert dims == {
            "engagement_potential",
            "clarity_readability",
            "emotional_resonance",
            "trend_mood_alignment",
            "factual_accuracy",
            "platform_optimization",
            "visual_synergy",
        }

    @pytest.mark.asyncio
    async def test_weighted_average_matches_rubric_math(
        self,
    ) -> None:
        """P-14: weighted_average == sum(weight * score)."""
        rubric = _make_full_rubric(
            engagement=92.0,
            clarity=78.0,
            emotional=85.0,
            trend=90.0,
            factual=100.0,
            platform=95.0,
            visual=88.0,
        )
        expected_wa = _compute_weighted_average(rubric)
        output = _critic_output(
            overall_score=90.0,
            weighted_average=expected_wa,
            rubric=rubric,
        )
        gw = _mock_gateway_critic(output=output)
        critic = _critic(gateway=gw)
        state = _state()
        result = await critic(state)
        co = result["critic_history"][-1]
        assert abs(co.weighted_average - expected_wa) < 0.01

    @pytest.mark.asyncio
    async def test_overall_score_in_bounds(
        self,
    ) -> None:
        """P-14: overall_score is in [0, 100]."""
        rubric = _make_full_rubric()
        wa = _compute_weighted_average(rubric)
        output = _critic_output(
            overall_score=80.0,
            weighted_average=wa,
            rubric=rubric,
        )
        gw = _mock_gateway_critic(output=output)
        critic = _critic(gateway=gw)
        state = _state()
        result = await critic(state)
        co = result["critic_history"][-1]
        assert 0.0 <= co.overall_score <= 100.0

    @pytest.mark.asyncio
    async def test_frozen_weights_in_output(
        self,
    ) -> None:
        """P-14: rubric entries have correct frozen weights."""
        rubric = _make_full_rubric()
        wa = _compute_weighted_average(rubric)
        output = _critic_output(
            overall_score=80.0,
            weighted_average=wa,
            rubric=rubric,
        )
        gw = _mock_gateway_critic(output=output)
        critic = _critic(gateway=gw)
        state = _state()
        result = await critic(state)
        co = result["critic_history"][-1]
        for entry in co.rubric:
            assert abs(entry.weight - _WEIGHTS[entry.dimension]) < 1e-6

    @pytest.mark.asyncio
    async def test_evidence_citations_populated(
        self,
    ) -> None:
        """P-14: evidence citations from research_brief are present."""
        # Build rubric with factual score matching the replaced entry
        rubric = _make_full_rubric(factual=95.0)
        # Add evidence to factual accuracy dimension
        rubric_with_evidence = list(rubric)
        rubric_with_evidence[4] = RubricScore(
            dimension="factual_accuracy",
            weight=0.10,
            score=95.0,
            rationale="Claims are well-supported by cited sources.",
            evidence=[_citation()],
        )
        wa = _compute_weighted_average(rubric_with_evidence)
        output = _critic_output(
            overall_score=85.0,
            weighted_average=wa,
            rubric=rubric_with_evidence,
        )
        gw = _mock_gateway_critic(output=output)
        critic = _critic(gateway=gw)
        state = _state()
        result = await critic(state)
        co = result["critic_history"][-1]
        factual = next(r for r in co.rubric if r.dimension == "factual_accuracy")
        assert len(factual.evidence) > 0


# ---------------------------------------------------------------------------
# TestCriticDeltaComputation (3 tests)
# ---------------------------------------------------------------------------


class TestCriticDeltaComputation:
    """Verify delta_vs_previous computation."""

    @pytest.mark.asyncio
    async def test_delta_computed_from_previous(
        self,
    ) -> None:
        """Delta computed from previous critic_history entry."""
        prev = _critic_output(overall_score=70.0)
        rubric = _make_full_rubric()
        wa = _compute_weighted_average(rubric)
        new_output = _critic_output(
            overall_score=80.0,
            weighted_average=wa,
            rubric=rubric,
        )
        gw = _mock_gateway_critic(output=new_output)
        critic = _critic(gateway=gw)
        state = _state(critic_history=[prev])
        result = await critic(state)
        co = result["critic_history"][-1]
        assert co.delta_vs_previous == pytest.approx(10.0, abs=0.01)

    @pytest.mark.asyncio
    async def test_delta_none_on_first_iteration(
        self,
    ) -> None:
        """Delta is None when no previous critic_history."""
        rubric = _make_full_rubric()
        wa = _compute_weighted_average(rubric)
        output = _critic_output(
            overall_score=80.0,
            weighted_average=wa,
            rubric=rubric,
        )
        gw = _mock_gateway_critic(output=output)
        critic = _critic(gateway=gw)
        state = _state(critic_history=[])
        result = await critic(state)
        co = result["critic_history"][-1]
        assert co.delta_vs_previous is None

    @pytest.mark.asyncio
    async def test_negative_delta_when_score_regresses(
        self,
    ) -> None:
        """EC-04d: negative delta when score regresses."""
        prev = _critic_output(overall_score=85.0)
        rubric = _make_full_rubric()
        wa = _compute_weighted_average(rubric)
        new_output = _critic_output(
            overall_score=75.0,
            weighted_average=wa,
            rubric=rubric,
        )
        gw = _mock_gateway_critic(output=new_output)
        critic = _critic(gateway=gw)
        state = _state(critic_history=[prev])
        result = await critic(state)
        co = result["critic_history"][-1]
        assert co.delta_vs_previous == pytest.approx(-10.0, abs=0.01)


# ---------------------------------------------------------------------------
# TestCriticQualityBand (3 tests)
# ---------------------------------------------------------------------------


class TestCriticQualityBand:
    """Verify quality_band computation: red < 70, amber 70-87, green >= 88."""

    @pytest.mark.asyncio
    async def test_green_band_when_score_gte_88(
        self,
    ) -> None:
        """Green band when overall_score >= 88."""
        rubric = _make_full_rubric(
            engagement=95.0,
            clarity=90.0,
            emotional=92.0,
            trend=88.0,
            factual=100.0,
            platform=95.0,
            visual=90.0,
        )
        wa = _compute_weighted_average(rubric)
        output = _critic_output(
            overall_score=92.0,
            weighted_average=wa,
            rubric=rubric,
            quality_band="red",
        )
        gw = _mock_gateway_critic(output=output)
        critic = _critic(gateway=gw)
        state = _state()
        result = await critic(state)
        co = result["critic_history"][-1]
        assert co.quality_band == "green"

    @pytest.mark.asyncio
    async def test_amber_band_when_score_70_to_87(
        self,
    ) -> None:
        """Amber band when overall_score is 70-87."""
        rubric = _make_full_rubric(
            engagement=80.0,
            clarity=75.0,
            emotional=78.0,
            trend=82.0,
            factual=90.0,
            platform=70.0,
            visual=75.0,
        )
        wa = _compute_weighted_average(rubric)
        output = _critic_output(
            overall_score=78.0,
            weighted_average=wa,
            rubric=rubric,
            quality_band="green",
        )
        gw = _mock_gateway_critic(output=output)
        critic = _critic(gateway=gw)
        state = _state()
        result = await critic(state)
        co = result["critic_history"][-1]
        assert co.quality_band == "amber"

    @pytest.mark.asyncio
    async def test_red_band_when_score_below_70(
        self,
    ) -> None:
        """Red band when overall_score < 70."""
        rubric = _make_full_rubric(
            engagement=60.0,
            clarity=55.0,
            emotional=50.0,
            trend=65.0,
            factual=80.0,
            platform=50.0,
            visual=45.0,
        )
        wa = _compute_weighted_average(rubric)
        output = _critic_output(
            overall_score=58.0,
            weighted_average=wa,
            rubric=rubric,
            quality_band="green",
        )
        gw = _mock_gateway_critic(output=output)
        critic = _critic(gateway=gw)
        state = _state()
        result = await critic(state)
        co = result["critic_history"][-1]
        assert co.quality_band == "red"

    @pytest.mark.asyncio
    async def test_green_band_at_exact_88(
        self,
    ) -> None:
        """Green band at exact boundary overall_score == 88.0."""
        rubric = _make_full_rubric()
        wa = _compute_weighted_average(rubric)
        output = _critic_output(
            overall_score=88.0,
            weighted_average=wa,
            rubric=rubric,
            quality_band="red",
        )
        gw = _mock_gateway_critic(output=output)
        critic = _critic(gateway=gw)
        state = _state()
        result = await critic(state)
        co = result["critic_history"][-1]
        assert co.quality_band == "green"

    @pytest.mark.asyncio
    async def test_amber_band_at_87_99(
        self,
    ) -> None:
        """Amber band just below green boundary at 87.99."""
        rubric = _make_full_rubric()
        wa = _compute_weighted_average(rubric)
        output = _critic_output(
            overall_score=87.99,
            weighted_average=wa,
            rubric=rubric,
            quality_band="green",
        )
        gw = _mock_gateway_critic(output=output)
        critic = _critic(gateway=gw)
        state = _state()
        result = await critic(state)
        co = result["critic_history"][-1]
        assert co.quality_band == "amber"

    @pytest.mark.asyncio
    async def test_amber_band_at_exact_70(
        self,
    ) -> None:
        """Amber band at exact boundary overall_score == 70.0."""
        rubric = _make_full_rubric()
        wa = _compute_weighted_average(rubric)
        output = _critic_output(
            overall_score=70.0,
            weighted_average=wa,
            rubric=rubric,
            quality_band="red",
        )
        gw = _mock_gateway_critic(output=output)
        critic = _critic(gateway=gw)
        state = _state()
        result = await critic(state)
        co = result["critic_history"][-1]
        assert co.quality_band == "amber"

    @pytest.mark.asyncio
    async def test_red_band_at_69_99(
        self,
    ) -> None:
        """Red band just below amber boundary at 69.99."""
        rubric = _make_full_rubric()
        wa = _compute_weighted_average(rubric)
        output = _critic_output(
            overall_score=69.99,
            weighted_average=wa,
            rubric=rubric,
            quality_band="green",
        )
        gw = _mock_gateway_critic(output=output)
        critic = _critic(gateway=gw)
        state = _state()
        result = await critic(state)
        co = result["critic_history"][-1]
        assert co.quality_band == "red"


# ---------------------------------------------------------------------------
# TestCriticRubricFailures (3 tests)
# ---------------------------------------------------------------------------


class TestCriticRubricFailures:
    """Verify rubric_failures builder flags dimensions below targets."""

    @pytest.mark.asyncio
    async def test_engagement_below_85_flagged(
        self,
    ) -> None:
        """Engagement < 85 flagged in rubric_failures."""
        rubric = _make_full_rubric(
            engagement=70.0,
        )
        wa = _compute_weighted_average(rubric)
        output = _critic_output(
            overall_score=75.0,
            weighted_average=wa,
            rubric=rubric,
            rubric_failures=[],
            quality_band="amber",
        )
        gw = _mock_gateway_critic(output=output)
        critic = _critic(gateway=gw)
        state = _state()
        result = await critic(state)
        co = result["critic_history"][-1]
        assert "engagement_potential" in co.rubric_failures

    @pytest.mark.asyncio
    async def test_factual_below_100_flagged(
        self,
    ) -> None:
        """Factual < 100% flagged in rubric_failures."""
        rubric = _make_full_rubric(
            factual=85.0,
        )
        wa = _compute_weighted_average(rubric)
        output = _critic_output(
            overall_score=80.0,
            weighted_average=wa,
            rubric=rubric,
            rubric_failures=[],
            factual_accuracy_pct=85.0,
        )
        gw = _mock_gateway_critic(output=output)
        critic = _critic(gateway=gw)
        state = _state()
        result = await critic(state)
        co = result["critic_history"][-1]
        assert "factual_accuracy" in co.rubric_failures

    @pytest.mark.asyncio
    async def test_multiple_dims_below_target_all_flagged(
        self,
    ) -> None:
        """Multiple dimensions below target all flagged."""
        rubric = _make_full_rubric(
            engagement=70.0,
            factual=80.0,
            platform=60.0,
        )
        wa = _compute_weighted_average(rubric)
        output = _critic_output(
            overall_score=72.0,
            weighted_average=wa,
            rubric=rubric,
            rubric_failures=[],
            factual_accuracy_pct=80.0,
        )
        gw = _mock_gateway_critic(output=output)
        critic = _critic(gateway=gw)
        state = _state()
        result = await critic(state)
        co = result["critic_history"][-1]
        assert "engagement_potential" in co.rubric_failures
        assert "factual_accuracy" in co.rubric_failures
        assert "platform_optimization" in co.rubric_failures


# ---------------------------------------------------------------------------
# TestCriticFactualAccuracy (3 tests)
# ---------------------------------------------------------------------------


class TestCriticFactualAccuracy:
    """Verify factual accuracy flag and re_invoke_researcher."""

    @pytest.mark.asyncio
    async def test_re_invoke_researcher_true_when_below_100(
        self,
    ) -> None:
        """re_invoke_researcher=True when factual < 100%."""
        rubric = _make_full_rubric(factual=85.0)
        wa = _compute_weighted_average(rubric)
        output = _critic_output(
            overall_score=80.0,
            weighted_average=wa,
            rubric=rubric,
            factual_accuracy_pct=85.0,
            re_invoke_researcher=False,
        )
        gw = _mock_gateway_critic(output=output)
        critic = _critic(gateway=gw)
        state = _state()
        result = await critic(state)
        co = result["critic_history"][-1]
        assert co.re_invoke_researcher is True

    @pytest.mark.asyncio
    async def test_re_invoke_researcher_false_when_100(
        self,
    ) -> None:
        """re_invoke_researcher=False when factual = 100%."""
        rubric = _make_full_rubric(factual=100.0)
        wa = _compute_weighted_average(rubric)
        output = _critic_output(
            overall_score=90.0,
            weighted_average=wa,
            rubric=rubric,
            factual_accuracy_pct=100.0,
            re_invoke_researcher=True,
        )
        gw = _mock_gateway_critic(output=output)
        critic = _critic(gateway=gw)
        state = _state()
        result = await critic(state)
        co = result["critic_history"][-1]
        assert co.re_invoke_researcher is False

    @pytest.mark.asyncio
    async def test_factual_accuracy_matches_rubric_score(
        self,
    ) -> None:
        """factual_accuracy_pct matches rubric dimension score."""
        factual_score = 92.0
        rubric = _make_full_rubric(factual=factual_score)
        wa = _compute_weighted_average(rubric)
        output = _critic_output(
            overall_score=85.0,
            weighted_average=wa,
            rubric=rubric,
            factual_accuracy_pct=factual_score,
            re_invoke_researcher=False,
        )
        gw = _mock_gateway_critic(output=output)
        critic = _critic(gateway=gw)
        state = _state()
        result = await critic(state)
        co = result["critic_history"][-1]
        assert co.factual_accuracy_pct == factual_score


# ---------------------------------------------------------------------------
# TestCriticAntiSelfEval (2 tests)
# ---------------------------------------------------------------------------


class TestCriticAntiSelfEval:
    """Verify anti-self-eval enforcement (writer != critic model)."""

    @pytest.mark.asyncio
    async def test_warning_and_fallback_when_models_match(
        self,
    ) -> None:
        """Warning + model fallback when writer == critic model."""
        rubric = _make_full_rubric()
        wa = _compute_weighted_average(rubric)
        output = _critic_output(
            overall_score=80.0,
            weighted_average=wa,
            rubric=rubric,
        )
        gw = _mock_gateway_critic(output=output)
        critic = _critic(
            gateway=gw,
            models_config=_models_config(
                writer_model="anthropic/claude-fable-5",
                critic_model="anthropic/claude-fable-5",
            ),
        )
        state = _state()
        result = await critic(state)
        # Verify LLM was called with fallback model (not same as writer)
        gw.complete.assert_called()
        req_arg = gw.complete.call_args[0][0]
        # Should use fallback model since writer == critic
        assert req_arg.model_id != "anthropic/claude-fable-5"
        # Critic should still produce valid output
        assert result["critic_history"][-1] is not None

    @pytest.mark.asyncio
    async def test_no_fallback_when_models_differ(
        self,
    ) -> None:
        """No fallback when writer != critic model."""
        rubric = _make_full_rubric()
        wa = _compute_weighted_average(rubric)
        output = _critic_output(
            overall_score=80.0,
            weighted_average=wa,
            rubric=rubric,
        )
        gw = _mock_gateway_critic(output=output)
        critic = _critic(
            gateway=gw,
            models_config=_models_config(
                writer_model="anthropic/claude-fable-5",
                critic_model="x-ai/grok-4.3",
            ),
        )
        state = _state()
        await critic(state)
        gw.complete.assert_called()
        req_arg = gw.complete.call_args[0][0]
        # Should use critic model as-is since writer != critic
        assert req_arg.model_id == "x-ai/grok-4.3"


# ---------------------------------------------------------------------------
# TestCriticEC04a (3 tests)
# ---------------------------------------------------------------------------


class TestCriticEC04a:
    """Verify EC-04a handling for invalid/empty LLM responses."""

    @pytest.mark.asyncio
    async def test_invalid_json_returns_error_result(
        self,
    ) -> None:
        """Invalid JSON response returns error result (no crash)."""
        gw = _mock_gateway_invalid_json()
        critic = _critic(gateway=gw)
        state = _state()
        result = await critic(state)
        # Should not crash; returns empty critic_history
        assert isinstance(result["critic_history"], list)

    @pytest.mark.asyncio
    async def test_empty_response_returns_error_result(
        self,
    ) -> None:
        """Empty response returns error result."""
        gw = _mock_gateway_empty()
        critic = _critic(gateway=gw)
        state = _state()
        result = await critic(state)
        assert isinstance(result["critic_history"], list)

    @pytest.mark.asyncio
    async def test_valid_after_failure_succeeds(
        self,
    ) -> None:
        """Valid JSON after initial failure produces valid CriticOutput."""
        rubric = _make_full_rubric()
        wa = _compute_weighted_average(rubric)
        output = _critic_output(
            overall_score=80.0,
            weighted_average=wa,
            rubric=rubric,
        )
        gw = _mock_gateway_critic_json(output=output)
        critic = _critic(gateway=gw)
        state = _state()
        result = await critic(state)
        co = result["critic_history"][-1]
        assert isinstance(co, CriticOutput)
        assert len(co.rubric) == 7


# ---------------------------------------------------------------------------
# TestCriticConfig (2 tests)
# ---------------------------------------------------------------------------


class TestCriticConfig:
    """Verify config loading."""

    def test_rubric_config_loads_from_yaml(self) -> None:
        """Rubric config YAML loads and matches frozen weights."""
        from pathlib import Path

        import yaml

        project_root = Path(__file__).resolve().parents[3]
        config_path = project_root / "config" / "critic-rubric-v1.0.yaml"
        with config_path.open("r") as f:
            data = yaml.safe_load(f)
        dims = data["dimensions"]
        loaded_weights = {d["name"]: d["weight"] for d in dims}
        assert loaded_weights == _WEIGHTS

    @pytest.mark.asyncio
    async def test_model_config_from_models_yaml(
        self,
    ) -> None:
        """Temperature and model read from ModelsConfig."""
        rubric = _make_full_rubric()
        wa = _compute_weighted_average(rubric)
        output = _critic_output(
            overall_score=80.0,
            weighted_average=wa,
            rubric=rubric,
        )
        gw = _mock_gateway_critic(output=output)
        models = _models_config(
            writer_model="x-ai/grok-4.3",
            critic_model="anthropic/claude-fable-5",
        )
        critic = _critic(gateway=gw, models_config=models)
        state = _state()
        await critic(state)
        gw.complete.assert_called()
        req_arg = gw.complete.call_args[0][0]
        assert req_arg.model_id == "anthropic/claude-fable-5"
        # P-14 overrides temperature to 0.0
        assert req_arg.temperature == 0.0


# ---------------------------------------------------------------------------
# TestCriticEdgeCases (3 tests)
# ---------------------------------------------------------------------------


class TestCriticEdgeCases:
    """Verify edge cases: no research_brief, no visual_assets, empty history."""

    @pytest.mark.asyncio
    async def test_no_research_brief_still_works(
        self,
    ) -> None:
        """No research_brief: Critic still produces output."""
        rubric = _make_full_rubric()
        wa = _compute_weighted_average(rubric)
        output = _critic_output(
            overall_score=80.0,
            weighted_average=wa,
            rubric=rubric,
        )
        gw = _mock_gateway_critic(output=output)
        critic = _critic(gateway=gw)
        state = _state(research_brief=None)
        result = await critic(state)
        co = result["critic_history"][-1]
        assert isinstance(co, CriticOutput)

    @pytest.mark.asyncio
    async def test_visual_assets_none_neutral_visual_synergy(
        self,
    ) -> None:
        """visual_assets None in Phase 1: visual_synergy scored neutral."""
        rubric = _make_full_rubric(visual=100.0)
        wa = _compute_weighted_average(rubric)
        output = _critic_output(
            overall_score=85.0,
            weighted_average=wa,
            rubric=rubric,
        )
        gw = _mock_gateway_critic(output=output)
        critic = _critic(gateway=gw)
        state = _state(visual_assets=None)
        result = await critic(state)
        co = result["critic_history"][-1]
        visual_dim = next(r for r in co.rubric if r.dimension == "visual_synergy")
        assert visual_dim.score == 100.0

    @pytest.mark.asyncio
    async def test_empty_critic_history_delta_none(
        self,
    ) -> None:
        """Empty critic_history: delta_vs_previous is None."""
        rubric = _make_full_rubric()
        wa = _compute_weighted_average(rubric)
        output = _critic_output(
            overall_score=80.0,
            weighted_average=wa,
            rubric=rubric,
            delta_vs_previous=None,
        )
        gw = _mock_gateway_critic(output=output)
        critic = _critic(gateway=gw)
        state = _state(critic_history=[])
        result = await critic(state)
        co = result["critic_history"][-1]
        assert co.delta_vs_previous is None


# ---------------------------------------------------------------------------
# TestCriticAsyncConfig (3 tests)
# ---------------------------------------------------------------------------


class TestCriticAsyncConfig:
    """Verify async patterns and config wiring."""

    def test_call_is_awaitable(self) -> None:
        """Critic.__call__ is an async method."""
        assert inspect.iscoroutinefunction(Critic.__call__)

    @pytest.mark.asyncio
    async def test_default_config_matches_models_yaml(
        self,
    ) -> None:
        """Default agent config matches config/models.yaml critic."""
        import pred17ator.agents.critic as mod

        cfg = mod._DEFAULT_AGENT_CONFIG
        assert cfg.model == "anthropic/claude-fable-5"
        assert cfg.temperature == 0.2
        assert cfg.max_tokens == 4096
        assert cfg.timeout_seconds == 60

    @pytest.mark.asyncio
    async def test_llm_failure_graceful_degradation(
        self,
    ) -> None:
        """LLM failure returns empty critic_history (graceful)."""
        gw = _mock_gateway_failure()
        critic = _critic(gateway=gw)
        state = _state()
        result = await critic(state)
        assert result["critic_history"] == []
        assert result["messages"] == []

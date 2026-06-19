"""Unit tests for Topic Selector ranking logic.

Extracted from test_topic_selector.py to keep file sizes under 300 lines
per Doc #6 R-LAYOUT.

References:
    - Doc #4 FR-01.4 (composite score formula)
    - Doc #7 ss13 (TopicProposal contract)
    - TASK-017 acceptance criteria
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any
from unittest.mock import AsyncMock, MagicMock

from langchain_core.messages import AIMessage
import pytest

from pred17ator.agents.topic_selector import TopicSelector
from pred17ator.graph.state import DEFAULT_ITERATION_COUNT, GraphState
from pred17ator.models.base import Citation, CostBreakdown, TraceMetadata
from pred17ator.models.scout import ScoutOutput, TopicProposal, TrendSignal

# ---------------------------------------------------------------------------
# Helpers (minimal subset for ranking tests)
# ---------------------------------------------------------------------------

_DT = datetime(2026, 5, 13, 12, 0, tzinfo=UTC)
_TRACE = TraceMetadata.unset()


def _citation(**kw: Any) -> Citation:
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
    defaults: dict[str, Any] = {
        "signals": [_signal()],
        "sanitized": True,
        "trace": _TRACE,
    }
    defaults.update(kw)
    return ScoutOutput(**defaults)


def _proposal(**kw: Any) -> TopicProposal:
    defaults: dict[str, Any] = {
        "title": "AI Agents Revolution",
        "angle": "How AI agents are reshaping workflows",
        "target_platform": "medium",
        "rationale": "High engagement potential",
        "virality_score": 0.85,
        "mood_alignment": 0.6,
        "projected_engagement": 75.0,
        "citations": [_citation()],
        "trace": _TRACE,
    }
    defaults.update(kw)
    return TopicProposal(**defaults)


def _mock_gateway(
    proposals: list[TopicProposal] | None = None,
) -> AsyncMock:
    if proposals is None:
        proposals = [
            _proposal(title=f"Topic {i + 1}", virality_score=0.9 - i * 0.2) for i in range(3)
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
    loader = MagicMock()
    rendered = MagicMock()
    rendered.messages = [
        MagicMock(role="system", content="You are the Topic Selector agent."),
        MagicMock(role="user", content="Select the best topic."),
    ]
    loader.render.return_value = rendered
    return loader


def _selector(**kw: Any) -> TopicSelector:
    return TopicSelector(
        gateway=kw.pop("gateway", _mock_gateway()),
        prompt_loader=kw.pop("prompt_loader", _mock_loader()),
        thresholds=kw.pop("thresholds", None),
    )


def _state(**kw: Any) -> GraphState:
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


# ---------------------------------------------------------------------------
# TestTopicSelectorRanking
# ---------------------------------------------------------------------------


class TestTopicSelectorRanking:
    """Verify composite score ranking per Doc #4 FR-01.4."""

    @pytest.mark.asyncio
    async def test_composite_score_formula(self) -> None:
        """0.5*v + 0.3*m + 0.2*n formula ranks correctly."""
        high = _proposal(title="High", virality_score=0.9, mood_alignment=0.8)
        low = _proposal(title="Low", virality_score=0.3, mood_alignment=0.2)
        mid = _proposal(title="Mid", virality_score=0.6, mood_alignment=0.5)
        sel = _selector(gateway=_mock_gateway([high, low, mid]))
        result = await sel(_state())
        top = result["topic_proposal"]
        assert top.title == "High"

    @pytest.mark.asyncio
    async def test_tiebreak_by_title(self) -> None:
        """Same composite score breaks ties by title alphabetically."""
        p1 = _proposal(title="Banana", virality_score=0.7, mood_alignment=0.5)
        p2 = _proposal(title="Apple", virality_score=0.7, mood_alignment=0.5)
        p3 = _proposal(title="Cherry", virality_score=0.3, mood_alignment=0.1)
        sel = _selector(gateway=_mock_gateway([p1, p2, p3]))
        result = await sel(_state())
        alts = [
            TopicProposal.model_validate_json(j)
            for j in result["messages"][0].additional_kwargs["alternatives"]
        ]
        assert alts[0].title == "Apple"

    @pytest.mark.asyncio
    async def test_llm_called_three_times(self) -> None:
        """LLMGateway.complete called exactly 3 times (FR-01.5)."""
        gw = _mock_gateway()
        sel = _selector(gateway=gw)
        await sel(_state())
        assert gw.complete.call_count == 3

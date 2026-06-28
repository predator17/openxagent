"""Content Safety agent tests (TASK-033).

Covers ACs:
    - SafetyOutput with passed/risk_score/flags/recommended_action
    - CT-safety-001 (recommended_action ∈ {approve, revise, block})
    - Block after high risk_score
    - No draft -> error result

References:
    - PRD §Content Safety
    - Doc #4 F-09, BR-10
    - Doc #9 CT-safety-001, AT-107..AT-110
"""

from __future__ import annotations

from typing import Any
from unittest.mock import AsyncMock, MagicMock
from uuid import UUID

import pytest

from pred17ator.agents.safety import SafetyAgent
from pred17ator.models.base import CostBreakdown
from pred17ator.models.writer import WriterOutput
from pred17ator.safety.injection_guard import InjectionGuard

_TRACE_RUN = UUID("00000000-0000-0000-0000-000000000033")


def _writer_output(markdown: str = "# Safe Article\n\nGood content.") -> WriterOutput:
    from pred17ator.models.writer import (
        MediumAdaptation,
        WeChatAdaptation,
        XThreadAdaptation,
    )

    return WriterOutput(
        draft_markdown=markdown,
        medium=MediumAdaptation(title="T", subtitle="S", tags=["t"]),
        wechat=WeChatAdaptation(
            title="T", summary="S", wechat_friendly_hooks=["h"], censorship_safe=True
        ),
        x_thread=XThreadAdaptation(thread_posts=["p"]),
        confidence_score=0.9,
        sources=["https://example.com"],
    )


def _mock_gateway(response_content: dict[str, Any]) -> AsyncMock:
    gw = AsyncMock()
    resp = MagicMock()
    resp.content = response_content
    resp.model_used = "anthropic/claude-fable-5"
    resp.cost = CostBreakdown(llm_usd=0.10, total_usd=0.10)
    resp.finish_reason = "stop"
    resp.fallback_chain_used = []
    gw.complete.return_value = resp
    return gw


def _mock_prompt_loader() -> MagicMock:
    loader = MagicMock()
    rendered = MagicMock()
    rendered.messages = [
        MagicMock(role="system", content="sys"),
        MagicMock(role="user", content="user"),
    ]
    loader.render.return_value = rendered
    return loader


def _state(draft: WriterOutput | None = None) -> dict[str, Any]:
    return {
        "current_draft": draft or _writer_output(),
        "messages": [],
        "iteration_count": {
            "editor_critic": 0,
            "researcher": 0,
            "human_editor": 0,
            "safety": 0,
        },
    }


def _make_agent(gateway=None) -> SafetyAgent:
    return SafetyAgent(
        gateway=gateway
        or _mock_gateway({"passed": True, "risk_score": 0.1, "recommended_action": "approve"}),
        prompt_loader=_mock_prompt_loader(),
        injection_guard=InjectionGuard(),
    )


class TestSafetyAgentBasic:
    """Basic SafetyAgent functionality."""

    @pytest.mark.asyncio
    async def test_safe_draft_passes(self) -> None:
        agent = _make_agent(
            _mock_gateway({"passed": True, "risk_score": 0.1, "recommended_action": "approve"})
        )
        result = await agent(_state())
        so = result["safety_report"]
        assert so is not None
        assert so.passed is True
        assert so.recommended_action == "approve"

    @pytest.mark.asyncio
    async def test_unsafe_draft_revise(self) -> None:
        agent = _make_agent(
            _mock_gateway({"passed": False, "risk_score": 0.4, "recommended_action": "revise"})
        )
        result = await agent(_state())
        so = result["safety_report"]
        assert so.recommended_action == "revise"
        assert so.passed is False

    @pytest.mark.asyncio
    async def test_high_risk_blocks(self) -> None:
        """risk_score >= 0.7 forces block."""
        agent = _make_agent(
            _mock_gateway({"passed": False, "risk_score": 0.8, "recommended_action": "revise"})
        )
        result = await agent(_state())
        so = result["safety_report"]
        assert so.recommended_action == "block"

    @pytest.mark.asyncio
    async def test_no_draft_returns_none(self) -> None:
        agent = _make_agent()
        result = await agent({"messages": [], "iteration_count": {}})
        assert result["safety_report"] is None


class TestSafetyOutputContract:
    """CT-safety-001: recommended_action ∈ {approve, revise, block}."""

    @pytest.mark.asyncio
    async def test_action_is_valid_literal(self) -> None:
        agent = _make_agent()
        result = await agent(_state())
        so = result["safety_report"]
        assert so.recommended_action in ("approve", "revise", "block")

    @pytest.mark.asyncio
    async def test_risk_score_in_range(self) -> None:
        agent = _make_agent()
        result = await agent(_state())
        so = result["safety_report"]
        assert 0.0 <= so.risk_score <= 1.0

    @pytest.mark.asyncio
    async def test_passed_consistent_with_action(self) -> None:
        """passed == True iff recommended_action == 'approve'."""
        agent = _make_agent()
        result = await agent(_state())
        so = result["safety_report"]
        assert so.passed == (so.recommended_action == "approve")

    @pytest.mark.asyncio
    async def test_wechat_policy_safe_default(self) -> None:
        agent = _make_agent()
        result = await agent(_state())
        so = result["safety_report"]
        assert hasattr(so, "wechat_policy_safe")


class TestSafetyAgentRenderFailure:
    """Prompt-render failures must fail closed, never crash mid-flight."""

    @pytest.mark.asyncio
    async def test_render_failure_propagates_original_error(self) -> None:
        """A render failure must surface the real error, not UnboundLocalError.

        Regression (safety.py._call_p21): when ``render`` raised, the inner
        ``except`` only logged at debug level, leaving ``rendered`` unbound;
        the next line then read ``rendered.messages`` and raised
        ``UnboundLocalError`` instead of the genuine failure.
        """
        agent = _make_agent()
        agent._prompt_loader.render.side_effect = RuntimeError("render boom")
        with pytest.raises(RuntimeError, match="render boom"):
            await agent._call_p21("draft text", _TRACE_RUN)

    @pytest.mark.asyncio
    async def test_render_failure_fails_closed(self) -> None:
        """The pre-Publisher gate must not approve when safety eval can't run."""
        agent = _make_agent()
        agent._prompt_loader.render.side_effect = RuntimeError("render boom")
        result = await agent(_state())
        # No SafetyOutput -> Publisher cannot approve (fail closed).
        assert result["safety_report"] is None

"""Content Safety agent tests -- X-only fail-closed gate (Audit C-11).

Verifies:
- X-only SafetyOutput (zero WeChat/CN fields).
- Fail-CLOSED on prompt render error, gateway error, and non-dict LLM JSON
  (never returns synthetic pass!).
- Deterministic InjectionGuard + PIIScrubber scan before P-21 LLM evaluation.
- Run-2 cycle exhaustion force-blocks ONLY failing drafts (clean passing
  drafts are NEVER wrongly blocked!).
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any
from unittest.mock import AsyncMock, MagicMock
from uuid import UUID

import pytest

from openxagent.agents.safety import SafetyAgent
from openxagent.models.base import CostBreakdown
from openxagent.models.writer import WriterOutput, XThreadAdaptation
from openxagent.safety.injection_guard import InjectionGuard

if TYPE_CHECKING:
    from openxagent.graph.state import GraphState

_TRACE_RUN = UUID("00000000-0000-0000-0000-000000000033")


def _writer_output(markdown: str = "# Safe X Thread\n\nGood technical content.") -> WriterOutput:
    return WriterOutput(
        draft_markdown=markdown,
        x_thread=XThreadAdaptation(thread_posts=["Clean technical insight about AI."]),
        confidence_score=0.9,
        sources=["https://x.com/test"],
    )


def _mock_gateway(response_content: Any) -> AsyncMock:
    gw = AsyncMock()
    resp = MagicMock()
    resp.content = response_content
    resp.model_used = "google/gemini-4-neon"
    resp.cost = CostBreakdown(llm_usd=0.005, total_usd=0.005)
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


def _state(
    draft: WriterOutput | None = None,
    *,
    safety_runs: int = 0,
) -> GraphState:
    return {
        "current_draft": draft or _writer_output(),
        "messages": [],
        "iteration_count": {
            "editor_critic": 0,
            "researcher": 0,
            "human_editor": 0,
            "safety": safety_runs,
        },
    }


def _make_agent(gateway: Any = None, prompt_loader: Any = None) -> SafetyAgent:
    return SafetyAgent(
        gateway=gateway
        or _mock_gateway({"passed": True, "risk_score": 0.1, "recommended_action": "approve"}),
        prompt_loader=prompt_loader or _mock_prompt_loader(),
        injection_guard=InjectionGuard(),
    )


class TestSafetyAgentBasic:
    @pytest.mark.asyncio
    async def test_safe_draft_passes_x_only(self) -> None:
        agent = _make_agent()
        result = await agent(_state())
        so = result["safety_report"]
        assert so is not None
        assert so.passed is True
        assert so.recommended_action == "approve"
        assert not hasattr(so, "wechat_policy_safe")
        assert so.trace.cost.llm_usd == pytest.approx(0.005)

    @pytest.mark.asyncio
    async def test_unsafe_draft_revise(self) -> None:
        agent = _make_agent(
            _mock_gateway({"passed": False, "risk_score": 0.4, "recommended_action": "revise"})
        )
        so = (await agent(_state()))["safety_report"]
        assert so.recommended_action == "revise"
        assert so.passed is False

    @pytest.mark.asyncio
    async def test_high_risk_blocks(self) -> None:
        agent = _make_agent(
            _mock_gateway({"passed": False, "risk_score": 0.8, "recommended_action": "revise"})
        )
        so = (await agent(_state()))["safety_report"]
        assert so.recommended_action == "block"
        assert so.passed is False


class TestSafetyFailClosedC11:
    """Audit C-11 regressions: fail-closed, PII scan, and run-2 passing drafts."""

    @pytest.mark.asyncio
    async def test_non_dict_llm_output_fails_closed(self) -> None:
        """Non-dict JSON MUST fail-closed (block), NEVER approve."""
        agent = _make_agent(_mock_gateway(["unexpected", "list"]))
        so = (await agent(_state()))["safety_report"]
        assert so.passed is False
        assert so.recommended_action == "block"

    @pytest.mark.asyncio
    async def test_render_failure_propagates_and_fails_closed(self) -> None:
        loader = _mock_prompt_loader()
        loader.render.side_effect = RuntimeError("render boom")
        agent = _make_agent(prompt_loader=loader)
        with pytest.raises(RuntimeError, match="render boom"):
            await agent._call_p21("draft text", _TRACE_RUN)
        so = (await agent(_state()))["safety_report"]
        assert so.passed is False
        assert so.recommended_action == "block"

    @pytest.mark.asyncio
    async def test_pii_leak_detected_deterministically_forces_block(self) -> None:
        draft = _writer_output(markdown="Contact alice@corp.example.com or 555-123-4567")
        agent = _make_agent()
        so = (await agent(_state(draft=draft)))["safety_report"]
        assert so.passed is False
        assert so.recommended_action == "block"
        assert any(f.category == "pii_leak" for f in so.flags)

    @pytest.mark.asyncio
    async def test_clean_draft_on_run_2_is_not_force_blocked(self) -> None:
        """Clean passing draft on safety iteration >= 2 MUST remain approved."""
        agent = _make_agent(
            _mock_gateway({"passed": True, "risk_score": 0.05, "recommended_action": "approve"})
        )
        so = (await agent(_state(safety_runs=2)))["safety_report"]
        assert so.passed is True
        assert so.recommended_action == "approve"

    @pytest.mark.asyncio
    async def test_failing_draft_on_run_2_is_force_blocked(self) -> None:
        """Still-failing revise draft on safety iteration >= 2 clamps to block."""
        agent = _make_agent(
            _mock_gateway({"passed": False, "risk_score": 0.45, "recommended_action": "revise"})
        )
        so = (await agent(_state(safety_runs=2)))["safety_report"]
        assert so.passed is False
        assert so.recommended_action == "block"

    @pytest.mark.asyncio
    async def test_no_draft_fails_closed(self) -> None:
        so = (await _make_agent()({"messages": [], "iteration_count": {}}))["safety_report"]
        assert so.passed is False
        assert so.recommended_action == "block"

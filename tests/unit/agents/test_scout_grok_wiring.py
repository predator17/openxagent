"""Unit tests verifying Scout wires cost_tracker/thread_id into XSearchTool."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any
from unittest.mock import AsyncMock, MagicMock

import pytest

from openxagent.agents.scout import Scout
from openxagent.models.base import CostBreakdown
from openxagent.models.errors import BudgetExceededError, ErrorEnvelope
from openxagent.models.tools import ToolEnvelope, XSearchHit, XSearchOutput
from openxagent.observability.cost import CostTracker
from openxagent.safety.injection_guard import InjectionGuard
from openxagent.tools.registry import ToolRegistry
from openxagent.tools.search.x_search import XSearchTool


class _StubGateway:
    def __init__(self, cost_tracker: CostTracker, thread_id: str) -> None:
        self.cost_tracker = cost_tracker
        self.thread_id = thread_id

    async def complete(self, *_args: Any, **_kwargs: Any) -> MagicMock:
        return MagicMock(
            content='{"signals": [], "sanitized": true}',
            model_used="google/gemini-4-neon",
            cost=CostBreakdown(llm_usd=0.01, total_usd=0.01),
            finish_reason="stop",
            fallback_chain_used=[],
        )


def _mock_prompt_loader() -> MagicMock:
    loader = MagicMock()
    rendered = MagicMock()
    rendered.messages = [MagicMock(role="user", content="Discover trends")]
    loader.render.return_value = rendered
    return loader


class TestScoutGrokWiring:
    """Verify Scout binds gateway cost context onto XSearchTool and propagates budget caps."""

    @pytest.mark.asyncio
    async def test_scout_binds_cost_tracker_and_thread_id_onto_x_search_tool(self) -> None:
        tracker = CostTracker(global_cap_usd=5.0)
        gw = _StubGateway(cost_tracker=tracker, thread_id="thread-scout-99")
        tool = XSearchTool(backend="grok", openrouter_api_key="or-key")  # pragma: allowlist secret
        registry = ToolRegistry()
        registry.register(tool, allowed_for=["scout"])

        scout = Scout(
            gateway=gw,  # type: ignore[arg-type]
            injection_guard=InjectionGuard(),
            tool_registry=registry,
            prompt_loader=_mock_prompt_loader(),
        )
        ok_env = ToolEnvelope[XSearchOutput](
            ok=True,
            value=XSearchOutput(
                hits=[
                    XSearchHit(
                        post_id="1001",
                        author_handle="dev",
                        text="Live post",
                        likes=10,
                        reposts=2,
                        captured_at=datetime.now(UTC),
                    )
                ],
                rate_limit_remaining=100,
            ),
            cost=CostBreakdown(llm_usd=0.0, tools_usd=0.03, total_usd=0.03),
            latency_ms=10,
            idempotency_key="scout:test",
            tool_name="x.search",
            tool_version="1.0",
        )
        scout._execute_tool = AsyncMock(return_value=ok_env)  # type: ignore[method-assign]

        try:
            await scout({"user_demand": "AI agents", "thread_id": "thread-scout-99"})
            assert tool._cost_tracker is tracker
            assert tool._thread_id == "thread-scout-99"
        finally:
            await tool.aclose()

    @pytest.mark.asyncio
    async def test_scout_propagates_budget_exceeded_from_search_tool(self) -> None:
        tracker = CostTracker(global_cap_usd=5.0)
        gw = _StubGateway(cost_tracker=tracker, thread_id="thread-cap")

        class _CappedTool:
            name = "x.search"
            version = "1.0"
            input_model = XSearchTool.input_model
            output_model = XSearchTool.output_model
            is_idempotent = True
            idempotency_key_template = "{thread_id}:x.search:{iteration}"

            async def __call__(self, *_args: Any, **_kwargs: Any) -> Any:
                raise BudgetExceededError(
                    ErrorEnvelope(
                        code="budget.exceeded",
                        message="Capped",
                        severity="high",
                        retryable=False,
                        occurred_at=datetime.now(UTC),
                    )
                )

        registry = ToolRegistry()
        registry.register(_CappedTool(), allowed_for=["scout"])  # type: ignore[arg-type]
        scout = Scout(
            gateway=gw,  # type: ignore[arg-type]
            injection_guard=InjectionGuard(),
            tool_registry=registry,
            prompt_loader=_mock_prompt_loader(),
        )
        with pytest.raises(BudgetExceededError):
            await scout({"user_demand": "AI agents"})

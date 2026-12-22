"""Unit tests verifying Researcher wires cost_tracker/thread_id into XSearchTool."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any
from unittest.mock import AsyncMock, MagicMock
from uuid import uuid4

import pytest

from pred17ator.agents._researcher_search import call_search
from pred17ator.models.base import Citation, CostBreakdown, TraceMetadata
from pred17ator.models.errors import BudgetExceededError, ErrorEnvelope
from pred17ator.models.scout import TopicProposal
from pred17ator.models.tools import ToolEnvelope, XSearchHit, XSearchOutput
from pred17ator.observability.cost import CostTracker
from pred17ator.safety.injection_guard import InjectionGuard
from pred17ator.tools.registry import ToolRegistry
from pred17ator.tools.search.x_search import XSearchTool


def _make_proposal() -> TopicProposal:
    return TopicProposal(
        title="Isn't NVIDIA's GPU roadmap accelerating?",
        angle="What gamers don't expect in 2028",
        target_platform="x",
        rationale="High engagement",
        virality_score=0.9,
        mood_alignment=0.5,
        projected_engagement=1000.0,
        citations=[
            Citation(
                url="https://x.com/user/status/1",
                title="Seed",
                accessed_at=datetime.now(UTC),
                snippet="Seed",
                source_type="x",
            )
        ],
        trace=TraceMetadata.unset(),
    )


class TestResearcherGrokWiring:
    """Verify Researcher search binds cost context, compacts queries, and propagates caps."""

    @pytest.mark.asyncio
    async def test_call_search_binds_context_and_sends_compact_contraction_free_query(
        self,
    ) -> None:
        tracker = CostTracker(global_cap_usd=5.0)
        tool = XSearchTool(backend="grok", openrouter_api_key="or-key")  # pragma: allowlist secret
        registry = ToolRegistry()
        registry.register(tool, allowed_for=["researcher"])

        seen_queries: list[str] = []

        async def _fake_grok_search(
            payload: Any,
            *,
            compact_query: str,
            idempotency_key: str,
            start: float,
        ) -> ToolEnvelope[XSearchOutput]:
            del start
            seen_queries.append(payload.query)
            assert " t " not in f" {compact_query} "
            assert " s " not in f" {compact_query} "
            return ToolEnvelope[XSearchOutput](
                ok=True,
                value=XSearchOutput(
                    hits=[
                        XSearchHit(
                            post_id="2002",
                            author_handle="tech_lead",
                            text="Roadmap update",
                            likes=50,
                            reposts=10,
                            captured_at=datetime.now(UTC),
                        )
                    ],
                    rate_limit_remaining=100,
                ),
                cost=CostBreakdown(llm_usd=0.0, tools_usd=0.03, total_usd=0.03),
                latency_ms=10,
                idempotency_key=idempotency_key,
                tool_name="x.search",
                tool_version="1.0",
            )

        tool._search_via_grok = AsyncMock(side_effect=_fake_grok_search)  # type: ignore[method-assign]
        try:
            ctx = await call_search(
                _make_proposal(),
                uuid4(),
                registry,
                InjectionGuard(),
                cost_tracker=tracker,
                thread_id="thread-res-77",
            )
            assert "Roadmap update" in ctx
            assert tool._cost_tracker is tracker
            assert tool._thread_id == "thread-res-77"
            assert seen_queries == ["NVIDIA GPU roadmap accelerating gamers expect"]
        finally:
            await tool.aclose()

    @pytest.mark.asyncio
    async def test_call_search_propagates_budget_exceeded(self) -> None:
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
        registry.register(_CappedTool(), allowed_for=["researcher"])  # type: ignore[arg-type]
        with pytest.raises(BudgetExceededError):
            await call_search(_make_proposal(), uuid4(), registry, MagicMock())

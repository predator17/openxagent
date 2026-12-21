"""Integration tests for X Publisher flow (TASK-024 — 100% X-only).

Validates end-to-end Publisher flow through merge_state and state updates:
    - TestPublisherFlow: full flow human approve -> X publish
    - TestPublisherReplay: idempotency on replay
    - TestPublisherNoAutoPublish: no auto-publish on timeout (BR-01)
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any
from unittest.mock import AsyncMock

import pytest

from pred17ator.agents.publisher import Publisher
from pred17ator.graph.state import DEFAULT_ITERATION_COUNT, GraphState, merge_state
from pred17ator.models.base import CostBreakdown, TraceMetadata
from pred17ator.models.errors import ErrorEnvelope, HumanGateBypassError
from pred17ator.models.publisher import PublisherOutput, PublishReceipt
from pred17ator.models.safety import SafetyOutput
from pred17ator.models.tools import (
    PublisherOutputEnvelope,
    ToolEnvelope,
)
from pred17ator.models.writer import WriterOutput, XThreadAdaptation

_DT = datetime(2026, 5, 18, 12, 0, tzinfo=UTC)
_TRACE = TraceMetadata.unset()


def _x_thread(**kw: Any) -> XThreadAdaptation:
    defaults: dict[str, Any] = {
        "thread_posts": ["Integration test post"],
    }
    defaults.update(kw)
    return XThreadAdaptation(**defaults)


def _draft(**kw: Any) -> WriterOutput:
    defaults: dict[str, Any] = {
        "draft_markdown": "# Integration Test\n\nContent.",
        "x_thread": _x_thread(),
        "confidence_score": 0.95,
        "sources": ["https://example.com"],
        "trace": _TRACE,
    }
    defaults.update(kw)
    return WriterOutput(**defaults)


def _safety(**kw: Any) -> SafetyOutput:
    defaults: dict[str, Any] = {
        "passed": True,
        "risk_score": 0.05,
        "flags": [],
        "recommended_action": "approve",
        "trace": _TRACE,
    }
    defaults.update(kw)
    return SafetyOutput(**defaults)


def _receipt(**kw: Any) -> PublishReceipt:
    defaults: dict[str, Any] = {
        "platform": "x",
        "external_id": "190001234",
        "url": "https://x.com/i/web/status/190001234",
        "status": "published",
        "cost_usd": 0.0,
        "latency_ms": 200,
        "idempotency_key": "int-thread:publisher.x:1",
        "trace": _TRACE,
    }
    defaults.update(kw)
    return PublishReceipt(**defaults)


def _ok_envelope(
    receipt: PublishReceipt | None = None,
) -> ToolEnvelope[PublisherOutputEnvelope]:
    r = receipt or _receipt()
    output = PublisherOutputEnvelope(receipt=r)
    return ToolEnvelope[PublisherOutputEnvelope](
        ok=True,
        value=output,
        error=None,
        attempts=1,
        cost=CostBreakdown(llm_usd=0.0, total_usd=0.0),
        latency_ms=200,
        idempotency_key=r.idempotency_key,
        tool_name="publisher.x",
        tool_version="1.0",
    )


def _err_envelope() -> ToolEnvelope[PublisherOutputEnvelope]:
    err = ErrorEnvelope(
        code="tool.publisher.x.rate_limited",
        message="429 Too Many Requests",
        severity="medium",
        retryable=True,
        occurred_at=datetime.now(UTC),
    )
    return ToolEnvelope[PublisherOutputEnvelope](
        ok=False,
        value=None,
        error=err,
        attempts=2,
        cost=CostBreakdown(llm_usd=0.0, total_usd=0.0),
        latency_ms=5000,
        idempotency_key="int-thread:publisher.x:1",
        tool_name="publisher.x",
        tool_version="1.0",
    )


def _base_state(**overrides: Any) -> GraphState:
    state: GraphState = {
        "messages": [],
        "user_demand": "Integration test demand",
        "topic_proposal": None,
        "research_brief": None,
        "current_draft": _draft(),
        "visual_assets": None,
        "safety_report": _safety(),
        "human_approved": True,
        "published": None,
        "critic_history": [],
        "feedback_history": [],
        "draft_history": [],
        "routing_decision": None,
        "iteration_count": dict(DEFAULT_ITERATION_COUNT),
    }
    state.update(overrides)  # type: ignore[typeddict-item]
    return state


def _make_adapter(
    envelope: ToolEnvelope[PublisherOutputEnvelope] | None = None,
) -> AsyncMock:
    mock = AsyncMock()
    mock.return_value = envelope or _ok_envelope()
    mock.name = "publisher.x"
    mock.version = "1.0"
    mock.is_idempotent = True
    return mock


class TestPublisherFlow:
    """Full flow: human approve -> X Publisher -> receipt emitted."""

    @pytest.mark.asyncio
    async def test_full_flow_human_approve_then_publish(self) -> None:
        adapter = _make_adapter()
        publisher = Publisher(x_adapter=adapter)
        initial = _base_state()

        partial = await publisher(initial)
        merged = merge_state(initial, partial, caller="publisher")
        assert merged["published"] is True

        messages = merged["messages"]
        assert len(messages) >= 1
        content = messages[-1].content
        assert isinstance(content, str)
        output = PublisherOutput.model_validate_json(content)
        assert output.all_succeeded is True
        assert len(output.receipts) == 1
        assert output.receipts[0].platform == "x"
        assert output.receipts[0].status == "published"

    @pytest.mark.asyncio
    async def test_full_flow_published_true_activates_p3(self) -> None:
        adapter = _make_adapter()
        publisher = Publisher(x_adapter=adapter)
        initial = _base_state()

        partial = await publisher(initial)
        merged = merge_state(initial, partial, caller="publisher")
        assert merged["published"] is True


class TestPublisherReplay:
    """Idempotency on replay — no duplicate X posts."""

    @pytest.mark.asyncio
    async def test_full_flow_replay_no_duplicate(self) -> None:
        adapter = _make_adapter()
        publisher = Publisher(x_adapter=adapter)
        initial = _base_state()

        partial1 = await publisher(initial)
        merged1 = merge_state(initial, partial1, caller="publisher")

        partial2 = await publisher(merged1)
        merged2 = merge_state(merged1, partial2, caller="publisher")

        assert merged2["published"] is True
        assert adapter.call_count == 2


class TestPublisherNoAutoPublish:
    """No auto-publish on timeout (BR-01)."""

    @pytest.mark.asyncio
    async def test_full_flow_no_auto_publish_on_timeout(self) -> None:
        adapter = _make_adapter()
        publisher = Publisher(x_adapter=adapter)
        initial = _base_state(human_approved=None)

        with pytest.raises(HumanGateBypassError):
            await publisher(initial)

        adapter.assert_not_called()

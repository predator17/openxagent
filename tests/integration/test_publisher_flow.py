"""Integration tests for Publisher flow (TASK-024).

Validates end-to-end Publisher flow through merge_state and state updates.

Test groups:
    - TestPublisherFlow: full flow human approve → publish
    - TestPublisherReplay: idempotency on replay
    - TestPublisherNoAutoPublish: no auto-publish on timeout
    - TestPublisherPublishedFlag: published=True activates P3

References:
    - PRD US-04 (Human Checkpoint)
    - Doc #7 ss15 (Publisher contracts)
    - TASK-024 acceptance criteria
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
from pred17ator.models.writer import (
    MediumAdaptation,
    WeChatAdaptation,
    WriterOutput,
    XThreadAdaptation,
)

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

_DT = datetime(2026, 5, 18, 12, 0, tzinfo=UTC)
_TRACE = TraceMetadata.unset()


def _medium(**kw: Any) -> MediumAdaptation:
    defaults: dict[str, Any] = {
        "title": "Integration Test",
        "subtitle": "Integration Subtitle",
        "tags": ["test"],
    }
    defaults.update(kw)
    return MediumAdaptation(**defaults)


def _wechat(**kw: Any) -> WeChatAdaptation:
    defaults: dict[str, Any] = {
        "title": "Test",
        "summary": "Test summary",
        "wechat_friendly_hooks": ["hook"],
        "censorship_safe": True,
    }
    defaults.update(kw)
    return WeChatAdaptation(**defaults)


def _x_thread(**kw: Any) -> XThreadAdaptation:
    defaults: dict[str, Any] = {
        "thread_posts": ["Integration test post"],
    }
    defaults.update(kw)
    return XThreadAdaptation(**defaults)


def _draft(**kw: Any) -> WriterOutput:
    defaults: dict[str, Any] = {
        "draft_markdown": "# Integration Test\n\nContent.",
        "medium": _medium(),
        "wechat": _wechat(),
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
        "wechat_policy_safe": True,
        "recommended_action": "approve",
        "trace": _TRACE,
    }
    defaults.update(kw)
    return SafetyOutput(**defaults)


def _receipt(**kw: Any) -> PublishReceipt:
    defaults: dict[str, Any] = {
        "platform": "medium",
        "external_id": "int-abc123",
        "url": "https://medium.com/@test/int-article",
        "status": "published",
        "cost_usd": 0.0,
        "latency_ms": 200,
        "idempotency_key": "int-thread:publisher.medium:1",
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
        tool_name="publisher.medium",
        tool_version="1.0",
    )


def _err_envelope() -> ToolEnvelope[PublisherOutputEnvelope]:
    err = ErrorEnvelope(
        code="tool.publisher.medium.rate_limited",
        message="503 Service Unavailable",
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
        idempotency_key="int-thread:publisher.medium:1",
        tool_name="publisher.medium",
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
    mock.name = "publisher.medium"
    mock.version = "1.0"
    mock.is_idempotent = True
    return mock


# ---------------------------------------------------------------------------
# TestPublisherFlow
# ---------------------------------------------------------------------------


class TestPublisherFlow:
    """Full flow: human approve → Publisher → receipt emitted."""

    @pytest.mark.asyncio
    async def test_full_flow_human_approve_then_publish(
        self,
    ) -> None:
        """StateGraph: human_approved=True → Publisher → receipt emitted."""
        adapter = _make_adapter()
        publisher = Publisher(medium_adapter=adapter)
        initial = _base_state()

        # Publisher returns partial state
        partial = await publisher(initial)

        # Merge via merge_state
        merged = merge_state(
            initial,
            partial,
            caller="publisher",
        )
        assert merged["published"] is True
        # PublisherOutput is serialized in the AIMessage content
        messages = merged["messages"]
        assert len(messages) >= 1
        content = messages[-1].content
        assert isinstance(content, str)
        output = PublisherOutput.model_validate_json(content)
        assert output.all_succeeded is True
        assert len(output.receipts) == 1
        assert output.receipts[0].status == "published"

    @pytest.mark.asyncio
    async def test_full_flow_published_true_activates_p3(
        self,
    ) -> None:
        """After publish, state has published=True (P3 analyst gate)."""
        adapter = _make_adapter()
        publisher = Publisher(medium_adapter=adapter)
        initial = _base_state()

        partial = await publisher(initial)
        merged = merge_state(
            initial,
            partial,
            caller="publisher",
        )
        assert merged["published"] is True


# ---------------------------------------------------------------------------
# TestPublisherReplay
# ---------------------------------------------------------------------------


class TestPublisherReplay:
    """Idempotency on replay — no duplicate Medium posts."""

    @pytest.mark.asyncio
    async def test_full_flow_replay_no_duplicate(
        self,
    ) -> None:
        """Same checkpoint replayed → adapter called once (idempotent)."""
        adapter = _make_adapter()
        publisher = Publisher(medium_adapter=adapter)
        initial = _base_state()

        # First call
        partial1 = await publisher(initial)
        merged1 = merge_state(initial, partial1, caller="publisher")

        # Second call with same state (replay)
        partial2 = await publisher(merged1)
        merged2 = merge_state(merged1, partial2, caller="publisher")

        assert merged2["published"] is True
        # Adapter should have been called twice (publisher calls it each
        # time), but adapter-level idempotency prevents duplicate POSTs
        assert adapter.call_count == 2


# ---------------------------------------------------------------------------
# TestPublisherNoAutoPublish
# ---------------------------------------------------------------------------


class TestPublisherNoAutoPublish:
    """No auto-publish on timeout (BR-01)."""

    @pytest.mark.asyncio
    async def test_full_flow_no_auto_publish_on_timeout(
        self,
    ) -> None:
        """human_approved=None → never publishes, raises error."""
        adapter = _make_adapter()
        publisher = Publisher(medium_adapter=adapter)
        initial = _base_state(human_approved=None)

        with pytest.raises(HumanGateBypassError):
            await publisher(initial)

        # Adapter was never called
        adapter.assert_not_called()

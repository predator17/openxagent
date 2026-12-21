"""Unit tests for X-only Publisher agent (Audit H-10).

Verifies:
- Human gate enforcement (`human_approved=True` required, BR-01).
- Safety gate enforcement (`require_safety=True` default; rejects unsafe or missing).
- Safe `dry_run=True` default and `status="dry_run_ok"` receipt handling.
- Honest `CredentialsMissingError` surfacing (`status="failed"`, `published=None`).
- X-only `P-24.publisher.x_format` rendering and `thread_id`-scoped idempotency keys.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any
from unittest.mock import AsyncMock, MagicMock

from langchain_core.messages import AIMessage
import pytest

from pred17ator.agents.publisher import Publisher
from pred17ator.graph.state import DEFAULT_ITERATION_COUNT, GraphState
from pred17ator.models.base import CostBreakdown, TraceMetadata
from pred17ator.models.errors import (
    CredentialsMissingError,
    ErrorEnvelope,
    HumanGateBypassError,
)
from pred17ator.models.publisher import PublisherOutput, PublishReceipt
from pred17ator.models.safety import SafetyOutput
from pred17ator.models.tools import PublisherOutputEnvelope, ToolEnvelope
from pred17ator.models.writer import WriterOutput, XThreadAdaptation

_TRACE = TraceMetadata.unset()


def _draft(**kw: Any) -> WriterOutput:
    defaults: dict[str, Any] = {
        "draft_markdown": "# X Thread\n\nContent here.",
        "x_thread": XThreadAdaptation(thread_posts=["1/ Hook post for X", "2/ Takeaway"]),
        "confidence_score": 0.9,
        "sources": ["https://x.com/test"],
        "trace": _TRACE,
    }
    defaults.update(kw)
    return WriterOutput(**defaults)


def _safety(**kw: Any) -> SafetyOutput:
    defaults: dict[str, Any] = {
        "passed": True,
        "risk_score": 0.1,
        "flags": [],
        "recommended_action": "approve",
        "trace": _TRACE,
    }
    defaults.update(kw)
    return SafetyOutput(**defaults)


def _receipt(**kw: Any) -> PublishReceipt:
    defaults: dict[str, Any] = {
        "platform": "x",
        "external_id": "tweet-12345",
        "url": "https://x.com/i/web/status/tweet-12345",
        "status": "dry_run_ok",
        "cost_usd": 0.0,
        "latency_ms": 80,
        "idempotency_key": "thread-1:publisher.x:1",
        "trace": _TRACE,
    }
    defaults.update(kw)
    return PublishReceipt(**defaults)


def _envelope_ok(receipt: PublishReceipt | None = None) -> ToolEnvelope[PublisherOutputEnvelope]:
    r = receipt or _receipt()
    return ToolEnvelope[PublisherOutputEnvelope](
        ok=True,
        value=PublisherOutputEnvelope(receipt=r),
        error=None,
        attempts=1,
        cost=CostBreakdown(llm_usd=0.0, total_usd=0.0),
        latency_ms=80,
        idempotency_key=r.idempotency_key,
        tool_name="publisher.x",
        tool_version="1.0",
    )


def _envelope_err(
    idempotency_key: str = "thread-1:publisher.x:1",
) -> ToolEnvelope[PublisherOutputEnvelope]:
    err = ErrorEnvelope(
        code="tool.publisher.x.rate_limited",
        message="X API 429",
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
        latency_ms=500,
        idempotency_key=idempotency_key,
        tool_name="publisher.x",
        tool_version="1.0",
    )


def _base_state(**overrides: Any) -> GraphState:
    state: GraphState = {
        "messages": [],
        "user_demand": "Write about AI testing",
        "thread_id": "camp-42",
        "topic_proposal": None,
        "research_brief": None,
        "current_draft": _draft(),
        "visual_assets": None,
        "safety_report": _safety(),
        "human_approved": True,
        "dry_run": True,
        "published": None,
        "critic_history": [],
        "feedback_history": [],
        "draft_history": [],
        "routing_decision": None,
        "iteration_count": dict(DEFAULT_ITERATION_COUNT),
    }
    state.update(overrides)  # type: ignore[typeddict-item]
    return state


def _mock_adapter(envelope: ToolEnvelope[PublisherOutputEnvelope] | None = None) -> AsyncMock:
    mock = AsyncMock()
    mock.return_value = envelope or _envelope_ok()
    mock.name = "publisher.x"
    mock.version = "1.0"
    mock.is_idempotent = True
    return mock


def _mock_prompt_loader() -> MagicMock:
    loader = MagicMock()
    loader.render.return_value = MagicMock(
        messages=[
            MagicMock(role="system", content="Format for X"),
            MagicMock(role="user", content="Format this thread"),
        ],
    )
    return loader


class TestPublisherGates:
    @pytest.mark.asyncio
    async def test_rejects_without_human_approval(self) -> None:
        publisher = Publisher(x_adapter=_mock_adapter())
        for val in (None, False):
            with pytest.raises(HumanGateBypassError):
                await publisher(_base_state(human_approved=val))

    @pytest.mark.asyncio
    async def test_requires_safety_report_by_default(self) -> None:
        publisher = Publisher(x_adapter=_mock_adapter())
        result = await publisher(_base_state(safety_report=None))
        assert result["published"] is None

    @pytest.mark.asyncio
    async def test_blocks_unsafe_safety_report(self) -> None:
        publisher = Publisher(x_adapter=_mock_adapter())
        unsafe = SafetyOutput(
            passed=False,
            risk_score=0.9,
            recommended_action="block",
            trace=_TRACE,
        )
        result = await publisher(_base_state(safety_report=unsafe))
        assert result["published"] is None

    @pytest.mark.asyncio
    async def test_explicit_require_safety_false_allows_bypass(self) -> None:
        publisher = Publisher(x_adapter=_mock_adapter(), require_safety=False)
        result = await publisher(_base_state(safety_report=None))
        assert result["published"] is True


class TestPublisherXDispatch:
    @pytest.mark.asyncio
    async def test_publishes_x_dry_run_default(self) -> None:
        adapter = _mock_adapter()
        loader = _mock_prompt_loader()
        publisher = Publisher(x_adapter=adapter, prompt_loader=loader)
        result = await publisher(_base_state())
        assert result["published"] is True
        assert set(result.keys()) == {"published", "messages"}
        msg = result["messages"][0]
        assert isinstance(msg, AIMessage)
        assert isinstance(msg.content, str)
        output = PublisherOutput.model_validate_json(msg.content)
        assert output.all_succeeded is True
        assert output.receipts[0].platform == "x"
        assert output.receipts[0].status == "dry_run_ok"
        assert adapter.call_args.kwargs["idempotency_key"].startswith("camp-42:publisher.x:")
        assert adapter.call_args[0][0].request.dry_run is True
        assert loader.render.call_args[0][0] == "P-24.publisher.x_format"

    @pytest.mark.asyncio
    async def test_credentials_missing_error_surfaces_honest_failed_receipt_h10(self) -> None:
        """Audit H-10: CredentialsMissingError emits status='failed' receipt, published=None."""
        adapter = _mock_adapter()
        adapter.side_effect = CredentialsMissingError(
            ErrorEnvelope(
                code="tool.publisher.x.credentials_missing",
                message="X OAuth credentials not configured",
                severity="high",
                retryable=False,
                occurred_at=datetime.now(UTC),
            )
        )
        publisher = Publisher(x_adapter=adapter)
        result = await publisher(_base_state(dry_run=False))
        assert result["published"] is None
        output = PublisherOutput.model_validate_json(result["messages"][0].content)
        assert output.all_succeeded is False
        assert output.receipts[0].status == "failed"
        assert output.receipts[0].error is not None
        assert output.receipts[0].error.code == "tool.publisher.x.credentials_missing"

    @pytest.mark.asyncio
    async def test_adapter_error_envelope_sets_published_none(self) -> None:
        adapter = _mock_adapter(envelope=_envelope_err())
        result = await Publisher(x_adapter=adapter)(_base_state())
        assert result["published"] is None
        output = PublisherOutput.model_validate_json(result["messages"][0].content)
        assert output.all_succeeded is False
        assert output.receipts[0].status == "failed"

    @pytest.mark.asyncio
    async def test_no_draft_returns_error(self) -> None:
        result = await Publisher(x_adapter=_mock_adapter())(_base_state(current_draft=None))
        assert result["published"] is None
        assert "current_draft" not in result

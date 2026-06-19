"""Unit tests for Publisher agent — Medium Phase 1 (TASK-024).

Validates:
- TestPublisherGatekeeping: human gate enforcement (BR-01)
- TestPublisherSafetyGate: safety gate defence-in-depth
- TestPublisherHappyPath: successful publish with receipt
- TestPublisherFailurePath: adapter failure → published=None
- TestPublisherEdgeCases: no draft, wrong platform, etc.
- TestPublisherStateIntegration: state update keys, caller, messages
- TestPublisherCostTracking: cost_usd and latency_ms in receipts

References:
    - Doc #7 ss15 (PublishRequest, PublishReceipt, PublisherOutput)
    - Doc #9 CT-publisher-001 (safety gate)
    - PRD ssPublisher, ssError Handling
    - TASK-024 acceptance criteria
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any
from unittest.mock import AsyncMock, MagicMock

from langchain_core.messages import AIMessage
import pytest

from pred17ator.agents.publisher import (
    _SUPPORTED_PHASE1_PLATFORMS,
    Publisher,
)
from pred17ator.graph.state import DEFAULT_ITERATION_COUNT, GraphState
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
    """Build a valid MediumAdaptation with sensible defaults."""
    defaults: dict[str, Any] = {
        "title": "Test Article",
        "subtitle": "Test Subtitle",
        "tags": ["ai", "testing"],
    }
    defaults.update(kw)
    return MediumAdaptation(**defaults)


def _wechat(**kw: Any) -> WeChatAdaptation:
    """Build a valid WeChatAdaptation with sensible defaults."""
    defaults: dict[str, Any] = {
        "title": "Test",
        "summary": "Test summary",
        "wechat_friendly_hooks": ["hook"],
        "censorship_safe": True,
    }
    defaults.update(kw)
    return WeChatAdaptation(**defaults)


def _x_thread(**kw: Any) -> XThreadAdaptation:
    """Build a valid XThreadAdaptation with sensible defaults."""
    defaults: dict[str, Any] = {
        "thread_posts": ["Test post for X"],
    }
    defaults.update(kw)
    return XThreadAdaptation(**defaults)


def _draft(**kw: Any) -> WriterOutput:
    """Build a valid WriterOutput with sensible defaults."""
    defaults: dict[str, Any] = {
        "draft_markdown": "# Test Article\n\nContent here.",
        "medium": _medium(),
        "wechat": _wechat(),
        "x_thread": _x_thread(),
        "confidence_score": 0.9,
        "sources": ["https://example.com"],
        "trace": _TRACE,
    }
    defaults.update(kw)
    return WriterOutput(**defaults)


def _safety(**kw: Any) -> SafetyOutput:
    """Build a valid SafetyOutput (approved) with sensible defaults."""
    defaults: dict[str, Any] = {
        "passed": True,
        "risk_score": 0.1,
        "flags": [],
        "wechat_policy_safe": True,
        "recommended_action": "approve",
        "trace": _TRACE,
    }
    defaults.update(kw)
    return SafetyOutput(**defaults)


def _receipt(**kw: Any) -> PublishReceipt:
    """Build a valid PublishReceipt (published) with defaults."""
    defaults: dict[str, Any] = {
        "platform": "medium",
        "external_id": "abc123",
        "url": "https://medium.com/test",
        "status": "published",
        "cost_usd": 0.0,
        "latency_ms": 100,
        "idempotency_key": "thread-1:publisher.medium:1",
        "trace": _TRACE,
    }
    defaults.update(kw)
    return PublishReceipt(**defaults)


def _make_tool_envelope_ok(
    receipt: PublishReceipt | None = None,
) -> ToolEnvelope[PublisherOutputEnvelope]:
    """Build a successful ToolEnvelope wrapping a PublishReceipt."""
    r = receipt or _receipt()
    output = PublisherOutputEnvelope(receipt=r)
    return ToolEnvelope[PublisherOutputEnvelope](
        ok=True,
        value=output,
        error=None,
        attempts=1,
        cost=CostBreakdown(llm_usd=0.0, total_usd=0.0),
        latency_ms=100,
        idempotency_key=r.idempotency_key,
        tool_name="publisher.medium",
        tool_version="1.0",
    )


def _make_tool_envelope_err(
    idempotency_key: str = "thread-1:publisher.medium:1",
) -> ToolEnvelope[PublisherOutputEnvelope]:
    """Build a failed ToolEnvelope with ErrorEnvelope."""
    err = ErrorEnvelope(
        code="tool.publisher.medium.rate_limited",
        message="Medium API 503",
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
        idempotency_key=idempotency_key,
        tool_name="publisher.medium",
        tool_version="1.0",
    )


def _base_state(**overrides: Any) -> GraphState:
    """Build a minimal GraphState for Publisher tests."""
    state: GraphState = {
        "messages": [],
        "user_demand": "Write about AI testing",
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


def _make_mock_adapter(
    envelope: ToolEnvelope[PublisherOutputEnvelope] | None = None,
) -> AsyncMock:
    """Build a mock Medium adapter returning the given envelope."""
    mock = AsyncMock()
    if envelope is None:
        envelope = _make_tool_envelope_ok()
    mock.return_value = envelope
    # Attach protocol attributes
    mock.name = "publisher.medium"
    mock.version = "1.0"
    mock.is_idempotent = True
    return mock


def _make_mock_prompt_loader() -> MagicMock:
    """Build a mock PromptLoader with a render method."""
    loader = MagicMock()
    loader.render.return_value = MagicMock(
        messages=[
            MagicMock(role="system", content="Format for Medium"),
            MagicMock(role="user", content="Format this draft"),
        ],
    )
    return loader


# ---------------------------------------------------------------------------
# TestPublisherGatekeeping — BR-01: no auto-publish
# ---------------------------------------------------------------------------


class TestPublisherGatekeeping:
    """Human gate enforcement (BR-01)."""

    @pytest.mark.asyncio
    async def test_publisher_rejects_without_approval_none(
        self,
    ) -> None:
        """human_approved=None → raises HumanGateBypassError."""
        adapter = _make_mock_adapter()
        publisher = Publisher(medium_adapter=adapter)
        state = _base_state(human_approved=None)
        with pytest.raises(HumanGateBypassError):
            await publisher(state)

    @pytest.mark.asyncio
    async def test_publisher_rejects_without_approval_false(
        self,
    ) -> None:
        """human_approved=False → raises HumanGateBypassError."""
        adapter = _make_mock_adapter()
        publisher = Publisher(medium_adapter=adapter)
        state = _base_state(human_approved=False)
        with pytest.raises(HumanGateBypassError):
            await publisher(state)


# ---------------------------------------------------------------------------
# TestPublisherSafetyGate — defence-in-depth
# ---------------------------------------------------------------------------


class TestPublisherSafetyGate:
    """Safety gate enforcement via PublishRequest validator."""

    @pytest.mark.asyncio
    async def test_publisher_safety_gate_blocks_unsafe(
        self,
    ) -> None:
        """SafetyOutput with recommended_action='reject' → ValueError."""
        adapter = _make_mock_adapter()
        publisher = Publisher(medium_adapter=adapter)
        unsafe = SafetyOutput(
            passed=False,
            risk_score=0.9,
            flags=[],
            wechat_policy_safe=True,
            recommended_action="block",
            trace=_TRACE,
        )
        state = _base_state(safety_report=unsafe)
        # PublishRequest._safety_gate should raise ValueError
        result = await publisher(state)
        assert result.get("published") is None

    @pytest.mark.asyncio
    async def test_publisher_creates_synthetic_safety_output(
        self,
    ) -> None:
        """safety_report=None → synthetic SafetyOutput is created."""
        adapter = _make_mock_adapter()
        publisher = Publisher(medium_adapter=adapter)
        state = _base_state(safety_report=None)
        result = await publisher(state)
        # Should succeed — synthetic safety is auto-approved
        assert result.get("published") is True

    @pytest.mark.asyncio
    async def test_require_safety_blocks_when_missing(self) -> None:
        """require_safety=True + safety_report=None → refuse to publish (ADR-0027)."""
        adapter = _make_mock_adapter()
        publisher = Publisher(medium_adapter=adapter, require_safety=True)
        state = _base_state(safety_report=None)
        result = await publisher(state)
        # Must NOT publish when a real SafetyOutput is required but absent.
        assert result.get("published") is not True


# ---------------------------------------------------------------------------
# TestPublisherHappyPath — successful publish
# ---------------------------------------------------------------------------


class TestPublisherHappyPath:
    """Successful publish flow with all gates passed."""

    @pytest.mark.asyncio
    async def test_publisher_publishes_approved_draft(
        self,
    ) -> None:
        """human_approved=True + mocked adapter → all_succeeded=True."""
        adapter = _make_mock_adapter()
        publisher = Publisher(medium_adapter=adapter)
        state = _base_state()
        result = await publisher(state)
        msg = result["messages"][0]
        output = PublisherOutput.model_validate_json(msg.content)
        assert output.all_succeeded is True

    @pytest.mark.asyncio
    async def test_publisher_sets_published_true_on_success(
        self,
    ) -> None:
        """Successful publish → state contains published=True."""
        adapter = _make_mock_adapter()
        publisher = Publisher(medium_adapter=adapter)
        state = _base_state()
        result = await publisher(state)
        assert result.get("published") is True

    @pytest.mark.asyncio
    async def test_publisher_emits_receipt_with_idempotency_key(
        self,
    ) -> None:
        """Receipt contains idempotency_key matching make_idempotency_key()."""
        adapter = _make_mock_adapter()
        publisher = Publisher(medium_adapter=adapter)
        state = _base_state()
        result = await publisher(state)
        msg = result["messages"][0]
        output = PublisherOutput.model_validate_json(msg.content)
        receipt = output.receipts[0]
        assert receipt.idempotency_key
        # Key must follow "thread_id:stage:iteration" format
        assert ":" in receipt.idempotency_key
        parts = receipt.idempotency_key.split(":")
        assert len(parts) == 3
        assert "publisher.medium" in receipt.idempotency_key

    @pytest.mark.asyncio
    async def test_publisher_thread_id_scopes_idempotency_key(self) -> None:
        """BR-11/AT-105: a wired thread_id scopes the publish key (no cross-thread collisions)."""
        adapter = _make_mock_adapter()
        publisher = Publisher(medium_adapter=adapter, thread_id="campaign-42")
        state = _base_state()
        await publisher(state)
        # The idempotency key passed to the adapter must carry the real thread_id.
        passed_key = adapter.call_args.kwargs["idempotency_key"]
        assert passed_key.startswith("campaign-42:publisher.medium:")

    @pytest.mark.asyncio
    async def test_publisher_default_thread_id_when_unwired(self) -> None:
        """CI default: without a thread_id the legacy fallback is used (no crash)."""
        adapter = _make_mock_adapter()
        publisher = Publisher(medium_adapter=adapter)
        state = _base_state()
        await publisher(state)
        passed_key = adapter.call_args.kwargs["idempotency_key"]
        assert passed_key.startswith("default-thread:publisher.medium:")

    @pytest.mark.asyncio
    async def test_publisher_appends_message_to_state(
        self,
    ) -> None:
        """Publisher appends AIMessage to messages via state update."""
        adapter = _make_mock_adapter()
        publisher = Publisher(medium_adapter=adapter)
        state = _base_state()
        result = await publisher(state)
        messages = result.get("messages", [])
        assert len(messages) >= 1
        assert isinstance(messages[0], AIMessage)


# ---------------------------------------------------------------------------
# TestPublisherFailurePath
# ---------------------------------------------------------------------------


class TestPublisherFailurePath:
    """Adapter failure → published=None, error result."""

    @pytest.mark.asyncio
    async def test_publisher_sets_published_none_on_failure(
        self,
    ) -> None:
        """Failed publish → state contains published=None."""
        err_envelope = _make_tool_envelope_err()
        adapter = _make_mock_adapter(envelope=err_envelope)
        publisher = Publisher(medium_adapter=adapter)
        state = _base_state()
        result = await publisher(state)
        assert result.get("published") is None


# ---------------------------------------------------------------------------
# TestPublisherEdgeCases
# ---------------------------------------------------------------------------


class TestPublisherEdgeCases:
    """Edge cases: no draft, wrong platform, etc."""

    @pytest.mark.asyncio
    async def test_publisher_no_draft_raises(
        self,
    ) -> None:
        """current_draft=None → error result, published=None."""
        adapter = _make_mock_adapter()
        publisher = Publisher(medium_adapter=adapter)
        state = _base_state(current_draft=None)
        result = await publisher(state)
        assert result.get("published") is None
        assert "current_draft" not in result

    @pytest.mark.asyncio
    async def test_publisher_phase1_medium_only(
        self,
    ) -> None:
        """Phase 1 guard: only 'medium' is in _SUPPORTED_PHASE1_PLATFORMS."""
        assert frozenset({"medium"}) == _SUPPORTED_PHASE1_PLATFORMS
        # Verify the hardcoded platform is always in the supported set
        assert "medium" in _SUPPORTED_PHASE1_PLATFORMS

    @pytest.mark.asyncio
    async def test_publisher_error_result_no_current_draft_key(
        self,
    ) -> None:
        """_error_result must NOT contain 'current_draft' (Doc #7 ss5.1)."""
        adapter = _make_mock_adapter()
        publisher = Publisher(medium_adapter=adapter)
        state = _base_state(current_draft=None)
        result = await publisher(state)
        assert "current_draft" not in result
        assert result.get("published") is None

    def test_publisher_drafts_dir_wired_into_adapter(self, tmp_path) -> None:
        """FR-10.4: an explicit drafts_dir is forwarded to the Medium adapter."""
        drafts = tmp_path / "Drafts"
        publisher = Publisher(drafts_dir=str(drafts))
        # The default-constructed adapter must carry the resolved drafts_dir.
        assert publisher._adapter._drafts_dir == drafts

    def test_publisher_drafts_dir_defaults_from_settings(self, tmp_path, monkeypatch) -> None:
        """FR-10.4: without explicit drafts_dir, Publisher reads PRED17_PUBLISHER_DRAFTS_DIR."""
        from pred17ator.settings import get_settings

        get_settings.cache_clear()
        monkeypatch.setenv("PRED17_PUBLISHER_DRAFTS_DIR", str(tmp_path))
        try:
            publisher = Publisher()
            assert publisher._adapter._drafts_dir == tmp_path
        finally:
            get_settings.cache_clear()
            monkeypatch.delenv("PRED17_PUBLISHER_DRAFTS_DIR", raising=False)


# ---------------------------------------------------------------------------
# TestPublisherStateIntegration
# ---------------------------------------------------------------------------


class TestPublisherStateIntegration:
    """State update keys, async interface, prompt rendering."""

    @pytest.mark.asyncio
    async def test_publisher_async_call_interface(
        self,
    ) -> None:
        """await publisher(state) returns partial GraphState dict."""
        adapter = _make_mock_adapter()
        publisher = Publisher(medium_adapter=adapter)
        state = _base_state()
        result = await publisher(state)
        assert isinstance(result, dict)
        assert "published" in result

    @pytest.mark.asyncio
    async def test_publisher_uses_p24_prompt(
        self,
    ) -> None:
        """Publisher renders P-24 via PromptLoader before dispatch."""
        prompt_loader = _make_mock_prompt_loader()
        adapter = _make_mock_adapter()
        publisher = Publisher(
            medium_adapter=adapter,
            prompt_loader=prompt_loader,
        )
        state = _base_state()
        await publisher(state)
        # Verify prompt_loader.render was called with P-24 ID
        prompt_loader.render.assert_called_once()
        call_args = prompt_loader.render.call_args
        assert "P-24" in call_args[0][0] or "P-24" in str(
            call_args,
        )

    @pytest.mark.asyncio
    async def test_publisher_cost_tracking(
        self,
    ) -> None:
        """Receipt includes cost_usd >= 0 and latency_ms >= 0."""
        adapter = _make_mock_adapter()
        publisher = Publisher(medium_adapter=adapter)
        state = _base_state()
        result = await publisher(state)
        msg = result["messages"][0]
        output = PublisherOutput.model_validate_json(msg.content)
        for receipt in output.receipts:
            assert receipt.cost_usd >= 0.0
            assert receipt.latency_ms >= 0


# ---------------------------------------------------------------------------
# TestPublisherCallerCompliance
# ---------------------------------------------------------------------------


class TestPublisherCallerCompliance:
    """Verify BR-02 and return-key compliance."""

    @pytest.mark.asyncio
    async def test_publisher_return_keys_success(
        self,
    ) -> None:
        """Publisher returns only valid GraphState keys on success."""
        adapter = _make_mock_adapter()
        publisher = Publisher(medium_adapter=adapter)
        state = _base_state()
        result = await publisher(state)
        valid_keys = {
            "published",
            "messages",
        }
        for key in result:
            assert key in valid_keys, f"Unexpected key: {key}"

    @pytest.mark.asyncio
    async def test_publisher_return_keys_failure(
        self,
    ) -> None:
        """Publisher returns only valid GraphState keys on failure."""
        err_envelope = _make_tool_envelope_err()
        adapter = _make_mock_adapter(envelope=err_envelope)
        publisher = Publisher(medium_adapter=adapter)
        state = _base_state()
        result = await publisher(state)
        valid_keys = {
            "published",
            "messages",
        }
        for key in result:
            assert key in valid_keys, f"Unexpected key: {key}"

    @pytest.mark.asyncio
    async def test_publisher_return_keys_error(
        self,
    ) -> None:
        """Publisher returns only valid GraphState keys on error."""
        adapter = _make_mock_adapter()
        publisher = Publisher(medium_adapter=adapter)
        state = _base_state(current_draft=None)
        result = await publisher(state)
        valid_keys = {
            "published",
            "messages",
        }
        for key in result:
            assert key in valid_keys, f"Unexpected key: {key}"

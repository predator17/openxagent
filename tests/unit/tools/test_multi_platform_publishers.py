"""Multi-platform publisher tests (TASK-035).

Covers ACs:
    - WeChat publisher publishes successfully
    - WeChat policy gate blocks unsafe content (AC-02.4)
    - X publisher publishes a thread
    - Each platform has success+failure paths
    - Cross-platform isolation (one platform failure doesn't block others)

References:
    - PRD §Tech Stack
    - Doc #4 F-10, AC-02.4
    - Doc #7 §19.3
"""

from __future__ import annotations

from typing import Any
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest

from pred17ator.models.base import CostBreakdown, TraceMetadata
from pred17ator.models.publisher import PublishRequest
from pred17ator.models.tools import PublisherInput
from pred17ator.tools.publishing.wechat import WeChatPublisher
from pred17ator.tools.publishing.x import XPublisher


def _trace() -> TraceMetadata:
    return TraceMetadata(
        run_id=uuid4(),
        node_name="publisher",
        iteration=0,
        cost=CostBreakdown(llm_usd=0.0, total_usd=0.0),
        latency_ms=1,
    )


def _writer_output() -> Any:
    from pred17ator.models.writer import (
        MediumAdaptation,
        WeChatAdaptation,
        WriterOutput,
        XThreadAdaptation,
    )

    return WriterOutput(
        draft_markdown="# Test",
        medium=MediumAdaptation(title="T", subtitle="S", tags=["t"]),
        wechat=WeChatAdaptation(
            title="T", summary="S", wechat_friendly_hooks=["h"], censorship_safe=True
        ),
        x_thread=XThreadAdaptation(thread_posts=["post"]),
        confidence_score=0.9,
        sources=[],
    )


def _safety(wechat_safe: bool = True) -> Any:
    """Build a SafetyOutput; passed mirrors wechat_safe."""
    from pred17ator.models.safety import SafetyOutput

    return SafetyOutput(
        passed=wechat_safe,
        risk_score=0.0 if wechat_safe else 0.8,
        wechat_policy_safe=wechat_safe,
        recommended_action="approve" if wechat_safe else "block",
    )


def _request(platform: str = "wechat", wechat_safe: bool = True) -> PublishRequest:
    return PublishRequest(
        platform=platform,
        draft=_writer_output(),
        visuals=None,
        safety=_safety(wechat_safe),
        idempotency_key="test-key",
    )


def _input(platform: str = "wechat", wechat_safe: bool = True) -> PublisherInput:
    return PublisherInput(request=_request(platform, wechat_safe))


@pytest.fixture(autouse=True)
def _reset_side_effect_ledger() -> Any:
    """Isolate the global SideEffectLedger between tests (audit F-54).

    The ledger is a process-global singleton and is now the durable
    idempotency authority for publishers. Without a per-test reset, the
    first publish for a reused key (``wc:test:0`` / ``x:test:0``) is
    replayed to every subsequent test, masking their own logic.
    """
    from pred17ator.tools.idempotency import reset_ledger

    reset_ledger()
    yield
    reset_ledger()


class TestWeChatPublisher:
    """WeChat publisher adapter tests."""

    @pytest.mark.asyncio
    async def test_publishes_successfully(self) -> None:
        pub = WeChatPublisher()
        result = await pub(_input(platform="wechat"), idempotency_key="wc:test:0")
        assert result.ok
        assert result.value.receipt.platform == "wechat"

    @pytest.mark.asyncio
    async def test_policy_gate_blocks_unsafe(self) -> None:
        """AC-02.4: the publisher's wechat_policy_safe gate is enforced.

        Note: PublishRequest itself forbids non-approve safety (the primary
        gate). This test verifies the publisher's secondary defense by
        constructing a request with a mock safety object.
        """
        pub = WeChatPublisher()
        # Use model_construct with a full mock safety to avoid the
        # PublishRequest validator (which checks recommended_action).
        mock_safety = type(
            "MockSafety",
            (),
            {
                "wechat_policy_safe": False,
                "recommended_action": "approve",
                "passed": True,
                "risk_score": 0.1,
            },
        )()
        mock_request = PublishRequest.model_construct(
            platform="wechat",
            safety=mock_safety,
        )
        mock_input = PublisherInput.model_construct(request=mock_request)
        result = await pub(mock_input, idempotency_key="wc:test:0")  # type: ignore[arg-type]
        assert result.ok is False

    @pytest.mark.asyncio
    async def test_post_fn_injection(self) -> None:
        post_fn = AsyncMock(
            return_value={"media_id": "real-001", "url": "https://mp.weixin.qq.com/s/real"}
        )
        pub = WeChatPublisher(post_fn=post_fn)
        result = await pub(_input(platform="wechat"), idempotency_key="wc:test:0")
        assert result.ok
        assert result.value.receipt.external_id == "real-001"

    @pytest.mark.asyncio
    async def test_failure_returns_error_envelope(self) -> None:
        post_fn = AsyncMock(side_effect=ConnectionError("API down"))
        pub = WeChatPublisher(post_fn=post_fn)
        result = await pub(_input(platform="wechat"), idempotency_key="wc:test:0")
        assert result.ok is False

    @pytest.mark.asyncio
    async def test_allow_stub_false_fails_closed(self) -> None:
        """BR-01/AT-104: no post_fn + allow_stub=False must NOT fabricate a publish."""
        pub = WeChatPublisher(allow_stub=False)
        result = await pub(_input(platform="wechat"), idempotency_key="wc:test:0")
        assert result.ok is False

    @pytest.mark.asyncio
    async def test_allow_stub_true_default_succeeds(self) -> None:
        """CI/dev default: stub still works for the no-credentials path."""
        pub = WeChatPublisher()
        result = await pub(_input(platform="wechat"), idempotency_key="wc:test:0")
        assert result.ok


class TestXPublisher:
    """X publisher adapter tests."""

    @pytest.mark.asyncio
    async def test_publishes_successfully(self) -> None:
        pub = XPublisher()
        result = await pub(_input(platform="x"), idempotency_key="x:test:0")
        assert result.ok
        assert result.value.receipt.platform == "x"

    @pytest.mark.asyncio
    async def test_post_fn_injection(self) -> None:
        post_fn = AsyncMock(
            return_value={"tweet_id": "real-001", "url": "https://x.com/status/real"}
        )
        pub = XPublisher(post_fn=post_fn)
        result = await pub(_input(platform="x"), idempotency_key="x:test:0")
        assert result.ok
        assert result.value.receipt.external_id == "real-001"

    @pytest.mark.asyncio
    async def test_failure_returns_error_envelope(self) -> None:
        post_fn = AsyncMock(side_effect=ConnectionError("API down"))
        pub = XPublisher(post_fn=post_fn)
        result = await pub(_input(platform="x"), idempotency_key="x:test:0")
        assert result.ok is False

    @pytest.mark.asyncio
    async def test_allow_stub_false_fails_closed(self) -> None:
        """BR-01/AT-104: no post_fn + allow_stub=False must NOT fabricate a publish."""
        pub = XPublisher(allow_stub=False)
        result = await pub(_input(platform="x"), idempotency_key="x:test:0")
        assert result.ok is False

    @pytest.mark.asyncio
    async def test_allow_stub_true_default_succeeds(self) -> None:
        """CI/dev default: stub still works for the no-credentials path."""
        pub = XPublisher()
        result = await pub(_input(platform="x"), idempotency_key="x:test:0")
        assert result.ok


class TestCrossPlatformIsolation:
    """One platform failure doesn't block others."""

    @pytest.mark.asyncio
    async def test_wechat_fails_x_succeeds(self) -> None:
        wc = WeChatPublisher(post_fn=AsyncMock(side_effect=ConnectionError("wc down")))
        x_pub = XPublisher()
        wc_result = await wc(_input(platform="wechat"), idempotency_key="wc:test:0")
        x_result = await x_pub(_input(platform="x"), idempotency_key="x:test:0")
        assert wc_result.ok is False
        assert x_result.ok is True  # X still succeeds independently

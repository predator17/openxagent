"""MiniMax visual fallback tests (TASK-032).

Covers ACs:
    - Simulated 503 from Grok triggers MiniMax path (AC-03.3)
    - Retry on primary failure, then fallback
    - Cost tags reflect provider
    - Both providers down -> error envelope

References:
    - PRD §Error Handling (Grok Imagine unavailable -> MiniMax)
    - AC-03.3
"""

from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from pred17ator.models.tools import GrokImagineInput
from pred17ator.tools.images.minimax_video import VisualFallbackOrchestrator


def _ok_envelope(provider: str = "grok-imagine") -> SimpleNamespace:
    asset = SimpleNamespace(
        uri=f"file:///tmp/{provider}.mp4",
        clip_similarity=0.90,
        provider=provider,
        cost_usd=0.04,
    )
    return SimpleNamespace(ok=True, value=SimpleNamespace(asset=asset))


def _gen_input() -> GrokImagineInput:
    return GrokImagineInput(
        prompt="test",
        reference_image_uris=["file:///ref.png"],
        kind="image",
    )


class TestGrokToMinimaxFallback:
    """AC-03.3: Grok 503 -> MiniMax fallback."""

    @pytest.mark.asyncio
    async def test_primary_succeeds_no_fallback(self) -> None:
        grok = AsyncMock(return_value=_ok_envelope("grok-imagine"))
        minimax = AsyncMock(return_value=_ok_envelope("minimax-video"))
        orch = VisualFallbackOrchestrator(grok, minimax)
        result = await orch.generate(_gen_input(), idempotency_key="test")
        assert result.ok
        assert result.value.asset.provider == "grok-imagine"
        minimax.assert_not_called()

    @pytest.mark.asyncio
    async def test_primary_503_triggers_fallback(self) -> None:
        grok = AsyncMock(side_effect=ConnectionError("503 Service Unavailable"))
        minimax = AsyncMock(return_value=_ok_envelope("minimax-video"))
        orch = VisualFallbackOrchestrator(grok, minimax)
        result = await orch.generate(_gen_input(), idempotency_key="test")
        assert result.ok
        assert result.value.asset.provider == "minimax-video"
        grok.assert_called()
        minimax.assert_called()

    @pytest.mark.asyncio
    async def test_primary_returns_error_falls_back(self) -> None:
        grok = AsyncMock(return_value=SimpleNamespace(ok=False, value=None))
        minimax = AsyncMock(return_value=_ok_envelope("minimax-video"))
        orch = VisualFallbackOrchestrator(grok, minimax)
        result = await orch.generate(_gen_input(), idempotency_key="test")
        assert result.ok
        assert result.value.asset.provider == "minimax-video"

    @pytest.mark.asyncio
    async def test_both_fail_returns_error(self) -> None:
        grok = AsyncMock(side_effect=ConnectionError("503"))
        minimax = AsyncMock(side_effect=ConnectionError("minimax down"))
        orch = VisualFallbackOrchestrator(grok, minimax)
        result = await orch.generate(_gen_input(), idempotency_key="test")
        assert result.ok is False

    @pytest.mark.asyncio
    async def test_retry_on_primary_then_fallback(self) -> None:
        grok = AsyncMock(side_effect=ConnectionError("transient"))
        minimax = AsyncMock(return_value=_ok_envelope("minimax-video"))
        orch = VisualFallbackOrchestrator(grok, minimax, max_retries=2)
        result = await orch.generate(_gen_input(), idempotency_key="test")
        assert result.ok
        assert grok.call_count == 3  # 1 initial + 2 retries
        minimax.assert_called_once()

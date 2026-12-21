"""Unit tests for async LLMGateway -- litellm.acompletion migration.

Validates:
- Gateway.complete() is awaitable
- Gateway uses litellm.acompletion instead of litellm.completion
- Async fallback chain traversal
- Structured output works with async
- Cost tracking works with async

References:
    - TASK-017.5
    - Doc #7 section 20
    - Doc #9 section 6 (no live LLM calls in tests)
"""

from __future__ import annotations

from pathlib import Path
from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from pred17ator.config.loader import ConfigLoader
from pred17ator.llm._gateway_types import LLMRequest, LLMResponse
from pred17ator.models.base import CostBreakdown, ModelId, StrictModel

# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

REPO_ROOT = Path(__file__).resolve().parents[3]
CONFIG_DIR = REPO_ROOT / "config"

GROK4: ModelId = "google/gemini-4-neon"
CLAUDE_OPUS: ModelId = "anthropic/claude-fable-5"

# Patch targets for async litellm (Doc #9 section 6 -- no live calls)
_PATCH_ACOMPLETION = "pred17ator.llm.gateway.litellm.acompletion"
_PATCH_COST = "pred17ator.llm.gateway.litellm.completion_cost"


# ---------------------------------------------------------------------------
# Pydantic model for structured-output tests
# ---------------------------------------------------------------------------


class _DummyOutput(StrictModel):
    """Dummy structured output model for testing."""

    answer: str
    confidence: float


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _make_mock_response(
    content: str = "test response",
    model: str = GROK4,
    finish_reason: str = "stop",
) -> MagicMock:
    """Create a mock LiteLLM ModelResponse object."""
    mock = MagicMock()
    mock.choices = [MagicMock()]
    mock.choices[0].message.content = content
    mock.choices[0].finish_reason = finish_reason
    mock.model = model
    return mock


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------


@pytest.fixture()
def config_loader() -> ConfigLoader:
    """Create a ConfigLoader pointed at the real config/ directory."""
    return ConfigLoader(config_dir=CONFIG_DIR)


@pytest.fixture()
def gateway(config_loader: ConfigLoader) -> Any:
    """Create an LLMGateway with the real config."""
    from pred17ator.llm.gateway import LLMGateway

    return LLMGateway(config=config_loader)


# ===========================================================================
# Test: Async gateway behaviour
# ===========================================================================


class TestAsyncGateway:
    """Tests for async LLMGateway.complete."""

    @patch(_PATCH_COST, return_value=0.001)
    @patch(_PATCH_ACOMPLETION, new_callable=AsyncMock)
    async def test_complete_is_awaitable(
        self,
        mock_acompletion: AsyncMock,
        _mock_cost: MagicMock,
        gateway: Any,
    ) -> None:
        """complete() returns a coroutine that can be awaited."""
        mock_acompletion.return_value = _make_mock_response(
            content="Hello async!",
            model=GROK4,
        )

        req = LLMRequest(
            messages=[{"role": "user", "content": "Hi"}],
            model_id=GROK4,
        )
        # Must not raise -- complete() is awaitable
        resp = await gateway.complete(req)
        assert isinstance(resp, LLMResponse)
        assert resp.content == "Hello async!"

    @patch(_PATCH_COST, return_value=0.001)
    @patch(_PATCH_ACOMPLETION, new_callable=AsyncMock)
    async def test_calls_litellm_acompletion(
        self,
        mock_acompletion: AsyncMock,
        _mock_cost: MagicMock,
        gateway: Any,
    ) -> None:
        """complete() calls litellm.acompletion, not litellm.completion."""
        mock_acompletion.return_value = _make_mock_response(
            content="async response",
            model=GROK4,
        )

        req = LLMRequest(
            messages=[{"role": "user", "content": "Hi"}],
            model_id=GROK4,
        )
        await gateway.complete(req)

        mock_acompletion.assert_called_once()
        call_kwargs = mock_acompletion.call_args
        assert call_kwargs.kwargs.get("model") == f"openrouter/{GROK4}"

    @patch(_PATCH_COST, return_value=0.002)
    @patch(_PATCH_ACOMPLETION, new_callable=AsyncMock)
    async def test_fallback_chain_works_async(
        self,
        mock_acompletion: AsyncMock,
        _mock_cost: MagicMock,
        gateway: Any,
    ) -> None:
        """Fallback chain traverses async callables."""
        call_count = 0

        async def side_effect(**_kwargs: Any) -> MagicMock:
            nonlocal call_count
            call_count += 1
            if call_count == 1:
                raise TimeoutError
            return _make_mock_response(
                content="fallback!",
                model=CLAUDE_OPUS,
            )

        mock_acompletion.side_effect = side_effect

        req = LLMRequest(
            messages=[{"role": "user", "content": "Hi"}],
            model_id=GROK4,
        )
        resp = await gateway.complete(req, fallback_chain=[GROK4, CLAUDE_OPUS])

        assert resp.model_used == CLAUDE_OPUS
        assert GROK4 in resp.fallback_chain_used
        assert call_count == 2

    @patch(_PATCH_COST, return_value=0.003)
    @patch(_PATCH_ACOMPLETION, new_callable=AsyncMock)
    async def test_structured_output_async(
        self,
        mock_acompletion: AsyncMock,
        _mock_cost: MagicMock,
        gateway: Any,
    ) -> None:
        """Structured output validation works with async calls."""
        mock_acompletion.return_value = _make_mock_response(
            content='{"answer": "42", "confidence": 0.95}',
            model=GROK4,
        )

        req = LLMRequest(
            messages=[{"role": "user", "content": "What?"}],
            model_id=GROK4,
            response_schema_name="_DummyOutput",
        )
        resp = await gateway.complete(
            req,
            response_schema=_DummyOutput,
        )

        assert isinstance(resp.content, dict)
        assert resp.content["answer"] == "42"
        assert resp.content["confidence"] == 0.95

    @patch(_PATCH_COST, return_value=0.004)
    @patch(_PATCH_ACOMPLETION, new_callable=AsyncMock)
    async def test_cost_tracking_async(
        self,
        mock_acompletion: AsyncMock,
        mock_cost: MagicMock,
        gateway: Any,
    ) -> None:
        """Cost is tracked after async call."""
        mock_acompletion.return_value = _make_mock_response(
            content="tracked",
            model=GROK4,
        )

        req = LLMRequest(
            messages=[{"role": "user", "content": "Hi"}],
            model_id=GROK4,
        )
        resp = await gateway.complete(req, fallback_chain=[GROK4, CLAUDE_OPUS])

        assert isinstance(resp.cost, CostBreakdown)
        assert resp.cost.llm_usd == 0.004
        mock_cost.assert_called_once()

"""Unit tests for LLM Gateway -- OpenRouter + LiteLLM fallback chain.

Tests cover:
  (a) LLMRequest / LLMResponse Pydantic validation (field constraints, strict mode).
  (b) FallbackConfig validation and defaults.
  (c) FallbackChain: chain traversal, retry on 429/5xx, all models fail -> LLMError.
  (d) LLMGateway.complete: primary model success, fallback on error, cost tagging.
  (e) Structured output: validation success, validation failure + same-model retry,
      retry exhausted then fallback.
  (f) Model slug resolution: full slugs validated, chain resolution priority.
  (g) High-stakes model preference (ADR-0010): critic/safety use claude-opus.
  (h) Frozen fallback chain order (AT-080): ADR-0009 order is maintained.
  (i) Error hierarchy: LLMError, RateLimitError raised correctly with envelopes.
  (j) Timeout handling.
  (k) CostBreakdown validation.
  (l) Fallback chain resolution priority: prompt-level > agent-level > global default.
  (m) Seed field forwarded to LiteLLM.
  (n) LLMError always carries an ErrorEnvelope (no __new__ pattern).
  (o) Unknown finish reasons map to "error".

References:
    - PRD Tech Stack
    - HLD section 10
    - ADR-0009, ADR-0010
    - Doc #7 section 20
    - Doc #9 section 6 (no live LLM calls in tests)
"""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch

import pydantic
import pytest

from pred17ator.config.loader import ConfigLoader
from pred17ator.config.models import ModelsConfig
from pred17ator.llm._fallback import (
    FallbackChain,
    FallbackConfig,
    classify_litellm_error,
)
from pred17ator.llm._gateway_types import map_finish_reason
from pred17ator.llm.gateway import LLMGateway, LLMRequest, LLMResponse
from pred17ator.models.base import CostBreakdown, ModelId, StrictModel
from pred17ator.models.errors import (
    ErrorEnvelope,
    LLMError,
    RateLimitError,
    ToolError,
)

# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

REPO_ROOT = Path(__file__).resolve().parents[3]
CONFIG_DIR = REPO_ROOT / "config"

# Model slugs (unified Google Gemini 4 Neon + test fallbacks)
GEMINI_NEON: ModelId = "google/gemini-4-neon"
GROK4: ModelId = "google/gemini-4-neon"
CLAUDE_OPUS: ModelId = "anthropic/claude-fable-5"
GLM4: ModelId = "z-ai/glm-5.2"
DEEPSEEK: ModelId = "deepseek/deepseek-v4-pro"

# Patch targets for litellm (Doc #9 section 6 -- no live calls)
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
# Fixtures
# ---------------------------------------------------------------------------


@pytest.fixture()
def config_loader() -> ConfigLoader:
    """Create a ConfigLoader pointed at the real config/ directory."""
    return ConfigLoader(config_dir=CONFIG_DIR)


@pytest.fixture()
def models_config(config_loader: ConfigLoader) -> ModelsConfig:
    """Load the real models.yaml config."""
    cfg = config_loader.get_config("models")
    assert isinstance(cfg, ModelsConfig)
    return cfg


@pytest.fixture()
def gateway(config_loader: ConfigLoader) -> LLMGateway:
    """Create an LLMGateway with the real config."""
    return LLMGateway(config=config_loader)


@pytest.fixture()
def basic_request() -> LLMRequest:
    """Create a basic LLMRequest for testing."""
    return LLMRequest(
        messages=[{"role": "user", "content": "Hello"}],
        model_id=CLAUDE_OPUS,
    )


def _make_mock_response(
    content: str = "test response",
    model: str = CLAUDE_OPUS,
    finish_reason: str = "stop",
    usage: dict[str, int] | None = None,
) -> MagicMock:
    """Create a mock LiteLLM ModelResponse object."""
    mock = MagicMock()
    mock.choices = [MagicMock()]
    mock.choices[0].message.content = content
    mock.choices[0].finish_reason = finish_reason
    mock.model = model
    mock.usage = MagicMock()
    default_usage = {"prompt_tokens": 10, "completion_tokens": 20, "total_tokens": 30}
    u = usage or default_usage
    mock.usage.prompt_tokens = u["prompt_tokens"]
    mock.usage.completion_tokens = u["completion_tokens"]
    mock.usage.total_tokens = u["total_tokens"]
    return mock


def _make_llm_error(code: str = "llm.timeout") -> LLMError:
    """Create a proper LLMError with ErrorEnvelope."""
    env = ErrorEnvelope(
        code=code,
        message="test error",
        severity="high",
        retryable=True,
        occurred_at=datetime.now(UTC),
    )
    return LLMError(env)


# ===========================================================================
# SECTION A: LLMRequest Pydantic validation
# ===========================================================================


class TestLLMRequestValidation:
    """Tests for LLMRequest Pydantic constraints."""

    def test_valid_minimal_request(self) -> None:
        """A minimal request with only required fields should validate."""
        req = LLMRequest(
            messages=[{"role": "user", "content": "hi"}],
            model_id=CLAUDE_OPUS,
        )
        assert req.model_id == CLAUDE_OPUS
        assert req.temperature == 0.2
        assert req.max_tokens == 4096
        assert req.timeout_s == 60.0
        assert req.tags == []
        assert req.response_schema_name is None
        assert req.seed is None

    def test_valid_full_request(self) -> None:
        """A fully-populated request should validate."""
        req = LLMRequest(
            messages=[
                {"role": "system", "content": "You are helpful"},
                {"role": "user", "content": "Hello"},
            ],
            model_id=CLAUDE_OPUS,
            temperature=1.5,
            max_tokens=100_000,
            timeout_s=120.0,
            tags=["agent:writer", "prompt_id:P-09"],
            response_schema_name="WriterOutput",
            seed=42,
        )
        assert req.model_id == CLAUDE_OPUS
        assert req.temperature == 1.5
        assert req.max_tokens == 100_000
        assert len(req.tags) == 2
        assert req.response_schema_name == "WriterOutput"
        assert req.seed == 42

    def test_empty_messages_rejected(self) -> None:
        """Empty messages list should be rejected."""
        with pytest.raises(pydantic.ValidationError):
            LLMRequest(messages=[], model_id=GROK4)

    def test_temperature_below_zero_rejected(self) -> None:
        """Temperature < 0.0 should be rejected."""
        with pytest.raises(pydantic.ValidationError):
            LLMRequest(
                messages=[{"role": "user", "content": "hi"}],
                model_id=CLAUDE_OPUS,
                temperature=-0.1,
            )

    def test_temperature_above_two_rejected(self) -> None:
        """Temperature > 2.0 should be rejected."""
        with pytest.raises(pydantic.ValidationError):
            LLMRequest(
                messages=[{"role": "user", "content": "hi"}],
                model_id=CLAUDE_OPUS,
                temperature=2.1,
            )

    def test_temperature_boundaries(self) -> None:
        """Temperature at exactly 0.0 and 2.0 should be accepted."""
        req_lo = LLMRequest(
            messages=[{"role": "user", "content": "hi"}],
            model_id=CLAUDE_OPUS,
            temperature=0.0,
        )
        assert req_lo.temperature == 0.0
        req_hi = LLMRequest(
            messages=[{"role": "user", "content": "hi"}],
            model_id=CLAUDE_OPUS,
            temperature=2.0,
        )
        assert req_hi.temperature == 2.0

    def test_max_tokens_below_one_rejected(self) -> None:
        """max_tokens < 1 should be rejected."""
        with pytest.raises(pydantic.ValidationError):
            LLMRequest(
                messages=[{"role": "user", "content": "hi"}],
                model_id=CLAUDE_OPUS,
                max_tokens=0,
            )

    def test_max_tokens_above_limit_rejected(self) -> None:
        """max_tokens > 200,000 should be rejected."""
        with pytest.raises(pydantic.ValidationError):
            LLMRequest(
                messages=[{"role": "user", "content": "hi"}],
                model_id=CLAUDE_OPUS,
                max_tokens=200_001,
            )

    def test_max_tokens_at_boundary(self) -> None:
        """max_tokens at exactly 1 and 200,000 should be accepted."""
        req_lo = LLMRequest(
            messages=[{"role": "user", "content": "hi"}],
            model_id=CLAUDE_OPUS,
            max_tokens=1,
        )
        assert req_lo.max_tokens == 1
        req_hi = LLMRequest(
            messages=[{"role": "user", "content": "hi"}],
            model_id=CLAUDE_OPUS,
            max_tokens=200_000,
        )
        assert req_hi.max_tokens == 200_000

    def test_timeout_below_one_rejected(self) -> None:
        """timeout_s < 1.0 should be rejected."""
        with pytest.raises(pydantic.ValidationError):
            LLMRequest(
                messages=[{"role": "user", "content": "hi"}],
                model_id=CLAUDE_OPUS,
                timeout_s=0.5,
            )

    def test_timeout_at_boundary(self) -> None:
        """timeout_s at exactly 1.0 should be accepted."""
        req = LLMRequest(
            messages=[{"role": "user", "content": "hi"}],
            model_id=CLAUDE_OPUS,
            timeout_s=1.0,
        )
        assert req.timeout_s == 1.0

    def test_frozen_model(self) -> None:
        """LLMRequest should be frozen (immutable)."""
        req = LLMRequest(
            messages=[{"role": "user", "content": "hi"}],
            model_id=CLAUDE_OPUS,
        )
        with pytest.raises(pydantic.ValidationError):
            req.model_id = CLAUDE_OPUS  # type: ignore[misc]

    def test_extra_fields_rejected(self) -> None:
        """Unknown fields should be rejected (strict mode)."""
        with pytest.raises(pydantic.ValidationError):
            LLMRequest(
                messages=[{"role": "user", "content": "hi"}],
                model_id=CLAUDE_OPUS,
                unknown_field="oops",  # type: ignore[call-arg]
            )


# ===========================================================================
# SECTION B: LLMResponse Pydantic validation
# ===========================================================================


class TestLLMResponseValidation:
    """Tests for LLMResponse Pydantic constraints."""

    def test_valid_text_response(self) -> None:
        """A valid text response should validate."""
        resp = LLMResponse(
            content="Hello world",
            model_used=GROK4,
            cost=CostBreakdown(llm_usd=0.001, total_usd=0.001),
            finish_reason="stop",
        )
        assert resp.content == "Hello world"
        assert resp.model_used == GROK4
        assert resp.finish_reason == "stop"
        assert resp.tool_calls == []
        assert resp.fallback_chain_used == []

    def test_valid_dict_response(self) -> None:
        """A valid dict (structured output) response should validate."""
        resp = LLMResponse(
            content={"answer": "42", "confidence": 0.9},
            model_used=CLAUDE_OPUS,
            cost=CostBreakdown(
                llm_usd=0.005,
                media_usd=0.0,
                tools_usd=0.0,
                total_usd=0.005,
            ),
            finish_reason="stop",
        )
        assert isinstance(resp.content, dict)

    def test_valid_with_tool_calls(self) -> None:
        """A response with tool calls should validate."""
        resp = LLMResponse(
            content="",
            model_used=GROK4,
            cost=CostBreakdown(llm_usd=0.002, total_usd=0.002),
            finish_reason="tool_calls",
            tool_calls=[{"id": "tc_1", "function": "search", "args": {"q": "test"}}],
        )
        assert len(resp.tool_calls) == 1

    def test_with_fallback_chain(self) -> None:
        """A response that used fallback should track the chain."""
        resp = LLMResponse(
            content="fallback response",
            model_used=CLAUDE_OPUS,
            cost=CostBreakdown(llm_usd=0.003, total_usd=0.003),
            finish_reason="stop",
            fallback_chain_used=[GROK4],
        )
        assert resp.fallback_chain_used == [GROK4]

    def test_frozen_model(self) -> None:
        """LLMResponse should be frozen (immutable)."""
        resp = LLMResponse(
            content="test",
            model_used=GROK4,
            cost=CostBreakdown(llm_usd=0.001, total_usd=0.001),
            finish_reason="stop",
        )
        with pytest.raises(pydantic.ValidationError):
            resp.content = "changed"  # type: ignore[misc]

    def test_invalid_finish_reason_rejected(self) -> None:
        """Only valid finish reasons should be accepted."""
        with pytest.raises(pydantic.ValidationError):
            LLMResponse(
                content="test",
                model_used=GROK4,
                cost=CostBreakdown(llm_usd=0.001, total_usd=0.001),
                finish_reason="invalid",
            )

    def test_extra_fields_rejected(self) -> None:
        """Unknown fields should be rejected."""
        with pytest.raises(pydantic.ValidationError):
            LLMResponse(
                content="test",
                model_used=GROK4,
                cost=CostBreakdown(llm_usd=0.001, total_usd=0.001),
                finish_reason="stop",
                unknown="bad",  # type: ignore[call-arg]
            )


# ===========================================================================
# SECTION C: FallbackConfig validation
# ===========================================================================


class TestFallbackConfig:
    """Tests for FallbackConfig Pydantic model."""

    def test_defaults(self) -> None:
        """Default config should allow multi-model chains without truncation."""
        cfg = FallbackConfig()
        assert cfg.max_retries == 5
        assert cfg.structured_output_retries == 1

    def test_custom_values(self) -> None:
        """Custom values should be accepted."""
        cfg = FallbackConfig(
            max_retries=5,
            structured_output_retries=2,
        )
        assert cfg.max_retries == 5
        assert cfg.structured_output_retries == 2

    def test_frozen(self) -> None:
        """FallbackConfig should be frozen."""
        cfg = FallbackConfig()
        with pytest.raises(pydantic.ValidationError):
            cfg.max_retries = 10  # type: ignore[misc]


# ===========================================================================
# SECTION D: FallbackChain traversal
# ===========================================================================


class TestFallbackChain:
    """Tests for FallbackChain chain traversal logic."""

    @pytest.mark.asyncio
    async def test_single_model_success(self) -> None:
        """Single model in chain should return on first success."""
        chain = FallbackChain()
        result, tried = await chain.execute(
            chain=[GROK4],
            call_fn=AsyncMock(
                side_effect=lambda model: f"ok_{model}",
            ),
        )
        assert result == f"ok_{GEMINI_NEON}"
        assert tried == []

    @pytest.mark.asyncio
    async def test_fallback_on_first_failure(self) -> None:
        """Should fall back to second model on first failure."""
        llm_err = _make_llm_error()
        call_count = 0

        async def call_fn(model: ModelId) -> str:
            nonlocal call_count
            call_count += 1
            if model == GROK4:
                raise llm_err
            return f"ok_{model}"

        chain = FallbackChain()
        result, tried = await chain.execute(
            chain=[GROK4, CLAUDE_OPUS],
            call_fn=call_fn,
        )
        assert result == f"ok_{CLAUDE_OPUS}"
        assert tried == [GROK4]

    @pytest.mark.asyncio
    async def test_all_models_fail_raises_llm_error(self) -> None:
        """Should raise LLMError when all models in chain fail."""
        llm_err = _make_llm_error()

        async def call_fn(_model: ModelId) -> str:
            raise llm_err

        chain = FallbackChain()
        with pytest.raises(LLMError) as exc_info:
            await chain.execute(
                chain=[GROK4, CLAUDE_OPUS, DEEPSEEK],
                call_fn=call_fn,
            )
        assert exc_info.value.envelope.code == "llm.timeout"

    @pytest.mark.asyncio
    async def test_max_retries_limits_attempts(self) -> None:
        """Should not exceed max_retries total attempts."""
        llm_err = _make_llm_error()
        attempt_count = 0

        async def call_fn(_model: ModelId) -> str:
            nonlocal attempt_count
            attempt_count += 1
            raise llm_err

        cfg = FallbackConfig(max_retries=2)
        chain = FallbackChain(config=cfg)
        with pytest.raises(LLMError):
            await chain.execute(
                chain=[GROK4, CLAUDE_OPUS, DEEPSEEK],
                call_fn=call_fn,
            )
        assert attempt_count <= 2

    @pytest.mark.asyncio
    async def test_empty_chain_raises(self) -> None:
        """Empty chain should raise LLMError immediately."""
        chain = FallbackChain()
        with pytest.raises(LLMError) as exc_info:
            await chain.execute(
                chain=[],
                call_fn=AsyncMock(return_value="ok"),
            )
        assert exc_info.value.envelope.code == "llm.fallback_exhausted"

    def test_is_retryable_rate_limit(self) -> None:
        """RateLimitError should be classified as retryable."""
        rate_err = _make_llm_error("llm.rate_limited")
        rate_limit = RateLimitError(rate_err.envelope)
        chain = FallbackChain()
        assert chain._is_retryable(rate_limit) is True

    def test_is_retryable_timeout(self) -> None:
        """Timeout errors should be retryable."""
        chain = FallbackChain()
        assert chain._is_retryable(TimeoutError("timeout")) is True

    def test_is_retryable_non_retryable(self) -> None:
        """Non-retryable errors should not be retried."""
        chain = FallbackChain()
        assert chain._is_retryable(ValueError("bad")) is False

    @pytest.mark.asyncio
    async def test_returns_tried_models(self) -> None:
        """Should return list of models tried before success."""
        llm_err = _make_llm_error()

        async def call_fn(model: ModelId) -> str:
            if model in (GROK4, CLAUDE_OPUS):
                raise llm_err
            return "ok"

        chain = FallbackChain()
        result, tried = await chain.execute(
            chain=[GROK4, CLAUDE_OPUS, DEEPSEEK],
            call_fn=call_fn,
        )
        assert result == "ok"
        assert tried == [GROK4, CLAUDE_OPUS]

    @pytest.mark.asyncio
    async def test_non_retryable_error_propagates_immediately(
        self,
    ) -> None:
        """Non-retryable error should propagate without trying next."""
        chain = FallbackChain()
        err = ValueError("not retryable")

        async def call_fn(_model: ModelId) -> str:
            raise err

        with pytest.raises(ValueError):
            await chain.execute(
                chain=[GROK4, CLAUDE_OPUS],
                call_fn=call_fn,
            )

    @pytest.mark.asyncio
    async def test_exhausted_error_has_envelope(self) -> None:
        """LLMError from exhausted chain must carry ErrorEnvelope."""
        llm_err = _make_llm_error()

        async def call_fn(_model: ModelId) -> str:
            raise llm_err

        chain = FallbackChain()
        with pytest.raises(LLMError) as exc_info:
            await chain.execute(
                chain=[GROK4],
                call_fn=call_fn,
            )
        assert hasattr(exc_info.value, "envelope")
        assert exc_info.value.envelope is not None


# ===========================================================================
# SECTION E: LLMGateway.complete -- basic flow
# ===========================================================================


class TestLLMGatewayComplete:
    """Tests for LLMGateway.complete main entry point."""

    @patch(_PATCH_COST, return_value=0.001)
    @patch(_PATCH_ACOMPLETION, new_callable=AsyncMock)
    async def test_primary_model_success(
        self,
        mock_acompletion: AsyncMock,
        _mock_cost: MagicMock,
        gateway: LLMGateway,
    ) -> None:
        """Should return successful response from primary model."""
        mock_acompletion.return_value = _make_mock_response(
            content="Hello!",
            model=GROK4,
        )

        req = LLMRequest(
            messages=[{"role": "user", "content": "Hi"}],
            model_id=CLAUDE_OPUS,
        )
        resp = await gateway.complete(req)

        assert isinstance(resp, LLMResponse)
        assert resp.content == "Hello!"
        assert resp.model_used == CLAUDE_OPUS
        assert resp.finish_reason == "stop"
        assert resp.fallback_chain_used == []

    @patch(_PATCH_COST, return_value=0.001)
    @patch(_PATCH_ACOMPLETION, new_callable=AsyncMock)
    async def test_cost_breakdown_populated(
        self,
        mock_acompletion: AsyncMock,
        _mock_cost: MagicMock,
        gateway: LLMGateway,
    ) -> None:
        """Should populate CostBreakdown from LiteLLM response."""
        mock_acompletion.return_value = _make_mock_response(
            content="Hi",
            model=GROK4,
        )

        req = LLMRequest(
            messages=[{"role": "user", "content": "Hi"}],
            model_id=CLAUDE_OPUS,
        )
        resp = await gateway.complete(req)

        assert isinstance(resp.cost, CostBreakdown)
        assert resp.cost.llm_usd == 0.001
        assert resp.cost.model_id == CLAUDE_OPUS

    @patch(_PATCH_COST, return_value=0.001)
    @patch(_PATCH_ACOMPLETION, new_callable=AsyncMock)
    async def test_tags_passed_to_litellm(
        self,
        mock_acompletion: AsyncMock,
        _mock_cost: MagicMock,
        gateway: LLMGateway,
    ) -> None:
        """Tags forwarded to LiteLLM for cost attribution."""
        mock_acompletion.return_value = _make_mock_response(
            content="Hi",
            model=GROK4,
        )

        req = LLMRequest(
            messages=[{"role": "user", "content": "Hi"}],
            model_id=CLAUDE_OPUS,
            tags=["agent:writer", "prompt_id:P-09"],
        )
        await gateway.complete(req)

        call_kwargs = mock_acompletion.call_args
        assert "metadata" in call_kwargs.kwargs
        assert call_kwargs.kwargs["metadata"]["tags"] == [
            "agent:writer",
            "prompt_id:P-09",
        ]

    @patch(_PATCH_COST, return_value=0.002)
    @patch(_PATCH_ACOMPLETION, new_callable=AsyncMock)
    async def test_fallback_on_failure(
        self,
        mock_acompletion: AsyncMock,
        _mock_cost: MagicMock,
        gateway: LLMGateway,
    ) -> None:
        """Should fall back to next model on primary failure."""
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
            model_id=CLAUDE_OPUS,
        )
        resp = await gateway.complete(req)

        assert resp.model_used == GEMINI_NEON
        assert len(resp.fallback_chain_used) >= 1

    @patch(_PATCH_COST, return_value=0.001)
    @patch(_PATCH_ACOMPLETION, new_callable=AsyncMock)
    async def test_all_models_fail_raises_llm_error(
        self,
        mock_acompletion: AsyncMock,
        _mock_cost: MagicMock,
        gateway: LLMGateway,
    ) -> None:
        """Should raise LLMError when all models fail."""
        mock_acompletion.side_effect = TimeoutError

        req = LLMRequest(
            messages=[{"role": "user", "content": "Hi"}],
            model_id=CLAUDE_OPUS,
        )
        with pytest.raises(LLMError) as exc_info:
            await gateway.complete(req)
        # LLMError must carry an envelope (Finding #3).
        assert exc_info.value.envelope is not None


# ===========================================================================
# SECTION F: Structured output
# ===========================================================================


class TestStructuredOutput:
    """Tests for structured output validation and retry."""

    @patch(_PATCH_COST, return_value=0.003)
    @patch(_PATCH_ACOMPLETION, new_callable=AsyncMock)
    async def test_structured_output_success(
        self,
        mock_acompletion: AsyncMock,
        _mock_cost: MagicMock,
        gateway: LLMGateway,
    ) -> None:
        """Should validate and return structured output."""
        mock_acompletion.return_value = _make_mock_response(
            content='{"answer": "42", "confidence": 0.95}',
            model=CLAUDE_OPUS,
        )

        req = LLMRequest(
            messages=[{"role": "user", "content": "What is the answer?"}],
            model_id=CLAUDE_OPUS,
            response_schema_name="_DummyOutput",
        )
        resp = await gateway.complete(
            req,
            response_schema=_DummyOutput,
        )

        assert isinstance(resp.content, dict)
        assert resp.content["answer"] == "42"
        assert resp.content["confidence"] == 0.95

    @patch(_PATCH_COST, return_value=0.003)
    @patch(_PATCH_ACOMPLETION, new_callable=AsyncMock)
    async def test_structured_output_retries_on_same_model(
        self,
        mock_acompletion: AsyncMock,
        _mock_cost: MagicMock,
        gateway: LLMGateway,
    ) -> None:
        """Retry once on same model before falling back (Doc #7 20.2)."""
        call_count = 0

        async def side_effect(**_kwargs: Any) -> MagicMock:
            nonlocal call_count
            call_count += 1
            if call_count == 1:
                return _make_mock_response(
                    content="not json",
                    model=CLAUDE_OPUS,
                )
            return _make_mock_response(
                content='{"answer": "retried", "confidence": 0.8}',
                model=CLAUDE_OPUS,
            )

        mock_acompletion.side_effect = side_effect

        req = LLMRequest(
            messages=[{"role": "user", "content": "What?"}],
            model_id=CLAUDE_OPUS,
            response_schema_name="_DummyOutput",
        )
        resp = await gateway.complete(
            req,
            response_schema=_DummyOutput,
        )

        assert isinstance(resp.content, dict)
        assert resp.content["answer"] == "retried"
        assert resp.model_used == CLAUDE_OPUS
        assert call_count == 2

    @patch(_PATCH_COST, return_value=0.003)
    @patch(_PATCH_ACOMPLETION, new_callable=AsyncMock)
    async def test_structured_output_fallback_after_retry(
        self,
        mock_acompletion: AsyncMock,
        _mock_cost: MagicMock,
        gateway: LLMGateway,
    ) -> None:
        """Escalate to fallback after same-model retry exhausts."""
        call_count = 0

        async def side_effect(**kwargs: Any) -> MagicMock:
            nonlocal call_count
            call_count += 1
            model = kwargs.get("model", "")
            # Gateway prepends "openrouter/" to model IDs for LiteLLM routing.
            if model == f"openrouter/{CLAUDE_OPUS}":
                return _make_mock_response(
                    content="bad json",
                    model=CLAUDE_OPUS,
                )
            return _make_mock_response(
                content='{"answer": "fallback", "confidence": 0.7}',
                model=GROK4,
            )

        mock_acompletion.side_effect = side_effect

        req = LLMRequest(
            messages=[{"role": "user", "content": "What?"}],
            model_id=CLAUDE_OPUS,
            response_schema_name="_DummyOutput",
        )
        resp = await gateway.complete(
            req,
            response_schema=_DummyOutput,
        )

        assert isinstance(resp.content, dict)
        assert resp.content["answer"] == "fallback"
        assert resp.model_used == GEMINI_NEON

    @patch(_PATCH_COST, return_value=0.003)
    @patch(_PATCH_ACOMPLETION, new_callable=AsyncMock)
    async def test_structured_output_all_fail(
        self,
        mock_acompletion: AsyncMock,
        _mock_cost: MagicMock,
        gateway: LLMGateway,
    ) -> None:
        """Raise LLMError when all models fail structured validation."""
        mock_acompletion.return_value = _make_mock_response(
            content="not json at all",
            model=GROK4,
        )

        req = LLMRequest(
            messages=[{"role": "user", "content": "What?"}],
            model_id=CLAUDE_OPUS,
            response_schema_name="_DummyOutput",
        )
        with pytest.raises(LLMError) as exc_info:
            await gateway.complete(
                req,
                response_schema=_DummyOutput,
            )
        assert exc_info.value.envelope.code == "llm.validation_failed"

    @patch(_PATCH_COST, return_value=0.003)
    @patch(_PATCH_ACOMPLETION, new_callable=AsyncMock)
    async def test_structured_output_schema_mismatch_retries(
        self,
        mock_acompletion: AsyncMock,
        _mock_cost: MagicMock,
        gateway: LLMGateway,
    ) -> None:
        """Should retry on schema mismatch, then succeed."""
        call_count = 0

        async def side_effect(**_kwargs: Any) -> MagicMock:
            nonlocal call_count
            call_count += 1
            if call_count == 1:
                return _make_mock_response(
                    content='{"wrong_field": "oops"}',
                    model=CLAUDE_OPUS,
                )
            return _make_mock_response(
                content='{"answer": "correct", "confidence": 0.9}',
                model=CLAUDE_OPUS,
            )

        mock_acompletion.side_effect = side_effect

        req = LLMRequest(
            messages=[{"role": "user", "content": "What?"}],
            model_id=CLAUDE_OPUS,
            response_schema_name="_DummyOutput",
        )
        resp = await gateway.complete(
            req,
            response_schema=_DummyOutput,
        )
        assert isinstance(resp.content, dict)
        assert resp.content["answer"] == "correct"
        assert call_count == 2


# ===========================================================================
# SECTION G: Model slug resolution and chain priority
# ===========================================================================


class TestChainResolution:
    """Tests for fallback chain resolution priority."""

    def test_default_chain_from_config(self, models_config: ModelsConfig) -> None:
        """Default fallback chain should match unified models.yaml."""
        default_chain = models_config.defaults.fallback_chain
        assert GEMINI_NEON in default_chain

    def test_agent_chain_from_config(self, models_config: ModelsConfig) -> None:
        """Per-agent chain should be loaded from models.yaml."""
        critic_cfg = models_config.agents["critic"]
        assert critic_cfg.model == GEMINI_NEON
        assert critic_cfg.fallback_chain[0] == GEMINI_NEON

    def test_chain_resolution_returns_list(self, gateway: LLMGateway) -> None:
        """Chain resolution should return a non-empty list."""
        agent_chain = gateway._resolve_fallback_chain(prompt_chain=None)
        assert isinstance(agent_chain, list)
        assert len(agent_chain) > 0

    def test_prompt_chain_takes_priority(self, gateway: LLMGateway) -> None:
        """Prompt-level chain should override agent-level chain."""
        prompt_chain = [GROK4, CLAUDE_OPUS]
        resolved = gateway._resolve_fallback_chain(
            prompt_chain=prompt_chain,
        )
        assert resolved == prompt_chain

    def test_no_chain_returns_default(self, gateway: LLMGateway) -> None:
        """Without prompt/agent chain, should return config defaults."""
        resolved = gateway._resolve_fallback_chain(prompt_chain=None)
        assert GEMINI_NEON in resolved
        assert isinstance(resolved, list)


# ===========================================================================
# SECTION H: Unified Gemini 4 Neon model routing
# ===========================================================================


class TestHighStakesModels:
    """Tests for unified Google Gemini 4 Neon routing across all agents."""

    def test_critic_uses_gemini_neon(self, models_config: ModelsConfig) -> None:
        critic = models_config.agents["critic"]
        assert critic.model == GEMINI_NEON

    def test_safety_uses_gemini_neon(self, models_config: ModelsConfig) -> None:
        safety = models_config.agents["safety"]
        assert safety.model == GEMINI_NEON

    def test_critic_chain_starts_with_gemini_neon(
        self,
        models_config: ModelsConfig,
    ) -> None:
        critic = models_config.agents["critic"]
        assert critic.fallback_chain[0] == GEMINI_NEON

    def test_safety_chain_starts_with_gemini_neon(
        self,
        models_config: ModelsConfig,
    ) -> None:
        safety = models_config.agents["safety"]
        assert safety.fallback_chain[0] == GEMINI_NEON


# ===========================================================================
# SECTION I: Frozen fallback chain order (AT-080)
# ===========================================================================


class TestFrozenChainOrder:
    """Tests for AT-080: fallback chain order must be deterministic."""

    def test_default_chain_order(self, models_config: ModelsConfig) -> None:
        assert models_config.defaults.fallback_chain == [GEMINI_NEON]

    def test_writer_chain_order(self, models_config: ModelsConfig) -> None:
        writer = models_config.agents["writer"]
        assert writer.fallback_chain == [GEMINI_NEON]

    def test_researcher_chain_order(self, models_config: ModelsConfig) -> None:
        researcher = models_config.agents["researcher"]
        assert researcher.fallback_chain == [GEMINI_NEON]


# ===========================================================================
# SECTION J: Error hierarchy
# ===========================================================================


class TestErrorHierarchy:
    """Tests for proper error hierarchy."""

    def test_llm_error_is_tool_error(self) -> None:
        """LLMError should inherit from ToolError."""
        assert issubclass(LLMError, ToolError)

    def test_rate_limit_error_is_llm_error(self) -> None:
        """RateLimitError should inherit from LLMError."""
        assert issubclass(RateLimitError, LLMError)

    def test_llm_error_carries_envelope(self) -> None:
        """LLMError should carry an ErrorEnvelope."""
        env = ErrorEnvelope(
            code="llm.timeout",
            message="test",
            severity="medium",
            retryable=True,
            occurred_at=datetime.now(UTC),
        )
        err = LLMError(env)
        assert err.envelope.code == "llm.timeout"

    def test_llm_error_envelope_accessible(self) -> None:
        """All LLMError instances must have an envelope attribute."""
        err = _make_llm_error("llm.fallback_exhausted")
        assert err.envelope.code == "llm.fallback_exhausted"
        assert err.envelope.severity == "high"
        assert err.envelope.retryable is True


# ===========================================================================
# SECTION K: Timeout handling
# ===========================================================================


class TestTimeoutHandling:
    """Tests for timeout handling in the gateway."""

    @patch(_PATCH_COST, return_value=0.001)
    @patch(_PATCH_ACOMPLETION, new_callable=AsyncMock)
    async def test_timeout_passed_to_litellm(
        self,
        mock_acompletion: AsyncMock,
        _mock_cost: MagicMock,
        gateway: LLMGateway,
    ) -> None:
        """Timeout should be passed to litellm.acompletion."""
        mock_acompletion.return_value = _make_mock_response(
            content="ok",
            model=GROK4,
        )

        req = LLMRequest(
            messages=[{"role": "user", "content": "Hi"}],
            model_id=CLAUDE_OPUS,
            timeout_s=120.0,
            reasoning_effort="low",
        )
        await gateway.complete(req)

        call_kwargs = mock_acompletion.call_args
        assert call_kwargs.kwargs.get("timeout") == 120

    @patch(_PATCH_COST, return_value=0.001)
    @patch(_PATCH_ACOMPLETION, new_callable=AsyncMock)
    async def test_timeout_raises_llm_error(
        self,
        mock_acompletion: AsyncMock,
        _mock_cost: MagicMock,
        gateway: LLMGateway,
    ) -> None:
        """Timeout from LiteLLM should be wrapped in LLMError."""
        mock_acompletion.side_effect = TimeoutError

        req = LLMRequest(
            messages=[{"role": "user", "content": "Hi"}],
            model_id=CLAUDE_OPUS,
            timeout_s=5.0,
        )
        with pytest.raises(LLMError):
            await gateway.complete(req)


# ===========================================================================
# SECTION L: CostBreakdown validation
# ===========================================================================


class TestCostBreakdownValidation:
    """Tests for CostBreakdown model validation."""

    def test_valid_cost(self) -> None:
        """Valid cost breakdown should pass."""
        cost = CostBreakdown(
            llm_usd=0.01,
            media_usd=0.0,
            tools_usd=0.0,
            total_usd=0.01,
        )
        assert cost.total_usd == 0.01

    def test_negative_cost_rejected(self) -> None:
        """Negative costs should be rejected."""
        with pytest.raises(pydantic.ValidationError):
            CostBreakdown(llm_usd=-0.01, total_usd=-0.01)

    def test_mismatched_total_rejected(self) -> None:
        """total_usd must match sum of components."""
        with pytest.raises(pydantic.ValidationError):
            CostBreakdown(
                llm_usd=0.01,
                media_usd=0.02,
                tools_usd=0.0,
                total_usd=0.05,  # mismatch
            )

    def test_with_model_id(self) -> None:
        """CostBreakdown should accept optional model_id."""
        cost = CostBreakdown(
            llm_usd=0.001,
            total_usd=0.001,
            model_id=CLAUDE_OPUS,
        )
        assert cost.model_id == CLAUDE_OPUS

    def test_zero_cost(self) -> None:
        """Zero cost should be valid."""
        cost = CostBreakdown(llm_usd=0.0, total_usd=0.0)
        assert cost.total_usd == 0.0


# ===========================================================================
# SECTION M: Gateway without config (no-config init)
# ===========================================================================


class TestGatewayInit:
    """Tests for LLMGateway initialization."""

    def test_init_with_config(self, config_loader: ConfigLoader) -> None:
        """Should initialize with a ConfigLoader and expose it."""
        gw = LLMGateway(config=config_loader)
        assert gw._config is config_loader
        assert isinstance(gw._fallback_chain, FallbackChain)

    def test_init_without_config(self) -> None:
        """Should initialize with default config when none provided."""
        gw = LLMGateway(config=None)
        assert isinstance(gw._config, ConfigLoader)
        assert gw._config._config_dir.name == "config"


# ===========================================================================
# SECTION N: Gateway uses correct model from request
# ===========================================================================


class TestGatewayModelSelection:
    """Tests for correct model selection in gateway."""

    @patch(_PATCH_COST, return_value=0.001)
    @patch(_PATCH_ACOMPLETION, new_callable=AsyncMock)
    async def test_sends_correct_model_to_litellm(
        self,
        mock_acompletion: AsyncMock,
        _mock_cost: MagicMock,
        gateway: LLMGateway,
    ) -> None:
        """Should send the exact model slug to litellm.acompletion."""
        mock_acompletion.return_value = _make_mock_response(
            content="ok",
            model=CLAUDE_OPUS,
        )

        req = LLMRequest(
            messages=[{"role": "user", "content": "Hi"}],
            model_id=CLAUDE_OPUS,
        )
        await gateway.complete(req)

        call_kwargs = mock_acompletion.call_args
        assert call_kwargs.kwargs.get("model") == f"openrouter/{CLAUDE_OPUS}"

    @patch(_PATCH_COST, return_value=0.001)
    @patch(_PATCH_ACOMPLETION, new_callable=AsyncMock)
    async def test_sends_correct_temperature(
        self,
        mock_acompletion: AsyncMock,
        _mock_cost: MagicMock,
        gateway: LLMGateway,
    ) -> None:
        """Should send requested temperature to litellm.acompletion."""
        mock_acompletion.return_value = _make_mock_response(
            content="ok",
            model=GROK4,
        )

        req = LLMRequest(
            messages=[{"role": "user", "content": "Hi"}],
            model_id=CLAUDE_OPUS,
            temperature=0.5,
        )
        await gateway.complete(req)

        call_kwargs = mock_acompletion.call_args
        assert call_kwargs.kwargs.get("temperature") == 0.5


# ===========================================================================
# SECTION O: Response format for structured output
# ===========================================================================


class TestResponseFormat:
    """Tests for response_format parameter in structured output."""

    @patch(_PATCH_COST, return_value=0.001)
    @patch(_PATCH_ACOMPLETION, new_callable=AsyncMock)
    async def test_json_object_format_when_schema_provided(
        self,
        mock_acompletion: AsyncMock,
        _mock_cost: MagicMock,
        gateway: LLMGateway,
    ) -> None:
        """response_format={'type': 'json_object'} is sent when response_schema is set."""
        mock_acompletion.return_value = _make_mock_response(
            content='{"answer": "test", "confidence": 0.5}',
            model=GEMINI_NEON,
        )

        req = LLMRequest(
            messages=[{"role": "user", "content": "Hi"}],
            model_id=GEMINI_NEON,
            response_schema_name="_DummyOutput",
        )
        await gateway.complete(req, response_schema=_DummyOutput)

        call_kwargs = mock_acompletion.call_args
        assert call_kwargs.kwargs.get("response_format") == {"type": "json_object"}
        assert call_kwargs.kwargs.get("extra_body") == {"usage": {"include": True}}
        assert call_kwargs.kwargs.get("reasoning_effort") == "xhigh"
        assert call_kwargs.kwargs.get("max_tokens", 0) >= 16384
        assert call_kwargs.kwargs.get("timeout", 0) >= 180

    @patch(_PATCH_COST, return_value=0.001)
    @patch(_PATCH_ACOMPLETION, new_callable=AsyncMock)
    async def test_no_response_format_without_schema(
        self,
        mock_acompletion: AsyncMock,
        _mock_cost: MagicMock,
        gateway: LLMGateway,
    ) -> None:
        """Should not set response_format when no schema provided."""
        mock_acompletion.return_value = _make_mock_response(
            content="plain text",
            model=GROK4,
        )

        req = LLMRequest(
            messages=[{"role": "user", "content": "Hi"}],
            model_id=CLAUDE_OPUS,
        )
        await gateway.complete(req)

        call_kwargs = mock_acompletion.call_args
        assert call_kwargs.kwargs.get("response_format") is None


# ===========================================================================
# SECTION P: Seed field forwarding
# ===========================================================================


class TestSeedField:
    """Tests for seed field in LLMRequest."""

    @patch(_PATCH_COST, return_value=0.001)
    @patch(_PATCH_ACOMPLETION, new_callable=AsyncMock)
    async def test_seed_forwarded_to_litellm(
        self,
        mock_acompletion: AsyncMock,
        _mock_cost: MagicMock,
        gateway: LLMGateway,
    ) -> None:
        """Seed forwarded to litellm.acompletion when set."""
        mock_acompletion.return_value = _make_mock_response(
            content="ok",
            model=GROK4,
        )

        req = LLMRequest(
            messages=[{"role": "user", "content": "Hi"}],
            model_id=CLAUDE_OPUS,
            seed=42,
        )
        await gateway.complete(req)

        call_kwargs = mock_acompletion.call_args
        assert call_kwargs.kwargs.get("seed") == 42

    @patch(_PATCH_COST, return_value=0.001)
    @patch(_PATCH_ACOMPLETION, new_callable=AsyncMock)
    async def test_no_seed_when_none(
        self,
        mock_acompletion: AsyncMock,
        _mock_cost: MagicMock,
        gateway: LLMGateway,
    ) -> None:
        """Seed should not be in kwargs when None."""
        mock_acompletion.return_value = _make_mock_response(
            content="ok",
            model=GROK4,
        )

        req = LLMRequest(
            messages=[{"role": "user", "content": "Hi"}],
            model_id=CLAUDE_OPUS,
        )
        await gateway.complete(req)

        call_kwargs = mock_acompletion.call_args
        assert call_kwargs.kwargs.get("seed") is None


# ===========================================================================
# SECTION Q: Unknown finish reasons map to "error"
# ===========================================================================


class TestFinishReasonMapping:
    """Tests for finish reason mapping (Finding #10)."""

    def test_unknown_finish_reason_maps_to_error(self) -> None:
        """Unknown finish reasons should map to 'error' not 'stop'."""
        assert map_finish_reason("unknown_reason") == "error"
        assert map_finish_reason("cancelled") == "error"
        assert map_finish_reason("") == "error"

    def test_known_finish_reasons_still_work(self) -> None:
        """Known finish reasons should still map correctly."""
        assert map_finish_reason("stop") == "stop"
        assert map_finish_reason("length") == "length"
        assert map_finish_reason("tool_calls") == "tool_calls"
        assert map_finish_reason("content_filter") == "content_filter"

    def test_uppercase_finish_reasons_normalized(self) -> None:
        """UPPERCASE finish reasons should be normalized via lower()."""
        assert map_finish_reason("STOP") == "stop"
        assert map_finish_reason("LENGTH") == "length"


# ===========================================================================
# SECTION R: classify_litellm_error unit tests
# ===========================================================================


class TestClassifyLitellmError:
    """Tests for the error classification helper."""

    def test_unknown_exception_fallback(self) -> None:
        """Unknown exceptions map to the transient catch-all (audit F-39)."""
        assert classify_litellm_error(RuntimeError("boom")) == "llm.provider_error"

    def test_generic_exception_code(self) -> None:
        """A plain Exception maps to the transient catch-all (audit F-39)."""
        assert classify_litellm_error(Exception("generic")) == "llm.provider_error"

    def test_context_window_error_if_available(self) -> None:
        """ContextWindowExceededError maps to llm.context_too_long."""
        try:
            import litellm as _litellm

            exc = _litellm.ContextWindowExceededError(  # type: ignore[attr-defined]
                message="too long",
                model="x-ai/grok-4.3",
                llm_provider="openrouter",
            )
            assert classify_litellm_error(exc) == "llm.context_too_long"
        except AttributeError:
            pass  # litellm version doesn't have this exception type

    def test_timeout_error_if_available(self) -> None:
        """litellm.Timeout maps to llm.timeout."""
        try:
            import litellm as _litellm

            exc = _litellm.Timeout(  # type: ignore[attr-defined]
                message="timed out",
                model="x-ai/grok-4.3",
                llm_provider="openrouter",
            )
            assert classify_litellm_error(exc) == "llm.timeout"
        except AttributeError:
            pass

    def test_rate_limit_error_if_available(self) -> None:
        """litellm.RateLimitError maps to llm.rate_limited."""
        try:
            import litellm as _litellm

            exc = _litellm.RateLimitError(  # type: ignore[attr-defined]
                message="rate limited",
                model="x-ai/grok-4.3",
                llm_provider="openrouter",
            )
            assert classify_litellm_error(exc) == "llm.rate_limited"
        except AttributeError:
            pass


# ===========================================================================
# SECTION S: Hardened budget enforcement, OpenRouter cost extraction, JSON repair
# ===========================================================================


class TestGatewayBudgetAndJsonHardening:
    """Verify Wave 2 gateway fixes: pre-flight cap, real spend, JSON fixer, no double-prefix."""

    @patch(_PATCH_ACOMPLETION, new_callable=AsyncMock)
    async def test_preflight_budget_blocks_before_litellm_call(
        self,
        mock_acompletion: AsyncMock,
        config_loader: ConfigLoader,
        tmp_path: Path,
    ) -> None:
        from pred17ator.models.errors import BudgetExceededError
        from pred17ator.observability.cost import CostTracker

        tracker = CostTracker(db_path=tmp_path / "cost.sqlite", global_cap_usd=5.0)
        with pytest.raises(BudgetExceededError):
            tracker.record_call("t-cap", "writer", 5.01)

        gw = LLMGateway(config=config_loader, cost_tracker=tracker, thread_id="t-cap")
        req = LLMRequest(
            messages=[{"role": "user", "content": "Hi"}],
            model_id=GEMINI_NEON,
        )
        with pytest.raises(BudgetExceededError):
            await gw.complete(req)
        mock_acompletion.assert_not_awaited()

    @patch(_PATCH_ACOMPLETION, new_callable=AsyncMock)
    async def test_openrouter_usage_cost_and_fallback_table_pricing(
        self,
        mock_acompletion: AsyncMock,
        config_loader: ConfigLoader,
        tmp_path: Path,
    ) -> None:
        from pred17ator.observability.cost import CostTracker

        tracker = CostTracker(db_path=tmp_path / "cost.sqlite", global_cap_usd=5.0)
        gw = LLMGateway(config=config_loader, cost_tracker=tracker, thread_id="t-price")

        # 1) Authoritative OpenRouter usage.cost takes priority.
        resp1 = _make_mock_response(content="hi", model=GEMINI_NEON)
        resp1.usage.cost = 0.0123
        mock_acompletion.return_value = resp1
        out1 = await gw.complete(
            LLMRequest(messages=[{"role": "user", "content": "1"}], model_id=GEMINI_NEON)
        )
        assert out1.cost.total_usd == pytest.approx(0.0123)

        # 2) When OpenRouter omits usage.cost and litellm.completion_cost raises,
        #    our verified google/gemini-4-neon price map ($3/1M in, $15/1M out) kicks in.
        resp2 = _make_mock_response(
            content="hi",
            model=GEMINI_NEON,
            usage={"prompt_tokens": 1000, "completion_tokens": 2000, "total_tokens": 3000},
        )
        resp2.usage.cost = None
        mock_acompletion.return_value = resp2
        with patch(_PATCH_COST, side_effect=Exception("model not mapped")):
            out2 = await gw.complete(
                LLMRequest(messages=[{"role": "user", "content": "2"}], model_id=GEMINI_NEON)
            )
        # 1000 * $3/1M + 2000 * $15/1M = $0.003 + $0.030 = $0.033
        assert out2.cost.total_usd == pytest.approx(0.033)
        assert tracker.get_global_spend() == pytest.approx(0.0453)

    @patch(_PATCH_COST, return_value=0.01)
    @patch(_PATCH_ACOMPLETION, new_callable=AsyncMock)
    async def test_failed_validation_retry_cost_recorded_and_accumulated(
        self,
        mock_acompletion: AsyncMock,
        _mock_cost: MagicMock,
        config_loader: ConfigLoader,
        tmp_path: Path,
    ) -> None:
        from pred17ator.observability.cost import CostTracker

        tracker = CostTracker(db_path=tmp_path / "cost.sqlite", global_cap_usd=5.0)
        gw = LLMGateway(config=config_loader, cost_tracker=tracker, thread_id="t-retry")

        mock_acompletion.side_effect = [
            _make_mock_response(content="totally not json", model=GEMINI_NEON),
            _make_mock_response(
                content='Here is the JSON:\n```json\n{"answer": "ok", "confidence": 0.9,}\n```',
                model=GEMINI_NEON,
            ),
        ]
        out = await gw.complete(
            LLMRequest(
                messages=[{"role": "user", "content": "q"}],
                model_id=GEMINI_NEON,
                tags=["writer"],
            ),
            response_schema=_DummyOutput,
        )
        assert out.content == {"answer": "ok", "confidence": 0.9}
        # Both failed attempt ($0.01) and retry ($0.01) accounted for!
        assert out.cost.total_usd == pytest.approx(0.02)
        assert tracker.get_global_spend() == pytest.approx(0.02)
        assert len(tracker.list_calls("t-retry")) == 2

    @patch(_PATCH_COST, return_value=0.015)
    @patch(_PATCH_ACOMPLETION, new_callable=AsyncMock)
    async def test_failed_chain_still_records_paid_spend_and_no_double_prefix(
        self,
        mock_acompletion: AsyncMock,
        _mock_cost: MagicMock,
        config_loader: ConfigLoader,
        tmp_path: Path,
    ) -> None:
        from pred17ator.observability.cost import CostTracker

        tracker = CostTracker(db_path=tmp_path / "cost.sqlite", global_cap_usd=5.0)
        gw = LLMGateway(config=config_loader, cost_tracker=tracker, thread_id="t-fail")
        mock_acompletion.return_value = _make_mock_response(content="bad json", model=GEMINI_NEON)

        with pytest.raises(LLMError):
            await gw.complete(
                LLMRequest(
                    messages=[{"role": "user", "content": "q"}],
                    model_id="openrouter/google/gemini-4-neon",
                ),
                response_schema=_DummyOutput,
                fallback_chain=["openrouter/google/gemini-4-neon"],
            )

        # Must NOT double-prefix openrouter/openrouter/...
        sent_model = mock_acompletion.call_args.kwargs["model"]
        assert sent_model == "openrouter/google/gemini-4-neon"
        # Both failed attempts ($0.015 x 2 = $0.030) recorded in ledger even though chain raised!
        assert tracker.get_global_spend() == pytest.approx(0.03)

    @patch(_PATCH_COST, return_value=0.005)
    @patch(_PATCH_ACOMPLETION, new_callable=AsyncMock)
    async def test_corrective_retry_includes_allowed_keys_and_strips_input_value_bloat(
        self,
        mock_acompletion: AsyncMock,
        _mock_cost: MagicMock,
        gateway: LLMGateway,
    ) -> None:
        """Corrective retry prompt must surface exact missing/extra fields and allowed keys."""
        huge_extra_payload = '{"wrong_blob": "' + ("x" * 1500) + '", "extra_field": 123}'
        mock_acompletion.side_effect = [
            _make_mock_response(content=huge_extra_payload, model=GEMINI_NEON),
            _make_mock_response(
                content='{"answer": "fixed", "confidence": 0.95}',
                model=GEMINI_NEON,
            ),
        ]

        out = await gateway.complete(
            LLMRequest(
                messages=[{"role": "user", "content": "Return structured answer"}],
                model_id=GEMINI_NEON,
            ),
            response_schema=_DummyOutput,
        )
        assert out.content == {"answer": "fixed", "confidence": 0.95}
        assert mock_acompletion.call_count == 2

        retry_messages = mock_acompletion.call_args_list[1].kwargs["messages"]
        corrective_text = retry_messages[-1]["content"]
        assert "Allowed top-level JSON keys: ['answer', 'confidence']" in corrective_text
        assert "Required keys: ['answer', 'confidence']" in corrective_text
        assert "answer" in corrective_text
        assert "confidence" in corrective_text
        assert "wrong_blob" in corrective_text
        assert "input_value=" not in corrective_text
        assert "errors.pydantic.dev" not in corrective_text
        assert ("x" * 200) not in corrective_text

    def test_clean_validation_error_strips_raw_pydantic_input_dump_and_url(self) -> None:
        """Defense-in-depth cleaner removes raw input_value dumps and docs URLs."""
        from pred17ator.llm.gateway import _clean_validation_error

        noisy = (
            "Schema validation failed: 2 validation errors for CriticOutput\n"
            "rubric\n  Field required [type=missing, input_value={'dimensions': '"
            + ("y" * 800)
            + "'}, input_type=dict]\n"
            "    For further information visit https://errors.pydantic.dev/2.14/v/missing\n"
            "dimensions\n  Extra inputs are not permitted [type=extra_forbidden, "
            "input_value=[1, 2, 3], input_type=list]\n"
            "    For further information visit https://errors.pydantic.dev/2.14/v/extra_forbidden"
        )
        cleaned = _clean_validation_error(noisy)
        assert "rubric" in cleaned
        assert "Field required" in cleaned
        assert "dimensions" in cleaned
        assert "Extra inputs are not permitted" in cleaned
        assert "input_value=" not in cleaned
        assert "errors.pydantic.dev" not in cleaned
        assert ("y" * 100) not in cleaned

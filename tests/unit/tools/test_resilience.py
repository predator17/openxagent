"""Resilience layer tests (TASK-038).

Covers ACs:
    - Retry then succeed (HLD §15.1 retry up to 3x)
    - Circuit breaker opens after N failures (HLD §15.2)
    - No silent failure (exception propagates after retries exhausted)
    - Config loaded from config/resilience-v1.0.yaml

References:
    - PRD §Error Handling
    - HLD §15.1/§15.2/§15.3
"""

from __future__ import annotations

import pytest

from openxagent.tools.resilience import (
    CircuitBreakerConfig,
    CircuitOpenError,
    Resilient,
    RetryPolicy,
    load_resilience_config,
)

# ---------------------------------------------------------------------------
# AC: retry then succeed
# ---------------------------------------------------------------------------


class TestRetryThenSucceed:
    """HLD §15.1: retry up to max_attempts, then succeed."""

    @pytest.mark.asyncio
    async def test_succeeds_on_first_try(self) -> None:
        call_count = 0

        async def fn() -> str:
            nonlocal call_count
            call_count += 1
            return "ok"

        resilient = Resilient(
            RetryPolicy(max_attempts=3, initial_delay_ms=1),
            CircuitBreakerConfig(failure_threshold=5),
            node_name="test",
        )
        result = await resilient.wrap(fn)()
        assert result == "ok"
        assert call_count == 1

    @pytest.mark.asyncio
    async def test_retries_then_succeeds(self) -> None:
        call_count = 0

        async def fn() -> str:
            nonlocal call_count
            call_count += 1
            if call_count < 3:
                raise RuntimeError("transient")
            return "ok"

        resilient = Resilient(
            RetryPolicy(max_attempts=3, initial_delay_ms=1),
            CircuitBreakerConfig(failure_threshold=5),
            node_name="test",
        )
        result = await resilient.wrap(fn)()
        assert result == "ok"
        assert call_count == 3

    @pytest.mark.asyncio
    async def test_all_retries_exhausted_raises(self) -> None:
        call_count = 0

        async def fn() -> str:
            nonlocal call_count
            call_count += 1
            raise RuntimeError("persistent")

        resilient = Resilient(
            RetryPolicy(max_attempts=3, initial_delay_ms=1),
            CircuitBreakerConfig(failure_threshold=10),
            node_name="test",
        )
        with pytest.raises(RuntimeError, match="persistent"):
            await resilient.wrap(fn)()
        assert call_count == 3
        # Failure count incremented (toward circuit threshold).
        assert resilient.failure_count == 1


# ---------------------------------------------------------------------------
# AC: circuit breaker opens
# ---------------------------------------------------------------------------


class TestCircuitBreaker:
    """HLD §15.2: circuit opens after N consecutive failures."""

    @pytest.mark.asyncio
    async def test_circuit_opens_after_threshold(self) -> None:
        async def fn() -> str:
            raise RuntimeError("always fails")

        resilient = Resilient(
            RetryPolicy(max_attempts=1, initial_delay_ms=1),
            CircuitBreakerConfig(failure_threshold=3, recovery_timeout_ms=60000),
            node_name="test",
        )
        # Fail 3 times to open the circuit.
        for _ in range(3):
            with pytest.raises(RuntimeError):
                await resilient.wrap(fn)()
        assert resilient.state == "open"

    @pytest.mark.asyncio
    async def test_open_circuit_fails_fast(self) -> None:
        async def fn() -> str:
            raise RuntimeError("always fails")

        call_count = 0

        async def fn_count() -> str:
            nonlocal call_count
            call_count += 1
            raise RuntimeError("fail")

        resilient = Resilient(
            RetryPolicy(max_attempts=1, initial_delay_ms=1),
            CircuitBreakerConfig(failure_threshold=2, recovery_timeout_ms=60000),
            node_name="test",
        )
        # Open the circuit.
        for _ in range(2):
            with pytest.raises(RuntimeError):
                await resilient.wrap(fn_count)()
        assert resilient.state == "open"
        calls_before = call_count
        # Subsequent call fails fast (CircuitOpenError, not retried).
        with pytest.raises(CircuitOpenError):
            await resilient.wrap(fn_count)()
        assert call_count == calls_before  # fn NOT called (circuit open)

    @pytest.mark.asyncio
    async def test_circuit_resets_on_success(self) -> None:
        fail = True

        async def fn() -> str:
            nonlocal fail
            if fail:
                raise RuntimeError("fail")
            return "ok"

        resilient = Resilient(
            RetryPolicy(max_attempts=1, initial_delay_ms=1),
            CircuitBreakerConfig(failure_threshold=5),
            node_name="test",
        )
        with pytest.raises(RuntimeError):
            await resilient.wrap(fn)()
        assert resilient.failure_count == 1
        fail = False
        result = await resilient.wrap(fn)()
        assert result == "ok"
        assert resilient.failure_count == 0
        assert resilient.state == "closed"


# ---------------------------------------------------------------------------
# AC: no silent failure
# ---------------------------------------------------------------------------


class TestNoSilentFailure:
    """Exceptions propagate after retries exhausted (no swallowing)."""

    @pytest.mark.asyncio
    async def test_exception_propagates(self) -> None:
        async def fn() -> str:
            raise ValueError("specific error")

        resilient = Resilient(
            RetryPolicy(max_attempts=2, initial_delay_ms=1),
            CircuitBreakerConfig(failure_threshold=10),
            node_name="test",
        )
        with pytest.raises(ValueError, match="specific error"):
            await resilient.wrap(fn)()


# ---------------------------------------------------------------------------
# AC: config loaded from YAML
# ---------------------------------------------------------------------------


class TestResilienceConfig:
    """Config loaded from config/resilience-v1.0.yaml."""

    def test_config_loads(self) -> None:
        retry, cb = load_resilience_config()
        assert retry.max_attempts == 3
        assert cb.failure_threshold == 5

    def test_config_thresholds_match_hld(self) -> None:
        """HLD §15.1: retry 3x; §15.2: circuit opens after threshold."""
        retry, cb = load_resilience_config()
        assert retry.max_attempts == 3  # PRD §Error Handling: retry up to 3x
        assert cb.failure_threshold >= 3  # circuit-break after repeated failure
        assert "TimeoutError" in retry.retryable_exceptions
        assert "ConnectionError" in retry.retryable_exceptions

    @pytest.mark.asyncio
    async def test_non_retryable_exception_not_retried_when_whitelist_set(self) -> None:
        calls = 0

        async def fn() -> str:
            nonlocal calls
            calls += 1
            raise ValueError("permanent bad input")

        resilient = Resilient(
            RetryPolicy(
                max_attempts=3,
                initial_delay_ms=1,
                retryable_exceptions=("TimeoutError", "ConnectionError"),
            ),
            CircuitBreakerConfig(failure_threshold=5),
            node_name="test",
        )
        with pytest.raises(ValueError, match="permanent bad input"):
            await resilient.wrap(fn)()
        assert calls == 1

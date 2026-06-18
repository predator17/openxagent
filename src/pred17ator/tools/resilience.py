"""Resilience layer -- retry + circuit-breaker decorator (TASK-038).

Wraps node callables with retry-on-failure + circuit-breaker per HLD §15.
When a node fails repeatedly, the circuit opens and subsequent calls fail
fast (no retry), surfacing the failure to the Supervisor for partial
subtree re-execution (PRD §Error Handling).

References:
    - PRD §Error Handling (retry up to 3x, fallback chain, notify on exhaust)
    - HLD §15.1 (failure-mode -> recovery mapping), §15.2 (general patterns)
    - HLD §15.3 (resilience topology: Function -> Retry -> CircuitBreaker)
"""

from __future__ import annotations

import asyncio
from dataclasses import dataclass
import time
from typing import TYPE_CHECKING, Any

import structlog
import yaml

if TYPE_CHECKING:
    from collections.abc import Awaitable, Callable
    import pathlib

logger = structlog.get_logger(__name__)

_DEFAULT_RETRY = {
    "max_attempts": 3,
    "initial_delay_ms": 1000,
    "backoff_multiplier": 2.0,
    "max_delay_ms": 30000,
}
_DEFAULT_CB = {"failure_threshold": 5, "recovery_timeout_ms": 60000, "half_open_max_calls": 1}


@dataclass
class RetryPolicy:
    """Retry configuration (HLD §15.1)."""

    max_attempts: int = 3
    initial_delay_ms: int = 1000
    backoff_multiplier: float = 2.0
    max_delay_ms: int = 30000


@dataclass
class CircuitBreakerConfig:
    """Circuit-breaker thresholds (HLD §15.2)."""

    failure_threshold: int = 5
    recovery_timeout_ms: int = 60000
    half_open_max_calls: int = 1


@dataclass
class CircuitBreakerState:
    """Runtime state of a circuit breaker (one per node)."""

    failure_count: int = 0
    state: str = "closed"  # "closed" | "open" | "half_open"
    opened_at: float = 0.0
    half_open_calls: int = 0


class CircuitOpenError(Exception):
    """Raised when the circuit breaker is open (fail-fast, no retry)."""

    def __init__(self, node_name: str) -> None:
        """Initialise with the node name for the open circuit."""
        super().__init__(f"circuit breaker open for node '{node_name}'")
        self.node_name = node_name


def load_resilience_config(
    path: str | pathlib.Path | None = None,
) -> tuple[RetryPolicy, CircuitBreakerConfig]:
    """Load retry + circuit-breaker config from YAML (config/resilience-v1.0.yaml)."""
    import pathlib  # noqa: PLC0415

    p = (
        pathlib.Path(path)
        if path
        else pathlib.Path(__file__).resolve().parents[2] / "config" / "resilience-v1.0.yaml"
    )
    if p.exists():
        with p.open() as f:
            raw = yaml.safe_load(f)
        retry_data = {**_DEFAULT_RETRY, **(raw.get("retry") or {})}
        cb_data = {**_DEFAULT_CB, **(raw.get("circuit_breaker") or {})}
    else:
        retry_data = _DEFAULT_RETRY
        cb_data = _DEFAULT_CB
    return (
        RetryPolicy(
            max_attempts=retry_data["max_attempts"],
            initial_delay_ms=retry_data["initial_delay_ms"],
            backoff_multiplier=retry_data["backoff_multiplier"],
            max_delay_ms=retry_data["max_delay_ms"],
        ),
        CircuitBreakerConfig(
            failure_threshold=cb_data["failure_threshold"],
            recovery_timeout_ms=cb_data["recovery_timeout_ms"],
            half_open_max_calls=cb_data["half_open_max_calls"],
        ),
    )


class Resilient:
    """Decorator wrapping an async callable with retry + circuit-breaker.

    Usage::

        resilient = Resilient(retry_policy, cb_config, node_name="critic")
        safe_call = resilient.wrap(original_async_callable)
        result = await safe_call(state)
    """

    def __init__(
        self,
        retry_policy: RetryPolicy | None = None,
        cb_config: CircuitBreakerConfig | None = None,
        *,
        node_name: str = "unknown",
    ) -> None:
        """Initialise the resilient wrapper with retry + circuit-breaker."""
        self._retry = retry_policy or RetryPolicy()
        self._cb_config = cb_config or CircuitBreakerConfig()
        self._node_name = node_name
        self._state = CircuitBreakerState()
        self._lock = asyncio.Lock()

    @property
    def state(self) -> str:
        """Current circuit-breaker state."""
        return self._state.state

    @property
    def failure_count(self) -> int:
        """Current consecutive failure count."""
        return self._state.failure_count

    def wrap(self, fn: Callable[..., Awaitable[Any]]) -> Callable[..., Awaitable[Any]]:
        """Wrap an async callable with retry + circuit-breaker."""

        async def _wrapped(*args: Any, **kwargs: Any) -> Any:
            return await self._call(fn, *args, **kwargs)

        return _wrapped

    async def _call(
        self,
        fn: Callable[..., Awaitable[Any]],
        *args: Any,
        **kwargs: Any,
    ) -> Any:
        """Execute fn with retry + circuit-breaker."""
        async with self._lock:
            await self._check_circuit()

        last_exc: Exception | None = None
        for attempt in range(1, self._retry.max_attempts + 1):
            try:
                result = await fn(*args, **kwargs)
                async with self._lock:
                    self._on_success()
                return result
            except CircuitOpenError:
                raise
            except Exception as exc:
                last_exc = exc
                logger.warning(
                    "resilient_retry",
                    node=self._node_name,
                    attempt=attempt,
                    max_attempts=self._retry.max_attempts,
                    error=str(exc),
                )
                if attempt < self._retry.max_attempts:
                    delay = min(
                        self._retry.initial_delay_ms
                        * (self._retry.backoff_multiplier ** (attempt - 1)),
                        self._retry.max_delay_ms,
                    )
                    await asyncio.sleep(delay / 1000)

        # All retries exhausted.
        async with self._lock:
            self._on_failure()
        logger.error(
            "resilient_circuit_failure",
            node=self._node_name,
            failure_count=self._state.failure_count,
        )
        if last_exc:
            raise last_exc
        return None

    async def _check_circuit(self) -> None:
        """Check + transition circuit state before a call."""
        if self._state.state == "open":
            elapsed = time.monotonic() - self._state.opened_at
            if elapsed >= self._cb_config.recovery_timeout_ms / 1000:
                self._state.state = "half_open"
                self._state.half_open_calls = 0
                logger.info("circuit_half_open", node=self._node_name)
            else:
                raise CircuitOpenError(self._node_name)
        if self._state.state == "half_open":
            if self._state.half_open_calls >= self._cb_config.half_open_max_calls:
                raise CircuitOpenError(self._node_name)
            self._state.half_open_calls += 1

    def _on_success(self) -> None:
        """Reset on success."""
        if self._state.state != "closed":
            logger.info("circuit_closed", node=self._node_name)
        self._state = CircuitBreakerState()

    def _on_failure(self) -> None:
        """Increment failure count; open circuit if threshold reached.

        In ``half_open`` a single failed probe re-opens the circuit
        immediately (the probe is the only call allowed through, so its
        failure means the dependency is still unhealthy — HLD §15.3).
        Without this special case the breaker would remain ``half_open``
        forever because ``failure_count`` was reset on the close→half_open
        transition and can never reach ``failure_threshold`` inside the
        single-probe half-open window.
        """
        self._state.failure_count += 1
        if self._state.state == "half_open" or (
            self._state.failure_count >= self._cb_config.failure_threshold
        ):
            self._state.state = "open"
            self._state.opened_at = time.monotonic()
            logger.warning(
                "circuit_opened",
                node=self._node_name,
                failure_count=self._state.failure_count,
            )


def make_resilient_node(
    fn: Callable[..., Awaitable[Any]],
    *,
    node_name: str,
    retry_policy: RetryPolicy | None = None,
    cb_config: CircuitBreakerConfig | None = None,
) -> Callable[..., Awaitable[Any]]:
    """Convenience: wrap a node callable with default resilience settings."""
    resilient = Resilient(retry_policy, cb_config, node_name=node_name)
    return resilient.wrap(fn)

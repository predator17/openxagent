"""Resilience layer -- retry + circuit-breaker decorator (TASK-038).

Wraps node callables with retry-on-failure + circuit-breaker per HLD §15.
Loads defaults from ``config/resilience-v1.0.yaml``, honors
``retryable_exceptions``, and NEVER retries ``BudgetExceededError`` or
``CircuitOpenError``.

References:
    - PRD §Error Handling (retry up to 3x, fallback chain, notify on exhaust)
    - HLD §15.1 (failure-mode -> recovery mapping), §15.2 (general patterns)
    - HLD §15.3 (resilience topology: Function -> Retry -> CircuitBreaker)
"""

from __future__ import annotations

import asyncio
from dataclasses import dataclass
import pathlib
import time
from typing import TYPE_CHECKING, Any

import structlog
import yaml

from pred17ator.models.errors import BudgetExceededError, Pred17atorError

if TYPE_CHECKING:
    from collections.abc import Awaitable, Callable

logger = structlog.get_logger(__name__)

_DEFAULT_RETRY: dict[str, Any] = {
    "max_attempts": 3,
    "initial_delay_ms": 1000,
    "backoff_multiplier": 2.0,
    "max_delay_ms": 30000,
    "retryable_exceptions": [],
}
_DEFAULT_CB: dict[str, Any] = {
    "failure_threshold": 5,
    "recovery_timeout_ms": 60000,
    "half_open_max_calls": 1,
}


@dataclass
class RetryPolicy:
    """Retry configuration (HLD §15.1)."""

    max_attempts: int = 3
    initial_delay_ms: int = 1000
    backoff_multiplier: float = 2.0
    max_delay_ms: int = 30000
    retryable_exceptions: tuple[str, ...] = ()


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
    """Load retry + circuit-breaker config from YAML (``config/resilience-v1.0.yaml``)."""
    # File lives at <repo>/src/pred17ator/tools/resilience.py -> parents[3] is <repo>.
    p = (
        pathlib.Path(path)
        if path
        else pathlib.Path(__file__).resolve().parents[3] / "config" / "resilience-v1.0.yaml"
    )
    if p.exists():
        with p.open("r", encoding="utf-8") as f:
            raw = yaml.safe_load(f) or {}
        retry_data = {**_DEFAULT_RETRY, **(raw.get("retry") or {})}
        cb_data = {**_DEFAULT_CB, **(raw.get("circuit_breaker") or {})}
    else:
        logger.warning("resilience_config_missing_using_defaults", path=str(p))
        retry_data = _DEFAULT_RETRY
        cb_data = _DEFAULT_CB

    retryable = tuple(str(name) for name in (retry_data.get("retryable_exceptions") or ()))
    return (
        RetryPolicy(
            max_attempts=int(retry_data["max_attempts"]),
            initial_delay_ms=int(retry_data["initial_delay_ms"]),
            backoff_multiplier=float(retry_data["backoff_multiplier"]),
            max_delay_ms=int(retry_data["max_delay_ms"]),
            retryable_exceptions=retryable,
        ),
        CircuitBreakerConfig(
            failure_threshold=int(cb_data["failure_threshold"]),
            recovery_timeout_ms=int(cb_data["recovery_timeout_ms"]),
            half_open_max_calls=int(cb_data["half_open_max_calls"]),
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

    def _is_retryable(self, exc: Exception) -> bool:
        """Return True iff *exc* is eligible for retry under ``self._retry``."""
        if isinstance(exc, (CircuitOpenError, BudgetExceededError)):
            return False
        if isinstance(exc, Pred17atorError) and not exc.envelope.retryable:
            return False
        if not self._retry.retryable_exceptions:
            return True
        mro_names = {cls.__name__ for cls in type(exc).__mro__}
        return bool(mro_names & set(self._retry.retryable_exceptions))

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
            except CircuitOpenError, BudgetExceededError:
                raise
            except Exception as exc:
                last_exc = exc
                if not self._is_retryable(exc):
                    async with self._lock:
                        self._on_failure()
                    raise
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
        """Increment failure count; open circuit if threshold reached."""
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

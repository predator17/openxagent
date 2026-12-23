"""Fallback chain traversal for LLM calls.

Implements the retry-and-fallback logic specified in ADR-0009.
When the primary model fails with a retryable error (rate-limit, timeout,
5xx), the chain walks to the next model. The chain order is frozen at
config-load time and must not be reordered at runtime (AT-080).

References:
    - ADR-0009 (fallback chain order frozen)
    - ADR-0010 (high-stakes model preference)
    - Doc #7 section 20
    - Doc #9 section 6
"""

from __future__ import annotations

from contextlib import suppress
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any

from openxagent.models.base import ModelId, StrictModel
from openxagent.models.errors import (
    BudgetExceededError,
    ErrorEnvelope,
    LLMError,
    RateLimitError,
)

if TYPE_CHECKING:
    from collections.abc import Callable, Coroutine


class FallbackConfig(StrictModel):
    """Retry configuration for fallback chain traversal.

    Attributes:
        max_retries: Maximum number of models tried across the chain.
            Defaults to 5 so multi-model fallback chains are not prematurely
            truncated.
        structured_output_retries: Retries on the *same* model when
            structured-output schema validation fails.
    """

    max_retries: int = 5
    structured_output_retries: int = 1


class FallbackChain:
    """Traverses a fallback chain of model IDs, retrying on transient errors.

    The chain order is *frozen* per ADR-0009 / AT-080. This class never
    reorders the chain; it simply walks it left-to-right.

    Args:
        config: Retry configuration. Uses sensible defaults when ``None``.
    """

    def __init__(self, config: FallbackConfig | None = None) -> None:
        """Initialise with optional retry configuration."""
        self._config = config or FallbackConfig()

    async def execute(
        self,
        chain: list[ModelId],
        call_fn: Callable[[ModelId], Coroutine[Any, Any, Any]],
    ) -> tuple[Any, list[ModelId]]:
        """Walk the fallback chain, awaiting *call_fn* for each model.

        Args:
            chain: Ordered list of model IDs (primary first).
            call_fn: Async callable that takes a ModelId and returns
                an awaitable yielding the LLM result. Should raise on
                failure.

        Returns:
            Tuple of (result, models_tried). *models_tried* lists
            every model that was attempted *before* the successful one.

        Raises:
            BudgetExceededError: Propagated immediately without fallback.
            LLMError: When every model in the chain has been exhausted
                (or *max_retries* reached) without success.
        """
        if not chain:
            raise LLMError(
                ErrorEnvelope(
                    code="llm.fallback_exhausted",
                    message="Fallback chain is empty -- no models available",
                    severity="high",
                    retryable=False,
                    occurred_at=datetime.now(UTC),
                )
            )

        tried: list[ModelId] = []
        attempts = 0
        last_error: Exception | None = None

        for model_id in chain:
            if attempts >= self._config.max_retries:
                break
            try:
                result = await call_fn(model_id)
                return result, list(tried)
            except BudgetExceededError:
                raise
            except Exception as exc:
                last_error = exc
                if not self._is_retryable(exc):
                    raise
                tried.append(model_id)
                attempts += 1

        if last_error is not None and isinstance(last_error, LLMError):
            raise last_error
        raise LLMError(
            ErrorEnvelope(
                code="llm.fallback_exhausted",
                message="All models in fallback chain exhausted",
                severity="high",
                retryable=False,
                occurred_at=datetime.now(UTC),
            )
        )

    @staticmethod
    def _is_retryable(error: Exception) -> bool:
        """Classify whether *error* warrants a fallback attempt.

        ``BudgetExceededError`` is NEVER retryable. Uses
        ``ErrorEnvelope.retryable`` for ``LLMError`` instances;
        ``isinstance`` checks for other known transient errors.
        """
        if isinstance(error, BudgetExceededError):
            return False
        if isinstance(error, LLMError) and hasattr(error, "envelope"):
            return error.envelope.retryable
        return isinstance(error, RateLimitError | TimeoutError)


# ---------------------------------------------------------------------------
# Error classification helper (used by gateway.py)
# Each attribute lookup is isolated so one missing symbol never blanks others.
# ---------------------------------------------------------------------------


def _load_litellm_exc(attr: str) -> tuple[type[Exception], ...]:
    """Safely load a single exception class from ``litellm``."""
    with suppress(ImportError, AttributeError):
        import litellm as _litellm  # noqa: PLC0415

        cls = getattr(_litellm, attr, None)
        if isinstance(cls, type) and issubclass(cls, Exception):
            return (cls,)
    return ()


_CONTEXT_WINDOW_ERRORS: tuple[type[Exception], ...] = _load_litellm_exc(
    "ContextWindowExceededError"
)
_RATE_LIMIT_ERRORS: tuple[type[Exception], ...] = _load_litellm_exc("RateLimitError")
_TIMEOUT_ERRORS: tuple[type[Exception], ...] = _load_litellm_exc("Timeout")
_AUTH_ERRORS: tuple[type[Exception], ...] = _load_litellm_exc("AuthenticationError")
_BAD_REQUEST_ERRORS: tuple[type[Exception], ...] = _load_litellm_exc("BadRequestError")


def classify_litellm_error(exc: Exception) -> str:
    """Map a LiteLLM exception to an error code from ERROR_CODES.

    Audit F-39: permanent failures (auth, bad request) get distinct
    non-retryable codes; the catch-all is ``llm.provider_error``
    (retryable transient), NOT ``llm.fallback_exhausted`` -- that code
    is reserved for actual chain exhaustion.
    """
    if isinstance(exc, _CONTEXT_WINDOW_ERRORS):
        return "llm.context_too_long"
    if isinstance(exc, _AUTH_ERRORS):
        return "llm.auth_failed"
    if isinstance(exc, _BAD_REQUEST_ERRORS):
        return "llm.bad_request"
    if isinstance(exc, _TIMEOUT_ERRORS):
        return "llm.timeout"
    if isinstance(exc, _RATE_LIMIT_ERRORS):
        return "llm.rate_limited"
    return "llm.provider_error"

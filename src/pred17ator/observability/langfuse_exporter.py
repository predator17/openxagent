"""Langfuse exporter with 10% sampling and PII redaction.

Provides ``TraceSampler`` for deterministic 10% sampling,
``CostTags`` for LiteLLM budget tags, ``LangfuseExporter`` wrapping
the langfuse SDK with integrated PII scrubbing, and ``NullExporter``
as a no-op fallback when langfuse is not installed.

References:
    - Doc #12 §18 (Observability Privacy — Langfuse)
    - Doc #12 §18.2 (Sampling policy — 10% prod + 100% on ERROR)
    - Doc #13 §11 (Observability integration)
    - ADR-0019
"""

from __future__ import annotations

from contextlib import contextmanager, suppress
import hashlib
from typing import Any, TypedDict

import structlog

from pred17ator.observability.redaction import PIIScrubber

logger = structlog.get_logger()

# ---------------------------------------------------------------------------
# Conditional langfuse import
# ---------------------------------------------------------------------------

try:
    import langfuse

    _LANGFUSE_AVAILABLE = True
except ImportError:
    _LANGFUSE_AVAILABLE = False


# ---------------------------------------------------------------------------
# TraceSampler — 10% deterministic sampling
# ---------------------------------------------------------------------------

_SAMPLING_DIVISOR = 10


class TraceSampler:
    """Deterministic 10% trace sampler based on thread_id hash.

    Sampling decision: ``int(sha256(thread_id).hexdigest(), 16) % 10 == 0``
    means sampled. Uses SHA-256 so the decision is stable across processes
    (Python's built-in ``hash()`` is randomised via ``PYTHONHASHSEED`` and
    cannot satisfy the deterministic-sampling contract).

    Three override conditions force 100% capture:
    - ``level`` is ``"ERROR"`` or ``"WARN"`` — always sample errors/warnings.
    - ``safety_blocked == True`` — always sample safety blocks.
    - ``env == "eval"`` — always sample eval/calibration runs.

    References:
        - Doc #12 §18.2 (Sampling policy)
        - Doc #13 §11.5 (Errors and Safety blocks: 100%)
    """

    def should_sample(
        self,
        thread_id: str,
        *,
        level: str | None = None,
        safety_blocked: bool = False,
        env: str | None = None,
    ) -> bool:
        """Return True if this thread should be traced.

        Args:
            thread_id: LangGraph thread identifier.
            level: Log level string (e.g. ``"ERROR"``, ``"WARN"``).
            safety_blocked: Whether the safety gate blocked content.
            env: Environment tag (``"eval"`` forces 100% sampling).

        Returns:
            True if the span should be exported to Langfuse.
        """
        if env == "eval":
            return True
        if level is not None and level.upper() in ("ERROR", "WARN"):
            return True
        if safety_blocked:
            return True
        digest = int(hashlib.sha256(thread_id.encode("utf-8")).hexdigest(), 16)
        return digest % _SAMPLING_DIVISOR == 0


# ---------------------------------------------------------------------------
# CostTags — TypedDict for LiteLLM budget attribution
# ---------------------------------------------------------------------------


class _RequiredCostTags(TypedDict):
    """Required keys for CostTags."""

    thread_id: str
    agent: str
    campaign_id: str


class _OptionalCostTags(TypedDict, total=False):
    """Optional keys for CostTags."""

    model: str
    prompt_version: str
    phase: str
    iteration: int


class CostTags(_RequiredCostTags, _OptionalCostTags):
    """Budget attribution tags for LiteLLM cost tracking.

    Required keys: ``thread_id``, ``agent``, ``campaign_id``.
    Optional keys: ``model``, ``prompt_version``, ``phase``,
    ``iteration``.

    References:
        - Doc #11 §16.3 (Cost ledger tags)
        - Doc #13 §4.3 (Thread cost tags)
    """


_ReqKeys = _RequiredCostTags.__annotations__.keys()
_REQUIRED_COST_TAG_KEYS: frozenset[str] = frozenset(_ReqKeys)

_MISSING_KEYS_MSG = "CostTags missing required keys: {keys}"


def validate_cost_tags(tags: dict[str, Any]) -> CostTags:
    """Validate that *tags* contains all required CostTags keys.

    Args:
        tags: Dictionary to validate as CostTags.

    Returns:
        The input dict typed as CostTags.

    Raises:
        ValueError: If any required key is missing.
    """
    missing = _REQUIRED_COST_TAG_KEYS - tags.keys()
    if missing:
        raise ValueError(_MISSING_KEYS_MSG.format(keys=sorted(missing)))
    return tags  # type: ignore[return-value]


# ---------------------------------------------------------------------------
# LangfuseExporter — wraps langfuse SDK with PII scrubbing
# ---------------------------------------------------------------------------


class LangfuseExporter:
    """Langfuse SDK wrapper with integrated PII scrubbing.

    Uses ``PIIScrubber`` as a pre-export filter on all span data.
    Provides ``flush()`` and ``shutdown()`` methods for graceful
    teardown.

    If the langfuse SDK is not installed, methods are no-ops.
    """

    def __init__(self) -> None:
        """Initialise the exporter with a PIIScrubber and TraceSampler."""
        self._scrubber: PIIScrubber = PIIScrubber()
        self._sampler: TraceSampler = TraceSampler()
        self._client: Any = None
        if _LANGFUSE_AVAILABLE:
            with suppress(Exception):
                self._client = langfuse.Langfuse()

    def flush(self) -> None:
        """Flush pending spans to the Langfuse backend."""
        if self._client is not None:
            with suppress(Exception):
                self._client.flush()

    def shutdown(self) -> None:
        """Gracefully shut down the Langfuse client."""
        if self._client is not None:
            with suppress(Exception):
                self._client.shutdown()

    @contextmanager
    def trace(
        self,
        name: str,
        *,
        thread_id: str,
        tags: dict[str, Any] | None = None,
        level: str | None = None,
        safety_blocked: bool = False,
        **kwargs: Any,  # noqa: ANN401
    ) -> Any:  # noqa: ANN401
        """Context manager for a traced span.

        Only emits if the sampler decides to sample this thread.

        Args:
            name: Span name (e.g. agent name).
            thread_id: Thread identifier for sampling decision.
            tags: CostTags or similar metadata.
            level: Log level for sampling override.
            safety_blocked: Safety gate status for override.
            **kwargs: Additional span attributes.
        """
        do_sample = self._sampler.should_sample(
            thread_id, level=level, safety_blocked=safety_blocked
        )
        if not do_sample:
            yield None
            return

        if self._client is None:
            yield None
            return

        # Scrub any PII from tags before export
        # Doc #12 §18.1: failure to redact → drop span + alert
        try:
            safe_tags = self._scrub_tags(tags) if tags else {}
            safe_name = self._scrubber.scrub(name)
        except Exception:
            logger.warning(
                "RedactionFailed",
                span_name=name,
                action="dropping_span",
            )
            yield None
            return

        try:
            trace_obj = self._client.trace(
                name=safe_name,
                metadata=safe_tags,
                **kwargs,
            )
            yield trace_obj
        except Exception:
            yield None

    def _scrub_tags(self, tags: dict[str, Any]) -> dict[str, Any]:
        """Scrub PII from tag values before export.

        Args:
            tags: Dictionary of tag key-value pairs.

        Returns:
            Dictionary with PII redacted from string values.
        """
        safe: dict[str, Any] = {}
        for key, value in tags.items():
            if isinstance(value, str):
                safe[key] = self._scrubber.scrub(value)
            else:
                safe[key] = value
        return safe


# ---------------------------------------------------------------------------
# NullExporter — no-op fallback
# ---------------------------------------------------------------------------


class NullExporter:
    """No-op exporter when langfuse SDK is not installed.

    All methods are no-ops. Used as a fallback to keep the rest of
    the codebase importable without ``[obs]`` extras.
    """

    def flush(self) -> None:
        """No-op flush."""

    def shutdown(self) -> None:
        """No-op shutdown."""

    @contextmanager
    def trace(
        self,
        name: str,  # noqa: ARG002
        *,
        thread_id: str,  # noqa: ARG002
        tags: dict[str, Any] | None = None,  # noqa: ARG002
        level: str | None = None,  # noqa: ARG002
        safety_blocked: bool = False,  # noqa: ARG002
        **kwargs: Any,  # noqa: ANN401, ARG002
    ) -> Any:  # noqa: ANN401
        """No-op trace context manager.

        Yields None so callers can use it in a with-statement
        without errors.
        """
        yield None

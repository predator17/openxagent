"""LLM Gateway request/response models (Doc #7 section 20).

Typed envelopes for LLM calls with strict validation, dual-provider support
(``openrouter`` | ``gemini``), maximum-first reasoning effort control, cost
tracking, and fallback-chain metadata.

References:
    - Doc #7 section 20
    - ADR-0009, ADR-0010
"""

from __future__ import annotations

from datetime import UTC, datetime
import json
import time
from types import SimpleNamespace
from typing import Any, Literal

from pydantic import Field, ValidationError

from pred17ator.llm._json_fixer import (
    extract_and_fix_json,
    parse_llm_json,
    strip_thinking_tags,
)
from pred17ator.models.activity import emit_activity
from pred17ator.models.base import CostBreakdown, ModelId, StrictModel
from pred17ator.models.errors import ErrorEnvelope, LLMError

LLMProvider = Literal["openrouter", "gemini"]
ReasoningEffort = Literal["none", "minimal", "low", "medium", "high", "xhigh", "max"]

_STREAM_FLUSH_CHARS = 60
_STREAM_FLUSH_INTERVAL_S = 0.10

__all__ = [
    "LLMProvider",
    "LLMRequest",
    "LLMResponse",
    "ReasoningEffort",
    "StreamDeltaBuffer",
    "build_streamed_response",
    "extract_and_fix_json",
    "extract_thinking_delta",
    "extract_usage_cost_from_chunk",
    "is_async_stream",
    "is_streaming_unsupported_error",
    "map_finish_reason",
    "parse_llm_json",
    "strip_thinking_tags",
    "validate_structured_output",
]


class LLMRequest(StrictModel):
    """Typed LLM request envelope.

    Attributes:
        messages: Chat messages as role/content dicts.
        model_id: Primary model slug (e.g. ``"google/gemini-4-neon"``).
        temperature: Sampling temperature, clamped to [0.0, 2.0].
        max_tokens: Maximum tokens in the response.
        timeout_s: Per-request timeout in seconds.
        tags: LiteLLM cost attribution tags.
        response_schema_name: Class name string for structured output
            (not a type field -- Pydantic strict can't serialize type objects).
        seed: Optional deterministic sampling seed.
        reasoning_effort: Reasoning/thinking effort level. ``None`` inherits
            ``LLMGateway.thinking_level`` (which defaults to ``"max"``).
        provider: Optional provider override (``"openrouter"`` | ``"gemini"``).
            ``None`` inherits ``LLMGateway.provider``.
    """

    messages: list[dict[str, str]] = Field(min_length=1)
    model_id: ModelId
    temperature: float = Field(ge=0.0, le=2.0, default=0.2)
    max_tokens: int = Field(ge=1, le=200_000, default=4096)
    timeout_s: float = Field(ge=1.0, default=60.0)
    tags: list[str] = Field(default_factory=list)
    response_schema_name: str | None = None
    seed: int | None = None
    reasoning_effort: ReasoningEffort | None = None
    provider: LLMProvider | None = None


class LLMResponse(StrictModel):
    """Typed LLM response envelope.

    Attributes:
        content: Text response or parsed dict for structured output.
        model_used: The model that actually responded (may differ from
            request due to fallback).
        tool_calls: Any tool calls in the response.
        cost: Detailed cost breakdown from OpenRouter/Gemini/LiteLLM.
        finish_reason: Why the model stopped generating.
        fallback_chain_used: Models attempted before the successful one.
    """

    content: str | dict[str, Any]
    model_used: ModelId
    tool_calls: list[dict[str, Any]] = Field(default_factory=list)
    cost: CostBreakdown
    finish_reason: Literal[
        "stop",
        "length",
        "tool_calls",
        "content_filter",
        "error",
    ]
    fallback_chain_used: list[ModelId] = Field(default_factory=list)


# ---------------------------------------------------------------------------
# Finish-reason mapping
# ---------------------------------------------------------------------------

_FINISH_REASON_MAP: dict[str, str] = {
    "stop": "stop",
    "length": "length",
    "max_tokens": "length",
    "tool_calls": "tool_calls",
    "content_filter": "content_filter",
}


def map_finish_reason(
    raw: str,
) -> Literal["stop", "length", "tool_calls", "content_filter", "error"]:
    """Map a LiteLLM finish-reason string to our literal enum."""
    return _FINISH_REASON_MAP.get(raw.lower(), "error")  # type: ignore[return-value]


# ---------------------------------------------------------------------------
# Structured-output validation
# ---------------------------------------------------------------------------


def _attach_validation_context(
    err: LLMError,
    *,
    cost_usd: float,
    finish_reason: str | None,
    reasoning_tokens: int,
    max_tokens: int,
    empty_content: bool,
) -> LLMError:
    """Attach diagnostic token/truncation metadata onto a validation ``LLMError``."""
    err.cost_usd = cost_usd  # type: ignore[attr-defined]
    err.finish_reason = finish_reason  # type: ignore[attr-defined]
    err.reasoning_tokens = reasoning_tokens  # type: ignore[attr-defined]
    err.max_tokens = max_tokens  # type: ignore[attr-defined]
    err.empty_content = empty_content  # type: ignore[attr-defined]
    return err


def validate_structured_output(
    content: str,
    schema: type[StrictModel],
    *,
    cost_usd: float = 0.0,
    finish_reason: str | None = None,
    reasoning_tokens: int = 0,
    max_tokens: int = 0,
) -> dict[str, Any]:
    """Validate parsed JSON against a Pydantic model.

    Applies resilient JSON extraction (stripping ``<thinking>`` blocks,
    markdown fences, surrounding prose, and trailing commas) before strict
    Pydantic validation. Attaches ``cost_usd``, ``finish_reason``,
    ``reasoning_tokens``, ``max_tokens``, and ``empty_content`` to raised
    ``LLMError`` instances so retry loops can detect token starvation and
    account for wasted spend.

    Args:
        content: Raw JSON string from LLM response.
        schema: Pydantic StrictModel class for validation.
        cost_usd: Spend already incurred by this failed attempt.
        finish_reason: Normalised provider finish reason for this attempt.
        reasoning_tokens: Reasoning/thinking tokens consumed by this attempt.
        max_tokens: Effective max_tokens budget sent for this attempt.

    Returns:
        Validated model as a dict.

    Raises:
        LLMError: On JSON parse or schema validation failure (with
            ``err.cost_usd`` and truncation metadata attached).
    """
    empty_content = not content.strip()
    try:
        parsed = parse_llm_json(content)
    except json.JSONDecodeError as exc:
        err = _attach_validation_context(
            LLMError(
                ErrorEnvelope(
                    code="llm.validation_failed",
                    message=f"Invalid JSON in structured output: {exc}",
                    severity="high",
                    retryable=True,
                    occurred_at=datetime.now(UTC),
                )
            ),
            cost_usd=cost_usd,
            finish_reason=finish_reason,
            reasoning_tokens=reasoning_tokens,
            max_tokens=max_tokens,
            empty_content=empty_content,
        )
        raise err from exc

    try:
        instance = schema.model_validate(parsed)
    except ValidationError as exc:
        parts: list[str] = []
        for item in exc.errors(include_url=False, include_input=False):
            loc = ".".join(str(seg) for seg in item.get("loc", ())) or "<root>"
            err_msg = str(item.get("msg", "invalid value"))
            err_type = str(item.get("type", ""))
            parts.append(f"{loc}: {err_msg} ({err_type})" if err_type else f"{loc}: {err_msg}")
        summary = "; ".join(parts) if parts else str(exc)
        err = _attach_validation_context(
            LLMError(
                ErrorEnvelope(
                    code="llm.validation_failed",
                    message=f"Schema validation failed: {summary}",
                    severity="high",
                    retryable=True,
                    occurred_at=datetime.now(UTC),
                )
            ),
            cost_usd=cost_usd,
            finish_reason=finish_reason,
            reasoning_tokens=reasoning_tokens,
            max_tokens=max_tokens,
            empty_content=empty_content,
        )
        raise err from exc
    except Exception as exc:
        err = _attach_validation_context(
            LLMError(
                ErrorEnvelope(
                    code="llm.validation_failed",
                    message=f"Schema validation failed: {exc}",
                    severity="high",
                    retryable=True,
                    occurred_at=datetime.now(UTC),
                )
            ),
            cost_usd=cost_usd,
            finish_reason=finish_reason,
            reasoning_tokens=reasoning_tokens,
            max_tokens=max_tokens,
            empty_content=empty_content,
        )
        raise err from exc

    return instance.model_dump()


# ---------------------------------------------------------------------------
# Streaming helpers (thinking & content delta extraction + throttling)
# ---------------------------------------------------------------------------


def _get_field(obj: Any, key: str) -> Any:  # noqa: ANN401
    """Safely read attribute or mapping key *key* from *obj*."""
    if obj is None:
        return None
    if isinstance(obj, dict):
        return obj.get(key)
    return getattr(obj, key, None)


def _extract_reasoning_details_text(details: Any) -> str:  # noqa: ANN401
    """Concatenate text/summary items from OpenRouter ``reasoning_details`` list."""
    if not isinstance(details, list):
        return ""
    parts: list[str] = []
    for item in details:
        if isinstance(item, str) and item:
            parts.append(item)
            continue
        if isinstance(item, dict) or hasattr(item, "text") or hasattr(item, "summary"):
            for field_name in ("text", "summary", "content"):
                val = _get_field(item, field_name)
                if isinstance(val, str) and val:
                    parts.append(val)
                    break
    return "".join(parts)


def extract_thinking_delta(delta: Any) -> str:  # noqa: ANN401
    """Extract incremental reasoning/thinking text from a stream delta or message.

    Checks ``reasoning_content``, ``reasoning``, ``reasoning_details`` (text /
    summary items), and ``provider_specific_fields`` in priority order,
    returning the first non-empty string so mirrored fields never duplicate.
    """
    if delta is None:
        return ""
    for field_name in ("reasoning_content", "reasoning"):
        val = _get_field(delta, field_name)
        if isinstance(val, str) and val:
            return val

    details_text = _extract_reasoning_details_text(_get_field(delta, "reasoning_details"))
    if details_text:
        return details_text

    provider_fields = _get_field(delta, "provider_specific_fields")
    if isinstance(provider_fields, dict):
        for field_name in ("reasoning_content", "reasoning"):
            val = provider_fields.get(field_name)
            if isinstance(val, str) and val:
                return val
        nested_details = _extract_reasoning_details_text(provider_fields.get("reasoning_details"))
        if nested_details:
            return nested_details

    return ""


def is_async_stream(obj: Any) -> bool:  # noqa: ANN401
    """Return ``True`` for genuine async iterators, excluding mocked ModelResponses."""
    if obj is None or isinstance(obj, (dict, list, str, bytes)):
        return False
    # Non-streaming ModelResponse instances (real or MagicMock) expose a choices list.
    if isinstance(getattr(obj, "choices", None), list):
        return False
    return hasattr(obj, "__aiter__")


def is_streaming_unsupported_error(exc: Exception) -> bool:
    """Detect provider errors indicating ``stream=True`` / ``stream_options`` is unsupported."""
    cls_name = type(exc).__name__.lower()
    msg = str(exc).lower()
    if "unsupportedparams" in cls_name:
        return True
    if isinstance(exc, NotImplementedError) and "stream" in msg:
        return True
    mentions_stream = "stream_options" in msg or "stream" in msg
    unsupported_hint = any(
        hint in msg
        for hint in (
            "unsupported",
            "not supported",
            "does not support",
            "unrecognized",
            "unknown field",
            "unknown parameter",
            "additional properties",
            "invalid_argument",
        )
    )
    return mentions_stream and unsupported_hint


def extract_usage_cost_from_chunk(chunk: Any) -> float | None:  # noqa: ANN401
    """Read ``_hidden_params['response_cost']`` from a stream chunk if present."""
    hidden = getattr(chunk, "_hidden_params", None)
    if isinstance(hidden, dict):
        raw = hidden.get("response_cost")
        if isinstance(raw, (int, float)) and not isinstance(raw, bool) and float(raw) > 0.0:
            return float(raw)
    return None


def build_streamed_response(
    *,
    content: str,
    reasoning_content: str,
    finish_reason: str,
    model: str,
    usage: Any,  # noqa: ANN401
    hidden_params: dict[str, Any],
) -> SimpleNamespace:
    """Synthesise a LiteLLM-compatible response object from consumed stream chunks."""
    message = SimpleNamespace(
        content=content,
        reasoning_content=reasoning_content or None,
    )
    choice = SimpleNamespace(
        message=message,
        finish_reason=finish_reason or "stop",
    )
    return SimpleNamespace(
        choices=[choice],
        model=model,
        usage=usage,
        _hidden_params=hidden_params,
    )


class StreamDeltaBuffer:
    """Throttles streamed text deltas, flushing every ~60 chars or ~100ms."""

    def __init__(
        self,
        *,
        kind: Literal["thinking_delta", "token_delta"],
        title: str,
        node: str | None,
        meta: dict[str, Any],
        char_threshold: int = _STREAM_FLUSH_CHARS,
        interval_s: float = _STREAM_FLUSH_INTERVAL_S,
    ) -> None:
        """Initialise the throttle buffer."""
        self._kind = kind
        self._title = title
        self._node = node
        self._meta = meta
        self._char_threshold = char_threshold
        self._interval_s = interval_s
        self._parts: list[str] = []
        self._buffered_chars = 0
        self._last_flush = time.monotonic()

    def push(self, text: str) -> None:
        """Append *text* and emit a throttled event once a flush threshold is hit."""
        if not text:
            return
        self._parts.append(text)
        self._buffered_chars += len(text)
        now = time.monotonic()
        if (
            self._buffered_chars >= self._char_threshold
            or (now - self._last_flush) >= self._interval_s
        ):
            self.flush()

    def flush(self) -> None:
        """Emit any remaining buffered text immediately."""
        if not self._parts:
            return
        delta = "".join(self._parts)
        self._parts.clear()
        self._buffered_chars = 0
        self._last_flush = time.monotonic()
        emit_activity(
            self._kind,
            self._title,
            node=self._node,
            delta=delta,
            meta=self._meta,
        )

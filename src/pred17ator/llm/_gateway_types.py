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
from typing import Any, Literal

from pydantic import Field, ValidationError

from pred17ator.llm._json_fixer import (
    extract_and_fix_json,
    parse_llm_json,
    strip_thinking_tags,
)
from pred17ator.models.base import CostBreakdown, ModelId, StrictModel
from pred17ator.models.errors import ErrorEnvelope, LLMError

LLMProvider = Literal["openrouter", "gemini"]
ReasoningEffort = Literal["none", "minimal", "low", "medium", "high", "xhigh", "max"]

__all__ = [
    "LLMProvider",
    "LLMRequest",
    "LLMResponse",
    "ReasoningEffort",
    "extract_and_fix_json",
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


def validate_structured_output(
    content: str,
    schema: type[StrictModel],
    *,
    cost_usd: float = 0.0,
) -> dict[str, Any]:
    """Validate parsed JSON against a Pydantic model.

    Applies resilient JSON extraction (stripping ``<thinking>`` blocks,
    markdown fences, surrounding prose, and trailing commas) before strict
    Pydantic validation. Attaches ``cost_usd`` to raised ``LLMError`` instances
    so retry loops can account for wasted spend.

    Args:
        content: Raw JSON string from LLM response.
        schema: Pydantic StrictModel class for validation.
        cost_usd: Spend already incurred by this failed attempt.

    Returns:
        Validated model as a dict.

    Raises:
        LLMError: On JSON parse or schema validation failure (with
            ``err.cost_usd`` attached).
    """
    try:
        parsed = parse_llm_json(content)
    except json.JSONDecodeError as exc:
        err = LLMError(
            ErrorEnvelope(
                code="llm.validation_failed",
                message=f"Invalid JSON in structured output: {exc}",
                severity="high",
                retryable=True,
                occurred_at=datetime.now(UTC),
            )
        )
        err.cost_usd = cost_usd  # type: ignore[attr-defined]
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
        err = LLMError(
            ErrorEnvelope(
                code="llm.validation_failed",
                message=f"Schema validation failed: {summary}",
                severity="high",
                retryable=True,
                occurred_at=datetime.now(UTC),
            )
        )
        err.cost_usd = cost_usd  # type: ignore[attr-defined]
        raise err from exc
    except Exception as exc:
        err = LLMError(
            ErrorEnvelope(
                code="llm.validation_failed",
                message=f"Schema validation failed: {exc}",
                severity="high",
                retryable=True,
                occurred_at=datetime.now(UTC),
            )
        )
        err.cost_usd = cost_usd  # type: ignore[attr-defined]
        raise err from exc

    return instance.model_dump()

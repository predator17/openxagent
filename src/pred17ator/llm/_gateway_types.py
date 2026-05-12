"""LLM Gateway request/response models (Doc #7 section 20).

Typed envelopes for LLM calls with strict validation, cost tracking,
and fallback-chain metadata.  Also provides the structured-output
validation helper extracted from the gateway.

References:
    - Doc #7 section 20
    - ADR-0009, ADR-0010
"""

from __future__ import annotations

from datetime import UTC, datetime
import json
from typing import Any, Literal

from pydantic import Field

from pred17ator.models.base import CostBreakdown, ModelId, StrictModel
from pred17ator.models.errors import ErrorEnvelope, LLMError


class LLMRequest(StrictModel):
    """Typed LLM request envelope.

    Attributes:
        messages: Chat messages as role/content dicts.
        model_id: Primary model slug (e.g. ``"x-ai/grok-4"``).
        temperature: Sampling temperature, clamped to [0.0, 2.0].
        max_tokens: Maximum tokens in the response.
        timeout_s: Per-request timeout in seconds.
        tags: LiteLLM cost attribution tags.
        response_schema_name: Class name string for structured output
            (not a type field -- Pydantic strict can't serialize type objects).
    """

    messages: list[dict[str, str]] = Field(min_length=1)
    model_id: ModelId
    temperature: float = Field(ge=0.0, le=2.0, default=0.2)
    max_tokens: int = Field(ge=1, le=200_000, default=4096)
    timeout_s: float = Field(ge=1.0, default=60.0)
    tags: list[str] = Field(default_factory=list)
    response_schema_name: str | None = None
    seed: int | None = None


class LLMResponse(StrictModel):
    """Typed LLM response envelope.

    Attributes:
        content: Text response or parsed dict for structured output.
        model_used: The model that actually responded (may differ from
            request due to fallback).
        tool_calls: Any tool calls in the response.
        cost: Detailed cost breakdown from LiteLLM.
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
) -> dict[str, Any]:
    """Validate parsed JSON against a Pydantic model.

    Args:
        content: Raw JSON string from LLM response.
        schema: Pydantic StrictModel class for validation.

    Returns:
        Validated model as a dict.

    Raises:
        LLMError: On JSON parse or schema validation failure.
    """
    try:
        parsed = json.loads(content)
    except json.JSONDecodeError as exc:
        raise LLMError(
            ErrorEnvelope(
                code="llm.validation_failed",
                message=f"Invalid JSON in structured output: {exc}",
                severity="high",
                retryable=True,
                occurred_at=datetime.now(UTC),
            )
        ) from exc

    try:
        instance = schema.model_validate(parsed)
    except Exception as exc:
        raise LLMError(
            ErrorEnvelope(
                code="llm.validation_failed",
                message=f"Schema validation failed: {exc}",
                severity="high",
                retryable=True,
                occurred_at=datetime.now(UTC),
            )
        ) from exc

    return instance.model_dump()

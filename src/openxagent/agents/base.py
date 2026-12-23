"""Agent protocol and shared LLM/trace helpers for all specialist nodes.

Provides:
- :class:`AgentProtocol` — structural contract for LangGraph async nodes.
- :data:`DEFAULT_REASONING_MODEL` — unified ``google/gemini-4-neon`` default.
- :func:`complete_with_schema` — invokes ``LLMGateway.complete`` passing
  ``response_schema`` (and optional ``fallback_chain``) when supported.
- :func:`parse_llm_json` — strips Markdown code fences and extracts JSON.
- :func:`build_trace_from_response` — builds honest ``TraceMetadata`` from
  actual ``LLMResponse.cost`` and measured wall-clock latency.
"""

from __future__ import annotations

import inspect
import json
import re
from typing import TYPE_CHECKING, Any, Protocol, runtime_checkable

from openxagent.models.base import CostBreakdown, StrictModel, TraceMetadata

if TYPE_CHECKING:
    from uuid import UUID

    from openxagent.graph.state import GraphState

DEFAULT_REASONING_MODEL: str = "google/gemini-4-neon"

_FENCE_RE = re.compile(r"```(?:json)?\s*(.*?)\s*```", re.DOTALL | re.IGNORECASE)


@runtime_checkable
class AgentProtocol(Protocol):
    """Protocol implemented by every LangGraph specialist agent node."""

    async def __call__(self, state: GraphState) -> dict[str, Any]:
        """Execute one step against *state* and return a partial GraphState delta."""
        ...


async def complete_with_schema(
    gateway: Any,  # noqa: ANN401
    request: Any,  # noqa: ANN401
    *,
    response_schema: type[StrictModel] | None = None,
    fallback_chain: list[str] | None = None,
) -> Any:  # noqa: ANN401
    """Call ``gateway.complete`` passing ``response_schema`` & ``fallback_chain``.

    Gracefully supports both the real :class:`LLMGateway` (which accepts
    ``response_schema`` and ``fallback_chain``) and lightweight unit-test
    doubles whose ``complete`` method only accepts ``(request)``.
    """
    fn = gateway.complete
    kwargs: dict[str, Any] = {}
    try:
        sig = inspect.signature(fn)
        params = sig.parameters
        has_var_kw = any(p.kind == inspect.Parameter.VAR_KEYWORD for p in params.values())
        if response_schema is not None and (has_var_kw or "response_schema" in params):
            kwargs["response_schema"] = response_schema
        if fallback_chain is not None and (has_var_kw or "fallback_chain" in params):
            kwargs["fallback_chain"] = fallback_chain
    except ValueError, TypeError:
        if response_schema is not None:
            kwargs["response_schema"] = response_schema
        if fallback_chain is not None:
            kwargs["fallback_chain"] = fallback_chain
    return await fn(request, **kwargs)


def parse_llm_json(content: Any) -> Any:  # noqa: ANN401
    """Parse JSON from an LLM response, stripping Markdown fences if present."""
    if isinstance(content, (dict, list)):
        return content
    if not isinstance(content, str):
        return json.loads(json.dumps(content))

    text = content.strip()
    match = _FENCE_RE.search(text)
    if match:
        text = match.group(1).strip()

    try:
        return json.loads(text)
    except json.JSONDecodeError:
        # Extract first balanced JSON object or array as fallback
        for opener, closer in (("{", "}"), ("[", "]")):
            start = text.find(opener)
            end = text.rfind(closer)
            if start != -1 and end > start:
                try:
                    return json.loads(text[start : end + 1])
                except json.JSONDecodeError:
                    continue
        raise


def build_trace_from_response(
    *,
    run_uuid: UUID,
    node_name: str,
    response: Any,  # noqa: ANN401
    latency_ms: int,
    iteration: int = 0,
    media_usd: float = 0.0,
    tools_usd: float = 0.0,
) -> TraceMetadata:
    """Construct honest TraceMetadata from actual gateway cost & latency."""
    raw_cost = getattr(response, "cost", None)
    if isinstance(raw_cost, CostBreakdown):
        llm_usd = raw_cost.llm_usd
        model_id = raw_cost.model_id or getattr(response, "model_used", None)
    else:
        llm_usd = 0.0
        model_id = getattr(response, "model_used", None)

    total_usd = round(llm_usd + media_usd + tools_usd, 8)
    return TraceMetadata(
        run_id=run_uuid,
        node_name=node_name,
        iteration=max(0, iteration),
        cost=CostBreakdown(
            llm_usd=llm_usd,
            media_usd=media_usd,
            tools_usd=tools_usd,
            total_usd=total_usd,
            model_id=model_id,
        ),
        latency_ms=max(0, latency_ms),
    )

"""Researcher search helpers -- x_search tool resolution and execution.

Handles tool resolution, execution, and L1-L5 sanitization of web
search results. Extracted from researcher.py to keep file sizes
within Doc #6 limits.

References:
    - Doc #2 ss7.1-7.2
    - Doc #8 ss13.4, ss15-16
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

import structlog

from pred17ator.models.errors import BudgetExceededError, ToolNotAllowedError
from pred17ator.models.tools import XSearchInput

if TYPE_CHECKING:
    from uuid import UUID

    from pred17ator.models.scout import TopicProposal
    from pred17ator.models.tools import Tool, ToolEnvelope, XSearchOutput
    from pred17ator.safety.injection_guard import InjectionGuard
    from pred17ator.tools.registry import ToolRegistry

logger = structlog.get_logger(__name__)

_TOOL_NAME = "x.search"


async def call_search(
    proposal: TopicProposal,
    run_uuid: UUID,  # noqa: ARG001
    tool_registry: ToolRegistry,
    injection_guard: InjectionGuard,
    *,
    cost_tracker: Any | None = None,  # noqa: ANN401
    thread_id: str | None = None,
) -> str:
    """Call x_search tool for web results; sanitize with L1-L5.

    Args:
        proposal: TopicProposal to build search query from.
        run_uuid: Correlation ID for this run.
        tool_registry: Registry for resolving the x_search tool.
        injection_guard: Guard for L1-L5 sanitization of results.
        cost_tracker: Optional CostTracker bound onto XSearchTool when unset.
        thread_id: Optional campaign thread ID bound onto XSearchTool when unset.

    Returns:
        Sanitized search context string, or empty string on failure.
    """
    tool = resolve_tool(tool_registry)
    if tool is None:
        return ""
    bind_fn = getattr(tool, "bind_context", None)
    if callable(bind_fn):
        bind_fn(cost_tracker=cost_tracker, thread_id=thread_id)
    envelope = await execute_tool(tool, proposal)
    if envelope is None or not envelope.ok or envelope.value is None:
        return ""
    raw = envelope.value.model_dump_json()
    try:
        return injection_guard.check_clean(raw, source="external_web")
    except Exception:
        logger.warning("researcher_search_sanitization_blocked")
        return ""


def resolve_tool(
    tool_registry: ToolRegistry,
) -> Tool[Any, Any] | None:
    """Resolve and validate the x_search tool for researcher.

    Args:
        tool_registry: Registry for tool lookup.

    Returns:
        Resolved Tool, or None if unavailable/not allowed.
    """
    try:
        tool = tool_registry.resolve(_TOOL_NAME, agent="researcher")
    except ToolNotAllowedError, Exception:
        logger.debug("search_tool_unavailable")
        return None
    allowed_names = [spec.name for spec in tool_registry.list_tools(allowed_for="researcher")]
    if _TOOL_NAME not in allowed_names:
        logger.debug("search_tool_not_allowed_for_researcher")
        return None
    return tool


async def execute_tool(
    tool: Tool[Any, Any],
    proposal: TopicProposal,
) -> ToolEnvelope[XSearchOutput] | None:
    """Execute the search tool; returns envelope or None.

    Args:
        tool: Resolved x_search tool.
        proposal: TopicProposal to build query from.

    Returns:
        ToolEnvelope with search results, or None on failure.
    """
    try:
        from pred17ator.tools.search._query_util import compact_x_query  # noqa: PLC0415

        clean_query = compact_x_query(f"{proposal.title} {proposal.angle}")
        inp = XSearchInput(
            query=clean_query,
            mode="semantic",
            max_results=25,
        )
        return await tool(
            inp,
            idempotency_key=f"researcher:{proposal.title[:32]}",
        )
    except BudgetExceededError:
        raise
    except NotImplementedError:
        logger.debug("search_tool_stub_skipped")
        return None
    except Exception:
        logger.warning("search_tool_error")
        return None

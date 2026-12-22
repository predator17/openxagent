"""Zero-coupling live activity & thinking event bus (base models layer).

Lives in ``pred17ator.models`` (the bottom layer in ``import-linter``) so every
layer — ``llm``, ``tools``, ``agents``, ``graph``, and ``web`` — can emit or
subscribe to live activity, model thinking, token, and tool progress events
with zero architectural coupling or layer violations.
"""

from __future__ import annotations

from collections.abc import Callable, Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from datetime import UTC, datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

ActivityKind = Literal[
    "thinking_delta",
    "token_delta",
    "llm_start",
    "llm_done",
    "retry_notice",
    "tool_call",
    "tool_progress",
    "tool_result",
    "activity",
]


def _utc_now_iso() -> str:
    """Return the current UTC timestamp as an ISO-8601 string."""
    return datetime.now(UTC).isoformat()


class ActivityEvent(BaseModel):
    """Typed live activity, thinking, token, or tool progress event.

    Attributes:
        kind: Event category consumed by Studio WebSocket & activity feeds.
        node: Pipeline node or agent name (e.g. ``"scout"``, ``"writer"``).
        title: Concise human-readable title shown in live feeds.
        detail: Optional secondary detail line (e.g. model, latency, error).
        delta: Incremental streamed text chunk for ``thinking_delta`` /
            ``token_delta`` events.
        meta: Structured JSON-serialisable metadata (tokens, cost, flags).
        timestamp: UTC ISO-8601 timestamp string.
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    kind: ActivityKind
    node: str | None = None
    title: str
    detail: str = ""
    delta: str = ""
    meta: dict[str, Any] = Field(default_factory=dict)
    timestamp: str = Field(default_factory=_utc_now_iso)


type ActivityCallback = Callable[[ActivityEvent], None]

_ACTIVITY_CALLBACK: ContextVar[ActivityCallback | None] = ContextVar(
    "pred17ator_activity_callback",
    default=None,
)
_ACTIVITY_NODE: ContextVar[str | None] = ContextVar(
    "pred17ator_activity_node",
    default=None,
)


def has_activity_listener() -> bool:
    """Return ``True`` when an ``activity_scope`` listener is active."""
    return _ACTIVITY_CALLBACK.get() is not None


def current_activity_node() -> str | None:
    """Return the current ambient node name bound by ``activity_node``, if any."""
    return _ACTIVITY_NODE.get()


@contextmanager
def activity_scope(
    callback: ActivityCallback | None,
    *,
    node: str | None = None,
) -> Iterator[None]:
    """Bind *callback* (and optional *node*) for the current async/sync context.

    Restores any outer listener cleanly on exit so nested scopes compose safely.
    """
    cb_token = _ACTIVITY_CALLBACK.set(callback)
    node_token = _ACTIVITY_NODE.set(node) if node is not None else None
    try:
        yield
    finally:
        _ACTIVITY_CALLBACK.reset(cb_token)
        if node_token is not None:
            _ACTIVITY_NODE.reset(node_token)


@contextmanager
def activity_node(node: str | None) -> Iterator[None]:
    """Bind the ambient pipeline *node* name for nested LLM and tool events."""
    token = _ACTIVITY_NODE.set(node)
    try:
        yield
    finally:
        _ACTIVITY_NODE.reset(token)


def emit_event(event: ActivityEvent) -> bool:
    """Dispatch a pre-constructed :class:`ActivityEvent` to the active listener.

    Swallows any callback exception so telemetry/streaming instrumentation can
    never crash a pipeline execution.

    Returns:
        ``True`` if a listener was active and completed without raising,
        ``False`` otherwise.
    """
    callback = _ACTIVITY_CALLBACK.get()
    if callback is None:
        return False
    try:
        callback(event)
    except Exception:
        return False
    return True


def emit_activity(
    kind: ActivityKind,
    title: str,
    *,
    node: str | None = None,
    detail: str = "",
    delta: str = "",
    meta: dict[str, Any] | None = None,
    timestamp: str | None = None,
) -> ActivityEvent | None:
    """Emit a live activity event if a listener is active, else no-op safely.

    Args:
        kind: Event kind literal.
        title: Concise human-readable title.
        node: Explicit node name; falls back to :func:`current_activity_node`.
        detail: Optional secondary detail text.
        delta: Incremental text chunk for streaming events.
        meta: Optional JSON-serialisable metadata dict.
        timestamp: Optional explicit UTC ISO-8601 timestamp.

    Returns:
        The emitted :class:`ActivityEvent` when a listener is registered,
        or ``None`` when no listener is active.
    """
    callback = _ACTIVITY_CALLBACK.get()
    if callback is None:
        return None
    resolved_node = node if node is not None else _ACTIVITY_NODE.get()
    event = ActivityEvent(
        kind=kind,
        node=resolved_node,
        title=title,
        detail=detail,
        delta=delta,
        meta=dict(meta) if meta else {},
        timestamp=timestamp if timestamp is not None else _utc_now_iso(),
    )
    try:
        callback(event)
    except Exception:
        return event
    return event


__all__ = [
    "ActivityCallback",
    "ActivityEvent",
    "ActivityKind",
    "activity_node",
    "activity_scope",
    "current_activity_node",
    "emit_activity",
    "emit_event",
    "has_activity_listener",
]

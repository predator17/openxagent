"""Unit tests for the zero-coupling live activity & thinking event bus."""

from __future__ import annotations

import asyncio
from datetime import datetime

from pydantic import ValidationError
import pytest

from openxagent.models import (
    ActivityEvent,
    activity_node,
    activity_scope,
    current_activity_node,
    emit_activity,
    emit_event,
    has_activity_listener,
)


class TestActivityEventContract:
    """Verify ActivityEvent schema validation and immutability."""

    def test_defaults_and_iso_timestamp(self) -> None:
        ev = ActivityEvent(kind="activity", title="Scanning trends")
        assert ev.kind == "activity"
        assert ev.node is None
        assert ev.title == "Scanning trends"
        assert ev.detail == ""
        assert ev.delta == ""
        assert ev.meta == {}
        # Must parse as a timezone-aware ISO-8601 UTC timestamp.
        parsed = datetime.fromisoformat(ev.timestamp)
        assert parsed.tzinfo is not None

    def test_extra_fields_forbidden_and_frozen(self) -> None:
        with pytest.raises(ValidationError):
            ActivityEvent(kind="activity", title="x", bogus="nope")  # type: ignore[call-arg]
        ev = ActivityEvent(kind="thinking_delta", title="thinking", delta="step 1")
        with pytest.raises(ValidationError):
            ev.delta = "mutated"  # type: ignore[misc]

    def test_all_documented_kinds_accepted(self) -> None:
        kinds = (
            "thinking_delta",
            "token_delta",
            "llm_start",
            "llm_done",
            "retry_notice",
            "tool_call",
            "tool_progress",
            "tool_result",
            "activity",
        )
        for kind in kinds:
            ev = ActivityEvent(kind=kind, title=f"event:{kind}")
            assert ev.kind == kind


class TestActivityScopeAndEmission:
    """Verify ContextVar scoping, nesting, error swallowing, and async isolation."""

    def test_emit_activity_noop_without_listener(self) -> None:
        assert has_activity_listener() is False
        assert current_activity_node() is None
        assert emit_activity("activity", "Ignored") is None
        assert emit_event(ActivityEvent(kind="activity", title="Ignored")) is False

    def test_scope_captures_events_and_ambient_node(self) -> None:
        captured: list[ActivityEvent] = []
        with activity_scope(captured.append):
            assert has_activity_listener() is True
            with activity_node("scout"):
                assert current_activity_node() == "scout"
                ev = emit_activity("activity", "Scanning X", detail="ai agents", meta={"n": 3})
                assert ev is not None
                assert ev.node == "scout"
                # Explicit node overrides ambient node.
                ev2 = emit_activity("tool_call", "Search", node="custom")
                assert ev2 is not None
                assert ev2.node == "custom"
            assert current_activity_node() is None

        assert has_activity_listener() is False
        assert len(captured) == 2
        assert captured[0].meta == {"n": 3}

    def test_nested_scopes_restore_outer_listener(self) -> None:
        outer: list[ActivityEvent] = []
        inner: list[ActivityEvent] = []
        with activity_scope(outer.append, node="outer_node"):
            emit_activity("activity", "first")
            with activity_scope(inner.append, node="inner_node"):
                emit_activity("activity", "second")
            emit_activity("activity", "third")

        assert [e.title for e in outer] == ["first", "third"]
        assert [e.node for e in outer] == ["outer_node", "outer_node"]
        assert [e.title for e in inner] == ["second"]
        assert inner[0].node == "inner_node"

    def test_callback_errors_are_swallowed_safely(self) -> None:
        def _boom(_ev: ActivityEvent) -> None:
            msg = "subscriber exploded"
            raise RuntimeError(msg)

        with activity_scope(_boom):
            ev = emit_activity("activity", "Must not crash")
            assert ev is not None
            assert emit_event(ev) is False

    @pytest.mark.asyncio
    async def test_concurrent_async_tasks_have_isolated_scopes(self) -> None:
        a_events: list[ActivityEvent] = []
        b_events: list[ActivityEvent] = []

        async def _worker(name: str, sink: list[ActivityEvent]) -> None:
            with activity_scope(sink.append, node=name):
                emit_activity("activity", f"{name}:1")
                await asyncio.sleep(0.01)
                emit_activity("activity", f"{name}:2")

        await asyncio.gather(_worker("alpha", a_events), _worker("beta", b_events))
        assert [e.title for e in a_events] == ["alpha:1", "alpha:2"]
        assert [e.title for e in b_events] == ["beta:1", "beta:2"]

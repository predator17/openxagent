"""Tests for tools/registry.py — ToolRegistry.

TDD RED phase: these tests import from pred17ator.tools.registry which
does not yet exist. They MUST fail until implementation is complete.

References:
    - Doc #7 §18.2 (Registry contract)
    - PRD §Agent Tool Registry
    - ADR-0014
"""

from __future__ import annotations

import asyncio
from typing import ClassVar

import pytest

from pred17ator.models.base import CostBreakdown, StrictModel
from pred17ator.models.errors import ToolNotAllowedError
from pred17ator.models.tools import (
    ToolEnvelope,
)
from pred17ator.tools.registry import ToolRegistry

# ---------------------------------------------------------------------------
# Helpers — concrete tool impl for testing
# ---------------------------------------------------------------------------


class _DummyInput(StrictModel):
    text: str


class _DummyOutput(StrictModel):
    result: str


class DummyTool:
    """Minimal concrete tool implementing the Tool protocol."""

    name: ClassVar[str] = "test.dummy"
    version: ClassVar[str] = "1.0"
    input_model: ClassVar[type[_DummyInput]] = _DummyInput
    output_model: ClassVar[type[_DummyOutput]] = _DummyOutput
    is_idempotent: ClassVar[bool] = True
    idempotency_key_template: ClassVar[str] = "{thread_id}:test.dummy:{iteration}"

    async def __call__(
        self,
        payload: _DummyInput,
        *,
        idempotency_key: str,
    ) -> ToolEnvelope[_DummyOutput]:
        out = _DummyOutput(result=payload.text.upper())
        return ToolEnvelope(
            ok=True,
            value=out,
            error=None,
            attempts=1,
            cost=CostBreakdown(llm_usd=0.0, total_usd=0.0),
            latency_ms=5,
            idempotency_key=idempotency_key,
            tool_name=self.name,
            tool_version=self.version,
        )


class AnotherTool:
    """Second tool for multi-tool tests."""

    name: ClassVar[str] = "test.another"
    version: ClassVar[str] = "2.0"
    input_model: ClassVar[type[_DummyInput]] = _DummyInput
    output_model: ClassVar[type[_DummyOutput]] = _DummyOutput
    is_idempotent: ClassVar[bool] = False
    idempotency_key_template: ClassVar[str] = "{thread_id}:test.another:{iteration}"

    async def __call__(
        self,
        payload: _DummyInput,  # noqa: ARG002
        *,
        idempotency_key: str,
    ) -> ToolEnvelope[_DummyOutput]:
        out = _DummyOutput(result="another")
        return ToolEnvelope(
            ok=True,
            value=out,
            error=None,
            attempts=1,
            cost=CostBreakdown(llm_usd=0.0, total_usd=0.0),
            latency_ms=10,
            idempotency_key=idempotency_key,
            tool_name=self.name,
            tool_version=self.version,
        )


# ---------------------------------------------------------------------------
# ToolRegistry — register
# ---------------------------------------------------------------------------


class TestRegistryRegister:
    """ToolRegistry.register() tests."""

    def test_register_single_tool(self) -> None:
        """Registering a tool makes it resolvable by name."""
        registry = ToolRegistry()
        tool = DummyTool()
        registry.register(tool)
        resolved = registry.resolve("test.dummy")
        assert resolved is tool
        assert resolved.name == "test.dummy"

    def test_register_duplicate_name_raises(self) -> None:
        """Re-registering same name must raise (acceptance criterion d)."""
        registry = ToolRegistry()
        registry.register(DummyTool())
        with pytest.raises(ValueError, match="already registered"):
            registry.register(DummyTool())

    def test_register_with_allowed_for(self) -> None:
        """Register with allowed_for whitelist."""
        registry = ToolRegistry()
        registry.register(DummyTool(), allowed_for=["scout", "researcher"])
        # Verify through list_tools
        specs = registry.list_tools(allowed_for="scout")
        assert len(specs) == 1
        assert specs[0].name == "test.dummy"

    def test_register_multiple_tools(self) -> None:
        registry = ToolRegistry()
        registry.register(DummyTool())
        registry.register(AnotherTool())
        assert len(registry.list()) == 2


# ---------------------------------------------------------------------------
# ToolRegistry — resolve
# ---------------------------------------------------------------------------


class TestRegistryResolve:
    """ToolRegistry.resolve() tests."""

    def test_resolve_existing_tool(self) -> None:
        registry = ToolRegistry()
        registry.register(DummyTool())
        resolved = registry.resolve("test.dummy")
        assert resolved.name == "test.dummy"

    def test_resolve_unknown_raises_not_allowed(self) -> None:
        """Unregistered tool raises ToolNotAllowedError (acceptance criterion a)."""
        registry = ToolRegistry()
        with pytest.raises(ToolNotAllowedError) as exc_info:
            registry.resolve("nonexistent.tool")
        assert exc_info.value.envelope.code == "tool.not_allowed"

    def test_resolve_version_mismatch_raises(self) -> None:
        """Requesting wrong version raises ValueError."""
        registry = ToolRegistry()
        registry.register(DummyTool())
        with pytest.raises(ValueError, match="version mismatch"):
            registry.resolve("test.dummy", version_spec="2.0")

    def test_resolve_with_wildcard_version(self) -> None:
        registry = ToolRegistry()
        registry.register(DummyTool())
        resolved = registry.resolve("test.dummy", version_spec="*")
        assert resolved.name == "test.dummy"

    def test_resolve_with_matching_version(self) -> None:
        registry = ToolRegistry()
        registry.register(DummyTool())
        resolved = registry.resolve("test.dummy", version_spec="1.0")
        assert resolved.version == "1.0"


# ---------------------------------------------------------------------------
# ToolRegistry — list
# ---------------------------------------------------------------------------


class TestRegistryList:
    """ToolRegistry.list() returns [(name, version), ...]."""

    def test_empty_registry(self) -> None:
        registry = ToolRegistry()
        assert registry.list() == []

    def test_list_returns_all(self) -> None:
        registry = ToolRegistry()
        registry.register(DummyTool())
        registry.register(AnotherTool())
        entries = registry.list()
        names = {name for name, _ in entries}
        assert names == {"test.dummy", "test.another"}


# ---------------------------------------------------------------------------
# ToolRegistry — list_tools
# ---------------------------------------------------------------------------


class TestRegistryListTools:
    """ToolRegistry.list_tools(allowed_for=) whitelist filtering."""

    def test_no_filter_returns_all(self) -> None:
        registry = ToolRegistry()
        registry.register(DummyTool())
        registry.register(AnotherTool())
        specs = registry.list_tools()
        assert len(specs) == 2

    def test_filter_by_agent(self) -> None:
        """allowed_for whitelist filters correctly (acceptance criterion c).

        Tools registered WITH allowed_for=["scout"] appear for "scout".
        Tools registered WITHOUT allowed_for appear for ALL agents.
        """
        registry = ToolRegistry()
        registry.register(DummyTool(), allowed_for=["scout"])
        registry.register(AnotherTool())  # no allowed_for → available to all
        specs = registry.list_tools(allowed_for="scout")
        # Both tools appear: DummyTool (explicitly allowed) + AnotherTool (open)
        assert len(specs) == 2
        names = {s.name for s in specs}
        assert names == {"test.dummy", "test.another"}

    def test_filter_excludes_wrong_agent(self) -> None:
        registry = ToolRegistry()
        registry.register(DummyTool(), allowed_for=["scout"])
        specs = registry.list_tools(allowed_for="writer")
        assert len(specs) == 0

    def test_filter_none_returns_all(self) -> None:
        registry = ToolRegistry()
        registry.register(DummyTool(), allowed_for=["scout"])
        registry.register(AnotherTool())
        specs = registry.list_tools(allowed_for=None)
        assert len(specs) == 2

    def test_tool_without_allowed_for_appears_for_all(self) -> None:
        """Tools registered without allowed_for are visible to every agent."""
        registry = ToolRegistry()
        registry.register(AnotherTool())  # no allowed_for
        specs = registry.list_tools(allowed_for="anyone")
        assert len(specs) == 1


# ---------------------------------------------------------------------------
# Integration — call a registered tool through the registry
# ---------------------------------------------------------------------------


class TestRegistryIntegration:
    """End-to-end: register, resolve, call."""

    def test_call_resolved_tool(self) -> None:
        registry = ToolRegistry()
        registry.register(DummyTool())
        tool = registry.resolve("test.dummy")
        result = asyncio.run(
            tool(
                _DummyInput(text="hello"),
                idempotency_key="t:s:0",
            )
        )
        assert result.ok
        assert result.value is not None
        assert result.value.result == "HELLO"

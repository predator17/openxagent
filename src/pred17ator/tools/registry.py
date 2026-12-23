"""Tool Registry — singleton registry for typed, mockable tools.

Stores Tool[InModel, OutModel] entries, enforces signature validation,
exposes list_tools(allowed_for=agent_name) for the prompt whitelist,
and rejects unknown tool names (BR-14, ADR-0014).

References:
    - Doc #7 §18.2 (Registry contract)
    - PRD §Agent Tool Registry
    - ADR-0014
"""

from __future__ import annotations

import builtins
from contextlib import suppress
from datetime import UTC, datetime
import inspect

from pydantic import ConfigDict, PrivateAttr

from pred17ator.models.base import StrictModel
from pred17ator.models.errors import ErrorEnvelope, ToolNotAllowedError
from pred17ator.models.tools import Tool, ToolSpec

# Alias to avoid shadowing by the list() method below.
_list = builtins.list


class ToolRegistry(StrictModel):
    """Singleton registry for all tool implementations.

    Attributes:
        _tools: Mapping of tool name -> Tool instance.
        _allowed_for: Mapping of tool name -> list of agent names allowed.
    """

    model_config = ConfigDict(
        frozen=False,
        arbitrary_types_allowed=True,
    )

    _tools: dict[str, Tool] = PrivateAttr(default_factory=dict)  # type: ignore[type-arg]
    _allowed_for: dict[str, list[str]] = PrivateAttr(default_factory=dict)

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    def register(
        self,
        tool: Tool,  # type: ignore[type-arg]
        allowed_for: list[str] | None = None,
    ) -> None:
        """Register a tool instance.

        Args:
            tool: A concrete Tool implementation.
            allowed_for: Optional whitelist of agent names that may use
                this tool.  None means "available to all agents".

        Raises:
            ValueError: If a tool with the same name is already registered.
        """
        if tool.name in self._tools:
            msg = f"Tool '{tool.name}' is already registered"
            raise ValueError(msg)
        self._tools[tool.name] = tool
        self._allowed_for[tool.name] = allowed_for if allowed_for is not None else []

    def resolve(
        self,
        name: str,
        version_spec: str = "*",
        *,
        agent: str | None = None,
    ) -> Tool:  # type: ignore[type-arg]
        """Look up a tool by name (and optional version spec).

        Args:
            name: Globally unique tool name.
            version_spec: SemVer spec (currently only exact match or "*").
            agent: Calling agent name. When provided, the per-tool
                whitelist is enforced at dispatch time (BR-14, audit
                F-32/F-09) — the prompt-level filter in ``list_tools``
                is advisory only; this is the enforcement point.

        Returns:
            The registered Tool instance.

        Raises:
            ToolNotAllowedError: If the tool name is not registered, or
                *agent* is not on the tool's whitelist.
            ValueError: If the version spec does not match.
        """
        tool = self._tools.get(name)
        if tool is None:
            env = ErrorEnvelope(
                code="tool.not_allowed",
                message=f"Tool '{name}' is not registered",
                severity="high",
                retryable=False,
                occurred_at=datetime.now(UTC),
            )
            raise ToolNotAllowedError(env)

        allowed = self._allowed_for.get(name, [])
        if agent is not None and allowed and agent not in allowed:
            env = ErrorEnvelope(
                code="tool.not_allowed",
                message=(
                    f"BR-14: agent '{agent}' is not whitelisted for tool "
                    f"'{name}' (allowed: {', '.join(allowed)})"
                ),
                severity="high",
                retryable=False,
                occurred_at=datetime.now(UTC),
            )
            raise ToolNotAllowedError(env)

        if version_spec not in {"*", tool.version}:
            msg = (
                f"Tool '{name}' version mismatch: "
                f"requested={version_spec}, registered={tool.version}"
            )
            raise ValueError(msg)

        return tool

    def list(self) -> _list[tuple[str, str]]:
        """Return all registered tools as (name, version) pairs."""
        return [(t.name, t.version) for t in self._tools.values()]

    def list_tools(
        self,
        allowed_for: str | None = None,
    ) -> _list[ToolSpec]:
        """Return ToolSpec descriptors, optionally filtered by agent.

        Args:
            allowed_for: Agent name to filter by.  If None, returns all
                registered tools.

        Returns:
            List of ToolSpec matching the filter criteria.
        """
        specs: _list[ToolSpec] = []
        for name, tool in self._tools.items():
            agent_list = self._allowed_for.get(name, [])
            # If agent_list is empty, the tool is available to all agents.
            if allowed_for is None or not agent_list or allowed_for in agent_list:
                specs.append(
                    ToolSpec(
                        name=tool.name,
                        version=tool.version,
                        allowed_for=list(agent_list),
                        is_idempotent=tool.is_idempotent,
                    )
                )
        return specs

    async def aclose(self) -> None:
        """Close any registered tools that expose an async ``aclose()`` method."""
        for tool in _list(self._tools.values()):
            close_fn = getattr(tool, "aclose", None)
            if callable(close_fn):
                with suppress(Exception):
                    result = close_fn()
                    if inspect.isawaitable(result):
                        await result

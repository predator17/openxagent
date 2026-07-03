"""Trend & Mood Scout agent -- X/WeChat/RSS trend signal collection.

First specialist node after the Supervisor. Takes user_demand, runs
the injection guard, calls x_search tool, feeds results into the
LLM, and emits a ScoutOutput envelope.

References:
    - PRD Trend/Mood Scanning, Doc #4 F-07
    - Doc #7 section 13 (Scout interface)
    - ATs: AT-001, AT-079..AT-088
"""

from __future__ import annotations

import json
from typing import TYPE_CHECKING, Any
from uuid import UUID, uuid4

from langchain_core.messages import AIMessage
import structlog

from pred17ator.config.models import ModelRoutingEntry, ModelsConfig
from pred17ator.llm._gateway_types import LLMRequest
from pred17ator.models.base import CostBreakdown, TraceMetadata
from pred17ator.models.errors import ToolNotAllowedError
from pred17ator.models.scout import ScoutOutput
from pred17ator.models.tools import (
    Tool,
    ToolEnvelope,
    XSearchInput,
    XSearchOutput,
)

if TYPE_CHECKING:
    from pred17ator.graph.state import GraphState
    from pred17ator.llm.gateway import LLMGateway
    from pred17ator.llm.prompts import PromptLoader
    from pred17ator.safety.injection_guard import InjectionGuard
    from pred17ator.tools.registry import ToolRegistry

logger = structlog.get_logger(__name__)

_TOOL_NAME = "x.search"
_PROMPT_ID = "P-01.scout.signal_extract"
_ZERO_COST = CostBreakdown(llm_usd=0.0, total_usd=0.0)

# Default config used when no ModelsConfig is provided.
_DEFAULT_AGENT_CONFIG = ModelRoutingEntry(
    model="anthropic/claude-fable-5",
    temperature=0.5,
    max_tokens=4096,
    timeout_seconds=60,
)


class Scout:
    """Trend & Mood Scout agent -- discovers trending signals.

    Args:
        gateway: LLMGateway for structured output generation.
        injection_guard: Pre-Supervisor injection defence.
        tool_registry: Registry for tool lookup.
        prompt_loader: PromptLoader for P-01 prompt (required).
        models_config: Optional ModelsConfig for per-agent routing.
    """

    def __init__(
        self,
        gateway: LLMGateway,
        injection_guard: InjectionGuard,
        tool_registry: ToolRegistry,
        prompt_loader: PromptLoader,
        models_config: ModelsConfig | None = None,
    ) -> None:
        """Initialise Scout with gateway, guard, registry, and loader."""
        self._gateway = gateway
        self._injection_guard = injection_guard
        self._tool_registry = tool_registry
        self._prompt_loader = prompt_loader
        self._agent_config = self._resolve_agent_config(
            models_config,
        )

    @staticmethod
    def _resolve_agent_config(
        models_config: ModelsConfig | None,
    ) -> ModelRoutingEntry:
        """Resolve model config from ModelsConfig or use defaults."""
        if models_config is not None and "scout" in models_config.agents:
            return models_config.agents["scout"]
        return _DEFAULT_AGENT_CONFIG

    async def __call__(self, state: GraphState) -> dict[str, Any]:
        """Execute the Scout agent pipeline.

        Returns dict with ``messages`` key containing an AIMessage
        with serialised ScoutOutput.
        """
        user_demand = state.get("user_demand") or ""
        run_uuid = uuid4()
        safe_demand = self._run_injection_guard(user_demand)
        search_context = await self._call_search_tool(safe_demand)
        scout_output = await self._call_llm(
            safe_demand,
            search_context,
            run_uuid,
        )
        logger.debug(
            "scout_complete",
            signal_count=len(scout_output.signals),
            correlation_id=str(run_uuid),
        )
        return {
            "messages": [
                AIMessage(
                    content=scout_output.model_dump_json(),
                ),
            ],
        }

    # ------------------------------------------------------------------
    # Step 1: Injection guard
    # ------------------------------------------------------------------

    def _run_injection_guard(self, user_demand: str) -> str:
        """Run injection guard; returns empty string on block.

        Uses ``check_clean`` so the sanitised text is returned WITHOUT
        the ``<untrusted>`` wrapper (which would otherwise leak into
        topic titles, search queries, and idempotency keys).
        """
        if not user_demand:
            return ""
        try:
            return self._injection_guard.check_clean(
                user_demand,
                source="user_demand",
            )
        except Exception:
            logger.warning("injection_guard_blocked")
            return ""

    # ------------------------------------------------------------------
    # Step 2: Search tool invocation
    # ------------------------------------------------------------------

    async def _call_search_tool(self, query: str) -> str:
        """Call x_search tool; returns JSON string or empty."""
        tool = self._resolve_tool()
        if tool is None or not query:
            return ""
        envelope = await self._execute_tool(tool, query)
        if envelope is None:
            return ""
        if envelope.ok and envelope.value is not None:
            return envelope.value.model_dump_json()
        return ""

    def _resolve_tool(self) -> Tool[Any, Any] | None:
        """Resolve and validate the x_search tool for scout.

        Returns the tool instance or None if unavailable/not allowed.
        """
        try:
            tool = self._tool_registry.resolve(_TOOL_NAME, agent="scout")
        except (ToolNotAllowedError, Exception):
            logger.debug("search_tool_unavailable")
            return None
        # BR-14: verify tool is allowed for scout
        allowed_names = [
            spec.name
            for spec in self._tool_registry.list_tools(
                allowed_for="scout",
            )
        ]
        if _TOOL_NAME not in allowed_names:
            logger.debug("search_tool_not_allowed_for_scout")
            return None
        return tool

    async def _execute_tool(
        self,
        tool: Tool[Any, Any],
        query: str,
    ) -> ToolEnvelope[XSearchOutput] | None:
        """Execute the search tool; returns envelope or None on error."""
        try:
            from pred17ator.tools.search._query_util import sanitise_x_query  # noqa: PLC0415

            clean_query = sanitise_x_query(query)
            inp = XSearchInput(
                query=clean_query,
                mode="semantic",
                max_results=25,
            )
            return await tool(
                inp,
                idempotency_key=f"scout:{query[:32]}",
            )
        except NotImplementedError:
            logger.debug("search_tool_stub_skipped")
            return None
        except Exception:
            logger.warning("search_tool_error")
            return None

    # ------------------------------------------------------------------
    # Step 3: LLM call
    # ------------------------------------------------------------------

    async def _call_llm(
        self,
        safe_demand: str,
        search_context: str,
        run_uuid: UUID,
    ) -> ScoutOutput:
        """Build LLM request; falls back to minimal output."""
        messages = self._build_messages(
            safe_demand,
            search_context,
        )
        try:
            request = LLMRequest(
                messages=messages,
                model_id=self._agent_config.model,
                temperature=self._agent_config.temperature,
                max_tokens=self._agent_config.max_tokens,
                timeout_s=float(self._agent_config.timeout_seconds),
                tags=["scout", "signal_extract"],
            )
            response = await self._gateway.complete(
                request,
            )
            if isinstance(response.content, dict):
                return ScoutOutput.model_validate(
                    response.content,
                )
            content = (
                response.content
                if isinstance(response.content, str)
                else json.dumps(response.content)
            )
            return ScoutOutput.model_validate_json(content)
        except Exception:
            logger.warning("scout_llm_fallback")
            return self._make_minimal_output(
                safe_demand,
                run_uuid,
            )

    def _build_messages(
        self,
        safe_demand: str,
        search_context: str,
    ) -> list[dict[str, str]]:
        """Build LLM message list using P-01 prompt."""
        try:
            rendered = self._prompt_loader.render(
                _PROMPT_ID,
                tools=["x_search"],
                query_keywords=safe_demand,
                time_window_hours=24,
                platform_filter="all",
            )
        except Exception:
            logger.warning(
                "prompt_render_failed",
                prompt_id=_PROMPT_ID,
            )
            raise
        messages: list[dict[str, str]] = [
            {"role": m.role, "content": m.content} for m in rendered.messages
        ]
        if search_context:
            messages.append(
                {
                    "role": "user",
                    "content": (f"Search results context:\n{search_context}"),
                },
            )
        return messages

    # ------------------------------------------------------------------
    # Minimal fallback output
    # ------------------------------------------------------------------

    @staticmethod
    def _make_minimal_output(
        query: str,
        run_uuid: UUID,
    ) -> ScoutOutput:
        """Build a minimal ScoutOutput on LLM/tool failure.

        Audit F-47: degraded output must be *honest* — no fabricated
        TrendSignal. Emits zero signals and logs at WARNING so a search
        outage is distinguishable from genuinely quiet trends.
        """
        logger.warning(
            "scout_degraded_output",
            run_id=str(run_uuid),
            reason="llm_or_tool_failure",
        )
        trace = TraceMetadata(
            run_id=(run_uuid if isinstance(run_uuid, UUID) else uuid4()),
            node_name="scout",
            iteration=0,
            cost=_ZERO_COST,
            latency_ms=0,
        )
        return ScoutOutput(
            signals=[],
            sanitized=True,
            trace=trace,
        )

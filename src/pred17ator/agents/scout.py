"""Trend & Mood Scout agent -- X trend signal collection.

Fixes audit C-13 & H-13:
- Unified on ``google/gemini-4-neon``.
- Passes ``response_schema=ScoutOutput`` to ``LLMGateway.complete()``.
- Post-processes raw LLM JSON (normalising missing ``trace`` / ``captured_at`` /
  ``platform``) and stamps real ``CostBreakdown`` and wall-clock latency.
- Propagates ``InjectionBlockedError`` instead of swallowing security blocks.
"""

from __future__ import annotations

from datetime import UTC, datetime
import time
from typing import TYPE_CHECKING, Any
from uuid import UUID, uuid4

from langchain_core.messages import AIMessage
import structlog

from pred17ator.agents.base import (
    DEFAULT_REASONING_MODEL,
    build_trace_from_response,
    complete_with_schema,
    parse_llm_json,
)
from pred17ator.config.models import ModelRoutingEntry, ModelsConfig
from pred17ator.llm._gateway_types import LLMRequest
from pred17ator.models.activity import activity_node, emit_activity
from pred17ator.models.base import CostBreakdown, TraceMetadata, evolve
from pred17ator.models.errors import (
    BudgetExceededError,
    InjectionBlockedError,
    ToolNotAllowedError,
)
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
_VALID_SIGNAL_PLATFORMS = frozenset({"x", "web", "rss"})

_DEFAULT_AGENT_CONFIG = ModelRoutingEntry(
    model=DEFAULT_REASONING_MODEL,
    temperature=0.5,
    max_tokens=4096,
    timeout_seconds=60,
    fallback_chain=[DEFAULT_REASONING_MODEL],
)


def _normalise_scout_payload(data: Any, trace: TraceMetadata) -> dict[str, Any]:  # noqa: ANN401
    """Normalise raw LLM JSON into valid ScoutOutput fields without fabricating signals."""
    if not isinstance(data, dict):
        msg = f"Scout expected JSON object, got {type(data).__name__}"
        raise TypeError(msg)

    raw_signals = data.get("signals")
    if not isinstance(raw_signals, list):
        raw_signals = []

    now_iso = datetime.now(UTC).isoformat()
    cleaned_signals: list[dict[str, Any]] = []
    for item in raw_signals:
        if not isinstance(item, dict):
            continue
        keyword = str(item.get("keyword", "")).strip()
        if not keyword:
            continue
        platform = str(item.get("platform", "x")).strip().lower()
        if platform not in _VALID_SIGNAL_PLATFORMS:
            platform = "x"
        try:
            virality = max(0.0, min(1.0, float(item.get("virality_score", 0.5))))
        except TypeError, ValueError:
            virality = 0.5
        try:
            sentiment = max(-1.0, min(1.0, float(item.get("sentiment_score", 0.0))))
        except TypeError, ValueError:
            sentiment = 0.0
        raw_posts = item.get("sample_posts") or []
        posts = [str(p)[:280] for p in raw_posts[:10] if p] if isinstance(raw_posts, list) else []
        cleaned_signals.append(
            {
                "keyword": keyword,
                "platform": platform,
                "virality_score": virality,
                "sentiment_score": sentiment,
                "sample_posts": posts,
                "captured_at": item.get("captured_at") or now_iso,
            }
        )

    return {
        "signals": cleaned_signals,
        "sanitized": bool(data.get("sanitized", True)),
        "trace": trace,
    }


class Scout:
    """Trend & Mood Scout agent -- discovers trending X signals."""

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
        self._agent_config = self._resolve_agent_config(models_config)

    @staticmethod
    def _resolve_agent_config(
        models_config: ModelsConfig | None,
    ) -> ModelRoutingEntry:
        """Resolve model config from ModelsConfig or use defaults."""
        if models_config is not None and "scout" in models_config.agents:
            return models_config.agents["scout"]
        return _DEFAULT_AGENT_CONFIG

    async def __call__(self, state: GraphState) -> dict[str, Any]:
        """Execute the Scout agent pipeline."""
        with activity_node("scout"):
            user_demand = state.get("user_demand") or ""
            run_uuid = uuid4()
            safe_demand = self._run_injection_guard(user_demand)
            emit_activity(
                "activity",
                "Scanning X trend signals",
                detail=safe_demand[:120] if safe_demand else "Discovering trending X topics",
            )
            state_thread_id = state.get("thread_id")
            search_context = await self._call_search_tool(
                safe_demand,
                thread_id=state_thread_id if isinstance(state_thread_id, str) else None,
            )
            emit_activity(
                "activity",
                "Synthesizing trend & sentiment signals",
                detail="Extracting ranked X signals from demand and search context",
            )
            scout_output = await self._call_llm(
                safe_demand,
                search_context,
                run_uuid,
            )
            emit_activity(
                "activity",
                f"Synthesized {len(scout_output.signals)} trend signals",
                detail=", ".join(s.keyword for s in scout_output.signals[:4]),
                meta={"signal_count": len(scout_output.signals)},
            )
            logger.debug(
                "scout_complete",
                signal_count=len(scout_output.signals),
                correlation_id=str(run_uuid),
            )
            return {
                "messages": [
                    AIMessage(content=scout_output.model_dump_json()),
                ],
            }

    # ------------------------------------------------------------------
    # Step 1: Injection guard
    # ------------------------------------------------------------------

    def _run_injection_guard(self, user_demand: str) -> str:
        """Run injection guard; re-raises InjectionBlockedError (H-13)."""
        if not user_demand:
            return ""
        try:
            return self._injection_guard.check_clean(
                user_demand,
                source="user_demand",
            )
        except InjectionBlockedError:
            logger.warning("injection_guard_blocked")
            raise
        except Exception:
            logger.warning("injection_guard_error")
            return ""

    # ------------------------------------------------------------------
    # Step 2: Search tool invocation
    # ------------------------------------------------------------------

    def _gateway_cost_context(self, thread_id: str | None = None) -> tuple[Any | None, str | None]:
        """Extract configured ``(cost_tracker, thread_id)`` from gateway safely."""
        gw_vars = vars(self._gateway) if hasattr(self._gateway, "__dict__") else {}
        cost_tracker = gw_vars.get("cost_tracker")
        gw_thread = gw_vars.get("thread_id")
        resolved_thread = thread_id or (gw_thread if isinstance(gw_thread, str) else None)
        return cost_tracker, resolved_thread

    async def _call_search_tool(
        self,
        query: str,
        *,
        thread_id: str | None = None,
    ) -> str:
        """Call x.search tool; returns JSON string or empty."""
        tool = self._resolve_tool()
        if tool is None or not query:
            return ""
        bind_fn = getattr(tool, "bind_context", None)
        if callable(bind_fn):
            cost_tracker, resolved_thread = self._gateway_cost_context(thread_id)
            bind_fn(cost_tracker=cost_tracker, thread_id=resolved_thread)
        envelope = await self._execute_tool(tool, query)
        if envelope is None:
            return ""
        if envelope.ok and envelope.value is not None:
            return envelope.value.model_dump_json()
        return ""

    def _resolve_tool(self) -> Tool[Any, Any] | None:
        """Resolve and validate the x.search tool for scout."""
        try:
            tool = self._tool_registry.resolve(_TOOL_NAME, agent="scout")
        except ToolNotAllowedError, Exception:
            logger.debug("search_tool_unavailable")
            return None
        allowed_names = [spec.name for spec in self._tool_registry.list_tools(allowed_for="scout")]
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
            from pred17ator.tools.search._query_util import compact_x_query  # noqa: PLC0415

            clean_query = compact_x_query(query)
            inp = XSearchInput(
                query=clean_query,
                mode="semantic",
                max_results=25,
            )
            return await tool(
                inp,
                idempotency_key=f"scout:{query[:32]}",
            )
        except BudgetExceededError:
            raise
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
        """Build LLM request; falls back to honest empty signals on failure."""
        messages = self._build_messages(safe_demand, search_context)
        start = time.monotonic()
        try:
            request = LLMRequest(
                messages=messages,
                model_id=self._agent_config.model,
                temperature=self._agent_config.temperature,
                max_tokens=self._agent_config.max_tokens,
                timeout_s=float(self._agent_config.timeout_seconds),
                tags=["scout", "signal_extract"],
            )
            response = await complete_with_schema(
                self._gateway,
                request,
                response_schema=ScoutOutput,
                fallback_chain=self._agent_config.fallback_chain or None,
            )
            latency_ms = int((time.monotonic() - start) * 1000)
            trace = build_trace_from_response(
                run_uuid=run_uuid,
                node_name="scout",
                response=response,
                latency_ms=latency_ms,
            )
            parsed = parse_llm_json(response.content)
            # If already valid ScoutOutput dict with signals, validate & attach real trace
            try:
                out = ScoutOutput.model_validate(parsed)
            except Exception:
                normalised = _normalise_scout_payload(parsed, trace)
                return ScoutOutput.model_validate(normalised)
            else:
                if out.trace.node_name == "unset":
                    out = evolve(out, trace=trace)
                return out
        except BudgetExceededError:
            raise
        except Exception:
            logger.warning("scout_llm_fallback")
            return self._make_minimal_output(safe_demand, run_uuid)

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
                platform_filter="x",
            )
        except Exception:
            logger.warning("prompt_render_failed", prompt_id=_PROMPT_ID)
            raise
        messages: list[dict[str, str]] = [
            {"role": m.role, "content": m.content} for m in rendered.messages
        ]
        if search_context:
            messages.append(
                {
                    "role": "user",
                    "content": f"Search results context:\n{search_context}",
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
        """Build an honest degraded ScoutOutput (zero signals) on failure."""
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

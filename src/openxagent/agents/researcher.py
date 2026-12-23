"""Researcher agent -- RAG over Memory with cited claims (X-only, Gemini Neon).

Fixes audit H-01, H-06, H-08:
- Unified on ``google/gemini-4-neon``; passes ``response_schema=ResearchBrief``.
- If ``iteration > 0`` but ``research_brief`` is still ``None`` (previous P-06
  failed), retries P-06 instead of immediately failing in P-07!
- Never fabricates ``https://example.com`` citations; grounds fallback citation
  URLs in the TopicProposal's own citations and lowers confidence to ``0.0``
  for unverified claims.
- Stamps honest ``TraceMetadata`` from real ``LLMResponse.cost`` & latency.
"""

from __future__ import annotations

from datetime import UTC, datetime
import time
from typing import TYPE_CHECKING, Any
from uuid import UUID, uuid4

from langchain_core.messages import AIMessage
import structlog

from openxagent.agents._citation_ledger import CitationLedger
from openxagent.agents._researcher_messages import (
    build_p06_messages,
    build_p07_messages,
)
from openxagent.agents._researcher_search import call_search
from openxagent.agents.base import (
    DEFAULT_REASONING_MODEL,
    build_trace_from_response,
    complete_with_schema,
    parse_llm_json,
)
from openxagent.config.models import ModelRoutingEntry, ModelsConfig
from openxagent.llm._gateway_types import LLMRequest
from openxagent.models.activity import activity_node, emit_activity
from openxagent.models.errors import BudgetExceededError
from openxagent.models.research import ResearchBrief
from openxagent.models.scout import TopicProposal
from openxagent.models.tools import MemoryQueryInput

if TYPE_CHECKING:
    from openxagent.graph.state import GraphState
    from openxagent.llm.gateway import LLMGateway
    from openxagent.llm.prompts import PromptLoader
    from openxagent.memory.chroma_store import MemoryStore
    from openxagent.safety.injection_guard import InjectionGuard
    from openxagent.tools.registry import ToolRegistry

logger = structlog.get_logger(__name__)

_P06_PROMPT_ID = "P-06.researcher.brief_compose"
_P07_PROMPT_ID = "P-07.researcher.citation_fix"
_BR04_RESEARCHER_LIMIT = 2
_FULL_COVERAGE_THRESHOLD = 100.0

_RAG_FIELDS: tuple[str, ...] = ("draft_text", "style_keywords")
_RAG_TOP_K = 5

_DEFAULT_AGENT_CONFIG = ModelRoutingEntry(
    model=DEFAULT_REASONING_MODEL,
    temperature=0.3,
    max_tokens=4096,
    timeout_seconds=120,
    fallback_chain=[DEFAULT_REASONING_MODEL],
)


class Researcher:
    """Researcher agent -- RAG over Memory with verified claims."""

    def __init__(  # noqa: PLR0917
        self,
        gateway: LLMGateway,
        memory_store: MemoryStore,
        tool_registry: ToolRegistry,
        prompt_loader: PromptLoader,
        injection_guard: InjectionGuard,
        models_config: ModelsConfig | None = None,
    ) -> None:
        """Initialise Researcher with all dependencies."""
        self._gateway = gateway
        self._memory_store = memory_store
        self._tool_registry = tool_registry
        self._prompt_loader = prompt_loader
        self._injection_guard = injection_guard
        self._agent_config = self._resolve_agent_config(models_config)

    @staticmethod
    def _resolve_agent_config(
        models_config: ModelsConfig | None,
    ) -> ModelRoutingEntry:
        """Resolve model config from ModelsConfig or use defaults."""
        if models_config is not None and "researcher" in models_config.agents:
            return models_config.agents["researcher"]
        return _DEFAULT_AGENT_CONFIG

    async def __call__(self, state: GraphState) -> dict[str, Any]:
        """Execute the Researcher pipeline."""
        with activity_node("researcher"):
            run_uuid = uuid4()
            iteration = self._get_iteration(state)

            if iteration >= _BR04_RESEARCHER_LIMIT:
                logger.warning(
                    "researcher_br04_exceeded",
                    iteration=iteration,
                    correlation_id=str(run_uuid),
                )
                return self._error_result(run_uuid)

            proposal = self._extract_topic_proposal(state)
            if proposal is None:
                logger.warning(
                    "researcher_no_topic_proposal",
                    correlation_id=str(run_uuid),
                )
                return self._error_result(run_uuid)

            existing = state.get("research_brief")
            # H-06 fix: only enter P-07 when an existing ResearchBrief actually exists!
            if iteration > 0 and isinstance(existing, ResearchBrief):
                emit_activity(
                    "activity",
                    "Re-verifying flagged citations & claims",
                    detail=proposal.title[:120],
                    meta={"iteration": iteration},
                )
                brief = await self._p07_path(proposal, existing, state, run_uuid, iteration)
            else:
                emit_activity(
                    "activity",
                    "Cross-checking citations & claims",
                    detail=proposal.title[:120],
                    meta={"iteration": iteration},
                )
                brief = await self._p06_path(proposal, state, run_uuid, iteration)

            if brief is None:
                logger.warning(
                    "researcher_llm_fallback",
                    correlation_id=str(run_uuid),
                )
                return self._error_result(run_uuid)

            ledger = CitationLedger()
            ledger.track(brief.key_facts)
            coverage = ledger.coverage_percent()
            emit_activity(
                "activity",
                f"Compiled {len(brief.key_facts)} cited claims ({coverage:.0f}% coverage)",
                detail=brief.summary[:140],
                meta={"claim_count": len(brief.key_facts), "coverage_percent": coverage},
            )
            logger.debug(
                "researcher_citation_coverage",
                coverage_percent=coverage,
                total_citations=len(ledger.entries),
                correlation_id=str(run_uuid),
            )
            if coverage < _FULL_COVERAGE_THRESHOLD:
                logger.warning(
                    "researcher_incomplete_citation_coverage",
                    coverage_percent=coverage,
                    correlation_id=str(run_uuid),
                )

            logger.debug(
                "researcher_complete",
                claims=len(brief.key_facts),
                iteration=iteration,
                correlation_id=str(run_uuid),
            )
            return {
                "research_brief": brief,
                "messages": [AIMessage(content=brief.model_dump_json())],
            }

    @staticmethod
    def _get_iteration(state: GraphState) -> int:
        """Read iteration_count['researcher'] from GraphState."""
        ic = state.get("iteration_count") or {}
        return ic.get("researcher", 0)

    @staticmethod
    def _extract_topic_proposal(
        state: GraphState,
    ) -> TopicProposal | None:
        """Extract TopicProposal from GraphState.topic_proposal."""
        proposal = state.get("topic_proposal")
        if isinstance(proposal, TopicProposal):
            return proposal
        messages = state.get("messages", [])
        for msg in reversed(messages):
            content = getattr(msg, "content", "")
            if not content or not isinstance(content, str):
                continue
            try:
                return TopicProposal.model_validate_json(content)
            except Exception:
                logger.debug("message_not_topic_proposal")
                continue
        return None

    def _gateway_cost_context(self, state: GraphState) -> tuple[Any | None, str | None]:
        """Extract configured ``(cost_tracker, thread_id)`` from gateway/state safely."""
        gw_vars = vars(self._gateway) if hasattr(self._gateway, "__dict__") else {}
        cost_tracker = gw_vars.get("cost_tracker")
        state_thread = state.get("thread_id")
        gw_thread = gw_vars.get("thread_id")
        resolved_thread = (
            state_thread
            if isinstance(state_thread, str) and state_thread
            else (gw_thread if isinstance(gw_thread, str) and gw_thread else None)
        )
        return cost_tracker, resolved_thread

    async def _p06_path(
        self,
        proposal: TopicProposal,
        state: GraphState,
        run_uuid: UUID,
        iteration: int,
    ) -> ResearchBrief | None:
        """P-06: full brief composition from topic + RAG + X search."""
        rag_context = self._call_rag(proposal)
        cost_tracker, thread_id = self._gateway_cost_context(state)
        search_context = await call_search(
            proposal,
            run_uuid,
            self._tool_registry,
            self._injection_guard,
            cost_tracker=cost_tracker,
            thread_id=thread_id,
        )
        messages = build_p06_messages(
            self._prompt_loader,
            proposal,
            rag_context,
            search_context,
        )
        return await self._call_llm(
            messages,
            proposal,
            run_uuid,
            _P06_PROMPT_ID,
            iteration,
        )

    async def _p07_path(
        self,
        proposal: TopicProposal,
        existing: ResearchBrief,
        state: GraphState,
        run_uuid: UUID,
        iteration: int,
    ) -> ResearchBrief | None:
        """P-07: fix only flagged claims from existing brief."""
        critic_flags = self._extract_critic_flags(state)
        cost_tracker, thread_id = self._gateway_cost_context(state)
        search_context = await call_search(
            proposal,
            run_uuid,
            self._tool_registry,
            self._injection_guard,
            cost_tracker=cost_tracker,
            thread_id=thread_id,
        )
        messages = build_p07_messages(
            self._prompt_loader,
            existing,
            critic_flags,
            search_context,
        )
        return await self._call_llm(
            messages,
            proposal,
            run_uuid,
            _P07_PROMPT_ID,
            iteration,
        )

    def _call_rag(self, proposal: TopicProposal) -> str:
        """Query MemoryStore for draft_text and style_keywords."""
        parts: list[str] = []
        query_text = f"{proposal.title} {proposal.angle}"
        for field_name in _RAG_FIELDS:
            try:
                result = self._memory_store.query(
                    MemoryQueryInput(
                        field=field_name,
                        query=query_text,
                        k=_RAG_TOP_K,
                    ),
                )
                if result.items:
                    docs = [
                        item.get("document", "") for item in result.items if item.get("document")
                    ]
                    if docs:
                        parts.append(f"[{field_name}]: " + " | ".join(docs[:3]))
            except Exception:
                logger.debug("rag_query_failed", field=field_name)
        return "\n".join(parts)

    @staticmethod
    def _extract_critic_flags(state: GraphState) -> str:
        """Extract critic feedback from critic_history or messages for P-07."""
        critic_history = state.get("critic_history") or []
        if critic_history:
            last = critic_history[-1]
            notes = list(getattr(last, "revise_suggestions", []) or [])
            failures = list(getattr(last, "rubric_failures", []) or [])
            combined = [*failures, *notes]
            if combined:
                return "\n".join(combined[:5])
        messages = state.get("messages", [])
        flags: list[str] = []
        for msg in reversed(messages):
            content = getattr(msg, "content", "")
            if not content or not isinstance(content, str):
                continue
            if "factual" in content.lower() or "citation" in content.lower():
                flags.append(content[:500])
        return "\n".join(flags[-3:]) if flags else "No specific flags found"

    async def _call_llm(
        self,
        messages: list[dict[str, str]],
        proposal: TopicProposal,
        run_uuid: UUID,
        prompt_id: str,
        iteration: int,
    ) -> ResearchBrief | None:
        """Call LLMGateway; parse and validate ResearchBrief cleanly."""
        start = time.monotonic()
        try:
            request = LLMRequest(
                messages=messages,
                model_id=self._agent_config.model,
                temperature=self._agent_config.temperature,
                max_tokens=self._agent_config.max_tokens,
                timeout_s=float(self._agent_config.timeout_seconds),
                tags=["researcher", prompt_id.split(".")[1]],
            )
            response = await complete_with_schema(
                self._gateway,
                request,
                response_schema=ResearchBrief,
                fallback_chain=self._agent_config.fallback_chain or None,
            )
            latency_ms = int((time.monotonic() - start) * 1000)
            trace = build_trace_from_response(
                run_uuid=run_uuid,
                node_name="researcher",
                response=response,
                latency_ms=latency_ms,
                iteration=iteration,
            )
            data = parse_llm_json(response.content)
            if not isinstance(data, dict):
                return None

            now_iso = datetime.now(UTC).isoformat()
            fallback_url = proposal.citations[0].url if proposal.citations else ""
            valid_source_types = {"web", "x", "rss", "internal_memory"}

            for fact in data.get("key_facts", []):
                if not isinstance(fact, dict):
                    continue
                fixed_cits: list[dict[str, Any]] = []
                for cite in fact.get("citations", []):
                    if isinstance(cite, str) and cite.strip().startswith(("http://", "https://")):
                        fixed_cits.append(
                            {
                                "url": cite.strip(),
                                "title": cite.strip()[:100],
                                "accessed_at": now_iso,
                                "snippet": str(fact.get("claim", ""))[:200],
                                "source_type": "web",
                            }
                        )
                    elif isinstance(cite, dict):
                        c = dict(cite)
                        url = str(c.get("url", "")).strip()
                        if not url:
                            url = fallback_url
                        c["url"] = url
                        c.setdefault("title", url[:100] or "Source")
                        c.setdefault("accessed_at", now_iso)
                        c.setdefault("snippet", str(c.get("title", ""))[:200])
                        stype = str(c.get("source_type", "web"))
                        c["source_type"] = stype if stype in valid_source_types else "web"
                        fixed_cits.append(c)
                if not fixed_cits and fallback_url:
                    # Grounded fallback to proposal citation; mark claim confidence 0.0 (unverified)
                    fixed_cits.append(
                        {
                            "url": fallback_url,
                            "title": proposal.title[:100],
                            "accessed_at": now_iso,
                            "snippet": str(fact.get("claim", ""))[:200],
                            "source_type": "x",
                        }
                    )
                    fact["confidence"] = 0.0
                fact["citations"] = fixed_cits

            if isinstance(data.get("style_tone_hints"), str):
                data["style_tone_hints"] = [data["style_tone_hints"]]

            data["trace"] = trace
            if "topic_id" not in data or not data["topic_id"]:
                data["topic_id"] = proposal.correlation_id
            elif isinstance(data["topic_id"], str):
                try:
                    data["topic_id"] = UUID(data["topic_id"].replace("run-", ""))
                except ValueError, AttributeError:
                    data["topic_id"] = proposal.correlation_id

            return ResearchBrief.model_validate(data)
        except BudgetExceededError:
            raise
        except Exception as exc:
            logger.warning(
                "researcher_llm_failure",
                error=str(exc),
                prompt_id=prompt_id,
                correlation_id=str(run_uuid),
            )
        return None

    @staticmethod
    def _error_result(run_uuid: UUID) -> dict[str, Any]:
        """Return empty result dict on failure (no crash)."""
        logger.debug("researcher_error_result", run_id=str(run_uuid))
        return {"research_brief": None, "messages": []}

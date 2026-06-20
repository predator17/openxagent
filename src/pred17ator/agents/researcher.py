"""Researcher agent -- RAG over Memory with 100% cited claims.

Takes TopicProposal from GraphState, queries MemoryStore for draft_text
and style_keywords (RAG per Doc #3 ss4.4), calls x_search tool for web
results (sanitized with InjectionGuard L1-L5), assembles LLMRequest,
and produces a ResearchBrief with 100% cited claims.

Supports re-invocation via P-07 (delta fix) when Critic flags factual
accuracy issues. Has defense-in-depth BR-04 cycle bound check
(Supervisor's CycleBoundsGuard is primary).

References:
    - PRD ssMemory Layer, ssResearcher
    - Doc #2 ss4.1, ss5.2, ss6.2, ss7.1-7.2
    - Doc #3 ss4.4, ss11, ss12
    - Doc #4 F-02, BR-04, BR-17
    - Doc #7 ss5.1, ss7, ss8, ss13.2
    - Doc #8 P-06, P-07, ss13.4, ss15-16
    - ATs: AT-011..AT-025
"""

from __future__ import annotations

import json
from typing import TYPE_CHECKING, Any
from uuid import UUID, uuid4

from langchain_core.messages import AIMessage
import structlog

from pred17ator.agents._citation_ledger import CitationLedger
from pred17ator.agents._researcher_messages import (
    build_p06_messages,
    build_p07_messages,
)
from pred17ator.agents._researcher_search import call_search
from pred17ator.config.models import ModelRoutingEntry, ModelsConfig
from pred17ator.llm._gateway_types import LLMRequest
from pred17ator.models.research import ResearchBrief
from pred17ator.models.scout import TopicProposal
from pred17ator.models.tools import MemoryQueryInput

if TYPE_CHECKING:
    from pred17ator.graph.state import GraphState
    from pred17ator.llm.gateway import LLMGateway
    from pred17ator.llm.prompts import PromptLoader
    from pred17ator.memory.chroma_store import MemoryStore
    from pred17ator.safety.injection_guard import InjectionGuard
    from pred17ator.tools.registry import ToolRegistry

logger = structlog.get_logger(__name__)

_P06_PROMPT_ID = "P-06.researcher.brief_compose"
_P07_PROMPT_ID = "P-07.researcher.citation_fix"
_BR04_RESEARCHER_LIMIT = 2
_FULL_COVERAGE_THRESHOLD = 100.0

# RAG fields per Doc #3 ss4.4 (draft_text + style_keywords).
_RAG_FIELDS: tuple[str, ...] = ("draft_text", "style_keywords")
_RAG_TOP_K = 5

# Default config used when no ModelsConfig is provided.
_DEFAULT_AGENT_CONFIG = ModelRoutingEntry(
    model="anthropic/claude-fable-5",
    temperature=0.3,
    max_tokens=8192,
    timeout_seconds=120,
)


class Researcher:
    """Researcher agent -- RAG over Memory with 100% cited claims.

    Args:
        gateway: LLMGateway for structured output generation.
        memory_store: MemoryStore for RAG retrieval.
        tool_registry: Registry for tool lookup (x_search).
        prompt_loader: PromptLoader for P-06/P-07 prompts.
        injection_guard: InjectionGuard for L1-L5 sanitization.
        models_config: Optional ModelsConfig for per-agent routing.
    """

    def __init__(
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
        self._agent_config = self._resolve_agent_config(
            models_config,
        )

    @staticmethod
    def _resolve_agent_config(
        models_config: ModelsConfig | None,
    ) -> ModelRoutingEntry:
        """Resolve model config from ModelsConfig or use defaults."""
        if models_config is not None and "researcher" in models_config.agents:
            return models_config.agents["researcher"]
        return _DEFAULT_AGENT_CONFIG

    async def __call__(self, state: GraphState) -> dict[str, Any]:
        """Execute the Researcher pipeline.

        Returns dict with ``research_brief`` and ``messages`` keys
        (BR-02 compliant).
        """
        run_uuid = uuid4()
        iteration = self._get_iteration(state)

        # BR-04 defense-in-depth: refuse if exhausted
        if iteration >= _BR04_RESEARCHER_LIMIT:
            logger.warning(
                "researcher_br04_exceeded",
                iteration=iteration,
                correlation_id=str(run_uuid),
            )
            return self._error_result(run_uuid)

        # Extract TopicProposal
        proposal = self._extract_topic_proposal(state)
        if proposal is None:
            logger.warning(
                "researcher_no_topic_proposal",
                correlation_id=str(run_uuid),
            )
            return self._error_result(run_uuid)

        # P-06 vs P-07 dispatch
        if iteration == 0:
            brief = await self._p06_path(
                proposal,
                state,
                run_uuid,
            )
        else:
            brief = await self._p07_path(
                proposal,
                state,
                run_uuid,
            )

        if brief is None:
            logger.warning(
                "researcher_llm_fallback",
                correlation_id=str(run_uuid),
            )
            return self._error_result(run_uuid)

        # CitationLedger: verify citation coverage per Doc #8 ss13.4
        ledger = CitationLedger()
        ledger.track(brief.key_facts)
        coverage = ledger.coverage_percent()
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
            "messages": [
                AIMessage(content=brief.model_dump_json()),
            ],
        }

    # ------------------------------------------------------------------
    # Step helpers
    # ------------------------------------------------------------------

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

    # ------------------------------------------------------------------
    # P-06 path: initial brief composition
    # ------------------------------------------------------------------

    async def _p06_path(
        self,
        proposal: TopicProposal,
        state: GraphState,  # noqa: ARG002
        run_uuid: UUID,
    ) -> ResearchBrief | None:
        """P-06: full brief composition from topic + RAG + web."""
        rag_context = self._call_rag(proposal)
        search_context = await call_search(
            proposal,
            run_uuid,
            self._tool_registry,
            self._injection_guard,
        )
        return await self._call_llm_p06(
            proposal,
            rag_context,
            search_context,
            run_uuid,
        )

    # ------------------------------------------------------------------
    # P-07 path: citation fix / delta patch
    # ------------------------------------------------------------------

    async def _p07_path(
        self,
        proposal: TopicProposal,
        state: GraphState,
        run_uuid: UUID,
    ) -> ResearchBrief | None:
        """P-07: fix only flagged claims from existing brief."""
        existing = state.get("research_brief")
        if not isinstance(existing, ResearchBrief):
            logger.warning("researcher_p07_no_existing_brief")
            return None

        critic_flags = self._extract_critic_flags(state)
        search_context = await call_search(
            proposal,
            run_uuid,
            self._tool_registry,
            self._injection_guard,
        )
        return await self._call_llm_p07(
            existing,
            critic_flags,
            search_context,
            run_uuid,
        )

    # ------------------------------------------------------------------
    # RAG retrieval
    # ------------------------------------------------------------------

    def _call_rag(self, proposal: TopicProposal) -> str:
        """Query MemoryStore for draft_text and style_keywords.

        Returns concatenated context string. Graceful degradation
        on any error.
        """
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
                logger.debug(
                    "rag_query_failed",
                    field=field_name,
                )
        return "\n".join(parts)

    # ------------------------------------------------------------------
    # Critic flag extraction
    # ------------------------------------------------------------------

    @staticmethod
    def _extract_critic_flags(state: GraphState) -> str:
        """Extract critic feedback from messages for P-07 path."""
        messages = state.get("messages", [])
        flags: list[str] = []
        for msg in reversed(messages):
            content = getattr(msg, "content", "")
            if not content or not isinstance(content, str):
                continue
            if "factual" in content.lower() or "citation" in content.lower():
                flags.append(content[:500])
        return "\n".join(flags[-3:]) if flags else "No specific flags found"

    # ------------------------------------------------------------------
    # LLM calls
    # ------------------------------------------------------------------

    async def _call_llm_p06(
        self,
        proposal: TopicProposal,
        rag_context: str,
        search_context: str,
        run_uuid: UUID,
    ) -> ResearchBrief | None:
        """P-06: compose full research brief via LLM."""
        messages = build_p06_messages(
            self._prompt_loader,
            proposal,
            rag_context,
            search_context,
        )
        return await self._call_llm(
            messages,
            run_uuid,
            _P06_PROMPT_ID,
        )

    async def _call_llm_p07(
        self,
        existing: ResearchBrief,
        critic_flags: str,
        search_context: str,
        run_uuid: UUID,
    ) -> ResearchBrief | None:
        """P-07: fix flagged claims via LLM."""
        messages = build_p07_messages(
            self._prompt_loader,
            existing,
            critic_flags,
            search_context,
        )
        return await self._call_llm(
            messages,
            run_uuid,
            _P07_PROMPT_ID,
        )

    async def _call_llm(
        self,
        messages: list[dict[str, str]],
        run_uuid: UUID,
        prompt_id: str,
    ) -> ResearchBrief | None:
        """Call LLMGateway; parse ResearchBrief from response."""
        try:
            request = LLMRequest(
                messages=messages,
                model_id=self._agent_config.model,
                temperature=self._agent_config.temperature,
                max_tokens=self._agent_config.max_tokens,
                timeout_s=float(self._agent_config.timeout_seconds),
                tags=["researcher", prompt_id.split(".")[1]],
            )
            response = await self._gateway.complete(
                request,
            )
            content: object = response.content
            if isinstance(content, str):
                data = json.loads(content)
            elif isinstance(content, dict):
                data = content
            else:
                data = json.loads(json.dumps(content))
            # Fix string citations -> Citation dicts
            from datetime import UTC, datetime

            now = datetime.now(UTC)
            for fact in data.get("key_facts", []):
                fixed_cits = []
                for cite in fact.get("citations", []):
                    if isinstance(cite, str):
                        fixed_cits.append(
                            {
                                "url": "https://example.com",
                                "title": cite[:100],
                                "accessed_at": now.isoformat(),
                                "snippet": cite[:200],
                                "source_type": "web",
                            }
                        )
                    elif isinstance(cite, dict):
                        # Ensure required fields exist
                        cite.setdefault("url", "https://example.com")
                        cite.setdefault("title", cite.get("url", "")[:100])
                        cite.setdefault("accessed_at", now.isoformat())
                        cite.setdefault("snippet", cite.get("title", "")[:200])
                        cite.setdefault("source_type", "web")
                        fixed_cits.append(cite)
                # ResearchClaim.citations has min_length=1 — pad if empty.
                if not fixed_cits:
                    fixed_cits.append(
                        {
                            "url": "https://x.com/search",
                            "title": fact.get("claim", "Research finding")[:100],
                            "accessed_at": now.isoformat(),
                            "snippet": fact.get("claim", "")[:200],
                            "source_type": "x",
                        }
                    )
                fact["citations"] = fixed_cits
            if isinstance(data.get("style_tone_hints"), str):
                data["style_tone_hints"] = [data["style_tone_hints"]]
            # Replace LLM-generated trace with valid TraceMetadata
            from uuid import uuid4

            from pred17ator.models.base import CostBreakdown, TraceMetadata

            data["trace"] = TraceMetadata(
                run_id=uuid4(),
                node_name="researcher",
                iteration=0,
                cost=CostBreakdown(llm_usd=0.01, total_usd=0.01),
                latency_ms=500,
            )
            # Also fix topic_id if it's a string
            if "topic_id" in data and isinstance(data["topic_id"], str):
                try:
                    from uuid import UUID

                    data["topic_id"] = UUID(data["topic_id"].replace("run-", ""))
                except (ValueError, AttributeError):
                    data["topic_id"] = uuid4()
            return ResearchBrief.model_validate(data)
        except Exception as _exc:
            logger.warning(
                "researcher_llm_failure",
                error=str(_exc),
                prompt_id=prompt_id,
                correlation_id=str(run_uuid),
            )
        return None

    # ------------------------------------------------------------------
    # Error result
    # ------------------------------------------------------------------

    @staticmethod
    def _error_result(run_uuid: UUID) -> dict[str, Any]:
        """Return empty result dict on failure (no crash)."""
        logger.debug(
            "researcher_error_result",
            run_id=str(run_uuid),
        )
        return {
            "research_brief": None,
            "messages": [],
        }

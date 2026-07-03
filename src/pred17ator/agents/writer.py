"""Writer agent -- platform-adapted drafts (Medium/WeChat/X).

Takes TopicProposal + ResearchBrief from GraphState, queries MemoryStore
for style_keywords and user_feedback_history (RAG per Doc #3 ss4.5),
assembles LLMRequest via PromptLoader (P-09), and produces a WriterOutput
with draft_markdown plus three platform adaptations (Medium, WeChat, X).

Single LLM call produces all adaptations per approved TASK-019 design
decision #1. Post-processor validates/enforces platform constraints
with confidence penalty on truncation (Doc #8 ss13.6).

References:
    - PRD ssData Models, ssMemory Layer, ssWeChat Policy Engine
    - Doc #2 ss4.1 (agent #4), ss5.2, ss6.3
    - Doc #3 ss4.5, ss9
    - Doc #4 F-02 ss6 (AC-02.1-AC-02.5)
    - Doc #7 ss9 (WriterOutput), ss8 (Agent I/O Matrix)
    - Doc #8 P-09, ss13.6, ss15-16
    - ATs: AT-011..AT-025
"""

from __future__ import annotations

import json
from typing import TYPE_CHECKING, Any
from uuid import UUID, uuid4

from langchain_core.messages import AIMessage
import structlog

from pred17ator.agents._writer_adapters import (
    validate_and_enforce_platform_constraints,
)
from pred17ator.agents._writer_messages import build_p09_messages
from pred17ator.config.models import ModelRoutingEntry, ModelsConfig
from pred17ator.llm._gateway_types import LLMRequest
from pred17ator.models.research import ResearchBrief
from pred17ator.models.scout import TopicProposal
from pred17ator.models.tools import MemoryQueryInput
from pred17ator.models.writer import WriterOutput

if TYPE_CHECKING:
    from pred17ator.graph.state import GraphState
    from pred17ator.llm.gateway import LLMGateway
    from pred17ator.llm.prompts import PromptLoader
    from pred17ator.memory.chroma_store import MemoryStore
    from pred17ator.safety.injection_guard import InjectionGuard

logger = structlog.get_logger(__name__)

_P09_PROMPT_ID = "P-09.writer.draft_medium"

# RAG fields per Doc #3 ss4.5 (style_keywords + user_feedback_history).
_RAG_FIELDS: tuple[str, ...] = (
    "style_keywords",
    "user_feedback_history",
)
_RAG_TOP_K = 5

# Default config used when no ModelsConfig is provided.
_DEFAULT_AGENT_CONFIG = ModelRoutingEntry(
    model="anthropic/claude-fable-5",
    temperature=0.7,
    max_tokens=8192,
    timeout_seconds=180,
)


class Writer:
    """Writer agent -- platform-adapted drafts (Medium/WeChat/X).

    Args:
        gateway: LLMGateway for structured output generation.
        memory_store: MemoryStore for RAG retrieval.
        prompt_loader: PromptLoader for P-09 prompt.
        injection_guard: InjectionGuard for L1-L5 sanitization.
        models_config: Optional ModelsConfig for per-agent routing.
    """

    def __init__(
        self,
        gateway: LLMGateway,
        memory_store: MemoryStore,
        prompt_loader: PromptLoader,
        injection_guard: InjectionGuard,
        models_config: ModelsConfig | None = None,
    ) -> None:
        """Initialise Writer with all dependencies."""
        self._gateway = gateway
        self._memory_store = memory_store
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
        if models_config is not None and "writer" in models_config.agents:
            return models_config.agents["writer"]
        return _DEFAULT_AGENT_CONFIG

    async def __call__(self, state: GraphState) -> dict[str, Any]:
        """Execute the Writer pipeline.

        Returns dict with ``current_draft`` and ``messages`` keys
        (BR-02 compliant).
        """
        run_uuid = uuid4()

        # Extract TopicProposal
        proposal = self._extract_topic_proposal(state)
        if proposal is None:
            logger.warning(
                "writer_no_topic_proposal",
                correlation_id=str(run_uuid),
            )
            return self._error_result(run_uuid)

        # Extract ResearchBrief
        brief = self._extract_research_brief(state)
        if brief is None:
            logger.warning(
                "writer_no_research_brief",
                correlation_id=str(run_uuid),
            )
            return self._error_result(run_uuid)

        # RAG retrieval for style context and feedback history
        rag_context = self._call_rag(proposal)
        style_context, feedback_history = _split_rag_context(
            rag_context,
        )

        # Defense-in-depth: sanitize RAG context before LLM (F-4)
        if style_context:
            style_context = self._sanitize_rag(style_context)
        if feedback_history:
            feedback_history = self._sanitize_rag(feedback_history)

        # Build messages and call LLM
        output = await self._call_llm(
            proposal,
            brief,
            style_context,
            feedback_history,
            run_uuid,
        )

        if output is None:
            logger.warning(
                "writer_llm_fallback",
                correlation_id=str(run_uuid),
            )
            return self._error_result(run_uuid)

        # Post-process: enforce platform constraints
        output = _build_platform_output(output)

        logger.debug(
            "writer_complete",
            word_count=output.word_count,
            confidence=output.confidence_score,
            correlation_id=str(run_uuid),
        )
        return {
            "current_draft": output,
            "messages": [
                AIMessage(content=output.model_dump_json()),
            ],
        }

    # ------------------------------------------------------------------
    # State extraction helpers
    # ------------------------------------------------------------------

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

    @staticmethod
    def _extract_research_brief(
        state: GraphState,
    ) -> ResearchBrief | None:
        """Extract ResearchBrief from GraphState.research_brief."""
        brief = state.get("research_brief")
        if isinstance(brief, ResearchBrief):
            return brief
        messages = state.get("messages", [])
        for msg in reversed(messages):
            content = getattr(msg, "content", "")
            if not content or not isinstance(content, str):
                continue
            try:
                return ResearchBrief.model_validate_json(content)
            except Exception:
                logger.debug("message_not_research_brief")
                continue
        return None

    # ------------------------------------------------------------------
    # RAG retrieval
    # ------------------------------------------------------------------

    def _sanitize_rag(self, text: str) -> str:
        """Defense-in-depth sanitization of RAG context (F-4).

        The pre-Supervisor injection guard (P-30) sanitizes user input,
        but RAG-retrieved content from MemoryStore could contain residual
        injection patterns. This is a belt-and-suspenders check.
        """
        try:
            return self._injection_guard.check_clean(
                text,
                source="rag_context",
            )
        except Exception:
            logger.warning("rag_sanitization_failed")
            return ""

    def _call_rag(self, proposal: TopicProposal) -> str:
        """Query MemoryStore for style_keywords and user_feedback_history.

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
    # LLM call
    # ------------------------------------------------------------------

    async def _call_llm(
        self,
        proposal: TopicProposal,
        brief: ResearchBrief,
        style_context: str,
        feedback_history: str,
        run_uuid: UUID,
    ) -> WriterOutput | None:
        """Call LLMGateway; parse WriterOutput from response."""
        try:
            messages = build_p09_messages(
                self._prompt_loader,
                proposal,
                brief,
                style_context,
                feedback_history,
            )
            request = LLMRequest(
                messages=messages,
                model_id=self._agent_config.model,
                temperature=self._agent_config.temperature,
                max_tokens=self._agent_config.max_tokens,
                timeout_s=float(self._agent_config.timeout_seconds),
                tags=["writer", "draft_medium"],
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

            # Post-process LLM JSON to match WriterOutput schema
            from pred17ator.models.base import CostBreakdown, TraceMetadata

            # Map common LLM field name variants to schema field names
            field_map = {
                "medium_adaptation": "medium",
                "wechat_adaptation": "wechat",
                "x_thread_adaptation": "x_thread",
                "x_thread_posts": "x_thread",
                "draft": "draft_markdown",
                "article": "draft_markdown",
                "content": "draft_markdown",
                "body": "draft_markdown",
            }
            for old_key, new_key in field_map.items():
                if old_key in data and new_key not in data:
                    data[new_key] = data.pop(old_key)
                elif old_key in data:
                    data.pop(old_key)

            # Remove any extra fields not in WriterOutput schema
            allowed_keys = {
                "draft_markdown",
                "medium",
                "wechat",
                "x_thread",
                "confidence_score",
                "sources",
                "citations",
                "word_count",
                "primary_language",
                "trace",
                "schema_version",
                "created_at",
                "correlation_id",
            }
            for key in list(data.keys()):
                if key not in allowed_keys:
                    data.pop(key)

            # Extract draft_markdown (may be under different keys)
            md = (
                data.get("draft_markdown")
                or data.get("draft")
                or data.get("content")
                or data.get("article")
                or ""
            )
            if not md and isinstance(data.get("body"), str):
                md = data["body"]
            data["draft_markdown"] = md

            # Build platform adaptations with defaults if missing
            medium_data = data.get("medium") or {}
            if isinstance(medium_data, str):
                medium_data = {"title": medium_data[:200], "subtitle": "", "tags": []}
            data["medium"] = {
                "title": medium_data.get("title", md[:100].split("\n")[0] if md else "Untitled"),
                "subtitle": medium_data.get("subtitle", ""),
                "tags": medium_data.get("tags", ["ai", "finance"]),
            }

            wechat_data = data.get("wechat") or {}
            if isinstance(wechat_data, str):
                wechat_data = {"title": wechat_data[:200]}
            data["wechat"] = {
                "title": wechat_data.get("title", data["medium"]["title"]),
                "summary": wechat_data.get("summary", ""),
                "wechat_friendly_hooks": wechat_data.get("wechat_friendly_hooks") or ["hook"],
                "censorship_safe": wechat_data.get("censorship_safe", True),
            }

            x_data = data.get("x_thread") or data.get("x") or []
            if isinstance(x_data, list):
                # Already a list of posts
                posts = [str(p)[:280] for p in x_data] if x_data else []
            elif isinstance(x_data, str):
                posts = [x_data[:280]]
            elif isinstance(x_data, dict):
                posts = x_data.get("thread_posts") or x_data.get("posts") or []
            else:
                posts = []
            if not posts:
                first_para = md[:280] if md else "Check out our latest article"
                posts = [first_para]
            data["x_thread"] = {"thread_posts": posts}

            # Ensure required scalars
            data.setdefault("confidence_score", 0.8)
            data.setdefault("sources", [])
            data.setdefault("citations", [])

            # Audit F-48: only synthesise trace when the LLM omitted it —
            # and keep the REAL run_id (correlation) with zero claimed cost
            # (actual cost is accounted by the gateway/CostTracker, not
            # invented here; the former hardcoded 0.01 fabricated spend).
            if "trace" not in data or not data["trace"]:
                data["trace"] = TraceMetadata(
                    run_id=run_uuid,
                    node_name="writer",
                    iteration=0,
                    cost=CostBreakdown(llm_usd=0.0, total_usd=0.0),
                    latency_ms=0,
                )

            return WriterOutput.model_validate(data)
        except Exception as _e:
            logger.warning(
                "writer_llm_failure",
                error=str(_e),
                prompt_id=_P09_PROMPT_ID,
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
            "writer_error_result",
            run_id=str(run_uuid),
        )
        return {
            "current_draft": None,
            "messages": [],
        }


# ------------------------------------------------------------------
# Module-level helpers
# ------------------------------------------------------------------


def _split_rag_context(
    rag_context: str,
) -> tuple[str, str]:
    """Split RAG context into style_context and feedback_history.

    Args:
        rag_context: Concatenated RAG context from MemoryStore.

    Returns:
        Tuple of (style_context, feedback_history) strings.
    """
    style_parts: list[str] = []
    feedback_parts: list[str] = []
    for line in rag_context.split("\n"):
        if line.startswith("[style_keywords]:"):
            style_parts.append(line.replace("[style_keywords]:", "").strip())
        elif line.startswith("[user_feedback_history]:"):
            feedback_parts.append(line.replace("[user_feedback_history]:", "").strip())
    return (
        " | ".join(style_parts),
        " | ".join(feedback_parts),
    )


def _build_platform_output(
    output: WriterOutput,
) -> WriterOutput:
    """Post-process WriterOutput for platform constraints.

    Delegates to validate_and_enforce_platform_constraints
    from _writer_adapters module.
    """
    return validate_and_enforce_platform_constraints(output)

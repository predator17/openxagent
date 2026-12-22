"""Writer agent -- X-only single post and thread authoring (Gemini Neon).

Fixes audit H-01, H-04, H-08, M-04:
- 100% X-only (``P-09.writer.draft_x``).
- Appends ``[output]`` to ``draft_history`` so ``derive_last_best_draft``
  indexes align 1:1 with ``critic_history`` (fixes H-04 off-by-one bug!).
- Unified on ``google/gemini-4-neon``; passes ``response_schema=WriterOutput``.
- Enforces X 280-char post limit BEFORE validation so truncation + confidence
  penalty actually works on over-length LLM tweets.
- Stamps honest ``TraceMetadata`` from real ``LLMResponse.cost`` & latency.
"""

from __future__ import annotations

import time
from typing import TYPE_CHECKING, Any
from uuid import UUID, uuid4

from langchain_core.messages import AIMessage
import structlog

from pred17ator.agents._writer_adapters import (
    enforce_x_post_limits,
    validate_and_enforce_platform_constraints,
)
from pred17ator.agents._writer_messages import build_p09_messages
from pred17ator.agents.base import (
    DEFAULT_REASONING_MODEL,
    build_trace_from_response,
    complete_with_schema,
    parse_llm_json,
)
from pred17ator.config.models import ModelRoutingEntry, ModelsConfig
from pred17ator.llm._gateway_types import LLMRequest
from pred17ator.models.activity import activity_node, emit_activity
from pred17ator.models.errors import BudgetExceededError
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

_P09_PROMPT_ID = "P-09.writer.draft_x"
_RAG_FIELDS: tuple[str, ...] = ("style_keywords", "user_feedback_history")
_RAG_TOP_K = 5

_DEFAULT_AGENT_CONFIG = ModelRoutingEntry(
    model=DEFAULT_REASONING_MODEL,
    temperature=0.7,
    max_tokens=4096,
    timeout_seconds=120,
    fallback_chain=[DEFAULT_REASONING_MODEL],
)


class Writer:
    """Writer agent -- X-native single post and connected thread authoring."""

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
        self._agent_config = self._resolve_agent_config(models_config)

    @staticmethod
    def _resolve_agent_config(
        models_config: ModelsConfig | None,
    ) -> ModelRoutingEntry:
        """Resolve model config from ModelsConfig or use defaults."""
        if models_config is not None and "writer" in models_config.agents:
            return models_config.agents["writer"]
        return _DEFAULT_AGENT_CONFIG

    async def __call__(self, state: GraphState) -> dict[str, Any]:
        """Execute the Writer pipeline (X-only)."""
        with activity_node("writer"):
            run_uuid = uuid4()

            proposal = self._extract_topic_proposal(state)
            if proposal is None:
                logger.warning("writer_no_topic_proposal", correlation_id=str(run_uuid))
                return self._error_result(run_uuid)

            brief = self._extract_research_brief(state)
            if brief is None:
                logger.warning("writer_no_research_brief", correlation_id=str(run_uuid))
                return self._error_result(run_uuid)

            post_mode = state.get("post_mode") or "thread"
            emit_activity(
                "activity",
                (
                    "Drafting X post (<=280 chars)"
                    if post_mode == "single"
                    else "Drafting X thread (<=280 chars/tweet)"
                ),
                detail=proposal.title[:120],
                meta={"post_mode": post_mode, "claim_count": len(brief.key_facts)},
            )
            rag_context = self._call_rag(proposal)
            style_context, feedback_history = _split_rag_context(rag_context)

            if style_context:
                style_context = self._sanitize_rag(style_context)
            if feedback_history:
                feedback_history = self._sanitize_rag(feedback_history)

            output, was_truncated = await self._call_llm(
                proposal,
                brief,
                style_context,
                feedback_history,
                run_uuid,
                post_mode=post_mode,
            )

            if output is None:
                logger.warning("writer_llm_fallback", correlation_id=str(run_uuid))
                return self._error_result(run_uuid)

            output = validate_and_enforce_platform_constraints(
                output,
                already_truncated=was_truncated,
            )

            emit_activity(
                "activity",
                f"Drafted {len(output.x_thread.thread_posts)} X post(s) ({output.word_count} words)",
                detail=f"Confidence {output.confidence_score:.0%}",
                meta={
                    "tweet_count": len(output.x_thread.thread_posts),
                    "word_count": output.word_count,
                    "confidence": output.confidence_score,
                },
            )
            logger.debug(
                "writer_complete",
                word_count=output.word_count,
                tweets=len(output.x_thread.thread_posts),
                confidence=output.confidence_score,
                correlation_id=str(run_uuid),
            )
            return {
                "current_draft": output,
                "draft_history": [output],
                "messages": [AIMessage(content=output.model_dump_json())],
            }

    @staticmethod
    def _extract_topic_proposal(state: GraphState) -> TopicProposal | None:
        """Extract TopicProposal from GraphState.topic_proposal."""
        proposal = state.get("topic_proposal")
        if isinstance(proposal, TopicProposal):
            return proposal
        for msg in reversed(state.get("messages", [])):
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
    def _extract_research_brief(state: GraphState) -> ResearchBrief | None:
        """Extract ResearchBrief from GraphState.research_brief."""
        brief = state.get("research_brief")
        if isinstance(brief, ResearchBrief):
            return brief
        for msg in reversed(state.get("messages", [])):
            content = getattr(msg, "content", "")
            if not content or not isinstance(content, str):
                continue
            try:
                return ResearchBrief.model_validate_json(content)
            except Exception:
                logger.debug("message_not_research_brief")
                continue
        return None

    def _sanitize_rag(self, text: str) -> str:
        """Defense-in-depth sanitization of RAG context."""
        try:
            return self._injection_guard.check_clean(text, source="rag_context")
        except Exception:
            logger.warning("rag_sanitization_failed")
            return ""

    def _call_rag(self, proposal: TopicProposal) -> str:
        """Query MemoryStore for style_keywords and user_feedback_history."""
        parts: list[str] = []
        query_text = f"{proposal.title} {proposal.angle}"
        for field_name in _RAG_FIELDS:
            try:
                result = self._memory_store.query(
                    MemoryQueryInput(field=field_name, query=query_text, k=_RAG_TOP_K),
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

    async def _call_llm(
        self,
        proposal: TopicProposal,
        brief: ResearchBrief,
        style_context: str,
        feedback_history: str,
        run_uuid: UUID,
        *,
        post_mode: str = "thread",
    ) -> tuple[WriterOutput | None, bool]:
        """Call LLMGateway; normalise and validate X-only WriterOutput."""
        start = time.monotonic()
        try:
            messages = build_p09_messages(
                self._prompt_loader,
                proposal,
                brief,
                style_context,
                feedback_history,
                post_mode=post_mode,
            )
            request = LLMRequest(
                messages=messages,
                model_id=self._agent_config.model,
                temperature=self._agent_config.temperature,
                max_tokens=self._agent_config.max_tokens,
                timeout_s=float(self._agent_config.timeout_seconds),
                tags=["writer", "draft_x"],
            )
            response = await complete_with_schema(
                self._gateway,
                request,
                response_schema=WriterOutput,
                fallback_chain=self._agent_config.fallback_chain or None,
            )
            latency_ms = int((time.monotonic() - start) * 1000)
            trace = build_trace_from_response(
                run_uuid=run_uuid,
                node_name="writer",
                response=response,
                latency_ms=latency_ms,
            )
            data = parse_llm_json(response.content)
            if not isinstance(data, dict):
                return None, False

            # Map common LLM key aliases to X-only WriterOutput schema
            field_map = {
                "x_thread_adaptation": "x_thread",
                "x_thread_posts": "x_thread",
                "posts": "x_thread",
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

            allowed_keys = {
                "draft_markdown",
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

            md = str(data.get("draft_markdown") or "").strip()

            raw_x = data.get("x_thread")
            hashtags: list[str] = []
            media_attachments: list[str] = []
            mode_val = "single" if post_mode == "single" else "thread"
            if isinstance(raw_x, list):
                raw_posts = [str(p) for p in raw_x if p]
            elif isinstance(raw_x, str):
                raw_posts = [raw_x]
            elif isinstance(raw_x, dict):
                raw_posts = [
                    str(p) for p in (raw_x.get("thread_posts") or raw_x.get("posts") or []) if p
                ]
                hashtags = [str(h) for h in (raw_x.get("hashtags") or []) if h]
                media_attachments = [str(m) for m in (raw_x.get("media_attachments") or []) if m]
                if raw_x.get("mode") in ("thread", "single"):
                    mode_val = str(raw_x["mode"])
            else:
                raw_posts = []

            if not raw_posts:
                fallback_post = md.split("\n\n")[0].strip() if md else proposal.title
                raw_posts = [fallback_post]

            clamped_posts, was_truncated = enforce_x_post_limits(raw_posts, mode=mode_val)
            if not md:
                md = "\n\n".join(f"## Post {i + 1}\n{p}" for i, p in enumerate(clamped_posts))

            data["draft_markdown"] = md
            data["x_thread"] = {
                "thread_posts": clamped_posts,
                "media_attachments": media_attachments,
                "hashtags": hashtags,
                "mode": mode_val,
            }
            data.setdefault("confidence_score", 0.85)
            data.setdefault("sources", [c.url for f in brief.key_facts for c in f.citations][:10])
            data.setdefault("citations", [])
            data["trace"] = trace

            return WriterOutput.model_validate(data), was_truncated
        except BudgetExceededError:
            raise
        except Exception as exc:
            logger.warning(
                "writer_llm_failure",
                error=str(exc),
                prompt_id=_P09_PROMPT_ID,
                correlation_id=str(run_uuid),
            )
        return None, False

    @staticmethod
    def _error_result(run_uuid: UUID) -> dict[str, Any]:
        """Return empty result dict on failure (no crash)."""
        logger.debug("writer_error_result", run_id=str(run_uuid))
        return {"current_draft": None, "messages": []}


def _split_rag_context(rag_context: str) -> tuple[str, str]:
    """Split RAG context into style_context and feedback_history."""
    style_parts: list[str] = []
    feedback_parts: list[str] = []
    for line in rag_context.split("\n"):
        if line.startswith("[style_keywords]:"):
            style_parts.append(line.replace("[style_keywords]:", "").strip())
        elif line.startswith("[user_feedback_history]:"):
            feedback_parts.append(line.replace("[user_feedback_history]:", "").strip())
    return (" | ".join(style_parts), " | ".join(feedback_parts))


def _build_platform_output(output: WriterOutput) -> WriterOutput:
    """Post-process WriterOutput for X constraints."""
    return validate_and_enforce_platform_constraints(output)

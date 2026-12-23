"""Editor / Refiner agent -- targeted X revisions from Critic/User feedback.

Fixes audit H-01, H-03, H-08:
- Unified on ``google/gemini-4-neon``; passes ``response_schema=WriterOutput``.
- Does NOT swallow ``InjectionBlockedError`` inside ``_call_p08b()``.
- Only chooses P-08b when user revision feedback is pending (``revision_requested``
  is True or unconsumed ``revise`` feedback), and clears ``revision_requested``,
  ``safety_report``, and ``last_notified_draft_hash`` on edit so revised drafts
  are cleanly re-critiqued, re-safety-checked, and never falsely flagged stale!
- Enforces X 280-char constraints after editing and stamps real ``TraceMetadata``.
"""

from __future__ import annotations

import time
from typing import TYPE_CHECKING, Any
from uuid import UUID, uuid4

from langchain_core.messages import AIMessage
import structlog

from openxagent.agents._editor_messages import (
    _P12_PROMPT_ID,
    build_p08_messages,
    build_p08b_messages,
    build_section_manifest,
    check_section_diff,
    detect_unfixable_section,
    merge_citations,
)
from openxagent.agents._writer_adapters import (
    enforce_x_post_limits,
    validate_and_enforce_platform_constraints,
)
from openxagent.agents.base import (
    DEFAULT_REASONING_MODEL,
    build_trace_from_response,
    complete_with_schema,
    parse_llm_json,
)
from openxagent.config.models import ModelRoutingEntry, ModelsConfig
from openxagent.llm._gateway_types import LLMRequest
from openxagent.models.activity import activity_node, emit_activity
from openxagent.models.critic import CriticOutput
from openxagent.models.errors import BudgetExceededError, InjectionBlockedError
from openxagent.models.user import UserFeedback
from openxagent.models.writer import WriterOutput

if TYPE_CHECKING:
    from openxagent.graph.state import GraphState
    from openxagent.llm.gateway import LLMGateway
    from openxagent.llm.prompts import PromptLoader
    from openxagent.models.base import TraceMetadata
    from openxagent.safety.injection_guard import InjectionGuard

logger = structlog.get_logger(__name__)

_P08_PROMPT_ID = "P-08.editor.refine"
_P08B_PROMPT_ID = "P-08b.editor.apply_feedback"

_DEFAULT_AGENT_CONFIG = ModelRoutingEntry(
    model=DEFAULT_REASONING_MODEL,
    temperature=0.5,
    max_tokens=4096,
    timeout_seconds=120,
    fallback_chain=[DEFAULT_REASONING_MODEL],
)


class Editor:
    """Editor / Refiner agent -- section-targeted edits for X posts/threads."""

    def __init__(
        self,
        gateway: LLMGateway,
        prompt_loader: PromptLoader,
        injection_guard: InjectionGuard,
        models_config: ModelsConfig | None = None,
    ) -> None:
        """Initialise Editor with all dependencies."""
        self._gateway = gateway
        self._prompt_loader = prompt_loader
        self._injection_guard = injection_guard
        self._agent_config = self._resolve_agent_config(models_config)

    @staticmethod
    def _resolve_agent_config(
        models_config: ModelsConfig | None,
    ) -> ModelRoutingEntry:
        """Resolve model config from ModelsConfig or use defaults."""
        if models_config is not None and "editor" in models_config.agents:
            return models_config.agents["editor"]
        return _DEFAULT_AGENT_CONFIG

    async def __call__(self, state: GraphState) -> dict[str, Any]:
        """Execute the Editor pipeline."""
        with activity_node("editor"):
            run_uuid = uuid4()

            original_draft = self._extract_current_draft(state)
            if original_draft is None:
                logger.warning("editor_no_draft", correlation_id=str(run_uuid))
                return self._error_result(run_uuid)

            critic_output = self._extract_critic_output(state)
            user_feedback = self._extract_pending_user_feedback(state)

            if critic_output is None and user_feedback is None:
                logger.debug("editor_noop", correlation_id=str(run_uuid))
                return {
                    "current_draft": original_draft,
                    "draft_history": [],
                    "messages": [],
                }

            revised: WriterOutput | None
            if user_feedback is not None:
                emit_activity(
                    "activity",
                    "Applying human revision feedback",
                    detail=user_feedback.free_text[:120],
                )
                revised = await self._call_p08b(
                    original_draft,
                    user_feedback,
                    critic_output,
                    state.get("user_demand") or "",
                    run_uuid,
                )
            else:
                unfixable_section = self._detect_unfixable_section(critic_output)
                if unfixable_section is not None:
                    emit_activity(
                        "activity",
                        f"Regenerating flagged section: {unfixable_section}",
                        detail="Targeted partial section rewrite",
                    )
                    revised = await self._call_p12(
                        original_draft,
                        unfixable_section,
                        critic_output,
                        state.get("user_demand") or "",
                        run_uuid,
                    )
                else:
                    suggestion_count = (
                        len(critic_output.revise_suggestions) if critic_output is not None else 0
                    )
                    emit_activity(
                        "activity",
                        "Refining X draft from Critic feedback",
                        detail=f"Addressing {suggestion_count} suggestion(s)",
                        meta={"suggestion_count": suggestion_count},
                    )
                    revised = await self._call_p08(
                        original_draft,
                        critic_output,
                        state.get("user_demand") or "",
                        run_uuid,
                    )

            if revised is None:
                logger.warning("editor_llm_failure", correlation_id=str(run_uuid))
                return self._error_result(run_uuid, original_draft=original_draft)

            revised = merge_citations(original_draft, revised)
            revised = validate_and_enforce_platform_constraints(revised)

            if user_feedback is not None and user_feedback.section_targets:
                check_section_diff(
                    original_draft.draft_markdown,
                    revised.draft_markdown,
                    user_feedback.section_targets,
                )

            emit_activity(
                "activity",
                f"Revised X draft ({len(revised.x_thread.thread_posts)} post(s))",
                detail=f"{revised.word_count} words",
                meta={
                    "tweet_count": len(revised.x_thread.thread_posts),
                    "word_count": revised.word_count,
                },
            )
            logger.debug(
                "editor_complete",
                confidence=revised.confidence_score,
                sources_count=len(revised.sources),
                correlation_id=str(run_uuid),
            )
            return {
                "current_draft": revised,
                "draft_history": [revised],
                "revision_requested": False,
                "safety_report": None,
                "last_notified_draft_hash": None,
                "messages": [AIMessage(content=revised.model_dump_json())],
            }

    @staticmethod
    def _extract_current_draft(state: GraphState) -> WriterOutput | None:
        """Extract WriterOutput from GraphState.current_draft."""
        draft = state.get("current_draft")
        if isinstance(draft, WriterOutput):
            return draft
        for msg in reversed(state.get("messages", [])):
            content = getattr(msg, "content", "")
            if not content or not isinstance(content, str):
                continue
            try:
                return WriterOutput.model_validate_json(content)
            except Exception:
                logger.debug("message_not_writer_output")
                continue
        return None

    @staticmethod
    def _extract_critic_output(state: GraphState) -> CriticOutput | None:
        """Extract last CriticOutput from GraphState.critic_history."""
        history = state.get("critic_history", [])
        if history and isinstance(history[-1], CriticOutput):
            return history[-1]
        return None

    @staticmethod
    def _extract_pending_user_feedback(state: GraphState) -> UserFeedback | None:
        """Extract pending UserFeedback (ignores already-applied or non-revise feedback)."""
        if state.get("revision_requested") is False:
            return None
        history = state.get("feedback_history", [])
        if history and isinstance(history[-1], UserFeedback):
            last = history[-1]
            if last.sentiment == "revise" or state.get("revision_requested") is True:
                return last
        return None

    # Backward-compatible helper alias for unit tests
    _extract_user_feedback = _extract_pending_user_feedback

    @staticmethod
    def _detect_unfixable_section(critic_output: CriticOutput | None) -> str | None:
        """Detect if Critic flagged a section as unfixable."""
        return detect_unfixable_section(critic_output)

    async def _call_p12(
        self,
        draft: WriterOutput,
        section_target: str,
        critic: CriticOutput | None,
        user_demand: str,
        run_uuid: UUID,
    ) -> WriterOutput | None:
        """Call LLM via P-12 (partial section regeneration) path."""
        start = time.monotonic()
        try:
            critic_suggestions = "\n".join(critic.revise_suggestions) if critic is not None else ""
            rendered = self._prompt_loader.render(
                _P12_PROMPT_ID,
                current_draft=draft.model_dump_json(),
                section_target=section_target,
                critic_suggestions=critic_suggestions,
                user_demand=user_demand,
            )
            messages = [{"role": m.role, "content": m.content} for m in rendered.messages]
            request = LLMRequest(
                messages=messages,
                model_id=self._agent_config.model,
                temperature=self._agent_config.temperature,
                max_tokens=self._agent_config.max_tokens,
                timeout_s=float(self._agent_config.timeout_seconds),
                tags=["editor", "partial_regen"],
            )
            response = await complete_with_schema(
                self._gateway,
                request,
                response_schema=WriterOutput,
                fallback_chain=self._agent_config.fallback_chain or None,
            )
            trace = build_trace_from_response(
                run_uuid=run_uuid,
                node_name="editor",
                response=response,
                latency_ms=int((time.monotonic() - start) * 1000),
            )
            return self._parse_writer_output(response.content, draft, trace=trace)
        except BudgetExceededError:
            raise
        except Exception:
            logger.warning(
                "editor_p12_failure",
                prompt_id=_P12_PROMPT_ID,
                section_target=section_target,
            )
        return None

    async def _call_p08(
        self,
        draft: WriterOutput,
        critic: CriticOutput | None,
        user_demand: str,
        run_uuid: UUID,
    ) -> WriterOutput | None:
        """Call LLM via P-08 (Critic-driven refine) path."""
        start = time.monotonic()
        try:
            messages = build_p08_messages(
                self._prompt_loader,
                draft,
                critic,
                user_demand,
            )
            request = LLMRequest(
                messages=messages,
                model_id=self._agent_config.model,
                temperature=self._agent_config.temperature,
                max_tokens=self._agent_config.max_tokens,
                timeout_s=float(self._agent_config.timeout_seconds),
                tags=["editor", "refine"],
            )
            response = await complete_with_schema(
                self._gateway,
                request,
                response_schema=WriterOutput,
                fallback_chain=self._agent_config.fallback_chain or None,
            )
            trace = build_trace_from_response(
                run_uuid=run_uuid,
                node_name="editor",
                response=response,
                latency_ms=int((time.monotonic() - start) * 1000),
            )
            return self._parse_writer_output(response.content, draft, trace=trace)
        except BudgetExceededError:
            raise
        except Exception:
            logger.warning("editor_p08_failure", prompt_id=_P08_PROMPT_ID)
        return None

    async def _call_p08b(
        self,
        draft: WriterOutput,
        feedback: UserFeedback,
        critic: CriticOutput | None,
        user_demand: str,
        run_uuid: UUID,
    ) -> WriterOutput | None:
        """Call LLM via P-08b (feedback-driven section edit) path."""
        # H-03 fix: sanitize OUTSIDE generic catch so InjectionBlockedError ALWAYS propagates!
        sanitized_text = self._sanitize_feedback(feedback.free_text)
        start = time.monotonic()
        try:
            section_manifest = build_section_manifest(draft.draft_markdown)
            messages = build_p08b_messages(
                self._prompt_loader,
                draft,
                sanitized_text,
                feedback.section_targets,
                section_manifest,
                critic,
                user_demand,
            )
            request = LLMRequest(
                messages=messages,
                model_id=self._agent_config.model,
                temperature=self._agent_config.temperature,
                max_tokens=self._agent_config.max_tokens,
                timeout_s=float(self._agent_config.timeout_seconds),
                tags=["editor", "apply_feedback"],
            )
            response = await complete_with_schema(
                self._gateway,
                request,
                response_schema=WriterOutput,
                fallback_chain=self._agent_config.fallback_chain or None,
            )
            trace = build_trace_from_response(
                run_uuid=run_uuid,
                node_name="editor",
                response=response,
                latency_ms=int((time.monotonic() - start) * 1000),
            )
            return self._parse_writer_output(response.content, draft, trace=trace)
        except InjectionBlockedError, BudgetExceededError:
            raise
        except Exception:
            logger.warning("editor_p08b_failure", prompt_id=_P08B_PROMPT_ID)
        return None

    def _sanitize_feedback(self, text: str) -> str:
        """Run InjectionGuard on feedback text; propagates InjectionBlockedError."""
        try:
            return self._injection_guard.check_clean(text, source="feedback")
        except InjectionBlockedError:
            logger.warning("feedback_injection_blocked")
            raise
        except Exception:
            logger.warning("feedback_sanitization_failed")
            return ""

    @staticmethod
    def _parse_writer_output(
        content: str | dict[str, Any] | list[Any],
        original: WriterOutput | None = None,
        trace: TraceMetadata | None = None,
    ) -> WriterOutput | None:
        """Parse and normalise LLM response content into X-only WriterOutput."""
        try:
            parsed = parse_llm_json(content)
            if not isinstance(parsed, dict):
                return None
            # Keep only declared WriterOutput schema fields
            allowed = set(WriterOutput.model_fields.keys())
            data = {k: v for k, v in parsed.items() if k in allowed}
            if "x_thread" in data and isinstance(data["x_thread"], dict):
                posts = data["x_thread"].get("thread_posts") or []
                mode = data["x_thread"].get("mode", "thread")
                clamped, _ = enforce_x_post_limits([str(p) for p in posts], mode=mode)
                if clamped:
                    data["x_thread"] = {**data["x_thread"], "thread_posts": clamped}
            elif original is not None and "x_thread" not in data:
                data["x_thread"] = original.x_thread.model_dump()
            if original is not None:
                data.setdefault("draft_markdown", original.draft_markdown)
                data.setdefault("confidence_score", original.confidence_score)
                data.setdefault("sources", list(original.sources))
                data.setdefault("citations", [c.model_dump() for c in original.citations])
            if trace is not None:
                data["trace"] = trace
            return WriterOutput.model_validate(data)
        except Exception:
            logger.warning("editor_parse_failure")
            return None

    @staticmethod
    def _error_result(
        run_uuid: UUID,
        original_draft: WriterOutput | None = None,
    ) -> dict[str, Any]:
        """Return result dict on failure, preserving original draft if available."""
        logger.debug("editor_error_result", run_id=str(run_uuid))
        if original_draft is not None:
            return {
                "current_draft": original_draft,
                "revision_requested": False,
                "messages": [],
            }
        return {"current_draft": None, "revision_requested": False, "messages": []}


_build_section_manifest = build_section_manifest
_check_section_diff = check_section_diff
_merge_citations = merge_citations

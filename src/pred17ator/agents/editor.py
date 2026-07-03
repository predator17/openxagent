"""Editor / Refiner agent -- section-targeted edits from Critic/User feedback.

Takes WriterOutput (current_draft), optional CriticOutput and/or UserFeedback
from GraphState, then emits a revised WriterOutput. Two prompt paths:

- P-08 (editor/refine.yaml): Critic-driven refine using revise_suggestions
  and rubric_failures.
- P-08b (editor/apply_feedback.yaml): User feedback-driven section-targeted
  edit. Takes priority over P-08 when both inputs are present.

No-op path: returns current_draft unchanged when no CriticOutput or
UserFeedback exists (first-pass scenario, pre-Critic).

Post-processors:
- Section diff verification (P-08b): hash-based check that only targeted
  sections changed.
- Citation preservation: merge sources/citations from original if LLM
  drops any.
- InjectionGuard sanitization on UserFeedback.free_text (EC-05a).

References:
    - PRD US-02, ssCycle Bounds
    - Doc #2 ss4.1 (#6 Editor), ss4.3, ss5.1-5.3
    - Doc #4 F-04, F-05, EC-04a-e, EC-05a
    - Doc #7 ss5.1, ss8, ss9, ss10, ss17
    - Doc #8 P-08, P-08b, ss13.5, ss15-16
    - ATs: AT-039..AT-064
"""

from __future__ import annotations

import json
from typing import TYPE_CHECKING, Any
from uuid import UUID, uuid4

from langchain_core.messages import AIMessage
import structlog

from pred17ator.agents._editor_messages import (
    _P12_PROMPT_ID,
    build_p08_messages,
    build_p08b_messages,
    build_section_manifest,
    check_section_diff,
    detect_unfixable_section,
    merge_citations,
)
from pred17ator.config.models import ModelRoutingEntry, ModelsConfig
from pred17ator.llm._gateway_types import LLMRequest
from pred17ator.models.critic import CriticOutput
from pred17ator.models.user import UserFeedback
from pred17ator.models.writer import WriterOutput

if TYPE_CHECKING:
    from pred17ator.graph.state import GraphState
    from pred17ator.llm.gateway import LLMGateway
    from pred17ator.llm.prompts import PromptLoader
    from pred17ator.safety.injection_guard import InjectionGuard

logger = structlog.get_logger(__name__)

_P08_PROMPT_ID = "P-08.editor.refine"
_P08B_PROMPT_ID = "P-08b.editor.apply_feedback"

# Default config used when no ModelsConfig is provided.
_DEFAULT_AGENT_CONFIG = ModelRoutingEntry(
    model="anthropic/claude-fable-5",
    temperature=0.5,
    max_tokens=8192,
    timeout_seconds=120,
)


class Editor:
    """Editor / Refiner agent -- section-targeted edits from feedback.

    Args:
        gateway: LLMGateway for structured output generation.
        prompt_loader: PromptLoader for P-08/P-08b prompts.
        injection_guard: InjectionGuard for EC-05a sanitization.
        models_config: Optional ModelsConfig for per-agent routing.
    """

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
        """Execute the Editor pipeline.

        Returns dict with ``current_draft`` and ``messages`` keys
        (BR-02 compliant).
        """
        run_uuid = uuid4()

        # 1. Extract current draft
        original_draft = self._extract_current_draft(state)
        if original_draft is None:
            logger.warning(
                "editor_no_draft",
                correlation_id=str(run_uuid),
            )
            return self._error_result(run_uuid)

        # 2. Extract optional inputs
        critic_output = self._extract_critic_output(state)
        user_feedback = self._extract_user_feedback(state)

        # 3. No-op: neither input present
        if critic_output is None and user_feedback is None:
            logger.debug(
                "editor_noop",
                correlation_id=str(run_uuid),
            )
            return {
                "current_draft": original_draft,
                "draft_history": [],
                "messages": [],
            }

        # 4. Choose path and call LLM
        revised: WriterOutput | None
        if user_feedback is not None:
            # P-08b takes priority (even when CriticOutput is present)
            revised = await self._call_p08b(
                original_draft,
                user_feedback,
                critic_output,
                state.get("user_demand") or "",
                run_uuid,
            )
        else:
            # Check for unfixable sections (P-12 dispatch)
            unfixable_section = self._detect_unfixable_section(
                critic_output,
            )
            if unfixable_section is not None:
                revised = await self._call_p12(
                    original_draft,
                    unfixable_section,
                    critic_output,
                    state.get("user_demand") or "",
                    run_uuid,
                )
            else:
                # P-08 path (CriticOutput only)
                revised = await self._call_p08(
                    original_draft,
                    critic_output,
                    state.get("user_demand") or "",
                    run_uuid,
                )

        if revised is None:
            logger.warning(
                "editor_llm_failure",
                correlation_id=str(run_uuid),
            )
            return self._error_result(
                run_uuid,
                original_draft=original_draft,
            )

        # 5. Post-process: citation preservation
        revised = merge_citations(original_draft, revised)

        # 6. Post-process: section diff check (P-08b only)
        if user_feedback is not None and user_feedback.section_targets:
            check_section_diff(
                original_draft.draft_markdown,
                revised.draft_markdown,
                user_feedback.section_targets,
            )

        logger.debug(
            "editor_complete",
            confidence=revised.confidence_score,
            sources_count=len(revised.sources),
            correlation_id=str(run_uuid),
        )
        # Doc #7 §5: draft_history uses the operator.add (append) reducer.
        # Return ONLY the new draft; LangGraph accumulates it onto the
        # existing draft_history via the Annotated reducer.
        return {
            "current_draft": revised,
            "draft_history": [revised],
            "messages": [
                AIMessage(content=revised.model_dump_json()),
            ],
        }

    # ------------------------------------------------------------------
    # State extraction helpers
    # ------------------------------------------------------------------

    @staticmethod
    def _extract_current_draft(
        state: GraphState,
    ) -> WriterOutput | None:
        """Extract WriterOutput from GraphState.current_draft."""
        draft = state.get("current_draft")
        if isinstance(draft, WriterOutput):
            return draft
        messages = state.get("messages", [])
        for msg in reversed(messages):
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
    def _extract_critic_output(
        state: GraphState,
    ) -> CriticOutput | None:
        """Extract last CriticOutput from GraphState.critic_history."""
        history = state.get("critic_history", [])
        if history:
            last = history[-1]
            if isinstance(last, CriticOutput):
                return last
        return None

    @staticmethod
    def _extract_user_feedback(
        state: GraphState,
    ) -> UserFeedback | None:
        """Extract last UserFeedback from GraphState.feedback_history."""
        history = state.get("feedback_history", [])
        if history:
            last = history[-1]
            if isinstance(last, UserFeedback):
                return last
        return None

    # ------------------------------------------------------------------
    # P-12 dispatch detection (delegates to _editor_messages)
    # ------------------------------------------------------------------

    @staticmethod
    def _detect_unfixable_section(
        critic_output: CriticOutput | None,
    ) -> str | None:
        """Detect if Critic flagged a section as unfixable.

        Delegates to :func:`detect_unfixable_section` in the
        ``_editor_messages`` helper module.
        """
        return detect_unfixable_section(critic_output)

    async def _call_p12(
        self,
        draft: WriterOutput,
        section_target: str,
        critic: CriticOutput | None,
        user_demand: str,
        run_uuid: UUID,  # noqa: ARG002
    ) -> WriterOutput | None:
        """Call LLM via P-12 (partial section regeneration) path.

        Used when the Critic flags a section as unfixable by normal
        P-08 refinement. Regenerates only the target section.

        Args:
            draft: Current WriterOutput to revise.
            section_target: Section heading that needs regeneration.
            critic: Last CriticOutput (may contain suggestions).
            user_demand: Original user demand text.
            run_uuid: Correlation UUID for logging.

        Returns:
            Revised WriterOutput, or ``None`` on failure.
        """
        try:
            critic_suggestions = ""
            if critic is not None:
                critic_suggestions = "\n".join(critic.revise_suggestions)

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
            response = await self._gateway.complete(
                request,
            )
            return self._parse_writer_output(response.content)
        except Exception:
            logger.warning(
                "editor_p12_failure",
                prompt_id=_P12_PROMPT_ID,
                section_target=section_target,
            )
        return None

    # ------------------------------------------------------------------
    # LLM call paths
    # ------------------------------------------------------------------

    async def _call_p08(
        self,
        draft: WriterOutput,
        critic: CriticOutput | None,
        user_demand: str,
        run_uuid: UUID,  # noqa: ARG002
    ) -> WriterOutput | None:
        """Call LLM via P-08 (Critic-driven refine) path."""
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
            response = await self._gateway.complete(
                request,
            )
            return self._parse_writer_output(response.content)
        except Exception:
            logger.warning(
                "editor_p08_failure",
                prompt_id=_P08_PROMPT_ID,
            )
        return None

    async def _call_p08b(
        self,
        draft: WriterOutput,
        feedback: UserFeedback,
        critic: CriticOutput | None,
        user_demand: str,
        run_uuid: UUID,  # noqa: ARG002
    ) -> WriterOutput | None:
        """Call LLM via P-08b (feedback-driven section edit) path."""
        try:
            # EC-05a: sanitize feedback text before LLM consumption
            sanitized_text = self._sanitize_feedback(feedback.free_text)
            section_manifest = build_section_manifest(
                draft.draft_markdown,
            )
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
            response = await self._gateway.complete(
                request,
            )
            return self._parse_writer_output(response.content)
        except Exception:
            logger.warning(
                "editor_p08b_failure",
                prompt_id=_P08B_PROMPT_ID,
            )
        return None

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------

    def _sanitize_feedback(self, text: str) -> str:
        """Run InjectionGuard on feedback text (EC-05a).

        Defense-in-depth: UserFeedback.free_text is untrusted and
        must be sanitized before LLM consumption per Doc #12 ss10.

        Audit F-51: a *blocked* feedback is a security event, not an
        empty edit request — re-raise so the node surfaces it instead of
        laundering it into a paid no-op P-08b call.
        """
        from pred17ator.models.errors import InjectionBlockedError  # noqa: PLC0415

        try:
            return self._injection_guard.check_clean(
                text,
                source="feedback",
            )
        except InjectionBlockedError:
            logger.warning("feedback_injection_blocked")
            raise
        except Exception:
            logger.warning("feedback_sanitization_failed")
            return ""

    @staticmethod
    def _parse_writer_output(
        content: str | dict[str, Any] | list[Any],
    ) -> WriterOutput | None:
        """Parse LLM response content into WriterOutput."""
        try:
            if isinstance(content, dict):
                return WriterOutput.model_validate(content)
            content_str = content if isinstance(content, str) else json.dumps(content)
            return WriterOutput.model_validate_json(content_str)
        except Exception:
            logger.warning("editor_parse_failure")
            return None

    @staticmethod
    def _error_result(
        run_uuid: UUID,
        original_draft: WriterOutput | None = None,
    ) -> dict[str, Any]:
        """Return result dict on failure, preserving original draft if available.

        On LLM failure, the original draft is returned unchanged rather than
        destroying it. This prevents downstream agents from losing work.
        """
        logger.debug(
            "editor_error_result",
            run_id=str(run_uuid),
        )
        if original_draft is not None:
            return {"current_draft": original_draft, "messages": []}
        return {"current_draft": None, "messages": []}


# ------------------------------------------------------------------
# Public re-exports for backward compatibility with tests
# ------------------------------------------------------------------

# These private-name re-exports allow tests to import post-processors
# from the editor module directly (used by test_editor.py).
_build_section_manifest = build_section_manifest
_check_section_diff = check_section_diff
_merge_citations = merge_citations

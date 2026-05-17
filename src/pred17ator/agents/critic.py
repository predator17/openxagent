"""Quality Critic agent -- rubric scoring with frozen weights (ADR-0017).

Takes WriterOutput (current_draft), optional VisualOutput, ResearchBrief,
and previous CriticOutput from GraphState, then evaluates the draft against
the frozen 7-dimension rubric via P-14 and emits a CriticOutput appended
to critic_history. Optionally calls P-15 for delta explanation.

Two prompt paths:
- P-14 (critic/rubric_eval.yaml): Full rubric evaluation producing
  7-dimension CriticOutput with weighted total.
- P-15 (critic/delta_explain.yaml): Delta explanation after P-14
  succeeds, producing a delta_summary text.

Post-processors (in _critic_messages.py):
- compute_delta: delta_vs_previous from critic_history[-1].
- compute_quality_band: red < 70, amber 70-87, green >= 88.
- build_rubric_failures: dimensions below targets.
- set_factual_flags: re_invoke_researcher if factual_accuracy < 100%.
- Anti-self-eval: fallback to next model when critic == writer model.

References:
    - PRD Quality Critic Rubric, Cycle Bounds
    - Doc #2 S4.1 (#7 Critic), S4.3, S5.1-5.3
    - Doc #4 F-06, EC-04a-e
    - Doc #7 S5.1, S8, S10
    - Doc #8 P-14, P-15
    - ATs: AT-065..AT-078
"""

from __future__ import annotations

import json
from typing import TYPE_CHECKING, Any
from uuid import UUID, uuid4

from langchain_core.messages import AIMessage
import structlog

from pred17ator.agents._critic_messages import (
    build_p14_messages,
    build_p15_messages,
    build_rubric_failures,
    compute_delta,
    compute_quality_band,
    set_factual_flags,
)
from pred17ator.config.models import ModelRoutingEntry, ModelsConfig
from pred17ator.llm._gateway_types import LLMRequest
from pred17ator.models.critic import CriticOutput
from pred17ator.models.research import ResearchBrief
from pred17ator.models.writer import WriterOutput

if TYPE_CHECKING:
    from pred17ator.graph.state import GraphState
    from pred17ator.llm.gateway import LLMGateway
    from pred17ator.llm.prompts import PromptLoader

logger = structlog.get_logger(__name__)

_P14_PROMPT_ID = "P-14.critic.rubric_eval"

# Default config used when no ModelsConfig is provided.
_DEFAULT_AGENT_CONFIG = ModelRoutingEntry(
    model="anthropic/claude-opus-4-7",
    temperature=0.2,
    max_tokens=4096,
    timeout_seconds=60,
    fallback_chain=[
        "anthropic/claude-opus-4-7",
        "x-ai/grok-4",
        "deepseek/deepseek-chat",
    ],
)

# P-14 / P-15 token limits from Doc #8.
_P14_MAX_TOKENS = 1500
_P15_MAX_TOKENS = 600


class Critic:
    """Quality Critic agent -- rubric scoring with frozen weights.

    Args:
        gateway: LLMGateway for structured output generation.
        prompt_loader: PromptLoader for P-14/P-15 prompts.
        models_config: Optional ModelsConfig for per-agent routing.
    """

    def __init__(
        self,
        gateway: LLMGateway,
        prompt_loader: PromptLoader,
        models_config: ModelsConfig | None = None,
    ) -> None:
        """Initialise Critic with all dependencies."""
        self._gateway = gateway
        self._prompt_loader = prompt_loader
        self._models_config = models_config
        self._agent_config = self._resolve_agent_config(models_config)

    @staticmethod
    def _resolve_agent_config(
        models_config: ModelsConfig | None,
    ) -> ModelRoutingEntry:
        """Resolve model config from ModelsConfig or use defaults."""
        if models_config is not None and "critic" in models_config.agents:
            return models_config.agents["critic"]
        return _DEFAULT_AGENT_CONFIG

    async def __call__(self, state: GraphState) -> dict[str, Any]:
        """Execute the Critic pipeline.

        Returns dict with ``critic_history`` and ``messages`` keys
        (BR-02 compliant).
        """
        run_uuid = uuid4()

        # 1. Extract current draft
        draft = self._extract_current_draft(state)
        if draft is None:
            logger.warning(
                "critic_no_draft",
                correlation_id=str(run_uuid),
            )
            return self._error_result(run_uuid, state)

        # 2. Extract optional inputs
        previous_critic = self._extract_previous_critic(state)
        research_brief = self._extract_research_brief(state)
        writer_model = self._resolve_writer_model()

        # 3. Resolve model (anti-self-eval)
        model_id = self._resolve_eval_model(writer_model)

        # 4. Call P-14
        critic_output = await self._call_p14(
            draft=draft,
            previous_critic=previous_critic,
            research_brief=research_brief,
            visual_assets=state.get("visual_assets"),
            writer_model=writer_model,
            model_id=model_id,
            run_uuid=run_uuid,
        )

        if critic_output is None:
            logger.warning(
                "critic_p14_failure",
                correlation_id=str(run_uuid),
            )
            return self._error_result(run_uuid, state)

        # 5. Post-process: delta, quality band, failures, factual flags
        critic_output = compute_delta(critic_output, previous_critic)
        critic_output = compute_quality_band(critic_output)
        critic_output = build_rubric_failures(critic_output)
        critic_output = set_factual_flags(critic_output)

        # 6. Optional: P-15 delta explanation
        if previous_critic is not None:
            critic_output = await self._call_p15(
                draft=draft,
                previous_critic=previous_critic,
                critic_output=critic_output,
                model_id=model_id,
                run_uuid=run_uuid,
            )

        logger.debug(
            "critic_complete",
            overall_score=critic_output.overall_score,
            quality_band=critic_output.quality_band,
            correlation_id=str(run_uuid),
        )
        # Accumulate into existing history (LangGraph overwrite semantics
        # require the full list to be returned, not just the new entry).
        history = list(state.get("critic_history", []))
        history.append(critic_output)
        return {
            "critic_history": history,
            "messages": [
                AIMessage(content=critic_output.model_dump_json()),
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
    def _extract_previous_critic(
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
    def _extract_research_brief(
        state: GraphState,
    ) -> ResearchBrief | None:
        """Extract ResearchBrief from GraphState.research_brief."""
        brief = state.get("research_brief")
        if isinstance(brief, ResearchBrief):
            return brief
        return None

    # ------------------------------------------------------------------
    # Model resolution (anti-self-eval)
    # ------------------------------------------------------------------

    def _resolve_writer_model(self) -> str:
        """Resolve the Writer's model from ModelsConfig."""
        if self._models_config is not None:
            writer_cfg = self._models_config.agents.get("writer")
            if writer_cfg is not None:
                return writer_cfg.model
        return "anthropic/claude-opus-4-7"

    def _resolve_eval_model(self, writer_model: str) -> str:
        """Resolve model for evaluation, applying anti-self-eval.

        If the critic model matches the writer model, fall back to
        the next model in the fallback chain.
        """
        critic_model = self._agent_config.model
        if critic_model == writer_model:
            chain = self._agent_config.fallback_chain
            for candidate in chain:
                if candidate != writer_model:
                    logger.warning(
                        "critic_anti_self_eval",
                        writer_model=writer_model,
                        fallback_model=candidate,
                    )
                    return candidate
            logger.error(
                "critic_anti_self_eval_exhausted",
                writer_model=writer_model,
                chain=chain,
            )
            return "x-ai/grok-4"
        return critic_model

    # ------------------------------------------------------------------
    # LLM call paths
    # ------------------------------------------------------------------

    async def _call_p14(
        self,
        draft: WriterOutput,
        previous_critic: CriticOutput | None,
        research_brief: ResearchBrief | None,
        visual_assets: object,
        writer_model: str,
        model_id: str,
        run_uuid: UUID,
    ) -> CriticOutput | None:
        """Call LLM via P-14 (rubric evaluation) path."""
        try:
            messages = build_p14_messages(
                self._prompt_loader,
                draft,
                previous_critic,
                research_brief,
                visual_assets,
                writer_model,
            )
            request = LLMRequest(
                messages=messages,
                model_id=model_id,
                temperature=0.0,  # P-14 overrides agent default
                max_tokens=_P14_MAX_TOKENS,
                timeout_s=float(self._agent_config.timeout_seconds),
                tags=["critic", "rubric_eval"],
                response_schema_name="CriticOutput",
            )
            response = await self._gateway.complete(
                request,
                response_schema=CriticOutput,
            )
            return self._parse_critic_output(response.content)
        except Exception:
            logger.warning(
                "critic_p14_exception",
                prompt_id=_P14_PROMPT_ID,
                correlation_id=str(run_uuid),
            )
        return None

    async def _call_p15(
        self,
        draft: WriterOutput,
        previous_critic: CriticOutput,
        critic_output: CriticOutput,
        model_id: str,
        run_uuid: UUID,
    ) -> CriticOutput:
        """Call LLM via P-15 (delta explanation) path.

        P-15 is optional and non-blocking. On failure, the
        critic_output is returned unchanged (no delta_summary).
        """
        try:
            messages = build_p15_messages(
                self._prompt_loader,
                draft,
                previous_critic,
            )
            request = LLMRequest(
                messages=messages,
                model_id=model_id,
                temperature=0.0,
                max_tokens=_P15_MAX_TOKENS,
                timeout_s=float(self._agent_config.timeout_seconds),
                tags=["critic", "delta_explain"],
            )
            response = await self._gateway.complete(request)
            content = response.content
            if isinstance(content, str) and content.strip():
                return critic_output.model_copy(
                    update={"delta_summary": content.strip()},
                )
        except Exception:
            logger.debug(
                "critic_p15_failure",
                correlation_id=str(run_uuid),
            )
        return critic_output

    # ------------------------------------------------------------------
    # Parsing helpers
    # ------------------------------------------------------------------

    @staticmethod
    def _parse_critic_output(
        content: str | dict[str, Any] | list[Any],
    ) -> CriticOutput | None:
        """Parse LLM response content into CriticOutput (EC-04a).

        Robust parsing with fallback: dict, json.dumps, exception
        returns None.
        """
        try:
            if isinstance(content, dict):
                return CriticOutput.model_validate(content)
            content_str = content if isinstance(content, str) else json.dumps(content)
            return CriticOutput.model_validate_json(content_str)
        except Exception:
            logger.warning("critic_parse_failure")
            return None

    @staticmethod
    def _error_result(
        run_uuid: UUID,
        state: GraphState | None = None,
    ) -> dict[str, Any]:
        """Return result dict on failure, preserving existing history."""
        logger.debug(
            "critic_error_result",
            run_id=str(run_uuid),
        )
        # Preserve existing critic_history on failure so that
        # LangGraph overwrite semantics don't lose prior evaluations.
        history = list((state or {}).get("critic_history", []))
        return {"critic_history": history, "messages": []}

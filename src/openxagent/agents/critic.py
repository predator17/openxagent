"""Quality Critic agent -- frozen 7-dimension X rubric (Gemini Neon).

Fixes audit H-01, H-07, H-08, M-05:
- Unified on ``google/gemini-4-neon`` with ``allow_self_eval: bool = True``
  default (configurable; NEVER secretly falls back to an unconfigured model!).
- Passes ``response_schema=CriticOutput`` to ``LLMGateway.complete()``.
- No silent ``70.0`` score padding for missing rubric dimensions — missing
  dimensions fail parsing so corrective retry fires.
- Always recomputes ``weighted_average`` from frozen weights after enforcing
  frozen weights, eliminating ``_matches_rubric_math`` false validation crashes.
- Unifies quality band threshold to ``green >= 85`` and honors configured
  ``temperature`` and ``max_tokens``.
- Stamps honest ``TraceMetadata`` from real ``LLMResponse.cost`` & latency.
"""

from __future__ import annotations

import time
from typing import TYPE_CHECKING, Any
from uuid import UUID, uuid4

from langchain_core.messages import AIMessage
import structlog

from openxagent.agents._critic_messages import (
    build_p14_messages,
    build_p15_messages,
    build_rubric_failures,
    compute_delta,
    compute_quality_band,
    set_factual_flags,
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
from openxagent.models.base import CostBreakdown, TraceMetadata
from openxagent.models.critic import _FROZEN_WEIGHTS, CriticOutput
from openxagent.models.errors import BudgetExceededError
from openxagent.models.research import ResearchBrief
from openxagent.models.writer import WriterOutput

if TYPE_CHECKING:
    from openxagent.graph.state import GraphState
    from openxagent.llm.gateway import LLMGateway
    from openxagent.llm.prompts import PromptLoader

logger = structlog.get_logger(__name__)

_P14_PROMPT_ID = "P-14.critic.rubric_eval"
_P15_MAX_TOKENS = 1024

_VALID_DIMENSIONS = tuple(_FROZEN_WEIGHTS.keys())

_DIMENSION_ALIASES: dict[str, str] = {
    "factual": "factual_accuracy",
    "accuracy": "factual_accuracy",
    "factuality": "factual_accuracy",
    "facts": "factual_accuracy",
    "engagement": "engagement_potential",
    "engagement_potential": "engagement_potential",
    "viral_potential": "engagement_potential",
    "clarity": "clarity_readability",
    "readability": "clarity_readability",
    "style_tone": "clarity_readability",
    "style": "clarity_readability",
    "writing_quality": "clarity_readability",
    "emotion": "emotional_resonance",
    "emotional": "emotional_resonance",
    "resonance": "emotional_resonance",
    "trend_alignment": "trend_mood_alignment",
    "mood": "trend_mood_alignment",
    "trend": "trend_mood_alignment",
    "relevance": "trend_mood_alignment",
    "platform": "platform_optimization",
    "format": "platform_optimization",
    "x_fit": "platform_optimization",
    "visual": "visual_synergy",
}


def _postprocess_critic_json(
    data: dict[str, Any],
    trace: TraceMetadata | None = None,
) -> dict[str, Any]:
    """Normalise LLM Critic JSON strictly (no fake 70.0 padding for missing dims)."""
    out = dict(data)
    raw_dimensions = out.pop("dimensions", None)
    rubric = out.get("rubric") or raw_dimensions or []

    normalised: list[dict[str, Any]] = []
    for entry in rubric:
        if not isinstance(entry, dict):
            continue
        item = dict(entry)
        raw_name = item.pop("name", None)
        raw_dim = item.get("dimension") or raw_name or ""
        dim = str(raw_dim).strip().lower().replace("-", "_").replace(" ", "_")
        canonical = _DIMENSION_ALIASES.get(dim, dim)
        if canonical not in _VALID_DIMENSIONS:
            continue
        item["dimension"] = canonical
        if "score" in item and isinstance(item["score"], str):
            item["score"] = float(item["score"])
        item["score"] = max(0.0, min(100.0, float(item["score"])))
        # Enforce ADR-0017 frozen weights
        item["weight"] = _FROZEN_WEIGHTS[canonical]
        rationale = str(item.get("rationale") or "").strip()
        if len(rationale) < 10:
            rationale = f"{canonical.replace('_', ' ')}: {rationale or 'evaluated'}."
        item["rationale"] = rationale[:600]
        item.setdefault("evidence", [])
        normalised.append(item)

    seen: set[str] = set()
    deduped: list[dict[str, Any]] = []
    for entry in normalised:
        if entry["dimension"] not in seen:
            seen.add(entry["dimension"])
            deduped.append(entry)

    # Audit H-07: do NOT fabricate fake 70.0 scores when dimensions are missing!
    if len(deduped) != len(_VALID_DIMENSIONS):
        missing = sorted(set(_VALID_DIMENSIONS) - seen)
        msg = f"Critic JSON missing required rubric dimensions: {missing}"
        raise ValueError(msg)

    out["rubric"] = deduped

    # Always recompute weighted_average from frozen weights (H-07 fix)
    wsum = round(sum(e["weight"] * e["score"] for e in deduped), 2)
    out["weighted_average"] = wsum

    if "overall_score" not in out or not isinstance(out["overall_score"], (int, float)):
        out["overall_score"] = wsum
    else:
        out["overall_score"] = max(0.0, min(100.0, float(out["overall_score"])))

    if "factual_accuracy_pct" not in out:
        for e in deduped:
            if e["dimension"] == "factual_accuracy":
                out["factual_accuracy_pct"] = e["score"]
                break

    out.setdefault("iteration", 0)
    overall = float(out["overall_score"])
    out["quality_band"] = "green" if overall >= 85.0 else ("amber" if overall >= 70.0 else "red")

    if trace is not None:
        out["trace"] = trace
    elif "trace" not in out or not isinstance(out.get("trace"), (dict, TraceMetadata)):
        out["trace"] = TraceMetadata(
            run_id=uuid4(),
            node_name="critic",
            iteration=int(out["iteration"]),
            cost=CostBreakdown(llm_usd=0.0, total_usd=0.0),
            latency_ms=0,
        )

    return out


_DEFAULT_AGENT_CONFIG = ModelRoutingEntry(
    model=DEFAULT_REASONING_MODEL,
    temperature=0.2,
    max_tokens=4096,
    timeout_seconds=60,
    fallback_chain=[DEFAULT_REASONING_MODEL],
)


class Critic:
    """Quality Critic agent -- frozen 7-dimension X rubric scoring."""

    def __init__(
        self,
        gateway: LLMGateway,
        prompt_loader: PromptLoader,
        models_config: ModelsConfig | None = None,
        *,
        allow_self_eval: bool = True,
    ) -> None:
        """Initialise Critic with dependencies.

        Args:
            gateway: LLMGateway for structured evaluation.
            prompt_loader: PromptLoader for P-14/P-15 prompts.
            models_config: Optional per-agent model routing config.
            allow_self_eval: When ``True`` (default — unified Gemini Neon),
                Critic uses its configured primary model even when Writer uses
                the same model. When ``False``, selects a distinct model from
                ``fallback_chain`` if one is explicitly configured.
        """
        self._gateway = gateway
        self._prompt_loader = prompt_loader
        self._models_config = models_config
        self._allow_self_eval = allow_self_eval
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
        """Execute the Critic evaluation pipeline."""
        with activity_node("critic"):
            run_uuid = uuid4()

            draft = self._extract_current_draft(state)
            if draft is None:
                logger.warning("critic_no_draft", correlation_id=str(run_uuid))
                return self._error_result(run_uuid)

            previous_critic = self._extract_previous_critic(state)
            research_brief = self._extract_research_brief(state)
            writer_model = self._resolve_writer_model()
            model_id = self._resolve_eval_model(writer_model)
            iteration = len(state.get("critic_history") or [])

            emit_activity(
                "activity",
                "Scoring draft against 7-dimension Critic rubric",
                detail=f"Pass #{iteration + 1} · model={model_id}",
                meta={"iteration": iteration, "model": model_id},
            )

            critic_output = await self._call_p14(
                draft=draft,
                previous_critic=previous_critic,
                research_brief=research_brief,
                visual_assets=state.get("visual_assets"),
                writer_model=writer_model,
                model_id=model_id,
                run_uuid=run_uuid,
                iteration=iteration,
            )

            if critic_output is None:
                logger.warning("critic_p14_failure", correlation_id=str(run_uuid))
                return self._error_result(run_uuid)

            critic_output = compute_delta(critic_output, previous_critic)
            critic_output = compute_quality_band(critic_output)
            critic_output = build_rubric_failures(critic_output)
            critic_output = set_factual_flags(critic_output)

            if previous_critic is not None:
                emit_activity(
                    "activity",
                    "Explaining score delta vs previous draft",
                    detail=f"Score {critic_output.overall_score:.1f}/100",
                    meta={"overall_score": critic_output.overall_score},
                )
                critic_output = await self._call_p15(
                    draft=draft,
                    previous_critic=previous_critic,
                    critic_output=critic_output,
                    model_id=model_id,
                    run_uuid=run_uuid,
                )

            emit_activity(
                "activity",
                (
                    f"Critic scored draft {critic_output.overall_score:.1f}/100 "
                    f"({critic_output.quality_band})"
                ),
                detail=f"{len(critic_output.revise_suggestions)} revision suggestion(s)",
                meta={
                    "overall_score": critic_output.overall_score,
                    "quality_band": critic_output.quality_band,
                    "iteration": iteration,
                },
            )
            logger.debug(
                "critic_complete",
                overall_score=critic_output.overall_score,
                quality_band=critic_output.quality_band,
                correlation_id=str(run_uuid),
            )
            return {
                "critic_history": [critic_output],
                "messages": [AIMessage(content=critic_output.model_dump_json())],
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
    def _extract_previous_critic(state: GraphState) -> CriticOutput | None:
        """Extract last CriticOutput from GraphState.critic_history."""
        history = state.get("critic_history", [])
        if history and isinstance(history[-1], CriticOutput):
            return history[-1]
        return None

    @staticmethod
    def _extract_research_brief(state: GraphState) -> ResearchBrief | None:
        """Extract ResearchBrief from GraphState.research_brief."""
        brief = state.get("research_brief")
        return brief if isinstance(brief, ResearchBrief) else None

    def _resolve_writer_model(self) -> str:
        """Resolve the Writer's model from ModelsConfig."""
        if self._models_config is not None:
            writer_cfg = self._models_config.agents.get("writer")
            if writer_cfg is not None:
                return writer_cfg.model
        return DEFAULT_REASONING_MODEL

    def _resolve_eval_model(self, writer_model: str) -> str:
        """Resolve model for evaluation (honors unified Gemini Neon by default)."""
        critic_model = self._agent_config.model
        if self._allow_self_eval or critic_model != writer_model:
            return critic_model
        for candidate in self._agent_config.fallback_chain:
            if candidate != writer_model:
                logger.info(
                    "critic_anti_self_eval",
                    writer_model=writer_model,
                    fallback_model=candidate,
                )
                return candidate
        # Never secretly switch to an unconfigured fallback model
        logger.warning(
            "critic_anti_self_eval_no_distinct_fallback",
            model=critic_model,
        )
        return critic_model

    async def _call_p14(  # noqa: PLR0917
        self,
        draft: WriterOutput,
        previous_critic: CriticOutput | None,
        research_brief: ResearchBrief | None,
        visual_assets: object,
        writer_model: str,
        model_id: str,
        run_uuid: UUID,
        iteration: int = 0,
    ) -> CriticOutput | None:
        """Call LLM via P-14 (rubric evaluation) path."""
        start = time.monotonic()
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
                temperature=self._agent_config.temperature,
                max_tokens=self._agent_config.max_tokens,
                timeout_s=float(self._agent_config.timeout_seconds),
                tags=["critic", "rubric_eval"],
            )
            response = await complete_with_schema(
                self._gateway,
                request,
                response_schema=CriticOutput,
                fallback_chain=self._agent_config.fallback_chain or None,
            )
            latency_ms = int((time.monotonic() - start) * 1000)
            trace = build_trace_from_response(
                run_uuid=run_uuid,
                node_name="critic",
                response=response,
                latency_ms=latency_ms,
                iteration=iteration,
            )
            return self._parse_critic_output(response.content, trace=trace)
        except BudgetExceededError:
            raise
        except Exception as exc:
            logger.warning(
                "critic_p14_exception",
                prompt_id=_P14_PROMPT_ID,
                correlation_id=str(run_uuid),
                error=str(exc),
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
        """Call LLM via P-15 (delta explanation) path."""
        try:
            messages = build_p15_messages(
                self._prompt_loader,
                draft,
                previous_critic,
                current_critic=critic_output,
            )
            request = LLMRequest(
                messages=messages,
                model_id=model_id,
                temperature=0.0,
                max_tokens=_P15_MAX_TOKENS,
                timeout_s=float(self._agent_config.timeout_seconds),
                tags=["critic", "delta_explain"],
            )
            response = await complete_with_schema(
                self._gateway,
                request,
                fallback_chain=self._agent_config.fallback_chain or None,
            )
            content = response.content
            if isinstance(content, str) and content.strip():
                return critic_output.model_copy(
                    update={"delta_summary": content.strip()},
                )
        except BudgetExceededError:
            raise
        except Exception as exc:
            logger.debug("critic_p15_failure", correlation_id=str(run_uuid), error=str(exc))
        return critic_output

    @staticmethod
    def _parse_critic_output(
        content: str | dict[str, Any] | list[Any],
        trace: TraceMetadata | None = None,
    ) -> CriticOutput | None:
        """Parse LLM response content into CriticOutput cleanly."""
        try:
            parsed = parse_llm_json(content)
            if not isinstance(parsed, dict):
                return None
            processed = _postprocess_critic_json(parsed, trace=trace)
            return CriticOutput.model_validate(processed)
        except Exception as exc:
            logger.warning("critic_parse_failure", error=str(exc))
            return None

    @staticmethod
    def _error_result(run_uuid: UUID) -> dict[str, Any]:
        """Return result dict on failure (appends nothing; state unchanged)."""
        logger.debug("critic_error_result", run_id=str(run_uuid))
        return {"critic_history": [], "messages": []}

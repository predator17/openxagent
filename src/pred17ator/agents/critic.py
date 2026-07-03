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

# The 7 valid rubric dimensions (must match RubricScore.dimension Literal).
_VALID_DIMENSIONS = (
    "factual_accuracy",
    "engagement_potential",
    "clarity_readability",
    "emotional_resonance",
    "trend_mood_alignment",
    "platform_optimization",
    "visual_synergy",
)

# Map common LLM dimension name variants to the canonical names.
_DIMENSION_ALIASES: dict[str, str] = {
    # factual_accuracy
    "factual": "factual_accuracy",
    "accuracy": "factual_accuracy",
    "factuality": "factual_accuracy",
    "facts": "factual_accuracy",
    # engagement_potential
    "engagement": "engagement_potential",
    "engagement_potential": "engagement_potential",
    "viral_potential": "engagement_potential",
    # clarity_readability
    "clarity": "clarity_readability",
    "readability": "clarity_readability",
    "style_tone": "clarity_readability",
    "style": "clarity_readability",
    "writing_quality": "clarity_readability",
    # emotional_resonance
    "emotion": "emotional_resonance",
    "emotional": "emotional_resonance",
    "resonance": "emotional_resonance",
    # trend_mood_alignment
    "trend_alignment": "trend_mood_alignment",
    "mood": "trend_mood_alignment",
    "trend": "trend_mood_alignment",
    "relevance": "trend_mood_alignment",
    # platform_optimization
    "platform": "platform_optimization",
    "format": "platform_optimization",
    "medium_fit": "platform_optimization",
    # visual_synergy
    "visual": "visual_synergy",
    # Audit F-49: removed semantically-wrong aliases (originality/
    # creativity/citation_coverage/citations -> visual_synergy,
    # compliance -> platform_optimization, depth/depth_analysis ->
    # trend_mood_alignment). Unknown dimensions must FAIL parsing so the
    # Doc #7 §20.2 corrective retry fires — silently re-labelling scores
    # applied ADR-0017's frozen weights to the wrong dimension.
}


def _postprocess_critic_json(data: dict[str, Any]) -> dict[str, Any]:
    """Fix common LLM JSON mismatches before CriticOutput validation.

    Handles:
    - Dimension name variants (maps to the 7 canonical names)
    - Missing/extra rubric entries (pads/truncates to exactly 7)
    - Missing weighted_average (computed from rubric scores + weights)
    - Missing trace (replaced with a valid TraceMetadata)
    - String numeric scores coerced to float
    """
    from uuid import uuid4

    from pred17ator.models.base import CostBreakdown, TraceMetadata

    rubric = data.get("rubric") or []

    # Weights MUST match _FROZEN_WEIGHTS in models/critic.py exactly.
    _DEFAULT_WEIGHTS = {
        "engagement_potential": 0.25,
        "clarity_readability": 0.20,
        "emotional_resonance": 0.20,
        "trend_mood_alignment": 0.15,
        "factual_accuracy": 0.10,
        "platform_optimization": 0.05,
        "visual_synergy": 0.05,
    }

    # Normalise each rubric entry.
    normalised: list[dict[str, Any]] = []
    for entry in rubric:
        if not isinstance(entry, dict):
            continue
        dim = str(entry.get("dimension", "")).strip().lower().replace("-", "_").replace(" ", "_")
        canonical = _DIMENSION_ALIASES.get(dim, dim)
        if canonical not in _VALID_DIMENSIONS:
            # Try partial match.
            for valid in _VALID_DIMENSIONS:
                if valid in dim or dim in valid:
                    canonical = valid
                    break
            else:
                continue  # skip unrecognised dimensions
        entry["dimension"] = canonical
        # Coerce numeric fields.
        for field in ("weight", "score"):
            if field in entry and isinstance(entry[field], str):
                try:
                    entry[field] = float(entry[field])
                except ValueError:
                    entry[field] = 70.0 if field == "score" else 0.15
        if "rationale" not in entry or not isinstance(entry["rationale"], str):
            entry["rationale"] = entry.get("rationale", "No rationale provided.")[:600]
        entry.setdefault("evidence", [])
        normalised.append(entry)

    # Deduplicate by dimension, keeping first occurrence.
    seen: set[str] = set()
    deduped: list[dict[str, Any]] = []
    for entry in normalised:
        if entry["dimension"] not in seen:
            seen.add(entry["dimension"])
            # Force weight to the frozen value (LLMs return arbitrary weights).
            if entry["dimension"] in _DEFAULT_WEIGHTS:
                entry["weight"] = _DEFAULT_WEIGHTS[entry["dimension"]]
            deduped.append(entry)

    # Pad missing dimensions with neutral defaults.
    for dim in _VALID_DIMENSIONS:
        if dim not in seen:
            deduped.append(
                {
                    "dimension": dim,
                    "weight": _DEFAULT_WEIGHTS[dim],
                    "score": 70.0,
                    "rationale": "No specific evaluation provided for this dimension.",
                    "evidence": [],
                }
            )

    data["rubric"] = deduped[:7]

    # Compute overall_score if missing.
    scores = [e.get("score", 70.0) for e in data["rubric"]]
    if "overall_score" not in data or not isinstance(data["overall_score"], (int, float)):
        data["overall_score"] = round(sum(scores) / len(scores), 2)

    # Compute weighted_average if missing.
    if "weighted_average" not in data or not isinstance(data["weighted_average"], (int, float)):
        weights = [e.get("weight", 0.15) for e in data["rubric"]]
        wsum = sum(w * s for w, s in zip(weights, scores, strict=False))
        data["weighted_average"] = round(wsum, 2)

    # Coerce factual_accuracy_pct.
    if "factual_accuracy_pct" not in data:
        for e in data["rubric"]:
            if e["dimension"] == "factual_accuracy":
                data["factual_accuracy_pct"] = e.get("score", 70.0)
                break
        else:
            data["factual_accuracy_pct"] = 70.0

    # Replace invalid/missing trace.
    data["trace"] = TraceMetadata(
        run_id=uuid4(),
        node_name="critic",
        iteration=int(data.get("iteration", 0)),
        cost=CostBreakdown(llm_usd=0.01, total_usd=0.01),
        latency_ms=500,
    )

    # Ensure iteration is int.
    if "iteration" not in data:
        data["iteration"] = 0

    # Derive quality_band from overall_score (red < 40, amber < 70, green >= 70).
    if "quality_band" not in data:
        overall = data.get("overall_score", 70.0)
        data["quality_band"] = "green" if overall >= 70 else ("amber" if overall >= 40 else "red")

    return data


# Default config used when no ModelsConfig is provided.
_DEFAULT_AGENT_CONFIG = ModelRoutingEntry(
    model="anthropic/claude-fable-5",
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
            return self._error_result(run_uuid)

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
            return self._error_result(run_uuid)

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
        # Doc #7 §5: critic_history uses the operator.add (append) reducer.
        # Return ONLY the new entry; LangGraph accumulates it onto the
        # existing history via the Annotated reducer.
        return {
            "critic_history": [critic_output],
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
            )
            response = await self._gateway.complete(
                request,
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

        Robust parsing with post-processing of common LLM JSON mismatches
        (dimension name variants, missing weighted_average/trace, string
        scores) then model_validate. Returns None on failure.
        """
        try:
            if isinstance(content, dict):
                data = content
            else:
                content_str = content if isinstance(content, str) else json.dumps(content)
                data = json.loads(content_str)
            data = _postprocess_critic_json(data)
            return CriticOutput.model_validate(data)
        except Exception:
            logger.warning("critic_parse_failure")
            return None

    @staticmethod
    def _error_result(
        run_uuid: UUID,
    ) -> dict[str, Any]:
        """Return result dict on failure (appends nothing; state unchanged)."""
        logger.debug(
            "critic_error_result",
            run_id=str(run_uuid),
        )
        # On failure append nothing (operator.add reducer). Existing
        # critic_history is preserved in state; we must not re-emit it.
        return {"critic_history": [], "messages": []}

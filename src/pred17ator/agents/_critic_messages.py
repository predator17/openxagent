"""Critic message builders and post-processors -- P-14/P-15 helpers.

Builds LLM message lists for Critic rubric eval (P-14) and delta
explanation (P-15). Contains post-processor functions for quality
band, rubric failures, and factual accuracy flags.

Extracted from critic.py to keep file sizes within Doc #6 limits.

References:
    - Doc #8 P-14, P-15
    - PRD Quality Critic Rubric
"""

from __future__ import annotations

import json
from typing import TYPE_CHECKING, Any

import structlog

if TYPE_CHECKING:
    from pred17ator.llm.prompts import PromptLoader
    from pred17ator.models.critic import CriticOutput
    from pred17ator.models.research import ResearchBrief
    from pred17ator.models.writer import WriterOutput

logger = structlog.get_logger(__name__)

_P14_PROMPT_ID = "P-14.critic.rubric_eval"
_P15_PROMPT_ID = "P-15.critic.delta_explain"

# Dimension targets for rubric_failures computation.
_DIM_TARGETS: dict[str, float] = {
    "engagement_potential": 85.0,
    "clarity_readability": 75.0,
    "emotional_resonance": 70.0,
    "trend_mood_alignment": 78.0,
    "factual_accuracy": 100.0,
    "platform_optimization": 100.0,
    "visual_synergy": 85.0,
}

# Quality band thresholds (Doc #7 S10).
_GREEN_THRESHOLD = 88.0
_AMBER_THRESHOLD = 70.0
_FACTUAL_FULL_MARKS = 100.0


# ------------------------------------------------------------------
# Message builders
# ------------------------------------------------------------------


def build_p14_messages(
    prompt_loader: PromptLoader,
    draft: WriterOutput,
    previous_critic: CriticOutput | None,
    research_brief: ResearchBrief | None,
    visual_assets: object,
    writer_model: str,
) -> list[dict[str, str]]:
    """Build P-14 LLM message list for rubric evaluation.

    Args:
        prompt_loader: PromptLoader for rendering P-14 prompt.
        draft: Current WriterOutput draft to evaluate.
        previous_critic: Optional previous CriticOutput for delta.
        research_brief: Optional ResearchBrief with source facts.
        visual_assets: Optional visual assets (Phase 2).
        writer_model: Writer model identifier for anti-self-eval.

    Returns:
        List of message dicts with role/content keys.

    Raises:
        Exception: Re-raises if prompt rendering fails.
    """
    render_kwargs: dict[str, Any] = {
        "current_draft": draft.model_dump_json(),
        "writer_model": writer_model,
    }
    if previous_critic is not None:
        render_kwargs["previous_critic"] = previous_critic.model_dump_json()
    if research_brief is not None:
        render_kwargs["research_brief"] = research_brief.model_dump_json()
    else:
        render_kwargs["research_brief"] = "{}"
    if visual_assets is not None:
        render_kwargs["visual_assets"] = json.dumps(
            visual_assets if isinstance(visual_assets, dict) else str(visual_assets),
        )

    try:
        rendered = prompt_loader.render(
            _P14_PROMPT_ID,
            **render_kwargs,
        )
    except Exception:
        logger.warning(
            "prompt_render_failed",
            prompt_id=_P14_PROMPT_ID,
        )
        raise
    return [{"role": m.role, "content": m.content} for m in rendered.messages]


def build_p15_messages(
    prompt_loader: PromptLoader,
    draft: WriterOutput,
    previous_critic: CriticOutput,
) -> list[dict[str, str]]:
    """Build P-15 LLM message list for delta explanation.

    Args:
        prompt_loader: PromptLoader for rendering P-15 prompt.
        draft: Current WriterOutput draft.
        previous_critic: Previous CriticOutput to compare against.

    Returns:
        List of message dicts with role/content keys.

    Raises:
        Exception: Re-raises if prompt rendering fails.
    """
    try:
        rendered = prompt_loader.render(
            _P15_PROMPT_ID,
            current_draft=draft.model_dump_json(),
            previous_critic=previous_critic.model_dump_json(),
        )
    except Exception:
        logger.warning(
            "prompt_render_failed",
            prompt_id=_P15_PROMPT_ID,
        )
        raise
    return [{"role": m.role, "content": m.content} for m in rendered.messages]


# ------------------------------------------------------------------
# Post-processors
# ------------------------------------------------------------------


def compute_delta(
    critic_output: CriticOutput,
    previous_critic: CriticOutput | None,
) -> CriticOutput:
    """Compute delta_vs_previous from previous critic_history entry.

    Args:
        critic_output: Current CriticOutput from P-14.
        previous_critic: Previous CriticOutput from history, or None.

    Returns:
        CriticOutput with delta_vs_previous set.
    """
    if previous_critic is None:
        delta: float | None = None
    else:
        delta = round(
            critic_output.overall_score - previous_critic.overall_score,
            2,
        )
    return critic_output.model_copy(
        update={"delta_vs_previous": delta},
    )


def compute_quality_band(
    critic_output: CriticOutput,
) -> CriticOutput:
    """Compute quality_band from overall_score thresholds.

    Thresholds per Doc #7 S10: green >= 88, amber >= 70, red < 70.

    Args:
        critic_output: Current CriticOutput.

    Returns:
        CriticOutput with quality_band updated.
    """
    score = critic_output.overall_score
    if score >= _GREEN_THRESHOLD:
        band: str = "green"
    elif score >= _AMBER_THRESHOLD:
        band = "amber"
    else:
        band = "red"
    return critic_output.model_copy(
        update={"quality_band": band},
    )


def build_rubric_failures(
    critic_output: CriticOutput,
) -> CriticOutput:
    """Flag dimensions below targets in rubric_failures.

    Args:
        critic_output: Current CriticOutput.

    Returns:
        CriticOutput with rubric_failures updated.
    """
    failures: list[str] = []
    for entry in critic_output.rubric:
        target = _DIM_TARGETS.get(entry.dimension)
        if target is not None and entry.score < target:
            failures.append(entry.dimension)
    return critic_output.model_copy(
        update={"rubric_failures": failures},
    )


def set_factual_flags(
    critic_output: CriticOutput,
) -> CriticOutput:
    """Set re_invoke_researcher and factual_accuracy_pct from rubric.

    Extracts the factual_accuracy dimension score and sets:
    - factual_accuracy_pct to the rubric dimension score
    - re_invoke_researcher = True when factual < 100%

    Args:
        critic_output: Current CriticOutput.

    Returns:
        CriticOutput with factual fields updated.
    """
    factual_score: float | None = None
    for entry in critic_output.rubric:
        if entry.dimension == "factual_accuracy":
            factual_score = entry.score
            break

    if factual_score is None:
        factual_score = critic_output.factual_accuracy_pct

    re_invoke = factual_score < _FACTUAL_FULL_MARKS
    return critic_output.model_copy(
        update={
            "factual_accuracy_pct": factual_score,
            "re_invoke_researcher": re_invoke,
        },
    )

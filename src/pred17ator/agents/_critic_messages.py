"""Critic message builders and post-processors -- P-14/P-15 helpers (X-only).

Unifies quality band threshold to ``green >= 85``, ``amber >= 70``, ``red < 70``,
serialises ``VisualOutput`` via ``model_dump_json()``, and passes
``current_critic`` to P-15 delta explanation.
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

_DIM_TARGETS: dict[str, float] = {
    "engagement_potential": 85.0,
    "clarity_readability": 75.0,
    "emotional_resonance": 70.0,
    "trend_mood_alignment": 78.0,
    "factual_accuracy": 100.0,
    "platform_optimization": 100.0,
    "visual_synergy": 85.0,
}

# Unified quality band thresholds across Critic, Supervisor, Interrupts, and UI.
_GREEN_THRESHOLD = 85.0
_AMBER_THRESHOLD = 70.0
_FACTUAL_FULL_MARKS = 100.0


def build_p14_messages(  # noqa: PLR0917
    prompt_loader: PromptLoader,
    draft: WriterOutput,
    previous_critic: CriticOutput | None,
    research_brief: ResearchBrief | None,
    visual_assets: object,
    writer_model: str,
) -> list[dict[str, str]]:
    """Build P-14 LLM message list for X rubric evaluation."""
    render_kwargs: dict[str, Any] = {
        "current_draft": draft.model_dump_json(),
        "writer_model": writer_model,
        "research_brief": research_brief.model_dump_json() if research_brief is not None else "{}",
    }
    if previous_critic is not None:
        render_kwargs["previous_critic"] = previous_critic.model_dump_json()
    if visual_assets is not None:
        if hasattr(visual_assets, "model_dump_json"):
            render_kwargs["visual_assets"] = visual_assets.model_dump_json()
        elif isinstance(visual_assets, dict):
            render_kwargs["visual_assets"] = json.dumps(visual_assets)
        else:
            render_kwargs["visual_assets"] = str(visual_assets)

    try:
        rendered = prompt_loader.render(_P14_PROMPT_ID, **render_kwargs)
    except Exception:
        logger.warning("prompt_render_failed", prompt_id=_P14_PROMPT_ID)
        raise
    return [{"role": m.role, "content": m.content} for m in rendered.messages]


def build_p15_messages(
    prompt_loader: PromptLoader,
    draft: WriterOutput,
    previous_critic: CriticOutput,
    current_critic: CriticOutput | None = None,
) -> list[dict[str, str]]:
    """Build P-15 LLM message list for delta explanation."""
    render_kwargs: dict[str, Any] = {
        "current_draft": draft.model_dump_json(),
        "previous_critic": previous_critic.model_dump_json(),
    }
    if current_critic is not None:
        render_kwargs["current_critic"] = current_critic.model_dump_json()
    try:
        rendered = prompt_loader.render(_P15_PROMPT_ID, **render_kwargs)
    except Exception:
        logger.warning("prompt_render_failed", prompt_id=_P15_PROMPT_ID)
        raise
    return [{"role": m.role, "content": m.content} for m in rendered.messages]


def compute_delta(
    critic_output: CriticOutput,
    previous_critic: CriticOutput | None,
) -> CriticOutput:
    """Compute delta_vs_previous from previous critic_history entry."""
    if previous_critic is None:
        delta: float | None = None
    else:
        delta = round(critic_output.overall_score - previous_critic.overall_score, 2)
    return critic_output.model_copy(update={"delta_vs_previous": delta})


def compute_quality_band(critic_output: CriticOutput) -> CriticOutput:
    """Compute quality_band using unified thresholds: green >= 85, amber >= 70, red < 70."""
    score = critic_output.overall_score
    if score >= _GREEN_THRESHOLD:
        band: str = "green"
    elif score >= _AMBER_THRESHOLD:
        band = "amber"
    else:
        band = "red"
    return critic_output.model_copy(update={"quality_band": band})


def build_rubric_failures(critic_output: CriticOutput) -> CriticOutput:
    """Flag dimensions below targets in rubric_failures."""
    failures: list[str] = []
    for entry in critic_output.rubric:
        target = _DIM_TARGETS.get(entry.dimension)
        if target is not None and entry.score < target:
            failures.append(entry.dimension)
    return critic_output.model_copy(update={"rubric_failures": failures})


def set_factual_flags(critic_output: CriticOutput) -> CriticOutput:
    """Set re_invoke_researcher and factual_accuracy_pct from rubric."""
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

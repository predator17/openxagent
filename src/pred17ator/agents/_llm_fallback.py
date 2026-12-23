"""LLM fallback logic for the Supervisor — P-03 ambiguity resolution.

Loads and renders ``prompts/v1.0/supervisor/route.yaml`` (P-03) via
PromptLoader, falling back to a minimal inline prompt when the loader is
unavailable. Unified on ``google/gemini-4-neon``.
"""

from __future__ import annotations

import json
from typing import Any

import structlog

from pred17ator._paths import resolve_config_dir, resolve_prompts_dir
from pred17ator.agents.base import DEFAULT_REASONING_MODEL
from pred17ator.graph.state import DEFAULT_ITERATION_COUNT, GraphState

logger = structlog.get_logger(__name__)

_LLM_FALLBACK_MODEL = DEFAULT_REASONING_MODEL


def build_llm_request(
    state: GraphState,
    llm_fallback_model: str = _LLM_FALLBACK_MODEL,
    *,
    temperature: float = 0.0,
    max_tokens: int = 2048,
) -> Any:
    """Build an LLMRequest for the P-03 Supervisor fallback call."""
    from pred17ator.llm._gateway_types import LLMRequest

    prev_rd = state.get("routing_decision")
    current_node = prev_rd.next_node if prev_rd else "start"
    ic = state.get("iteration_count", dict(DEFAULT_ITERATION_COUNT))
    messages = _render_fallback_prompt(current_node, ic, state)

    return LLMRequest(
        messages=messages,
        model_id=llm_fallback_model,
        temperature=temperature,
        max_tokens=max_tokens,
        tags=["supervisor", "route_fallback"],
    )


def _summarise_last_output(state: GraphState) -> str:
    """Extract a concise non-empty summary of the latest artefact in state."""
    summary = "initial_state"
    topic = state.get("topic_proposal")
    critics = state.get("critic_history") or []
    sr = state.get("safety_report")
    if state.get("published"):
        summary = "published=True"
    elif sr is not None:
        summary = f"safety={getattr(sr, 'recommended_action', 'unknown')}"
    elif critics:
        summary = f"critic_score={critics[-1].overall_score}"
    elif state.get("current_draft") is not None:
        summary = "draft_present=True"
    elif state.get("research_brief") is not None:
        summary = "research_complete=True"
    elif topic is not None:
        summary = f"topic={topic.title[:80]}"
    return summary


def _render_fallback_prompt(
    current_node: str,
    iteration_count: dict[str, int],
    state: GraphState,
) -> list[dict[str, str]]:
    """Render P-03 prompt via PromptLoader, or fallback inline."""
    summary = _summarise_last_output(state)
    try:
        from pred17ator.llm.prompts import PromptLoader

        loader = PromptLoader(
            root=resolve_prompts_dir("v1.0"),
            lockfile=resolve_config_dir() / "prompts.lock.yaml",
        )
        rendered = loader.render(
            "P-03.supervisor.route",
            current_node=current_node,
            iteration_count=json.dumps(iteration_count),
            last_output_summary=summary,
        )
        return [{"role": msg.role, "content": msg.content} for msg in rendered.messages]
    except Exception:
        logger.debug(
            "prompt_load_fallback",
            reason="PromptLoader unavailable, using inline prompt",
        )
        return [
            {
                "role": "system",
                "content": (
                    "You are the Supervisor agent. Determine the next routing decision. "
                    "Return JSON with next_node, reason, max_iterations_remaining."
                ),
            },
            {
                "role": "user",
                "content": json.dumps(
                    {
                        "current_node": current_node,
                        "iteration_count": iteration_count,
                        "last_output_summary": summary,
                        "has_draft": state.get("current_draft") is not None,
                        "research_complete": state.get("research_brief") is not None,
                    }
                ),
            },
        ]

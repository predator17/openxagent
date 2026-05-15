"""LLM fallback logic for the Supervisor — P-04 ambiguity resolution.

Extracted from supervisor.py to keep file size under the 500-line
mandatory refactor threshold per Doc #6.

Loads and renders the P-04 prompt from ``prompts/v1.0/supervisor/route.yaml``
via PromptLoader, falling back to a minimal inline prompt when the loader
is unavailable (e.g. in tests).

References:
    - Doc #8 §13.2 (P-04 Supervisor fallback)
    - ADR-0010 (Claude Opus for high-stakes Supervisor LLM fallback)
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import structlog

from pred17ator.graph.state import DEFAULT_ITERATION_COUNT, GraphState

logger = structlog.get_logger(__name__)

_LLM_FALLBACK_MODEL = "anthropic/claude-opus-4-7"


def build_llm_request(
    state: GraphState,
    llm_fallback_model: str = _LLM_FALLBACK_MODEL,
) -> Any:
    """Build an LLMRequest for the P-04 fallback call.

    Attempts to load and render the prompt from
    ``prompts/v1.0/supervisor/route.yaml`` via PromptLoader.
    Falls back to a minimal inline prompt if the loader is
    unavailable (e.g. in tests without a prompt config).
    """
    from pred17ator.llm._gateway_types import LLMRequest

    prev_rd = state.get("routing_decision")
    current_node = prev_rd.next_node if prev_rd else "start"
    ic = state.get(
        "iteration_count",
        dict(DEFAULT_ITERATION_COUNT),
    )

    messages = _render_fallback_prompt(current_node, ic, state)

    return LLMRequest(
        messages=messages,
        model_id=llm_fallback_model,
        temperature=0.0,
        max_tokens=2048,
    )


def _render_fallback_prompt(
    current_node: str,
    iteration_count: dict[str, int],
    state: GraphState,
) -> list[dict[str, str]]:
    """Render P-04 prompt via PromptLoader, or fallback inline."""
    try:
        from pred17ator.llm.prompts import PromptLoader

        repo = Path(__file__).resolve().parents[3]
        loader = PromptLoader(
            root=repo / "prompts" / "v1.0",
            lockfile=repo / "config" / "prompts.lock.yaml",
        )
        rendered = loader.render(
            "P-03.supervisor.route",
            current_node=current_node,
            iteration_count=json.dumps(iteration_count),
            last_output_summary="",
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
                    "You are the Supervisor agent. "
                    "Determine the next routing "
                    "decision. Return JSON with "
                    "next_node, reason, "
                    "max_iterations_remaining."
                ),
            },
            {
                "role": "user",
                "content": json.dumps(
                    {
                        "current_node": current_node,
                        "iteration_count": iteration_count,
                        "has_draft": (state.get("current_draft") is not None),
                        "research_complete": (state.get("research_brief") is not None),
                    }
                ),
            },
        ]

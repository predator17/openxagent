"""E2E smoke test — US-01 Topic Selection (AT-089 / E2E-US01-001).

Drives ``build_graph()`` end-to-end with frozen LLM, exercising Scout → Topic
Selector and asserting 3 ranked X topic proposals with trend citations and an
engagement proxy within the latency smoke budget.
"""

from __future__ import annotations

import time
from typing import TYPE_CHECKING, Any

import pytest

if TYPE_CHECKING:
    from collections.abc import Callable

    from pred17ator.graph.state import GraphState
    from pred17ator.models.scout import TopicProposal

pytestmark = pytest.mark.e2e

_TOPIC_SUBPATH_BUDGET_S = 60
_FULL_PIPELINE_BUDGET_S = 12 * 60


class TestUs01TopicSelection:
    """US-01 — Topic Selection end-to-end (X-only)."""

    @pytest.mark.asyncio
    async def test_three_ranked_proposals_with_citations(
        self,
        phase1_graph: Any,
        phase1_state: Callable[..., GraphState],
    ) -> None:
        state = phase1_state(user_demand="next X thread topic on AI agents")
        cfg = {"configurable": {"thread_id": "e2e-us01-001"}}

        start = time.monotonic()
        result = await phase1_graph.ainvoke(state, cfg)
        elapsed = time.monotonic() - start

        full_msg = f"full pipeline took {elapsed:.1f}s; smoke budget {_FULL_PIPELINE_BUDGET_S}s"
        assert elapsed < _FULL_PIPELINE_BUDGET_S, full_msg
        sub_msg = (
            f"scout->topic sub-path took {elapsed:.1f}s; smoke budget {_TOPIC_SUBPATH_BUDGET_S}s"
        )
        assert elapsed < _TOPIC_SUBPATH_BUDGET_S, sub_msg

        proposal: TopicProposal | None = result.get("topic_proposal")
        assert proposal is not None, "TopicProposal must be set after topic selection"
        assert proposal.target_platform == "x"
        assert float(proposal.projected_engagement) >= 0.0
        assert 0.0 <= float(proposal.virality_score) <= 1.0
        assert len(proposal.citations) >= 1
        alternatives = result.get("topic_alternatives") or []
        assert len(alternatives) == 3

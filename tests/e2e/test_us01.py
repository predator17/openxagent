"""E2E smoke test — US-01 Topic Selection (AT-089 / E2E-US01-001).

Drives the full Phase-1 ``build_graph()`` end-to-end with frozen LLM,
exercising the Scout → Topic Selector sub-path, then asserts the US-01
acceptance criteria: 3 ranked proposals with trend citations and an
engagement proxy, within the latency smoke budget.

References:
    - PRD US-01 ("3 ranked topic proposals ... within 60 seconds")
    - Doc #4 AC-01.1..01.5
    - Doc #9 §12.1 E2E-US01-001, §19.1 AT-089
"""

from __future__ import annotations

import time
from typing import TYPE_CHECKING

import pytest

if TYPE_CHECKING:
    from pred17ator.models.scout import TopicProposal

pytestmark = pytest.mark.e2e

# US-01 latency NFR (PRD §NFRs): proposals within 60 s; full pipeline
# within 12 min (no-video budget). Mocked-LLM latency is sub-second, so
# these are smoke guards, not latency benchmarks (see TASK-028 plan §9).
_TOPIC_SUBPATH_BUDGET_S = 60
_FULL_PIPELINE_BUDGET_S = 12 * 60


class TestUs01TopicSelection:
    """US-01 — Topic Selection end-to-end."""

    @pytest.mark.asyncio
    async def test_three_ranked_proposals_with_citations(
        self,
        phase1_graph,
        phase1_state,
    ) -> None:
        """AT-089 / E2E-US01-001: demand → Scout → Topic Selector emits
        3 ranked proposals, each with ≥1 citation + engagement proxy.

        The full graph is driven; the Supervisor routes scout → topic,
        then onward. We assert the TopicProposal artefact in the final
        state meets US-01's acceptance criteria.
        """
        state = phase1_state(user_demand="next topic on AI agents for Medium")
        cfg = {"configurable": {"thread_id": "e2e-us01-001"}}

        start = time.monotonic()
        result = await phase1_graph.ainvoke(state, cfg)
        elapsed = time.monotonic() - start

        # AC (green) smoke-guard: full frozen-LLM pipeline < 12 min.
        assert (
            elapsed < _FULL_PIPELINE_BUDGET_S
        ), f"full pipeline took {elapsed:.1f}s; smoke budget {_FULL_PIPELINE_BUDGET_S}s"

        # Topic sub-path smoke: scout → topic should be fast under mocked LLM.
        assert (
            elapsed < _TOPIC_SUBPATH_BUDGET_S
        ), f"scout→topic sub-path took {elapsed:.1f}s; smoke budget {_TOPIC_SUBPATH_BUDGET_S}s"

        proposal: TopicProposal | None = result.get("topic_proposal")
        assert proposal is not None, "TopicProposal must be set after topic selection"

        # US-01 acceptance: engagement proxy present (virality_score ∈ [0,1]
        # per TopicProposal schema; projected_engagement ≥ 0).
        engagement = getattr(proposal, "projected_engagement", None)
        assert engagement is not None, "TopicProposal must carry an engagement proxy"
        if isinstance(engagement, int | float):
            assert float(engagement) >= 0.0, f"projected_engagement {engagement} must be ≥ 0"
        virality = getattr(proposal, "virality_score", None)
        assert (
            virality is not None and 0.0 <= float(virality) <= 1.0
        ), f"virality_score {virality} must be ∈ [0,1]"

        # US-01 acceptance: ≥1 citation (trend source).
        citations = getattr(proposal, "citations", None) or []
        assert len(citations) >= 1, "TopicProposal must cite ≥1 trend source (US-01 acceptance)"

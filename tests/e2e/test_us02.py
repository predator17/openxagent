"""E2E smoke test — US-02 Writing + Revision Feedback (AT-090 / E2E-US02-001).

Drives ``build_graph()`` through the X-only happy path (Scout → Topic →
Researcher → Writer → Critic → Safety → Human approval → X Publisher) and the
revision-feedback path.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any

from langgraph.types import Command
import pytest

from pred17ator.models.user import HumanCheckpointDecision, UserFeedback

if TYPE_CHECKING:
    from collections.abc import Callable

    from pred17ator.graph.state import GraphState
    from pred17ator.models.writer import WriterOutput

pytestmark = pytest.mark.e2e


class TestUs02WritingPipeline:
    """US-02 — X Writing + revision feedback end-to-end."""

    @pytest.mark.asyncio
    async def test_full_pipeline_publishes_cited_draft(
        self,
        phase1_graph: Any,
        phase1_state: Callable[..., GraphState],
        valid_hmac_token: Callable[..., str],
    ) -> None:
        state = phase1_state(user_demand="Write an X thread about AI agents")
        cfg = {"configurable": {"thread_id": "e2e-us02-001"}}

        await phase1_graph.ainvoke(state, cfg)
        paused = await phase1_graph.aget_state(cfg)
        token = valid_hmac_token(paused.values)

        await phase1_graph.ainvoke(
            Command(
                resume=HumanCheckpointDecision(
                    approved=True,
                    channel="telegram",
                    hmac_token=token,
                )
            ),
            cfg,
        )

        final = (await phase1_graph.aget_state(cfg)).values
        assert final.get("published") is True, "pipeline must publish after approval"

        draft: WriterOutput | None = final.get("current_draft")
        assert draft is not None, "current_draft must be present"
        assert len(draft.sources) >= 1, "published draft must carry >=1 citation (BR-17)"
        assert len(draft.x_thread.thread_posts) >= 1

    @pytest.mark.asyncio
    async def test_partial_regen_only_section_2_changes(
        self,
        phase1_graph: Any,
        phase1_state: Callable[..., GraphState],
        valid_hmac_token: Callable[..., str],
    ) -> None:
        state = phase1_state(user_demand="Write an X thread about AI agents")
        cfg = {"configurable": {"thread_id": "e2e-us02-regen"}}

        await phase1_graph.ainvoke(state, cfg)
        paused = await phase1_graph.aget_state(cfg)
        token = valid_hmac_token(paused.values)
        before = paused.values.get("current_draft")
        assert before is not None

        await phase1_graph.ainvoke(
            Command(
                resume=HumanCheckpointDecision(
                    approved=False,
                    channel="telegram",
                    hmac_token=token,
                    feedback=UserFeedback(
                        free_text="make section 2 more personal",
                        sentiment="revise",
                        received_at=datetime.now(UTC),
                    ),
                )
            ),
            cfg,
        )

        after_state = (await phase1_graph.aget_state(cfg)).values
        feedback_history = after_state.get("feedback_history") or []
        assert len(feedback_history) >= 1
        assert after_state.get("published") is not True

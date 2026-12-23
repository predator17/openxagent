"""Consolidated X-only LangGraph E2E pipeline tests.

Replaces the overlapping ``test_us01.py``, ``test_us02.py``, and ``test_us04.py``
modules with focused, non-duplicated end-to-end checks over ``build_graph()``:
- Topic selection produces 3 ranked X proposals with trend citations.
- Full happy path pauses at ``human_checkpoint``, dispatches notification, and
  publishes a cited X thread only after a valid HMAC-signed approval resume.
- Partial regeneration via revision feedback mutates only the targeted section
  (Section 2 / ``## Deep Dive``) while preserving Sections 1 & 3 identically.
- Tampered or missing HMAC tokens block approval and publishing.
"""

from __future__ import annotations

from datetime import UTC, datetime
import re
from typing import TYPE_CHECKING, Any
from unittest.mock import MagicMock

from langgraph.types import Command
import pytest

from pred17ator.models.user import HumanCheckpointDecision, UserFeedback
from pred17ator.models.writer import WriterOutput, XThreadAdaptation

if TYPE_CHECKING:
    from collections.abc import Callable

    from pred17ator.graph.state import GraphState
    from pred17ator.models.scout import TopicProposal

pytestmark = pytest.mark.e2e


def _extract_sections(markdown: str) -> dict[str, str]:
    """Split a markdown draft into ``{heading: body}`` keyed by ``## `` sections."""
    sections: dict[str, str] = {}
    matches = list(re.finditer(r"^##\s+(.+)$", markdown, flags=re.MULTILINE))
    for idx, match in enumerate(matches):
        heading = match.group(1).strip()
        start = match.end()
        end = matches[idx + 1].start() if idx + 1 < len(matches) else len(markdown)
        sections[heading] = markdown[start:end].strip()
    return sections


def _make_spy_prompt_loader() -> MagicMock:
    """Return a PromptLoader mock that records rendered prompt IDs."""
    loader = MagicMock()
    rendered = MagicMock()
    rendered.messages = [
        MagicMock(role="system", content="System prompt."),
        MagicMock(role="user", content="User prompt."),
    ]
    loader.render = MagicMock(return_value=rendered)
    return loader


class TestPipelineE2E:
    """End-to-end X-only pipeline tests over real ``build_graph()``."""

    @pytest.mark.asyncio
    async def test_topic_selection_produces_three_ranked_proposals_with_citations(
        self,
        phase1_graph: Any,
        phase1_state: Callable[..., GraphState],
    ) -> None:
        """Scout -> TopicSelector yields 3 ranked X topic proposals with citations."""
        state = phase1_state(user_demand="next X thread topic on AI agents")
        cfg = {"configurable": {"thread_id": "e2e-topic-selection-001"}}

        result = await phase1_graph.ainvoke(state, cfg)

        proposal: TopicProposal | None = result.get("topic_proposal")
        assert proposal is not None, "TopicProposal must be set after topic selection"
        assert proposal.target_platform == "x"
        assert float(proposal.projected_engagement) >= 0.0
        assert 0.0 <= float(proposal.virality_score) <= 1.0
        assert len(proposal.citations) >= 1
        alternatives = result.get("topic_alternatives") or []
        assert len(alternatives) == 3

    @pytest.mark.asyncio
    async def test_full_pipeline_interrupts_notifies_and_publishes_on_valid_hmac(
        self,
        phase1_graph: Any,
        phase1_state: Callable[..., GraphState],
        counting_channel_registry: Any,
        valid_hmac_token: Callable[..., str],
    ) -> None:
        """Full pipeline pauses at human checkpoint, notifies, and publishes on valid HMAC."""
        state = phase1_state(user_demand="Write an X thread about AI agents")
        cfg = {"configurable": {"thread_id": "e2e-full-publish-001"}}

        await phase1_graph.ainvoke(state, cfg)
        paused = await phase1_graph.aget_state(cfg)
        assert paused.next == ("human",), f"thread must pause at 'human', got {paused.next}"
        assert counting_channel_registry.dispatch_count >= 1
        assert paused.values.get("published") is not True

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
        assert final.get("human_approved") is True
        assert final.get("published") is True, "pipeline must publish after valid HMAC approval"

        draft: WriterOutput | None = final.get("current_draft")
        assert draft is not None, "current_draft must be present"
        assert len(draft.sources) >= 1, "published draft must carry >=1 citation (BR-17)"
        assert len(draft.x_thread.thread_posts) >= 1

    @pytest.mark.asyncio
    async def test_partial_regen_only_section_2_changes(
        self,
        e2e_graph_factory: Callable[..., Any],
        mock_gateway_factory: Callable[[Any], Any],
        phase1_state: Callable[..., GraphState],
        valid_hmac_token: Callable[..., str],
    ) -> None:
        """Revision feedback targeting Section 2 mutates only Section 2, preserving 1 & 3."""
        revised_draft = WriterOutput(
            draft_markdown=(
                "# AI Agents\n\n"
                "## Intro\n\n"
                "Body.\n\n"
                "## Deep Dive\n\n"
                "When I first wired autonomous agents into my own X workflow, "
                "editing took half the time.\n\n"
                "## Conclusion\n\n"
                "End."
            ),
            x_thread=XThreadAdaptation(
                thread_posts=[
                    "1/ AI agents are transforming how creators draft threads on X.",
                    "2/ In my own X workflow, grounded agent revisions cut drafting time in half.",
                ],
                hashtags=["#AI", "#X"],
                mode="thread",
            ),
            confidence_score=0.92,
            sources=["https://x.com/i/web/status/10000"],
        )
        spy_loader = _make_spy_prompt_loader()
        graph = e2e_graph_factory(
            editor_gateway=mock_gateway_factory(revised_draft.model_dump()),
            prompt_loader=spy_loader,
        )

        state = phase1_state(user_demand="Write an X thread about AI agents")
        cfg = {"configurable": {"thread_id": "e2e-partial-regen-sec2"}}

        await graph.ainvoke(state, cfg)
        paused = await graph.aget_state(cfg)
        token = valid_hmac_token(paused.values)
        before: WriterOutput | None = paused.values.get("current_draft")
        assert before is not None
        before_sections = _extract_sections(before.draft_markdown)
        assert list(before_sections.keys()) == ["Intro", "Deep Dive", "Conclusion"]

        await graph.ainvoke(
            Command(
                resume=HumanCheckpointDecision(
                    approved=False,
                    channel="telegram",
                    hmac_token=token,
                    feedback=UserFeedback(
                        free_text="make section 2 more personal",
                        section_targets=["Deep Dive"],
                        sentiment="revise",
                        received_at=datetime.now(UTC),
                    ),
                )
            ),
            cfg,
        )

        after_state = (await graph.aget_state(cfg)).values
        feedback_history = after_state.get("feedback_history") or []
        assert len(feedback_history) >= 1
        assert after_state.get("published") is not True

        after: WriterOutput | None = after_state.get("current_draft")
        assert after is not None
        assert after.draft_markdown != before.draft_markdown

        after_sections = _extract_sections(after.draft_markdown)
        assert list(after_sections.keys()) == ["Intro", "Deep Dive", "Conclusion"]
        # Sections 1 and 3 remain byte-for-byte identical while Section 2 mutated.
        assert after_sections["Intro"] == before_sections["Intro"]
        assert after_sections["Conclusion"] == before_sections["Conclusion"]
        assert after_sections["Deep Dive"] != before_sections["Deep Dive"]
        assert "my own X workflow" in after_sections["Deep Dive"]

        rendered_ids = [call.args[0] for call in spy_loader.render.call_args_list]
        assert "P-08b.editor.apply_feedback" in rendered_ids

    @pytest.mark.asyncio
    async def test_tampered_hmac_token_blocks_publish(
        self,
        phase1_graph: Any,
        phase1_state: Callable[..., GraphState],
    ) -> None:
        """Tampered HMAC token on approval resume blocks publishing."""
        state = phase1_state(user_demand="Write an X thread about AI agents")
        cfg = {"configurable": {"thread_id": "e2e-tampered-hmac"}}

        await phase1_graph.ainvoke(state, cfg)
        await phase1_graph.ainvoke(
            Command(
                resume=HumanCheckpointDecision(
                    approved=True,
                    channel="telegram",
                    hmac_token="tampered-not-valid",  # noqa: S106
                )
            ),
            cfg,
        )

        final = (await phase1_graph.aget_state(cfg)).values
        assert final.get("human_approved") is not True
        assert final.get("published") is not True

    @pytest.mark.asyncio
    async def test_missing_hmac_token_blocks_publish(
        self,
        phase1_graph: Any,
        phase1_state: Callable[..., GraphState],
    ) -> None:
        """Missing HMAC token on approval resume blocks publishing."""
        state = phase1_state(user_demand="Write an X thread about AI agents")
        cfg = {"configurable": {"thread_id": "e2e-missing-hmac"}}

        await phase1_graph.ainvoke(state, cfg)
        await phase1_graph.ainvoke(
            Command(
                resume=HumanCheckpointDecision(
                    approved=True,
                    channel="telegram",
                )
            ),
            cfg,
        )

        final = (await phase1_graph.aget_state(cfg)).values
        assert final.get("human_approved") is not True
        assert final.get("published") is not True

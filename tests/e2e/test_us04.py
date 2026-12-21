"""E2E smoke test — US-04 Human Checkpoint + HMAC (AT-092 / E2E-US04-001).

Drives ``build_graph()`` to the Human Checkpoint ``interrupt()``, verifies
notification dispatch, and exercises HMAC-signed resume: valid token publishes;
tampered or missing token blocks.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from langgraph.types import Command
import pytest

from pred17ator.models.user import HumanCheckpointDecision

if TYPE_CHECKING:
    from collections.abc import Callable

    from pred17ator.graph.state import GraphState

pytestmark = pytest.mark.e2e


class TestUs04HumanCheckpoint:
    """US-04 — Human Checkpoint interrupt + HMAC resume end-to-end."""

    @pytest.mark.asyncio
    async def test_interrupt_fires_and_notification_dispatched(
        self,
        phase1_graph: Any,
        phase1_state: Callable[..., GraphState],
        counting_channel_registry: Any,
    ) -> None:
        state = phase1_state(user_demand="Write an X thread about AI agents")
        cfg = {"configurable": {"thread_id": "e2e-us04-interrupt"}}

        await phase1_graph.ainvoke(state, cfg)

        paused = await phase1_graph.aget_state(cfg)
        assert paused.next == ("human",), f"thread must be paused at 'human', next={paused.next}"
        assert counting_channel_registry.dispatch_count >= 1

    @pytest.mark.asyncio
    async def test_valid_hmac_resume_publishes(
        self,
        phase1_graph: Any,
        phase1_state: Callable[..., GraphState],
        valid_hmac_token: Callable[..., str],
    ) -> None:
        state = phase1_state(user_demand="Write an X thread about AI agents")
        cfg = {"configurable": {"thread_id": "e2e-us04-valid"}}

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
        assert final.get("published") is True

    @pytest.mark.asyncio
    async def test_tampered_hmac_token_blocks_publish(
        self,
        phase1_graph: Any,
        phase1_state: Callable[..., GraphState],
    ) -> None:
        state = phase1_state(user_demand="Write an X thread about AI agents")
        cfg = {"configurable": {"thread_id": "e2e-us04-tampered"}}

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
        state = phase1_state(user_demand="Write an X thread about AI agents")
        cfg = {"configurable": {"thread_id": "e2e-us04-missing"}}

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

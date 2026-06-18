"""E2E smoke test — US-04 Human Checkpoint + HMAC (AT-092 / E2E-US04-001).

Drives the full Phase-1 ``build_graph()`` to the Human Checkpoint
``interrupt()``, verifies a notification is dispatched, and exercises the
HMAC-signed resume (TASK-027 E-2): valid token → published; tampered/
missing token → blocked.

References:
    - PRD US-04 ("notification when human review required, SLA < 30 s")
    - Doc #4 AC-08.1 (notification ≤ 30 s), AC-08.5 (HMAC, TASK-027 E-2)
    - Doc #9 §12.1 E2E-US04-001, §19.1 AT-092
"""

from __future__ import annotations

import pytest

pytestmark = pytest.mark.e2e


class TestUs04HumanCheckpoint:
    """US-04 — Human Checkpoint interrupt + HMAC resume end-to-end."""

    @pytest.mark.asyncio
    async def test_interrupt_fires_and_notification_dispatched(
        self,
        phase1_graph,
        phase1_state,
        counting_channel_registry,
    ) -> None:
        """AT-092 / E2E-US04-001: the pipeline pauses at the Human
        Checkpoint interrupt and a notification is dispatched (the
        counting adapter records ≥1 send)."""
        state = phase1_state(user_demand="Write about AI agents for Medium")
        cfg = {"configurable": {"thread_id": "e2e-us04-interrupt"}}

        await phase1_graph.ainvoke(state, cfg)

        # The thread must be paused at the human node.
        paused = await phase1_graph.aget_state(cfg)
        assert paused.next == ("human",), f"thread must be paused at 'human', next={paused.next}"
        # US-04 acceptance: notification dispatched.
        assert (
            counting_channel_registry.dispatch_count >= 1
        ), "Human Checkpoint must dispatch ≥1 notification (US-04 / AC-08.1)"

    @pytest.mark.asyncio
    async def test_valid_hmac_resume_publishes(
        self,
        phase1_graph,
        phase1_state,
        valid_hmac_token,
    ) -> None:
        """AT-092: resume with a valid HMAC-signed approval → published."""
        from langgraph.types import Command

        from pred17ator.models.user import HumanCheckpointDecision

        state = phase1_state(user_demand="Write about AI agents for Medium")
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
        assert (
            final.get("published") is True
        ), "valid HMAC resume must reach the Publisher and publish"

    @pytest.mark.asyncio
    async def test_tampered_hmac_token_blocks_publish(
        self,
        phase1_graph,
        phase1_state,
    ) -> None:
        """AT-092 (TASK-027 E-2): a tampered HMAC token blocks approval;
        ``human_approved`` must NOT be True and no publish occurs."""
        from langgraph.types import Command

        from pred17ator.models.user import HumanCheckpointDecision

        state = phase1_state(user_demand="Write about AI agents for Medium")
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
        assert (
            final.get("human_approved") is not True
        ), "tampered HMAC token must block approval (AC-08.5)"
        assert final.get("published") is not True, "tampered token must not publish"

    @pytest.mark.asyncio
    async def test_missing_hmac_token_blocks_publish(
        self,
        phase1_graph,
        phase1_state,
    ) -> None:
        """AT-092 (TASK-027 E-2): a missing HMAC token (None) blocks
        approval; no publish occurs."""
        from langgraph.types import Command

        from pred17ator.models.user import HumanCheckpointDecision

        state = phase1_state(user_demand="Write about AI agents for Medium")
        cfg = {"configurable": {"thread_id": "e2e-us04-missing"}}

        await phase1_graph.ainvoke(state, cfg)
        await phase1_graph.ainvoke(
            Command(
                resume=HumanCheckpointDecision(
                    approved=True,
                    channel="telegram",
                    # hmac_token intentionally omitted (None)
                )
            ),
            cfg,
        )

        final = (await phase1_graph.aget_state(cfg)).values
        assert (
            final.get("human_approved") is not True
        ), "missing HMAC token must block approval (AC-08.5)"
        assert final.get("published") is not True, "missing token must not publish"

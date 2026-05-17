"""Integration tests for Human Checkpoint timeout — AT-104, CHAOS-human-timeout-001.

Verifies that the 120-minute timeout escalation never leads to auto-publish,
only auto-pause. Tests the full escalation chain 30→60→120.

References:
    - AT-104 (120-min timeout → auto-pause, never publish)
    - CHAOS-human-timeout-001
    - BR-01 (no auto-publish)
    - AC-08.3 (escalation intervals)
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from pred17ator.graph.state import DEFAULT_ITERATION_COUNT, GraphState
from pred17ator.models.base import CostBreakdown, TraceMetadata
from pred17ator.models.critic import CriticOutput, RubricScore
from pred17ator.models.routing import RoutingDecision
from pred17ator.models.safety import SafetyOutput
from pred17ator.models.user import HumanCheckpointDecision, UserFeedback
from pred17ator.models.writer import (
    MediumAdaptation,
    WeChatAdaptation,
    WriterOutput,
    XThreadAdaptation,
)

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

_T0 = datetime(2026, 5, 17, 10, 0, 0, tzinfo=UTC)
_TRACE = TraceMetadata.unset()


def _rubric_score(dimension: str, score: float) -> RubricScore:
    weights: dict[str, float] = {
        "engagement_potential": 0.25,
        "clarity_readability": 0.20,
        "emotional_resonance": 0.20,
        "trend_mood_alignment": 0.15,
        "factual_accuracy": 0.10,
        "platform_optimization": 0.05,
        "visual_synergy": 0.05,
    }
    return RubricScore(
        dimension=dimension,  # type: ignore[arg-type]
        weight=weights[dimension],
        score=score,
        rationale=f"Rationale for {dimension}.",
    )


def _critic_output(score: float = 85.0) -> CriticOutput:
    dims = [
        "engagement_potential",
        "clarity_readability",
        "emotional_resonance",
        "trend_mood_alignment",
        "factual_accuracy",
        "platform_optimization",
        "visual_synergy",
    ]
    rubric = [_rubric_score(d, score) for d in dims]
    return CriticOutput(
        iteration=0,
        overall_score=score,
        weighted_average=sum(r.weight * r.score for r in rubric),
        rubric=rubric,
        rubric_failures=[],
        revise_suggestions=["Improve."],
        factual_accuracy_pct=95.0,
        quality_band="green",
        trace=_TRACE,
    )


def _writer_output() -> WriterOutput:
    return WriterOutput(
        draft_markdown="# Test\n\nContent.\n",
        medium=MediumAdaptation(title="T", subtitle="S", tags=["t"]),
        wechat=WeChatAdaptation(
            title="T",
            summary="S",
            wechat_friendly_hooks=["h"],
            censorship_safe=True,
        ),
        x_thread=XThreadAdaptation(thread_posts=["Post"]),
        confidence_score=0.85,
        sources=["https://example.com"],
        trace=_TRACE,
    )


def _safety_output() -> SafetyOutput:
    return SafetyOutput(
        passed=True,
        risk_score=0.1,
        wechat_policy_safe=True,
        recommended_action="approve",
        trace=_TRACE,
    )


def _base_state() -> GraphState:
    return {
        "messages": [],
        "user_demand": "Write about AI",
        "topic_proposal": None,
        "research_brief": None,
        "current_draft": _writer_output(),
        "visual_assets": None,
        "safety_report": _safety_output(),
        "human_approved": None,
        "critic_history": [_critic_output()],
        "feedback_history": [],
        "draft_history": [_writer_output()],
        "routing_decision": RoutingDecision(
            next_node="human",
            reason="safety_approved",
            max_iterations_remaining=45,
        ),
        "iteration_count": dict(DEFAULT_ITERATION_COUNT),
    }


def _mock_registry() -> MagicMock:
    """Create a mock ChannelRegistry."""
    from pred17ator.models.tools import ToolEnvelope
    from pred17ator.tools.notifications import NotificationReceipt

    registry = MagicMock()
    envelope = ToolEnvelope(
        ok=True,
        value=NotificationReceipt(channel="telegram"),
        cost=CostBreakdown(llm_usd=0.0, total_usd=0.0),
        latency_ms=50,
        idempotency_key="key",
        tool_name="telegram",
        tool_version="1.0",
    )
    registry.dispatch = AsyncMock(return_value=envelope)
    return registry


# ===================================================================
# Test 33-34: Timeout integration tests
# ===================================================================


class TestHumanTimeout:
    """Integration tests for Human Checkpoint timeout behavior."""

    def test_at104_timeout_never_auto_publishes(self) -> None:
        """Test 33 (AT-104): 120-min timeout → auto-pause, never publish."""
        from pred17ator.graph.escalation_timer import EscalationTimer

        timer = EscalationTimer(
            escalation_minutes=[30, 60, 120],
            now=lambda: _T0,
        )
        timer.start(now_fn=lambda: _T0)

        # Simulate reviewer absent for 120 minutes
        current = _T0

        # At 30 min: tier 1 notification
        current = _T0 + timedelta(minutes=30)
        tier = timer.check_escalation(now_fn=lambda: current)
        assert tier == 1
        assert not timer.auto_paused

        # At 60 min: tier 2 notification
        current = _T0 + timedelta(minutes=60)
        tier = timer.check_escalation(now_fn=lambda: current)
        assert tier == 2
        assert not timer.auto_paused

        # At 120 min: tier 3 auto-pause
        current = _T0 + timedelta(minutes=120)
        tier = timer.check_escalation(now_fn=lambda: current)
        assert tier == 3
        assert timer.auto_paused

        # NEVER auto-publish (BR-01)
        assert not getattr(timer, "auto_approved", False)  # type: ignore[unreachable]
        assert not getattr(timer, "should_publish", False)

    @pytest.mark.asyncio
    async def test_at104_full_flow_timeout_no_publish(self) -> None:
        """Full checkpoint flow with timeout → no auto-publish."""
        from pred17ator.graph.interrupts import human_checkpoint

        registry = _mock_registry()
        state = _base_state()

        # Simulate auto-pause decision from interrupt
        with patch(
            "pred17ator.graph.interrupts.interrupt",
            return_value=HumanCheckpointDecision(
                approved=False,
                auto_paused=True,
                timeout_tier=3,
                feedback=UserFeedback(
                    free_text="Auto-paused after 120 min",
                    sentiment="reject",
                    received_at=_T0 + timedelta(minutes=120),
                ),
                channel="email",
            ),
        ):
            result = await human_checkpoint(
                state,
                channel_registry=registry,
                now_fn=lambda: _T0 + timedelta(minutes=120),
            )

        # Must NOT have human_approved=True
        assert result.get("human_approved") is not True
        # Must have feedback indicating auto-pause
        feedback = result.get("feedback_history", [])
        assert len(feedback) >= 1
        last = feedback[-1]
        assert last.sentiment == "reject"

    def test_chaos_human_timeout_120_min(self) -> None:
        """Test 34 (CHAOS-human-timeout-001): Reviewer absent 120 min.

        30/60/120 escalations fire → auto-pause → no auto-publish.
        """
        from pred17ator.graph.escalation_timer import EscalationTimer

        # Track notification calls per tier
        notifications_sent: list[int] = []

        timer = EscalationTimer(
            escalation_minutes=[30, 60, 120],
            now=lambda: _T0,
        )
        timer.start(now_fn=lambda: _T0)

        # Simulate time progression
        check_times = [
            (_T0 + timedelta(minutes=0), 0),
            (_T0 + timedelta(minutes=15), 0),
            (_T0 + timedelta(minutes=30), 1),
            (_T0 + timedelta(minutes=45), 1),
            (_T0 + timedelta(minutes=60), 2),
            (_T0 + timedelta(minutes=90), 2),
            (_T0 + timedelta(minutes=120), 3),
        ]

        for check_time, expected_tier in check_times:
            tier = timer.check_escalation(now_fn=lambda _t=check_time: _t)  # type: ignore[misc]
            assert tier == expected_tier, f"At {check_time}, exp tier {expected_tier}, got {tier}"
            if tier > 0 and (not notifications_sent or notifications_sent[-1] != tier):
                notifications_sent.append(tier)

        # 3 escalation notifications sent (tiers 1, 2, 3)
        assert notifications_sent == [1, 2, 3]

        # Auto-paused at tier 3
        assert timer.auto_paused

        # NEVER auto-published (BR-01)
        assert not getattr(timer, "auto_approved", False)

    def test_timer_with_wechat_blocks_even_at_tier_3(self) -> None:
        """WeChat platform always blocks, even at tier 3 timeout."""
        from pred17ator.graph.escalation_timer import EscalationTimer

        timer = EscalationTimer(
            escalation_minutes=[30, 60, 120],
            now=lambda: _T0,
            wechat_always_requires_approval=True,
        )
        timer.start(now_fn=lambda: _T0)

        # Full timeout with WeChat
        tier = timer.check_escalation(
            now_fn=lambda: _T0 + timedelta(minutes=120),
            platform="wechat",
        )

        assert tier == 3
        assert timer.auto_paused
        assert timer.wechat_always_requires_approval
        # Never auto-approve
        assert not getattr(timer, "auto_approved", False)

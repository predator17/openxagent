"""Unit tests for Human Checkpoint node — SLA dispatch, feedback, approval, idempotency.

References:
    - PRD US-04 (Human Checkpoint)
    - Doc #4 F-08, BR-01, BR-13
    - Doc #7 §17
    - EC-08a, EC-08d, AC-08.1, AC-08.4
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from pred17ator.graph.state import DEFAULT_ITERATION_COUNT, GraphState
from pred17ator.models.base import CostBreakdown, TraceMetadata
from pred17ator.models.critic import CriticOutput, RubricScore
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


def _rubric_score(
    dimension: str = "engagement_potential",
    score: float = 80.0,
) -> RubricScore:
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
        rationale=f"Score rationale for {dimension}.",
    )


def _critic_output(overall_score: float = 75.0) -> CriticOutput:
    rubric = [
        _rubric_score(d, overall_score)
        for d in [
            "engagement_potential",
            "clarity_readability",
            "emotional_resonance",
            "trend_mood_alignment",
            "factual_accuracy",
            "platform_optimization",
            "visual_synergy",
        ]
    ]
    weighted_avg = sum(r.weight * r.score for r in rubric)
    return CriticOutput(
        iteration=0,
        overall_score=overall_score,
        weighted_average=weighted_avg,
        rubric=rubric,
        rubric_failures=[],
        revise_suggestions=["Improve."],
        factual_accuracy_pct=95.0,
        quality_band="amber",
        trace=_TRACE,
    )


def _writer_output(markdown: str = "# Test\n\nContent here.\n") -> WriterOutput:
    return WriterOutput(
        draft_markdown=markdown,
        medium=MediumAdaptation(
            title="Test",
            subtitle="Sub",
            tags=["test"],
        ),
        wechat=WeChatAdaptation(
            title="Test",
            summary="Sum",
            wechat_friendly_hooks=["h"],
            censorship_safe=True,
        ),
        x_thread=XThreadAdaptation(thread_posts=["Test post"]),
        confidence_score=0.85,
        sources=["https://example.com"],
        trace=_TRACE,
    )


def _safety_output(passed: bool = True) -> SafetyOutput:
    return SafetyOutput(
        passed=passed,
        risk_score=0.1 if passed else 0.9,
        wechat_policy_safe=True,
        recommended_action="approve" if passed else "block",
        trace=_TRACE,
    )


def _base_state(**overrides: Any) -> GraphState:
    """Build a GraphState ready for the human checkpoint."""
    state: GraphState = {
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
        "routing_decision": None,
        "iteration_count": dict(DEFAULT_ITERATION_COUNT),
    }
    state.update(overrides)  # type: ignore[typeddict-item]
    return state


def _mock_registry(ok: bool = True) -> MagicMock:
    """Create a mock ChannelRegistry."""
    from pred17ator.models.tools import ToolEnvelope
    from pred17ator.tools.notifications import NotificationReceipt

    registry = MagicMock()
    envelope = ToolEnvelope(
        ok=ok,
        value=NotificationReceipt(channel="telegram") if ok else None,
        cost=CostBreakdown(llm_usd=0.0, total_usd=0.0),
        latency_ms=50,
        idempotency_key="key",
        tool_name="telegram",
        tool_version="1.0",
    )
    registry.dispatch = AsyncMock(return_value=envelope)
    return registry


# ===================================================================
# Test 19: Checkpoint dispatches notification within SLA
# ===================================================================


class TestHumanCheckpointNode:
    """Unit tests for the human_checkpoint node function."""

    @pytest.mark.asyncio
    async def test_dispatches_notification_within_sla(self) -> None:
        """Test 19: Notification sent within 30 s (virtual clock)."""
        from pred17ator.graph.interrupts import human_checkpoint

        state = _base_state()
        registry = _mock_registry()

        times = iter([_T0, _T0])

        def now_fn() -> datetime:
            return next(times)

        with patch(
            "pred17ator.graph.interrupts.interrupt",
            return_value=HumanCheckpointDecision(
                approved=True,
                channel="telegram",
            ),
        ):
            result = await human_checkpoint(
                state,
                channel_registry=registry,
                now_fn=now_fn,
            )

        # Notification was dispatched
        registry.dispatch.assert_called_once()
        # Result contains human_approved=True
        assert result.get("human_approved") is True

    @pytest.mark.asyncio
    async def test_appends_feedback_on_approval(self) -> None:
        """Test 20: feedback_history gets UserFeedback(sentiment='approve')."""
        from pred17ator.graph.interrupts import human_checkpoint

        state = _base_state()
        registry = _mock_registry()

        with patch(
            "pred17ator.graph.interrupts.interrupt",
            return_value=HumanCheckpointDecision(
                approved=True,
                channel="telegram",
            ),
        ):
            result = await human_checkpoint(
                state,
                channel_registry=registry,
                now_fn=lambda: _T0,
            )

        feedback = result.get("feedback_history", [])
        assert len(feedback) >= 1
        # The last entry should be an approval
        assert feedback[-1].sentiment == "approve"

    @pytest.mark.asyncio
    async def test_appends_feedback_on_revision(self) -> None:
        """Test 21: feedback_history gets UserFeedback(sentiment='revise')."""
        from pred17ator.graph.interrupts import human_checkpoint

        state = _base_state()
        registry = _mock_registry()

        with patch(
            "pred17ator.graph.interrupts.interrupt",
            return_value=HumanCheckpointDecision(
                approved=False,
                feedback=UserFeedback(
                    free_text="Fix the intro",
                    sentiment="revise",
                    received_at=_T0,
                ),
                channel="telegram",
            ),
        ):
            result = await human_checkpoint(
                state,
                channel_registry=registry,
                now_fn=lambda: _T0,
            )

        feedback = result.get("feedback_history", [])
        assert len(feedback) >= 1
        assert feedback[-1].sentiment == "revise"
        assert feedback[-1].free_text == "Fix the intro"
        # human_approved should NOT be True on revision
        assert result.get("human_approved") is not True

    @pytest.mark.asyncio
    async def test_no_auto_publish_on_timeout(self) -> None:
        """Test 22: 120-min timeout → auto_pause, never routes to publisher."""
        from pred17ator.graph.interrupts import human_checkpoint

        state = _base_state()
        registry = _mock_registry()

        # Simulate 120 min timeout by setting escalation tier 3
        with patch(
            "pred17ator.graph.interrupts.interrupt",
            return_value=HumanCheckpointDecision(
                approved=False,
                auto_paused=True,
                timeout_tier=3,
                feedback=UserFeedback(
                    free_text="Auto-paused after 120 min timeout",
                    sentiment="reject",
                    received_at=_T0,
                ),
                channel="email",
            ),
        ):
            result = await human_checkpoint(
                state,
                channel_registry=registry,
                now_fn=lambda: _T0 + timedelta(minutes=120),
            )

        # Must NOT set human_approved = True (BR-01)
        assert result.get("human_approved") is not True
        # Must have feedback indicating the pause
        feedback = result.get("feedback_history", [])
        assert len(feedback) >= 1

    @pytest.mark.asyncio
    async def test_wechat_always_blocks(self) -> None:
        """Test 23: WeChat draft + timeout tier 3 → still blocks."""
        from pred17ator.graph.interrupts import human_checkpoint

        state = _base_state()
        # Override routing to target wechat
        from pred17ator.models.routing import RoutingDecision

        state["routing_decision"] = RoutingDecision(
            next_node="human",
            reason="wechat requires approval",
            max_iterations_remaining=45,
        )
        registry = _mock_registry()

        # Even after auto-pause at tier 3, WeChat must not auto-publish
        with patch(
            "pred17ator.graph.interrupts.interrupt",
            return_value=HumanCheckpointDecision(
                approved=False,
                auto_paused=True,
                timeout_tier=3,
                feedback=UserFeedback(
                    free_text="WeChat auto-paused",
                    sentiment="reject",
                    received_at=_T0,
                ),
                channel="email",
            ),
        ):
            result = await human_checkpoint(
                state,
                channel_registry=registry,
                now_fn=lambda: _T0 + timedelta(minutes=120),
                platform="wechat",
            )

        assert result.get("human_approved") is not True

    @pytest.mark.asyncio
    async def test_idempotency_no_duplicate(self) -> None:
        """Test 24: Re-invoke with same state → notification sent only once."""
        from pred17ator.graph.interrupts import human_checkpoint
        from pred17ator.tools.notifications import ChannelRegistry, NotificationPayload

        # Use a real adapter mock with call counting
        call_count = 0

        class CountingAdapter:
            adapter_name: str = "telegram"

            async def send(self, _payload: NotificationPayload, **kw: Any) -> Any:
                nonlocal call_count
                call_count += 1
                from pred17ator.models.tools import ToolEnvelope
                from pred17ator.tools.notifications import NotificationReceipt

                return ToolEnvelope(
                    ok=True,
                    value=NotificationReceipt(channel="telegram"),
                    cost=CostBreakdown(llm_usd=0.0, total_usd=0.0),
                    latency_ms=50,
                    idempotency_key=kw.get("idempotency_key", ""),
                    tool_name="telegram",
                    tool_version="1.0",
                )

        registry = ChannelRegistry(
            channels=[("telegram", CountingAdapter())],  # type: ignore[list-item]
        )

        state = _base_state()

        decision = HumanCheckpointDecision(
            approved=True,
            channel="telegram",
        )

        with patch(
            "pred17ator.graph.interrupts.interrupt",
            return_value=decision,
        ):
            await human_checkpoint(
                state,
                channel_registry=registry,
                now_fn=lambda: _T0,
                idempotency_key="thread-1:human:0",
            )

        # Second invocation with same key
        with patch(
            "pred17ator.graph.interrupts.interrupt",
            return_value=decision,
        ):
            await human_checkpoint(
                state,
                channel_registry=registry,
                now_fn=lambda: _T0,
                idempotency_key="thread-1:human:0",
            )

        # Adapter should have been called only once (BR-11)
        assert call_count == 1

    @pytest.mark.asyncio
    async def test_stale_draft_rejected(self) -> None:
        """Test 25: Hash mismatch on approval → reject, ask refresh."""
        from pred17ator.graph.interrupts import human_checkpoint

        state = _base_state()
        # Set the draft hash tracker
        state["_last_notified_draft_hash"] = "sha256:original"  # type: ignore[typeddict-unknown-key]
        # Now the draft has been modified
        state["current_draft"] = _writer_output(markdown="# Modified draft\n")
        registry = _mock_registry()

        with patch(
            "pred17ator.graph.interrupts.interrupt",
            return_value=HumanCheckpointDecision(
                approved=True,
                channel="telegram",
            ),
        ):
            result = await human_checkpoint(
                state,
                channel_registry=registry,
                now_fn=lambda: _T0,
            )

        # Stale approval should be rejected
        # The result should indicate the approval was not honored
        feedback = result.get("feedback_history", [])
        assert len(feedback) >= 1, "Expected stale-draft feedback but got none"
        assert any(
            "stale" in fb.free_text.lower() or "hash" in fb.free_text.lower() for fb in feedback
        )

    @pytest.mark.asyncio
    async def test_approval_and_change_treated_as_change(self) -> None:
        """Test 26: approval + feedback → treated as change (EC-08d).

        EC-08d requires that approved=True WITH feedback is treated as a
        change request, not an approval. The code branch at
        interrupts.py:96 checks ``decision.approved and
        decision.feedback is not None``.
        """
        from pred17ator.graph.interrupts import human_checkpoint

        state = _base_state()
        registry = _mock_registry()

        # User sends both approval AND feedback — exercises EC-08d branch
        with patch(
            "pred17ator.graph.interrupts.interrupt",
            return_value=HumanCheckpointDecision(
                approved=True,
                feedback=UserFeedback(
                    free_text="Approve but fix the title",
                    sentiment="revise",
                    received_at=_T0,
                ),
                channel="telegram",
            ),
        ):
            result = await human_checkpoint(
                state,
                channel_registry=registry,
                now_fn=lambda: _T0,
            )

        # Should NOT auto-approve when feedback is also provided (EC-08d)
        assert result.get("human_approved") is None
        feedback = result.get("feedback_history", [])
        assert len(feedback) >= 1
        assert feedback[-1].sentiment == "revise"
        assert feedback[-1].free_text == "Approve but fix the title"


class TestCriticTargetScale:
    """L-05: Verify _get_critic_target returns 0-100 scale."""

    def test_critic_target_scaled_to_hundred(self) -> None:
        """Config stores 0.70 (0-1 scale); returned value must be >= 1.0."""
        from unittest.mock import MagicMock

        from pred17ator.graph.interrupts import _get_critic_target

        mock_cfg = MagicMock()
        mock_cfg.thresholds.critic_spearman_min = 0.70

        with patch("pred17ator.graph.interrupts.get_config", return_value=mock_cfg):
            result = _get_critic_target()

        # 0.70 * 100 = 70.0, which is >= 1.0 (proves scale conversion)
        assert result >= 1.0, f"Expected scale-converted value >= 1.0, got {result}"
        assert result == pytest.approx(70.0)

    def test_critic_target_notification_body_scaled(self) -> None:
        """End-to-end: notification payload critic_target is on 0-100 scale."""
        from pred17ator.graph.interrupts import _build_payload

        mock_cfg = MagicMock()
        mock_cfg.thresholds.critic_spearman_min = 0.70
        state = _base_state()

        with patch("pred17ator.graph.interrupts.get_config", return_value=mock_cfg):
            payload = _build_payload(state, "# Test draft", "sha256:abc", "t:human:0", "medium")

        # critic_target in the notification must be on the same 0-100 scale
        # as CriticOutput.overall_score
        assert payload.critic_target >= 1.0, f"got {payload.critic_target}"

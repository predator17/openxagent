"""Unit tests for EscalationTimer — 30/60/120 tier transitions with virtual clock.

References:
    - PRD US-04 (Human Checkpoint)
    - Doc #4 F-08, AC-08.3
    - AT-104 (120-min timeout → auto-pause, never publish)
    - BR-01 (no auto-publish)
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any
from unittest.mock import MagicMock

from pred17ator.tools.notifications import NotificationPayload

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

_T0 = datetime(2026, 5, 17, 10, 0, 0, tzinfo=UTC)

TIER_0_MINUTES = 0
TIER_1_MINUTES = 30
TIER_2_MINUTES = 60
TIER_3_MINUTES = 120


def _payload(**kw: Any) -> NotificationPayload:
    """Build a minimal NotificationPayload for tests."""
    defaults: dict[str, Any] = {
        "thread_id": "t1",
        "draft_summary": "s",
        "critic_score": 80.0,
        "critic_target": 80.0,
        "safety_verdict": "passed",
        "platform": "medium",
        "iteration_count": "{}",
        "approve_url": "https://a.com",
        "reject_url": "https://r.com",
        "feedback_url": "https://f.com",
        "draft_hash": "sha256:abc",
    }
    defaults.update(kw)
    return NotificationPayload(**defaults)


def _mock_notifier() -> MagicMock:
    """Create a mock notifier that tracks calls."""
    from pred17ator.models.base import CostBreakdown
    from pred17ator.models.tools import ToolEnvelope

    notifier = MagicMock()

    async def _send(_payload: Any, **_kw: Any) -> ToolEnvelope:  # type: ignore[type-arg]
        return ToolEnvelope(
            ok=True,
            value="sent",
            cost=CostBreakdown(llm_usd=0.0, total_usd=0.0),
            latency_ms=50,
            idempotency_key="key",
            tool_name="mock",
            tool_version="1.0",
        )

    notifier.send = _send
    return notifier


# ===================================================================
# Test 13: Timer starts at tier 0
# ===================================================================


class TestEscalationTimer:
    """Tests for EscalationTimer with injectable virtual clock."""

    def test_timer_starts_at_tier_0(self) -> None:
        """Test 13: New timer has tier=0, no escalation."""
        from pred17ator.graph.escalation_timer import EscalationTimer

        timer = EscalationTimer(
            escalation_minutes=[30, 60, 120],
            now=lambda: _T0,
        )
        assert timer.tier == 0
        assert not timer.auto_paused

    def test_timer_no_escalation_within_30_min(self) -> None:
        """Timer stays at tier 0 within the first 29 minutes."""
        from pred17ator.graph.escalation_timer import EscalationTimer

        current_time = _T0 + timedelta(minutes=29)
        timer = EscalationTimer(
            escalation_minutes=[30, 60, 120],
            now=lambda: current_time,
        )
        timer.start(now_fn=lambda: _T0)
        tier = timer.check_escalation(now_fn=lambda: current_time)
        assert tier == 0
        assert not timer.auto_paused

    def test_timer_escalates_at_30_min(self) -> None:
        """Test 14: Virtual clock +30 min → tier=1."""
        from pred17ator.graph.escalation_timer import EscalationTimer

        timer = EscalationTimer(
            escalation_minutes=[30, 60, 120],
            now=lambda: _T0,
        )
        timer.start(now_fn=lambda: _T0)
        tier = timer.check_escalation(now_fn=lambda: _T0 + timedelta(minutes=TIER_1_MINUTES))
        assert tier == 1
        assert not timer.auto_paused

    def test_timer_escalates_at_60_min(self) -> None:
        """Test 15: Virtual clock +60 min → tier=2."""
        from pred17ator.graph.escalation_timer import EscalationTimer

        timer = EscalationTimer(
            escalation_minutes=[30, 60, 120],
            now=lambda: _T0,
        )
        timer.start(now_fn=lambda: _T0)
        tier = timer.check_escalation(now_fn=lambda: _T0 + timedelta(minutes=TIER_2_MINUTES))
        assert tier == 2
        assert not timer.auto_paused

    def test_timer_auto_pauses_at_120_min(self) -> None:
        """Test 16: Virtual clock +120 min → tier=3, auto_paused=True."""
        from pred17ator.graph.escalation_timer import EscalationTimer

        timer = EscalationTimer(
            escalation_minutes=[30, 60, 120],
            now=lambda: _T0,
        )
        timer.start(now_fn=lambda: _T0)
        tier = timer.check_escalation(now_fn=lambda: _T0 + timedelta(minutes=TIER_3_MINUTES))
        assert tier == 3
        assert timer.auto_paused

    def test_timer_never_auto_publishes(self) -> None:
        """Test 17: Even at tier=3, timer has no publish path (BR-01)."""
        from pred17ator.graph.escalation_timer import EscalationTimer

        timer = EscalationTimer(
            escalation_minutes=[30, 60, 120],
            now=lambda: _T0,
        )
        timer.start(now_fn=lambda: _T0)
        timer.check_escalation(now_fn=lambda: _T0 + timedelta(minutes=TIER_3_MINUTES))
        # The timer must not have any 'should_publish' or 'auto_approved'
        # attribute — it can only auto-pause.
        assert timer.auto_paused
        assert not hasattr(timer, "should_publish") or not getattr(timer, "should_publish", False)
        assert not getattr(timer, "auto_approved", False)

    def test_timer_wechat_always_blocks(self) -> None:
        """Test 18: Platform=wechat → always requires approval (FR-08.4)."""
        from pred17ator.graph.escalation_timer import EscalationTimer

        timer = EscalationTimer(
            escalation_minutes=[30, 60, 120],
            now=lambda: _T0,
            wechat_always_requires_approval=True,
        )
        timer.start(now_fn=lambda: _T0)
        tier = timer.check_escalation(
            now_fn=lambda: _T0 + timedelta(minutes=TIER_3_MINUTES),
            platform="wechat",
        )
        # WeChat should block even at tier 3
        assert tier == 3
        assert timer.auto_paused
        assert timer.wechat_always_requires_approval
        # Even at tier 3, wechat cannot auto-approve
        assert not getattr(timer, "auto_approved", False)

    def test_timer_tier_progression_sequential(self) -> None:
        """Timer progresses through tiers 0→1→2→3 sequentially."""
        from pred17ator.graph.escalation_timer import EscalationTimer

        timer = EscalationTimer(
            escalation_minutes=[30, 60, 120],
            now=lambda: _T0,
        )
        timer.start(now_fn=lambda: _T0)

        # At 15 min: still tier 0
        assert timer.check_escalation(now_fn=lambda: _T0 + timedelta(minutes=15)) == 0

        # At 30 min: tier 1
        assert timer.check_escalation(now_fn=lambda: _T0 + timedelta(minutes=30)) == 1

        # At 45 min: still tier 1
        assert timer.check_escalation(now_fn=lambda: _T0 + timedelta(minutes=45)) == 1

        # At 60 min: tier 2
        assert timer.check_escalation(now_fn=lambda: _T0 + timedelta(minutes=60)) == 2

        # At 90 min: still tier 2
        assert timer.check_escalation(now_fn=lambda: _T0 + timedelta(minutes=90)) == 2

        # At 120 min: tier 3
        assert timer.check_escalation(now_fn=lambda: _T0 + timedelta(minutes=120)) == 3
        assert timer.auto_paused

    def test_timer_get_notification_tier_label(self) -> None:
        """Timer provides tier-appropriate labels for notifications."""
        from pred17ator.graph.escalation_timer import EscalationTimer

        timer = EscalationTimer(
            escalation_minutes=[30, 60, 120],
            now=lambda: _T0,
        )
        timer.start(now_fn=lambda: _T0)

        for tier_idx in range(4):
            tier = timer.check_escalation(
                now_fn=lambda idx=tier_idx: _T0 + timedelta(minutes=[0, 30, 60, 120][idx])  # type: ignore[misc]
            )
            label = timer.tier_label(tier)
            assert isinstance(label, str)
            assert len(label) > 0

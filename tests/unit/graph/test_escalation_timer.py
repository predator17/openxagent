"""Unit tests for EscalationTimer — 30/60/120 tier transitions with virtual clock.

Covers AT-104 (120-min timeout -> auto-pause, never auto-publish) and BR-01.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from openxagent.graph.escalation_timer import EscalationTimer

_T0 = datetime(2026, 5, 17, 10, 0, 0, tzinfo=UTC)

TIER_0_MINUTES = 0
TIER_1_MINUTES = 30
TIER_2_MINUTES = 60
TIER_3_MINUTES = 120


class TestEscalationTimer:
    """Tests for EscalationTimer with injectable virtual clock."""

    def test_timer_starts_at_tier_0(self) -> None:
        """New timer has tier=0 and auto_paused=False."""
        timer = EscalationTimer(
            escalation_minutes=[30, 60, 120],
            now=lambda: _T0,
        )
        assert timer.tier == 0
        assert not timer.auto_paused

    def test_timer_no_escalation_within_30_min(self) -> None:
        """Timer stays at tier 0 within the first 29 minutes."""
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
        """Virtual clock +30 min -> tier=1, not paused."""
        timer = EscalationTimer(
            escalation_minutes=[30, 60, 120],
            now=lambda: _T0,
        )
        timer.start(now_fn=lambda: _T0)
        tier = timer.check_escalation(now_fn=lambda: _T0 + timedelta(minutes=TIER_1_MINUTES))
        assert tier == 1
        assert not timer.auto_paused

    def test_timer_escalates_at_60_min(self) -> None:
        """Virtual clock +60 min -> tier=2, not paused."""
        timer = EscalationTimer(
            escalation_minutes=[30, 60, 120],
            now=lambda: _T0,
        )
        timer.start(now_fn=lambda: _T0)
        tier = timer.check_escalation(now_fn=lambda: _T0 + timedelta(minutes=TIER_2_MINUTES))
        assert tier == 2
        assert not timer.auto_paused

    def test_timer_auto_pauses_at_120_min_and_stays_paused(self) -> None:
        """Virtual clock +120 min (and beyond) -> tier=3, auto_paused=True (BR-01)."""
        timer = EscalationTimer(
            escalation_minutes=[30, 60, 120],
            now=lambda: _T0,
        )
        timer.start(now_fn=lambda: _T0)
        tier = timer.check_escalation(
            now_fn=lambda: _T0 + timedelta(minutes=TIER_3_MINUTES),
            platform="x",
        )
        assert tier == 3
        assert timer.tier == 3
        assert timer.auto_paused is True
        # Subsequent checks well past timeout remain auto-paused at tier 3
        later_tier = timer.check_escalation(
            now_fn=lambda: _T0 + timedelta(minutes=240),
            platform="x",
        )
        assert later_tier == 3
        assert timer.auto_paused is True

    def test_timer_tier_progression_sequential(self) -> None:
        """Timer progresses through tiers 0->1->2->3 sequentially."""
        timer = EscalationTimer(
            escalation_minutes=[30, 60, 120],
            now=lambda: _T0,
        )
        timer.start(now_fn=lambda: _T0)

        assert timer.check_escalation(now_fn=lambda: _T0 + timedelta(minutes=15)) == 0
        assert timer.check_escalation(now_fn=lambda: _T0 + timedelta(minutes=30)) == 1
        assert timer.check_escalation(now_fn=lambda: _T0 + timedelta(minutes=45)) == 1
        assert timer.check_escalation(now_fn=lambda: _T0 + timedelta(minutes=60)) == 2
        assert timer.check_escalation(now_fn=lambda: _T0 + timedelta(minutes=90)) == 2
        assert timer.check_escalation(now_fn=lambda: _T0 + timedelta(minutes=120)) == 3
        assert timer.auto_paused is True

    def test_timer_get_notification_tier_label(self) -> None:
        """Timer provides non-empty distinct labels across all 4 tiers."""
        timer = EscalationTimer(
            escalation_minutes=[30, 60, 120],
            now=lambda: _T0,
        )
        timer.start(now_fn=lambda: _T0)

        labels = []
        for minutes in (0, 30, 60, 120):
            tier = timer.check_escalation(now_fn=lambda m=minutes: _T0 + timedelta(minutes=m))  # type: ignore[misc]
            label = timer.tier_label(tier)
            assert isinstance(label, str)
            assert len(label) > 0
            labels.append(label)
        assert len(set(labels)) == 4

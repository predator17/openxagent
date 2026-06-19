"""Scheduled trend scanning tests (TASK-043).

Covers ACs:
    - Virtual-clock tests trigger scheduled scans at expected cadence
    - Rate-limit respected (interval not violated)

References:
    - PRD §Trend/Mood Scanning
    - Doc #9 AT-079..AT-088
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from pred17ator.tools.scheduler import SCAN_INTERVALS, TrendScheduler


def _fixed_clock(t: datetime) -> object:
    """Return a now_fn that always returns t."""
    return lambda: t


class TestTrendScheduler:
    """Virtual-clock scheduler tests."""

    def test_initial_scan_always_due(self) -> None:
        t0 = datetime(2026, 1, 1, tzinfo=UTC)
        sched = TrendScheduler(now_fn=_fixed_clock(t0))
        assert sched.should_scan("wechat_hot") is True
        assert sched.should_scan("x_stream") is True
        assert sched.should_scan("web_rss") is True

    def test_wechat_hourly_cadence(self) -> None:
        t0 = datetime(2026, 1, 1, 12, 0, tzinfo=UTC)
        sched = TrendScheduler(now_fn=_fixed_clock(t0))
        sched.mark_scanned("wechat_hot")
        # 30 min later: not due
        sched.now_fn = _fixed_clock(t0 + timedelta(minutes=30))
        assert sched.should_scan("wechat_hot") is False
        # 61 min later: due
        sched.now_fn = _fixed_clock(t0 + timedelta(minutes=61))
        assert sched.should_scan("wechat_hot") is True

    def test_x_stream_5min_cadence(self) -> None:
        t0 = datetime(2026, 1, 1, 12, 0, tzinfo=UTC)
        sched = TrendScheduler(now_fn=_fixed_clock(t0))
        sched.mark_scanned("x_stream")
        sched.now_fn = _fixed_clock(t0 + timedelta(minutes=4))
        assert sched.should_scan("x_stream") is False
        sched.now_fn = _fixed_clock(t0 + timedelta(minutes=6))
        assert sched.should_scan("x_stream") is True

    def test_web_rss_daily_cadence(self) -> None:
        t0 = datetime(2026, 1, 1, tzinfo=UTC)
        sched = TrendScheduler(now_fn=_fixed_clock(t0))
        sched.mark_scanned("web_rss")
        sched.now_fn = _fixed_clock(t0 + timedelta(hours=23))
        assert sched.should_scan("web_rss") is False
        sched.now_fn = _fixed_clock(t0 + timedelta(hours=25))
        assert sched.should_scan("web_rss") is True

    def test_get_due_scans_returns_all_initially(self) -> None:
        t0 = datetime(2026, 1, 1, tzinfo=UTC)
        sched = TrendScheduler(now_fn=_fixed_clock(t0))
        due = sched.get_due_scans()
        assert len(due) == 3

    def test_get_due_scans_after_partial_run(self) -> None:
        t0 = datetime(2026, 1, 1, tzinfo=UTC)
        sched = TrendScheduler(now_fn=_fixed_clock(t0))
        sched.mark_scanned("wechat_hot")
        due = sched.get_due_scans()
        assert "wechat_hot" not in due
        assert "x_stream" in due
        assert "web_rss" in due

    def test_scan_intervals_match_prd(self) -> None:
        assert SCAN_INTERVALS["wechat_hot"] == timedelta(hours=1)
        assert SCAN_INTERVALS["x_stream"] == timedelta(minutes=5)
        assert SCAN_INTERVALS["web_rss"] == timedelta(days=1)

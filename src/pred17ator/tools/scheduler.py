"""Scheduled trend scanning (TASK-043).

Cron-style scheduler for Scout (Req 7) — hourly WeChat hot-search,
real-time X stream, daily web/RSS digest. Uses an injectable clock
for deterministic virtual-clock tests.

References:
    - PRD §Trend/Mood Scanning
    - Doc #11 §9 (Daily Operations) + §20 (Memory/Scout Operations)
    - Doc #9 AT-079..AT-088 (Trends/Moods, Req 7)
    - F-07
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import TYPE_CHECKING

import structlog

if TYPE_CHECKING:
    from collections.abc import Callable

logger = structlog.get_logger(__name__)

# PRD §Trend/Mood Scanning cadence.
SCAN_INTERVALS = {
    "wechat_hot": timedelta(hours=1),
    "x_stream": timedelta(minutes=5),
    "web_rss": timedelta(days=1),
}


@dataclass
class ScanSchedule:
    """A single scheduled scan definition."""

    name: str
    interval: timedelta
    last_run: datetime | None = None


@dataclass
class TrendScheduler:
    """Scheduler for periodic trend scans (TASK-043).

    Uses an injectable ``now_fn`` for deterministic virtual-clock tests.
    Production uses ``datetime.now(UTC)``; tests inject a fixed clock.
    """

    schedules: dict[str, ScanSchedule] = field(default_factory=dict)
    now_fn: Callable[[], datetime] = field(
        default_factory=lambda: lambda: datetime.fromisoformat("2026-01-01T00:00:00+00:00")
    )

    def __post_init__(self) -> None:
        """Initialize default schedules if empty."""
        if not self.schedules:
            for name, interval in SCAN_INTERVALS.items():
                self.schedules[name] = ScanSchedule(name=name, interval=interval)

    def should_scan(self, name: str) -> bool:
        """Check if a scan is due."""
        sched = self.schedules.get(name)
        if sched is None:
            return False
        if sched.last_run is None:
            return True
        return self.now_fn() - sched.last_run >= sched.interval

    def mark_scanned(self, name: str) -> None:
        """Record that a scan was executed."""
        if name in self.schedules:
            self.schedules[name].last_run = self.now_fn()

    def get_due_scans(self) -> list[str]:
        """Return names of all scans that are currently due."""
        return [name for name in self.schedules if self.should_scan(name)]

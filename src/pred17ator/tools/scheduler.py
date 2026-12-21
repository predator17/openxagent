"""Scheduled trend scanning (100% X-only).

Cron-style scheduler for Scout — hourly X trending digest, real-time X
stream (5-minute cadence), and daily web/RSS digest. Uses an injectable
clock for deterministic virtual-clock tests.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING

import structlog

if TYPE_CHECKING:
    from collections.abc import Callable

logger = structlog.get_logger(__name__)

# X-only trend scanning cadence.
SCAN_INTERVALS: dict[str, timedelta] = {
    "x_trending": timedelta(hours=1),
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
    """Scheduler for periodic X & web trend scans.

    Uses an injectable ``now_fn`` for deterministic virtual-clock tests.
    Production defaults to ``datetime.now(UTC)``.
    """

    schedules: dict[str, ScanSchedule] = field(default_factory=dict)
    now_fn: Callable[[], datetime] = field(default_factory=lambda: lambda: datetime.now(UTC))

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

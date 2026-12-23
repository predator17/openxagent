"""EscalationTimer — tier-based timeout tracking with injectable virtual clock.

References:
    - PRD US-04 (Human Checkpoint)
    - Doc #4 F-08, AC-08.3
    - AT-104, BR-01
"""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Callable
    from datetime import datetime

_MAX_TIER = 3
_TIER_LABELS: dict[int, str] = {
    1: "First escalation",
    2: "Second escalation",
    3: "Auto-pause",
}


class EscalationTimer:
    """Time-based escalation tracker with injectable virtual clock.

    Supports 4 tiers:
        * Tier 0: Initial notification (no timeout).
        * Tier 1: First escalation (default 30 min).
        * Tier 2: Second escalation (default 60 min).
        * Tier 3: Auto-pause (default 120 min).

    The timer never auto-publishes (BR-01). At tier 3, it sets
    ``auto_paused=True`` and the pipeline waits for human intervention.
    """

    def __init__(
        self,
        escalation_minutes: list[int],
        now: Callable[[], datetime],
    ) -> None:
        """Initialise with escalation thresholds and clock."""
        if len(escalation_minutes) < _MAX_TIER:
            msg = (
                f"escalation_minutes requires at least {_MAX_TIER} entries "
                f"(tiers 1-3); got {len(escalation_minutes)}"
            )
            raise ValueError(msg)
        self._escalation_minutes = escalation_minutes[:_MAX_TIER]
        self._now = now
        self._tier: int = 0
        self._start_time: datetime | None = None
        self.auto_paused: bool = False

    @property
    def tier(self) -> int:
        """Current escalation tier (0-3)."""
        return self._tier

    def start(self, now_fn: Callable[[], datetime] | None = None) -> None:
        """Start the timer."""
        fn = now_fn or self._now
        self._start_time = fn()
        self._tier = 0
        self.auto_paused = False

    def check_escalation(
        self,
        now_fn: Callable[[], datetime] | None = None,
        platform: str | None = None,
    ) -> int:
        """Check and update the escalation tier based on elapsed time."""
        _ = platform
        if self._start_time is None:
            return 0

        fn = now_fn or self._now
        current = fn()
        elapsed = (current - self._start_time).total_seconds() / 60.0

        new_tier = 0
        for i, threshold in enumerate(self._escalation_minutes):
            if elapsed >= threshold:
                new_tier = i + 1

        self._tier = min(new_tier, _MAX_TIER)

        if self._tier >= _MAX_TIER:
            self.auto_paused = True

        return self._tier

    def tier_label(self, tier: int) -> str:
        """Return a human-readable label for the given tier."""
        if tier == 0:
            return "Initial notification"
        mins = self._escalation_minutes
        for i in range(min(len(mins), _MAX_TIER)):
            tier_num = i + 1
            if tier_num == tier and tier_num <= _MAX_TIER:
                label = _TIER_LABELS.get(tier_num, f"Tier {tier_num}")
                return f"{label} ({mins[i]} min)"
        return f"Unknown tier {tier}"

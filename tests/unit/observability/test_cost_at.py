"""Acceptance tests for TASK-025 cost cap enforcement.

AT-101: BudgetExceededError raised when cost exceeds cap.
AT-102: 80% warning fired exactly once per campaign.
AT-103: Full cost cap suite (cumulative, per-agent, thresholds).

References:
    - TASK-025 AT-101, AT-102, AT-103
    - PRD NFRs ($20 cap, 80% warning)
    - ADR-0012
"""

from __future__ import annotations

from unittest.mock import patch

import pytest

from pred17ator.config.models import CostConfig
from pred17ator.models.errors import BudgetExceededError


@pytest.fixture(autouse=True)
def _isolate_budget_env(monkeypatch: pytest.MonkeyPatch) -> None:
    """Isolate unit tests from .env PRED17_*_COST_CAP_USD overrides."""
    monkeypatch.delenv("PRED17_GLOBAL_COST_CAP_USD", raising=False)
    monkeypatch.delenv("PRED17_COST_CAP_USD", raising=False)


def _cost_config(
    *,
    cap_usd: float = 20.0,
    warn_pct: float = 0.80,
) -> CostConfig:
    """Build CostConfig for AT tests."""
    return CostConfig(
        per_run_cap_usd=cap_usd,
        warn_pct=warn_pct,
        expected_per_run_min_usd=0.50,
        expected_per_run_max_usd=5.00,
    )


# ---------------------------------------------------------------------------
# AT-101: BudgetExceededError raised when cost exceeds cap
# ---------------------------------------------------------------------------


class TestAT101BudgetExceeded:
    """AT-101: Campaign cost exceeding cap raises BudgetExceededError."""

    def test_at_101_budget_exceeded_raises(self) -> None:
        """BudgetExceededError is raised with correct ErrorEnvelope."""
        from pred17ator.observability.cost import CostTracker

        cfg = _cost_config(cap_usd=20.0)
        tracker = CostTracker(cfg)
        tracker.record_call("t1", "writer", 15.0)
        # Audit F-15: record_call now enforces the cap and raises on overage.
        with pytest.raises(BudgetExceededError):
            tracker.record_call("t1", "critic", 6.0)

        with pytest.raises(BudgetExceededError) as exc_info:
            tracker.check_budget("t1")

        envelope = exc_info.value.envelope
        assert envelope.code == "budget.exceeded"
        assert envelope.retryable is False
        assert envelope.severity == "high"
        assert "21.00" in envelope.message or "21.0" in envelope.message


# ---------------------------------------------------------------------------
# AT-102: 80% warning fired exactly once per campaign
# ---------------------------------------------------------------------------


class TestAT102WarningFiredOnce:
    """AT-102: 80% budget warning fires exactly once per campaign."""

    def test_at_102_80pct_warning_fired_once(self) -> None:
        """Warning emitted once when crossing 80%, not again on subsequent calls."""
        from pred17ator.observability.cost import CostTracker

        cfg = _cost_config(cap_usd=20.0, warn_pct=0.80)
        tracker = CostTracker(cfg)

        with patch("pred17ator.observability.cost.logger") as mock_logger:
            # Cross the 80% threshold ($16.00)
            tracker.record_call("t1", "writer", 16.00)
            assert mock_logger.warning.call_count == 1

            # Subsequent call should NOT emit another warning
            tracker.record_call("t1", "critic", 2.00)
            assert mock_logger.warning.call_count == 1

        # Verify state
        budget = tracker.get_budget("t1")
        assert budget is not None
        assert budget.warning_fired is True


# ---------------------------------------------------------------------------
# AT-103: Cost cap suite (cumulative, per-agent, config-driven thresholds)
# ---------------------------------------------------------------------------


class TestAT103CostCapSuite:
    """AT-103: Full cost cap suite exercising all scenarios."""

    def test_at_103_cost_cap_suite(self) -> None:
        """Comprehensive cost accumulation, per-agent, thresholds, and cap."""
        from pred17ator.observability.cost import CostTracker

        cfg = _cost_config(cap_usd=25.0, warn_pct=0.70)
        tracker = CostTracker(cfg, global_cap_usd=100.0)

        # 1. Accumulate costs from multiple agents
        tracker.record_call("t1", "researcher", 3.0)
        tracker.record_call("t1", "writer", 5.0)
        tracker.record_call("t1", "critic", 4.0)
        tracker.record_call("t1", "editor", 2.0)

        budget = tracker.get_budget("t1")
        assert budget is not None
        assert budget.total_usd == pytest.approx(14.0)
        assert budget.call_count == 4
        assert budget.agent_costs["researcher"] == pytest.approx(3.0)
        assert budget.agent_costs["writer"] == pytest.approx(5.0)
        assert budget.agent_costs["critic"] == pytest.approx(4.0)
        assert budget.agent_costs["editor"] == pytest.approx(2.0)

        # 2. 70% of $25 = $17.50; not yet reached
        assert budget.warning_fired is False

        # 3. Cross the warning threshold
        with patch("pred17ator.observability.cost.logger") as mock_logger:
            tracker.record_call("t1", "writer", 4.0)  # total = 18.0 > 17.50
            assert mock_logger.warning.call_count == 1

        budget = tracker.get_budget("t1")
        assert budget is not None
        assert budget.warning_fired is True

        # 4. Still under cap — should not raise
        tracker.check_budget("t1")

        # 5. Exceed cap (audit F-15: record_call now raises on overage)
        with pytest.raises(BudgetExceededError):
            tracker.record_call("t1", "writer", 8.0)  # total = 26.0 > 25.0

        with pytest.raises(BudgetExceededError) as exc_info:
            tracker.check_budget("t1")

        assert exc_info.value.envelope.code == "budget.exceeded"

        # 6. Verify separate thread is unaffected when global cap has headroom
        tracker.record_call("t2", "writer", 1.0)
        b2 = tracker.get_budget("t2")
        assert b2 is not None
        assert b2.total_usd == pytest.approx(1.0)
        tracker.check_budget("t2")  # No error — under cap


class TestGlobalPersistentBudgetCap:
    """Iron-clad $5.00 global budget guard persisted to SQLite across restarts."""

    def test_global_five_dollar_cap_blocks_across_threads_and_restarts(
        self, tmp_path: object, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        from pathlib import Path

        from pred17ator.observability.cost import CostTracker

        # Even if a stale legacy PRED17_COST_CAP_USD=20.0 is in .env, default
        # persistent global cap MUST stay capped at $5.00 unless
        # PRED17_GLOBAL_COST_CAP_USD is explicitly set.
        monkeypatch.setenv("PRED17_COST_CAP_USD", "20.0")
        monkeypatch.delenv("PRED17_GLOBAL_COST_CAP_USD", raising=False)

        db = Path(str(tmp_path)) / "budget.sqlite"
        t1 = CostTracker(db_path=db)
        assert t1.get_global_cap() == pytest.approx(5.0)
        t1.record_call(
            "thread-1",
            "writer",
            3.25,
            model="google/gemini-4-neon",
            modality="text",
            prompt_tokens=1000,
            completion_tokens=500,
        )
        t1.record_call(
            "thread-2",
            "visual_artist",
            1.50,
            model="google/gemini-nano-banana-3",
            modality="image",
        )

        # Simulate restart with a brand-new CostTracker pointing at same SQLite file.
        t2 = CostTracker(db_path=db)
        assert t2.get_global_spend() == pytest.approx(4.75)

        # Pre-flight blocks a $0.30 call that would push global spend to $5.05 > $5.00.
        with pytest.raises(BudgetExceededError):
            t2.check_budget("thread-3", estimated_usd=0.30)

        # Negative cost is rejected loudly.
        with pytest.raises(ValueError, match="non-negative"):
            t2.record_call("thread-3", "writer", -1.0)

        calls = t2.list_calls()
        assert len(calls) == 2
        assert calls[0]["modality"] == "image"
        summary = t2.get_global_summary()
        assert summary["by_modality"]["text"] == pytest.approx(3.25)
        assert summary["by_modality"]["image"] == pytest.approx(1.50)

"""Unit tests for CampaignBudget model and CostTracker class.

Test cases #1-#18 per TASK-025 test plan.

References:
    - TASK-025 Cost Tracker & Budget Cap Enforcement
    - PRD NFRs ($20 cap, 80% warning)
    - AT-101..AT-103
    - ADR-0012
"""

from __future__ import annotations

from unittest.mock import patch

from pydantic import ValidationError
import pytest

from openxagent.config.models import CostConfig

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


@pytest.fixture(autouse=True)
def _isolate_budget_env(monkeypatch: pytest.MonkeyPatch) -> None:
    """Isolate unit tests from .env OPENXAGENT_* / PRED17_* cost cap overrides."""
    monkeypatch.delenv("OPENXAGENT_GLOBAL_COST_CAP_USD", raising=False)
    monkeypatch.delenv("OPENXAGENT_COST_CAP_USD", raising=False)
    monkeypatch.delenv("PRED17_GLOBAL_COST_CAP_USD", raising=False)
    monkeypatch.delenv("PRED17_COST_CAP_USD", raising=False)


def _default_cost_config(
    *,
    cap_usd: float = 20.0,
    warn_pct: float = 0.80,
) -> CostConfig:
    """Build a CostConfig with sensible defaults for tests."""
    return CostConfig(
        per_run_cap_usd=cap_usd,
        warn_pct=warn_pct,
        expected_per_run_min_usd=0.50,
        expected_per_run_max_usd=5.00,
    )


# ---------------------------------------------------------------------------
# CampaignBudget model tests (#1-#4)
# ---------------------------------------------------------------------------


class TestCampaignBudget:
    """Tests for CampaignBudget Pydantic model."""

    def test_budget_default_values(self) -> None:
        """Fresh budget has total_usd=0.0, empty agent_costs, warning_fired=False (#1)."""
        from openxagent.observability.cost import CampaignBudget

        budget = CampaignBudget(
            thread_id="t1",
            cap_usd=20.0,
            warn_pct=0.80,
        )
        assert budget.total_usd == 0.0
        assert budget.agent_costs == {}
        assert budget.call_count == 0
        assert budget.warning_fired is False

    def test_budget_rejects_negative_cap(self) -> None:
        """cap_usd < 0 raises ValidationError (#2)."""
        from openxagent.observability.cost import CampaignBudget

        with pytest.raises(ValidationError):
            CampaignBudget(
                thread_id="t1",
                cap_usd=-1.0,
                warn_pct=0.80,
            )

    def test_budget_per_agent_tracking(self) -> None:
        """Record 3 calls via CostTracker from different agents; verify per-agent totals (#3)."""
        from openxagent.observability.cost import CostTracker

        tracker = CostTracker(_default_cost_config())
        tracker.record_call("t1", "writer", 0.50)
        tracker.record_call("t1", "critic", 0.30)
        budget = tracker.record_call("t1", "researcher", 0.30)

        assert budget.call_count == 3
        assert budget.agent_costs["writer"] == pytest.approx(0.50)
        assert budget.agent_costs["critic"] == pytest.approx(0.30)
        assert budget.agent_costs["researcher"] == pytest.approx(0.30)

    def test_budget_total_matches_sum(self) -> None:
        """CostTracker total_usd matches exact sum of recorded per-agent costs (#4)."""
        from openxagent.observability.cost import CostTracker

        tracker = CostTracker(_default_cost_config())
        tracker.record_call("t1", "writer", 0.50)
        tracker.record_call("t1", "critic", 0.30)
        tracker.record_call("t1", "researcher", 0.30)

        budget = tracker.get_budget("t1")
        assert budget is not None
        assert budget.total_usd == pytest.approx(sum(budget.agent_costs.values()))
        assert budget.total_usd == pytest.approx(1.10)


# ---------------------------------------------------------------------------
# CostTracker class tests (#5-#18)
# ---------------------------------------------------------------------------


class TestCostTracker:
    """Tests for CostTracker accumulation and budget enforcement."""

    def test_record_call_accumulates_cost(self) -> None:
        """$0.50 then $0.30 → total_usd == $0.80 (#5)."""
        from openxagent.observability.cost import CostTracker

        cfg = _default_cost_config()
        tracker = CostTracker(cfg)
        tracker.record_call("t1", "writer", 0.50)
        snapshot = tracker.record_call("t1", "writer", 0.30)
        assert snapshot.total_usd == pytest.approx(0.80)

    def test_record_call_per_agent_breakdown(self) -> None:
        """writer=$0.50, critic=$0.30 → correct per-agent totals (#6)."""
        from openxagent.observability.cost import CostTracker

        cfg = _default_cost_config()
        tracker = CostTracker(cfg)
        tracker.record_call("t1", "writer", 0.50)
        tracker.record_call("t1", "critic", 0.30)
        budget = tracker.get_budget("t1")
        assert budget is not None
        assert budget.agent_costs["writer"] == pytest.approx(0.50)
        assert budget.agent_costs["critic"] == pytest.approx(0.30)
        assert budget.total_usd == pytest.approx(0.80)

    def test_check_budget_under_cap_no_error(self) -> None:
        """total < cap → no error (#7)."""
        from openxagent.observability.cost import CostTracker

        cfg = _default_cost_config(cap_usd=20.0)
        tracker = CostTracker(cfg)
        tracker.record_call("t1", "writer", 5.0)
        # Should not raise
        tracker.check_budget("t1")

    def test_check_budget_at_cap_raises(self) -> None:
        """total == $20.00 → BudgetExceededError (#8)."""
        from openxagent.models.errors import BudgetExceededError
        from openxagent.observability.cost import CostTracker

        cfg = _default_cost_config(cap_usd=20.0)
        tracker = CostTracker(cfg)
        # Audit F-15: record_call now enforces the cap (records then raises);
        # the recorded overage is preserved, so check_budget still raises too.
        with pytest.raises(BudgetExceededError):
            tracker.record_call("t1", "writer", 20.0)
        with pytest.raises(BudgetExceededError):
            tracker.check_budget("t1")

    def test_check_budget_over_cap_raises(self) -> None:
        """total > $20.00 → BudgetExceededError (#9)."""
        from openxagent.models.errors import BudgetExceededError
        from openxagent.observability.cost import CostTracker

        cfg = _default_cost_config(cap_usd=20.0)
        tracker = CostTracker(cfg)
        tracker.record_call("t1", "writer", 15.0)
        # Audit F-15: the second call crosses the cap and now raises on record.
        with pytest.raises(BudgetExceededError):
            tracker.record_call("t1", "critic", 6.0)
        with pytest.raises(BudgetExceededError):
            tracker.check_budget("t1")

    def test_80pct_warning_emitted_once(self) -> None:
        """At 80% ($16), warning logged exactly once (#10)."""
        from openxagent.observability.cost import CostTracker

        cfg = _default_cost_config(cap_usd=20.0, warn_pct=0.80)
        tracker = CostTracker(cfg)

        with patch("openxagent.observability.cost.logger") as mock_logger:
            tracker.record_call("t1", "writer", 16.0)
            mock_logger.warning.assert_called_once()
            call_args = mock_logger.warning.call_args
            assert "budget_warning" in str(call_args)

            # Second call should not emit another warning
            tracker.record_call("t1", "writer", 1.0)
            assert mock_logger.warning.call_count == 1

    def test_warning_not_emitted_below_80pct(self) -> None:
        """At 79% ($15.80), no warning (#11)."""
        from openxagent.observability.cost import CostTracker

        cfg = _default_cost_config(cap_usd=20.0, warn_pct=0.80)
        tracker = CostTracker(cfg)

        with patch("openxagent.observability.cost.logger") as mock_logger:
            tracker.record_call("t1", "writer", 15.80)
            mock_logger.warning.assert_not_called()

    def test_config_driven_thresholds(self) -> None:
        """Custom cap $15, warn_pct=0.70 → warning at $10.50 (#12)."""
        from openxagent.observability.cost import CostTracker

        cfg = _default_cost_config(cap_usd=15.0, warn_pct=0.70)
        tracker = CostTracker(cfg)

        with patch("openxagent.observability.cost.logger") as mock_logger:
            tracker.record_call("t1", "writer", 10.50)
            mock_logger.warning.assert_called_once()

    def test_thread_id_scoping(self) -> None:
        """Different thread_ids maintain separate budgets (#13)."""
        from openxagent.observability.cost import CostTracker

        cfg = _default_cost_config()
        tracker = CostTracker(cfg)
        tracker.record_call("t1", "writer", 5.0)
        tracker.record_call("t2", "writer", 10.0)

        b1 = tracker.get_budget("t1")
        b2 = tracker.get_budget("t2")
        assert b1 is not None
        assert b2 is not None
        assert b1.total_usd == pytest.approx(5.0)
        assert b2.total_usd == pytest.approx(10.0)
        assert b1.call_count == 1
        assert b2.call_count == 1

    def test_checkpoint_preserved_on_error(self) -> None:
        """BudgetExceededError does not corrupt state (#14)."""
        from openxagent.models.errors import BudgetExceededError
        from openxagent.observability.cost import CostTracker

        cfg = _default_cost_config(cap_usd=10.0)
        tracker = CostTracker(cfg)
        tracker.record_call("t1", "writer", 5.0)
        # Audit F-15: record_call records the overage then raises; the
        # snapshot must remain intact (auditability) after the error.
        with pytest.raises(BudgetExceededError):
            tracker.record_call("t1", "writer", 6.0)

        with pytest.raises(BudgetExceededError):
            tracker.check_budget("t1")

        # State should still be intact after the error
        budget = tracker.get_budget("t1")
        assert budget is not None
        assert budget.total_usd == pytest.approx(11.0)
        assert budget.call_count == 2

    def test_record_call_validates_cost_tags(self) -> None:
        """Missing required CostTags keys → ValueError (#15)."""
        from openxagent.observability.cost import CostTracker

        cfg = _default_cost_config()
        tracker = CostTracker(cfg)
        # tags missing required 'thread_id', 'agent', 'campaign_id'
        with pytest.raises(ValueError, match="missing required keys"):
            tracker.record_call(
                "t1",
                "writer",
                0.50,
                tags={"model": "gpt-4"},
            )

    def test_no_race_condition_deterministic(self) -> None:
        """Sequential calls produce deterministic totals (#16)."""
        from openxagent.observability.cost import CostTracker

        cfg = _default_cost_config()
        tracker = CostTracker(cfg)
        costs = [0.10, 0.20, 0.30, 0.15, 0.25]
        for cost in costs:
            tracker.record_call("t1", "writer", cost)

        budget = tracker.get_budget("t1")
        assert budget is not None
        assert budget.total_usd == pytest.approx(sum(costs))
        assert budget.call_count == len(costs)

    def test_get_budget_returns_none_for_unknown_thread(self) -> None:
        """get_budget returns None for unregistered thread_id."""
        from openxagent.observability.cost import CostTracker

        cfg = _default_cost_config()
        tracker = CostTracker(cfg)
        assert tracker.get_budget("nonexistent") is None

    def test_total_usd_for_unknown_thread_is_zero(self) -> None:
        """total_usd returns 0.0 for unregistered thread_id."""
        from openxagent.observability.cost import CostTracker

        cfg = _default_cost_config()
        tracker = CostTracker(cfg)
        assert tracker.total_usd("nonexistent") == 0.0

    def test_valid_cost_tags_accepted(self) -> None:
        """Valid CostTags with all required keys → no error."""
        from openxagent.observability.cost import CostTracker

        cfg = _default_cost_config()
        tracker = CostTracker(cfg)
        snapshot = tracker.record_call(
            "t1",
            "writer",
            0.50,
            tags={
                "thread_id": "t1",
                "agent": "writer",
                "campaign_id": "camp-1",
                "model": "gpt-4",
            },
        )
        assert snapshot.total_usd == pytest.approx(0.50)

    def test_check_budget_unknown_thread_no_error(self) -> None:
        """check_budget for unknown thread_id does not raise."""
        from openxagent.observability.cost import CostTracker

        cfg = _default_cost_config(cap_usd=20.0)
        tracker = CostTracker(cfg)
        # Should not raise — no budget recorded for this thread
        tracker.check_budget("nonexistent")

    def test_80pct_warning_exactly_at_threshold(self) -> None:
        """Warning fires exactly when total == cap * warn_pct."""
        from openxagent.observability.cost import CostTracker

        cfg = _default_cost_config(cap_usd=10.0, warn_pct=0.80)
        tracker = CostTracker(cfg)

        with patch("openxagent.observability.cost.logger") as mock_logger:
            # 7.99 → below threshold
            tracker.record_call("t1", "writer", 7.99)
            mock_logger.warning.assert_not_called()

            # 8.00 → exactly at threshold
            tracker.record_call("t1", "writer", 0.01)
            mock_logger.warning.assert_called_once()


class TestGlobalPersistentBudgetCap:
    """Iron-clad $5.00 global budget guard persisted to SQLite across restarts."""

    def test_global_five_dollar_cap_blocks_across_threads_and_restarts(
        self, tmp_path: object, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        from pathlib import Path

        from openxagent.models.errors import BudgetExceededError
        from openxagent.observability.cost import CostTracker

        # Default persistent global cap stays $5.00 even if legacy per-run cap is $20.00.
        monkeypatch.setenv("OPENXAGENT_COST_CAP_USD", "20.0")
        monkeypatch.delenv("OPENXAGENT_GLOBAL_COST_CAP_USD", raising=False)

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

        # Simulate process restart with a fresh CostTracker pointing at the same DB.
        t2 = CostTracker(db_path=db)
        assert t2.get_global_spend() == pytest.approx(4.75)

        with pytest.raises(BudgetExceededError) as exc_info:
            t2.check_budget("thread-3", estimated_usd=0.30)
        assert exc_info.value.envelope.code == "budget.exceeded"
        assert exc_info.value.envelope.retryable is False

        with pytest.raises(ValueError, match="non-negative"):
            t2.record_call("thread-3", "writer", -1.0)

        calls = t2.list_calls()
        assert len(calls) == 2
        assert calls[0]["modality"] == "image"
        summary = t2.get_global_summary()
        assert summary["by_modality"]["text"] == pytest.approx(3.25)
        assert summary["by_modality"]["image"] == pytest.approx(1.50)

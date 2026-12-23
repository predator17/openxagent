"""Unit tests for D10/D11 runtime persistent cap setters on CostTracker."""

from __future__ import annotations

from typing import TYPE_CHECKING

import pytest

from openxagent.models.errors import BudgetExceededError
from openxagent.observability.cost import CostTracker

if TYPE_CHECKING:
    from pathlib import Path


@pytest.fixture(autouse=True)
def _isolate_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("OPENXAGENT_GLOBAL_COST_CAP_USD", raising=False)
    monkeypatch.delenv("OPENXAGENT_COST_CAP_USD", raising=False)
    monkeypatch.delenv("PRED17_GLOBAL_COST_CAP_USD", raising=False)
    monkeypatch.delenv("PRED17_COST_CAP_USD", raising=False)


class TestPersistentCapSetters:
    """Verify set_global_cap, set_thread_cap, get_thread_cap, and SQLite persistence."""

    def test_set_global_cap_persists_across_restarts_and_unblocks_budget(
        self, tmp_path: Path
    ) -> None:
        db = tmp_path / "ledger.sqlite"
        t1 = CostTracker(db_path=db)
        assert t1.get_global_cap() == pytest.approx(5.0)

        # Spend $5.10 -> exceeds initial $5.00 cap.
        with pytest.raises(BudgetExceededError):
            t1.record_call("thread-a", "writer", 5.10)
        with pytest.raises(BudgetExceededError):
            t1.check_budget("thread-a")

        # Raise global cap and thread cap at runtime -> unblocks immediately.
        assert t1.set_global_cap(25.0) == pytest.approx(25.0)
        assert t1.set_thread_cap("thread-a", 15.0) == pytest.approx(15.0)
        t1.check_budget("thread-a")

        # Restart with global_cap_usd=None -> honors persisted $25.00 and thread cap $15.00.
        t2 = CostTracker(db_path=db)
        assert t2.get_global_cap() == pytest.approx(25.0)
        assert t2.get_thread_cap("thread-a") == pytest.approx(15.0)
        t2.check_budget("thread-a")

        # Restart with default explicit global_cap_usd=5.0 -> keeps max(5.0, 25.0) == 25.0.
        t3 = CostTracker(db_path=db, global_cap_usd=5.0)
        assert t3.get_global_cap() == pytest.approx(25.0)

        # Restart with higher explicit global_cap_usd=50.0 -> takes max(50.0, 25.0) == 50.0.
        t4 = CostTracker(db_path=db, global_cap_usd=50.0)
        assert t4.get_global_cap() == pytest.approx(50.0)

    def test_per_thread_cap_enforced_independently_under_global_cap(self, tmp_path: Path) -> None:
        db = tmp_path / "ledger.sqlite"
        tracker = CostTracker(db_path=db, global_cap_usd=25.0)
        assert tracker.set_thread_cap("t-small", 2.0) == pytest.approx(2.0)
        assert tracker.set_thread_cap("t-large", 10.0) == pytest.approx(10.0)
        assert tracker.get_thread_cap("t-small") == pytest.approx(2.0)
        assert tracker.get_thread_cap("t-large") == pytest.approx(10.0)
        assert tracker.get_thread_cap("t-default") == pytest.approx(5.0)

        # Pre-call summary reflects custom cap.
        assert tracker.get_summary("t-small")["cap_usd"] == pytest.approx(2.0)

        # t-small hits its $2.00 cap while t-large stays clear.
        with pytest.raises(BudgetExceededError):
            tracker.record_call("t-small", "writer", 2.10)
        tracker.check_budget("t-large", estimated_usd=5.0)

        # Raising t-small's cap to $6.00 unblocks it and persists across restart.
        assert tracker.set_thread_cap("t-small", 6.0) == pytest.approx(6.0)
        tracker.check_budget("t-small")

        restarted = CostTracker(db_path=db)
        assert restarted.get_thread_cap("t-small") == pytest.approx(6.0)
        restarted.check_budget("t-small")

    def test_in_memory_cap_setters_and_invalid_values(self) -> None:
        tracker = CostTracker()
        assert tracker.set_global_cap(12.5) == pytest.approx(12.5)
        assert tracker.get_global_cap() == pytest.approx(12.5)
        assert tracker.set_thread_cap("t1", 8.0) == pytest.approx(8.0)
        assert tracker.get_thread_cap("t1") == pytest.approx(8.0)

        for bad in (0.0, -5.0, float("nan"), float("inf"), True):
            with pytest.raises(ValueError, match="positive"):
                tracker.set_global_cap(bad)
            with pytest.raises(ValueError, match="positive"):
                tracker.set_thread_cap("t1", bad)

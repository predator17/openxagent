"""Performance & load tests (TASK-046).

Verifies NFR budgets from config/perf-budgets-v1.0.yaml. Uses frozen LLM
(mocked, sub-second) — budgets are smoke guards, not real latency benchmarks.

References:
    - PRD §NFRs
    - Doc #9 §15 (Layer 9 Performance)
    - Doc #13 §10 (Latency & Throughput Telemetry)
"""

from __future__ import annotations

from pathlib import Path
import time
from typing import Any, cast

import yaml

REPO_ROOT = Path(__file__).resolve().parents[2]
BUDGETS_PATH = REPO_ROOT / "config" / "perf-budgets-v1.0.yaml"


def _load_budgets() -> dict[str, Any]:
    raw = yaml.safe_load(BUDGETS_PATH.read_text(encoding="utf-8"))
    return cast("dict[str, Any]", raw["budgets"])


class TestPerfBudgets:
    """Budget thresholds are correctly configured."""

    def test_full_cycle_budget_45min(self) -> None:
        b = _load_budgets()
        assert b["full_cycle_p50_max_seconds"] == 2700  # 45 min

    def test_no_video_budget_12min(self) -> None:
        b = _load_budgets()
        assert b["no_video_p50_max_seconds"] == 720  # 12 min

    def test_supervisor_decision_budget_200ms(self) -> None:
        b = _load_budgets()
        assert b["supervisor_decision_p95_max_ms"] == 200

    def test_concurrent_sessions_5(self) -> None:
        b = _load_budgets()
        assert b["concurrent_sessions"] == 5

    def test_pieces_per_day_20(self) -> None:
        b = _load_budgets()
        assert b["pieces_per_day"] == 20


class TestSupervisorDecisionLatency:
    """Supervisor decision p95 <= 200ms (deterministic rule path)."""

    def test_rule_engine_eval_under_200ms(self) -> None:
        """The rule engine evaluates in <200ms (deterministic path, no LLM)."""
        from pred17ator.agents._rule_engine import _RuleEngine

        routing_yaml = REPO_ROOT / "config" / "routing-v1.0.yaml"
        engine = _RuleEngine(routing_yaml)
        state = {
            "has_draft": True,
            "research_complete": True,
            "safety_approved": False,
            "safety_checked": True,
            "human_approved": False,
            "published": False,
            "topic_selected": True,
            "trends_scanned": True,
            "editor_iterations": 0,
            "editor_critic_limit": 3,
            "critic_score": 70,
            "critic_spearman_min": 88,
            "last_node": "critic",
            "delta_critic_pct": 10.0,
            "critic_has_run": True,
            "last_feedback_revise": False,
            "human_editor_iterations": 0,
            "human_editor_limit": 5,
        }
        start = time.monotonic()
        for _ in range(100):
            engine.evaluate(state)
        elapsed = (time.monotonic() - start) / 100 * 1000  # ms per call
        assert elapsed < 200, f"supervisor rule evaluation {elapsed:.1f}ms > 200ms budget"

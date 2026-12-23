"""Integration tests for Supervisor + CostTracker cost cap enforcement.

Verifies that CostTracker integrates correctly with the Supervisor agent,
affecting routing decisions when budget thresholds are reached.

References:
    - TASK-025
    - PRD NFRs ($20 cap)
    - HLD §7 (Supervisor routing)
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from openxagent.agents._rule_engine import _RuleEngine
from openxagent.agents.supervisor import Supervisor
from openxagent.config.models import CostConfig
from openxagent.graph.state import DEFAULT_ITERATION_COUNT, GraphState
from openxagent.models.errors import BudgetExceededError

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

REPO_ROOT = Path(__file__).resolve().parent
for _ in range(20):
    if (REPO_ROOT / ".git").exists():
        break
    REPO_ROOT = REPO_ROOT.parent
else:
    msg = "Could not find repo root"
    raise RuntimeError(msg)

ROUTING_YAML = REPO_ROOT / "config" / "routing-v1.0.yaml"


def _make_state(**overrides: Any) -> GraphState:
    """Build a minimal GraphState with defaults."""
    state: GraphState = {
        "messages": [],
        "user_demand": None,
        "topic_proposal": None,
        "research_brief": None,
        "current_draft": None,
        "visual_assets": None,
        "safety_report": None,
        "critic_history": [],
        "feedback_history": [],
        "routing_decision": None,
        "iteration_count": dict(DEFAULT_ITERATION_COUNT),
    }
    state.update(overrides)  # type: ignore[typeddict-item]
    return state


@pytest.fixture(autouse=True)
def _isolate_budget_env(monkeypatch: pytest.MonkeyPatch) -> None:
    """Isolate Supervisor cost-cap integration tests from .env global caps."""
    monkeypatch.delenv("OPENXAGENT_GLOBAL_COST_CAP_USD", raising=False)
    monkeypatch.delenv("OPENXAGENT_COST_CAP_USD", raising=False)
    monkeypatch.delenv("PRED17_GLOBAL_COST_CAP_USD", raising=False)
    monkeypatch.delenv("PRED17_COST_CAP_USD", raising=False)


def _cost_config(
    *,
    cap_usd: float = 20.0,
    warn_pct: float = 0.80,
) -> CostConfig:
    """Build CostConfig for integration tests."""
    return CostConfig(
        per_run_cap_usd=cap_usd,
        warn_pct=warn_pct,
        expected_per_run_min_usd=0.50,
        expected_per_run_max_usd=5.00,
    )


# ---------------------------------------------------------------------------
# Integration tests
# ---------------------------------------------------------------------------


class TestCostCapIntegration:
    """Supervisor + CostTracker integration tests."""

    @pytest.mark.asyncio
    async def test_supervisor_integration_cost_accumulates(self) -> None:
        """CostTracker records cost and supervisor routes to human at cap."""
        from openxagent.observability.cost import CostTracker

        cfg = _cost_config(cap_usd=20.0)
        tracker = CostTracker(cfg)

        # Accumulate cost to exactly the cap. Audit F-15: record_call now
        # records the overage then raises (BudgetExceededError); the snapshot
        # is preserved, so the Supervisor still sees the at-cap total and
        # applies its defense-in-depth redirect to human.
        with pytest.raises(BudgetExceededError):
            tracker.record_call("t1", "writer", 20.0)

        sup = Supervisor(
            rule_engine=_RuleEngine(ROUTING_YAML),
            gateway=None,
            default_max_iterations=50,
            cost_tracker=tracker,
            thread_id="t1",
        )

        state = _make_state()
        result = await sup(state)
        rd = result["routing_decision"]

        # Should route to human since tracker reports over cap
        assert rd.next_node == "human"

    @pytest.mark.asyncio
    async def test_supervisor_under_cap_normal_routing(self) -> None:
        """Supervisor routes normally when CostTracker reports under cap."""
        from openxagent.observability.cost import CostTracker

        cfg = _cost_config(cap_usd=20.0)
        tracker = CostTracker(cfg)

        # Only $5 spent — well under cap
        tracker.record_call("t2", "writer", 5.0)

        sup = Supervisor(
            rule_engine=_RuleEngine(ROUTING_YAML),
            gateway=None,
            default_max_iterations=50,
            cost_tracker=tracker,
            thread_id="t2",
        )

        state = _make_state()
        result = await sup(state)
        rd = result["routing_decision"]

        # Should NOT route to human
        assert rd.next_node != "human"

    @pytest.mark.asyncio
    async def test_supervisor_backward_compat_without_cost_tracker(
        self,
    ) -> None:
        """Supervisor works normally when cost_tracker is None (backward compat)."""
        sup = Supervisor(
            rule_engine=_RuleEngine(ROUTING_YAML),
            gateway=None,
            default_max_iterations=50,
            cost_cap_usd=20.0,
        )

        state = _make_state()
        result = await sup(state)
        rd = result["routing_decision"]

        # Normal routing, no crash
        assert rd.next_node in {
            "scout",
            "topic",
            "researcher",
            "writer",
            "visual",
            "editor",
            "critic",
            "safety",
            "publisher",
            "analyst",
            "human",
            "end",
        }

    @pytest.mark.asyncio
    async def test_supervisor_over_cap_routes_to_human(self) -> None:
        """Supervisor routes to human without crash when cost exceeds cap.

        Regression test: ``RoutingDecision._cost_within_cap`` used to
        raise ``ValueError`` before ``_enforce_cost_cap`` could redirect.
        The ``_safe_cost_pair()`` helper clamps the reported cost so
        the model constructs successfully even when the tracker reports
        over-budget.
        """
        from openxagent.observability.cost import CostTracker

        cfg = _cost_config(cap_usd=20.0)
        tracker = CostTracker(cfg)

        # Accumulate cost *over* the cap ($25 > $20). Audit F-15: the call
        # records then raises; the preserved over-cap snapshot drives the
        # Supervisor redirect below.
        with pytest.raises(BudgetExceededError):
            tracker.record_call("t3", "writer", 25.0)

        sup = Supervisor(
            rule_engine=_RuleEngine(ROUTING_YAML),
            gateway=None,
            default_max_iterations=50,
            cost_tracker=tracker,
            thread_id="t3",
        )

        state = _make_state()
        result = await sup(state)
        rd = result["routing_decision"]

        # Must route to human, not crash with ValueError
        assert rd.next_node == "human"

    @pytest.mark.asyncio
    async def test_supervisor_over_cap_preserves_routing_fields(self) -> None:
        """After over-cap redirect, routing fields are well-formed.

        Verifies that ``cost_so_far_usd <= cost_cap_usd`` in the
        ``RoutingDecision`` (clamped by ``_safe_cost_pair``) and
        that ``next_node`` is ``"human"``.
        """
        from openxagent.observability.cost import CostTracker

        cfg = _cost_config(cap_usd=20.0)
        tracker = CostTracker(cfg)

        # $25 > $20 cap. Audit F-15: the second call crosses the cap and
        # raises after recording; the preserved snapshot drives the redirect.
        tracker.record_call("t4", "writer", 15.0)
        with pytest.raises(BudgetExceededError):
            tracker.record_call("t4", "critic", 10.0)

        sup = Supervisor(
            rule_engine=_RuleEngine(ROUTING_YAML),
            gateway=None,
            default_max_iterations=50,
            cost_tracker=tracker,
            thread_id="t4",
        )

        state = _make_state()
        result = await sup(state)
        rd = result["routing_decision"]

        # Routing fields must be valid
        assert rd.next_node == "human"
        assert rd.cost_so_far_usd <= rd.cost_cap_usd
        assert rd.cost_cap_usd == 20.0
        # The reason should mention cost cap exceeded
        assert "cost cap exceeded" in rd.reason.lower()

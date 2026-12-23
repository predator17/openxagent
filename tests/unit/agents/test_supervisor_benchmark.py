"""Latency benchmark tests for Supervisor deterministic routing.

References:
    - TASK-013 acceptance criterion (g): p95 < 200ms over 1,000 calls
    - PRD NFR: Supervisor decision latency <= 200ms p95
"""

from __future__ import annotations

from pathlib import Path
import statistics
import time
from typing import Any
from unittest.mock import MagicMock

import pytest

from openxagent.agents._rule_engine import _RuleEngine
from openxagent.agents.supervisor import Supervisor
from openxagent.graph.state import DEFAULT_ITERATION_COUNT, GraphState

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _find_repo_root() -> Path:
    """Walk upward from this file to find the repo root."""
    current = Path(__file__).resolve().parent
    for _ in range(20):
        if (current / ".git").exists():
            return current
        current = current.parent
    msg = "Could not find repo root"
    raise RuntimeError(msg)


REPO_ROOT = _find_repo_root()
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


# ---------------------------------------------------------------------------
# Benchmark: p95 latency < 200ms
# ---------------------------------------------------------------------------


class TestSupervisorBenchmark:
    """Verify Supervisor deterministic routing latency."""

    @pytest.mark.asyncio
    async def test_p95_latency_under_200ms(self) -> None:
        """p95 routing decision latency < 200ms over 1,000 calls."""
        engine = _RuleEngine(ROUTING_YAML)
        sup = Supervisor(
            rule_engine=engine,
            gateway=None,
            default_max_iterations=50,
            cost_cap_usd=20.0,
        )
        state = _make_state(
            research_brief=MagicMock(),
            messages=[MagicMock()],
        )

        latencies_ms: list[float] = []
        num_calls = 1_000

        for _ in range(num_calls):
            start = time.perf_counter()
            await sup(state)
            elapsed = (time.perf_counter() - start) * 1000
            latencies_ms.append(elapsed)

        p50 = statistics.median(latencies_ms)
        p95 = sorted(latencies_ms)[int(0.95 * num_calls)]
        p99 = sorted(latencies_ms)[int(0.99 * num_calls)]

        msg = f"p95 latency {p95:.2f}ms exceeds 200ms (p50={p50:.2f}ms, p99={p99:.2f}ms)"
        assert p95 < 200.0, msg

    def test_rule_engine_evaluate_latency(self) -> None:
        """Rule engine evaluate latency < 1ms per call."""
        engine = _RuleEngine(ROUTING_YAML)
        state = {
            "has_draft": False,
            "research_complete": True,
            "safety_approved": False,
            "safety_checked": True,
            "human_approved": False,
            "published": False,
            "topic_selected": True,
            "trends_scanned": True,
            "editor_iterations": 0,
            "editor_critic_limit": 3,
            "critic_score": 0,
            "critic_spearman_min": 88,
        }

        num_calls = 10_000
        start = time.perf_counter()
        for _ in range(num_calls):
            engine.evaluate(state)
        elapsed_ms = (time.perf_counter() - start) / num_calls * 1000

        assert elapsed_ms < 1.0, f"Avg evaluate latency {elapsed_ms:.4f}ms exceeds 1ms"

    @pytest.mark.asyncio
    async def test_consistent_routing_over_1000_calls(self) -> None:
        """Same state produces identical routing over 1,000 calls."""
        engine = _RuleEngine(ROUTING_YAML)
        sup = Supervisor(
            rule_engine=engine,
            gateway=None,
            default_max_iterations=50,
            cost_cap_usd=20.0,
        )
        state = _make_state(
            research_brief=MagicMock(),
            messages=[MagicMock()],
        )

        results: list[str] = []
        for _ in range(1_000):
            result = await sup(state)
            rd = result["routing_decision"]
            results.append(rd.next_node)

        assert len(set(results)) == 1, f"Routing was not deterministic: {set(results)}"

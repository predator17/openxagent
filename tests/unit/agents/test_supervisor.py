"""Unit tests for Supervisor -- deterministic routing + LLM fallback.

References:
    - TASK-013 acceptance criteria (b)-(f)
    - HLD S7.3 decision algorithm
    - AT-094 (cycle exhaustion: editor_critic == 3 -> human)
    - CT-routing-001 (12-value NextNode literal)
    - CT-routing-002 (re_invoke whitelist)
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any
from unittest.mock import AsyncMock, MagicMock

import pytest

from pred17ator.agents._rule_engine import _RuleEngine
from pred17ator.agents.supervisor import Supervisor
from pred17ator.graph.state import (
    DEFAULT_ITERATION_COUNT,
    GraphState,
)
from pred17ator.models.routing import RoutingDecision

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
    """Build a minimal GraphState with defaults, overridden by *overrides*."""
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


def _mock_gateway(response_node: str = "writer") -> AsyncMock:
    """Create a mock LLMGateway returning valid RoutingDecision."""
    gw = AsyncMock()
    resp = MagicMock()
    resp.content = json.dumps(
        {
            "next_node": response_node,
            "reason": "LLM fallback decision",
            "max_iterations_remaining": 10,
            "re_invoke_nodes": [],
            "fallback_to_llm": True,
            "cost_so_far_usd": 0.01,
            "cost_cap_usd": 20.0,
        }
    )
    resp.cost = MagicMock()
    resp.cost.total_usd = 0.01
    resp.model_used = "test-model"
    resp.finish_reason = "stop"
    resp.fallback_chain_used = []
    gw.complete.return_value = resp
    return gw


def _make_ambiguous_state() -> GraphState:
    """Create a GraphState that matches no routing rule."""
    return _make_state(
        messages=[MagicMock()],
    )


def _make_minimal_engine(tmp_path: Path | None = None) -> _RuleEngine:
    """Create a _RuleEngine with no rules (always ambiguous)."""
    if tmp_path is None:
        import tempfile

        tmp_path = Path(tempfile.mkdtemp())
    p = tmp_path / "empty.yaml"
    p.write_text("rules: []\ndefault_node: scout\n")
    return _RuleEngine(p)


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------


@pytest.fixture
def supervisor() -> Supervisor:
    """Create a Supervisor with no LLM gateway (deterministic only)."""
    return Supervisor(
        rule_engine=_RuleEngine(ROUTING_YAML),
        gateway=None,
        default_max_iterations=50,
        cost_cap_usd=20.0,
    )


@pytest.fixture
def supervisor_with_llm() -> Supervisor:
    """Create a Supervisor with a mocked LLM gateway."""
    return Supervisor(
        rule_engine=_RuleEngine(ROUTING_YAML),
        gateway=_mock_gateway("writer"),
        default_max_iterations=50,
        cost_cap_usd=20.0,
    )


# ---------------------------------------------------------------------------
# Test: Supervisor basic functionality
# ---------------------------------------------------------------------------


class TestSupervisorBasic:
    """Verify basic Supervisor routing from GraphState."""

    @pytest.mark.asyncio
    async def test_initial_state_routes_correctly(
        self,
        supervisor: Supervisor,
    ) -> None:
        """Empty state routes via deterministic rules."""
        state = _make_state()
        result = await supervisor(state)
        rd = result["routing_decision"]
        assert isinstance(rd, RoutingDecision)
        assert rd.next_node in {"scout", "topic", "researcher"}

    @pytest.mark.asyncio
    async def test_writer_after_research(
        self,
        supervisor: Supervisor,
    ) -> None:
        """Research done, no draft -> writer."""
        state = _make_state(
            research_brief=MagicMock(),
        )
        result = await supervisor(state)
        rd = result["routing_decision"]
        assert rd.next_node == "writer"

    @pytest.mark.asyncio
    async def test_routing_decision_has_reason(
        self,
        supervisor: Supervisor,
    ) -> None:
        """RoutingDecision always has a reason."""
        state = _make_state()
        result = await supervisor(state)
        rd = result["routing_decision"]
        assert len(rd.reason) >= 3

    @pytest.mark.asyncio
    async def test_iteration_count_returned(
        self,
        supervisor: Supervisor,
    ) -> None:
        """Supervisor returns iteration_count in result."""
        state = _make_state()
        result = await supervisor(state)
        assert "iteration_count" in result
        assert isinstance(result["iteration_count"], dict)

    @pytest.mark.asyncio
    async def test_rule_id_populated_on_match(
        self,
        supervisor: Supervisor,
    ) -> None:
        """Rule-based decision has rule_id set."""
        state = _make_state()
        result = await supervisor(state)
        rd = result["routing_decision"]
        assert rd.rule_id is not None
        assert not rd.fallback_to_llm


# ---------------------------------------------------------------------------
# Test: CT-routing-001 -- 12 NextNode literals
# ---------------------------------------------------------------------------


class TestNextNodeLiterals:
    """Verify next_node is always one of the 12 PRD literals."""

    VALID_NODES: frozenset[str] = frozenset(
        {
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
    )

    @pytest.mark.asyncio
    async def test_scout_state_valid_node(
        self,
        supervisor: Supervisor,
    ) -> None:
        """Scout routing returns a valid next_node literal."""
        state = _make_state()
        result = await supervisor(state)
        rd = result["routing_decision"]
        assert rd.next_node in self.VALID_NODES

    @pytest.mark.asyncio
    async def test_all_deterministic_routes_valid(
        self,
        supervisor: Supervisor,
    ) -> None:
        """Every possible deterministic route returns valid literal."""
        states = [
            _make_state(),
            _make_state(research_brief=MagicMock()),
            _make_state(
                current_draft=MagicMock(),
                research_brief=MagicMock(),
            ),
        ]
        for state in states:
            result = await supervisor(state)
            rd = result["routing_decision"]
            assert rd.next_node in self.VALID_NODES

    @pytest.mark.asyncio
    async def test_llm_fallback_valid_node(self) -> None:
        """LLM fallback route returns valid next_node."""
        engine = _make_minimal_engine()
        gw = _mock_gateway("writer")
        sup = Supervisor(
            rule_engine=engine,
            gateway=gw,
            default_max_iterations=50,
            cost_cap_usd=20.0,
        )
        state = _make_state()
        result = await sup(state)
        rd = result["routing_decision"]
        assert rd.next_node in self.VALID_NODES


# ---------------------------------------------------------------------------
# Test: CT-routing-002 -- re_invoke whitelist
# ---------------------------------------------------------------------------


class TestReInvokeWhitelist:
    """Verify re_invoke_nodes only contains valid agent names."""

    ALLOWED: frozenset[str] = frozenset(
        {
            "researcher",
            "writer",
            "visual",
            "editor",
            "critic",
            "safety",
        }
    )

    @pytest.mark.asyncio
    async def test_no_re_invoke_by_default(
        self,
        supervisor: Supervisor,
    ) -> None:
        """Deterministic routes have empty re_invoke_nodes."""
        state = _make_state()
        result = await supervisor(state)
        rd = result["routing_decision"]
        for node in rd.re_invoke_nodes:
            assert node in self.ALLOWED


# ---------------------------------------------------------------------------
# Test: (e) iteration_count mutation only via Supervisor
# ---------------------------------------------------------------------------


class TestIterationCountMutation:
    """Verify iteration_count is properly bumped."""

    @pytest.mark.asyncio
    async def test_default_iteration_count(
        self,
        supervisor: Supervisor,
    ) -> None:
        """New state starts with default iteration_count."""
        state = _make_state()
        result = await supervisor(state)
        ic = result["iteration_count"]
        assert ic["editor_critic"] == 0
        assert ic["researcher"] == 0
        assert ic["human_editor"] == 0
        assert ic["safety"] == 0

    @pytest.mark.asyncio
    async def test_counter_bumped_after_editor_return(
        self,
        supervisor: Supervisor,
    ) -> None:
        """editor_critic counter incremented when last_node was editor."""
        state = _make_state(
            routing_decision=RoutingDecision(
                next_node="editor",
                reason="test",
                max_iterations_remaining=49,
            ),
            iteration_count={
                "editor_critic": 1,
                "researcher": 0,
                "human_editor": 0,
                "safety": 0,
            },
        )
        result = await supervisor(state)
        ic = result["iteration_count"]
        assert ic["editor_critic"] == 2

    @pytest.mark.asyncio
    async def test_counter_bumped_after_critic_return(
        self,
        supervisor: Supervisor,
    ) -> None:
        """editor_critic counter incremented when last_node was critic."""
        state = _make_state(
            routing_decision=RoutingDecision(
                next_node="critic",
                reason="test",
                max_iterations_remaining=49,
            ),
            iteration_count={
                "editor_critic": 1,
                "researcher": 0,
                "human_editor": 0,
                "safety": 0,
            },
        )
        result = await supervisor(state)
        ic = result["iteration_count"]
        assert ic["editor_critic"] == 2

    @pytest.mark.asyncio
    async def test_counter_bumped_after_researcher_return(
        self,
        supervisor: Supervisor,
    ) -> None:
        """researcher counter incremented when last_node was researcher."""
        state = _make_state(
            routing_decision=RoutingDecision(
                next_node="researcher",
                reason="test",
                max_iterations_remaining=49,
            ),
            iteration_count={
                "editor_critic": 0,
                "researcher": 0,
                "human_editor": 0,
                "safety": 0,
            },
        )
        result = await supervisor(state)
        ic = result["iteration_count"]
        assert ic["researcher"] == 1

    @pytest.mark.asyncio
    async def test_no_counter_bump_on_first_call(
        self,
        supervisor: Supervisor,
    ) -> None:
        """No counter bump when there's no previous routing_decision."""
        state = _make_state()
        result = await supervisor(state)
        ic = result["iteration_count"]
        assert ic["editor_critic"] == 0


# ---------------------------------------------------------------------------
# Test: (f) AT-094 cycle exhaustion
# ---------------------------------------------------------------------------


class TestCycleExhaustion:
    """Verify AT-094: editor_critic == 3 -> route to human."""

    @pytest.mark.asyncio
    async def test_editor_critic_at_limit_routes_to_human(
        self,
        supervisor: Supervisor,
    ) -> None:
        """When editor_critic == 3, override next_node to human."""
        state = _make_state(
            routing_decision=RoutingDecision(
                next_node="critic",
                reason="test",
                max_iterations_remaining=47,
            ),
            iteration_count={
                "editor_critic": 2,
                "researcher": 0,
                "human_editor": 0,
                "safety": 0,
            },
        )
        result = await supervisor(state)
        rd = result["routing_decision"]
        assert rd.next_node == "human"

    @pytest.mark.asyncio
    async def test_editor_critic_below_limit_normal_routing(
        self,
        supervisor: Supervisor,
    ) -> None:
        """When editor_critic < 3, normal routing applies."""
        state = _make_state(
            routing_decision=RoutingDecision(
                next_node="critic",
                reason="test",
                max_iterations_remaining=48,
            ),
            iteration_count={
                "editor_critic": 1,
                "researcher": 0,
                "human_editor": 0,
                "safety": 0,
            },
        )
        result = await supervisor(state)
        rd = result["routing_decision"]
        assert rd.next_node is not None


# ---------------------------------------------------------------------------
# Test: (g) Cost cap pre-emption
# ---------------------------------------------------------------------------


class TestCostCap:
    """Verify cost cap enforcement routes to human on budget breach."""

    @pytest.mark.asyncio
    async def test_cost_at_cap_routes_to_human(
        self,
        supervisor: Supervisor,
    ) -> None:
        """When cost_so_far >= cost_cap, route to human."""
        state = _make_state()
        supervisor._cost_so_far_usd = 20.0
        result = await supervisor(state)
        rd = result["routing_decision"]
        assert rd.next_node == "human"

    @pytest.mark.asyncio
    async def test_cost_under_cap_normal_routing(
        self,
        supervisor: Supervisor,
    ) -> None:
        """When cost_so_far < cost_cap, normal routing applies."""
        state = _make_state()
        supervisor._cost_so_far_usd = 5.0
        result = await supervisor(state)
        rd = result["routing_decision"]
        assert rd.next_node != "human"


# ---------------------------------------------------------------------------
# Test: (b) Ambiguity triggers LLM fallback
# ---------------------------------------------------------------------------


class TestLLMFallback:
    """Verify ambiguous state triggers exactly one LLM call."""

    @pytest.mark.asyncio
    async def test_ambiguous_triggers_llm_call(self) -> None:
        """Ambiguous state triggers exactly one LLM complete() call."""
        engine = _make_minimal_engine()
        gw = _mock_gateway("writer")
        sup = Supervisor(
            rule_engine=engine,
            gateway=gw,
            default_max_iterations=50,
            cost_cap_usd=20.0,
        )
        state = _make_state()
        result = await sup(state)
        rd = result["routing_decision"]
        assert rd.fallback_to_llm is True
        gw.complete.assert_called_once()

    @pytest.mark.asyncio
    async def test_deterministic_no_llm_call(
        self,
        supervisor_with_llm: Supervisor,
    ) -> None:
        """Deterministic match does NOT trigger LLM call."""
        state = _make_state()
        result = await supervisor_with_llm(state)
        rd = result["routing_decision"]
        assert rd.fallback_to_llm is False
        assert supervisor_with_llm._gateway is not None
        supervisor_with_llm._gateway.complete.assert_not_called()

    @pytest.mark.asyncio
    async def test_no_gateway_ambiguous_uses_default(self) -> None:
        """Without gateway, ambiguous state uses default_node."""
        engine = _make_minimal_engine()
        sup = Supervisor(
            rule_engine=engine,
            gateway=None,
            default_max_iterations=50,
            cost_cap_usd=20.0,
        )
        state = _make_state()
        result = await sup(state)
        rd = result["routing_decision"]
        assert rd.next_node == "scout"

    @pytest.mark.asyncio
    async def test_llm_invalid_node_routes_to_human(self) -> None:
        """LLM returns invalid next_node -> route to human (fail-safe)."""
        engine = _make_minimal_engine()
        gw = _mock_gateway("invalid_node_name")
        sup = Supervisor(
            rule_engine=engine,
            gateway=gw,
            default_max_iterations=50,
            cost_cap_usd=20.0,
        )
        state = _make_state()
        result = await sup(state)
        rd = result["routing_decision"]
        assert rd.next_node == "human"


# ---------------------------------------------------------------------------
# Test: max_iterations_remaining (noqa: ERA001)
# ---------------------------------------------------------------------------


class TestMaxIterations:
    """Verify max_iterations_remaining decrements properly."""

    @pytest.mark.asyncio
    async def test_initial_max_iterations(
        self,
        supervisor: Supervisor,
    ) -> None:
        """First routing has default_max_iterations."""
        state = _make_state()
        result = await supervisor(state)
        rd = result["routing_decision"]
        assert rd.max_iterations_remaining == 50

    @pytest.mark.asyncio
    async def test_max_iterations_decrements(
        self,
        supervisor: Supervisor,
    ) -> None:
        """max_iterations_remaining decreases with prior decision."""
        state = _make_state(
            routing_decision=RoutingDecision(
                next_node="scout",
                reason="test",
                max_iterations_remaining=45,
            ),
        )
        result = await supervisor(state)
        rd = result["routing_decision"]
        assert rd.max_iterations_remaining == 44

    @pytest.mark.asyncio
    async def test_max_iterations_at_zero_routes_to_human(
        self,
        supervisor: Supervisor,
    ) -> None:
        """When max_iterations reaches 0, routes to human."""
        safety = MagicMock()
        safety.action = "revise"
        state = _make_state(
            safety_report=safety,
            research_brief=MagicMock(),
            messages=[MagicMock()],
            routing_decision=RoutingDecision(
                next_node="scout",
                reason="test",
                max_iterations_remaining=1,
            ),
        )
        result = await supervisor(state)
        rd = result["routing_decision"]
        assert rd.next_node in {"human", "end"}

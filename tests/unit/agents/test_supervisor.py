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
from typing import TYPE_CHECKING, Any
from unittest.mock import AsyncMock, MagicMock

import pytest

from pred17ator.agents._rule_engine import _RuleEngine
from pred17ator.agents.supervisor import Supervisor
from pred17ator.graph.cycle_bounds import derive_last_best_draft
from pred17ator.graph.state import (
    DEFAULT_ITERATION_COUNT,
    GraphState,
)
from pred17ator.models.routing import RoutingDecision

if TYPE_CHECKING:
    from pred17ator.models.base import NextNode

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
            "topic_checkpoint",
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
    async def test_counter_not_bumped_after_critic_return(
        self,
        supervisor: Supervisor,
    ) -> None:
        """Audit C-04: only editor (not critic) bumps editor_critic so 3 real edits run."""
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
        assert ic["editor_critic"] == 1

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
        """When editor_critic == 3 and critic scored below 85, route to human."""
        low_critic = MagicMock(overall_score=72.0, re_invoke_researcher=False)
        state = _make_state(
            current_draft=MagicMock(),
            critic_history=[low_critic],
            routing_decision=RoutingDecision(
                next_node="critic",
                reason="test",
                max_iterations_remaining=47,
            ),
            iteration_count={
                "editor_critic": 3,
                "researcher": 0,
                "human_editor": 0,
                "safety": 0,
            },
        )
        result = await supervisor(state)
        rd = result["routing_decision"]
        assert rd.next_node == "human"

    @pytest.mark.asyncio
    async def test_repeated_non_cycle_failure_guard_h05(
        self,
        supervisor: Supervisor,
    ) -> None:
        """Audit H-05: repeated writer failure redirects to human instead of 50-hop loop."""
        state = _make_state(
            research_brief=MagicMock(),
            routing_decision=RoutingDecision(
                next_node="writer",
                reason="previous writer attempt",
                max_iterations_remaining=40,
            ),
            iteration_count={
                **DEFAULT_ITERATION_COUNT,
                "_fail_writer": 1,
            },
        )
        result = await supervisor(state)
        assert result["routing_decision"].next_node == "human"
        assert "failed 2 consecutive times" in result["routing_decision"].reason

    @pytest.mark.asyncio
    async def test_repeated_critic_failure_breaks_livelock(
        self,
        supervisor: Supervisor,
    ) -> None:
        """Consecutive critic failures without progress redirect to human after 2 attempts."""
        base_state = _make_state(
            current_draft=MagicMock(),
            critic_history=[],
            routing_decision=RoutingDecision(
                next_node="critic",
                reason="Draft not yet evaluated -> run quality critic",
                max_iterations_remaining=45,
            ),
        )
        # Failure #1: allows one retry and records _fail_critic == 1
        step1 = await supervisor(base_state)
        assert step1["routing_decision"].next_node == "critic"
        assert step1["iteration_count"]["_fail_critic"] == 1

        # Failure #2 (critic_history still empty): breaks livelock -> human
        state2 = _make_state(
            current_draft=base_state["current_draft"],
            critic_history=[],
            routing_decision=step1["routing_decision"],
            iteration_count=step1["iteration_count"],
        )
        step2 = await supervisor(state2)
        assert step2["routing_decision"].next_node == "human"
        assert step2["iteration_count"]["_fail_critic"] == 2
        assert "failed 2 consecutive times" in step2["routing_decision"].reason

    @pytest.mark.parametrize(
        ("node", "expected_target"),
        [
            ("scout", "human"),
            ("topic", "human"),
            ("researcher", "human"),
            ("writer", "human"),
            ("visual", "human"),
            ("editor", "human"),
            ("critic", "human"),
            ("safety", "human"),
            ("publisher", "end"),
            ("analyst", "human"),
        ],
    )
    def test_repeated_failure_guard_covers_all_automated_nodes(
        self,
        node: NextNode,
        expected_target: str,
    ) -> None:
        """All 10 automated nodes redirect after 2 consecutive failures and reset on progress."""
        prev_rd = RoutingDecision(
            next_node=node,
            reason="prev",
            max_iterations_remaining=40,
        )
        same_rd = RoutingDecision(
            next_node=node,
            reason="same",
            max_iterations_remaining=39,
        )
        ic: dict[str, int] = dict(DEFAULT_ITERATION_COUNT)
        state = _make_state(routing_decision=prev_rd, iteration_count=ic)

        # 1st consecutive repeat -> allows retry
        r1 = Supervisor._guard_repeated_node_failure(same_rd, state, ic)
        assert r1.next_node == node
        assert ic[f"_fail_{node}"] == 1

        # Progress to a different node resets the failure counter
        other_node: NextNode = "critic" if node != "critic" else "editor"
        progressed_rd = RoutingDecision(
            next_node=other_node,
            reason="progressed",
            max_iterations_remaining=38,
        )
        r_prog = Supervisor._guard_repeated_node_failure(progressed_rd, state, ic)
        assert r_prog.next_node == other_node
        assert f"_fail_{node}" not in ic

        # 2 consecutive repeats from scratch -> redirects to expected_target
        Supervisor._guard_repeated_node_failure(same_rd, state, ic)
        r2 = Supervisor._guard_repeated_node_failure(same_rd, state, ic)
        assert r2.next_node == expected_target
        assert "failed 2 consecutive times" in r2.reason

    @pytest.mark.asyncio
    async def test_human_reject_with_high_critic_routes_to_end_c02(
        self,
        supervisor: Supervisor,
    ) -> None:
        """Audit C-02: explicit human rejection terminates cleanly even if critic >= 85."""
        high_critic = MagicMock(overall_score=94.0, re_invoke_researcher=False)
        reject_fb = MagicMock(sentiment="reject")
        state = _make_state(
            current_draft=MagicMock(),
            critic_history=[high_critic],
            feedback_history=[reject_fb],
            human_approved=False,
        )
        result = await supervisor(state)
        assert result["routing_decision"].next_node == "end"

    @pytest.mark.asyncio
    async def test_human_approve_with_low_critic_routes_to_publisher_c02(
        self,
        supervisor: Supervisor,
    ) -> None:
        """Audit C-02/C-04: human approval reaches publisher even with low critic + 3 edits."""
        low_critic = MagicMock(overall_score=74.0, re_invoke_researcher=False)
        state = _make_state(
            current_draft=MagicMock(),
            critic_history=[low_critic],
            human_approved=True,
            iteration_count={
                "editor_critic": 3,
                "researcher": 2,
                "human_editor": 1,
                "safety": 2,
            },
        )
        result = await supervisor(state)
        assert result["routing_decision"].next_node == "publisher"

    @pytest.mark.asyncio
    async def test_safety_enabled_routes_to_safety_before_human_c05(self) -> None:
        """Audit C-05: when safety_agent_enabled=True, critic->safety runs before human."""
        sup = Supervisor(
            rule_engine=_RuleEngine(ROUTING_YAML),
            safety_agent_enabled=True,
        )
        high_critic = MagicMock(overall_score=90.0, re_invoke_researcher=False)
        state = _make_state(
            current_draft=MagicMock(),
            critic_history=[high_critic],
            safety_report=None,
        )
        result = await sup(state)
        assert result["routing_decision"].next_node == "safety"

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


# ---------------------------------------------------------------------------
# Test: TASK-022 state variable extraction
# ---------------------------------------------------------------------------


class TestExtractStateVarsTask022:
    """Verify new state vars for cycle-aware routing."""

    def test_extract_state_vars_last_node(
        self,
        supervisor: Supervisor,
    ) -> None:
        """last_node derived from previous routing_decision.next_node."""
        state = _make_state(
            routing_decision=RoutingDecision(
                next_node="critic",
                reason="test",
                max_iterations_remaining=49,
            ),
        )
        state_vars = supervisor._extract_state_vars(state)
        assert state_vars["last_node"] == "critic"

    def test_extract_state_vars_last_node_empty(
        self,
        supervisor: Supervisor,
    ) -> None:
        """last_node is empty string when no previous routing_decision."""
        state = _make_state()
        state_vars = supervisor._extract_state_vars(state)
        assert state_vars["last_node"] == ""

    def test_extract_state_vars_delta_critic_pct_inf(
        self,
        supervisor: Supervisor,
    ) -> None:
        """delta_critic_pct is inf when < 2 critic entries."""
        state = _make_state()
        state_vars = supervisor._extract_state_vars(state)
        assert state_vars["delta_critic_pct"] == float("inf")

    def test_extract_state_vars_delta_critic_pct_value(
        self,
        supervisor: Supervisor,
    ) -> None:
        """delta_critic_pct computed from critic history."""
        c1 = MagicMock()
        c1.overall_score = 60.0
        c2 = MagicMock()
        c2.overall_score = 75.0
        state = _make_state(critic_history=[c1, c2])
        state_vars = supervisor._extract_state_vars(state)
        assert state_vars["delta_critic_pct"] == pytest.approx(15.0)

    def test_extract_state_vars_critic_has_run_false(
        self,
        supervisor: Supervisor,
    ) -> None:
        """critic_has_run is False when no critic history."""
        state = _make_state()
        state_vars = supervisor._extract_state_vars(state)
        assert state_vars["critic_has_run"] is False

    def test_extract_state_vars_critic_has_run_true(
        self,
        supervisor: Supervisor,
    ) -> None:
        """critic_has_run is True when critic history has entries."""
        c = MagicMock()
        c.overall_score = 75.0
        state = _make_state(critic_history=[c])
        state_vars = supervisor._extract_state_vars(state)
        assert state_vars["critic_has_run"] is True

    def test_critic_score_uses_overall_score(
        self,
        supervisor: Supervisor,
    ) -> None:
        """critic_score uses overall_score directly (not score * 100)."""
        c = MagicMock()
        c.overall_score = 88.5
        state = _make_state(critic_history=[c])
        state_vars = supervisor._extract_state_vars(state)
        assert state_vars["critic_score"] == pytest.approx(88.5)


# ---------------------------------------------------------------------------
# Test: TASK-022 derive_last_best_draft
# ---------------------------------------------------------------------------


class TestDeriveLastBestDraft:
    """Verify derive_last_best_draft for score oscillation (EC-04d)."""

    def test_derive_last_best_draft_basic(self) -> None:
        """Returns draft at index with highest critic overall_score."""
        d1 = MagicMock()
        d2 = MagicMock()
        d3 = MagicMock()

        def _mock_critic(score: float) -> MagicMock:
            m = MagicMock()
            m.overall_score = score
            return m

        state: GraphState = {
            "critic_history": [
                _mock_critic(60.0),
                _mock_critic(80.0),
                _mock_critic(70.0),
            ],
            "draft_history": [d1, d2, d3],
        }
        result = derive_last_best_draft(
            state.get("critic_history", []), state.get("draft_history", [])
        )
        assert result is d2  # 80.0 is highest

    def test_derive_last_best_draft_oscillation(self) -> None:
        """Returns best draft even when scores oscillate."""
        d1 = MagicMock()
        d2 = MagicMock()
        d3 = MagicMock()
        d4 = MagicMock()
        d5 = MagicMock()

        def _mock_critic(score: float) -> MagicMock:
            m = MagicMock()
            m.overall_score = score
            return m

        state: GraphState = {
            "critic_history": [
                _mock_critic(50.0),
                _mock_critic(90.0),
                _mock_critic(60.0),
                _mock_critic(85.0),
                _mock_critic(70.0),
            ],
            "draft_history": [d1, d2, d3, d4, d5],
        }
        result = derive_last_best_draft(
            state.get("critic_history", []), state.get("draft_history", [])
        )
        assert result is d2  # 90.0 is the peak

    def test_derive_last_best_draft_insufficient_data(self) -> None:
        """Returns None when critic_history or draft_history is empty."""
        state: GraphState = {
            "critic_history": [],
            "draft_history": [],
        }
        result = derive_last_best_draft(
            state.get("critic_history", []), state.get("draft_history", [])
        )
        assert result is None

    def test_derive_last_best_draft_no_draft_history(self) -> None:
        """Returns None when draft_history is empty but critic exists."""
        c = MagicMock()
        c.overall_score = 80.0
        state: GraphState = {
            "critic_history": [c],
            "draft_history": [],
        }
        result = derive_last_best_draft(
            state.get("critic_history", []), state.get("draft_history", [])
        )
        assert result is None

    @pytest.mark.asyncio
    async def test_supervisor_includes_last_best_draft(
        self,
        supervisor: Supervisor,
    ) -> None:
        """Supervisor includes last_best_draft in result when available."""
        d1 = MagicMock()
        d2 = MagicMock()

        def _mock_critic(score: float) -> MagicMock:
            m = MagicMock()
            m.overall_score = score
            return m

        state = _make_state(
            critic_history=[_mock_critic(60.0), _mock_critic(90.0)],
            draft_history=[d1, d2],
            current_draft=MagicMock(),
            routing_decision=RoutingDecision(
                next_node="critic",
                reason="test",
                max_iterations_remaining=48,
            ),
            iteration_count={
                "editor_critic": 2,
                "researcher": 0,
                "human_editor": 0,
                "safety": 0,
            },
        )
        result = await supervisor(state)
        assert "last_best_draft" in result
        assert result["last_best_draft"] is d2


# ---------------------------------------------------------------------------
# Test: TASK-025 ModelsConfig wiring (carry-over C-9)
# ---------------------------------------------------------------------------


class TestModelsConfigWiring:
    """Verify Supervisor reads model settings from ModelsConfig (#22-#24)."""

    def test_supervisor_reads_model_from_models_config(self) -> None:
        """When models_config is provided, supervisor reads model from it."""
        from pred17ator.config.models import ModelRoutingEntry, ModelsConfig

        models_config = ModelsConfig(
            defaults=ModelRoutingEntry(
                model="gpt-4o-mini",
                temperature=0.5,
                max_tokens=1000,
                timeout_seconds=30,
            ),
            agents={
                "supervisor": ModelRoutingEntry(
                    model="anthropic/claude-fable-5",
                    temperature=0.1,
                    max_tokens=2048,
                    timeout_seconds=60,
                ),
            },
        )

        sup = Supervisor(
            rule_engine=_RuleEngine(ROUTING_YAML),
            gateway=None,
            models_config=models_config,
        )
        assert sup._llm_fallback_model == "anthropic/claude-fable-5"

    def test_supervisor_reads_temperature_from_models_config(self) -> None:
        """Supervisor reads temperature from models_config."""
        from pred17ator.config.models import ModelRoutingEntry, ModelsConfig

        models_config = ModelsConfig(
            defaults=ModelRoutingEntry(
                model="gpt-4o-mini",
                temperature=0.5,
                max_tokens=1000,
                timeout_seconds=30,
            ),
            agents={
                "supervisor": ModelRoutingEntry(
                    model="anthropic/claude-fable-5",
                    temperature=0.1,
                    max_tokens=2048,
                    timeout_seconds=60,
                ),
            },
        )

        sup = Supervisor(
            rule_engine=_RuleEngine(ROUTING_YAML),
            gateway=None,
            models_config=models_config,
        )
        assert sup._llm_fallback_temperature == pytest.approx(0.1)

    def test_supervisor_backward_compat_without_models_config(self) -> None:
        """Without models_config, Supervisor uses _LLM_FALLBACK_MODEL constant."""
        from pred17ator.agents._llm_fallback import _LLM_FALLBACK_MODEL

        sup = Supervisor(
            rule_engine=_RuleEngine(ROUTING_YAML),
            gateway=None,
        )
        assert sup._llm_fallback_model == _LLM_FALLBACK_MODEL

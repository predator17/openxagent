"""Unit tests for graph/cycle_bounds.py — CycleBoundsGuard + compute_critic_delta.

References:
    - Doc #7 §12.2 (differentiated exhaustion behaviors)
    - AT-039 (delta-Critic escalation)
    - AT-094 (cycle exhaustion)
    - ADR-0007 (Doc #10 L400-416)
"""

from __future__ import annotations

from pathlib import Path
from typing import Any
from unittest.mock import MagicMock

import pytest

from openxagent.graph.cycle_bounds import (
    CYCLE_EXHAUSTION_BEHAVIORS,
    CYCLE_LIMITS,
    NODE_TO_COUNTER,
    CycleBoundsGuard,
    CycleBudget,
    compute_critic_delta,
    load_cycle_policy,
)
from openxagent.models.routing import RoutingDecision

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _make_routing(
    next_node: str = "writer",
    reason: str = "test routing",
    **kwargs: Any,
) -> RoutingDecision:
    """Build a RoutingDecision with sensible defaults."""
    defaults: dict[str, Any] = {
        "next_node": next_node,
        "reason": reason,
        "max_iterations_remaining": 50,
    }
    defaults.update(kwargs)
    return RoutingDecision(**defaults)


def _make_iteration_count(
    editor_critic: int = 0,
    researcher: int = 0,
    human_editor: int = 0,
    safety: int = 0,
) -> dict[str, int]:
    """Build an iteration_count dict."""
    return {
        "editor_critic": editor_critic,
        "researcher": researcher,
        "human_editor": human_editor,
        "safety": safety,
    }


def _make_critic_output(score: float) -> MagicMock:
    """Create a mock CriticOutput with given overall_score."""
    mock = MagicMock()
    mock.overall_score = score
    return mock


# ---------------------------------------------------------------------------
# Test: CycleBudget frozen dataclass
# ---------------------------------------------------------------------------


class TestCycleBudget:
    """Verify CycleBudget frozen dataclass invariants."""

    def test_create_with_defaults(self) -> None:
        """CycleBudget can be created with all required fields."""
        budget = CycleBudget(
            editor_critic=0,
            researcher=0,
            human_editor=0,
            safety=0,
        )
        assert budget.editor_critic == 0
        assert budget.researcher == 0
        assert budget.human_editor == 0
        assert budget.safety == 0

    def test_frozen_immutable(self) -> None:
        """CycleBudget is frozen — cannot mutate after creation."""
        budget = CycleBudget(
            editor_critic=0,
            researcher=0,
            human_editor=0,
            safety=0,
        )
        with pytest.raises(AttributeError):
            budget.editor_critic = 5  # type: ignore[misc]

    def test_from_iteration_count(self) -> None:
        """CycleBudget.from_dict() creates instance from iteration_count dict."""
        ic = _make_iteration_count(editor_critic=2, researcher=1)
        budget = CycleBudget.from_dict(ic)
        assert budget.editor_critic == 2
        assert budget.researcher == 1
        assert budget.human_editor == 0
        assert budget.safety == 0

    def test_from_empty_dict(self) -> None:
        """CycleBudget.from_dict() handles empty dict gracefully."""
        budget = CycleBudget.from_dict({})
        assert budget.editor_critic == 0
        assert budget.researcher == 0
        assert budget.human_editor == 0
        assert budget.safety == 0


# ---------------------------------------------------------------------------
# Test: Differentiated cycle exhaustion (Doc #7 §12.2)
# ---------------------------------------------------------------------------


class TestCycleExhaustion:
    """Verify all 4 differentiated exhaustion paths per Doc #7 §12.2."""

    # -- editor_critic exhaustion --

    def test_editor_critic_exhausted_routes_to_human(self) -> None:
        """editor_critic >= 3 -> next_node='human', reason contains signal."""
        routing = _make_routing(next_node="editor")
        ic = _make_iteration_count(editor_critic=3)
        result = CycleBoundsGuard.check(routing, ic)
        assert result.next_node == "human"
        assert "cycle_exhausted_editor_critic" in result.reason

    def test_editor_critic_below_limit_not_overridden(self) -> None:
        """editor_critic < 3 -> no override, original routing preserved."""
        routing = _make_routing(next_node="editor")
        ic = _make_iteration_count(editor_critic=2)
        result = CycleBoundsGuard.check(routing, ic)
        assert result.next_node == "editor"
        assert result.reason == "test routing"

    def test_editor_critic_at_limit_not_overridden(self) -> None:
        """editor_critic == 2 -> NOT exhausted (limit is 3, not >=)."""
        routing = _make_routing(next_node="critic")
        ic = _make_iteration_count(editor_critic=2)
        result = CycleBoundsGuard.check(routing, ic)
        assert result.next_node == "critic"

    # -- researcher exhaustion --

    def test_researcher_exhausted_routes_to_human(self) -> None:
        """researcher >= 2 -> next_node='human', reason contains signal."""
        routing = _make_routing(next_node="researcher")
        ic = _make_iteration_count(researcher=2)
        result = CycleBoundsGuard.check(routing, ic)
        assert result.next_node == "human"
        assert "publish-blocked: researcher cycle exhausted" in result.reason

    def test_researcher_below_limit_not_overridden(self) -> None:
        """researcher < 2 -> no override."""
        routing = _make_routing(next_node="researcher")
        ic = _make_iteration_count(researcher=1)
        result = CycleBoundsGuard.check(routing, ic)
        assert result.next_node == "researcher"

    # -- human_editor exhaustion --

    def test_human_editor_exhausted_routes_to_end(self) -> None:
        """human_editor >= 5 -> next_node='end' (NOT 'human'), reason signal."""
        routing = _make_routing(next_node="human")
        ic = _make_iteration_count(human_editor=5)
        result = CycleBoundsGuard.check(routing, ic)
        assert result.next_node == "end"
        assert "human_editor cycle exhausted" in result.reason

    def test_human_editor_below_limit_not_overridden(self) -> None:
        """human_editor < 5 -> no override."""
        routing = _make_routing(next_node="human")
        ic = _make_iteration_count(human_editor=4)
        result = CycleBoundsGuard.check(routing, ic)
        assert result.next_node == "human"

    # -- safety exhaustion --

    def test_safety_exhausted_routes_to_human(self) -> None:
        """safety >= 2 -> next_node='human', reason contains signal."""
        routing = _make_routing(next_node="safety")
        ic = _make_iteration_count(safety=2)
        result = CycleBoundsGuard.check(routing, ic)
        assert result.next_node == "human"
        assert "safety cycle exhausted: force block" in result.reason

    def test_safety_below_limit_not_overridden(self) -> None:
        """safety < 2 -> no override."""
        routing = _make_routing(next_node="safety")
        ic = _make_iteration_count(safety=1)
        result = CycleBoundsGuard.check(routing, ic)
        assert result.next_node == "safety"

    # -- already-terminal nodes --

    def test_already_human_not_overridden(self) -> None:
        """If routing is already 'human', no cycle override applies."""
        routing = _make_routing(next_node="human")
        ic = _make_iteration_count(editor_critic=10)
        result = CycleBoundsGuard.check(routing, ic)
        # Should not double-override a human route, but human_editor
        # exhaustion is checked. With human_editor=0, no override.
        assert result.next_node == "human"

    def test_already_end_not_overridden(self) -> None:
        """If routing is already 'end', no cycle override applies."""
        routing = _make_routing(next_node="end")
        ic = _make_iteration_count(editor_critic=10)
        result = CycleBoundsGuard.check(routing, ic)
        assert result.next_node == "end"

    # -- multiple exhausted counters --

    def test_first_exhausted_wins_for_matching_cycle(self) -> None:
        """Exhaustion only applies to the counter guarding next_node (Audit C-04)."""
        routing = _make_routing(next_node="editor")
        ic = _make_iteration_count(editor_critic=3, researcher=2, safety=2)
        result = CycleBoundsGuard.check(routing, ic)
        assert result.next_node == "human"
        assert "cycle_exhausted_editor_critic" in result.reason

    def test_exhausted_cycles_never_override_publisher_or_analyst(self) -> None:
        """Audit C-04 regression: exhausted editor/researcher/safety must NEVER hijack publisher."""
        ic = _make_iteration_count(editor_critic=3, researcher=2, safety=2, human_editor=5)
        for terminal in ("publisher", "analyst", "end"):
            routing = _make_routing(next_node=terminal)
            result = CycleBoundsGuard.check(routing, ic)
            assert result.next_node == terminal

    def test_long_reason_clamped_to_400_chars(self) -> None:
        """Override reason never violates RoutingDecision.reason max_length=400."""
        routing = _make_routing(next_node="editor", reason="r" * 390)
        ic = _make_iteration_count(editor_critic=3)
        result = CycleBoundsGuard.check(routing, ic)
        assert result.next_node == "human"
        assert len(result.reason) <= 400

    # -- no exhaustion --

    def test_no_exhaustion_preserves_routing(self) -> None:
        """When no counters are exhausted, original routing preserved."""
        routing = _make_routing(next_node="writer", reason="original reason")
        ic = _make_iteration_count()
        result = CycleBoundsGuard.check(routing, ic)
        assert result.next_node == "writer"
        assert result.reason == "original reason"

    # -- over-exhausted (exceeding limit) --

    def test_over_exhausted_still_routes_correctly(self) -> None:
        """Counter well above limit still triggers correct exhaustion."""
        routing = _make_routing(next_node="editor")
        ic = _make_iteration_count(editor_critic=10)
        result = CycleBoundsGuard.check(routing, ic)
        assert result.next_node == "human"
        assert "cycle_exhausted_editor_critic" in result.reason


# ---------------------------------------------------------------------------
# Test: Delta-Critic Escalation (AT-039)
# ---------------------------------------------------------------------------


class TestDeltaCriticEscalation:
    """Verify AT-039: delta-Critic < 5.0 triggers escalation to human."""

    def test_delta_below_threshold_escalates(self) -> None:
        """Delta < 5.0 on overall_score -> escalate to human."""
        routing = _make_routing(next_node="editor")
        ic = _make_iteration_count(editor_critic=1)
        critic_history = [
            _make_critic_output(70.0),
            _make_critic_output(73.0),  # delta = 3.0 < 5.0
        ]
        result = CycleBoundsGuard.check(routing, ic, critic_history)
        assert result.next_node == "human"
        assert "delta" in result.reason.lower()

    def test_delta_exactly_at_threshold_no_escalation(self) -> None:
        """Delta exactly 5.0 -> NO escalation (strictly less required)."""
        routing = _make_routing(next_node="editor")
        ic = _make_iteration_count(editor_critic=1)
        critic_history = [
            _make_critic_output(70.0),
            _make_critic_output(75.0),  # delta = 5.0 exactly
        ]
        result = CycleBoundsGuard.check(routing, ic, critic_history)
        assert result.next_node == "editor"

    def test_delta_above_threshold_no_escalation(self) -> None:
        """Delta > 5.0 -> no escalation, good progress."""
        routing = _make_routing(next_node="editor")
        ic = _make_iteration_count(editor_critic=1)
        critic_history = [
            _make_critic_output(70.0),
            _make_critic_output(80.0),  # delta = 10.0 > 5.0
        ]
        result = CycleBoundsGuard.check(routing, ic, critic_history)
        assert result.next_node == "editor"

    def test_insufficient_history_no_delta(self) -> None:
        """Less than 2 critic outputs -> no delta computation."""
        routing = _make_routing(next_node="editor")
        ic = _make_iteration_count(editor_critic=1)
        critic_history = [_make_critic_output(70.0)]
        result = CycleBoundsGuard.check(routing, ic, critic_history)
        assert result.next_node == "editor"

    def test_empty_history_no_delta(self) -> None:
        """Empty critic_history -> no delta computation."""
        routing = _make_routing(next_node="editor")
        ic = _make_iteration_count(editor_critic=1)
        result = CycleBoundsGuard.check(routing, ic, [])
        assert result.next_node == "editor"

    def test_negative_delta_escalates(self) -> None:
        """Negative delta (score went down) -> escalate."""
        routing = _make_routing(next_node="editor")
        ic = _make_iteration_count(editor_critic=1)
        critic_history = [
            _make_critic_output(75.0),
            _make_critic_output(70.0),  # delta = -5.0 < 5.0
        ]
        result = CycleBoundsGuard.check(routing, ic, critic_history)
        assert result.next_node == "human"

    def test_delta_escalation_preserves_original_reason(self) -> None:
        """Delta escalation includes the original routing reason."""
        routing = _make_routing(
            next_node="editor",
            reason="route to editor for refinement",
        )
        ic = _make_iteration_count(editor_critic=1)
        critic_history = [
            _make_critic_output(70.0),
            _make_critic_output(72.0),
        ]
        result = CycleBoundsGuard.check(routing, ic, critic_history)
        assert "route to editor for refinement" in result.reason


# ---------------------------------------------------------------------------
# Test: compute_critic_delta helper
# ---------------------------------------------------------------------------


class TestComputeCriticDelta:
    """Verify compute_critic_delta returns correct delta or None."""

    def test_returns_none_with_empty_history(self) -> None:
        """Empty history -> None (no delta possible)."""
        assert compute_critic_delta([]) is None

    def test_returns_none_with_single_entry(self) -> None:
        """Single critic entry -> None (no delta possible)."""
        assert compute_critic_delta([_make_critic_output(70.0)]) is None

    def test_returns_positive_delta(self) -> None:
        """Two entries -> correct positive delta."""
        delta = compute_critic_delta(
            [
                _make_critic_output(60.0),
                _make_critic_output(70.0),
            ]
        )
        assert delta == pytest.approx(10.0)

    def test_returns_negative_delta(self) -> None:
        """Two entries -> correct negative delta."""
        delta = compute_critic_delta(
            [
                _make_critic_output(80.0),
                _make_critic_output(75.0),
            ]
        )
        assert delta == pytest.approx(-5.0)

    def test_returns_zero_delta(self) -> None:
        """Identical scores -> zero delta."""
        delta = compute_critic_delta(
            [
                _make_critic_output(70.0),
                _make_critic_output(70.0),
            ]
        )
        assert delta == pytest.approx(0.0)


# ---------------------------------------------------------------------------
# Test: Edge cases
# ---------------------------------------------------------------------------


class TestEdgeCases:
    """Verify edge cases and boundary conditions."""

    def test_cycle_limits_match_spec(self) -> None:
        """CYCLE_LIMITS match Doc #7 §12.2 exactly."""
        assert CYCLE_LIMITS == {
            "editor_critic": 3,
            "researcher": 2,
            "human_editor": 5,
            "safety": 2,
        }

    def test_exhaustion_behaviors_match_spec(self) -> None:
        """CYCLE_EXHAUSTION_BEHAVIORS has correct next_node for each counter."""
        assert CYCLE_EXHAUSTION_BEHAVIORS["editor_critic"]["next_node"] == "human"
        assert CYCLE_EXHAUSTION_BEHAVIORS["researcher"]["next_node"] == "human"
        assert CYCLE_EXHAUSTION_BEHAVIORS["human_editor"]["next_node"] == "end"
        assert CYCLE_EXHAUSTION_BEHAVIORS["safety"]["next_node"] == "human"

    def test_node_to_counter_mapping_complete(self) -> None:
        """NODE_TO_COUNTER counts editor (not critic) for editor_critic (Audit C-04)."""
        assert NODE_TO_COUNTER == {
            "editor": "editor_critic",
            "researcher": "researcher",
            "safety": "safety",
            "human": "human_editor",
        }

    def test_delta_escalation_priority_after_exhaustion(self) -> None:
        """Cycle exhaustion is checked before delta escalation.

        If a cycle is exhausted AND delta is low, exhaustion wins.
        """
        routing = _make_routing(next_node="editor")
        ic = _make_iteration_count(editor_critic=3)
        critic_history = [
            _make_critic_output(70.0),
            _make_critic_output(73.0),  # delta = 3.0 < 5.0
        ]
        result = CycleBoundsGuard.check(routing, ic, critic_history)
        # Exhaustion fires first
        assert result.next_node == "human"
        assert "cycle_exhausted_editor_critic" in result.reason

    def test_check_preserves_max_iterations_remaining(self) -> None:
        """CycleBoundsGuard.check() preserves max_iterations_remaining."""
        routing = _make_routing(
            next_node="editor",
            max_iterations_remaining=42,
        )
        ic = _make_iteration_count(editor_critic=3)
        result = CycleBoundsGuard.check(routing, ic)
        assert result.max_iterations_remaining == 42

    def test_check_preserves_other_routing_fields(self) -> None:
        """Other RoutingDecision fields are preserved on override."""
        routing = _make_routing(
            next_node="editor",
            rule_id="P3",
            fallback_to_llm=False,
        )
        ic = _make_iteration_count(editor_critic=3)
        result = CycleBoundsGuard.check(routing, ic)
        assert result.rule_id == "P3"
        assert result.fallback_to_llm is False


# ---------------------------------------------------------------------------
# Test: load_cycle_policy (TASK-022)
# ---------------------------------------------------------------------------


class TestLoadCyclePolicy:
    """Verify load_cycle_policy reads YAML config correctly."""

    def test_load_cycle_policy_from_yaml(
        self,
        tmp_path: Path,
    ) -> None:
        """load_cycle_policy reads valid YAML and returns dict."""
        import yaml

        yaml_path = tmp_path / "cycle-policy-v1.0.yaml"
        yaml_path.write_text(
            yaml.dump(
                {
                    "version": "1.0",
                    "limits": {
                        "editor_critic": 5,
                        "researcher": 3,
                        "human_editor": 10,
                        "safety": 4,
                    },
                    "delta_critic_threshold": 7.5,
                    "exhaustion_behaviors": {
                        "editor_critic": {
                            "next_node": "human",
                            "reason_signal": "custom_exhausted",
                        },
                    },
                }
            )
        )
        result = load_cycle_policy(yaml_path)
        assert result is not None
        assert result["limits"]["editor_critic"] == 5
        assert result["delta_critic_threshold"] == 7.5
        assert (
            result["exhaustion_behaviors"]["editor_critic"]["reason_signal"] == "custom_exhausted"
        )

    def test_cycle_policy_fallback_to_defaults(
        self,
        tmp_path: Path,
    ) -> None:
        """Partial YAML uses defaults for missing keys."""
        import yaml

        yaml_path = tmp_path / "cycle-policy-v1.0.yaml"
        yaml_path.write_text(
            yaml.dump(
                {
                    "version": "1.0",
                    "limits": {"editor_critic": 5},
                }
            )
        )
        result = load_cycle_policy(yaml_path)
        assert result is not None
        assert result["limits"]["editor_critic"] == 5
        # delta_threshold falls back to default 5.0 when missing from YAML
        assert result["delta_critic_threshold"] == 5.0

    def test_cycle_policy_missing_file(
        self,
        tmp_path: Path,
    ) -> None:
        """Missing file returns None (fallback to hardcoded defaults)."""
        yaml_path = tmp_path / "nonexistent.yaml"
        result = load_cycle_policy(yaml_path)
        assert result is None

    def test_cycle_policy_empty_file(
        self,
        tmp_path: Path,
    ) -> None:
        """Empty YAML file returns None."""
        yaml_path = tmp_path / "cycle-policy-v1.0.yaml"
        yaml_path.write_text("")
        result = load_cycle_policy(yaml_path)
        assert result is None

    def test_actual_config_file_loads(self) -> None:
        """The actual config/cycle-policy-v1.0.yaml file loads."""
        repo_root = Path(__file__).resolve()
        for _ in range(20):
            if (repo_root / ".git").exists():
                break
            repo_root = repo_root.parent
        yaml_path = repo_root / "config" / "cycle-policy-v1.0.yaml"
        result = load_cycle_policy(yaml_path)
        assert result is not None
        assert result["limits"]["editor_critic"] == 3
        assert result["delta_critic_threshold"] == 5.0
        assert "editor_critic" in result["exhaustion_behaviors"]

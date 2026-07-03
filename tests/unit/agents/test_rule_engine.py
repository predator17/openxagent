"""Unit tests for _RuleEngine -- YAML rule loading and condition evaluation.

References:
    - TASK-013 acceptance criteria (a): every rule branch tested
    - HLD S7.1 deterministic router
    - routing-v1.0.yaml (11 rules, updated TASK-022)
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from pred17ator.agents._rule_engine import (
    RuleMatch,
    _RuleEngine,
)

# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------


def _find_repo_root() -> Path:
    """Walk upward from this file to find the repo root (.git)."""
    current = Path(__file__).resolve().parent
    for _ in range(20):
        if (current / ".git").exists():
            return current
        current = current.parent
    msg = "Could not find repo root"
    raise RuntimeError(msg)


REPO_ROOT = _find_repo_root()
ROUTING_YAML = REPO_ROOT / "config" / "routing-v1.0.yaml"


@pytest.fixture
def engine() -> _RuleEngine:
    """Create a _RuleEngine loaded with the production routing config."""
    return _RuleEngine(ROUTING_YAML)


# ---------------------------------------------------------------------------
# Test: YAML loading
# ---------------------------------------------------------------------------


class TestRuleEngineLoading:
    """Verify _RuleEngine loads and parses routing-v1.0.yaml."""

    def test_load_production_config(self, engine: _RuleEngine) -> None:
        """Engine loads without errors from production config."""
        assert engine.rules is not None
        # Audit F-28: +1 dormant safety rule (16 total).
        assert len(engine.rules) == 16

    def test_default_node_loaded(self, engine: _RuleEngine) -> None:
        """Default node is parsed from the YAML."""
        assert engine.default_node == "scout"

    def test_rules_sorted_by_priority(self, engine: _RuleEngine) -> None:
        """Rules are sorted descending by priority."""
        priorities = [r.priority for r in engine.rules]
        assert priorities == sorted(priorities, reverse=True)

    def test_missing_yaml_raises(self, tmp_path: Path) -> None:
        """Non-existent YAML path raises FileNotFoundError."""
        with pytest.raises(FileNotFoundError):
            _RuleEngine(tmp_path / "nonexistent.yaml")

    def test_empty_yaml_no_rules(self, tmp_path: Path) -> None:
        """YAML with empty rules list results in zero rules."""
        p = tmp_path / "empty.yaml"
        p.write_text("rules: []\ndefault_node: scout\n")
        eng = _RuleEngine(p)
        assert len(eng.rules) == 0


# ---------------------------------------------------------------------------
# Test: Condition evaluation - production rules (parametrised)
# ---------------------------------------------------------------------------


class TestRuleEngineEvaluation:
    """Verify condition evaluation against state dicts."""

    # Mapping: rule description -> (state dict, expected next_node)
    # Each test case covers exactly one of the 11 rules.
    RULE_BRANCH_CASES: list[tuple[str, dict[str, Any], str]] = [  # noqa: RUF012
        # P10: has_draft == false and research_complete == true -> writer
        (
            "Research done, no draft -> writer",
            {
                "has_draft": False,
                "research_complete": True,
                "safety_approved": False,
                "safety_checked": False,
                "human_approved": False,
                "published": False,
                "topic_selected": True,
                "trends_scanned": True,
                "editor_iterations": 0,
                "editor_critic_limit": 3,
                "critic_score": 0,
                "critic_spearman_min": 88,
                "last_node": "",
                "delta_critic_pct": float("inf"),
                "critic_has_run": False,
                "last_feedback_revise": False,
                "human_editor_iterations": 0,
                "human_editor_limit": 5,
            },
            "writer",
        ),
        # P9: last_node == 'critic', score < min, delta >= 5, rounds left
        (
            "Critic scored below target, delta >= 5%, editor rounds remaining -> editor",
            {
                "has_draft": True,
                "research_complete": True,
                "safety_approved": False,
                "safety_checked": True,
                "human_approved": False,
                "published": False,
                "topic_selected": True,
                "trends_scanned": True,
                "editor_iterations": 1,
                "editor_critic_limit": 3,
                "critic_score": 70,
                "critic_spearman_min": 88,
                "last_node": "critic",
                "delta_critic_pct": 10.0,
                "critic_has_run": True,
                "last_feedback_revise": False,
                "human_editor_iterations": 0,
                "human_editor_limit": 5,
            },
            "editor",
        ),
        # P8: critic below target, can't continue cycle -> human
        (
            "Critic below target but can't continue cycle -> human escalation",
            {
                "has_draft": True,
                "research_complete": True,
                "safety_approved": False,
                "safety_checked": True,
                "human_approved": False,
                "published": False,
                "topic_selected": True,
                "trends_scanned": True,
                "editor_iterations": 3,
                "editor_critic_limit": 3,
                "critic_score": 70,
                "critic_spearman_min": 88,
                "last_node": "critic",
                "delta_critic_pct": 10.0,
                "critic_has_run": True,
                "last_feedback_revise": False,
                "human_editor_iterations": 0,
                "human_editor_limit": 5,
            },
            "human",
        ),
        # P7: draft not yet evaluated or below threshold -> critic
        (
            "Draft not yet evaluated or below quality threshold -> critic",
            {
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
                "last_node": "",
                "delta_critic_pct": float("inf"),
                "critic_has_run": False,
                "last_feedback_revise": False,
                "human_editor_iterations": 0,
                "human_editor_limit": 5,
            },
            "critic",
        ),
        # P6: safety_approved == false and safety_checked == false -> safety
        (
            "Content not yet safety-checked but P65 (Phase-1 critic->human) preempts P6 -> human",
            {
                "has_draft": True,
                "research_complete": True,
                "safety_approved": False,
                "safety_checked": False,
                "human_approved": False,
                "published": False,
                "topic_selected": True,
                "trends_scanned": True,
                "editor_iterations": 3,
                "editor_critic_limit": 3,
                "critic_score": 95,
                "critic_spearman_min": 88,
                "last_node": "critic",
                "delta_critic_pct": 10.0,
                "critic_has_run": True,
                "last_feedback_revise": False,
                "human_editor_iterations": 0,
                "human_editor_limit": 5,
            },
            "human",
        ),
        # P5: safety_approved == true and human_approved == false -> human
        (
            "Safety passed, awaiting human approval -> human",
            {
                "has_draft": True,
                "research_complete": True,
                "safety_approved": True,
                "safety_checked": True,
                "human_approved": False,
                "published": False,
                "topic_selected": True,
                "trends_scanned": True,
                "editor_iterations": 3,
                "editor_critic_limit": 3,
                "critic_score": 95,
                "critic_spearman_min": 88,
                "last_node": "critic",
                "delta_critic_pct": 10.0,
                "critic_has_run": True,
                "last_feedback_revise": False,
                "human_editor_iterations": 0,
                "human_editor_limit": 5,
            },
            "human",
        ),
        # P4: human_approved == true and published == false -> publisher
        (
            "Human approved, ready to publish -> publisher",
            {
                "has_draft": True,
                "research_complete": True,
                "safety_approved": True,
                "safety_checked": True,
                "human_approved": True,
                "published": False,
                "topic_selected": True,
                "trends_scanned": True,
                "editor_iterations": 3,
                "editor_critic_limit": 3,
                "critic_score": 95,
                "critic_spearman_min": 88,
                "last_node": "critic",
                "delta_critic_pct": 10.0,
                "critic_has_run": True,
                "last_feedback_revise": False,
                "human_editor_iterations": 0,
                "human_editor_limit": 5,
            },
            "publisher",
        ),
        # P3: published == true -> analyst
        (
            "Published -> end (Phase 1 terminate; P35 preempts P3 analyst)",
            {
                "has_draft": True,
                "research_complete": True,
                "safety_approved": True,
                "safety_checked": True,
                "human_approved": True,
                "published": True,
                "topic_selected": True,
                "trends_scanned": True,
                "editor_iterations": 3,
                "editor_critic_limit": 3,
                "critic_score": 95,
                "critic_spearman_min": 88,
                "last_node": "critic",
                "delta_critic_pct": 10.0,
                "critic_has_run": True,
                "last_feedback_revise": False,
                "human_editor_iterations": 0,
                "human_editor_limit": 5,
            },
            "end",
        ),
        # P2: has_draft == false and research_complete == false -> researcher
        (
            "Topic selected, need research before writing -> researcher",
            {
                "has_draft": False,
                "research_complete": False,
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
                "last_node": "",
                "delta_critic_pct": float("inf"),
                "critic_has_run": False,
                "last_feedback_revise": False,
                "human_editor_iterations": 0,
                "human_editor_limit": 5,
            },
            "researcher",
        ),
        # P1: topic_selected == false -> topic
        (
            "Trends scanned, no topic selected yet -> topic",
            {
                "has_draft": True,
                "research_complete": True,
                "safety_approved": False,
                "safety_checked": True,
                "human_approved": False,
                "published": False,
                "topic_selected": False,
                "trends_scanned": True,
                "editor_iterations": 3,
                "editor_critic_limit": 3,
                "critic_score": 95,
                "critic_spearman_min": 88,
                "last_node": "critic",
                "delta_critic_pct": 10.0,
                "critic_has_run": True,
                "last_feedback_revise": False,
                "human_editor_iterations": 0,
                "human_editor_limit": 5,
            },
            "topic",
        ),
        # P0: trends_scanned == false -> scout
        (
            "Trends not yet scanned -> scout",
            {
                "has_draft": True,
                "research_complete": True,
                "safety_approved": False,
                "safety_checked": True,
                "human_approved": False,
                "published": False,
                "topic_selected": True,
                "trends_scanned": False,
                "editor_iterations": 3,
                "editor_critic_limit": 3,
                "critic_score": 95,
                "critic_spearman_min": 88,
                "last_node": "critic",
                "delta_critic_pct": 10.0,
                "critic_has_run": True,
                "last_feedback_revise": False,
                "human_editor_iterations": 0,
                "human_editor_limit": 5,
            },
            "scout",
        ),
    ]

    @pytest.mark.parametrize(
        "desc, state, expected_node",
        RULE_BRANCH_CASES,
        ids=[c[0] for c in RULE_BRANCH_CASES],
    )
    def test_rule_branch(
        self,
        engine: _RuleEngine,
        desc: str,
        state: dict[str, Any],
        expected_node: str,
    ) -> None:
        """Each YAML rule branch returns the correct next_node."""
        result = engine.evaluate(state)
        assert result is not None, f"No rule matched for: {desc}"
        assert result.next_node == expected_node, f"Wrong node: {desc}"

    def test_priority_9_beats_priority_7(self, engine: _RuleEngine) -> None:
        """Higher priority rule wins when multiple rules match.

        P9 (editor refine) should beat P7 (critic evaluation)
        when both conditions are true (draft below threshold,
        last_node == critic, delta >= 5).
        """
        state = {
            "has_draft": True,
            "research_complete": True,
            "safety_approved": False,
            "safety_checked": True,
            "human_approved": False,
            "published": False,
            "topic_selected": True,
            "trends_scanned": True,
            "editor_iterations": 1,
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
        result = engine.evaluate(state)
        assert result is not None
        assert result.next_node == "editor"  # P9 beats P7 (safety_checked=True so P65 no preempt)

    def test_rule_match_contains_rule_id(
        self,
        engine: _RuleEngine,
    ) -> None:
        """Result includes the rule priority as rule_id."""
        state = {
            "has_draft": False,
            "research_complete": False,
            "safety_approved": False,
            "safety_checked": False,
            "human_approved": False,
            "published": False,
            "topic_selected": False,
            "trends_scanned": False,
            "editor_iterations": 0,
            "editor_critic_limit": 3,
            "critic_score": 0,
            "critic_spearman_min": 88,
            "last_node": "",
            "delta_critic_pct": float("inf"),
            "critic_has_run": False,
        }
        result = engine.evaluate(state)
        assert result is not None
        assert result.rule_id is not None

    def test_ambiguous_state_returns_none(
        self,
        engine: _RuleEngine,
    ) -> None:
        """When no condition matches, evaluate returns None."""
        # Draft exists, critic above threshold, critic has run,
        # editor at limit, safety checked but not approved.
        # P10 doesn't match (has_draft=True).
        # P9 doesn't match (critic_score >= min).
        # P8 doesn't match (critic_score >= min).
        # P7 doesn't match (critic_score >= min and critic_has_run=True).
        # P6 doesn't match (safety_checked=True).
        # P5 doesn't match (safety_approved=False).
        # P4 doesn't match (human_approved=False).
        # P3 doesn't match (published=False).
        # P2 doesn't match (has_draft=True).
        # P1 doesn't match (topic_selected=True).
        # P0 doesn't match (trends_scanned=True).
        state = {
            "has_draft": True,
            "research_complete": True,
            "safety_approved": False,
            "safety_checked": True,
            "human_approved": False,
            "published": False,
            "topic_selected": True,
            "trends_scanned": True,
            "editor_iterations": 3,
            "editor_critic_limit": 3,
            "critic_score": 95,
            "critic_spearman_min": 88,
            "last_node": "critic",
            "delta_critic_pct": 10.0,
            "critic_has_run": True,
        }
        result = engine.evaluate(state)
        assert result is None


# ---------------------------------------------------------------------------
# Test: Restricted namespace
# ---------------------------------------------------------------------------


class TestRuleEngineSecurity:
    """Verify condition evaluation uses a restricted namespace.

    The engine catches eval errors gracefully (returns None for the
    rule), so security is verified by checking that malicious
    conditions produce no match.
    """

    def test_no_builtins_access(
        self,
        tmp_path: Path,
    ) -> None:
        """Conditions cannot access __import__ (no builtins)."""
        yaml_content = (
            "rules:\n"
            "  - condition: '__import__(\"os\")'\n"
            "    next_node: scout\n"
            "    priority: 1\n"
            "    description: malicious\n"
            "default_node: scout\n"
        )
        p = tmp_path / "evil.yaml"
        p.write_text(yaml_content)
        eng = _RuleEngine(p)
        state: dict[str, Any] = {}
        # The restricted namespace prevents __import__;
        # eval raises NameError, caught by engine, returns None.
        result = eng.evaluate(state)
        assert result is None

    def test_no_open_access(
        self,
        tmp_path: Path,
    ) -> None:
        """Conditions cannot access open()."""
        yaml_content = (
            "rules:\n"
            "  - condition: 'open(\"/etc/passwd\")'\n"
            "    next_node: scout\n"
            "    priority: 1\n"
            "    description: malicious\n"
            "default_node: scout\n"
        )
        p = tmp_path / "evil2.yaml"
        p.write_text(yaml_content)
        eng = _RuleEngine(p)
        state: dict[str, Any] = {}
        result = eng.evaluate(state)
        assert result is None


# ---------------------------------------------------------------------------
# Test: RuleMatch dataclass
# ---------------------------------------------------------------------------


class TestRuleMatch:
    """Verify RuleMatch structure."""

    def test_rule_match_fields(self) -> None:
        """RuleMatch has required fields."""
        match = RuleMatch(
            next_node="writer",
            rule_id="P10",
            description="test rule",
            priority=10,
        )
        assert match.next_node == "writer"
        assert match.rule_id == "P10"
        assert match.description == "test rule"
        assert match.priority == 10


# ---------------------------------------------------------------------------
# Test: Pre-compilation  # noqa: ERA001
# ---------------------------------------------------------------------------


class TestPreCompilation:
    """Verify conditions are pre-compiled for performance."""

    def test_conditions_are_compiled(self, engine: _RuleEngine) -> None:
        """Each rule has a pre-compiled condition code object."""
        for rule in engine.rules:
            assert rule.compiled is not None

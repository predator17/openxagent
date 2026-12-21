"""Unit tests for _RuleEngine -- X-only 21-rule non-inverted routing table.

Verifies every rule branch in config/routing-v1.0.yaml (P100 down to P5),
priority ordering, restricted-namespace security, and Audit C-02/C-03/C-05 fixes.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from pred17ator.agents._rule_engine import RuleMatch, _RuleEngine


def _find_repo_root() -> Path:
    current = Path(__file__).resolve().parent
    for _ in range(20):
        if (current / ".git").exists():
            return current
        current = current.parent
    msg = "Could not find repo root"
    raise RuntimeError(msg)


REPO_ROOT = _find_repo_root()
ROUTING_YAML = REPO_ROOT / "config" / "routing-v1.0.yaml"


def _base_vars(**overrides: Any) -> dict[str, Any]:
    """Return a clean baseline state-variable dict matching Supervisor._extract_state_vars."""
    base: dict[str, Any] = {
        "has_draft": False,
        "research_complete": False,
        "safety_approved": False,
        "safety_checked": False,
        "safety_action": "",
        "safety_agent_enabled": False,
        "human_approved": False,
        "human_rejected": False,
        "human_reviewed": False,
        "last_feedback_revise": False,
        "published": False,
        "analytics_complete": False,
        "topic_selected": False,
        "pause_for_topic_selection": False,
        "topic_confirmed": False,
        "visuals_requested": False,
        "has_visuals": False,
        "visual_attempted": False,
        "trends_scanned": False,
        "editor_iterations": 0,
        "editor_critic_limit": 3,
        "researcher_iterations": 0,
        "researcher_limit": 2,
        "safety_iterations": 0,
        "safety_limit": 2,
        "human_editor_iterations": 0,
        "human_editor_limit": 5,
        "critic_score": 0,
        "critic_quality_min": 85,
        "critic_spearman_min": 85,
        "re_invoke_researcher": False,
        "last_node": "",
        "delta_critic_pct": float("inf"),
        "critic_has_run": False,
        "phase3_enabled": False,
    }
    base.update(overrides)
    return base


@pytest.fixture
def engine() -> _RuleEngine:
    return _RuleEngine(ROUTING_YAML)


class TestRuleEngineLoading:
    def test_load_production_config(self, engine: _RuleEngine) -> None:
        assert engine.rules is not None
        assert len(engine.rules) == 21

    def test_default_node_loaded(self, engine: _RuleEngine) -> None:
        assert engine.default_node == "scout"

    def test_rules_sorted_by_priority_descending(self, engine: _RuleEngine) -> None:
        priorities = [r.priority for r in engine.rules]
        assert priorities == sorted(priorities, reverse=True)

    def test_missing_yaml_raises(self, tmp_path: Path) -> None:
        with pytest.raises(FileNotFoundError):
            _RuleEngine(tmp_path / "nonexistent.yaml")

    def test_empty_yaml_no_rules(self, tmp_path: Path) -> None:
        p = tmp_path / "empty.yaml"
        p.write_text("rules: []\ndefault_node: scout\n")
        eng = _RuleEngine(p)
        assert len(eng.rules) == 0


class TestRuleEngineEvaluation:
    """Verify all 21 non-inverted routing rules."""

    RULE_BRANCH_CASES: list[tuple[str, dict[str, Any], str]] = [  # noqa: RUF012
        (
            "P100: published + phase3_enabled -> analyst",
            _base_vars(published=True, phase3_enabled=True),
            "analyst",
        ),
        ("P95: published (phase3 off) -> end", _base_vars(published=True), "end"),
        (
            "P95: published + analytics_complete -> end",
            _base_vars(published=True, phase3_enabled=True, analytics_complete=True),
            "end",
        ),
        (
            "P90: human_rejected + high critic -> end (C-02 fix)",
            _base_vars(has_draft=True, critic_has_run=True, critic_score=92, human_rejected=True),
            "end",
        ),
        (
            "P85: human_approved + low critic -> publisher (C-02 fix)",
            _base_vars(has_draft=True, critic_has_run=True, critic_score=72, human_approved=True),
            "publisher",
        ),
        (
            "P80: human revise + high critic -> editor (C-02 fix)",
            _base_vars(
                has_draft=True, critic_has_run=True, critic_score=92, last_feedback_revise=True
            ),
            "editor",
        ),
        (
            "P75: editor finished -> critic",
            _base_vars(has_draft=True, last_node="editor"),
            "critic",
        ),
        (
            "P70: visuals_requested -> visual",
            _base_vars(has_draft=True, visuals_requested=True),
            "visual",
        ),
        (
            "P65: critic flagged factual error -> researcher",
            _base_vars(
                has_draft=True, last_node="critic", critic_has_run=True, re_invoke_researcher=True
            ),
            "researcher",
        ),
        (
            "P64: researcher patched citations -> editor",
            _base_vars(has_draft=True, last_node="researcher"),
            "editor",
        ),
        (
            "P60: draft not yet evaluated -> critic",
            _base_vars(has_draft=True, critic_has_run=False),
            "critic",
        ),
        (
            "P55: critic < 85 with rounds + delta >= 5 -> editor",
            _base_vars(
                has_draft=True,
                last_node="critic",
                critic_has_run=True,
                critic_score=75,
                delta_critic_pct=10.0,
            ),
            "editor",
        ),
        (
            "P50: safety enabled + unchecked -> safety (C-05 fix)",
            _base_vars(
                has_draft=True,
                critic_has_run=True,
                critic_score=90,
                safety_agent_enabled=True,
                safety_checked=False,
            ),
            "safety",
        ),
        (
            "P48: safety requested revise -> editor",
            _base_vars(
                has_draft=True,
                critic_has_run=True,
                critic_score=90,
                safety_agent_enabled=True,
                safety_checked=True,
                safety_action="revise",
                last_node="safety",
            ),
            "editor",
        ),
        (
            "P47: safety blocked -> human",
            _base_vars(
                has_draft=True,
                critic_has_run=True,
                critic_score=90,
                safety_agent_enabled=True,
                safety_checked=True,
                safety_action="block",
            ),
            "human",
        ),
        (
            "P45: safety approved -> human",
            _base_vars(
                has_draft=True,
                critic_has_run=True,
                critic_score=90,
                safety_agent_enabled=True,
                safety_checked=True,
                safety_approved=True,
            ),
            "human",
        ),
        (
            "P45: safety disabled -> human",
            _base_vars(
                has_draft=True, critic_has_run=True, critic_score=90, safety_agent_enabled=False
            ),
            "human",
        ),
        (
            "P40: critic < 85 and editor limit reached -> human",
            _base_vars(
                has_draft=True,
                critic_has_run=True,
                critic_score=72,
                editor_iterations=3,
                safety_agent_enabled=True,
                safety_checked=True,
            ),
            "human",
        ),
        (
            "P30: research complete, no draft -> writer",
            _base_vars(trends_scanned=True, topic_selected=True, research_complete=True),
            "writer",
        ),
        (
            "P20: topic selected (auto) -> researcher",
            _base_vars(trends_scanned=True, topic_selected=True),
            "researcher",
        ),
        (
            "P15: topic selected + pause_for_topic_selection -> topic_checkpoint",
            _base_vars(
                trends_scanned=True,
                topic_selected=True,
                pause_for_topic_selection=True,
                topic_confirmed=False,
            ),
            "topic_checkpoint",
        ),
        (
            "P20: topic confirmed after checkpoint -> researcher",
            _base_vars(
                trends_scanned=True,
                topic_selected=True,
                pause_for_topic_selection=True,
                topic_confirmed=True,
            ),
            "researcher",
        ),
        ("P10: trends scanned -> topic", _base_vars(trends_scanned=True), "topic"),
        ("P5: initial -> scout", _base_vars(), "scout"),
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
        result = engine.evaluate(state)
        assert result is not None, f"No rule matched for: {desc}"
        assert result.next_node == expected_node, f"Wrong node for {desc}: got {result.next_node}"

    def test_rule_match_contains_rule_id(self, engine: _RuleEngine) -> None:
        result = engine.evaluate(_base_vars())
        assert result is not None
        assert result.rule_id == "P5"

    def test_ambiguous_state_returns_none(self, engine: _RuleEngine) -> None:
        """Draft evaluated >= 85, safety enabled + checked + not approved + non-block/revise."""
        state = _base_vars(
            has_draft=True,
            research_complete=True,
            topic_selected=True,
            trends_scanned=True,
            critic_has_run=True,
            critic_score=95,
            editor_iterations=3,
            safety_agent_enabled=True,
            safety_checked=True,
            safety_approved=False,
            safety_action="revise",
            safety_iterations=2,
            last_node="safety",
        )
        assert engine.evaluate(state) is None


class TestRuleEngineSecurity:
    def test_no_builtins_access(self, tmp_path: Path) -> None:
        p = tmp_path / "evil.yaml"
        p.write_text(
            "rules:\n"
            "  - condition: '__import__(\"os\")'\n"
            "    next_node: scout\n"
            "    priority: 1\n"
            "    description: malicious\n"
            "default_node: scout\n"
        )
        assert _RuleEngine(p).evaluate({}) is None

    def test_no_open_access(self, tmp_path: Path) -> None:
        p = tmp_path / "evil2.yaml"
        p.write_text(
            "rules:\n"
            "  - condition: 'open(\"/etc/passwd\")'\n"
            "    next_node: scout\n"
            "    priority: 1\n"
            "    description: malicious\n"
            "default_node: scout\n"
        )
        assert _RuleEngine(p).evaluate({}) is None


class TestRuleMatchAndPreCompilation:
    def test_rule_match_fields(self) -> None:
        match = RuleMatch(next_node="writer", rule_id="P30", description="test rule", priority=30)
        assert match.next_node == "writer"
        assert match.rule_id == "P30"
        assert match.priority == 30

    def test_conditions_are_compiled(self, engine: _RuleEngine) -> None:
        for rule in engine.rules:
            assert rule.compiled is not None

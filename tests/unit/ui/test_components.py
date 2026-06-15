"""Unit tests for UI component molecules/atoms (Doc #5 §6).

Components render by handing HTML strings to ``st.markdown``.  Per KD-10
these tests **mock** the ``streamlit`` render calls and assert on the
arguments the component passes to ``st.markdown`` — no Streamlit server
is started and no DOM parser is used.

References:
    - Doc #5 §6.1 (Score chip), §6.2 (AgentCard, CycleMeter, CostMeter,
      SafetyBanner)
    - Doc #5 §5.1 (semantic colour tokens)
    - TASK-026 Phase B
    - KD-10 (component tests mock st.* calls)
"""

from __future__ import annotations

from unittest.mock import patch

import pytest

from pred17ator.ui.theme import DesignTokens


def _md_output(mock_markdown: object) -> str:
    """Concatenate every ``body`` passed to mocked ``st.markdown`` calls.

    A component may call ``st.markdown`` more than once; this helper joins
    all positional first-arguments (falling back to the ``body`` kwarg) so
    a test can assert across the full rendered output.
    """
    parts: list[str] = []
    call_list = getattr(mock_markdown, "call_args_list", [])
    for call in call_list:
        args = getattr(call, "args", ())
        kwargs = getattr(call, "kwargs", {}) or {}
        if args:
            parts.append(str(args[0]))
        elif "body" in kwargs:
            parts.append(str(kwargs["body"]))
    return "\n".join(parts)


# ---------------------------------------------------------------------------
# ScoreChip (Doc #5 §6.1)
# ---------------------------------------------------------------------------


class TestScoreChip:
    """render_score_chip colours by traffic-light band (Doc #5 §6.1)."""

    @patch("streamlit.markdown")
    def test_score_chip_low_red(self, mock_markdown: object) -> None:
        from pred17ator.ui.components.score_chip import render_score_chip

        render_score_chip(score=65)
        out = _md_output(mock_markdown)
        assert DesignTokens.COLOR_SEMANTIC_DANGER in out
        assert "red" in out

    @patch("streamlit.markdown")
    def test_score_chip_mid_amber(self, mock_markdown: object) -> None:
        from pred17ator.ui.components.score_chip import render_score_chip

        render_score_chip(score=78)
        out = _md_output(mock_markdown)
        assert DesignTokens.COLOR_SEMANTIC_WARNING in out
        assert "amber" in out

    @patch("streamlit.markdown")
    def test_score_chip_high_green(self, mock_markdown: object) -> None:
        from pred17ator.ui.components.score_chip import render_score_chip

        render_score_chip(score=92)
        out = _md_output(mock_markdown)
        assert DesignTokens.COLOR_SEMANTIC_SUCCESS in out
        assert "green" in out

    @patch("streamlit.markdown")
    def test_score_chip_shows_numeric_score(self, mock_markdown: object) -> None:
        from pred17ator.ui.components.score_chip import render_score_chip

        render_score_chip(score=82)
        out = _md_output(mock_markdown)
        assert "82" in out


# ---------------------------------------------------------------------------
# AgentCard (Doc #5 §6.2)
# ---------------------------------------------------------------------------


class TestAgentCard:
    """render_agent_card renders name, status dot, and active glow."""

    @patch("streamlit.markdown")
    def test_agent_card_renders_name(self, mock_markdown: object) -> None:
        from pred17ator.ui.components.agent_card import render_agent_card

        render_agent_card(name="Writer", status="working")
        out = _md_output(mock_markdown)
        assert "Writer" in out

    @patch("streamlit.markdown")
    def test_agent_card_renders_status(self, mock_markdown: object) -> None:
        from pred17ator.ui.components.agent_card import render_agent_card

        render_agent_card(name="Critic", status="done")
        out = _md_output(mock_markdown)
        assert "done" in out

    @patch("streamlit.markdown")
    def test_agent_card_active_glow(self, mock_markdown: object) -> None:
        from pred17ator.ui.components.agent_card import render_agent_card

        render_agent_card(name="Writer", status="working", is_active=True)
        out_active = _md_output(mock_markdown)
        assert "glow" in out_active
        assert DesignTokens.COLOR_ACCENT_CYAN in out_active

        mock_markdown.reset_mock()
        render_agent_card(name="Writer", status="working", is_active=False)
        out_inactive = _md_output(mock_markdown)
        assert "glow" not in out_inactive


# ---------------------------------------------------------------------------
# CycleMeter (Doc #5 §6.2)
# ---------------------------------------------------------------------------


class TestCycleMeter:
    """render_cycle_meter renders label, fill segments, and guard colours."""

    @patch("streamlit.markdown")
    def test_cycle_meter_renders_label(self, mock_markdown: object) -> None:
        from pred17ator.ui.components.cycle_meter import render_cycle_meter

        render_cycle_meter(label="editor_critic", current=1, max=3)
        out = _md_output(mock_markdown)
        assert "editor_critic" in out

    @patch("streamlit.markdown")
    def test_cycle_meter_2_of_3(self, mock_markdown: object) -> None:
        from pred17ator.ui.components.cycle_meter import render_cycle_meter

        render_cycle_meter(label="editor_critic", current=2, max=3)
        out = _md_output(mock_markdown)
        assert out.count("seg-filled") == 2
        assert out.count("seg-empty") == 1

    @patch("streamlit.markdown")
    def test_cycle_meter_at_guard_amber(self, mock_markdown: object) -> None:
        from pred17ator.ui.components.cycle_meter import render_cycle_meter

        render_cycle_meter(label="editor_critic", current=2, max=3)
        out = _md_output(mock_markdown)
        assert DesignTokens.COLOR_SEMANTIC_WARNING in out

    @patch("streamlit.markdown")
    def test_cycle_meter_at_guard_red(self, mock_markdown: object) -> None:
        from pred17ator.ui.components.cycle_meter import render_cycle_meter

        render_cycle_meter(label="editor_critic", current=3, max=3)
        out = _md_output(mock_markdown)
        assert DesignTokens.COLOR_SEMANTIC_DANGER in out


# ---------------------------------------------------------------------------
# CostMeter (Doc #5 §6.2)
# ---------------------------------------------------------------------------


class TestCostMeter:
    """render_cost_meter renders bar, status colour, and breakdown."""

    @patch("streamlit.markdown")
    def test_cost_meter_normal_under_80pct(self, mock_markdown: object) -> None:
        from pred17ator.ui.components.cost_meter import render_cost_meter

        render_cost_meter(total_usd=5.0, cap_usd=20.0)
        out = _md_output(mock_markdown)
        assert "normal" in out
        assert DesignTokens.COLOR_ACCENT_CYAN in out

    @patch("streamlit.markdown")
    def test_cost_meter_warning_at_80pct(self, mock_markdown: object) -> None:
        from pred17ator.ui.components.cost_meter import render_cost_meter

        render_cost_meter(total_usd=16.0, cap_usd=20.0)
        out = _md_output(mock_markdown)
        assert "warning" in out
        assert DesignTokens.COLOR_SEMANTIC_WARNING in out

    @patch("streamlit.markdown")
    def test_cost_meter_over_cap(self, mock_markdown: object) -> None:
        from pred17ator.ui.components.cost_meter import render_cost_meter

        render_cost_meter(total_usd=21.0, cap_usd=20.0)
        out = _md_output(mock_markdown)
        assert "over" in out
        assert DesignTokens.COLOR_SEMANTIC_DANGER in out

    @patch("streamlit.markdown")
    def test_cost_meter_renders_breakdown(self, mock_markdown: object) -> None:
        from pred17ator.ui.components.cost_meter import render_cost_meter

        render_cost_meter(
            total_usd=10.0,
            cap_usd=20.0,
            agent_costs={"writer": 4.0, "researcher": 6.0},
        )
        out = _md_output(mock_markdown)
        assert "writer" in out
        assert "researcher" in out


# ---------------------------------------------------------------------------
# SafetyBanner (Doc #5 §6.2)
# ---------------------------------------------------------------------------


class TestSafetyBanner:
    """render_safety_banner colours by recommended action and shows flags."""

    @patch("streamlit.markdown")
    def test_safety_banner_block_state(self, mock_markdown: object) -> None:
        from pred17ator.ui.components.safety_banner import render_safety_banner

        render_safety_banner(action="block")
        out = _md_output(mock_markdown)
        assert "block" in out
        assert DesignTokens.COLOR_SEMANTIC_DANGER in out

    @patch("streamlit.markdown")
    def test_safety_banner_revise_state(self, mock_markdown: object) -> None:
        from pred17ator.ui.components.safety_banner import render_safety_banner

        render_safety_banner(action="revise")
        out = _md_output(mock_markdown)
        assert "revise" in out
        assert DesignTokens.COLOR_SEMANTIC_WARNING in out

    @patch("streamlit.markdown")
    def test_safety_banner_pass_state(self, mock_markdown: object) -> None:
        from pred17ator.ui.components.safety_banner import render_safety_banner

        render_safety_banner(action="approve")
        out = _md_output(mock_markdown)
        assert "pass" in out
        assert DesignTokens.COLOR_SEMANTIC_SUCCESS in out

    @patch("streamlit.markdown")
    def test_safety_banner_renders_flags(self, mock_markdown: object) -> None:
        from pred17ator.ui.components.safety_banner import render_safety_banner

        render_safety_banner(
            action="block",
            flags=["hate_speech", "pii_detected"],
        )
        out = _md_output(mock_markdown)
        assert "hate_speech" in out
        assert "pii_detected" in out

    @patch("streamlit.markdown")
    def test_safety_banner_wechat_unsafe(self, mock_markdown: object) -> None:
        from pred17ator.ui.components.safety_banner import render_safety_banner

        render_safety_banner(action="approve", wechat_safe=False)
        out = _md_output(mock_markdown)
        assert "wechat" in out
        assert DesignTokens.COLOR_SEMANTIC_WARNING in out


# ---------------------------------------------------------------------------
# Supplementary edge-case coverage (exercises real error/branch logic)
# ---------------------------------------------------------------------------


class TestComponentEdgeCases:
    """Defensive paths: invalid inputs, optional score, neutral states."""

    def test_agent_card_invalid_status_raises(self) -> None:
        from pred17ator.ui.components.agent_card import render_agent_card

        with pytest.raises(ValueError):
            render_agent_card(name="Writer", status="bogus")

    @patch("streamlit.markdown")
    def test_agent_card_with_score_renders_chip(self, mock_markdown: object) -> None:
        from pred17ator.ui.components.agent_card import render_agent_card

        render_agent_card(name="Critic", status="done", score=90)
        out = _md_output(mock_markdown)
        # Score chip value (90) and green band colour appear alongside card.
        assert "90" in out
        assert DesignTokens.COLOR_SEMANTIC_SUCCESS in out

    def test_safety_banner_invalid_action_raises(self) -> None:
        from pred17ator.ui.components.safety_banner import render_safety_banner

        with pytest.raises(ValueError):
            render_safety_banner(action="explode")

    @patch("streamlit.markdown")
    def test_safety_banner_neutral_action(self, mock_markdown: object) -> None:
        from pred17ator.ui.components.safety_banner import render_safety_banner

        render_safety_banner(action=None)
        out = _md_output(mock_markdown)
        assert "pending" in out
        assert DesignTokens.COLOR_TEXT_MUTED in out

    @patch("streamlit.markdown")
    def test_safety_banner_wechat_safe_shows_green(self, mock_markdown: object) -> None:
        from pred17ator.ui.components.safety_banner import render_safety_banner

        render_safety_banner(action="approve", wechat_safe=True)
        out = _md_output(mock_markdown)
        assert "wechat" in out
        assert DesignTokens.COLOR_SEMANTIC_SUCCESS in out

    @patch("streamlit.markdown")
    def test_safety_banner_passed_tag(self, mock_markdown: object) -> None:
        from pred17ator.ui.components.safety_banner import render_safety_banner

        render_safety_banner(action="approve", passed=True)
        out = _md_output(mock_markdown)
        assert "passed" in out

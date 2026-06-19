"""Unit tests for UI organism components (Doc #5 §6.3).

Organisms compose molecules/atoms into full screen regions.  Per KD-10
these tests mock Streamlit render calls and assert on the arguments.

References:
    - Doc #5 §6.3 (TopicProposalGrid, ReviewPanel, ChatLane), §5.1
    - TASK-026 Phase B continued
    - KD-10 (component tests mock st.* calls)
"""

from __future__ import annotations

from typing import Any
from unittest.mock import MagicMock, patch

from pred17ator.ui.theme import DesignTokens

# --- Helpers -----------------------------------------------------------------


def _md_output(mock_markdown: object) -> str:
    """Concatenate every ``body`` passed to mocked ``st.markdown`` calls."""
    parts: list[str] = []
    for call in getattr(mock_markdown, "call_args_list", []):
        args = getattr(call, "args", ())
        kwargs = getattr(call, "kwargs", {}) or {}
        if args:
            parts.append(str(args[0]))
        elif "body" in kwargs:
            parts.append(str(kwargs["body"]))
    return "\n".join(parts)


def _find_call(mock_fn: object, substring: str) -> Any:
    """Return first mock call whose first arg contains *substring* (or None)."""
    for call in getattr(mock_fn, "call_args_list", []):
        args = getattr(call, "args", ())
        if args and substring in str(args[0]):
            return call
    return None


def _make_columns(n: int) -> list[MagicMock]:
    """Return *n* MagicMock context managers for ``st.columns``."""
    return [MagicMock() for _ in range(n)]


# --- Shared test data --------------------------------------------------------

_PROPOSALS: list[dict[str, Any]] = [
    {
        "title": "AI Trends 2026",
        "angle": "The generative-AI landscape",
        "virality_score": 0.85,
        "mood_alignment": 0.72,
    },
    {
        "title": "Climate Tech Boom",
        "angle": "Carbon-capture startups",
        "virality_score": 0.68,
        "mood_alignment": 0.91,
    },
    {
        "title": "Web3 Revival",
        "angle": "DeFi regulation shifts",
        "virality_score": 0.54,
        "mood_alignment": 0.60,
    },
]

_CRITIC_SCORE: dict[str, Any] = {
    "overall_score": 85.0,
    "rubric": {"accuracy": 90, "clarity": 85, "engagement": 80},
}

_MESSAGES: list[dict[str, Any]] = [
    {"role": "user", "content": "Please write about AI trends."},
    {"role": "assistant", "content": "Drafting the article now.", "agent_name": "Writer"},
    {"role": "user", "content": "Looks good, approve."},
]


# --- TopicProposalGrid (Doc #5 §6.3) -----------------------------------------


class TestTopicProposalGrid:
    """render_topic_proposal_grid renders proposals in a column layout."""

    @patch("streamlit.button")
    @patch("streamlit.markdown")
    @patch("streamlit.columns")
    def test_topic_grid_renders_3_proposals(
        self,
        mock_columns: MagicMock,
        mock_markdown: MagicMock,
        mock_button: MagicMock,
    ) -> None:
        from pred17ator.ui.components.topic_proposal_grid import (
            render_topic_proposal_grid,
        )

        mock_columns.return_value = _make_columns(3)
        render_topic_proposal_grid(_PROPOSALS)

        # st.columns called with 3
        assert mock_columns.call_args.args[0] == 3
        # All three titles appear in the rendered markdown output
        out = _md_output(mock_markdown)
        assert "AI Trends 2026" in out
        assert "Climate Tech Boom" in out
        assert "Web3 Revival" in out

    @patch("streamlit.button")
    @patch("streamlit.markdown")
    @patch("streamlit.columns")
    def test_topic_grid_renders_virality_score(
        self,
        mock_columns: MagicMock,
        mock_markdown: MagicMock,
        mock_button: MagicMock,
    ) -> None:
        from pred17ator.ui.components.topic_proposal_grid import (
            render_topic_proposal_grid,
        )

        mock_columns.return_value = _make_columns(3)
        render_topic_proposal_grid(_PROPOSALS)

        out = _md_output(mock_markdown).lower()
        # "Virality" label present
        assert "virality" in out
        # Each proposal's virality value rendered as percentage
        assert "85%" in out
        assert "68%" in out
        assert "54%" in out

    @patch("streamlit.button")
    @patch("streamlit.markdown")
    @patch("streamlit.columns")
    def test_topic_grid_renders_mood_alignment(
        self,
        mock_columns: MagicMock,
        mock_markdown: MagicMock,
        mock_button: MagicMock,
    ) -> None:
        from pred17ator.ui.components.topic_proposal_grid import (
            render_topic_proposal_grid,
        )

        mock_columns.return_value = _make_columns(3)
        render_topic_proposal_grid(_PROPOSALS)

        out = _md_output(mock_markdown).lower()
        # "Mood" label present
        assert "mood" in out
        # Each proposal's mood-alignment value rendered as percentage
        assert "72%" in out
        assert "91%" in out
        assert "60%" in out

    @patch("streamlit.info")
    def test_topic_grid_empty_shows_message(
        self,
        mock_info: MagicMock,
    ) -> None:
        from pred17ator.ui.components.topic_proposal_grid import (
            render_topic_proposal_grid,
        )

        render_topic_proposal_grid([])

        # st.info called exactly once with a "No proposals" message
        assert mock_info.call_count == 1
        msg = str(mock_info.call_args.args[0])
        assert "No proposals" in msg

    @patch("streamlit.button")
    @patch("streamlit.markdown")
    @patch("streamlit.columns")
    def test_topic_grid_renders_choose_button(
        self,
        mock_columns: MagicMock,
        mock_markdown: MagicMock,
        mock_button: MagicMock,
    ) -> None:
        from pred17ator.ui.components.topic_proposal_grid import (
            render_topic_proposal_grid,
        )

        mock_columns.return_value = _make_columns(3)
        render_topic_proposal_grid(_PROPOSALS)

        # One "Choose" button per proposal card
        assert mock_button.call_count == 3
        for call in mock_button.call_args_list:
            assert "Choose" in str(call.args[0])


# --- ReviewPanel (Doc #5 §6.3) -----------------------------------------------


class TestReviewPanel:
    """render_review_panel composes critic, safety, cost, and actions."""

    @patch("streamlit.markdown")
    @patch("streamlit.button")
    def test_review_panel_renders_critic_score(
        self,
        mock_button: MagicMock,
        mock_markdown: MagicMock,
    ) -> None:
        from pred17ator.ui.components.review_panel import (
            render_review_panel,
        )

        render_review_panel(
            critic_score=_CRITIC_SCORE,
            safety_status={"action": "approve"},
            cost_summary={"total_usd": 5.0, "cap_usd": 20.0},
        )
        out = _md_output(mock_markdown)
        # Overall score 85 rendered (via score chip + rubric)
        assert "85" in out

    @patch("streamlit.markdown")
    @patch("streamlit.button")
    def test_review_panel_renders_safety_banner(
        self,
        mock_button: MagicMock,
        mock_markdown: MagicMock,
    ) -> None:
        from pred17ator.ui.components.review_panel import (
            render_review_panel,
        )

        render_review_panel(
            critic_score=None,
            safety_status={"action": "block"},
            cost_summary={"total_usd": 5.0, "cap_usd": 20.0},
        )
        out = _md_output(mock_markdown)
        # render_safety_banner emits danger colour for "block"
        assert DesignTokens.COLOR_SEMANTIC_DANGER in out

    @patch("streamlit.markdown")
    @patch("streamlit.button")
    def test_review_panel_renders_cost_summary(
        self,
        mock_button: MagicMock,
        mock_markdown: MagicMock,
    ) -> None:
        from pred17ator.ui.components.review_panel import (
            render_review_panel,
        )

        render_review_panel(
            critic_score=None,
            safety_status={"action": "approve"},
            cost_summary={"total_usd": 7.50, "cap_usd": 20.0},
        )
        out = _md_output(mock_markdown)
        # render_cost_meter formats spend as $X.XX
        assert "$7.50" in out

    @patch("streamlit.markdown")
    @patch("streamlit.button")
    def test_review_panel_renders_approve_button(
        self,
        mock_button: MagicMock,
        mock_markdown: MagicMock,
    ) -> None:
        from pred17ator.ui.components.review_panel import (
            render_review_panel,
        )

        callback = MagicMock()
        render_review_panel(
            critic_score=None,
            safety_status={"action": "approve"},
            cost_summary={"total_usd": 5.0, "cap_usd": 20.0},
            on_approve=callback,
        )
        call = _find_call(mock_button, "✅ Approve")
        assert call is not None
        assert call is not None  # button found by label via _find_call

    @patch("streamlit.markdown")
    @patch("streamlit.button")
    def test_review_panel_renders_revise_button(
        self,
        mock_button: MagicMock,
        mock_markdown: MagicMock,
    ) -> None:
        from pred17ator.ui.components.review_panel import (
            render_review_panel,
        )

        callback = MagicMock()
        render_review_panel(
            critic_score=None,
            safety_status={"action": "approve"},
            cost_summary={"total_usd": 5.0, "cap_usd": 20.0},
            on_revise=callback,
        )
        call = _find_call(mock_button, "📝 Revise")
        assert call is not None
        assert call is not None  # button found by label via _find_call

    @patch("streamlit.markdown")
    @patch("streamlit.button")
    def test_review_panel_renders_reject_button(
        self,
        mock_button: MagicMock,
        mock_markdown: MagicMock,
    ) -> None:
        from pred17ator.ui.components.review_panel import (
            render_review_panel,
        )

        callback = MagicMock()
        render_review_panel(
            critic_score=None,
            safety_status={"action": "approve"},
            cost_summary={"total_usd": 5.0, "cap_usd": 20.0},
            on_reject=callback,
        )
        call = _find_call(mock_button, "❌ Reject")
        assert call is not None
        assert call is not None  # button found by label via _find_call

    @patch("streamlit.markdown")
    @patch("streamlit.button")
    def test_review_panel_disable_approve_on_safety_block(
        self,
        mock_button: MagicMock,
        mock_markdown: MagicMock,
    ) -> None:
        from pred17ator.ui.components.review_panel import (
            render_review_panel,
        )

        render_review_panel(
            critic_score=None,
            safety_status={"action": "block"},
            cost_summary={"total_usd": 5.0, "cap_usd": 20.0},
        )
        call = _find_call(mock_button, "✅ Approve")
        assert call is not None
        assert call.kwargs.get("disabled") is True

    @patch("streamlit.markdown")
    @patch("streamlit.button")
    def test_review_panel_renders_critic_rubric(
        self,
        mock_button: MagicMock,
        mock_markdown: MagicMock,
    ) -> None:
        from pred17ator.ui.components.review_panel import (
            render_review_panel,
        )

        render_review_panel(
            critic_score=_CRITIC_SCORE,
            safety_status={"action": "approve"},
            cost_summary={"total_usd": 5.0, "cap_usd": 20.0},
        )
        out = _md_output(mock_markdown).lower()
        # Each rubric criterion label appears in rendered output
        assert "accuracy" in out
        assert "clarity" in out
        assert "engagement" in out

    @patch("streamlit.markdown")
    @patch("streamlit.button")
    def test_review_panel_handles_none_critic_score(
        self,
        mock_button: MagicMock,
        mock_markdown: MagicMock,
    ) -> None:
        from pred17ator.ui.components.review_panel import (
            render_review_panel,
        )

        render_review_panel(
            critic_score=None,
            safety_status={"action": "approve"},
            cost_summary={"total_usd": 5.0, "cap_usd": 20.0},
        )
        out = _md_output(mock_markdown)
        assert "Awaiting review" in out


# --- ChatLane (Doc #5 §6.3) --------------------------------------------------


class TestChatLane:
    """render_chat_lane renders message bubbles and a composer input."""

    @patch("streamlit.chat_input")
    @patch("streamlit.markdown")
    @patch("streamlit.chat_message")
    def test_chat_lane_renders_messages(
        self,
        mock_chat_message: MagicMock,
        mock_markdown: MagicMock,
        mock_chat_input: MagicMock,
    ) -> None:
        from pred17ator.ui.components.chat_lane import render_chat_lane

        mock_chat_message.return_value = MagicMock()
        render_chat_lane(_MESSAGES)

        # One chat_message context per message
        assert mock_chat_message.call_count == 3

    @patch("streamlit.chat_input")
    @patch("streamlit.markdown")
    @patch("streamlit.chat_message")
    def test_chat_lane_renders_user_message(
        self,
        mock_chat_message: MagicMock,
        mock_markdown: MagicMock,
        mock_chat_input: MagicMock,
    ) -> None:
        from pred17ator.ui.components.chat_lane import render_chat_lane

        mock_chat_message.return_value = MagicMock()
        render_chat_lane([{"role": "user", "content": "Hello"}])
        roles = [str(c.args[0]) for c in mock_chat_message.call_args_list]
        assert "user" in roles

    @patch("streamlit.chat_input")
    @patch("streamlit.markdown")
    @patch("streamlit.chat_message")
    def test_chat_lane_renders_assistant_message(
        self,
        mock_chat_message: MagicMock,
        mock_markdown: MagicMock,
        mock_chat_input: MagicMock,
    ) -> None:
        from pred17ator.ui.components.chat_lane import render_chat_lane

        mock_chat_message.return_value = MagicMock()
        render_chat_lane([{"role": "assistant", "content": "Hi there"}])
        roles = [str(c.args[0]) for c in mock_chat_message.call_args_list]
        assert "assistant" in roles

    @patch("streamlit.chat_input")
    @patch("streamlit.markdown")
    def test_chat_lane_empty_shows_placeholder(
        self,
        mock_markdown: MagicMock,
        mock_chat_input: MagicMock,
    ) -> None:
        from pred17ator.ui.components.chat_lane import render_chat_lane

        render_chat_lane([])
        out = _md_output(mock_markdown)
        assert "No messages" in out

    @patch("streamlit.chat_input")
    @patch("streamlit.markdown")
    @patch("streamlit.chat_message")
    def test_chat_lane_renders_composer(
        self,
        mock_chat_message: MagicMock,
        mock_markdown: MagicMock,
        mock_chat_input: MagicMock,
    ) -> None:
        from pred17ator.ui.components.chat_lane import render_chat_lane

        mock_chat_message.return_value = MagicMock()
        render_chat_lane(_MESSAGES)
        assert mock_chat_input.call_count >= 1

    @patch("streamlit.chat_input")
    @patch("streamlit.markdown")
    @patch("streamlit.chat_message")
    def test_chat_lane_renders_agent_monogram(
        self,
        mock_chat_message: MagicMock,
        mock_markdown: MagicMock,
        mock_chat_input: MagicMock,
    ) -> None:
        from pred17ator.ui.components.chat_lane import render_chat_lane

        mock_chat_message.return_value = MagicMock()
        render_chat_lane(
            [
                {
                    "role": "assistant",
                    "content": "Draft",
                    "agent_name": "Writer",
                }
            ]
        )
        out = _md_output(mock_markdown)
        # Agent name appears in the rendered message
        assert "Writer" in out

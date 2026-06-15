"""Unit tests for the Cockpit page ``03_Cockpit.py`` (TASK-026).

Page modules use digit-prefixed filenames per Streamlit's multipage
convention and are loaded with ``importlib``.  All ``st.*`` calls are
mocked per KD-10 — no Streamlit server starts, no DOM is parsed.

References:
    - Doc #5 S-04 (Active Run Cockpit)
    - TASK-026 Phase C-2
    - KD-10 (component/page tests mock st.* calls)
"""

from __future__ import annotations

import copy
from typing import Any
from unittest.mock import MagicMock, patch

from ui._page_fixtures import _load_page

# Read-only template — each test deep-copies via ``with patch(...)``
# so session_state is never shared across tests (Doc #9 §6.4 invariant 3).
_COCKPIT_STATE: dict[str, Any] = {
    "agents": [
        {"name": "Writer", "status": "working"},
        {"name": "Researcher", "status": "done"},
        {"name": "Editor", "status": "idle"},
    ],
    "chat_messages": [
        {"role": "user", "content": "Write about AI"},
        {"role": "assistant", "content": "On it!", "agent_name": "Writer"},
    ],
    "routing_decision": {"next_node": "writer"},
    "iteration_count": {
        "editor_critic": 1,
        "researcher": 0,
        "safety": 0,
        "human_editor": 0,
    },
    "current_draft": {"medium": {"title": "AI Trends 2026"}},
}


class TestCockpitPage:
    """Cockpit page render() shows agents, chat, artefacts, cycle meters."""

    @patch("pred17ator.ui.components.cycle_meter.render_cycle_meter")
    @patch("pred17ator.ui.components.chat_lane.render_chat_lane")
    @patch("pred17ator.ui.components.agent_card.render_agent_card")
    @patch("streamlit.tabs")
    @patch("streamlit.columns")
    @patch("streamlit.markdown")
    def test_cockpit_renders_three_panes(
        self,
        mock_markdown: MagicMock,
        mock_columns: MagicMock,
        mock_tabs: MagicMock,
        mock_agent_card: MagicMock,
        mock_chat_lane: MagicMock,
        mock_cycle_meter: MagicMock,
    ) -> None:
        """Page uses st.columns for a 3-pane layout."""
        with patch(
            "streamlit.session_state",
            new=copy.deepcopy(_COCKPIT_STATE),
        ):
            mock_columns.return_value = [
                MagicMock(),
                MagicMock(),
                MagicMock(),
            ]
            mock_tabs.return_value = [MagicMock() for _ in range(6)]
            page = _load_page("03_Cockpit.py")
            page.render()
        mock_columns.assert_called_once()

    @patch("pred17ator.ui.components.cycle_meter.render_cycle_meter")
    @patch("pred17ator.ui.components.chat_lane.render_chat_lane")
    @patch("pred17ator.ui.components.agent_card.render_agent_card")
    @patch("streamlit.tabs")
    @patch("streamlit.columns")
    @patch("streamlit.markdown")
    def test_cockpit_renders_agent_sidebar(
        self,
        mock_markdown: MagicMock,
        mock_columns: MagicMock,
        mock_tabs: MagicMock,
        mock_agent_card: MagicMock,
        mock_chat_lane: MagicMock,
        mock_cycle_meter: MagicMock,
    ) -> None:
        """Page calls render_agent_card for each agent in session_state."""
        with patch(
            "streamlit.session_state",
            new=copy.deepcopy(_COCKPIT_STATE),
        ):
            mock_columns.return_value = [
                MagicMock(),
                MagicMock(),
                MagicMock(),
            ]
            mock_tabs.return_value = [MagicMock() for _ in range(6)]
            page = _load_page("03_Cockpit.py")
            page.render()
        assert mock_agent_card.call_count == 3

    @patch("pred17ator.ui.components.cycle_meter.render_cycle_meter")
    @patch("pred17ator.ui.components.chat_lane.render_chat_lane")
    @patch("pred17ator.ui.components.agent_card.render_agent_card")
    @patch("streamlit.tabs")
    @patch("streamlit.columns")
    @patch("streamlit.markdown")
    def test_cockpit_renders_chat_lane(
        self,
        mock_markdown: MagicMock,
        mock_columns: MagicMock,
        mock_tabs: MagicMock,
        mock_agent_card: MagicMock,
        mock_chat_lane: MagicMock,
        mock_cycle_meter: MagicMock,
    ) -> None:
        """Page calls render_chat_lane with messages from session_state."""
        with patch(
            "streamlit.session_state",
            new=copy.deepcopy(_COCKPIT_STATE),
        ):
            mock_columns.return_value = [
                MagicMock(),
                MagicMock(),
                MagicMock(),
            ]
            mock_tabs.return_value = [MagicMock() for _ in range(6)]
            page = _load_page("03_Cockpit.py")
            page.render()
        mock_chat_lane.assert_called_once()
        passed_messages = mock_chat_lane.call_args.args[0]
        assert len(passed_messages) == 2
        assert passed_messages[0]["role"] == "user"

    @patch("pred17ator.ui.components.cycle_meter.render_cycle_meter")
    @patch("pred17ator.ui.components.chat_lane.render_chat_lane")
    @patch("pred17ator.ui.components.agent_card.render_agent_card")
    @patch("streamlit.tabs")
    @patch("streamlit.columns")
    @patch("streamlit.markdown")
    def test_cockpit_renders_artefact_tabs(
        self,
        mock_markdown: MagicMock,
        mock_columns: MagicMock,
        mock_tabs: MagicMock,
        mock_agent_card: MagicMock,
        mock_chat_lane: MagicMock,
        mock_cycle_meter: MagicMock,
    ) -> None:
        """Page uses st.tabs for Draft/Visuals/Critique/Safety/Cost/Trace."""
        with patch(
            "streamlit.session_state",
            new=copy.deepcopy(_COCKPIT_STATE),
        ):
            mock_columns.return_value = [
                MagicMock(),
                MagicMock(),
                MagicMock(),
            ]
            mock_tabs.return_value = [MagicMock() for _ in range(6)]
            page = _load_page("03_Cockpit.py")
            page.render()
            tab_names = mock_tabs.call_args.args[0]
        for expected in (
            "Draft",
            "Visuals",
            "Critique",
            "Safety",
            "Cost",
            "Trace",
        ):
            assert expected in tab_names, f"Missing artefact tab: {expected}"

    @patch("pred17ator.ui.components.cycle_meter.render_cycle_meter")
    @patch("pred17ator.ui.components.chat_lane.render_chat_lane")
    @patch("pred17ator.ui.components.agent_card.render_agent_card")
    @patch("streamlit.tabs")
    @patch("streamlit.columns")
    @patch("streamlit.markdown")
    def test_cockpit_renders_cycle_meters(
        self,
        mock_markdown: MagicMock,
        mock_columns: MagicMock,
        mock_tabs: MagicMock,
        mock_agent_card: MagicMock,
        mock_chat_lane: MagicMock,
        mock_cycle_meter: MagicMock,
    ) -> None:
        """Page calls render_cycle_meter for each cycle counter."""
        with patch(
            "streamlit.session_state",
            new=copy.deepcopy(_COCKPIT_STATE),
        ):
            mock_columns.return_value = [
                MagicMock(),
                MagicMock(),
                MagicMock(),
            ]
            mock_tabs.return_value = [MagicMock() for _ in range(6)]
            page = _load_page("03_Cockpit.py")
            page.render()
        assert mock_cycle_meter.call_count == 4

    @patch("pred17ator.ui.components.cycle_meter.render_cycle_meter")
    @patch("pred17ator.ui.components.chat_lane.render_chat_lane")
    @patch("pred17ator.ui.components.agent_card.render_agent_card")
    @patch("streamlit.tabs")
    @patch("streamlit.columns")
    @patch("streamlit.markdown")
    def test_cockpit_renders_active_agent_highlight(
        self,
        mock_markdown: MagicMock,
        mock_columns: MagicMock,
        mock_tabs: MagicMock,
        mock_agent_card: MagicMock,
        mock_chat_lane: MagicMock,
        mock_cycle_meter: MagicMock,
    ) -> None:
        """Active agent from routing_decision gets is_active=True."""
        with patch(
            "streamlit.session_state",
            new=copy.deepcopy(_COCKPIT_STATE),
        ):
            mock_columns.return_value = [
                MagicMock(),
                MagicMock(),
                MagicMock(),
            ]
            mock_tabs.return_value = [MagicMock() for _ in range(6)]
            page = _load_page("03_Cockpit.py")
            page.render()
        writer_calls = [
            c for c in mock_agent_card.call_args_list if c.args and c.args[0] == "Writer"
        ]
        assert len(writer_calls) == 1
        assert writer_calls[0].kwargs.get("is_active") is True
        non_writer_calls = [
            c for c in mock_agent_card.call_args_list if c.args and c.args[0] != "Writer"
        ]
        for call in non_writer_calls:
            assert call.kwargs.get("is_active") is not True

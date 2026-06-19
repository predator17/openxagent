"""Unit tests for the Publish page ``05_Publish.py`` (TASK-026).

Page modules use digit-prefixed filenames per Streamlit's multipage
convention and are loaded with ``importlib``.  All ``st.*`` calls are
mocked per KD-10 — no Streamlit server starts, no DOM is parsed.

References:
    - Doc #5 S-08 (Publish Confirmation)
    - TASK-026 Phase C-2
    - KD-10 (component/page tests mock st.* calls)
"""

from __future__ import annotations

import copy
from typing import Any
from unittest.mock import MagicMock, patch

from ui._page_fixtures import _load_page, _md_output

# Read-only template — each test deep-copies via ``with patch(...)``
# so session_state is never shared across tests (Doc #9 §6.4 invariant 3).
_PUBLISH_STATE: dict[str, Any] = {
    "human_approved": True,
    "published": False,
    "publish_results": [
        {
            "platform": "medium",
            "status": "published",
            "url": "https://medium.com/@user/ai-trends",
            "timestamp": "2026-06-15T10:00:00Z",
        },
        {"platform": "wechat", "status": "pending"},
        {
            "platform": "x",
            "status": "error",
            "error": "Auth failed",
        },
    ],
}


class TestPublishPage:
    """Publish page render() shows tiles, status, rollback, confirmation."""

    @patch("streamlit.info")
    @patch("streamlit.button", return_value=False)
    @patch("streamlit.columns")
    @patch("streamlit.markdown")
    def test_publish_renders_platform_tiles(
        self,
        mock_markdown: MagicMock,
        mock_columns: MagicMock,
        mock_button: MagicMock,
        mock_info: MagicMock,
    ) -> None:
        """Page renders tiles for Medium/WeChat/X platforms."""
        with patch(
            "streamlit.session_state",
            new=copy.deepcopy(_PUBLISH_STATE),
        ):
            mock_columns.return_value = [
                MagicMock(),
                MagicMock(),
                MagicMock(),
            ]
            page = _load_page("05_Publish.py")
            page.render()
        mock_columns.assert_called_once()
        out = _md_output(mock_markdown).lower()
        assert "medium" in out
        assert "wechat" in out

    @patch("streamlit.info")
    @patch("streamlit.button", return_value=False)
    @patch("streamlit.columns")
    @patch("streamlit.markdown")
    def test_publish_renders_status_per_platform(
        self,
        mock_markdown: MagicMock,
        mock_columns: MagicMock,
        mock_button: MagicMock,
        mock_info: MagicMock,
    ) -> None:
        """Each platform shows published/pending/error status."""
        with patch(
            "streamlit.session_state",
            new=copy.deepcopy(_PUBLISH_STATE),
        ):
            mock_columns.return_value = [
                MagicMock(),
                MagicMock(),
                MagicMock(),
            ]
            page = _load_page("05_Publish.py")
            page.render()
        out = _md_output(mock_markdown).lower()
        assert "published" in out
        assert "pending" in out
        assert "error" in out

    def test_publish_renders_rollback_button(self) -> None:
        """Page shows Rollback button within 5-min window."""
        import time

        ss: dict[str, Any] = {
            "human_approved": True,
            "published": True,
            "publish_timestamp": time.time(),
            "publish_results": [
                {
                    "platform": "medium",
                    "status": "published",
                    "url": "https://medium.com/x",
                    "timestamp": "2026-06-15T10:00:00Z",
                },
            ],
        }
        with (
            patch("streamlit.session_state", new=ss),
            patch(
                "streamlit.button",
                return_value=False,
            ) as mock_button,
            patch("streamlit.columns") as mock_cols,
            patch("streamlit.markdown"),
            patch("streamlit.info"),
        ):
            mock_cols.return_value = [
                MagicMock(),
                MagicMock(),
                MagicMock(),
            ]
            page = _load_page("05_Publish.py")
            page.render()
        labels = [str(c.args[0]) if c.args else "" for c in mock_button.call_args_list]
        assert "Rollback" in labels or "↩️ Rollback" in labels

    @patch("streamlit.info")
    @patch("streamlit.button", return_value=False)
    @patch("streamlit.columns")
    @patch("streamlit.markdown")
    def test_publish_renders_confirmation(
        self,
        mock_markdown: MagicMock,
        mock_columns: MagicMock,
        mock_button: MagicMock,
        mock_info: MagicMock,
    ) -> None:
        """Page shows confirmation details (URLs, timestamps)."""
        with patch(
            "streamlit.session_state",
            new=copy.deepcopy(_PUBLISH_STATE),
        ):
            mock_columns.return_value = [
                MagicMock(),
                MagicMock(),
                MagicMock(),
            ]
            page = _load_page("05_Publish.py")
            page.render()
        out = _md_output(mock_markdown)
        assert "medium.com" in out
        assert "2026-06-15" in out

    @patch("streamlit.info")
    @patch("streamlit.button")
    @patch("streamlit.columns")
    @patch("streamlit.markdown")
    @patch("streamlit.session_state", new={})
    def test_publish_empty_state(
        self,
        mock_markdown: MagicMock,
        mock_columns: MagicMock,
        mock_button: MagicMock,
        mock_info: MagicMock,
    ) -> None:
        """No publish data shows 'Nothing to publish yet' message."""
        page = _load_page("05_Publish.py")
        page.render()
        mock_info.assert_called_once()
        msg = str(mock_info.call_args.args[0])
        assert "Nothing to publish" in msg

    @patch("streamlit.info")
    @patch("streamlit.button", return_value=False)
    @patch("streamlit.columns")
    @patch("streamlit.markdown")
    @patch(
        "streamlit.session_state",
        new={"human_approved": True, "published": False},
    )
    def test_publish_renders_publish_button(
        self,
        mock_markdown: MagicMock,
        mock_columns: MagicMock,
        mock_button: MagicMock,
        mock_info: MagicMock,
    ) -> None:
        """Page renders Publish button when approved but not published."""
        mock_columns.return_value = [
            MagicMock(),
            MagicMock(),
            MagicMock(),
        ]
        page = _load_page("05_Publish.py")
        page.render()
        labels = [str(c.args[0]) if c.args else "" for c in mock_button.call_args_list]
        assert "Publish" in labels

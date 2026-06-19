"""conftest for UI tests — mock Streamlit features that require runtime context."""

from unittest.mock import MagicMock

import pytest


@pytest.fixture(autouse=True)
def _mock_streamlit_extras(monkeypatch):
    """Mock st.toast, st.balloons, st.rerun (added in UI wiring fix)."""
    import streamlit as st

    monkeypatch.setattr(st, "toast", MagicMock(), raising=False)
    monkeypatch.setattr(st, "balloons", MagicMock(), raising=False)
    monkeypatch.setattr(st, "rerun", MagicMock(), raising=False)

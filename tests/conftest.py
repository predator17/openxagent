"""Shared pytest configuration and fixtures.

References:
    - Doc #9 §2 (Testing Strategy)
    - Doc #6 §13 (Testing Standards)
"""

from __future__ import annotations

import random
from typing import TYPE_CHECKING

import pytest

from pred17ator.settings import get_settings

if TYPE_CHECKING:
    from pathlib import Path

_LIVE_X_CREDENTIAL_ENV_VARS = (
    "PRED17_X_OAUTH2_ACCESS_TOKEN",
    "X_OAUTH2_ACCESS_TOKEN",
    "PRED17_X_OAUTH2_REFRESH_TOKEN",
    "X_OAUTH2_REFRESH_TOKEN",
    "PRED17_X_API_KEY",
    "X_API_KEY",
    "PRED17_X_API_SECRET",
    "X_API_SECRET",
    "PRED17_X_ACCESS_TOKEN",
    "X_ACCESS_TOKEN",
    "PRED17_X_ACCESS_TOKEN_SECRET",
    "PRED17_X_ACCESS_SECRET",
    "X_ACCESS_TOKEN_SECRET",
    "X_ACCESS_SECRET",
)


@pytest.fixture(autouse=True)
def _seed_random() -> None:
    """Pin random seeds for deterministic test execution (R-TEST-05)."""
    random.seed(0)


@pytest.fixture(autouse=True)
def _isolate_live_x_credentials(
    request: pytest.FixtureRequest,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """Hermetically isolate unit/security/UI tests from local x_tokens.sqlite & live X env creds.

    Prevents any non-``@pytest.mark.live_llm`` test from accidentally reading a
    developer's live OAuth 2.0 token store in the repo root and posting test
    content to a real X account.
    """
    if request.node.get_closest_marker("live_llm") is not None:
        return

    monkeypatch.setenv("PRED17_X_TOKEN_STORE_PATH", str(tmp_path / "isolated_x_tokens.sqlite"))
    for var in _LIVE_X_CREDENTIAL_ENV_VARS:
        monkeypatch.delenv(var, raising=False)
    get_settings.cache_clear()

"""Shared pytest configuration and fixtures.

Provides deterministic seeding and hermetic environment/storage isolation so
non-``live_llm`` tests can never read or mutate live credentials or ``data/``.
"""

from __future__ import annotations

import random
from typing import TYPE_CHECKING

import pytest

from pred17ator.settings import get_settings
from pred17ator.tools.idempotency import reset_ledger

if TYPE_CHECKING:
    from collections.abc import Iterator
    from pathlib import Path

_LIVE_X_CREDENTIAL_ENV_VARS = (
    "PRED17_X_OAUTH2_ACCESS_TOKEN",
    "X_OAUTH2_ACCESS_TOKEN",
    "PRED17_X_OAUTH2_REFRESH_TOKEN",
    "X_OAUTH2_REFRESH_TOKEN",
    "PRED17_X_OAUTH2_CLIENT_ID",
    "X_OAUTH2_CLIENT_ID",
    "PRED17_X_OAUTH2_CLIENT_SECRET",
    "X_OAUTH2_CLIENT_SECRET",
    "PRED17_X_BEARER_TOKEN",
    "X_BEARER_TOKEN",
    "PRED17_X_API_KEY",
    "X_API_KEY",
    "PRED17_X_API_SECRET",
    "X_API_SECRET",
    "PRED17_X_ACCESS_TOKEN",
    "X_ACCESS_TOKEN",
    "PRED17_X_ACCESS_TOKEN_SECRET",
    "X_ACCESS_TOKEN_SECRET",
    "PRED17_X_ACCESS_SECRET",
    "X_ACCESS_SECRET",
    "HTTPS_PROXY",
    "HTTP_PROXY",
    "https_proxy",
    "http_proxy",
    "OPENROUTER_API_KEY",
    "PRED17_OPENROUTER_API_KEY",
    "GEMINI_API_KEY",
    "PRED17_GEMINI_API_KEY",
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
) -> Iterator[None]:
    """Hermetically isolate non-``live_llm`` tests from live creds, proxies, and ``data/``.

    Redirects all persistent storage env vars under ``tmp_path`` and scrubs live
    X/LLM/proxy env vars so no unit, integration, UI, or security test can touch
    a developer's ``data/`` directory or post to a real external account.
    Tests that explicitly inspect default ``Settings()`` values can clear these
    env vars with ``monkeypatch.delenv`` cleanly.
    """
    if request.node.get_closest_marker("live_llm") is not None:
        yield
        return

    for var in _LIVE_X_CREDENTIAL_ENV_VARS:
        monkeypatch.delenv(var, raising=False)

    isolated_data = tmp_path / "data"
    monkeypatch.setenv("PRED17_DATA_DIR", str(isolated_data))
    monkeypatch.setenv("PRED17_CAMPAIGNS_DB_PATH", str(isolated_data / "campaigns.sqlite"))
    monkeypatch.setenv(
        "PRED17_CHECKPOINTER__SQLITE_PATH", str(isolated_data / "checkpoints.sqlite")
    )
    monkeypatch.setenv("PRED17_COST_LEDGER_PATH", str(isolated_data / "cost_ledger.sqlite"))
    monkeypatch.setenv("PRED17_CHROMA_PATH", str(isolated_data / "chroma"))
    monkeypatch.setenv("PRED17_DRAFTS_DIR", str(isolated_data / "drafts"))
    monkeypatch.setenv("PRED17_X_TOKEN_STORE_PATH", str(isolated_data / "x_tokens.sqlite"))

    get_settings.cache_clear()
    reset_ledger()
    try:
        yield
    finally:
        get_settings.cache_clear()
        reset_ledger()

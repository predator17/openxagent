"""Shared pytest configuration and fixtures.

Provides deterministic seeding and hermetic environment/storage isolation so
non-``live_llm`` tests can never read or mutate live credentials or ``data/``.
"""

from __future__ import annotations

import random
from typing import TYPE_CHECKING

import pytest

from openxagent.settings import get_settings
from openxagent.tools.idempotency import reset_ledger

if TYPE_CHECKING:
    from collections.abc import Iterator
    from pathlib import Path

_LIVE_X_CREDENTIAL_ENV_VARS = (
    # Primary OPENXAGENT_* credential & auth env vars
    "OPENXAGENT_X_OAUTH2_ACCESS_TOKEN",
    "OPENXAGENT_X_OAUTH2_REFRESH_TOKEN",
    "OPENXAGENT_X_OAUTH2_CLIENT_ID",
    "OPENXAGENT_X_OAUTH2_CLIENT_SECRET",
    "OPENXAGENT_X_OAUTH2_REDIRECT_URI",
    "OPENXAGENT_X_BEARER_TOKEN",
    "OPENXAGENT_X_API_KEY",
    "OPENXAGENT_X_API_SECRET",
    "OPENXAGENT_X_ACCESS_TOKEN",
    "OPENXAGENT_X_ACCESS_TOKEN_SECRET",
    "OPENXAGENT_X_ACCESS_SECRET",
    "OPENXAGENT_OPENROUTER_API_KEY",
    "OPENXAGENT_GEMINI_API_KEY",
    "OPENXAGENT_STUDIO_API_TOKEN",
    "OPENXAGENT_HMAC_SECRET",
    # Legacy PRED17_* credential, auth, and storage env vars (prevent host leakage)
    "PRED17_X_OAUTH2_ACCESS_TOKEN",
    "PRED17_X_OAUTH2_REFRESH_TOKEN",
    "PRED17_X_OAUTH2_CLIENT_ID",
    "PRED17_X_OAUTH2_CLIENT_SECRET",
    "PRED17_X_OAUTH2_REDIRECT_URI",
    "PRED17_X_BEARER_TOKEN",
    "PRED17_X_API_KEY",
    "PRED17_X_API_SECRET",
    "PRED17_X_ACCESS_TOKEN",
    "PRED17_X_ACCESS_TOKEN_SECRET",
    "PRED17_X_ACCESS_SECRET",
    "PRED17_OPENROUTER_API_KEY",
    "PRED17_GEMINI_API_KEY",
    "PRED17_STUDIO_API_TOKEN",
    "PRED17_HMAC_SECRET",
    "PRED17_DATA_DIR",
    "PRED17_CAMPAIGNS_DB_PATH",
    "PRED17_CHECKPOINTER__BACKEND",
    "PRED17_CHECKPOINTER__SQLITE_PATH",
    "PRED17_CHECKPOINTER__POSTGRES_DSN",
    "PRED17_COST_LEDGER_PATH",
    "PRED17_CHROMA_PATH",
    "PRED17_DRAFTS_DIR",
    "PRED17_X_TOKEN_STORE_PATH",
    "PRED17_COST_CAP_USD",
    "PRED17_GLOBAL_COST_CAP_USD",
    "PRED17_ENV",
    "PRED17_BASE_URL",
    "PRED17_MEMORY_EMBEDDING",
    "PRED17_X_SEARCH_BACKEND",
    "PRED17_GROK_X_SEARCH_MODEL",
    "PRED17_LANGFUSE_PUBLIC_KEY",
    "PRED17_LANGFUSE_SECRET_KEY",
    "PRED17_LANGFUSE_HOST",
    # Unprefixed provider & proxy env vars
    "X_OAUTH2_ACCESS_TOKEN",
    "X_OAUTH2_REFRESH_TOKEN",
    "X_OAUTH2_CLIENT_ID",
    "X_OAUTH2_CLIENT_SECRET",
    "X_OAUTH2_REDIRECT_URI",
    "X_BEARER_TOKEN",
    "X_API_KEY",
    "X_API_SECRET",
    "X_ACCESS_TOKEN",
    "X_ACCESS_TOKEN_SECRET",
    "X_ACCESS_SECRET",
    "HTTPS_PROXY",
    "HTTP_PROXY",
    "https_proxy",
    "http_proxy",
    "OPENROUTER_API_KEY",
    "GEMINI_API_KEY",
    "GOOGLE_API_KEY",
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
    ``OPENXAGENT_*``, legacy ``PRED17_*``, and unprefixed X/LLM/proxy env vars
    so no unit, integration, UI, or security test can touch a developer's
    ``data/`` directory or post to a real external account. Tests that explicitly
    inspect default ``Settings()`` values can clear these env vars with
    ``monkeypatch.delenv`` cleanly.
    """
    if request.node.get_closest_marker("live_llm") is not None:
        yield
        return

    for var in _LIVE_X_CREDENTIAL_ENV_VARS:
        monkeypatch.delenv(var, raising=False)

    isolated_data = tmp_path / "data"
    monkeypatch.setenv("OPENXAGENT_DATA_DIR", str(isolated_data))
    monkeypatch.setenv("OPENXAGENT_CAMPAIGNS_DB_PATH", str(isolated_data / "campaigns.sqlite"))
    monkeypatch.setenv(
        "OPENXAGENT_CHECKPOINTER__SQLITE_PATH", str(isolated_data / "checkpoints.sqlite")
    )
    monkeypatch.setenv("OPENXAGENT_COST_LEDGER_PATH", str(isolated_data / "cost_ledger.sqlite"))
    monkeypatch.setenv("OPENXAGENT_CHROMA_PATH", str(isolated_data / "chroma"))
    monkeypatch.setenv("OPENXAGENT_DRAFTS_DIR", str(isolated_data / "drafts"))
    monkeypatch.setenv("OPENXAGENT_X_TOKEN_STORE_PATH", str(isolated_data / "x_tokens.sqlite"))

    get_settings.cache_clear()
    reset_ledger()
    try:
        yield
    finally:
        get_settings.cache_clear()
        reset_ledger()

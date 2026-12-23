"""Unit tests for typed runtime ``Settings``, ``data/`` defaults, and resolvers.

Covers:
    - ``Settings`` defaults (``data/`` paths, unified OpenRouter models, $5 caps).
    - Environment variable overrides and ``get_settings()`` caching.
    - Secret redaction in ``repr(Settings)``.
    - ``resolve_data_path()`` legacy-root fallback + warning log + ``:memory:``.
    - Centralized credential resolvers (``resolve_openrouter_api_key``,
      ``resolve_gemini_api_key``, ``resolve_x_bearer_token``).
"""

from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING

from pred17ator.config.models import CheckpointerConfig
from pred17ator.settings import (
    Settings,
    get_settings,
    resolve_data_path,
    resolve_gemini_api_key,
    resolve_openrouter_api_key,
    resolve_x_bearer_token,
)

if TYPE_CHECKING:
    import pytest

_DEFAULT_ENV_VARS = (
    "PRED17_DATA_DIR",
    "PRED17_CAMPAIGNS_DB_PATH",
    "PRED17_DRAFTS_DIR",
    "PRED17_X_TOKEN_STORE_PATH",
    "PRED17_CHROMA_PATH",
    "PRED17_COST_LEDGER_PATH",
    "PRED17_CHECKPOINTER__BACKEND",
    "PRED17_CHECKPOINTER__SQLITE_PATH",
    "PRED17_LLM_PROVIDER",
    "PRED17_THINKING_LEVEL",
    "PRED17_COST_CAP_USD",
    "PRED17_GLOBAL_COST_CAP_USD",
    "PRED17_REASONING_MODEL",
    "PRED17_IMAGE_MODEL",
    "PRED17_VIDEO_MODEL",
    "PRED17_VISUAL_PROVIDER",
    "PRED17_VIDEO_PROVIDER",
    "PRED17_GROK_X_SEARCH_MODEL",
    "PRED17_X_SEARCH_BACKEND",
)


class TestApplicationSettings:
    """Verify typed Settings defaults, env overrides, caching, and repr safety."""

    def test_defaults_unified_data_paths_and_5_usd_caps(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        for var in _DEFAULT_ENV_VARS:
            monkeypatch.delenv(var, raising=False)

        s = Settings(_env_file=None)
        assert s.data_dir == "data"
        assert s.campaigns_db_path == "data/campaigns.sqlite"
        assert s.drafts_dir == "data/drafts"
        assert s.x_token_store_path == "data/x_tokens.sqlite"  # noqa: S105
        assert s.chroma_path == "./data/chroma"
        assert s.cost_ledger_path == "data/cost_ledger.sqlite"
        assert isinstance(s.checkpointer, CheckpointerConfig)
        assert s.checkpointer.backend == "sqlite"
        assert s.checkpointer.sqlite_path == "data/checkpoints.sqlite"
        assert s.llm_provider == "openrouter"
        assert s.thinking_level == "max"
        assert s.reasoning_model == "google/gemini-4-neon"
        assert s.image_model == "google/gemini-nano-banana-3"
        assert s.video_model == "google/gemini-omni-1.2-flash"
        assert s.grok_x_search_model == "x-ai/grok-4.7"
        assert s.x_search_backend == "auto"
        assert s.cost_cap_usd == 5.0
        assert s.global_cost_cap_usd == 5.0
        assert not hasattr(s, "publisher_drafts_dir")

    def test_env_overrides_checkpointer_and_search(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setenv("PRED17_CHECKPOINTER__SQLITE_PATH", "var/checkpoints/from_env.db")
        monkeypatch.setenv("PRED17_GROK_X_SEARCH_MODEL", "x-ai/grok-4.7-beta")
        monkeypatch.setenv("PRED17_X_SEARCH_BACKEND", "grok")

        s = Settings(_env_file=None)
        assert s.checkpointer.sqlite_path == "var/checkpoints/from_env.db"
        assert s.grok_x_search_model == "x-ai/grok-4.7-beta"
        assert s.x_search_backend == "grok"

    def test_get_settings_caches_singleton(self) -> None:
        get_settings.cache_clear()
        s1 = get_settings()
        s2 = get_settings()
        assert s1 is s2
        assert isinstance(s1, Settings)

    def test_secrets_excluded_from_repr(self) -> None:
        s = Settings(
            _env_file=None,
            openrouter_api_key="test-secret-key-xyz",  # pragma: allowlist secret
            gemini_api_key="test-gemini-secret-abc",  # pragma: allowlist secret
            hmac_secret="test-hmac-secret",  # noqa: S106  # pragma: allowlist secret
        )
        rendered = repr(s)
        assert "test-secret-key-xyz" not in rendered
        assert "test-gemini-secret-abc" not in rendered
        assert "test-hmac-secret" not in rendered


class TestResolveDataPath:
    """Wave 2B: resolve_data_path() data/ defaults and legacy root fallback."""

    def test_returns_default_data_path_when_neither_exists(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.chdir(tmp_path)
        assert resolve_data_path("data/campaigns.sqlite", "campaigns.sqlite") == Path(
            "data/campaigns.sqlite"
        )

    def test_falls_back_to_legacy_root_when_data_missing_and_legacy_exists(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.chdir(tmp_path)
        legacy = tmp_path / "campaigns.sqlite"
        legacy.write_text("legacy-db", encoding="utf-8")

        resolved = resolve_data_path("data/campaigns.sqlite", "campaigns.sqlite")
        assert resolved == Path("campaigns.sqlite")

    def test_prefers_data_path_when_both_exist(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.chdir(tmp_path)
        (tmp_path / "campaigns.sqlite").write_text("legacy", encoding="utf-8")
        (tmp_path / "data").mkdir()
        (tmp_path / "data" / "campaigns.sqlite").write_text("migrated", encoding="utf-8")

        resolved = resolve_data_path("data/campaigns.sqlite", "campaigns.sqlite")
        assert resolved == Path("data/campaigns.sqlite")

    def test_custom_configured_path_never_falls_back(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.chdir(tmp_path)
        (tmp_path / "campaigns.sqlite").write_text("legacy", encoding="utf-8")

        resolved = resolve_data_path("custom/state.sqlite", "campaigns.sqlite")
        assert resolved == Path("custom/state.sqlite")

    def test_memory_sqlite_path_preserved(self) -> None:
        assert resolve_data_path(":memory:", "checkpoints.sqlite") == Path(":memory:")


class TestCredentialResolvers:
    """Wave 2B: centralized API key & bearer token resolution precedence."""

    def test_resolve_openrouter_api_key_precedence(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.delenv("PRED17_OPENROUTER_API_KEY", raising=False)
        monkeypatch.delenv("OPENROUTER_API_KEY", raising=False)
        assert resolve_openrouter_api_key() is None

        monkeypatch.setenv("OPENROUTER_API_KEY", "generic-or-key")
        assert resolve_openrouter_api_key() == "generic-or-key"

        monkeypatch.setenv("PRED17_OPENROUTER_API_KEY", "prefixed-or-key")
        assert resolve_openrouter_api_key() == "prefixed-or-key"

        s = Settings(_env_file=None, openrouter_api_key="settings-or-key")
        assert resolve_openrouter_api_key(s) == "settings-or-key"
        assert resolve_openrouter_api_key(s, explicit="explicit-or-key") == "explicit-or-key"

    def test_resolve_gemini_api_key_precedence(self, monkeypatch: pytest.MonkeyPatch) -> None:
        for var in ("PRED17_GEMINI_API_KEY", "GEMINI_API_KEY", "GOOGLE_API_KEY"):
            monkeypatch.delenv(var, raising=False)
        assert resolve_gemini_api_key() is None

        monkeypatch.setenv("GOOGLE_API_KEY", "google-key")
        assert resolve_gemini_api_key() == "google-key"

        monkeypatch.setenv("GEMINI_API_KEY", "gemini-key")
        assert resolve_gemini_api_key() == "gemini-key"

        monkeypatch.setenv("PRED17_GEMINI_API_KEY", "pred17-gemini-key")
        assert resolve_gemini_api_key() == "pred17-gemini-key"

        s = Settings(_env_file=None, gemini_api_key="settings-gemini-key")
        assert resolve_gemini_api_key(s) == "settings-gemini-key"
        assert resolve_gemini_api_key(s, explicit="explicit-gemini-key") == "explicit-gemini-key"

    def test_resolve_x_bearer_token_precedence(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.delenv("PRED17_X_BEARER_TOKEN", raising=False)
        monkeypatch.delenv("X_BEARER_TOKEN", raising=False)
        assert resolve_x_bearer_token() is None

        monkeypatch.setenv("X_BEARER_TOKEN", "raw-bearer")
        assert resolve_x_bearer_token() == "raw-bearer"

        monkeypatch.setenv("PRED17_X_BEARER_TOKEN", "pred17-bearer")
        assert resolve_x_bearer_token() == "pred17-bearer"

        s = Settings(_env_file=None, x_bearer_token="settings-bearer")  # noqa: S106
        assert resolve_x_bearer_token(s) == "settings-bearer"
        assert resolve_x_bearer_token(s, explicit="explicit-bearer") == "explicit-bearer"

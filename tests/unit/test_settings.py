"""Tests for settings.py — typed configuration loading (E-3, TASK-027).

Closes the TASK-006 CN-1 / TASK-025 DD-3 carry-over: ``settings.py`` was
dead code (nothing imported it). TASK-027 wires ``CheckpointerConfig``
into a real ``Settings`` model so the checkpointer factory has a typed
config source and ``settings.py`` is no longer dead.

References:
    - PRD §Configuration Versioning
    - Doc #6 §16
    - ADR-0008 (SqliteSaver MVP -> Postgres prod)
"""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    import pytest


class TestSettings:
    """E-3 — settings.py exposes a typed Settings model with a
    checkpointer config, loadable from env vars."""

    def test_settings_importable(self) -> None:
        """settings.py must expose a Settings class (no longer dead code)."""
        from pred17ator.settings import Settings

        assert Settings is not None

    def test_settings_has_checkpointer_field(self) -> None:
        """Settings must carry a CheckpointerConfig (E-3 wire-in)."""
        from pred17ator.config.models import CheckpointerConfig
        from pred17ator.settings import Settings

        s = Settings()
        assert isinstance(s.checkpointer, CheckpointerConfig)

    def test_settings_default_backend_is_sqlite(self) -> None:
        """Default checkpointer backend is sqlite (ADR-0008 MVP)."""
        from pred17ator.settings import Settings

        s = Settings()
        assert s.checkpointer.backend == "sqlite"

    def test_settings_reads_env_overrides(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """Env vars override the sqlite path (productionization hook)."""
        from pred17ator.settings import Settings

        monkeypatch.setenv("PRED17_CHECKPOINTER__SQLITE_PATH", "var/checkpoints/from_env.db")
        s = Settings()
        assert s.checkpointer.sqlite_path == "var/checkpoints/from_env.db"

    def test_get_settings_caches_singleton(self) -> None:
        """get_settings() returns a cached instance (avoid re-parsing)."""
        from pred17ator.settings import Settings, get_settings

        # Reset any cached singleton from earlier tests.
        get_settings.cache_clear()
        s1 = get_settings()
        s2 = get_settings()
        assert s1 is s2
        assert isinstance(s1, Settings)

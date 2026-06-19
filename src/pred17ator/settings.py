"""Pydantic-Settings configuration — typed runtime settings.

Closes the TASK-006 CN-1 / TASK-025 DD-3 carry-over: this module was
previously a docstring-only stub (dead code). TASK-027 wires the
checkpointer configuration into a real ``Settings`` model so
:func:`pred17ator.graph.checkpointer.create_checkpointer` has a typed
config source, and this module is no longer dead.

Env-var overrides (prefix ``PRED17_``):

    * ``PRED17_CHECKPOINTER__BACKEND``      — ``sqlite`` (default) | ``postgres``
    * ``PRED17_CHECKPOINTER__SQLITE_PATH``  — sqlite DB path (default ``checkpoints.sqlite``)
    * ``PRED17_CHECKPOINTER__POSTGRES_DSN`` — Postgres DSN (Phase 2 / TASK-044)
    * ``PRED17_PUBLISHER_DRAFTS_DIR``       — local Drafts folder for failed-publish
      rollback (FR-10.4 / FR-17.5). Empty disables the safety net (CI default).

References:
    - PRD §Configuration Versioning
    - Doc #6 §16
    - ADR-0008 (SqliteSaver MVP -> Postgres prod)
"""

from __future__ import annotations

from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict

from pred17ator.config.models import CheckpointerConfig


class Settings(BaseSettings):  # type: ignore[misc]
    """Top-level typed runtime settings.

    Nested models (e.g. :class:`CheckpointerConfig`) are populated from
    environment variables using pydantic-settings' double-underscore
    nested-field syntax (``PRED17_CHECKPOINTER__SQLITE_PATH``).
    """

    model_config = SettingsConfigDict(
        env_prefix="PRED17_",
        env_nested_delimiter="__",
        extra="ignore",
        case_sensitive=False,
    )

    checkpointer: CheckpointerConfig = CheckpointerConfig()
    # FR-10.4 / FR-17.5: local folder where failed publishes are saved with a
    # full error report before rollback. Empty string disables the safety net
    # (CI default); production MUST set PRED17_PUBLISHER_DRAFTS_DIR.
    publisher_drafts_dir: str = ""


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Return a cached :class:`Settings` singleton.

    Parsing happens once per process; call :func:`get_settings.cache_clear`
    to force a re-parse (e.g. in tests that mutate environment variables).
    """
    return Settings()

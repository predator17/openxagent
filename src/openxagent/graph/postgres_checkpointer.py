"""Postgres checkpointer factory (ADR-0008).

Provides sync and async Postgres checkpointer factories driven by typed
:class:`openxagent.settings.Settings` (or explicit DSN override).
"""

from __future__ import annotations

import os
from typing import TYPE_CHECKING

import structlog

if TYPE_CHECKING:
    from langgraph.checkpoint.base import BaseCheckpointSaver

logger = structlog.get_logger(__name__)


def _first_env(*names: str, default: str = "") -> str:
    """Return the first non-empty environment variable value from *names*."""
    for name in names:
        val = os.environ.get(name, "").strip()
        if val:
            return val
    return default


def create_prod_checkpointer(
    dsn: str | None = None,
) -> BaseCheckpointSaver[str]:
    """Create a synchronous checkpointer driven by environment/settings."""
    backend = _first_env(
        "OPENXAGENT_CHECKPOINTER__BACKEND",
        "PRED17_CHECKPOINTER__BACKEND",
        default="sqlite",
    )
    effective_dsn = (
        dsn
        or _first_env(
            "OPENXAGENT_CHECKPOINTER__POSTGRES_DSN",
            "PRED17_CHECKPOINTER__POSTGRES_DSN",
        )
        or None
    )

    if backend == "postgres" or effective_dsn:
        if not effective_dsn:
            raise ValueError(
                "Postgres backend selected but no DSN provided. "
                "Set OPENXAGENT_CHECKPOINTER__POSTGRES_DSN."
            )
        return _create_postgres_saver(effective_dsn)

    from openxagent.graph.checkpointer import create_sqlite_checkpointer

    db_path = _first_env(
        "OPENXAGENT_CHECKPOINTER__SQLITE_PATH",
        "PRED17_CHECKPOINTER__SQLITE_PATH",
        default="data/checkpoints.sqlite",
    )
    return create_sqlite_checkpointer(db_path)


async def create_async_prod_checkpointer(
    dsn: str | None = None,
) -> BaseCheckpointSaver[str]:
    """Create an async-capable checkpointer (AsyncSqliteSaver or AsyncPostgresSaver)."""
    backend = _first_env(
        "OPENXAGENT_CHECKPOINTER__BACKEND",
        "PRED17_CHECKPOINTER__BACKEND",
        default="sqlite",
    )
    effective_dsn = (
        dsn
        or _first_env(
            "OPENXAGENT_CHECKPOINTER__POSTGRES_DSN",
            "PRED17_CHECKPOINTER__POSTGRES_DSN",
        )
        or None
    )

    if backend == "postgres" or effective_dsn:
        if not effective_dsn:
            raise ValueError(
                "Postgres backend selected but no DSN provided. "
                "Set OPENXAGENT_CHECKPOINTER__POSTGRES_DSN."
            )
        return await create_async_postgres_saver(effective_dsn)

    from openxagent.graph.checkpointer import create_async_sqlite_checkpointer

    db_path = _first_env(
        "OPENXAGENT_CHECKPOINTER__SQLITE_PATH",
        "PRED17_CHECKPOINTER__SQLITE_PATH",
        default="data/checkpoints.sqlite",
    )
    return await create_async_sqlite_checkpointer(db_path)


def _create_postgres_saver(dsn: str) -> BaseCheckpointSaver[str]:
    """Create a synchronous Postgres-backed checkpointer."""
    try:
        from langgraph.checkpoint.postgres import PostgresSaver
        import psycopg

        from openxagent.graph.checkpointer import build_checkpoint_serializer

        conn = psycopg.connect(dsn)
        saver = PostgresSaver(conn, serde=build_checkpoint_serializer())
        saver.setup()
        logger.info("postgres_checkpointer_created", backend="postgres")
        return saver  # type: ignore[no-any-return]
    except ImportError:
        raise ImportError(
            "Postgres checkpointer requires 'langgraph-checkpoint-postgres' "
            "and 'psycopg'. Install with: uv add langgraph-checkpoint-postgres psycopg"
        ) from None


async def create_async_postgres_saver(dsn: str) -> BaseCheckpointSaver[str]:
    """Create an async Postgres-backed checkpointer."""
    try:
        from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver
        import psycopg

        from openxagent.graph.checkpointer import build_checkpoint_serializer

        conn = await psycopg.AsyncConnection.connect(dsn)
        saver = AsyncPostgresSaver(conn, serde=build_checkpoint_serializer())
        await saver.setup()
        logger.info("async_postgres_checkpointer_created", backend="postgres")
        return saver  # type: ignore[no-any-return]
    except ImportError:
        raise ImportError(
            "Async Postgres checkpointer requires 'langgraph-checkpoint-postgres' "
            "and 'psycopg'. Install with: uv add langgraph-checkpoint-postgres psycopg"
        ) from None


def migrate_sqlite_to_postgres(
    sqlite_path: str,
    postgres_dsn: str,
) -> int:
    """Migrate checkpoints from Sqlite to Postgres (deferred)."""
    _ = (sqlite_path, postgres_dsn)
    raise NotImplementedError(
        "sqlite->postgres checkpoint migration is not implemented; "
        "use a fresh Postgres DB or dump/restore checkpoints directly."
    )

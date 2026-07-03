"""Postgres checkpointer factory (TASK-044).

Production-grade Postgres checkpointer per ADR-0008. The SqliteSaver
(MVP, TASK-027) handles Phase 1; this factory provides the Postgres
path for Phase 3 concurrent sessions. Uses an env-driven factory so
the backend is selected at deployment time without code changes.

References:
    - ADR-0008 (SqliteSaver MVP -> Postgres prod)
    - HLD §16
    - Doc #11 §13 (Scaling) + §11 (Restore & DR)
"""

from __future__ import annotations

import os
from typing import TYPE_CHECKING

import structlog

if TYPE_CHECKING:
    from langgraph.checkpoint.base import BaseCheckpointSaver

logger = structlog.get_logger(__name__)


def create_prod_checkpointer(
    dsn: str | None = None,
) -> BaseCheckpointSaver:
    """Create a production checkpointer driven by environment config.

    Selects Postgres when ``PRED17_CHECKPOINTER__BACKEND=postgres``
    (or DSN is provided); falls back to SqliteSaver otherwise.

    Args:
        dsn: optional Postgres connection string override.

    Returns:
        A BaseCheckpointSaver instance.

    Raises:
        ValueError: if the Postgres backend is selected without a DSN.
        ImportError: if Postgres deps not installed.
    """
    backend = os.environ.get("PRED17_CHECKPOINTER__BACKEND", "sqlite")
    effective_dsn = dsn or os.environ.get("PRED17_CHECKPOINTER__POSTGRES_DSN")

    if backend == "postgres" or effective_dsn:
        if not effective_dsn:
            raise ValueError(
                "Postgres backend selected but no DSN provided. "
                "Set PRED17_CHECKPOINTER__POSTGRES_DSN."
            )
        return _create_postgres_saver(effective_dsn)

    # Default: SqliteSaver (MVP).
    from pred17ator.graph.checkpointer import create_sqlite_checkpointer

    db_path = os.environ.get("PRED17_CHECKPOINTER__SQLITE_PATH", "checkpoints.sqlite")
    return create_sqlite_checkpointer(db_path)


def _create_postgres_saver(dsn: str) -> BaseCheckpointSaver:
    """Create a Postgres-backed checkpointer.

    Uses ``langgraph-checkpoint-postgres`` when available. Raises
    ImportError with a clear message if the dependency is missing.
    """
    try:
        from langgraph.checkpoint.postgres import PostgresSaver
        import psycopg

        conn = psycopg.connect(dsn)
        saver = PostgresSaver(conn)
        saver.setup()
        logger.info(
            "postgres_checkpointer_created",
            # Doc #12 (audit F-21): never log DSN prefixes — they can
            # contain credentials.
            backend="postgres",
        )
        return saver
    except ImportError:
        raise ImportError(
            "Postgres checkpointer requires 'langgraph-checkpoint-postgres' "
            "and 'psycopg'. Install with: uv add langgraph-checkpoint-postgres psycopg"
        ) from None


def migrate_sqlite_to_postgres(
    sqlite_path: str,
    postgres_dsn: str,
) -> int:
    """Migrate checkpoints from Sqlite to Postgres (ADR-0008 zero-downtime).

    Audit F-63: NOT IMPLEMENTED. The previous body returned 0 while
    logging success-shaped output — an operator following Doc #11 §11
    would believe the migration ran. Fails loudly until TASK-044b lands.

    Args:
        sqlite_path: path to the existing Sqlite checkpoint DB.
        postgres_dsn: Postgres connection string.

    Returns:
        Number of checkpoint entries migrated.

    Raises:
        NotImplementedError: always — the migration copy loop is
            deferred to TASK-044b.
    """
    raise NotImplementedError(
        "sqlite->postgres checkpoint migration is not implemented "
        "(TASK-044b). Do not run this in a DR procedure; see Doc #11 §11."
    )

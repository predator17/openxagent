"""Checkpointer factory — SqliteSaver (MVP) / PostgresSaver (prod).

This module is the single entry point through which the graph builder
obtains a ``BaseCheckpointSaver``. MVP uses an on-disk
:class:`langgraph.checkpoint.sqlite.SqliteSaver`; production migrates to
Postgres (``AsyncPostgresSaver``, TASK-044) behind the same
``BaseCheckpointSaver`` interface (ADR-0008).

The sqlite factory returns a **long-lived** saver instance (not a
context manager) so that the AC (c) "kill-mid-run + resume" pattern can
build a brand-new graph against the same on-disk DB and resume. The
caller owns the connection lifecycle and must call ``saver.close()``
when done.

References:
    - ADR-0008 (SqliteSaver MVP -> Postgres prod)
    - ADR-0029 / ADR-0034 (langgraph + langgraph-checkpoint-sqlite pins)
    - HLD §15.2 (resilience patterns), §16.2 (SqliteSaver checkpoints)
    - Doc #9 §16.2 (CHAOS-supervisor-crash-001 resume test)
"""

from __future__ import annotations

from pathlib import Path
import sqlite3
from typing import TYPE_CHECKING

from langgraph.checkpoint.sqlite import SqliteSaver

from pred17ator.config.models import CheckpointerConfig  # noqa: TC001

if TYPE_CHECKING:
    from langgraph.checkpoint.base import BaseCheckpointSaver

# ``check_same_thread=False`` is required so the SqliteSaver can serve
# LangGraph's async ``ainvoke`` path via the event-loop thread pool
# (mirrors ``SqliteSaver.from_conn_string``'s own setting — see
# langgraph-checkpoint-sqlite source).
_CHECK_SAME_THREAD = False


def create_sqlite_checkpointer(
    db_path: str | Path,
    *,
    timeout_ms: int = 5_000,
) -> SqliteSaver:
    """Create and initialise a long-lived ``SqliteSaver`` on disk.

    Creates parent directories, opens the sqlite connection, constructs
    the saver, and runs ``setup()`` so the ``checkpoints`` / ``writes``
    schema exists before the first invoke (avoids a lazy-setup race on
    concurrent threads).

    Args:
        db_path: Filesystem path to the sqlite database. Parent dirs are
            created if missing. Use ``":memory:"`` for an in-memory DB
            (single-process only; never persists across graph instances).
        timeout_ms: SQLite busy-timeout in milliseconds (default 5000).
            Guards against ``database is locked`` under concurrent writes.

    Returns:
        A ready-to-use :class:`SqliteSaver`. The caller must call
        ``.close()`` to release the underlying connection.

    Raises:
        OSError: If parent directory creation fails.
        sqlite3.OperationalError: If the connection cannot be opened.
    """
    path_str = str(db_path)
    if path_str != ":memory:":
        Path(path_str).parent.mkdir(parents=True, exist_ok=True)

    conn = sqlite3.connect(
        path_str,
        check_same_thread=_CHECK_SAME_THREAD,
        timeout=timeout_ms / 1000,
    )
    saver = SqliteSaver(conn)
    saver.setup()
    return saver


def create_checkpointer(config: CheckpointerConfig) -> BaseCheckpointSaver:
    """Create a checkpointer from a typed config (factory dispatch).

    Phase 1 always uses the sqlite backend. The postgres branch raises
    a clear ``NotImplementedError`` until TASK-044 lands.

    Args:
        config: Validated :class:`CheckpointerConfig`.

    Returns:
        A ``BaseCheckpointSaver`` instance (sqlite in Phase 1).

    Raises:
        NotImplementedError: If ``config.backend == "postgres"`` before
            TASK-044.
    """
    if config.backend == "postgres":
        _msg = (
            "Postgres checkpointer is not implemented in Phase 1; see "
            "ADR-0008 + TASK-044. Use backend='sqlite' for MVP."
        )
        raise NotImplementedError(_msg)
    return create_sqlite_checkpointer(config.sqlite_path)

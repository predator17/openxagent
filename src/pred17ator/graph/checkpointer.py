"""Checkpointer factory — AsyncSqliteSaver (async runtime), SqliteSaver (sync), Postgres.

Fixes audit C-01: LangGraph's ``SqliteSaver`` is synchronous-only and raises
``NotImplementedError`` under ``await graph.ainvoke(...)``. This module provides
:func:`create_async_sqlite_checkpointer` backed by ``aiosqlite`` and
``AsyncSqliteSaver``, plus thread listing utilities for the studio API & CLI.

References:
    - ADR-0008 (SqliteSaver -> Postgres prod)
    - HLD §16.2 (checkpoint persistence & resume)
"""

from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager
from enum import Enum
from functools import lru_cache
import importlib
import inspect
from pathlib import Path
import pkgutil
import sqlite3
from typing import TYPE_CHECKING

import aiosqlite
from langgraph.checkpoint.serde.jsonplus import JsonPlusSerializer
from langgraph.checkpoint.sqlite import SqliteSaver
from langgraph.checkpoint.sqlite.aio import AsyncSqliteSaver
from pydantic import BaseModel

from pred17ator.config.models import CheckpointerConfig  # noqa: TC001
import pred17ator.models as _models_pkg

if TYPE_CHECKING:
    from collections.abc import AsyncIterator

    from langgraph.checkpoint.base import BaseCheckpointSaver

_CHECK_SAME_THREAD = False


@lru_cache(maxsize=1)
def get_allowed_msgpack_modules() -> tuple[tuple[str, str], ...]:
    """Discover every public ``pred17ator.models.*`` Pydantic/Enum class for msgpack serde.

    Explicitly allowlisting all domain models ensures LangGraph's
    ``JsonPlusSerializer`` deserialises checkpoints with zero
    ``Deserializing unregistered type`` warnings and remains 100% compatible
    with ``LANGGRAPH_STRICT_MSGPACK=true``.
    """
    discovered: set[tuple[str, str]] = set()
    for mod_info in pkgutil.iter_modules(
        _models_pkg.__path__,
        prefix=f"{_models_pkg.__name__}.",
    ):
        module = importlib.import_module(mod_info.name)
        for name, obj in inspect.getmembers(module, inspect.isclass):
            if name.startswith("_") or obj.__module__ != mod_info.name:
                continue
            if issubclass(obj, (BaseModel, Enum)):
                discovered.add((obj.__module__, obj.__name__))
    return tuple(sorted(discovered))


def build_checkpoint_serializer() -> JsonPlusSerializer:
    """Return a strict-safe ``JsonPlusSerializer`` with all domain models allowlisted."""
    return JsonPlusSerializer(allowed_msgpack_modules=get_allowed_msgpack_modules())


def create_sqlite_checkpointer(
    db_path: str | Path,
    *,
    timeout_ms: int = 5_000,
) -> SqliteSaver:
    """Create and initialise a long-lived synchronous ``SqliteSaver``.

    Use :func:`create_async_sqlite_checkpointer` whenever invoking a graph
    asynchronously via ``ainvoke`` / ``astream`` / ``astream_events``.
    """
    path_str = str(db_path)
    if path_str != ":memory:":
        Path(path_str).parent.mkdir(parents=True, exist_ok=True)

    conn = sqlite3.connect(
        path_str,
        check_same_thread=_CHECK_SAME_THREAD,
        timeout=timeout_ms / 1000,
    )
    saver = SqliteSaver(conn, serde=build_checkpoint_serializer())
    saver.setup()
    return saver


async def create_async_sqlite_checkpointer(
    db_path: str | Path,
    *,
    timeout_ms: int = 5_000,
) -> AsyncSqliteSaver:
    """Create and initialise a long-lived ``AsyncSqliteSaver`` via ``aiosqlite``.

    Caller owns the connection lifecycle and should close ``saver.conn`` via
    ``await saver.conn.close()`` on shutdown (or use
    :func:`async_sqlite_checkpointer`).
    """
    path_str = str(db_path)
    if path_str != ":memory:":
        Path(path_str).parent.mkdir(parents=True, exist_ok=True)

    conn = await aiosqlite.connect(
        path_str,
        timeout=timeout_ms / 1000,
    )
    saver = AsyncSqliteSaver(conn, serde=build_checkpoint_serializer())
    await saver.setup()
    return saver


@asynccontextmanager
async def async_sqlite_checkpointer(
    db_path: str | Path,
    *,
    timeout_ms: int = 5_000,
) -> AsyncIterator[AsyncSqliteSaver]:
    """Async context manager yielding a ready-to-use ``AsyncSqliteSaver``."""
    saver = await create_async_sqlite_checkpointer(db_path, timeout_ms=timeout_ms)
    try:
        yield saver
    finally:
        await saver.conn.close()


def list_checkpoint_threads(db_path: str | Path) -> list[str]:
    """List distinct LangGraph ``thread_id`` values persisted in a SQLite DB."""
    path = Path(db_path)
    if str(db_path) == ":memory:" or not path.is_file():
        return []
    conn = sqlite3.connect(str(path))
    try:
        cur = conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name='checkpoints'"
        )
        if cur.fetchone() is None:
            return []
        rows = conn.execute(
            "SELECT DISTINCT thread_id FROM checkpoints ORDER BY thread_id"
        ).fetchall()
        return [str(r[0]) for r in rows if r and r[0]]
    finally:
        conn.close()


async def alist_checkpoint_threads(db_path: str | Path) -> list[str]:
    """Async variant of :func:`list_checkpoint_threads`."""
    path = Path(db_path)
    if str(db_path) == ":memory:" or not await asyncio.to_thread(path.is_file):
        return []
    async with aiosqlite.connect(str(path)) as conn:
        async with conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name='checkpoints'"
        ) as cur:
            if await cur.fetchone() is None:
                return []
        async with conn.execute(
            "SELECT DISTINCT thread_id FROM checkpoints ORDER BY thread_id"
        ) as cur:
            rows = await cur.fetchall()
            return [str(r[0]) for r in rows if r and r[0]]


def create_checkpointer(config: CheckpointerConfig) -> BaseCheckpointSaver[str]:
    """Create a synchronous checkpointer from typed config."""
    if config.backend == "postgres":
        from pred17ator.graph.postgres_checkpointer import (  # noqa: PLC0415
            _create_postgres_saver,
        )

        if not config.postgres_dsn:
            msg = "Postgres backend selected but no postgres_dsn configured."
            raise ValueError(msg)
        return _create_postgres_saver(config.postgres_dsn)
    return create_sqlite_checkpointer(config.sqlite_path)


async def create_async_checkpointer(
    config: CheckpointerConfig,
) -> BaseCheckpointSaver[str]:
    """Create an async-capable checkpointer from typed config."""
    if config.backend == "postgres":
        from pred17ator.graph.postgres_checkpointer import (  # noqa: PLC0415
            create_async_postgres_saver,
        )

        if not config.postgres_dsn:
            msg = "Postgres backend selected but no postgres_dsn configured."
            raise ValueError(msg)
        return await create_async_postgres_saver(config.postgres_dsn)
    return await create_async_sqlite_checkpointer(config.sqlite_path)

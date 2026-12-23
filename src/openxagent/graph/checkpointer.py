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
from typing import TYPE_CHECKING, Any

import aiosqlite
from langgraph.checkpoint.serde.jsonplus import JsonPlusSerializer
from langgraph.checkpoint.sqlite import SqliteSaver
from langgraph.checkpoint.sqlite.aio import AsyncSqliteSaver
import ormsgpack
from pydantic import BaseModel

from openxagent.config.models import CheckpointerConfig  # noqa: TC001
import openxagent.models as _models_pkg

if TYPE_CHECKING:
    from collections.abc import AsyncIterator

    from langgraph.checkpoint.base import BaseCheckpointSaver

_CHECK_SAME_THREAD = False
_LEGACY_MODELS_PREFIX = "pred17ator.models."
_LEGACY_MODELS_BYTES = b"pred17ator.models."
_CANONICAL_MODELS_PREFIX = "openxagent.models."
_REMAP_EXT_CODES: frozenset[int] = frozenset({0, 1, 2, 4, 5})
_DELTA_SNAPSHOT_EXT_CODE = 7
_MIN_EXT_TUPLE_LEN = 3


class _CompatJsonPlusSerializer(JsonPlusSerializer):
    """Strict ``JsonPlusSerializer`` with legacy ``pred17ator.models.*`` read-compat.

    Remaps persisted msgpack class paths from ``pred17ator.models.<submod>`` to
    ``openxagent.models.<submod>`` strictly ONLY when the mapped
    ``(openxagent.models.<submod>, ClassName)`` pair is explicitly present in
    :func:`get_allowed_msgpack_modules`. All unallowlisted modules fail closed
    through LangGraph's native allowlist gate with zero security relaxation.
    """

    def __init__(
        self,
        *,
        allowed_msgpack_modules: tuple[tuple[str, str], ...],
    ) -> None:
        """Initialise strict serializer with explicit domain-model allowlist."""
        super().__init__(allowed_msgpack_modules=allowed_msgpack_modules)
        self._allowed_legacy_targets: frozenset[tuple[str, str]] = frozenset(
            allowed_msgpack_modules
        )

    def _remap_ext_tuple(
        self,
        code: int,
        tup: list[Any] | tuple[Any, ...],
        raw: bytes,
    ) -> Any:  # noqa: ANN401
        """Remap an allowlisted legacy tuple or re-encode a nested-remapped outer tuple."""
        module_name, class_name = tup[0], tup[1]
        payload: tuple[Any, ...]
        if module_name.startswith(_LEGACY_MODELS_PREFIX):
            submod = module_name.removeprefix(_LEGACY_MODELS_PREFIX)
            mapped_module = f"{_CANONICAL_MODELS_PREFIX}{submod}"
            if (mapped_module, class_name) not in self._allowed_legacy_targets:
                return self._unpack_ext_hook(code, raw)
            payload = (mapped_module, *tup[1:])
        else:
            payload = tuple(tup)
        try:
            _, encoded_bytes = self.dumps_typed(payload)
        except Exception:
            return self._unpack_ext_hook(code, raw)
        return self._unpack_ext_hook(code, encoded_bytes)

    def _compat_ext_hook(self, code: int, data: bytes) -> Any:  # noqa: ANN401
        """Unpack msgpack ext payloads, remapping allowlisted legacy model paths."""
        if _LEGACY_MODELS_BYTES not in data:
            return self._unpack_ext_hook(code, data)

        if code == _DELTA_SNAPSHOT_EXT_CODE:
            try:
                inner = ormsgpack.unpackb(
                    data,
                    ext_hook=self._compat_ext_hook,
                    option=ormsgpack.OPT_NON_STR_KEYS,
                )
                _, inner_bytes = self.dumps_typed(inner)
                return self._unpack_ext_hook(code, inner_bytes)
            except Exception:
                return self._unpack_ext_hook(code, data)

        if code in _REMAP_EXT_CODES:
            try:
                tup = ormsgpack.unpackb(
                    data,
                    ext_hook=self._compat_ext_hook,
                    option=ormsgpack.OPT_NON_STR_KEYS,
                )
            except Exception:
                return self._unpack_ext_hook(code, data)

            if (
                isinstance(tup, list | tuple)
                and len(tup) >= _MIN_EXT_TUPLE_LEN
                and isinstance(tup[0], str)
                and isinstance(tup[1], str)
            ):
                return self._remap_ext_tuple(code, tup, data)

        return self._unpack_ext_hook(code, data)

    def loads_typed(self, data: tuple[str, bytes]) -> Any:  # noqa: ANN401
        """Deserialise typed checkpoint payloads with strict legacy-model remapping."""
        type_, payload = data
        if type_ == "msgpack" and _LEGACY_MODELS_BYTES in payload:
            return ormsgpack.unpackb(
                payload,
                ext_hook=self._compat_ext_hook,
                option=ormsgpack.OPT_NON_STR_KEYS,
            )
        return super().loads_typed(data)


@lru_cache(maxsize=1)
def get_allowed_msgpack_modules() -> tuple[tuple[str, str], ...]:
    """Discover every public ``openxagent.models.*`` Pydantic/Enum class for msgpack serde.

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
    return _CompatJsonPlusSerializer(allowed_msgpack_modules=get_allowed_msgpack_modules())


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
        from openxagent.graph.postgres_checkpointer import (  # noqa: PLC0415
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
        from openxagent.graph.postgres_checkpointer import (  # noqa: PLC0415
            create_async_postgres_saver,
        )

        if not config.postgres_dsn:
            msg = "Postgres backend selected but no postgres_dsn configured."
            raise ValueError(msg)
        return await create_async_postgres_saver(config.postgres_dsn)
    return await create_async_sqlite_checkpointer(config.sqlite_path)

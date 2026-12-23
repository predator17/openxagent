"""Side-effect ledger + idempotency enforcement (TASK-036).

Tracks idempotency keys for external-side-effect tools (publish, notify,
image gen) to ensure replay of any checkpoint produces zero duplicate
side effects (BR-11, BR-16). The ledger is persisted alongside the
checkpointer.

References:
    - PRD §Error Handling (idempotency)
    - Doc #3 §19 (idempotency key format)
    - Doc #9 AT-105 (replay safety)
    - ADR-0013; BR-11, BR-16
"""

from __future__ import annotations

from contextlib import suppress
from dataclasses import dataclass
from datetime import UTC, datetime
import hashlib
import json
import os
from pathlib import Path
import tempfile
import threading
from typing import Any

import structlog

logger = structlog.get_logger(__name__)

_PROGRESS_KEY = "__progress__"


@dataclass
class LedgerEntry:
    """One recorded side-effect execution."""

    idempotency_key: str
    tool_name: str
    result_hash: str
    timestamp: str
    # Audit F-54: full result payload so crash-replay can return the
    # original receipt (hash alone cannot reconstruct it). Additive with
    # a default so load_from tolerates absence in older ledger files.
    result_json: str = ""


class SideEffectLedger:
    """Thread-safe, crash-durable ledger of executed side effects.

    When a tool is called with an idempotency key that's already in the
    ledger, the stored result is returned (no duplicate side effect).
    Also supports durable partial-progress tracking (e.g. mid-thread X
    publish resume) keyed by ``idempotency_key``.

    All persistence writes create missing parent directories and flush
    atomically via temp-file + ``os.replace()`` under ``threading.Lock``.
    """

    def __init__(self, persist_path: str | Path | None = None) -> None:
        self._lock = threading.Lock()
        self._entries: dict[str, LedgerEntry] = {}
        self._progress: dict[str, dict[str, Any]] = {}
        self._persist_path: Path | None = Path(persist_path) if persist_path is not None else None
        if self._persist_path is not None:
            self.load_from(self._persist_path)

    @property
    def persist_path(self) -> Path | None:
        """Return the configured persistence file path, or ``None`` if in-memory."""
        return self._persist_path

    def has(self, idempotency_key: str) -> bool:
        """Check if a key has already been executed."""
        with self._lock:
            return idempotency_key in self._entries

    def record(
        self,
        idempotency_key: str,
        tool_name: str,
        result: Any,
    ) -> None:
        """Record a completed side-effect execution and clear any partial progress."""
        result_str = (
            json.dumps(result, default=str, sort_keys=True)
            if isinstance(result, dict | list)
            else str(result)
        )
        result_hash = hashlib.sha256(result_str.encode()).hexdigest()[:16]
        entry = LedgerEntry(
            idempotency_key=idempotency_key,
            tool_name=tool_name,
            result_hash=result_hash,
            timestamp=datetime.now(UTC).isoformat(),
            result_json=result_str,
        )
        with self._lock:
            self._entries[idempotency_key] = entry
            self._progress.pop(idempotency_key, None)
            if self._persist_path is not None:
                self._persist_to_unlocked(self._persist_path)
        logger.debug(
            "ledger_recorded",
            key=idempotency_key,
            tool=tool_name,
        )

    def get(self, idempotency_key: str) -> LedgerEntry | None:
        """Retrieve a recorded entry."""
        with self._lock:
            return self._entries.get(idempotency_key)

    def get_progress(self, idempotency_key: str) -> dict[str, Any] | None:
        """Retrieve durable in-progress state for *idempotency_key*, if any."""
        with self._lock:
            raw = self._progress.get(idempotency_key)
            return dict(raw) if raw is not None else None

    def set_progress(self, idempotency_key: str, progress: dict[str, Any]) -> None:
        """Persist intermediate progress for *idempotency_key* atomically."""
        with self._lock:
            self._progress[idempotency_key] = dict(progress)
            if self._persist_path is not None:
                self._persist_to_unlocked(self._persist_path)

    def clear_progress(self, idempotency_key: str) -> None:
        """Remove any stored intermediate progress for *idempotency_key*."""
        with self._lock:
            removed = self._progress.pop(idempotency_key, None)
            if removed is not None and self._persist_path is not None:
                self._persist_to_unlocked(self._persist_path)

    def clear(self) -> None:
        """Clear all entries and progress records (for testing)."""
        with self._lock:
            self._entries.clear()
            self._progress.clear()
            if self._persist_path is not None:
                self._persist_to_unlocked(self._persist_path)

    @property
    def size(self) -> int:
        """Number of recorded completed entries."""
        with self._lock:
            return len(self._entries)

    def _persist_to_unlocked(self, path: str | Path) -> None:
        """Atomically persist the ledger JSON to *path* (caller must hold ``_lock``)."""
        target = Path(path)
        target.parent.mkdir(parents=True, exist_ok=True)
        data: dict[str, Any] = {
            k: {
                "idempotency_key": v.idempotency_key,
                "tool_name": v.tool_name,
                "result_hash": v.result_hash,
                "timestamp": v.timestamp,
                "result_json": v.result_json,
            }
            for k, v in self._entries.items()
        }
        if self._progress:
            data[_PROGRESS_KEY] = self._progress

        payload = json.dumps(data, indent=2)
        fd, tmp_name = tempfile.mkstemp(
            dir=str(target.parent),
            prefix=f".{target.name}.",
            suffix=".tmp",
        )
        tmp_path = Path(tmp_name)
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as handle:
                handle.write(payload)
                handle.flush()
                os.fsync(handle.fileno())
            tmp_path.replace(target)
        except Exception:
            with suppress(OSError):
                tmp_path.unlink()
            raise

    def persist_to(self, path: str | Path) -> None:
        """Persist the ledger atomically to a JSON file (for crash recovery)."""
        with self._lock:
            self._persist_to_unlocked(path)

    def load_from(self, path: str | Path) -> None:
        """Load the ledger from a JSON file."""
        p = Path(path)
        if not p.exists():
            return
        raw_data = json.loads(p.read_text(encoding="utf-8"))
        if not isinstance(raw_data, dict):
            return
        with self._lock:
            for key, entry_data in raw_data.items():
                if key == _PROGRESS_KEY:
                    if isinstance(entry_data, dict):
                        for prog_key, prog_val in entry_data.items():
                            if isinstance(prog_val, dict):
                                self._progress[str(prog_key)] = dict(prog_val)
                    continue
                if isinstance(entry_data, dict):
                    self._entries[str(key)] = LedgerEntry(**entry_data)


# Global singleton ledger (one per process; persisted alongside checkpointer).
_ledger: SideEffectLedger | None = None
_reset_in_memory: bool = False


def _resolve_default_ledger_path() -> Path | None:
    """Resolve the default durable sidecar path next to the SQLite checkpointer."""
    env_sqlite = (
        os.environ.get("OPENXAGENT_CHECKPOINTER__SQLITE_PATH", "").strip()
        or os.environ.get("PRED17_CHECKPOINTER__SQLITE_PATH", "").strip()
    )
    if env_sqlite:
        if env_sqlite == ":memory:":
            return None
        return Path(f"{env_sqlite}.ledger.json")
    if _reset_in_memory:
        return None
    from openxagent.settings import Settings, resolve_data_path

    cfg_sqlite = Settings().checkpointer.sqlite_path.strip()
    if not cfg_sqlite or cfg_sqlite == ":memory:":
        return None
    resolved_cp = resolve_data_path(cfg_sqlite, "checkpoints.sqlite")
    return Path(f"{resolved_cp}.ledger.json")


def get_ledger(persist_path: str | Path | None = None) -> SideEffectLedger:
    """Get the global side-effect ledger singleton.

    When *persist_path* is omitted, resolves a durable sidecar file next to
    the SQLite checkpointer from ``OPENXAGENT_CHECKPOINTER__SQLITE_PATH``
    (or legacy ``PRED17_CHECKPOINTER__SQLITE_PATH``) or
    ``Settings().checkpointer.sqlite_path`` (unless set to ``:memory:`` or
    reset in-memory for tests via :func:`reset_ledger`).

    Args:
        persist_path: Optional explicit persistence path override.
    """
    global _ledger  # noqa: PLW0603
    if _ledger is None:
        resolved = persist_path if persist_path is not None else _resolve_default_ledger_path()
        _ledger = SideEffectLedger(persist_path=resolved)
    return _ledger


def reset_ledger(*, in_memory: bool = True) -> None:
    """Reset the global ledger (for testing).

    Args:
        in_memory: When ``True`` (default), keeps subsequent ``get_ledger()``
            calls in-memory unless ``persist_path`` or
            ``OPENXAGENT_CHECKPOINTER__SQLITE_PATH`` (or legacy
            ``PRED17_CHECKPOINTER__SQLITE_PATH``) is explicitly provided.
    """
    global _ledger, _reset_in_memory  # noqa: PLW0603
    _ledger = None
    _reset_in_memory = in_memory


class DuplicateSideEffectError(Exception):
    """Raised when a duplicate external side effect is detected.

    Audit F-57: historically this was raised for a *missing* key — that
    path now raises :class:`MissingIdempotencyKeyError` (a subclass, so
    existing ``except`` clauses stay green) and this name is reserved
    for real duplicate detection.
    """


class MissingIdempotencyKeyError(DuplicateSideEffectError):
    """Raised when a side effect is attempted without an idempotency key."""


def require_idempotency_key(key: str | None) -> str:
    """Enforce that every external side effect has an idempotency key.

    Args:
        key: the idempotency key (must be non-empty).

    Returns:
        The validated key.

    Raises:
        MissingIdempotencyKeyError: if key is None or empty.
    """
    if not key:
        raise MissingIdempotencyKeyError(
            "external side effects require a non-empty idempotency key (BR-11)"
        )
    return key

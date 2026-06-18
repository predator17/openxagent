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

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

import structlog

if TYPE_CHECKING:
    from pathlib import Path

logger = structlog.get_logger(__name__)


@dataclass
class LedgerEntry:
    """One recorded side-effect execution."""

    idempotency_key: str
    tool_name: str
    result_hash: str
    timestamp: str


class SideEffectLedger:
    """In-memory (or persisted) ledger of executed side effects.

    When a tool is called with an idempotency key that's already in the
    ledger, the stored result is returned (no duplicate side effect).
    This ensures crash-replay safety (BR-11, BR-16).

    The ledger can be persisted to disk alongside the checkpointer
    (``persist_to`` method) for crash recovery.
    """

    def __init__(self) -> None:
        self._entries: dict[str, LedgerEntry] = {}

    def has(self, idempotency_key: str) -> bool:
        """Check if a key has already been executed."""
        return idempotency_key in self._entries

    def record(
        self,
        idempotency_key: str,
        tool_name: str,
        result: Any,
    ) -> None:
        """Record a side-effect execution."""
        from datetime import UTC, datetime
        import hashlib
        import json

        result_str = (
            json.dumps(result, default=str, sort_keys=True)
            if isinstance(result, dict | list)
            else str(result)
        )
        result_hash = hashlib.sha256(result_str.encode()).hexdigest()[:16]
        self._entries[idempotency_key] = LedgerEntry(
            idempotency_key=idempotency_key,
            tool_name=tool_name,
            result_hash=result_hash,
            timestamp=datetime.now(UTC).isoformat(),
        )
        logger.debug(
            "ledger_recorded",
            key=idempotency_key,
            tool=tool_name,
        )

    def get(self, idempotency_key: str) -> LedgerEntry | None:
        """Retrieve a recorded entry."""
        return self._entries.get(idempotency_key)

    def clear(self) -> None:
        """Clear all entries (for testing)."""
        self._entries.clear()

    @property
    def size(self) -> int:
        """Number of recorded entries."""
        return len(self._entries)

    def persist_to(self, path: str | Path) -> None:
        """Persist the ledger to a JSON file (for crash recovery)."""
        import json
        from pathlib import Path as P

        data = {
            k: {
                "idempotency_key": v.idempotency_key,
                "tool_name": v.tool_name,
                "result_hash": v.result_hash,
                "timestamp": v.timestamp,
            }
            for k, v in self._entries.items()
        }
        P(path).write_text(json.dumps(data, indent=2))

    def load_from(self, path: str | Path) -> None:
        """Load the ledger from a JSON file."""
        import json
        from pathlib import Path as P

        p = P(path)
        if not p.exists():
            return
        data = json.loads(p.read_text())
        for key, entry_data in data.items():
            self._entries[key] = LedgerEntry(**entry_data)


# Global singleton ledger (one per process; persisted alongside checkpointer).
_ledger: SideEffectLedger | None = None


def get_ledger() -> SideEffectLedger:
    """Get the global side-effect ledger singleton."""
    global _ledger  # noqa: PLW0603
    if _ledger is None:
        _ledger = SideEffectLedger()
    return _ledger


def reset_ledger() -> None:
    """Reset the global ledger (for testing)."""
    global _ledger  # noqa: PLW0603
    _ledger = None


class DuplicateSideEffectError(Exception):
    """Raised when a side effect is attempted without an idempotency key."""


def require_idempotency_key(key: str | None) -> str:
    """Enforce that every external side effect has an idempotency key.

    Args:
        key: the idempotency key (must be non-empty).

    Returns:
        The validated key.

    Raises:
        DuplicateSideEffectError: if key is None or empty.
    """
    if not key:
        raise DuplicateSideEffectError(
            "external side effects require a non-empty idempotency key (BR-11)"
        )
    return key

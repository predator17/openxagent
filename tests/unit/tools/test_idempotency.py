"""Idempotency + durable side-effect ledger tests (BR-11, BR-16, AT-105).

Covers:
    - Idempotency key formatting and required-key enforcement (BR-11).
    - Deduplication on duplicate-key replay.
    - Durable atomic persistence (parent dir creation, temp-file replace, reload).
    - Partial progress persistence (``set_progress`` / ``get_progress`` / ``clear_progress``)
      automatically cleared on ``record()``.
    - Global ledger resolution via ``OPENXAGENT_CHECKPOINTER__SQLITE_PATH`` and ``:memory:``.
"""

from __future__ import annotations

import json
from typing import TYPE_CHECKING

import pytest

from openxagent.models.tools import make_idempotency_key
from openxagent.tools.idempotency import (
    DuplicateSideEffectError,
    MissingIdempotencyKeyError,
    SideEffectLedger,
    get_ledger,
    require_idempotency_key,
    reset_ledger,
)

if TYPE_CHECKING:
    from pathlib import Path


class TestIdempotencyKey:
    """BR-11: idempotency key format f'{thread_id}:{stage}:{iteration}'."""

    def test_key_format(self) -> None:
        assert make_idempotency_key("thread-001", "publisher", 3) == "thread-001:publisher:3"

    def test_keys_are_unique_per_iteration(self) -> None:
        assert make_idempotency_key("t1", "scout", 0) != make_idempotency_key("t1", "scout", 1)

    def test_keys_are_unique_per_stage(self) -> None:
        assert make_idempotency_key("t1", "scout", 0) != make_idempotency_key("t1", "publisher", 0)


class TestRequireIdempotencyKey:
    """Missing key raises MissingIdempotencyKeyError (subclass of DuplicateSideEffectError)."""

    def test_valid_key_passes(self) -> None:
        assert require_idempotency_key("valid:key:0") == "valid:key:0"

    def test_none_key_raises(self) -> None:
        with pytest.raises(MissingIdempotencyKeyError, match="BR-11"):
            require_idempotency_key(None)
        assert issubclass(MissingIdempotencyKeyError, DuplicateSideEffectError)

    def test_empty_key_raises(self) -> None:
        with pytest.raises(MissingIdempotencyKeyError, match="BR-11"):
            require_idempotency_key("")


class TestSideEffectLedger:
    """Ledger records, deduplicates, persists atomically, and tracks partial progress."""

    def test_record_and_check(self) -> None:
        ledger = SideEffectLedger()
        assert not ledger.has("key:0")
        ledger.record("key:0", "publisher", {"status": "ok"})
        assert ledger.has("key:0")
        entry = ledger.get("key:0")
        assert entry is not None
        assert entry.tool_name == "publisher"
        assert json.loads(entry.result_json) == {"status": "ok"}

    def test_no_duplicate_on_replay(self) -> None:
        """AT-105: re-recording the same key overwrites in place without duplicating entries."""
        ledger = SideEffectLedger()
        ledger.record("key:0", "publisher", {"tweet_id": "101"})
        first = ledger.get("key:0")
        assert first is not None

        # Second record with the same idempotency key must not grow size.
        ledger.record("key:0", "publisher", {"tweet_id": "102"})
        assert ledger.has("key:0")
        assert ledger.size == 1
        second = ledger.get("key:0")
        assert second is not None
        assert json.loads(second.result_json) == {"tweet_id": "102"}
        assert second.result_hash != first.result_hash

    def test_different_keys_record_separately(self) -> None:
        ledger = SideEffectLedger()
        ledger.record("t1:scout:0", "scout", {"signals": 3})
        ledger.record("t1:publisher:0", "publisher", {"receipt": "ok"})
        assert ledger.size == 2

    def test_clear(self) -> None:
        ledger = SideEffectLedger()
        ledger.record("key:0", "tool", {})
        ledger.set_progress("key:1", {"posted": {"0": "tw-1"}})
        ledger.clear()
        assert ledger.size == 0
        assert ledger.get_progress("key:1") is None

    def test_durable_atomic_persistence_creates_parents_and_reloads(self, tmp_path: Path) -> None:
        """Wave 2B: SideEffectLedger creates missing parent dirs and persists atomically."""
        ledger_file = tmp_path / "nested" / "dir" / "checkpoints.sqlite.ledger.json"
        ledger = SideEffectLedger(persist_path=ledger_file)
        ledger.record("key:0", "publisher.x", {"tweet_id": "999"})

        assert ledger_file.is_file()
        # No leftover temporary files after atomic replace.
        siblings = [p.name for p in ledger_file.parent.iterdir()]
        assert siblings == ["checkpoints.sqlite.ledger.json"]

        reloaded = SideEffectLedger(persist_path=ledger_file)
        assert reloaded.has("key:0")
        entry = reloaded.get("key:0")
        assert entry is not None
        assert entry.tool_name == "publisher.x"
        assert json.loads(entry.result_json) == {"tweet_id": "999"}

    def test_partial_progress_persists_and_clears_on_record(self, tmp_path: Path) -> None:
        """Wave 2B: durable partial progress survives restart and clears once record() runs."""
        ledger_file = tmp_path / "thread.ledger.json"
        ledger = SideEffectLedger(persist_path=ledger_file)
        ledger.set_progress("camp-1:x:0", {"posted": {"0": "tw-100", "1": "tw-101"}})

        reloaded = SideEffectLedger(persist_path=ledger_file)
        assert reloaded.get_progress("camp-1:x:0") == {"posted": {"0": "tw-100", "1": "tw-101"}}

        # Recording completion clears intermediate progress atomically on disk.
        reloaded.record("camp-1:x:0", "publisher.x", {"tweet_id": "tw-100"})
        assert reloaded.get_progress("camp-1:x:0") is None

        reloaded2 = SideEffectLedger(persist_path=ledger_file)
        assert reloaded2.get_progress("camp-1:x:0") is None
        assert reloaded2.has("camp-1:x:0")

        # Explicit clear_progress removes in-flight progress too.
        reloaded2.set_progress("camp-2:x:0", {"posted": {"0": "tw-200"}})
        reloaded2.clear_progress("camp-2:x:0")
        assert SideEffectLedger(persist_path=ledger_file).get_progress("camp-2:x:0") is None


class TestGlobalLedger:
    """Global ledger singleton, reset_ledger, and default path resolution."""

    def test_singleton(self) -> None:
        reset_ledger()
        l1 = get_ledger()
        l2 = get_ledger()
        assert l1 is l2

    def test_reset_clears_in_memory_ledger(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.delenv("OPENXAGENT_CHECKPOINTER__SQLITE_PATH", raising=False)
        reset_ledger(in_memory=True)
        ledger = get_ledger()
        assert ledger.persist_path is None
        ledger.record("key:0", "tool", {})
        assert ledger.size == 1

        reset_ledger(in_memory=True)
        ledger2 = get_ledger()
        assert ledger2.size == 0

    def test_default_ledger_persists_next_to_checkpointer_sqlite_path(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Wave 2B: OPENXAGENT_CHECKPOINTER__SQLITE_PATH enables durable sidecar ledger."""
        cp_path = tmp_path / "cp" / "checkpoints.sqlite"
        monkeypatch.setenv("OPENXAGENT_CHECKPOINTER__SQLITE_PATH", str(cp_path))
        reset_ledger()

        ledger = get_ledger()
        assert ledger.persist_path == cp_path.parent / "checkpoints.sqlite.ledger.json"
        ledger.record("durable:0", "publisher.x", {"tweet_id": "555"})

        # Simulating restart (reset singleton) reloads durable entry from disk.
        reset_ledger()
        reloaded = get_ledger()
        assert reloaded.has("durable:0")

    def test_memory_checkpointer_keeps_global_ledger_in_memory(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setenv("OPENXAGENT_CHECKPOINTER__SQLITE_PATH", ":memory:")
        reset_ledger()
        assert get_ledger().persist_path is None

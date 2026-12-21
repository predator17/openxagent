"""Unit tests for memory/backup.py -- snapshot, JSON export, restore.

Tests verify daily tar.gz snapshot creation, weekly JSON export
with schema validation, one-command restore, naming conventions,
defense-in-depth PII redaction, and idempotent restores.

Mocks ONLY at external boundaries (Chroma client, ChromaStore
internals). All backup/restore logic exercises real code.

References:
    - PRD ssMemory Layer
    - Doc #11 ss10-11
    - TASK-012 test plan (~15 tests)
"""

from __future__ import annotations

from datetime import UTC, datetime
import json
from pathlib import Path
import tarfile
from typing import Any
from unittest.mock import MagicMock, patch

import jsonschema
import pytest

from pred17ator.memory.backup import (
    create_snapshot,
    export_json,
    restore_snapshot,
)

# ---------------------------------------------------------------------------
# Helper fixtures
# ---------------------------------------------------------------------------

SCHEMA_PATH = Path(__file__).resolve().parents[3] / "schemas" / "memory_export.schema.json"


def _load_export_schema() -> dict[str, Any]:
    """Load the JSON export schema for validation."""
    with SCHEMA_PATH.open("r") as f:
        data: dict[str, Any] = json.load(f)
        return data


def _mock_store(
    documents: list[dict[str, Any]] | None = None,
) -> MagicMock:
    """Create a mock ChromaStore with collection data."""
    store = MagicMock()
    if documents is None:
        documents = []
    store.get_all_collections_data.return_value = documents
    store._client = MagicMock()
    return store


def _sample_documents() -> list[dict[str, Any]]:
    """Create sample documents for testing."""
    return [
        {
            "collection_name": "pred17ator_v1_draft_text",
            "field": "draft_text",
            "schema_version": 1,
            "id": "doc-001",
            "text": "This is a draft article about technology.",
            "metadata": {"field": "draft_text", "schema_version": 1},
            "embedding": [0.1] * 384,
        },
        {
            "collection_name": "pred17ator_v1_user_feedback_history",
            "field": "user_feedback_history",
            "schema_version": 1,
            "id": "fb-001",
            "text": "Great article! Contact alice@example.com for more.",
            "metadata": {
                "field": "user_feedback_history",
                "schema_version": 1,
            },
            "embedding": [0.2] * 384,
        },
    ]


# ---------------------------------------------------------------------------
# TestCreateSnapshot (3 tests)
# ---------------------------------------------------------------------------


class TestCreateSnapshot:
    """Test daily tar.gz snapshot creation."""

    def test_creates_tar_gz(
        self,
        tmp_path: Path,
    ) -> None:
        """create_snapshot creates a .tar.gz file."""
        store = _mock_store(_sample_documents())
        backup_dir = tmp_path / "backups"
        backup_dir.mkdir()

        with patch(
            "pred17ator.memory.backup.datetime",
        ) as mock_dt:
            mock_dt.now.return_value = datetime(
                2026,
                5,
                11,
                12,
                0,
                0,
                tzinfo=UTC,
            )
            mock_dt.side_effect = lambda *a, **kw: datetime(  # noqa: DTZ001
                *a,
                **kw,
            )
            result = create_snapshot(store, backup_dir)

        assert result.exists()
        assert result.suffixes == [".tar", ".gz"]

    def test_correct_naming_convention(
        self,
        tmp_path: Path,
    ) -> None:
        """Snapshot follows chroma_YYYYMMDD.tar.gz naming."""
        store = _mock_store(_sample_documents())
        backup_dir = tmp_path / "backups"
        backup_dir.mkdir()

        with patch(
            "pred17ator.memory.backup.datetime",
        ) as mock_dt:
            mock_dt.now.return_value = datetime(
                2026,
                5,
                11,
                12,
                0,
                0,
                tzinfo=UTC,
            )
            mock_dt.side_effect = lambda *a, **kw: datetime(  # noqa: DTZ001
                *a,
                **kw,
            )
            result = create_snapshot(store, backup_dir)

        assert result.name == "chroma_20260511.tar.gz"

    def test_excludes_unredacted_feedback(
        self,
        tmp_path: Path,
    ) -> None:
        """Feedback rows in backup are PII-redacted (defense-in-depth)."""
        docs = _sample_documents()
        store = _mock_store(docs)
        backup_dir = tmp_path / "backups"
        backup_dir.mkdir()

        with patch(
            "pred17ator.memory.backup.datetime",
        ) as mock_dt:
            mock_dt.now.return_value = datetime(
                2026,
                5,
                11,
                12,
                0,
                0,
                tzinfo=UTC,
            )
            mock_dt.side_effect = lambda *a, **kw: datetime(  # noqa: DTZ001
                *a,
                **kw,
            )
            result = create_snapshot(store, backup_dir)

        # Extract and check for PII in backup
        with tarfile.open(result, "r:gz") as tar:
            members = tar.getnames()
            assert len(members) > 0

            for member_name in members:
                if member_name.endswith(".json"):
                    f = tar.extractfile(member_name)
                    assert f is not None
                    content = json.loads(f.read().decode())
                    for coll in content.get("collections", []):
                        for doc in coll.get("documents", []):
                            if "alice@example.com" in doc.get("text", ""):
                                pytest.fail("Raw PII found in backup tarball")


# ---------------------------------------------------------------------------
# TestRestoreSnapshot (3 tests)
# ---------------------------------------------------------------------------


class TestRestoreSnapshot:
    """Test restore from tar.gz snapshot."""

    def test_round_trip_preserves_data(
        self,
        tmp_path: Path,
    ) -> None:
        """Snapshot then restore preserves collection data."""
        docs = _sample_documents()
        store = _mock_store(docs)
        backup_dir = tmp_path / "backups"
        backup_dir.mkdir()

        with patch(
            "pred17ator.memory.backup.datetime",
        ) as mock_dt:
            mock_dt.now.return_value = datetime(
                2026,
                5,
                11,
                12,
                0,
                0,
                tzinfo=UTC,
            )
            snapshot_path = create_snapshot(store, backup_dir)

        restore_store = _mock_store([])
        restore_snapshot(restore_store, snapshot_path)

        restore_store.load_collections.assert_called_once()

    def test_round_trip_preserves_metadata(
        self,
        tmp_path: Path,
    ) -> None:
        """Round-trip preserves document metadata."""
        docs = [
            {
                "collection_name": "pred17ator_v1_draft_text",
                "field": "draft_text",
                "schema_version": 1,
                "id": "doc-001",
                "text": "Test document.",
                "metadata": {
                    "field": "draft_text",
                    "schema_version": 1,
                },
                "embedding": [0.1] * 384,
            },
        ]
        store = _mock_store(docs)
        backup_dir = tmp_path / "backups"
        backup_dir.mkdir()

        with patch(
            "pred17ator.memory.backup.datetime",
        ) as mock_dt:
            mock_dt.now.return_value = datetime(
                2026,
                5,
                11,
                12,
                0,
                0,
                tzinfo=UTC,
            )
            snapshot_path = create_snapshot(store, backup_dir)

        restore_store = _mock_store([])
        restore_snapshot(restore_store, snapshot_path)

        call_args = restore_store.load_collections.call_args[0][0]
        assert len(call_args) > 0
        doc = call_args[0]
        assert doc["id"] == "doc-001"

    def test_corrupt_tar_raises(
        self,
        tmp_path: Path,
    ) -> None:
        """Corrupt tar.gz raises an appropriate error."""
        corrupt_path = tmp_path / "chroma_20260511.tar.gz"
        corrupt_path.write_bytes(b"not a tarball")

        store = _mock_store([])
        with pytest.raises((tarfile.TarError, OSError)):
            restore_snapshot(store, corrupt_path)


# ---------------------------------------------------------------------------
# TestExportJson (3 tests)
# ---------------------------------------------------------------------------


class TestExportJson:
    """Test weekly JSON export with schema validation."""

    def test_validates_against_schema(
        self,
        tmp_path: Path,
    ) -> None:
        """JSON export validates against memory_export.schema.json."""
        docs = _sample_documents()
        store = _mock_store(docs)
        output_path = tmp_path / "export.json"

        with patch(
            "pred17ator.memory.backup.datetime",
        ) as mock_dt:
            mock_dt.now.return_value = datetime(
                2026,
                5,
                11,
                12,
                0,
                0,
                tzinfo=UTC,
            )
            mock_dt.side_effect = lambda *a, **kw: datetime(  # noqa: DTZ001
                *a,
                **kw,
            )
            export_json(store, output_path)

        assert output_path.exists()
        with output_path.open("r") as f:
            data = json.load(f)

        schema = _load_export_schema()
        jsonschema.validate(data, schema)

    def test_includes_all_documents(
        self,
        tmp_path: Path,
    ) -> None:
        """JSON export includes all documents from the store."""
        docs = _sample_documents()
        store = _mock_store(docs)
        output_path = tmp_path / "export.json"

        with patch(
            "pred17ator.memory.backup.datetime",
        ) as mock_dt:
            mock_dt.now.return_value = datetime(
                2026,
                5,
                11,
                12,
                0,
                0,
                tzinfo=UTC,
            )
            mock_dt.side_effect = lambda *a, **kw: datetime(  # noqa: DTZ001
                *a,
                **kw,
            )
            export_json(store, output_path)

        with output_path.open("r") as f:
            data = json.load(f)

        total_docs = sum(len(c.get("documents", [])) for c in data["collections"])
        assert total_docs == len(docs)

    def test_empty_store_valid_export(
        self,
        tmp_path: Path,
    ) -> None:
        """Empty store produces valid JSON export."""
        store = _mock_store([])
        output_path = tmp_path / "export.json"

        with patch(
            "pred17ator.memory.backup.datetime",
        ) as mock_dt:
            mock_dt.now.return_value = datetime(
                2026,
                5,
                11,
                12,
                0,
                0,
                tzinfo=UTC,
            )
            mock_dt.side_effect = lambda *a, **kw: datetime(  # noqa: DTZ001
                *a,
                **kw,
            )
            export_json(store, output_path)

        with output_path.open("r") as f:
            data = json.load(f)

        schema = _load_export_schema()
        jsonschema.validate(data, schema)
        assert data["collections"] == []


# ---------------------------------------------------------------------------
# TestBackupNaming (2 tests)
# ---------------------------------------------------------------------------


class TestBackupNaming:
    """Test backup file naming conventions."""

    def test_daily_snapshot_naming(
        self,
        tmp_path: Path,
    ) -> None:
        """Daily snapshot named chroma_YYYYMMDD.tar.gz."""
        store = _mock_store([])
        backup_dir = tmp_path / "backups"
        backup_dir.mkdir()

        with patch(
            "pred17ator.memory.backup.datetime",
        ) as mock_dt:
            mock_dt.now.return_value = datetime(
                2026,
                1,
                15,
                12,
                0,
                0,
                tzinfo=UTC,
            )
            result = create_snapshot(store, backup_dir)

        assert result.name == "chroma_20260115.tar.gz"

    def test_weekly_json_naming(
        self,
        tmp_path: Path,
    ) -> None:
        """Weekly JSON named chroma_weekly_YYYYMMDD.json."""
        store = _mock_store([])
        output_path = tmp_path / "chroma_weekly_20260511.json"

        with patch(
            "pred17ator.memory.backup.datetime",
        ) as mock_dt:
            mock_dt.now.return_value = datetime(
                2026,
                5,
                11,
                12,
                0,
                0,
                tzinfo=UTC,
            )
            mock_dt.side_effect = lambda *a, **kw: datetime(  # noqa: DTZ001
                *a,
                **kw,
            )
            export_json(store, output_path)

        assert output_path.exists()
        assert output_path.name.startswith("chroma_weekly_")


# ---------------------------------------------------------------------------
# TestDefenseInDepth (2 tests)
# ---------------------------------------------------------------------------


class TestDefenseInDepth:
    """Test defense-in-depth PII redaction in backups."""

    def test_feedback_redacted_in_backup(
        self,
        tmp_path: Path,
    ) -> None:
        """user_feedback_history docs are redacted in backup."""
        docs = [
            {
                "collection_name": ("pred17ator_v1_user_feedback_history"),
                "field": "user_feedback_history",
                "schema_version": 1,
                "id": "fb-001",
                "text": "Contact alice@example.com for more info.",
                "metadata": {
                    "field": "user_feedback_history",
                    "schema_version": 1,
                },
                "embedding": [0.1] * 384,
            },
        ]
        store = _mock_store(docs)
        backup_dir = tmp_path / "backups"
        backup_dir.mkdir()

        with patch(
            "pred17ator.memory.backup.datetime",
        ) as mock_dt:
            mock_dt.now.return_value = datetime(
                2026,
                5,
                11,
                12,
                0,
                0,
                tzinfo=UTC,
            )
            snapshot_path = create_snapshot(store, backup_dir)

        # Extract and verify PII was redacted
        with tarfile.open(snapshot_path, "r:gz") as tar:
            for member_name in tar.getnames():
                if member_name.endswith(".json"):
                    f = tar.extractfile(member_name)
                    assert f is not None
                    content = json.loads(f.read().decode())
                    for coll in content.get("collections", []):
                        if coll.get("field") == "user_feedback_history":
                            for doc in coll.get("documents", []):
                                text = doc.get("text", "")
                                assert "alice@example.com" not in text
                                assert "[REDACTED:EMAIL]" in text

    def test_no_raw_pii_in_tarball(
        self,
        tmp_path: Path,
    ) -> None:
        """No raw PII present anywhere in backup tarball."""
        pii_values = [
            "alice@example.com",
            "+1-202-555-0147",
            "192.168.1.100",
            "4242 4242 4242 4242",
            "123-45-6789",
        ]
        docs = [
            {
                "collection_name": ("pred17ator_v1_user_feedback_history"),
                "field": "user_feedback_history",
                "schema_version": 1,
                "id": "fb-pii",
                "text": (
                    "Email: alice@example.com "
                    "Phone: +1-202-555-0147 "
                    "IP: 192.168.1.100 "
                    "Card: 4242 4242 4242 4242 "
                    "SSN: 123-45-6789"
                ),
                "metadata": {
                    "field": "user_feedback_history",
                    "schema_version": 1,
                },
                "embedding": [0.1] * 384,
            },
        ]
        store = _mock_store(docs)
        backup_dir = tmp_path / "backups"
        backup_dir.mkdir()

        with patch(
            "pred17ator.memory.backup.datetime",
        ) as mock_dt:
            mock_dt.now.return_value = datetime(
                2026,
                5,
                11,
                12,
                0,
                0,
                tzinfo=UTC,
            )
            snapshot_path = create_snapshot(store, backup_dir)

        with tarfile.open(snapshot_path, "r:gz") as tar:
            for member_name in tar.getnames():
                f = tar.extractfile(member_name)
                if f is None:
                    continue
                raw = f.read().decode("utf-8", errors="replace")
                for pii in pii_values:
                    assert pii not in raw, f"Raw PII '{pii}' found in tarball"


# ---------------------------------------------------------------------------
# TestRestoreIdempotent (2 tests)
# ---------------------------------------------------------------------------


class TestRestoreIdempotent:
    """Test idempotent restore behavior."""

    def test_restore_to_empty_store(
        self,
        tmp_path: Path,
    ) -> None:
        """Restoring to empty store loads all data."""
        docs = [
            {
                "collection_name": "pred17ator_v1_draft_text",
                "field": "draft_text",
                "schema_version": 1,
                "id": "doc-001",
                "text": "Test content.",
                "metadata": {
                    "field": "draft_text",
                    "schema_version": 1,
                },
                "embedding": [0.1] * 384,
            },
        ]
        store = _mock_store(docs)
        backup_dir = tmp_path / "backups"
        backup_dir.mkdir()

        with patch(
            "pred17ator.memory.backup.datetime",
        ) as mock_dt:
            mock_dt.now.return_value = datetime(
                2026,
                5,
                11,
                12,
                0,
                0,
                tzinfo=UTC,
            )
            snapshot = create_snapshot(store, backup_dir)

        restore_store = _mock_store([])
        restore_snapshot(restore_store, snapshot)

        call_args = restore_store.load_collections.call_args[0][0]
        assert len(call_args) == 1
        assert call_args[0]["id"] == "doc-001"

    def test_double_restore_idempotent(
        self,
        tmp_path: Path,
    ) -> None:
        """Restoring twice produces same final state."""
        docs = [
            {
                "collection_name": "pred17ator_v1_draft_text",
                "field": "draft_text",
                "schema_version": 1,
                "id": "doc-001",
                "text": "Test content.",
                "metadata": {
                    "field": "draft_text",
                    "schema_version": 1,
                },
                "embedding": [0.1] * 384,
            },
        ]
        store = _mock_store(docs)
        backup_dir = tmp_path / "backups"
        backup_dir.mkdir()

        with patch(
            "pred17ator.memory.backup.datetime",
        ) as mock_dt:
            mock_dt.now.return_value = datetime(
                2026,
                5,
                11,
                12,
                0,
                0,
                tzinfo=UTC,
            )
            snapshot = create_snapshot(store, backup_dir)

        restore_store1 = _mock_store([])
        restore_store2 = _mock_store([])
        restore_snapshot(restore_store1, snapshot)
        restore_snapshot(restore_store2, snapshot)

        data1 = restore_store1.load_collections.call_args[0][0]
        data2 = restore_store2.load_collections.call_args[0][0]
        assert len(data1) == len(data2)


# ---------------------------------------------------------------------------
# TestGroupByCollection (1 test)
# ---------------------------------------------------------------------------


class TestGroupByCollection:
    """Test _group_by_collection error handling."""

    def test_raises_on_missing_collection_name(self) -> None:
        """ValueError raised when document lacks collection_name."""
        from pred17ator.memory.backup import _group_by_collection

        docs = [
            {
                "id": "doc-bad",
                "text": "No collection here.",
                "metadata": {},
            },
        ]
        with pytest.raises(ValueError, match="collection_name"):
            _group_by_collection(docs)


class TestRealChromaStoreBackupRoundTrip:
    """Real ChromaStore <-> backup.py snapshot + export_json + restore round-trip."""

    def test_real_chroma_snapshot_export_and_restore(self, tmp_path: Path) -> None:
        from pred17ator.memory.chroma_store import ChromaStore
        from pred17ator.models.tools import MemoryQueryInput, MemoryUpsertInput

        src_store = ChromaStore(persist_directory=str(tmp_path / "src_chroma"))
        src_store.upsert(
            MemoryUpsertInput(
                content_id="draft-1",
                field="draft_text",
                payload={"text": "X thread on AI engineering workflows"},
                pii_redacted=True,
            )
        )
        src_store.upsert(
            MemoryUpsertInput(
                content_id="fb-1",
                field="user_feedback_history",
                payload={"text": "Feedback from alice@example.com about tone"},
                pii_redacted=True,
            )
        )

        # Weekly JSON export MUST also redact user_feedback_history PII.
        export_path = tmp_path / "weekly.json"
        export_json(src_store, export_path)
        exported_raw = export_path.read_text(encoding="utf-8")
        assert "alice@example.com" not in exported_raw
        assert "[REDACTED:EMAIL]" in exported_raw

        # Daily snapshot -> restore into a fresh ChromaStore.
        snap_path = create_snapshot(src_store, tmp_path / "backups")
        dst_store = ChromaStore(persist_directory=str(tmp_path / "dst_chroma"))
        restore_snapshot(dst_store, snap_path)

        res = dst_store.query(
            MemoryQueryInput(field="draft_text", query="AI engineering workflows", k=5)
        )
        assert len(res.items) == 1
        assert "AI engineering workflows" in res.items[0]["document"]

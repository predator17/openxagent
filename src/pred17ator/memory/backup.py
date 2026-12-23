"""Memory backup and restore -- daily tar.gz snapshot, weekly JSON export.

Provides Python-level primitives for backup operations per PRD
ssMemory Layer and Doc #11 ss10-11. Shell scripts in Doc #11 ss10.2
compose these with encryption and remote-copy.

Functions:
    - ``create_snapshot()``: Daily tar.gz of Chroma data.
    - ``export_json()``: Weekly full JSON export.
    - ``restore_snapshot()``: Restore from tar.gz.

Defense-in-depth: ``create_snapshot()`` runs PII redaction on
``user_feedback_history`` documents regardless of original flag.

References:
    - PRD ssMemory Layer
    - Doc #11 ss10, ss11
    - TASK-012 (PII redactor + memory backup/restore)
"""

from __future__ import annotations

from datetime import UTC, datetime
import io
import json
from pathlib import Path
import tarfile
from typing import Any, Protocol, runtime_checkable

import jsonschema
import structlog

from pred17ator.memory.pii import MemoryPIIRedactor

logger = structlog.get_logger()

# ---------------------------------------------------------------------------
# Store protocol for duck-typed ChromaStore dependency
# ---------------------------------------------------------------------------


@runtime_checkable
class _BackupStore(Protocol):
    """Protocol for store objects used in backup operations."""

    def get_all_collections_data(self) -> list[dict[str, Any]]: ...
    def load_collections(self, data: list[dict[str, Any]]) -> None: ...


# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

_EXPORT_VERSION = 1
_FEEDBACK_FIELD = "user_feedback_history"
_SCHEMA_PATH = Path(__file__).with_name("memory_export.schema.json")
_MAX_RESTORE_BYTES = 50 * 1024 * 1024  # 50 MiB decompression cap
_SNAPSHOT_DATA_ENTRY = "data.json"


# ---------------------------------------------------------------------------
# Internal helpers
# ---------------------------------------------------------------------------


def _redact_feedback_docs(
    documents: list[dict[str, Any]],
    redactor: MemoryPIIRedactor,
) -> list[dict[str, Any]]:
    """Redact PII in user_feedback_history documents.

    Defense-in-depth: always redact feedback docs regardless of
    original pii_redacted flag.
    """
    result = []
    for document in documents:
        entry = document
        if entry.get("field") == _FEEDBACK_FIELD:
            redacted_text = redactor.redact(
                entry.get("text", ""),
                field=_FEEDBACK_FIELD,
            )
            entry = {**entry, "text": redacted_text}
        result.append(entry)
    return result


def _group_by_collection(
    documents: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    """Group documents by collection_name.

    Raises:
        ValueError: If a document lacks ``collection_name`` metadata,
            which would produce an invalid export per the JSON schema.
    """
    collections: dict[str, dict[str, Any]] = {}
    for doc in documents:
        coll_name = doc.get("collection_name")
        if not coll_name:
            logger.warning(
                "document_missing_collection",
                doc_id=doc.get("id", "unknown"),
            )
            msg = (
                f"Document '{doc.get('id', 'unknown')}' lacks"
                f" 'collection_name' metadata; cannot group"
            )
            raise ValueError(msg)
        if coll_name not in collections:
            collections[coll_name] = {
                "name": coll_name,
                "field": doc.get("field", ""),
                "schema_version": doc.get("schema_version", 1),
                "document_count": 0,
                "documents": [],
            }
        collections[coll_name]["documents"].append(
            {
                "id": doc.get("id", ""),
                "text": doc.get("text", ""),
                "metadata": doc.get("metadata", {}),
                "embedding": doc.get("embedding"),
            },
        )
        collections[coll_name]["document_count"] += 1
    return list(collections.values())


def _validate_export(export_data: dict[str, Any]) -> None:
    """Validate export data against memory_export.schema.json.

    Args:
        export_data: The export dict to validate.

    Raises:
        jsonschema.ValidationError: If the data does not conform.
    """
    if _SCHEMA_PATH.exists():
        with _SCHEMA_PATH.open("r") as f:
            schema = json.load(f)
        jsonschema.validate(export_data, schema)
    else:
        logger.warning(
            "schema_file_not_found",
            path=str(_SCHEMA_PATH),
        )


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------


def create_snapshot(
    store: _BackupStore,
    backup_dir: Path,
    *,
    redactor: MemoryPIIRedactor | None = None,
) -> Path:
    """Create a daily tar.gz snapshot of Chroma data.

    Defense-in-depth: ``user_feedback_history`` documents are
    PII-redacted before inclusion in the backup.
    """
    backup_dir.mkdir(parents=True, exist_ok=True)
    if redactor is None:
        redactor = MemoryPIIRedactor()

    documents = store.get_all_collections_data()
    documents = _redact_feedback_docs(documents, redactor)

    today = datetime.now(UTC).date()
    filename = f"chroma_{today.strftime('%Y%m%d')}.tar.gz"
    filepath = backup_dir / filename

    collections = _group_by_collection(documents)

    export_data = {
        "version": _EXPORT_VERSION,
        "exported_at": datetime.now(UTC).isoformat(),
        "source": "chroma",
        "collections": collections,
    }

    with tarfile.open(filepath, "w:gz") as tar:
        data_bytes = json.dumps(export_data).encode("utf-8")
        info = tarfile.TarInfo(name="data.json")
        info.size = len(data_bytes)
        tar.addfile(info, io.BytesIO(data_bytes))

    logger.info(
        "created_snapshot",
        filepath=str(filepath),
        document_count=len(documents),
    )
    return filepath


def export_json(
    store: _BackupStore,
    output_path: Path,
    *,
    redactor: MemoryPIIRedactor | None = None,
) -> Path:
    """Export all Chroma data to a JSON file.

    Defense-in-depth: ``user_feedback_history`` documents are PII-redacted
    before export, matching ``create_snapshot()``. Validates the output
    against ``memory_export.schema.json``.
    """
    if redactor is None:
        redactor = MemoryPIIRedactor()

    documents = store.get_all_collections_data()
    documents = _redact_feedback_docs(documents, redactor)
    collections = _group_by_collection(documents)

    export_data = {
        "version": _EXPORT_VERSION,
        "exported_at": datetime.now(UTC).isoformat(),
        "source": "chroma",
        "collections": collections,
    }

    _validate_export(export_data)

    output_path.parent.mkdir(parents=True, exist_ok=True)
    with output_path.open("w") as f:
        json.dump(export_data, f, indent=2, default=str)

    logger.info(
        "exported_json",
        filepath=str(output_path),
        document_count=len(documents),
    )
    return output_path


def restore_snapshot(
    store: _BackupStore,
    backup_path: Path,
) -> None:
    """Restore Chroma data from a tar.gz snapshot.

    Security hardening:
        * Accepts ONLY a regular file member named exactly ``"data.json"``
          (rejecting symlinks, directories, traversal paths, and unexpected
          entries).
        * Enforces a strict 50 MiB cap on both tar header size and actual
          decompressed bytes read to block gzip/tar decompression bombs.
        * Validates the parsed JSON payload against ``memory_export.schema.json``
          via :func:`_validate_export` before mutating *store*.

    Raises:
        tarfile.TarError: If the backup archive is corrupt.
        ValueError: If ``data.json`` is missing, not a regular file, exceeds
            the 50 MiB safety limit, or is malformed JSON.
        jsonschema.ValidationError: If the payload fails schema validation.
        OSError: If the file cannot be read.
    """
    restored = False
    with tarfile.open(backup_path, "r:gz") as tar:
        for member in tar.getmembers():
            if member.name != _SNAPSHOT_DATA_ENTRY:
                continue
            if not member.isfile():
                msg = f"Snapshot entry '{_SNAPSHOT_DATA_ENTRY}' must be a regular file"
                raise ValueError(msg)
            if member.size > _MAX_RESTORE_BYTES:
                msg = (
                    f"Snapshot entry '{_SNAPSHOT_DATA_ENTRY}' exceeds maximum "
                    f"allowed size ({_MAX_RESTORE_BYTES} bytes)"
                )
                raise ValueError(msg)

            extracted = tar.extractfile(member)
            if extracted is None:
                msg = f"Failed to extract '{_SNAPSHOT_DATA_ENTRY}' from snapshot"
                raise ValueError(msg)
            raw_bytes = extracted.read(_MAX_RESTORE_BYTES + 1)
            if len(raw_bytes) > _MAX_RESTORE_BYTES:
                msg = (
                    f"Decompressed snapshot payload exceeds maximum "
                    f"allowed size ({_MAX_RESTORE_BYTES} bytes)"
                )
                raise ValueError(msg)

            data = json.loads(raw_bytes.decode("utf-8"))
            if not isinstance(data, dict):
                msg = "Snapshot payload root must be a JSON object"
                raise TypeError(msg)
            _validate_export(data)

            all_docs = [
                {
                    "collection_name": coll.get("name", ""),
                    "field": coll.get("field", ""),
                    "schema_version": coll.get(
                        "schema_version",
                        1,
                    ),
                    **doc,
                }
                for coll in data.get("collections", [])
                for doc in coll.get("documents", [])
            ]
            store.load_collections(all_docs)
            restored = True
            break

    if not restored:
        msg = f"Snapshot archive is missing required regular file '{_SNAPSHOT_DATA_ENTRY}'"
        raise ValueError(msg)

    logger.info(
        "restored_snapshot",
        backup_path=str(backup_path),
    )

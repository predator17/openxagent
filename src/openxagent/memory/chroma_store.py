"""Chroma vector store backend — MemoryStore Protocol and ChromaStore.

Provides the ``MemoryStore`` Protocol (abstract interface) and
``ChromaStore`` (concrete implementation using Chroma in-process or
persistent mode), including ``get_all_collections_data()`` and
``load_collections()`` for snapshot backup and JSON export/restore.

References:
    - PRD §Memory Layer
    - HLD §8 (Shared Memory Layer)
    - Doc #7 §19.6 (Memory I/O contracts)
    - ADR-0003 (Chroma as MVP)
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any, Protocol, cast, runtime_checkable

import chromadb
import structlog

from openxagent.memory._embedding import (
    COLLECTION_PREFIX,
    CURRENT_SCHEMA_VERSION,
    EMBEDDING_DIMENSION,
    METADATA_VERSION_KEY,
    default_embedding_fn,
)
from openxagent.memory.pii import MemoryPIIRedactor
from openxagent.models.memory import MEMORY_FIELDS
from openxagent.models.tools import (
    MemoryQueryInput,
    MemoryQueryOutput,
    MemoryUpsertInput,
)

if TYPE_CHECKING:
    from chromadb.api.models.Collection import Collection

logger = structlog.get_logger()

# Re-export constants for backward compatibility with __init__.py.
__all__ = [
    "COLLECTION_PREFIX",
    "CURRENT_SCHEMA_VERSION",
    "EMBEDDING_DIMENSION",
    "ChromaStore",
    "MemoryStore",
    "default_embedding_fn",
]

# ---------------------------------------------------------------------------
# PII redactor singleton for pre-storage redaction (Doc #12 ss13.2)
# gateway=None: storage-level redaction uses regex + NER only (no LLM).
# ---------------------------------------------------------------------------

_pii_redactor = MemoryPIIRedactor(gateway=None)


# ---------------------------------------------------------------------------
# MemoryStore Protocol (Doc #7 §19.6 interface)
# ---------------------------------------------------------------------------


@runtime_checkable
class MemoryStore(Protocol):
    """Abstract interface for the memory backend (HLD §8.3).

    Methods mirror Doc #7 §19.6 tool names. Future ``PineconeStore``
    swaps in via dependency injection.
    """

    def upsert(self, data: MemoryUpsertInput) -> None:
        """Insert or update a document in the memory store."""
        ...

    def query(self, query: MemoryQueryInput) -> MemoryQueryOutput:
        """Query the memory store for similar documents."""
        ...

    def migrate(self, old_version: int, new_version: int) -> None:
        """Migrate data from *old_version* to *new_version* collection."""
        ...

    def get_version(self) -> int:
        """Return the current schema version."""
        ...


# ---------------------------------------------------------------------------
# ChromaStore — concrete MemoryStore implementation
# ---------------------------------------------------------------------------


class ChromaStore:
    """Chroma-backed memory store (ADR-0003).

    Uses Chroma in-process mode (``chromadb.Client()``) by default or
    persistent mode (``chromadb.PersistentClient()``) when a path is
    provided. Embedding is delegated to the injected *embedding_fn*.

    Args:
        embedding_fn: Callable mapping list[str] -> list[list[float]].
        persist_directory: Optional path for Chroma persistent storage.
            When ``None``, uses ephemeral in-process mode.
    """

    def __init__(
        self,
        *,
        embedding_fn: Any | None = None,  # noqa: ANN401
        persist_directory: str | None = None,
    ) -> None:
        """Initialize ChromaStore with optional embedding function and path."""
        self._embedding_fn = embedding_fn or default_embedding_fn
        self._version = CURRENT_SCHEMA_VERSION
        self._collections: dict[str, Collection] = {}

        if persist_directory is not None:
            self._client = chromadb.PersistentClient(path=persist_directory)
        else:
            self._client = chromadb.Client()

    # -- Public interface (MemoryStore Protocol) -----------------------------

    def upsert(self, data: MemoryUpsertInput) -> None:
        """Insert or update a document (Doc #7 §19.6 ``memory.upsert``).

        Applies PII redaction via ``MemoryPIIRedactor`` when
        ``data.pii_redacted`` is ``False``.
        """
        text = data.payload.get("text", "")
        if not text:
            logger.debug(
                "skipping_empty_upsert",
                content_id=data.content_id,
            )
            return

        if not data.pii_redacted:
            text = _pii_redactor.redact(text, field=data.field)

        try:
            embeddings = self._embedding_fn([text])
        except Exception:
            logger.exception("embedding_failed", content_id=data.content_id)
            return

        try:
            self._upsert_to_collection(
                field=data.field,
                content_id=data.content_id,
                text=text,
                embedding=embeddings[0],
            )
        except Exception:
            logger.exception("chroma_upsert_failed", content_id=data.content_id)

    def query(self, query: MemoryQueryInput) -> MemoryQueryOutput:
        """Query similar documents (Doc #7 §19.6 ``memory.query``).

        Returns empty output on failure (graceful degradation HLD §8.3).
        """
        try:
            return self._query_collection(query)
        except Exception:
            logger.exception("chroma_query_failed", field=query.field)
            return MemoryQueryOutput(items=[], distances=[])

    def migrate(self, old_version: int, new_version: int) -> None:
        """Migrate data from *old_version* to *new_version* collections.

        Copies all documents with re-embedding across MEMORY_FIELDS.
        """
        for field in MEMORY_FIELDS:
            old_name = self._get_collection_name(old_version, field)
            new_name = self._get_collection_name(new_version, field)

            try:
                old_collection = self._client.get_collection(old_name)
            except Exception:
                logger.debug("collection_not_found_skipping", collection=old_name)
                continue

            results = old_collection.get(include=["documents", "metadatas"])
            if not results["ids"]:
                continue

            new_collection = self._client.get_or_create_collection(new_name)
            documents = results["documents"] or []
            if documents:
                embeddings = self._embedding_fn(documents)
                metadatas = [
                    {**(m or {}), METADATA_VERSION_KEY: new_version}
                    for m in (results["metadatas"] or [{}] * len(documents))
                ]
                new_collection.upsert(
                    ids=results["ids"],
                    documents=documents,
                    embeddings=cast("Any", embeddings),
                    metadatas=cast("Any", metadatas),
                )

        self._version = new_version
        self._collections.clear()

    def get_version(self) -> int:
        """Return the current schema version."""
        return self._version

    # -- Backup/Restore protocol (_BackupStore in memory/backup.py) ----------

    def get_all_collections_data(self) -> list[dict[str, Any]]:
        """Export all documents across all ``MEMORY_FIELDS`` for backup/JSON export."""
        exported: list[dict[str, Any]] = []
        for field in MEMORY_FIELDS:
            coll_name = self._get_collection_name(self._version, field)
            try:
                collection = self._client.get_collection(coll_name)
            except Exception:
                logger.debug("export_collection_missing", collection=coll_name)
                continue

            results = collection.get(include=["documents", "metadatas", "embeddings"])
            ids = results.get("ids") or []
            if not ids:
                continue
            documents = results.get("documents") or [""] * len(ids)
            metadatas = results.get("metadatas") or [{}] * len(ids)
            raw_embeddings = results.get("embeddings")
            embeddings_list: list[Any] = (
                list(raw_embeddings) if raw_embeddings is not None else [None] * len(ids)
            )

            for doc_id, text, meta, emb in zip(
                ids, documents, metadatas, embeddings_list, strict=True
            ):
                emb_py: list[float] | None = None
                if emb is not None:
                    emb_py = [float(x) for x in (emb.tolist() if hasattr(emb, "tolist") else emb)]
                exported.append(
                    {
                        "collection_name": coll_name,
                        "field": field,
                        "schema_version": self._version,
                        "id": str(doc_id),
                        "text": str(text or ""),
                        "metadata": dict(meta or {}),
                        "embedding": emb_py,
                    }
                )
        return exported

    def load_collections(self, data: list[dict[str, Any]]) -> None:
        """Restore exported documents back into Chroma collections."""
        grouped: dict[str, list[dict[str, Any]]] = {}
        for doc in data:
            field = str(doc.get("field") or "draft_text")
            version = int(doc.get("schema_version") or self._version)
            coll_name = str(doc.get("collection_name") or self._get_collection_name(version, field))
            grouped.setdefault(coll_name, []).append(doc)

        for coll_name, docs in grouped.items():
            collection = self._client.get_or_create_collection(coll_name)
            self._collections[coll_name] = collection

            ids: list[str] = []
            texts: list[str] = []
            embeddings: list[list[float]] = []
            metadatas: list[dict[str, Any]] = []

            for doc in docs:
                doc_id = str(doc.get("id", ""))
                text = str(doc.get("text", ""))
                if not doc_id:
                    continue
                emb = doc.get("embedding")
                if not emb:
                    emb = self._embedding_fn([text])[0]
                meta = dict(doc.get("metadata") or {})
                if "field" not in meta and doc.get("field"):
                    meta["field"] = str(doc["field"])
                meta.setdefault(
                    METADATA_VERSION_KEY,
                    int(doc.get("schema_version") or self._version),
                )

                ids.append(doc_id)
                texts.append(text)
                embeddings.append([float(x) for x in emb])
                metadatas.append(meta)

            if ids:
                collection.upsert(
                    ids=ids,
                    documents=texts,
                    embeddings=cast("Any", embeddings),
                    metadatas=cast("Any", metadatas),
                )

    # -- Internal helpers ----------------------------------------------------

    def _get_collection_name(self, version: int, field: str) -> str:
        """Build collection name: ``openxagent_v{N}_{field}``."""
        return f"{COLLECTION_PREFIX}_v{version}_{field}"

    def _get_or_create_collection(
        self,
        version: int,
        field: str,
    ) -> Collection:
        """Get or create a Chroma collection for the given field."""
        name = self._get_collection_name(version, field)
        if name not in self._collections:
            self._collections[name] = self._client.get_or_create_collection(name)
        return self._collections[name]

    def _upsert_to_collection(
        self,
        *,
        field: str,
        content_id: str,
        text: str,
        embedding: list[float],
    ) -> None:
        """Insert or update a single document in a Chroma collection."""
        collection = self._get_or_create_collection(self._version, field)
        collection.upsert(
            ids=[content_id],
            documents=[text],
            embeddings=cast("Any", [embedding]),
            metadatas=cast("Any", [{"field": field, METADATA_VERSION_KEY: self._version}]),
        )

    def _query_collection(self, query: MemoryQueryInput) -> MemoryQueryOutput:
        """Execute a similarity query against a Chroma collection."""
        collection = self._get_or_create_collection(self._version, query.field)
        count = collection.count()
        if count == 0:
            return MemoryQueryOutput(items=[], distances=[])
        query_embedding = self._embedding_fn([query.query])[0]

        results = collection.query(
            query_embeddings=cast("Any", [query_embedding]),
            n_results=min(query.k, count),
            include=["documents", "distances", "metadatas"],
        )

        items: list[dict[str, Any]] = []
        distances: list[float] = []

        if results["documents"] and results["documents"][0]:
            docs = results["documents"][0]
            _dists = results["distances"]
            dists = _dists[0] if _dists else [0.0] * len(docs)
            _metas = results["metadatas"]
            metas = _metas[0] if _metas else [{}] * len(docs)

            for doc, dist, meta in zip(docs, dists, metas, strict=True):
                items.append(
                    {
                        "document": doc,
                        "metadata": meta or {},
                    }
                )
                distances.append(dist)

        return MemoryQueryOutput(items=items, distances=distances)

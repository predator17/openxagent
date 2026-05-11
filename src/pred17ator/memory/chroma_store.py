"""Chroma vector store backend — MemoryStore Protocol and ChromaStore.

Provides the ``MemoryStore`` Protocol (abstract interface) and
``ChromaStore`` (concrete implementation using Chroma in-process or
persistent mode).

References:
    - PRD §Memory Layer
    - HLD §8 (Shared Memory Layer)
    - Doc #7 §19.6 (Memory I/O contracts)
    - ADR-0003 (Chroma as MVP)
"""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING, Any, Protocol, runtime_checkable

import chromadb

from pred17ator.memory.pii import MemoryPIIRedactor
from pred17ator.models.memory import MEMORY_FIELDS
from pred17ator.models.tools import (
    MemoryQueryInput,
    MemoryQueryOutput,
    MemoryUpsertInput,
)

if TYPE_CHECKING:
    from chromadb.api.models.Collection import Collection

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Constants — PRD §Memory Layer, HLD §8.1
# ---------------------------------------------------------------------------

COLLECTION_PREFIX: str = "pred17ator"
"""Prefix for Chroma collection names (ADR-0003)."""

CURRENT_SCHEMA_VERSION: int = 1
"""Current schema version for versioned collection names."""

EMBEDDING_DIMENSION: int = 384
"""Embedding dimension for all-MiniLM-L6-v2 (PRD §Memory Layer)."""

_METADATA_VERSION_KEY: str = "schema_version"


# ---------------------------------------------------------------------------
# Default embedding function using sentence-transformers
# ---------------------------------------------------------------------------


def default_embedding_fn(texts: list[str]) -> list[list[float]]:
    """Embed *texts* using sentence-transformers all-MiniLM-L6-v2.

    Returns a list of 384-dim float vectors, one per input text.
    Loads the model lazily on first call (approx 90 MB).

    Args:
        texts: List of strings to embed.

    Returns:
        List of 384-dim embedding vectors.
    """
    from sentence_transformers import SentenceTransformer

    model = SentenceTransformer("all-MiniLM-L6-v2")
    return model.encode(texts).tolist()  # type: ignore[no-any-return]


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

    Methods mirror Doc #7 §19.6 tool names.  Future ``PineconeStore``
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
    provided.  Embedding is delegated to the injected *embedding_fn*
    (default: sentence-transformers all-MiniLM-L6-v2).

    Args:
        embedding_fn: Callable mapping list[str] -> list[list[float]].
        persist_directory: Optional path for Chroma persistent storage.
            When ``None``, uses ephemeral in-process mode.

    References:
        - HLD §8.3 (Memory Subsystem Architecture)
        - ADR-0003 (Chroma as MVP)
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
                "Skipping upsert with empty text for content_id=%s",
                data.content_id,
            )
            return

        # PII redaction for non-redacted content
        if not data.pii_redacted:
            text = _pii_redactor.redact(text, field=data.field)

        # Embed the text
        try:
            embeddings = self._embedding_fn([text])
        except Exception:
            logger.exception("Embedding failed for content_id=%s", data.content_id)
            return

        # Store in the appropriate collection
        try:
            self._upsert_to_collection(
                field=data.field,
                content_id=data.content_id,
                text=text,
                embedding=embeddings[0],
            )
        except Exception:
            logger.exception(
                "Chroma upsert failed for content_id=%s",
                data.content_id,
            )

    def query(self, query: MemoryQueryInput) -> MemoryQueryOutput:
        """Query similar documents (Doc #7 §19.6 ``memory.query``).

        Returns empty output on failure (graceful degradation HLD §8.3).
        """
        try:
            return self._query_collection(query)
        except Exception:
            logger.exception("Chroma query failed for field=%s", query.field)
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
                logger.debug(
                    "Collection %s not found, skipping",
                    old_name,
                )
                continue

            # Get all documents from old collection
            results = old_collection.get(include=["documents", "metadatas"])

            if not results["ids"]:
                continue

            # Create new collection
            new_collection = self._client.get_or_create_collection(new_name)

            # Copy documents with embeddings
            documents = results["documents"] or []
            if documents:
                embeddings = self._embedding_fn(documents)
                new_collection.upsert(
                    ids=results["ids"],
                    documents=documents,
                    embeddings=embeddings,
                    metadatas=results["metadatas"] or [],
                )

        # Update internal version
        self._version = new_version
        self._collections.clear()

    def get_version(self) -> int:
        """Return the current schema version."""
        return self._version

    # -- Internal helpers ----------------------------------------------------

    def _get_collection_name(self, version: int, field: str) -> str:
        """Build collection name: ``pred17ator_v{N}_{field}``."""
        return f"{COLLECTION_PREFIX}_v{version}_{field}"

    def _get_or_create_collection(
        self,
        version: int,
        field: str,
    ) -> Collection:
        """Get or create a Chroma collection for the given field."""
        name = self._get_collection_name(version, field)
        if name not in self._collections:
            self._collections[name] = self._client.get_or_create_collection(
                name,
            )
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
            embeddings=[embedding],
            metadatas=[{"field": field, _METADATA_VERSION_KEY: self._version}],
        )

    def _query_collection(self, query: MemoryQueryInput) -> MemoryQueryOutput:
        """Execute a similarity query against a Chroma collection."""
        query_embedding = self._embedding_fn([query.query])[0]
        collection = self._get_or_create_collection(self._version, query.field)

        results = collection.query(
            query_embeddings=[query_embedding],
            n_results=min(query.k, collection.count()) or 1,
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

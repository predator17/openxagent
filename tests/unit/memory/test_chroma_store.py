"""Unit tests for ChromaStore — MemoryStore Protocol, embedding, queries.

Tests verify TT-memory-001..010: insert/query round-trip returns correct
top-k; schema versioning; collection migration renames old -> new;
embedding dimension 384; PII redaction before write (using PIIScrubber);
MemoryStore Protocol compliance; graceful degradation on Chroma
unavailable.

References:
    - PRD §Memory Layer
    - HLD §8 (Shared Memory Layer)
    - Doc #7 §19.6 (Memory I/O contracts)
    - ADR-0003 (Chroma as MVP)
"""

from __future__ import annotations

import hashlib
import struct
from typing import Any
from unittest.mock import MagicMock

import pytest

from openxagent.memory.chroma_store import (
    COLLECTION_PREFIX,
    CURRENT_SCHEMA_VERSION,
    EMBEDDING_DIMENSION,
    ChromaStore,
    MemoryStore,
)
from openxagent.models.tools import (
    MemoryQueryInput,
    MemoryQueryOutput,
    MemoryUpsertInput,
)

# ---------------------------------------------------------------------------
# Deterministic mock embedding function — unit tests should NOT depend on
# downloading a 90 MB model.  Uses hash-based fixed-dimension vectors.
# Real model tested in integration tests only.
# ---------------------------------------------------------------------------


def _mock_embedding_fn(texts: list[str]) -> list[list[float]]:
    """Return deterministic 384-dim vectors for unit tests.

    Uses SHA-256 hash to generate repeatable float vectors.
    """
    result: list[list[float]] = []
    for text in texts:
        h = hashlib.sha256(text.encode()).digest()
        # Expand to 384 floats using struct unpacking with repetition
        floats: list[float] = []
        for i in range(EMBEDDING_DIMENSION):
            byte_idx = (i * 4) % len(h)
            # Use 4 bytes from hash, cycling through the 32-byte digest
            chunk = h[byte_idx : byte_idx + 4]
            if len(chunk) < 4:
                chunk = chunk + h[: 4 - len(chunk)]
            val = struct.unpack("<f", chunk)[0]
            # Normalize to [0, 1] range
            floats.append(abs(val % 1.0))
        result.append(floats)
    return result


@pytest.fixture()
def embedding_fn() -> Any:
    """Return the deterministic mock embedding function."""
    return _mock_embedding_fn


@pytest.fixture()
def store(embedding_fn: Any) -> ChromaStore:
    """Create a ChromaStore with in-process Chroma and mock embedder."""
    return ChromaStore(embedding_fn=embedding_fn)


# ===========================================================================
# Constants
# ===========================================================================


class TestConstants:
    """Verify constants match PRD §Memory Layer specification."""

    def test_collection_prefix(self) -> None:
        assert COLLECTION_PREFIX == "openxagent"

    def test_schema_version_is_1(self) -> None:
        assert CURRENT_SCHEMA_VERSION == 1

    def test_embedding_dimension_is_384(self) -> None:
        """PRD §Memory Layer: 384 dims for all-MiniLM-L6-v2."""
        assert EMBEDDING_DIMENSION == 384


# ===========================================================================
# MemoryStore Protocol compliance
# ===========================================================================


class TestMemoryStoreProtocol:
    """MemoryStore Protocol defines upsert, query, migrate, get_version."""

    def test_chroma_store_implements_protocol(self, store: ChromaStore) -> None:
        """ChromaStore should satisfy the MemoryStore Protocol."""
        assert isinstance(store, MemoryStore)

    def test_protocol_methods_callable(
        self,
        store: ChromaStore,
    ) -> None:
        """All MemoryStore Protocol methods are callable on ChromaStore."""
        assert callable(store.upsert)
        assert callable(store.query)
        assert callable(store.migrate)
        assert callable(store.get_version)


# ===========================================================================
# Upsert and Query Round-Trip
# ===========================================================================


class TestUpsertQueryRoundTrip:
    """Insert and query round-trip returns correct top-k results."""

    def test_upsert_and_query_basic(self, store: ChromaStore) -> None:
        """Basic upsert followed by query returns matching documents."""
        upsert_input = MemoryUpsertInput(
            content_id="test-001",
            field="draft_text",
            payload={"text": "Python is a popular programming language."},
            pii_redacted=True,
        )
        store.upsert(upsert_input)

        query_input = MemoryQueryInput(
            field="draft_text",
            query="programming language",
            k=5,
        )
        result = store.query(query_input)
        assert isinstance(result, MemoryQueryOutput)
        assert len(result.items) >= 1
        assert result.distances[0] >= 0.0

    def test_query_returns_top_k(self, store: ChromaStore) -> None:
        """Query respects the k parameter."""
        for i in range(5):
            upsert = MemoryUpsertInput(
                content_id=f"doc-{i}",
                field="draft_text",
                payload={"text": f"Document number {i} about topic {i}."},
                pii_redacted=True,
            )
            store.upsert(upsert)

        query = MemoryQueryInput(field="draft_text", query="document", k=3)
        result = store.query(query)
        assert len(result.items) <= 3

    def test_upsert_different_fields(self, store: ChromaStore) -> None:
        """Upsert to different fields stores separately."""
        store.upsert(
            MemoryUpsertInput(
                content_id="f-001",
                field="draft_text",
                payload={"text": "Draft content here."},
                pii_redacted=True,
            )
        )
        store.upsert(
            MemoryUpsertInput(
                content_id="f-002",
                field="style_keywords",
                payload={"text": "concise, professional"},
                pii_redacted=True,
            )
        )

        draft_result = store.query(
            MemoryQueryInput(
                field="draft_text",
                query="draft",
                k=5,
            )
        )
        style_result = store.query(
            MemoryQueryInput(
                field="style_keywords",
                query="professional",
                k=5,
            )
        )
        # Each field should have at least one result
        assert len(draft_result.items) >= 1
        assert len(style_result.items) >= 1


# ===========================================================================
# Embedding Dimension
# ===========================================================================


class TestEmbeddingDimension:
    """Production default_embedding_fn must produce normalized 384-dim vectors."""

    def test_embedding_produces_384_dims(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """Verify prod default_embedding_fn outputs deterministic unit-norm 384-dim vectors."""
        from openxagent.memory._embedding import default_embedding_fn

        monkeypatch.delenv("OPENXAGENT_MEMORY_EMBEDDING", raising=False)
        vectors = default_embedding_fn(["test sentence about AI", "completely different topic"])
        assert len(vectors) == 2
        assert len(vectors[0]) == EMBEDDING_DIMENSION == 384
        assert len(vectors[1]) == EMBEDDING_DIMENSION == 384
        # Deterministic across repeated calls
        assert default_embedding_fn(["test sentence about AI"])[0] == vectors[0]
        # Distinct inputs produce distinct embeddings
        assert vectors[0] != vectors[1]
        # Unit-normalized non-zero vector
        norm = sum(v * v for v in vectors[0]) ** 0.5
        assert norm == pytest.approx(1.0, abs=1e-6)


# ===========================================================================
# PII Redaction Before Write
# ===========================================================================


class TestPIIRedactionBeforeWrite:
    """PII is redacted before storage using PIIScrubber."""

    def test_email_redacted_before_storage(self, store: ChromaStore) -> None:
        """Email in payload text is redacted before Chroma write."""
        upsert = MemoryUpsertInput(
            content_id="pii-001",
            field="user_feedback_history",
            payload={"text": "User alice@example.com gave feedback"},
            pii_redacted=False,
        )
        store.upsert(upsert)

        query = MemoryQueryInput(
            field="user_feedback_history",
            query="feedback",
            k=5,
        )
        result = store.query(query)
        # The stored text should have email redacted
        all_text = str(result.items)
        assert "alice@example.com" not in all_text

    def test_no_redaction_when_pii_already_redacted(
        self,
        store: ChromaStore,
    ) -> None:
        """When pii_redacted=True, no double-redaction occurs."""
        upsert = MemoryUpsertInput(
            content_id="pii-002",
            field="draft_text",
            payload={"text": "Clean text with no PII."},
            pii_redacted=True,
        )
        store.upsert(upsert)
        query = MemoryQueryInput(field="draft_text", query="clean", k=5)
        result = store.query(query)
        assert len(result.items) >= 1


# ===========================================================================
# Schema Versioning
# ===========================================================================


class TestSchemaVersioning:
    """Schema versioning with openxagent_v{N} collection names."""

    def test_get_version_returns_current(self, store: ChromaStore) -> None:
        """get_version() returns the current schema version."""
        version = store.get_version()
        assert version == CURRENT_SCHEMA_VERSION

    def test_collection_name_format(self, store: ChromaStore) -> None:
        """Collection name follows openxagent_v{N} pattern."""
        # Trigger collection creation
        store.upsert(
            MemoryUpsertInput(
                content_id="ver-001",
                field="draft_text",
                payload={"text": "test"},
                pii_redacted=True,
            )
        )
        # The internal collection should follow the naming convention
        name = store._get_collection_name(
            CURRENT_SCHEMA_VERSION,
            "draft_text",
        )
        assert name.startswith(COLLECTION_PREFIX)
        assert f"_v{CURRENT_SCHEMA_VERSION}_" in name


# ===========================================================================
# Collection Migration
# ===========================================================================


class TestCollectionMigration:
    """Collection migration renames old -> new."""

    def test_migrate_creates_new_version(self, store: ChromaStore) -> None:
        """migrate(old, new) creates new collection and copies data."""
        # Insert data at version 1
        store.upsert(
            MemoryUpsertInput(
                content_id="mig-001",
                field="draft_text",
                payload={"text": "Migration test document."},
                pii_redacted=True,
            )
        )

        # Migrate from version 1 to version 2
        store.migrate(old_version=1, new_version=2)

        # After migration, get_version should reflect new version
        version = store.get_version()
        assert version == 2

    def test_migrate_preserves_data(self, store: ChromaStore) -> None:
        """Data survives migration without loss."""
        store.upsert(
            MemoryUpsertInput(
                content_id="mig-002",
                field="draft_text",
                payload={"text": "Important data to preserve."},
                pii_redacted=True,
            )
        )
        store.migrate(old_version=1, new_version=2)

        # Query the migrated collection
        result = store.query(
            MemoryQueryInput(
                field="draft_text",
                query="important data",
                k=5,
            )
        )
        assert len(result.items) >= 1


# ===========================================================================
# Graceful Degradation
# ===========================================================================


class TestGracefulDegradation:
    """Graceful degradation when Chroma is unavailable."""

    def test_chroma_unavailable_returns_empty(
        self,
        embedding_fn: Any,
    ) -> None:
        """When Chroma client raises, query returns empty MemoryQueryOutput."""
        store = ChromaStore(embedding_fn=embedding_fn)
        # Replace client with a mock at the external boundary
        mock_client = MagicMock()
        mock_client.get_or_create_collection.side_effect = Exception(
            "Chroma down",
        )
        store._client = mock_client
        result = store.query(
            MemoryQueryInput(
                field="draft_text",
                query="test",
                k=5,
            ),
        )
        assert isinstance(result, MemoryQueryOutput)
        assert result.items == []
        assert result.distances == []

    def test_chroma_unavailable_upsert_does_not_raise(
        self,
        embedding_fn: Any,
    ) -> None:
        """When Chroma client raises on upsert, it logs but does not crash."""
        store = ChromaStore(embedding_fn=embedding_fn)
        # Replace client with a mock at the external boundary
        mock_client = MagicMock()
        mock_client.get_or_create_collection.side_effect = Exception(
            "Chroma down",
        )
        store._client = mock_client
        upsert = MemoryUpsertInput(
            content_id="deg-001",
            field="draft_text",
            payload={"text": "Should not crash."},
            pii_redacted=True,
        )
        # Should not raise — graceful degradation.
        # Verify store version is unchanged (no partial state mutation).
        version_before = store.get_version()
        store.upsert(upsert)
        assert store.get_version() == version_before


class TestEmptyCollectionQuery:
    """Querying an empty collection returns empty results."""

    def test_query_empty_collection(
        self,
        embedding_fn: Any,
    ) -> None:
        """Querying a field with no documents returns empty output."""
        fresh_store = ChromaStore(embedding_fn=embedding_fn)
        # Use a field that no other test has populated
        result = fresh_store.query(
            MemoryQueryInput(
                field="visual_references",
                query="anything",
                k=5,
            ),
        )
        assert isinstance(result, MemoryQueryOutput)
        assert result.items == []
        assert result.distances == []

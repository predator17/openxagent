"""pred17ator.memory — Chroma-backed vector store, chunking, retention.

Re-exports the public API from sub-modules per Doc #6 §5.

References:
    - PRD §Memory Layer
    - HLD §8 (Shared Memory Layer)
    - ADR-0003 (Chroma as MVP)
"""

from pred17ator.memory.chroma_store import (
    COLLECTION_PREFIX,
    CURRENT_SCHEMA_VERSION,
    EMBEDDING_DIMENSION,
    ChromaStore,
    MemoryStore,
    default_embedding_fn,
)
from pred17ator.memory.chunking import (
    DEFAULT_CHUNK_OVERLAP,
    DEFAULT_CHUNK_SIZE,
    chunk_text,
)
from pred17ator.memory.retention import (
    DEFAULT_RETENTION_DAYS,
    PROTECTED_FIELDS,
    archive_expired_documents,
    should_archive,
)

__all__ = [
    "COLLECTION_PREFIX",
    "CURRENT_SCHEMA_VERSION",
    "DEFAULT_CHUNK_OVERLAP",
    "DEFAULT_CHUNK_SIZE",
    "DEFAULT_RETENTION_DAYS",
    "EMBEDDING_DIMENSION",
    "PROTECTED_FIELDS",
    "ChromaStore",
    "MemoryStore",
    "archive_expired_documents",
    "chunk_text",
    "default_embedding_fn",
    "should_archive",
]

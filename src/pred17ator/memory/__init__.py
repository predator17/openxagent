"""pred17ator.memory — Chroma-backed vector store, chunking, retention.

Re-exports the public API from sub-modules per Doc #6 §5.

References:
    - PRD §Memory Layer
    - HLD §8 (Shared Memory Layer)
    - ADR-0003 (Chroma as MVP)
"""

from pred17ator.memory.backup import (
    create_snapshot,
    export_json,
    restore_snapshot,
)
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
from pred17ator.memory.pii import (
    TOKEN_ADDR,
    TOKEN_API_KEY,
    TOKEN_CC,
    TOKEN_DOB,
    TOKEN_EMAIL,
    TOKEN_ID,
    TOKEN_IP,
    TOKEN_NAME,
    TOKEN_PHONE,
    AuditEntry,
    AuditLog,
    LLMModerationPass,
    MemoryPIIRedactor,
    NERPass,
    RedactionPass,
    RedactionResult,
    RegexPass,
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
    "TOKEN_ADDR",
    "TOKEN_API_KEY",
    "TOKEN_CC",
    "TOKEN_DOB",
    "TOKEN_EMAIL",
    "TOKEN_ID",
    "TOKEN_IP",
    "TOKEN_NAME",
    "TOKEN_PHONE",
    "AuditEntry",
    "AuditLog",
    "ChromaStore",
    "LLMModerationPass",
    "MemoryPIIRedactor",
    "MemoryStore",
    "NERPass",
    "RedactionPass",
    "RedactionResult",
    "RegexPass",
    "archive_expired_documents",
    "chunk_text",
    "create_snapshot",
    "default_embedding_fn",
    "export_json",
    "restore_snapshot",
    "should_archive",
]

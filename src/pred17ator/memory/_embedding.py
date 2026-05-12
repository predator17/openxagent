"""Embedding constants and default embedding function for ChromaStore.

Extracted from ``chroma_store.py`` to keep file sizes under the
300-line Doc #6 limit.

References:
    - PRD §Memory Layer
    - HLD §8 (Shared Memory Layer)
    - ADR-0003 (Chroma as MVP)
"""

from __future__ import annotations

# ---------------------------------------------------------------------------
# Constants — PRD §Memory Layer, HLD §8.1
# ---------------------------------------------------------------------------

COLLECTION_PREFIX: str = "pred17ator"
"""Prefix for Chroma collection names (ADR-0003)."""

CURRENT_SCHEMA_VERSION: int = 1
"""Current schema version for versioned collection names."""

EMBEDDING_DIMENSION: int = 384
"""Embedding dimension for all-MiniLM-L6-v2 (PRD §Memory Layer)."""

METADATA_VERSION_KEY: str = "schema_version"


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
    from sentence_transformers import SentenceTransformer  # noqa: PLC0415

    model = SentenceTransformer("all-MiniLM-L6-v2")
    return model.encode(texts).tolist()  # type: ignore[no-any-return]

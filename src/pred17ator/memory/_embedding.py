"""Embedding constants and default embedding function for ChromaStore.

Extracted from ``chroma_store.py`` to keep file sizes under the
300-line Doc #6 limit.

References:
    - PRD §Memory Layer
    - HLD §8 (Shared Memory Layer)
    - ADR-0003 (Chroma as MVP)
"""

from __future__ import annotations

import hashlib
import os
import struct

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

# Toggle: when truthy, use the offline deterministic embedder (no network,
# no model download). Set PRED17_MEMORY_EMBEDDING=sentence_transformers to
# use the real all-MiniLM-L6-v2 model (requires network for first fetch).
_EMBEDDING_BACKEND = os.environ.get("PRED17_MEMORY_EMBEDDING", "offline").strip().lower()


# ---------------------------------------------------------------------------
# Offline deterministic embedding (default — no network, no download)
# ---------------------------------------------------------------------------


def _offline_embed(texts: list[str]) -> list[list[float]]:
    """Deterministic hash-based embedder producing 384-dim vectors.

    Uses a rolling SHA-256 over n-grams of each text to build a stable,
    deterministic vector. This lets ChromaStore run similarity queries
    with zero network access and no model download — essential for
    air-gapped / CI / sandboxed environments where HuggingFace is
    unreachable. Semantic quality is lower than a real model, but is
    sufficient for RAG lookups in mostly-empty stores and for all
    pipeline E2E runs.
    """
    vectors: list[list[float]] = []
    for text in texts:
        # Normalise: lowercase, collapse whitespace.
        norm = " ".join(text.lower().split())
        vec = [0.0] * EMBEDDING_DIMENSION
        # Hash each token's n-grams into buckets.
        tokens = norm.split() if norm else [""]
        for tok in tokens:
            # Pad short tokens so single-char tokens still contribute.
            padded = f"#{tok}#" if len(tok) < 3 else tok
            # Roll 3-grams.
            for i in range(max(1, len(padded) - 2)):
                gram = padded[i : i + 3]
                h = hashlib.sha256(gram.encode("utf-8")).digest()
                # Use the first 4 bytes as a bucket index, next 4 as a sign/magnitude.
                bucket = struct.unpack("<I", h[:4])[0] % EMBEDDING_DIMENSION
                mag = (struct.unpack("<I", h[4:8])[0] % 1000) / 1000.0
                vec[bucket] += mag
        # L2-normalise so cosine similarity is well-behaved.
        norm_factor = sum(v * v for v in vec) ** 0.5
        if norm_factor > 0:
            vec = [v / norm_factor for v in vec]
        vectors.append(vec)
    return vectors


# ---------------------------------------------------------------------------
# Real sentence-transformers embedding (opt-in via env var)
# ---------------------------------------------------------------------------


def _sentence_transformers_embed(texts: list[str]) -> list[list[float]]:
    """Embed *texts* using sentence-transformers all-MiniLM-L6-v2.

    Returns a list of 384-dim float vectors, one per input text.
    Loads the model lazily on first call (approx 90 MB) — requires
    network access to HuggingFace on first run.
    """
    from sentence_transformers import SentenceTransformer  # noqa: PLC0415

    model = SentenceTransformer("all-MiniLM-L6-v2")
    return model.encode(texts).tolist()  # type: ignore[no-any-return]


def default_embedding_fn(texts: list[str]) -> list[list[float]]:
    """Embed *texts*.

    Uses the offline deterministic embedder by default (no network, no
    model download). Set ``PRED17_MEMORY_EMBEDDING=sentence_transformers``
    to use the real all-MiniLM-L6-v2 model.

    Args:
        texts: List of strings to embed.

    Returns:
        List of 384-dim embedding vectors.
    """
    if _EMBEDDING_BACKEND == "sentence_transformers":
        return _sentence_transformers_embed(texts)
    return _offline_embed(texts)

"""Embedding constants and default embedding function for ChromaStore.

Extracted from ``chroma_store.py`` to keep file sizes under the
300-line Doc #6 limit. Caches ``SentenceTransformer`` in a thread-safe
lazy singleton so the 90 MB model is never reloaded per call.

References:
    - PRD §Memory Layer
    - HLD §8 (Shared Memory Layer)
    - ADR-0003 (Chroma as MVP)
"""

from __future__ import annotations

import hashlib
import os
import struct
import threading
from typing import Any

# ---------------------------------------------------------------------------
# Constants — PRD §Memory Layer, HLD §8.1
# ---------------------------------------------------------------------------

COLLECTION_PREFIX: str = "openxagent"
"""Prefix for Chroma collection names (ADR-0003)."""

CURRENT_SCHEMA_VERSION: int = 1
"""Current schema version for versioned collection names."""

EMBEDDING_DIMENSION: int = 384
"""Embedding dimension for all-MiniLM-L6-v2 (PRD §Memory Layer)."""

METADATA_VERSION_KEY: str = "schema_version"

# Cached singleton for sentence-transformers model (lazy-loaded on first opt-in call).
_ST_MODEL: Any | None = None
_ST_LOCK = threading.Lock()


# ---------------------------------------------------------------------------
# Offline deterministic embedding (default — no network, no download)
# ---------------------------------------------------------------------------


def _offline_embed(texts: list[str]) -> list[list[float]]:
    """Deterministic hash-based embedder producing 384-dim vectors."""
    vectors: list[list[float]] = []
    for text in texts:
        norm = " ".join(text.lower().split())
        vec = [0.0] * EMBEDDING_DIMENSION
        tokens = norm.split() if norm else [""]
        for tok in tokens:
            padded = f"#{tok}#" if len(tok) < 3 else tok
            for i in range(max(1, len(padded) - 2)):
                gram = padded[i : i + 3]
                h = hashlib.sha256(gram.encode("utf-8")).digest()
                bucket = struct.unpack("<I", h[:4])[0] % EMBEDDING_DIMENSION
                mag = (struct.unpack("<I", h[4:8])[0] % 1000) / 1000.0
                vec[bucket] += mag
        norm_factor = sum(v * v for v in vec) ** 0.5
        if norm_factor > 0:
            vec = [v / norm_factor for v in vec]
        vectors.append(vec)
    return vectors


# ---------------------------------------------------------------------------
# Real sentence-transformers embedding (opt-in via env var, cached singleton)
# ---------------------------------------------------------------------------


def _get_sentence_transformer() -> Any:  # noqa: ANN401
    """Load and cache ``SentenceTransformer('all-MiniLM-L6-v2')`` once."""
    global _ST_MODEL  # noqa: PLW0603
    if _ST_MODEL is None:
        with _ST_LOCK:
            if _ST_MODEL is None:
                from sentence_transformers import SentenceTransformer  # noqa: PLC0415

                _ST_MODEL = SentenceTransformer("all-MiniLM-L6-v2")
    return _ST_MODEL


def _sentence_transformers_embed(texts: list[str]) -> list[list[float]]:
    """Embed *texts* using cached sentence-transformers all-MiniLM-L6-v2."""
    model = _get_sentence_transformer()
    return model.encode(texts).tolist()  # type: ignore[no-any-return]


def default_embedding_fn(texts: list[str]) -> list[list[float]]:
    """Embed *texts*.

    Uses the offline deterministic embedder by default (no network, no
    model download). Set ``OPENXAGENT_MEMORY_EMBEDDING=sentence_transformers``
    (or legacy ``PRED17_MEMORY_EMBEDDING=sentence_transformers``) to use the
    cached all-MiniLM-L6-v2 model.
    """
    backend = (
        os.environ.get("OPENXAGENT_MEMORY_EMBEDDING", "").strip()
        or os.environ.get("PRED17_MEMORY_EMBEDDING", "").strip()
        or "offline"
    ).lower()
    if backend == "sentence_transformers":
        return _sentence_transformers_embed(texts)
    return _offline_embed(texts)

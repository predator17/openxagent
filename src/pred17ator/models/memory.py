"""Memory record contracts — ChromaRecord, CollectionVersion.

Internal models used by the memory store layer.  These sit between
the tool I/O models (``models/tools.py``) and the raw Chroma API.

References:
    - PRD §Memory Layer — Data Models & Schemas
    - HLD §8.2 (Vector-DB Schema)
    - Doc #7 §19.6 (Memory I/O contracts)
"""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal, TypedDict

from pydantic import Field

from pred17ator.models.base import ContentId, StrictModel

# ---------------------------------------------------------------------------
# Memory field names — must match Doc #7 §19.6 _MEMORY_FIELD_LITERAL
# ---------------------------------------------------------------------------

MEMORY_FIELDS: tuple[str, ...] = (
    "draft_text",
    "visual_references",
    "performance_metrics",
    "user_feedback_history",
    "style_keywords",
)
"""Allowed memory field names (Doc #7 §19.6)."""

# Fields with indefinite retention (Doc #4 §15.1, FR-11.3)
INDEFINITE_RETENTION_FIELDS: tuple[str, ...] = (
    "visual_references",
    "performance_metrics",
    "user_feedback_history",
    "style_keywords",
)

# Fields subject to 90-day archival (Doc #4 §15.1, FR-11.3)
ARCHIVABLE_FIELDS: tuple[str, ...] = ("draft_text",)


class ChromaRecord(StrictModel):
    """Internal Chroma document metadata model.

    Represents a single document stored in a Chroma collection,
    including its content, metadata, and tracking fields.

    References:
        - HLD §8.2 (Vector-DB Schema)
        - PRD §Memory Layer Schema
    """

    content_id: ContentId
    field: Literal[
        "draft_text",
        "visual_references",
        "performance_metrics",
        "user_feedback_history",
        "style_keywords",
    ]
    text: str = Field(min_length=1)
    metadata: dict[str, Any] = Field(default_factory=dict)
    created_at: datetime
    schema_version: int = Field(ge=1, default=1)


class _CollectionVersionMeta(TypedDict, total=False):
    """Metadata stored at the collection level for schema versioning."""

    schema_version: int
    created_at: str
    description: str


class CollectionVersion(TypedDict, total=False):
    """Versioned collection metadata for ``pred17ator_v{N}`` naming.

    Used to track schema versions across collections.  Stored as
    Chroma collection metadata.

    References:
        - HLD §8.1 (Schema migration: versioned collection names)
        - Doc #4 §15.1 (FR-11.4: automated migration on startup)
    """

    version: int
    collections: list[str]
    metadata: _CollectionVersionMeta

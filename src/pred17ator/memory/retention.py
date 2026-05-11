"""Memory retention policies — 90-day rolling window, archival.

Implements the retention policy for the memory layer per PRD §Memory
Layer: feedback and style references have indefinite retention; old
drafts are auto-archived after 90 days (configurable).

References:
    - PRD §Memory Layer (90-day configurable retention)
    - Doc #4 §15.1 (FR-11.3: TTL specification)
    - HLD §8.1 (retention spec)
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
import logging
from typing import Any

from pred17ator.models.memory import INDEFINITE_RETENTION_FIELDS

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Constants — PRD §Memory Layer, Doc #4 §15.1 (FR-11.3)
# ---------------------------------------------------------------------------

DEFAULT_RETENTION_DAYS: int = 90
"""Default retention period for draft_text in days (PRD §Memory Layer)."""

PROTECTED_FIELDS: frozenset[str] = frozenset(INDEFINITE_RETENTION_FIELDS)
"""Fields that are never archived regardless of age (Doc #4 §15.1)."""


def should_archive(
    field: str,
    created_at: datetime,
    *,
    retention_days: int = DEFAULT_RETENTION_DAYS,
) -> bool:
    """Determine whether a document should be archived based on age.

    Protected fields (``user_feedback_history``, ``style_keywords``,
    ``visual_references``, ``performance_metrics``) are never archived
    regardless of age (Doc #4 §15.1 FR-11.3: indefinite retention).

    Args:
        field: Memory field name (e.g. ``draft_text``).
        created_at: When the document was created.
        retention_days: Days before archival (default 90).

    Returns:
        ``True`` if the document should be archived, ``False`` otherwise.
    """
    if field in PROTECTED_FIELDS:
        return False

    now = datetime.now(UTC)
    if created_at.tzinfo is None:
        # Treat naive datetimes as UTC
        created_at = created_at.replace(tzinfo=UTC)

    age = now - created_at
    return age >= timedelta(days=retention_days)


def archive_expired_documents(
    documents: list[dict[str, Any]],
    *,
    retention_days: int = DEFAULT_RETENTION_DAYS,
) -> int:
    """Archive (remove) expired documents from the list in-place.

    Iterates over *documents*, removing those whose age exceeds the
    retention window and whose field is not protected.  The list is
    modified in-place.

    Args:
        documents: List of document dicts, each with ``field``,
            ``created_at``, and ``id`` keys.
        retention_days: Days before archival (default 90).

    Returns:
        Number of documents archived.
    """
    to_remove: list[int] = []

    for idx, doc in enumerate(documents):
        field = doc.get("field", "")
        created_at = doc.get("created_at")

        if created_at is None:
            continue

        if isinstance(created_at, str):
            created_at = datetime.fromisoformat(created_at)

        if should_archive(field, created_at, retention_days=retention_days):
            to_remove.append(idx)

    # Remove in reverse order to preserve indices
    for idx in reversed(to_remove):
        documents.pop(idx)

    archived_count = len(to_remove)
    if archived_count > 0:
        logger.info("Archived %d expired documents", archived_count)

    return archived_count

"""Unit tests for memory retention — 90-day rolling window archival.

Tests verify: 90-day archival policy; configurable retention window;
no deletion of feedback/style refs; idempotent archival.

References:
    - PRD §Memory Layer (90-day configurable retention)
    - Doc #4 §15.1 (FR-11.3: feedback & style indefinite, drafts 90 days)
    - HLD §8.1 (retention spec)
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

from openxagent.memory.retention import (
    DEFAULT_RETENTION_DAYS,
    PROTECTED_FIELDS,
    archive_expired_documents,
    should_archive,
)


class TestShouldArchive:
    """Determine whether a document should be archived based on age."""

    def test_old_draft_is_archivable(self) -> None:
        """A draft older than 90 days should be archivable."""
        old_date = datetime.now(UTC) - timedelta(days=91)
        assert should_archive("draft_text", old_date) is True

    def test_recent_draft_is_not_archivable(self) -> None:
        """A recent draft should not be archived."""
        recent_date = datetime.now(UTC) - timedelta(days=10)
        assert should_archive("draft_text", recent_date) is False

    def test_feedback_is_never_archivable(self) -> None:
        """user_feedback_history is never archived (indefinite retention)."""
        old_date = datetime.now(UTC) - timedelta(days=365)
        assert should_archive("user_feedback_history", old_date) is False

    def test_style_keywords_are_never_archivable(self) -> None:
        """style_keywords are never archived (indefinite retention)."""
        old_date = datetime.now(UTC) - timedelta(days=365)
        assert should_archive("style_keywords", old_date) is False

    def test_visual_references_are_never_archivable(self) -> None:
        """visual_references are never archived (indefinite retention)."""
        old_date = datetime.now(UTC) - timedelta(days=365)
        assert should_archive("visual_references", old_date) is False

    def test_performance_metrics_are_never_archivable(self) -> None:
        """performance_metrics are never archived (indefinite retention)."""
        old_date = datetime.now(UTC) - timedelta(days=365)
        assert should_archive("performance_metrics", old_date) is False


class TestProtectedFields:
    """Protected fields have indefinite retention."""

    def test_feedback_is_protected(self) -> None:
        assert "user_feedback_history" in PROTECTED_FIELDS

    def test_style_keywords_is_protected(self) -> None:
        assert "style_keywords" in PROTECTED_FIELDS

    def test_visual_references_is_protected(self) -> None:
        assert "visual_references" in PROTECTED_FIELDS

    def test_performance_metrics_is_protected(self) -> None:
        assert "performance_metrics" in PROTECTED_FIELDS


class TestDefaultRetentionDays:
    """DEFAULT_RETENTION_DAYS must be 90 per PRD."""

    def test_default_is_90(self) -> None:
        assert DEFAULT_RETENTION_DAYS == 90


class TestConfigurableRetention:
    """Retention window is configurable."""

    def test_custom_retention_days(self) -> None:
        """Custom retention_days overrides the default 90."""
        recent_date = datetime.now(UTC) - timedelta(days=30)
        # With 30-day retention, 30-day-old draft is at boundary
        assert (
            should_archive(
                "draft_text",
                recent_date,
                retention_days=30,
            )
            is True
        )

    def test_longer_retention_keeps_more(self) -> None:
        """A 180-day retention keeps drafts that 90-day would archive."""
        mid_date = datetime.now(UTC) - timedelta(days=100)
        assert should_archive("draft_text", mid_date, retention_days=90) is True
        assert should_archive("draft_text", mid_date, retention_days=180) is False


class TestArchiveExpiredDocuments:
    """archive_expired_documents performs batch archival."""

    def test_archive_expired_returns_count(self) -> None:
        """archive_expired_documents returns the count of archived docs."""
        documents: list[dict[str, Any]] = [
            {
                "id": "old-1",
                "field": "draft_text",
                "created_at": datetime.now(UTC) - timedelta(days=100),
                "text": "old draft",
            },
            {
                "id": "new-1",
                "field": "draft_text",
                "created_at": datetime.now(UTC) - timedelta(days=10),
                "text": "new draft",
            },
        ]
        archived_count = archive_expired_documents(documents)
        assert archived_count == 1

    def test_archive_expired_is_idempotent(self) -> None:
        """Running archival twice on same data returns 0 the second time."""
        documents: list[dict[str, Any]] = [
            {
                "id": "old-1",
                "field": "draft_text",
                "created_at": datetime.now(UTC) - timedelta(days=100),
                "text": "old draft",
            },
        ]
        archive_expired_documents(documents)
        # After first archival, old doc is removed from list
        second_count = archive_expired_documents(documents)
        assert second_count == 0

    def test_no_protected_fields_archived(self) -> None:
        """Protected fields are never archived regardless of age."""
        documents: list[dict[str, Any]] = [
            {
                "id": "old-fb",
                "field": "user_feedback_history",
                "created_at": datetime.now(UTC) - timedelta(days=365),
                "text": "old feedback",
            },
        ]
        archived_count = archive_expired_documents(documents)
        assert archived_count == 0

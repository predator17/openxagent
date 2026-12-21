"""Postgres checkpointer tests (TASK-044).

Covers ACs:
    - Factory selects backend by env
    - Sqlite fallback when Postgres not configured
    - Migration function exists (round-trip deferred to staging)

References:
    - ADR-0008
    - HLD §16
"""

from __future__ import annotations

import os
from typing import TYPE_CHECKING
from unittest.mock import patch

import pytest

from pred17ator.graph.postgres_checkpointer import (
    create_prod_checkpointer,
    migrate_sqlite_to_postgres,
)

if TYPE_CHECKING:
    from pathlib import Path


class TestCheckpointerFactory:
    """Env-driven factory selection."""

    def test_sqlite_fallback_by_default(self, tmp_path: Path) -> None:
        with patch.dict(
            os.environ,
            {
                "PRED17_CHECKPOINTER__BACKEND": "sqlite",
                "PRED17_CHECKPOINTER__SQLITE_PATH": str(tmp_path / "cp.db"),
            },
        ):
            saver = create_prod_checkpointer()
            assert saver is not None

    def test_postgres_raises_without_deps(self) -> None:
        """Postgres path raises ImportError when deps not installed."""
        with (
            patch.dict(
                os.environ,
                {
                    "PRED17_CHECKPOINTER__BACKEND": "postgres",
                    "PRED17_CHECKPOINTER__POSTGRES_DSN": "postgresql://test",
                },
            ),
            pytest.raises(ImportError, match="langgraph-checkpoint-postgres"),
        ):
            create_prod_checkpointer()

    def test_postgres_raises_without_dsn(self) -> None:
        with patch.dict(os.environ, {"PRED17_CHECKPOINTER__BACKEND": "postgres"}):
            with pytest.raises(ValueError, match="no DSN"):
                create_prod_checkpointer()


class TestMigration:
    """Migration function exists."""

    def test_migration_raises_not_implemented(self, tmp_path: Path) -> None:
        sqlite_path = str(tmp_path / "cp.db")
        # Audit F-63: the fake stub that returned 0 (success-shaped) is
        # replaced by a loud NotImplementedError until TASK-044b lands, so
        # a DR runbook cannot silently "migrate" nothing.
        with pytest.raises(NotImplementedError):
            migrate_sqlite_to_postgres(sqlite_path, "postgresql://test")

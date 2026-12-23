"""Durable SQLite campaign storage, startup recovery, per-campaign locking, and cleanup."""

from __future__ import annotations

import asyncio
from contextlib import suppress
from pathlib import Path
from typing import TYPE_CHECKING, cast

import aiosqlite
import structlog

from pred17ator.web.projections import _infer_last_completed_node
from pred17ator.web.schemas import RESUMABLE_STATUSES, CampaignDetail, utc_now_iso

if TYPE_CHECKING:
    from collections.abc import Awaitable, Iterable

logger = structlog.get_logger(__name__)

_INTERRUPTED_RESTART_MSG = "Interrupted by server restart — ready to resume from last checkpoint"
_CREATE_CAMPAIGNS_TABLE_SQL = """
CREATE TABLE IF NOT EXISTS campaigns (
    thread_id TEXT PRIMARY KEY,
    demand TEXT NOT NULL,
    mode TEXT NOT NULL DEFAULT 'thread',
    status TEXT NOT NULL DEFAULT 'running',
    active_node TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    payload_json TEXT NOT NULL
);
"""
_CHECKPOINT_DELETE_STATEMENTS: tuple[str, ...] = (
    "DELETE FROM checkpoints WHERE thread_id = ?",
    "DELETE FROM writes WHERE thread_id = ?",
    "DELETE FROM checkpoint_blobs WHERE thread_id = ?",
    "DELETE FROM checkpoint_writes WHERE thread_id = ?",
)


class CampaignStore:
    """Async SQLite repository, per-campaign mutation locks, and orphan cleanup."""

    def __init__(self, db_path: str) -> None:
        """Initialise store pointing at *db_path* (opened lazily on ``startup()``)."""
        self.db_path = db_path
        self._db: aiosqlite.Connection | None = None
        self._db_lock = asyncio.Lock()
        self._campaign_locks: dict[str, asyncio.Lock] = {}

    @property
    def db(self) -> aiosqlite.Connection | None:
        """Return the underlying ``aiosqlite.Connection`` if open."""
        return self._db

    def lock_for(self, thread_id: str) -> asyncio.Lock:
        """Return the per-campaign ``asyncio.Lock`` protecting mutations on *thread_id*."""
        return self._campaign_locks.setdefault(thread_id, asyncio.Lock())

    def drop_lock(self, thread_id: str) -> None:
        """Release the per-campaign lock entry when a campaign is deleted."""
        self._campaign_locks.pop(thread_id, None)

    @staticmethod
    def recover_campaign_row(
        payload_json: str,
        active_task_ids: set[str],
    ) -> tuple[CampaignDetail | None, bool]:
        """Deserialise and recover a persisted SQLite campaign row on startup."""
        try:
            detail = CampaignDetail.model_validate_json(payload_json)
        except Exception:
            logger.warning("corrupt_campaign_row_skipped")
            return None, False

        changed = False
        if detail.last_completed_node is None:
            inferred = _infer_last_completed_node(detail.pipeline_events)
            if inferred is not None:
                detail.last_completed_node = inferred
                changed = True

        if detail.status == "running" and detail.thread_id not in active_task_ids:
            if detail.interrupt is not None:
                detail.status = (
                    "awaiting_topic"
                    if detail.interrupt.kind == "topic_selection"
                    else "awaiting_review"
                )
            else:
                detail.status = "interrupted"
                detail.error = detail.error or _INTERRUPTED_RESTART_MSG
                detail.active_node = None
            changed = True

        detail.resumable = detail.status in RESUMABLE_STATUSES
        return detail, changed

    async def open_and_restore(self, active_task_ids: set[str]) -> dict[str, CampaignDetail]:
        """Open SQLite storage, run schema DDL, and recover persisted campaigns."""
        async with self._db_lock:
            if self.db_path != ":memory:":
                Path(self.db_path).parent.mkdir(parents=True, exist_ok=True)
            self._db = await aiosqlite.connect(self.db_path)
            if self.db_path != ":memory:":
                await self._db.execute("PRAGMA journal_mode=WAL;")
            await self._db.execute("PRAGMA busy_timeout=5000;")
            await self._db.execute(_CREATE_CAMPAIGNS_TABLE_SQL)
            await self._db.commit()

            async with self._db.execute(
                "SELECT payload_json FROM campaigns ORDER BY created_at DESC"
            ) as cursor:
                rows = await cursor.fetchall()

            restored: dict[str, CampaignDetail] = {}
            dirty_rows: list[CampaignDetail] = []
            for (payload_json,) in rows:
                detail, changed = self.recover_campaign_row(payload_json, active_task_ids)
                if detail is None:
                    continue
                restored[detail.thread_id] = detail
                if changed:
                    dirty_rows.append(detail)

            for detail in dirty_rows:
                detail.updated_at = utc_now_iso()
                await self._db.execute(
                    """
                    UPDATE campaigns
                    SET status = ?, active_node = ?, updated_at = ?, payload_json = ?
                    WHERE thread_id = ?
                    """,
                    (
                        detail.status,
                        detail.active_node,
                        detail.updated_at,
                        detail.model_dump_json(),
                        detail.thread_id,
                    ),
                )
            if dirty_rows:
                await self._db.commit()
            return restored

    async def persist(self, campaign: CampaignDetail) -> None:
        """Persist the latest campaign snapshot atomically into SQLite."""
        campaign.resumable = campaign.status in RESUMABLE_STATUSES
        campaign.updated_at = utc_now_iso()
        payload = campaign.model_dump_json()
        async with self._db_lock:
            if self._db is None:
                return
            await self._db.execute(
                """
                INSERT INTO campaigns (
                    thread_id, demand, mode, status, active_node,
                    created_at, updated_at, payload_json
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(thread_id) DO UPDATE SET
                    demand=excluded.demand,
                    mode=excluded.mode,
                    status=excluded.status,
                    active_node=excluded.active_node,
                    updated_at=excluded.updated_at,
                    payload_json=excluded.payload_json
                """,
                (
                    campaign.thread_id,
                    campaign.demand,
                    campaign.mode,
                    campaign.status,
                    campaign.active_node,
                    campaign.created_at,
                    campaign.updated_at,
                    payload,
                ),
            )
            await self._db.commit()

    async def delete_row(self, thread_id: str) -> None:
        """Delete the SQLite campaign row for *thread_id*."""
        async with self._db_lock:
            if self._db is None:
                return
            await self._db.execute(
                "DELETE FROM campaigns WHERE thread_id = ?",
                (thread_id,),
            )
            await self._db.commit()

    async def close(self) -> None:
        """Close the SQLite connection and clear lock references."""
        async with self._db_lock:
            if self._db is not None:
                await self._db.close()
                self._db = None
        self._campaign_locks.clear()

    @staticmethod
    def cleanup_campaign_media(
        campaign: CampaignDetail,
        remaining_campaigns: Iterable[CampaignDetail],
        drafts_dir: Path,
    ) -> int:
        """Delete orphaned ``drafts/`` media files owned exclusively by *campaign*."""
        if not campaign.media:
            return 0
        referenced: set[tuple[str, str]] = set()
        for other in remaining_campaigns:
            for asset in other.media:
                subdir = "videos" if asset.kind == "video" else "images"
                referenced.add((subdir, Path(asset.filename).name))

        removed = 0
        for asset in campaign.media:
            subdir = "videos" if asset.kind == "video" else "images"
            fname = Path(asset.filename).name
            if not fname or fname != asset.filename or (subdir, fname) in referenced:
                continue
            allowed_root = (drafts_dir / subdir).resolve()
            candidate = (allowed_root / fname).resolve()
            if not candidate.is_relative_to(allowed_root) or candidate == allowed_root:
                continue
            with suppress(OSError):
                if candidate.is_file():
                    candidate.unlink()
                    removed += 1
        return removed

    @staticmethod
    async def cleanup_checkpoints(
        checkpoints_db_path: str,
        checkpointer: object | None,
        thread_id: str,
    ) -> None:
        """Delete LangGraph checkpoint rows for *thread_id* from SQLite."""
        adelete = getattr(checkpointer, "adelete_thread", None)
        if callable(adelete):
            try:
                await cast("Awaitable[object]", adelete(thread_id))
            except Exception:
                logger.debug("checkpointer_adelete_thread_fallback", thread_id=thread_id)
            else:
                return

        # Fall back to direct SQLite DELETE on the checkpointer connection or DB file.
        conn = getattr(checkpointer, "conn", None)
        if conn is not None and hasattr(conn, "execute"):
            for stmt in _CHECKPOINT_DELETE_STATEMENTS:
                with suppress(Exception):
                    await conn.execute(stmt, (thread_id,))
            with suppress(Exception):
                await conn.commit()
            return

        if checkpoints_db_path == ":memory:":
            return
        db_file = Path(checkpoints_db_path)
        if not await asyncio.to_thread(db_file.is_file):
            return
        with suppress(Exception):
            async with aiosqlite.connect(str(db_file)) as cp_conn:
                await cp_conn.execute("PRAGMA busy_timeout=5000;")
                for stmt in _CHECKPOINT_DELETE_STATEMENTS:
                    with suppress(Exception):
                        await cp_conn.execute(stmt, (thread_id,))
                await cp_conn.commit()

"""Cost tracker and iron-clad campaign + global budget enforcement.

Provides ``CampaignBudget`` as an immutable Pydantic snapshot of per-thread
spend, and ``CostTracker`` as a thread-safe, SQLite-backed accumulator that
enforces BOTH per-thread and global USD caps (default ``$5.00``).

Design decisions:
    - ``CampaignBudget`` is a frozen ``StrictModel`` used as a read-only
      snapshot. ``CostTracker`` maintains internal mutable accumulators
      protected by a ``threading.Lock``.
    - When ``db_path`` is provided, every recorded call is durably persisted
      to SQLite (WAL mode) so the global ``$5.00`` cap survives process
      restarts and is respected across threads/processes.
    - Negative, NaN, or infinite costs are rejected loudly (``ValueError``).
    - ``check_budget(thread_id, estimated_usd=0.0)`` enforces pre-flight
      blocking BEFORE any paid LLM/image/video request leaves the process.
    - Warning fires at most once per campaign (``warning_fired`` flag).
    - Float comparisons use ``_COST_TOLERANCE = 1e-6`` matching
      ``CostBreakdown._COST_TOLERANCE`` in ``models.base``.

References:
    - PRD NFRs (hard budget cap, 80% warning)
    - HLD §14 (Observability)
    - ADR-0012
    - AT-101..AT-103
"""

from __future__ import annotations

from contextlib import closing
from dataclasses import dataclass, field
from datetime import UTC, datetime
import math
import os
from pathlib import Path
import sqlite3
import threading
from typing import TYPE_CHECKING, Any

from pydantic import Field
import structlog

from openxagent.models.base import StrictModel
from openxagent.models.errors import BudgetExceededError, ErrorEnvelope
from openxagent.observability.langfuse_exporter import validate_cost_tags

if TYPE_CHECKING:
    from openxagent.config.models import CostConfig

logger = structlog.get_logger(__name__)

_COST_TOLERANCE = 1e-6
DEFAULT_CAP_USD = 5.0
DEFAULT_WARN_PCT = 0.80

_CREATE_TABLE_SQL = """
CREATE TABLE IF NOT EXISTS cost_calls (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    created_at TEXT NOT NULL,
    thread_id TEXT NOT NULL,
    agent TEXT NOT NULL,
    model TEXT NOT NULL DEFAULT '',
    modality TEXT NOT NULL DEFAULT 'text',
    cost_usd REAL NOT NULL,
    prompt_tokens INTEGER NOT NULL DEFAULT 0,
    completion_tokens INTEGER NOT NULL DEFAULT 0,
    latency_ms INTEGER NOT NULL DEFAULT 0,
    status TEXT NOT NULL DEFAULT 'ok'
)
"""

_CREATE_INDEX_SQL = """
CREATE INDEX IF NOT EXISTS idx_cost_calls_thread_id
ON cost_calls (thread_id)
"""

_CREATE_SETTINGS_TABLE_SQL = """
CREATE TABLE IF NOT EXISTS budget_settings (
    key TEXT PRIMARY KEY,
    value REAL NOT NULL,
    updated_at TEXT NOT NULL
)
"""

_GLOBAL_CAP_SETTING_KEY = "global_cap_usd"
_THREAD_CAP_PREFIX = "thread_cap:"


def _parse_env_float(*names: str) -> float | None:
    """Parse a positive float from the first set environment variable in *names*."""
    for name in names:
        raw = os.environ.get(name)  # noqa: TID251
        if raw is None or not raw.strip():
            continue
        val = float(raw)
        if not math.isfinite(val) or val <= 0.0:
            msg = f"Environment variable {name} must be a finite positive float, got {raw!r}"
            raise ValueError(msg)
        return val
    return None


# ---------------------------------------------------------------------------
# CampaignBudget — immutable Pydantic snapshot
# ---------------------------------------------------------------------------


class CampaignBudget(StrictModel):
    """Immutable snapshot of campaign cost state for a single thread.

    Used as a read-only export from ``CostTracker``. All mutations
    happen inside ``CostTracker``'s internal ``_MutableBudget``.

    Attributes:
        thread_id: LangGraph thread identifier.
        cap_usd: Hard budget ceiling for this campaign thread.
        warn_pct: Warning threshold fraction (e.g. 0.80 for 80%).
        total_usd: Cumulative spend across all agents in this thread.
        agent_costs: Per-agent cost breakdown.
        call_count: Total number of recorded LLM/media/tool calls.
        warning_fired: Whether the warning threshold has been crossed.
    """

    thread_id: str
    cap_usd: float = Field(ge=0.0)
    warn_pct: float = Field(ge=0.0, le=1.0)
    total_usd: float = Field(ge=0.0, default=0.0)
    agent_costs: dict[str, float] = Field(default_factory=dict)
    call_count: int = Field(ge=0, default=0)
    warning_fired: bool = False


# ---------------------------------------------------------------------------
# _MutableBudget — internal mutable accumulator
# ---------------------------------------------------------------------------


@dataclass
class _MutableBudget:
    """Mutable accumulator for a single campaign thread."""

    cap_usd: float
    warn_pct: float = DEFAULT_WARN_PCT
    total_usd: float = 0.0
    agent_costs: dict[str, float] = field(default_factory=dict)
    by_modality: dict[str, float] = field(default_factory=dict)
    by_model: dict[str, float] = field(default_factory=dict)
    call_count: int = 0
    warning_fired: bool = False

    def to_snapshot(self, thread_id: str) -> CampaignBudget:
        """Convert to an immutable CampaignBudget snapshot."""
        return CampaignBudget(
            thread_id=thread_id,
            cap_usd=self.cap_usd,
            warn_pct=self.warn_pct,
            total_usd=self.total_usd,
            agent_costs=dict(self.agent_costs),
            call_count=self.call_count,
            warning_fired=self.warning_fired,
        )


# ---------------------------------------------------------------------------
# CostTracker — thread-safe, SQLite-backed accumulator with global cap
# ---------------------------------------------------------------------------


class CostTracker:
    """Per-thread and global cost accumulator with hard cap enforcement.

    Thread-safe via ``threading.Lock``. When ``db_path`` is supplied, all
    recorded calls are persisted in SQLite so the cumulative global budget
    cap (default ``$5.00``) is enforced across restarts and threads.

    Args:
        config: Optional ``CostConfig`` providing ``per_run_cap_usd`` and
            ``warn_pct``. When ``None``, defaults to ``OPENXAGENT_COST_CAP_USD``
            (fallback ``PRED17_COST_CAP_USD``) or ``$5.00`` and ``0.80``.
        db_path: Optional SQLite path for durable cross-restart ledger.
        global_cap_usd: Explicit global ceiling across all threads. When
            ``None``, resolves ``OPENXAGENT_GLOBAL_COST_CAP_USD`` (fallback
            ``PRED17_GLOBAL_COST_CAP_USD``) -> (``OPENXAGENT_COST_CAP_USD`` or
            ``5.0`` when persisted or config is ``None``; otherwise
            ``config.per_run_cap_usd``).
    """

    def __init__(
        self,
        config: CostConfig | None = None,
        *,
        db_path: Path | str | None = None,
        global_cap_usd: float | None = None,
    ) -> None:
        """Initialise CostTracker with optional config and SQLite ledger."""
        self._lock = threading.Lock()
        self._config = config
        self._db_path: Path | None = Path(db_path) if db_path is not None else None

        env_cap = _parse_env_float("OPENXAGENT_COST_CAP_USD", "PRED17_COST_CAP_USD")
        env_global_cap = _parse_env_float(
            "OPENXAGENT_GLOBAL_COST_CAP_USD",
            "PRED17_GLOBAL_COST_CAP_USD",
        )

        if config is not None:
            self._per_run_cap_usd = float(config.per_run_cap_usd)
            self._warn_pct = float(config.warn_pct)
        else:
            self._per_run_cap_usd = env_cap if env_cap is not None else DEFAULT_CAP_USD
            self._warn_pct = DEFAULT_WARN_PCT

        if global_cap_usd is not None:
            if not math.isfinite(global_cap_usd) or global_cap_usd <= 0.0:
                msg = f"global_cap_usd must be finite and positive, got {global_cap_usd!r}"
                raise ValueError(msg)
            self._global_cap_usd = float(global_cap_usd)
        elif env_global_cap is not None:
            self._global_cap_usd = env_global_cap
        elif self._db_path is not None or config is None:
            # Never allow a stale per-run COST_CAP_USD (e.g. 20.0 in .env)
            # to silently raise the iron-clad $5.00 global budget ceiling.
            # Lowering via OPENXAGENT_COST_CAP_USD (e.g. 2.0) is honored; raising
            # requires explicit OPENXAGENT_GLOBAL_COST_CAP_USD or global_cap_usd=.
            self._global_cap_usd = (
                min(env_cap, DEFAULT_CAP_USD) if env_cap is not None else DEFAULT_CAP_USD
            )
        else:
            self._global_cap_usd = self._per_run_cap_usd

        self._campaigns: dict[str, _MutableBudget] = {}
        self._thread_caps: dict[str, float] = {}
        self._global_total_usd: float = 0.0
        self._global_by_modality: dict[str, float] = {}
        self._global_by_model: dict[str, float] = {}
        self._calls: list[dict[str, Any]] = []
        self._next_mem_id: int = 1

        if self._db_path is not None:
            self._init_db()
            self._load_settings_from_db(explicit_global_cap=global_cap_usd is not None)
            self._load_from_db()

    # -- SQLite helpers ------------------------------------------------------

    def _connect(self) -> sqlite3.Connection:
        """Open a SQLite connection configured with WAL and busy timeout."""
        if self._db_path is None:
            msg = "SQLite connection requested without db_path"
            raise RuntimeError(msg)
        self._db_path.parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(self._db_path, timeout=5.0)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("PRAGMA busy_timeout=5000")
        return conn

    def _init_db(self) -> None:
        """Ensure the ``cost_calls`` and ``budget_settings`` tables and indexes exist."""
        with closing(self._connect()) as conn, conn:
            conn.execute(_CREATE_TABLE_SQL)
            conn.execute(_CREATE_INDEX_SQL)
            conn.execute(_CREATE_SETTINGS_TABLE_SQL)

    def _load_settings_from_db(self, *, explicit_global_cap: bool) -> None:
        """Hydrate persisted global and per-thread budget caps from SQLite."""
        with closing(self._connect()) as conn:
            rows = conn.execute("SELECT key, value FROM budget_settings").fetchall()

        for row in rows:
            key = str(row["key"])
            val = float(row["value"])
            if not math.isfinite(val) or val <= 0.0:
                continue
            if key == _GLOBAL_CAP_SETTING_KEY:
                if explicit_global_cap:
                    self._global_cap_usd = max(self._global_cap_usd, val)
                else:
                    self._global_cap_usd = val
            elif key.startswith(_THREAD_CAP_PREFIX):
                tid = key.removeprefix(_THREAD_CAP_PREFIX)
                if tid:
                    self._thread_caps[tid] = val

    def _persist_setting(self, key: str, value: float) -> None:
        """Persist a budget setting key/value pair into SQLite when configured."""
        if self._db_path is None:
            return
        now_iso = datetime.now(UTC).isoformat()
        with closing(self._connect()) as conn, conn:
            conn.execute(
                "INSERT INTO budget_settings (key, value, updated_at) "
                "VALUES (?, ?, ?) "
                "ON CONFLICT(key) DO UPDATE SET "
                "value = excluded.value, updated_at = excluded.updated_at",
                (key, float(value), now_iso),
            )

    def _db_get_setting(self, key: str) -> float | None:
        """Fetch a persisted positive float setting from SQLite, if present."""
        if self._db_path is None:
            return None
        with closing(self._connect()) as conn:
            row = conn.execute(
                "SELECT value FROM budget_settings WHERE key = ?",
                (key,),
            ).fetchone()
        if row is None:
            return None
        val = float(row[0])
        return val if math.isfinite(val) and val > 0.0 else None

    def _load_from_db(self) -> None:
        """Hydrate per-thread and global accumulators from SQLite."""
        with closing(self._connect()) as conn:
            rows = conn.execute(
                "SELECT id, created_at, thread_id, agent, model, modality, "
                "cost_usd, prompt_tokens, completion_tokens, latency_ms, status "
                "FROM cost_calls ORDER BY id ASC"
            ).fetchall()

        for row in rows:
            thread_id = str(row["thread_id"])
            agent = str(row["agent"])
            model = str(row["model"])
            modality = str(row["modality"])
            cost_usd = float(row["cost_usd"])
            budget = self._get_or_create_unlocked(thread_id)
            budget.total_usd += cost_usd
            budget.agent_costs[agent] = budget.agent_costs.get(agent, 0.0) + cost_usd
            budget.by_modality[modality] = budget.by_modality.get(modality, 0.0) + cost_usd
            if model:
                budget.by_model[model] = budget.by_model.get(model, 0.0) + cost_usd
            budget.call_count += 1
            if budget.total_usd >= budget.cap_usd * budget.warn_pct - _COST_TOLERANCE:
                budget.warning_fired = True

            self._global_total_usd += cost_usd
            self._global_by_modality[modality] = (
                self._global_by_modality.get(modality, 0.0) + cost_usd
            )
            if model:
                self._global_by_model[model] = self._global_by_model.get(model, 0.0) + cost_usd

    def _db_global_total(self) -> float:
        """Query authoritative cumulative global spend directly from SQLite."""
        with closing(self._connect()) as conn:
            row = conn.execute("SELECT COALESCE(SUM(cost_usd), 0.0) FROM cost_calls").fetchone()
        return float(row[0]) if row is not None else 0.0

    def _db_thread_total(self, thread_id: str) -> float:
        """Query authoritative cumulative thread spend directly from SQLite."""
        with closing(self._connect()) as conn:
            row = conn.execute(
                "SELECT COALESCE(SUM(cost_usd), 0.0) FROM cost_calls WHERE thread_id = ?",
                (thread_id,),
            ).fetchone()
        return float(row[0]) if row is not None else 0.0

    # -- Internal state helpers (caller holds self._lock) --------------------

    def _get_thread_cap_unlocked(self, thread_id: str) -> float:
        """Return the effective per-thread cap for *thread_id* (lock held)."""
        budget = self._campaigns.get(thread_id)
        if budget is not None:
            return budget.cap_usd
        cached = self._thread_caps.get(thread_id)
        if cached is not None:
            return cached
        persisted = self._db_get_setting(f"{_THREAD_CAP_PREFIX}{thread_id}")
        if persisted is not None:
            self._thread_caps[thread_id] = persisted
            return persisted
        return self._per_run_cap_usd

    def _get_or_create_unlocked(self, thread_id: str) -> _MutableBudget:
        """Get or create a mutable budget for *thread_id* (lock held)."""
        if thread_id not in self._campaigns:
            self._campaigns[thread_id] = _MutableBudget(
                cap_usd=self._get_thread_cap_unlocked(thread_id),
                warn_pct=self._warn_pct,
            )
        return self._campaigns[thread_id]

    def _maybe_warn_unlocked(self, thread_id: str, budget: _MutableBudget) -> None:
        """Emit a one-time warning when spending crosses the threshold."""
        if budget.warning_fired:
            return
        threshold = budget.cap_usd * budget.warn_pct
        if budget.total_usd >= threshold - _COST_TOLERANCE:
            budget.warning_fired = True
            logger.warning(
                "budget_warning",
                thread_id=thread_id,
                total_usd=budget.total_usd,
                threshold_usd=threshold,
                cap_usd=budget.cap_usd,
                pct=budget.warn_pct,
            )

    def _check_budget_unlocked(self, thread_id: str, estimated_usd: float = 0.0) -> None:
        """Raise ``BudgetExceededError`` if thread or global cap is breached."""
        if not math.isfinite(estimated_usd) or estimated_usd < 0.0:
            msg = f"estimated_usd must be finite and non-negative, got {estimated_usd!r}"
            raise ValueError(msg)

        budget = self._campaigns.get(thread_id)
        if self._db_path is not None:
            global_total = max(self._global_total_usd, self._db_global_total())
            thread_total = max(
                budget.total_usd if budget is not None else 0.0,
                self._db_thread_total(thread_id),
            )
        else:
            global_total = self._global_total_usd
            thread_total = budget.total_usd if budget is not None else 0.0

        thread_cap = self._get_thread_cap_unlocked(thread_id)

        # Check global cap first so cross-thread limit cannot be bypassed.
        global_breached = global_total >= self._global_cap_usd - _COST_TOLERANCE or (
            estimated_usd > 0.0
            and (global_total + estimated_usd) > self._global_cap_usd + _COST_TOLERANCE
        )
        if global_breached:
            projected = global_total + estimated_usd
            envelope = ErrorEnvelope(
                code="budget.exceeded",
                message=(
                    f"Global budget exceeded: "
                    f"${projected:.4f} (spent=${global_total:.4f}, "
                    f"est=${estimated_usd:.4f}) >= "
                    f"${self._global_cap_usd:.2f} (thread={thread_id})"
                ),
                severity="high",
                retryable=False,
                occurred_at=datetime.now(UTC),
            )
            raise BudgetExceededError(envelope)

        # Check per-thread cap.
        thread_breached = thread_total >= thread_cap - _COST_TOLERANCE or (
            estimated_usd > 0.0 and (thread_total + estimated_usd) > thread_cap + _COST_TOLERANCE
        )
        if thread_breached:
            projected = thread_total + estimated_usd
            envelope = ErrorEnvelope(
                code="budget.exceeded",
                message=(
                    f"Campaign budget exceeded: "
                    f"${projected:.4f} >= "
                    f"${thread_cap:.2f} "
                    f"(thread={thread_id})"
                ),
                severity="high",
                retryable=False,
                occurred_at=datetime.now(UTC),
            )
            raise BudgetExceededError(envelope)

    # -- Public API ----------------------------------------------------------

    def record_call(
        self,
        thread_id: str,
        agent: str,
        cost_usd: float,
        tags: dict[str, Any] | None = None,
        *,
        model: str = "",
        modality: str = "text",
        prompt_tokens: int = 0,
        completion_tokens: int = 0,
        latency_ms: int = 0,
        status: str = "ok",
    ) -> CampaignBudget:
        """Record a cost-accruing call and return updated thread snapshot.

        The spend is persisted BEFORE checking the cap so overages are
        always auditable (AT-102).

        Raises:
            ValueError: If *cost_usd* is negative/non-finite or *tags*
                missing required keys.
            BudgetExceededError: If thread or global cap is met/exceeded.
        """
        if not math.isfinite(cost_usd) or cost_usd < 0.0:
            msg = f"cost_usd must be finite and non-negative, got {cost_usd!r}"
            raise ValueError(msg)
        if tags is not None:
            validate_cost_tags(tags)

        cost_val = float(cost_usd)
        now_iso = datetime.now(UTC).isoformat()

        with self._lock:
            budget = self._get_or_create_unlocked(thread_id)
            budget.total_usd += cost_val
            budget.agent_costs[agent] = budget.agent_costs.get(agent, 0.0) + cost_val
            budget.by_modality[modality] = budget.by_modality.get(modality, 0.0) + cost_val
            if model:
                budget.by_model[model] = budget.by_model.get(model, 0.0) + cost_val
            budget.call_count += 1

            self._global_total_usd += cost_val
            self._global_by_modality[modality] = (
                self._global_by_modality.get(modality, 0.0) + cost_val
            )
            if model:
                self._global_by_model[model] = self._global_by_model.get(model, 0.0) + cost_val

            if self._db_path is not None:
                with closing(self._connect()) as conn, conn:
                    conn.execute(
                        "INSERT INTO cost_calls "
                        "(created_at, thread_id, agent, model, modality, cost_usd, "
                        "prompt_tokens, completion_tokens, latency_ms, status) "
                        "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                        (
                            now_iso,
                            thread_id,
                            agent,
                            model,
                            modality,
                            cost_val,
                            int(prompt_tokens),
                            int(completion_tokens),
                            int(latency_ms),
                            status,
                        ),
                    )
            else:
                self._calls.append(
                    {
                        "id": self._next_mem_id,
                        "created_at": now_iso,
                        "thread_id": thread_id,
                        "agent": agent,
                        "model": model,
                        "modality": modality,
                        "cost_usd": cost_val,
                        "prompt_tokens": int(prompt_tokens),
                        "completion_tokens": int(completion_tokens),
                        "latency_ms": int(latency_ms),
                        "status": status,
                    }
                )
                self._next_mem_id += 1

            self._maybe_warn_unlocked(thread_id, budget)
            self._check_budget_unlocked(thread_id)
            return budget.to_snapshot(thread_id)

    def check_budget(self, thread_id: str, estimated_usd: float = 0.0) -> None:
        """Raise ``BudgetExceededError`` if thread or global cap would be breached.

        Safe to call pre-flight before any LLM, image, or video API request.
        Does not mutate any state.
        """
        with self._lock:
            self._check_budget_unlocked(thread_id, estimated_usd=estimated_usd)

    def get_budget(self, thread_id: str) -> CampaignBudget | None:
        """Return an immutable budget snapshot, or ``None`` if unknown."""
        with self._lock:
            budget = self._campaigns.get(thread_id)
            if budget is None:
                return None
            return budget.to_snapshot(thread_id)

    def total_usd(self, thread_id: str) -> float:
        """Return total spend for *thread_id*, or ``0.0`` if unknown."""
        with self._lock:
            if self._db_path is not None:
                return self._db_thread_total(thread_id)
            budget = self._campaigns.get(thread_id)
            return budget.total_usd if budget is not None else 0.0

    def get_global_spend(self) -> float:
        """Return cumulative global spend across all threads (in USD)."""
        with self._lock:
            if self._db_path is not None:
                return self._db_global_total()
            return self._global_total_usd

    def get_global_cap(self) -> float:
        """Return the configured hard global cap (in USD)."""
        with self._lock:
            return self._global_cap_usd

    def set_global_cap(self, cap_usd: float) -> float:
        """Update and durably persist the hard global budget cap (in USD).

        Args:
            cap_usd: New finite positive USD ceiling across all threads.

        Returns:
            The updated global cap in USD.

        Raises:
            ValueError: If *cap_usd* is not finite or not strictly positive.
        """
        if isinstance(cap_usd, bool) or not math.isfinite(cap_usd) or cap_usd <= 0.0:
            msg = f"cap_usd must be finite and positive, got {cap_usd!r}"
            raise ValueError(msg)
        val = float(cap_usd)
        with self._lock:
            self._global_cap_usd = val
            self._persist_setting(_GLOBAL_CAP_SETTING_KEY, val)
            return self._global_cap_usd

    def set_thread_cap(self, thread_id: str, cap_usd: float) -> float:
        """Update and durably persist the per-campaign budget cap for *thread_id*.

        Args:
            thread_id: Campaign thread identifier.
            cap_usd: New finite positive USD ceiling for this thread.

        Returns:
            The updated thread cap in USD.

        Raises:
            ValueError: If *cap_usd* is not finite or not strictly positive.
        """
        if isinstance(cap_usd, bool) or not math.isfinite(cap_usd) or cap_usd <= 0.0:
            msg = f"cap_usd must be finite and positive, got {cap_usd!r}"
            raise ValueError(msg)
        val = float(cap_usd)
        with self._lock:
            self._thread_caps[thread_id] = val
            self._persist_setting(f"{_THREAD_CAP_PREFIX}{thread_id}", val)
            budget = self._get_or_create_unlocked(thread_id)
            budget.cap_usd = val
            if budget.total_usd < budget.cap_usd * budget.warn_pct - _COST_TOLERANCE:
                budget.warning_fired = False
            return val

    def get_thread_cap(self, thread_id: str) -> float:
        """Return the persisted or in-memory cap for *thread_id*, else default per-run cap."""
        with self._lock:
            return self._get_thread_cap_unlocked(thread_id)

    def get_summary(self, thread_id: str) -> dict[str, Any]:
        """Return structured cost breakdown for *thread_id* plus global totals."""
        with self._lock:
            budget = self._campaigns.get(thread_id)
            global_spend = (
                self._db_global_total() if self._db_path is not None else self._global_total_usd
            )
            if budget is None:
                return {
                    "thread_id": thread_id,
                    "total_usd": 0.0,
                    "cap_usd": self._get_thread_cap_unlocked(thread_id),
                    "global_spend_usd": round(global_spend, 6),
                    "global_cap_usd": self._global_cap_usd,
                    "call_count": 0,
                    "warning_fired": False,
                    "agent_costs": {},
                    "by_modality": {},
                    "by_model": {},
                }
            return {
                "thread_id": thread_id,
                "total_usd": round(budget.total_usd, 6),
                "cap_usd": budget.cap_usd,
                "global_spend_usd": round(global_spend, 6),
                "global_cap_usd": self._global_cap_usd,
                "call_count": budget.call_count,
                "warning_fired": budget.warning_fired,
                "agent_costs": dict(budget.agent_costs),
                "by_modality": dict(budget.by_modality),
                "by_model": dict(budget.by_model),
            }

    def get_global_summary(self) -> dict[str, Any]:
        """Return global cost summary across all threads, modalities, and models."""
        with self._lock:
            if self._db_path is not None:
                with closing(self._connect()) as conn:
                    total_row = conn.execute(
                        "SELECT COALESCE(SUM(cost_usd), 0.0), COUNT(*) FROM cost_calls"
                    ).fetchone()
                    mod_rows = conn.execute(
                        "SELECT modality, COALESCE(SUM(cost_usd), 0.0) "
                        "FROM cost_calls GROUP BY modality"
                    ).fetchall()
                    model_rows = conn.execute(
                        "SELECT model, COALESCE(SUM(cost_usd), 0.0) "
                        "FROM cost_calls WHERE model != '' GROUP BY model"
                    ).fetchall()
                total = float(total_row[0]) if total_row else 0.0
                count = int(total_row[1]) if total_row else 0
                by_modality = {str(r[0]): round(float(r[1]), 6) for r in mod_rows}
                by_model = {str(r[0]): round(float(r[1]), 6) for r in model_rows}
            else:
                total = self._global_total_usd
                count = len(self._calls)
                by_modality = {k: round(v, 6) for k, v in self._global_by_modality.items()}
                by_model = {k: round(v, 6) for k, v in self._global_by_model.items()}

            return {
                "global_spend_usd": round(total, 6),
                "global_cap_usd": self._global_cap_usd,
                "call_count": count,
                "by_modality": by_modality,
                "by_model": by_model,
            }

    def list_calls(
        self,
        thread_id: str | None = None,
        limit: int = 200,
    ) -> list[dict[str, Any]]:
        """Return recent cost-ledger call records (newest first)."""
        safe_limit = max(1, int(limit))
        with self._lock:
            if self._db_path is not None:
                with closing(self._connect()) as conn:
                    if thread_id is not None:
                        rows = conn.execute(
                            "SELECT id, created_at, thread_id, agent, model, modality, "
                            "cost_usd, prompt_tokens, completion_tokens, latency_ms, status "
                            "FROM cost_calls WHERE thread_id = ? ORDER BY id DESC LIMIT ?",
                            (thread_id, safe_limit),
                        ).fetchall()
                    else:
                        rows = conn.execute(
                            "SELECT id, created_at, thread_id, agent, model, modality, "
                            "cost_usd, prompt_tokens, completion_tokens, latency_ms, status "
                            "FROM cost_calls ORDER BY id DESC LIMIT ?",
                            (safe_limit,),
                        ).fetchall()
                return [dict(r) for r in rows]

            records = self._calls
            if thread_id is not None:
                records = [r for r in records if r["thread_id"] == thread_id]
            return [dict(r) for r in reversed(records[-safe_limit:])]

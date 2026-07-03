"""Cost tracker and campaign budget enforcement — TASK-025.

Provides ``CampaignBudget`` as an immutable Pydantic snapshot of
per-thread spend, and ``CostTracker`` as a mutable accumulator that
enforces the per-run cost cap with a configurable warning threshold.

Design decisions:
    - ``CampaignBudget`` is a frozen ``StrictModel`` used only as a
      read-only snapshot.  ``CostTracker`` maintains internal mutable
      accumulators (``_MutableBudget`` dataclass).
    - Warning fires exactly once per campaign (``warning_fired`` flag).
    - Float comparisons use ``_COST_TOLERANCE = 1e-6`` matching
      ``CostBreakdown._COST_TOLERANCE`` in ``models.base``.
    - All thresholds come from ``CostConfig`` (no hard-coding).

References:
    - PRD NFRs ($20 cap, 80% warning)
    - HLD §14 (Observability)
    - ADR-0012
    - AT-101..AT-103
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any

from pydantic import Field
import structlog

from pred17ator.models.base import StrictModel
from pred17ator.models.errors import BudgetExceededError, ErrorEnvelope
from pred17ator.observability.langfuse_exporter import validate_cost_tags

if TYPE_CHECKING:
    from pred17ator.config.models import CostConfig

logger = structlog.get_logger(__name__)

_COST_TOLERANCE = 1e-6


# ---------------------------------------------------------------------------
# CampaignBudget — immutable Pydantic snapshot
# ---------------------------------------------------------------------------


class CampaignBudget(StrictModel):
    """Immutable snapshot of campaign cost state for a single thread.

    Used as a read-only export from ``CostTracker``.  All mutations
    happen inside ``CostTracker``'s internal ``_MutableBudget``.

    Attributes:
        thread_id: LangGraph thread identifier.
        cap_usd: Hard budget ceiling (from CostConfig).
        warn_pct: Warning threshold fraction (e.g. 0.80 for 80%).
        total_usd: Cumulative spend across all agents.
        agent_costs: Per-agent cost breakdown.
        call_count: Total number of recorded LLM/tool calls.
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
    """Mutable accumulator for a single campaign thread.

    Attributes:
        cap_usd: Hard budget ceiling.
        warn_pct: Warning threshold fraction.
        total_usd: Cumulative spend.
        agent_costs: Per-agent cost breakdown.
        call_count: Number of recorded calls.
        warning_fired: Whether warning has been emitted.
    """

    cap_usd: float
    warn_pct: float = 0.80
    total_usd: float = 0.0
    agent_costs: dict[str, float] = field(default_factory=dict)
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
# CostTracker — mutable accumulator with budget enforcement
# ---------------------------------------------------------------------------


class CostTracker:
    """Per-thread cost accumulator with cap enforcement and warning.

    Thread-safe for sequential (non-concurrent) access within a single
    LangGraph run.  Each thread_id gets its own ``_MutableBudget``.

    Args:
        config: CostConfig providing cap_usd and warn_pct thresholds.

    References:
        - PRD NFRs ($20 cap, 80% warning)
        - AT-101..AT-103
    """

    def __init__(self, config: CostConfig) -> None:
        """Initialise CostTracker with config thresholds."""
        self._config = config
        self._campaigns: dict[str, _MutableBudget] = {}

    def _get_or_create(self, thread_id: str) -> _MutableBudget:
        """Get or create a mutable budget for the given thread."""
        if thread_id not in self._campaigns:
            self._campaigns[thread_id] = _MutableBudget(
                cap_usd=self._config.per_run_cap_usd,
                warn_pct=self._config.warn_pct,
            )
        return self._campaigns[thread_id]

    def record_call(
        self,
        thread_id: str,
        agent: str,
        cost_usd: float,
        tags: dict[str, Any] | None = None,
    ) -> CampaignBudget:
        """Record a cost-accruing call and return updated snapshot.

        Args:
            thread_id: LangGraph thread identifier.
            agent: Agent name (e.g. ``"writer"``, ``"critic"``).
            cost_usd: Cost of this call in USD.
            tags: Optional CostTags dict.  When provided, validated
                for required keys (``thread_id``, ``agent``,
                ``campaign_id``).

        Returns:
            Updated CampaignBudget snapshot for the thread.

        Raises:
            ValueError: If tags are provided but missing required keys.
        """
        if tags is not None:
            validate_cost_tags(tags)

        budget = self._get_or_create(thread_id)
        budget.total_usd += cost_usd
        budget.agent_costs[agent] = budget.agent_costs.get(agent, 0.0) + cost_usd
        budget.call_count += 1

        self._maybe_warn(thread_id, budget)

        # AT-102 hard stop as an invariant, not a caller convention
        # (audit F-15): the overage is recorded (auditability) and then
        # raised.
        self.check_budget(thread_id)

        return budget.to_snapshot(thread_id)

    def _maybe_warn(self, thread_id: str, budget: _MutableBudget) -> None:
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

    def get_budget(self, thread_id: str) -> CampaignBudget | None:
        """Return an immutable budget snapshot, or None if unknown.

        Args:
            thread_id: LangGraph thread identifier.

        Returns:
            CampaignBudget snapshot or None.
        """
        budget = self._campaigns.get(thread_id)
        if budget is None:
            return None
        return budget.to_snapshot(thread_id)

    def check_budget(self, thread_id: str) -> None:
        """Raise BudgetExceededError if spending meets or exceeds cap.

        Does not modify any state — safe to call multiple times.

        Args:
            thread_id: LangGraph thread identifier.

        Raises:
            BudgetExceededError: When total_usd >= cap_usd.
        """
        budget = self._campaigns.get(thread_id)
        if budget is None:
            return
        if budget.total_usd >= budget.cap_usd - _COST_TOLERANCE:
            envelope = ErrorEnvelope(
                code="budget.exceeded",
                message=(
                    f"Campaign budget exceeded: "
                    f"${budget.total_usd:.2f} >= "
                    f"${budget.cap_usd:.2f} "
                    f"(thread={thread_id})"
                ),
                severity="high",
                retryable=False,
                occurred_at=datetime.now(UTC),
            )
            raise BudgetExceededError(envelope)

    def total_usd(self, thread_id: str) -> float:
        """Return total spend for a thread, or 0.0 if unknown.

        Args:
            thread_id: LangGraph thread identifier.

        Returns:
            Cumulative spend in USD.
        """
        budget = self._campaigns.get(thread_id)
        if budget is None:
            return 0.0
        return budget.total_usd

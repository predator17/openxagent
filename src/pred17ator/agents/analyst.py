"""Performance Analyst agent -- honest X engagement analytics (zero fabrications).

Fixes audit C-12:
- Removes fabricated ``analyst-stub`` PublishReceipt.
- Removes fabricated non-zero metrics (``1000/50/10/5``), hardcoded ``+63.9%``
  lift, and fake ``$0.05`` LLM cost.
- When live X analytics adapters are configured, pulls real engagement data;
  otherwise returns an honest empty/unavailable ``AnalyticsReport`` with
  ``$0.00`` cost and clear status note.
"""

from __future__ import annotations

import json
import time
from typing import TYPE_CHECKING, Any
from uuid import UUID, uuid4

from langchain_core.messages import AIMessage
import structlog

from pred17ator.agents.base import DEFAULT_REASONING_MODEL
from pred17ator.config.models import ModelRoutingEntry, ModelsConfig
from pred17ator.models.analyst import AnalyticsReport, EngagementMetrics
from pred17ator.models.base import CostBreakdown, TraceMetadata
from pred17ator.models.publisher import PublishReceipt

if TYPE_CHECKING:
    from pred17ator.graph.state import GraphState
    from pred17ator.llm.gateway import LLMGateway
    from pred17ator.llm.prompts import PromptLoader
    from pred17ator.memory.chroma_store import MemoryStore

logger = structlog.get_logger(__name__)

_DEFAULT_AGENT_CONFIG = ModelRoutingEntry(
    model=DEFAULT_REASONING_MODEL,
    temperature=0.3,
    max_tokens=2048,
    timeout_seconds=60,
    fallback_chain=[DEFAULT_REASONING_MODEL],
)


class AnalyticsAdapter:
    """Protocol for X analytics data pullers."""

    async def fetch_metrics(self, receipt: PublishReceipt) -> EngagementMetrics:
        """Fetch live engagement metrics for a published X post."""
        raise NotImplementedError


class PerformanceAnalyst:
    """Performance Analyst agent — honest X analytics without fabricated data."""

    def __init__(
        self,
        gateway: LLMGateway,
        prompt_loader: PromptLoader,
        memory_store: MemoryStore | None = None,
        adapters: dict[str, AnalyticsAdapter] | None = None,
        models_config: ModelsConfig | None = None,
    ) -> None:
        """Initialise PerformanceAnalyst."""
        self._gateway = gateway
        self._prompt_loader = prompt_loader
        self._memory_store = memory_store
        self._adapters = adapters or {}
        self._agent_config = self._resolve_agent_config(models_config)

    @staticmethod
    def _resolve_agent_config(
        models_config: ModelsConfig | None,
    ) -> ModelRoutingEntry:
        """Resolve model config."""
        if models_config is not None and "analyst" in models_config.agents:
            return models_config.agents["analyst"]
        return _DEFAULT_AGENT_CONFIG

    async def __call__(self, state: GraphState) -> dict[str, Any]:
        """Execute the Performance Analyst pipeline honestly."""
        run_uuid = uuid4()
        start = time.monotonic()

        if not state.get("published"):
            logger.warning("analyst_not_published", correlation_id=str(run_uuid))
            return self._error_result(run_uuid)

        receipts = self._extract_receipts(state)
        if not receipts:
            logger.info("analyst_no_live_receipts", correlation_id=str(run_uuid))
            return self._error_result(run_uuid)

        metrics_list: list[EngagementMetrics] = []
        for receipt in receipts:
            adapter = self._adapters.get(receipt.platform)
            if adapter is None:
                logger.info(
                    "analyst_adapter_unconfigured",
                    platform=receipt.platform,
                    correlation_id=str(run_uuid),
                )
                continue
            try:
                metrics = await adapter.fetch_metrics(receipt)
                metrics_list.append(metrics)
            except Exception as exc:
                logger.warning(
                    "analyst_fetch_failed",
                    platform=receipt.platform,
                    error=str(exc),
                )

        delta = self._compute_deltas(metrics_list)
        learnings = self._build_learnings(metrics_list, delta)
        latency_ms = int((time.monotonic() - start) * 1000)

        report = AnalyticsReport(
            content_id=str(receipts[0].external_id or "unpublished"),
            publish_receipts=receipts,
            metrics=metrics_list,
            delta_vs_baseline=delta,
            learnings=learnings,
            feedback_for_critic_calibration=any(v < 0 for v in delta.values()),
            trace=TraceMetadata(
                run_id=run_uuid,
                node_name="analyst",
                iteration=0,
                cost=CostBreakdown(llm_usd=0.0, total_usd=0.0),
                latency_ms=latency_ms,
            ),
        )

        if self._memory_store is not None and receipts:
            from pred17ator.memory.writeback import writeback_to_memory

            try:
                await writeback_to_memory(report, self._memory_store)
            except Exception as exc:
                logger.warning("analyst_memory_writeback_failed", error=str(exc))

        logger.info(
            "analyst_complete",
            metrics_fetched=len(metrics_list),
            correlation_id=str(run_uuid),
        )
        return {
            "analytics_report": report,
            "messages": [AIMessage(content=report.model_dump_json())],
        }

    @staticmethod
    def _extract_receipts(state: GraphState) -> list[PublishReceipt]:
        """Extract real publish receipts from messages (never fabricates stubs)."""
        receipts: list[PublishReceipt] = []
        messages = state.get("messages") or []
        for msg in reversed(messages):
            content = getattr(msg, "content", "")
            if isinstance(content, str) and '"receipts"' in content:
                try:
                    data = json.loads(content)
                    if isinstance(data, dict) and isinstance(data.get("receipts"), list):
                        receipts.extend(PublishReceipt.model_validate(r) for r in data["receipts"])
                        break
                except Exception:
                    logger.debug("analyst_parse_receipt_failed")
        return receipts

    @staticmethod
    def _compute_deltas(metrics: list[EngagementMetrics]) -> dict[str, float]:
        """Compute engagement summary strictly from real fetched metrics."""
        if not metrics:
            return {}
        total_imp = float(sum(m.impressions for m in metrics))
        total_likes = float(sum(m.likes for m in metrics))
        total_comments = float(sum(m.comments for m in metrics))
        total_shares = float(sum(m.shares for m in metrics))
        engagement_rate = (
            round((total_likes + total_comments + total_shares) / total_imp, 4)
            if total_imp > 0
            else 0.0
        )
        return {
            "impressions": total_imp,
            "likes": total_likes,
            "comments": total_comments,
            "shares": total_shares,
            "engagement_rate": engagement_rate,
        }

    @staticmethod
    def _build_learnings(
        metrics: list[EngagementMetrics],
        delta: dict[str, float],
    ) -> list[str]:
        """Build honest learnings reflecting actual fetched metrics."""
        if not metrics:
            return ["Live X analytics unavailable (no analytics adapter configured or dry-run)."]
        rate = delta.get("engagement_rate", 0.0)
        return [
            f"Fetched live X metrics across {len(metrics)} receipt(s); "
            f"observed engagement rate={rate:.2%}."
        ]

    @staticmethod
    def _error_result(run_uuid: UUID) -> dict[str, Any]:  # noqa: ARG004
        """Return honest empty result when unpublished or no receipts exist."""
        return {"analytics_report": None, "messages": []}

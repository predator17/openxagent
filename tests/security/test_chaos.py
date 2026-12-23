"""Chaos & resilience tests against real infrastructure components.

Exercises real ``Resilient``, real ``ChromaStore``, real ``XPublisher``,
and real SQLite-backed ``CostTracker`` under injected failure modes.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import TYPE_CHECKING
from unittest.mock import AsyncMock, MagicMock

import pytest

if TYPE_CHECKING:
    from pathlib import Path

from openxagent.memory.chroma_store import ChromaStore
from openxagent.models.errors import (
    BudgetExceededError,
    CredentialsMissingError,
    ErrorEnvelope,
)
from openxagent.models.publisher import PublishRequest
from openxagent.models.safety import SafetyOutput
from openxagent.models.tools import MemoryQueryInput, PublisherInput
from openxagent.models.writer import WriterOutput, XThreadAdaptation
from openxagent.observability.cost import CostTracker
from openxagent.tools.idempotency import reset_ledger
from openxagent.tools.publishing import XPublisher
from openxagent.tools.resilience import (
    CircuitBreakerConfig,
    CircuitOpenError,
    Resilient,
    RetryPolicy,
)


def _make_publish_request(*, dry_run: bool = False) -> PublishRequest:
    safety = SafetyOutput(passed=True, risk_score=0.05, recommended_action="approve")
    draft = WriterOutput(
        draft_markdown="# Chaos Test",
        x_thread=XThreadAdaptation(thread_posts=["Chaos test post"]),
        confidence_score=0.9,
        sources=[],
    )
    return PublishRequest(
        platform="x",
        draft=draft,
        visuals=None,
        safety=safety,
        idempotency_key="chaos-test",
        dry_run=dry_run,
    )


class TestLLMFailureAndBudgetProtection:
    """LLM 5xx triggers retry/circuit-break; BudgetExceededError is never retried."""

    @pytest.mark.asyncio
    async def test_llm_5xx_retried_then_circuit_breaks(self) -> None:
        call_count = 0

        async def failing_fn() -> str:
            nonlocal call_count
            call_count += 1
            raise TimeoutError("LLM 5xx")

        resilient = Resilient(
            RetryPolicy(
                max_attempts=2,
                initial_delay_ms=1,
                retryable_exceptions=("TimeoutError",),
            ),
            CircuitBreakerConfig(failure_threshold=2, recovery_timeout_ms=60_000),
            node_name="critic",
        )
        for _ in range(2):
            with pytest.raises(TimeoutError):
                await resilient.wrap(failing_fn)()

        assert call_count == 4
        assert resilient.state == "open"
        with pytest.raises(CircuitOpenError):
            await resilient.wrap(failing_fn)()

    @pytest.mark.asyncio
    async def test_budget_exceeded_never_retried(self) -> None:
        attempts = 0

        async def budget_failing_fn() -> str:
            nonlocal attempts
            attempts += 1
            raise BudgetExceededError(
                ErrorEnvelope(
                    code="budget.exceeded",
                    message="$5 cap exceeded",
                    severity="high",
                    retryable=False,
                    occurred_at=datetime.now(UTC),
                )
            )

        resilient = Resilient(
            RetryPolicy(max_attempts=3, initial_delay_ms=1),
            CircuitBreakerConfig(failure_threshold=5),
            node_name="writer",
        )
        with pytest.raises(BudgetExceededError):
            await resilient.wrap(budget_failing_fn)()
        assert attempts == 1


class TestVectorDBOutage:
    """Real ChromaStore degrades gracefully to empty output when backend fails."""

    def test_real_chroma_store_graceful_degradation(self) -> None:
        store = ChromaStore()
        broken_client = MagicMock()
        broken_client.get_or_create_collection.side_effect = RuntimeError("Chroma unreachable")
        store._client = broken_client
        store._collections.clear()

        result = store.query(MemoryQueryInput(field="draft_text", query="test", k=5))
        assert result.items == []
        assert result.distances == []


class TestPublisherChaos:
    """Real XPublisher timeout handling, fail-closed creds, and dry-run safety."""

    @pytest.mark.asyncio
    async def test_publisher_timeout_returns_error_and_allows_retry(self) -> None:
        reset_ledger()
        pub = XPublisher(post_fn=AsyncMock(side_effect=TimeoutError("X timeout")))
        req = _make_publish_request(dry_run=False)

        result = await pub(PublisherInput(request=req), idempotency_key="chaos-x-0")
        assert result.ok is False
        assert result.error is not None
        assert result.error.retryable is True
        reset_ledger()

    @pytest.mark.asyncio
    async def test_publisher_live_without_creds_fails_closed(
        self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
    ) -> None:
        reset_ledger()
        monkeypatch.setenv("OPENXAGENT_X_TOKEN_STORE_PATH", str(tmp_path / "empty_x_tokens.sqlite"))
        for var in (
            "OPENXAGENT_X_OAUTH2_ACCESS_TOKEN",
            "X_OAUTH2_ACCESS_TOKEN",
            "OPENXAGENT_X_OAUTH2_REFRESH_TOKEN",
            "X_OAUTH2_REFRESH_TOKEN",
            "OPENXAGENT_X_API_KEY",
            "OPENXAGENT_X_API_SECRET",
            "OPENXAGENT_X_ACCESS_TOKEN",
            "OPENXAGENT_X_ACCESS_TOKEN_SECRET",
        ):
            monkeypatch.delenv(var, raising=False)

        pub = XPublisher()
        with pytest.raises(CredentialsMissingError):
            await pub(
                PublisherInput(request=_make_publish_request(dry_run=False)),
                idempotency_key="chaos-nocreds",
            )
        reset_ledger()


class TestPersistentBudgetCapChaos:
    """SQLite $5.00 global cap survives process restarts."""

    def test_global_cap_persists_across_restarts(self, tmp_path: Path) -> None:
        db = tmp_path / "cost_ledger.sqlite"
        t1 = CostTracker(db_path=db, global_cap_usd=5.0)
        t1.record_call("thread-a", "writer", 3.50, model="google/gemini-4-neon")

        # Simulate process restart with new CostTracker instance on same SQLite DB.
        t2 = CostTracker(db_path=db, global_cap_usd=5.0)
        assert t2.get_global_spend() == pytest.approx(3.50)

        with pytest.raises(BudgetExceededError):
            t2.check_budget("thread-b", estimated_usd=1.60)

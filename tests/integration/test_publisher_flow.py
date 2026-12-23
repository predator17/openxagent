"""Integration tests for X Publisher flow (TASK-024 — 100% X-only).

Validates end-to-end ``Publisher`` -> real ``XPublisher`` -> real durable
``SideEffectLedger`` -> ``SafetyOutput`` & human approval gates through
``merge_state``:
    - TestPublisherFlow: human approve + safety pass -> real XPublisher -> receipt
    - TestPublisherReplay: durable SideEffectLedger guarantees only 1 real X post
      across replay and process restart
    - TestPublisherGates: safety gate & human gate fail closed with zero X calls
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any
from unittest.mock import AsyncMock

import pytest

from openxagent.agents.publisher import Publisher
from openxagent.graph.state import DEFAULT_ITERATION_COUNT, GraphState, merge_state
from openxagent.models.base import TraceMetadata
from openxagent.models.errors import HumanGateBypassError
from openxagent.models.publisher import PublisherOutput
from openxagent.models.safety import SafetyFlag, SafetyOutput
from openxagent.models.writer import WriterOutput, XThreadAdaptation
from openxagent.tools.idempotency import get_ledger, reset_ledger
from openxagent.tools.publishing.x import XPublisher

if TYPE_CHECKING:
    from collections.abc import Iterator
    from pathlib import Path

_TRACE = TraceMetadata.unset()


@pytest.fixture(autouse=True)
def _isolated_side_effect_ledger(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> Iterator[Path]:
    """Bind SideEffectLedger to an isolated per-test temp path and reset cleanly."""
    cp_path = tmp_path / "checkpoints.sqlite"
    monkeypatch.setenv("OPENXAGENT_CHECKPOINTER__SQLITE_PATH", str(cp_path))
    reset_ledger(in_memory=False)
    try:
        yield cp_path
    finally:
        reset_ledger(in_memory=True)


def _x_thread(**kw: Any) -> XThreadAdaptation:
    defaults: dict[str, Any] = {
        "thread_posts": [
            "1/ Deterministic state machines make multi-agent X publishing reliable.",
            "2/ Every live post is guarded by SafetyAgent, human approval, and SideEffectLedger.",
        ],
    }
    defaults.update(kw)
    return XThreadAdaptation(**defaults)


def _draft(**kw: Any) -> WriterOutput:
    defaults: dict[str, Any] = {
        "draft_markdown": "# Integration Test\n\nContent.",
        "x_thread": _x_thread(),
        "confidence_score": 0.95,
        "sources": ["https://example.com"],
        "trace": _TRACE,
    }
    defaults.update(kw)
    return WriterOutput(**defaults)


def _safety(**kw: Any) -> SafetyOutput:
    defaults: dict[str, Any] = {
        "passed": True,
        "risk_score": 0.05,
        "flags": [],
        "recommended_action": "approve",
        "trace": _TRACE,
    }
    defaults.update(kw)
    return SafetyOutput(**defaults)


def _base_state(**overrides: Any) -> GraphState:
    state: GraphState = {
        "messages": [],
        "thread_id": "int-pub-thread",
        "user_demand": "Integration test demand",
        "topic_proposal": None,
        "research_brief": None,
        "current_draft": _draft(),
        "visual_assets": None,
        "safety_report": _safety(),
        "human_approved": True,
        "dry_run": False,
        "published": None,
        "critic_history": [],
        "feedback_history": [],
        "draft_history": [],
        "routing_decision": None,
        "iteration_count": dict(DEFAULT_ITERATION_COUNT),
    }
    state.update(overrides)  # type: ignore[typeddict-item]
    return state


def _counting_post_fn() -> AsyncMock:
    """Stub X transport boundary returning a real X tweet payload."""
    return AsyncMock(
        return_value={
            "tweet_id": "190001234567890",
            "url": "https://x.com/i/web/status/190001234567890",
            "tweet_urls": [
                "https://x.com/i/web/status/190001234567890",
                "https://x.com/i/web/status/190001234567891",
            ],
            "latency_ms": 42,
        }
    )


class TestPublisherFlow:
    """Full flow: human approve + safety pass -> real XPublisher -> receipt emitted."""

    @pytest.mark.asyncio
    async def test_full_flow_human_approve_then_publish(self) -> None:
        post_fn = _counting_post_fn()
        x_adapter = XPublisher(post_fn=post_fn)
        publisher = Publisher(x_adapter=x_adapter, require_safety=True)
        initial = _base_state()

        partial = await publisher(initial)
        merged = merge_state(initial, partial, caller="publisher")
        assert merged["published"] is True
        assert post_fn.await_count == 1

        messages = merged["messages"]
        assert len(messages) >= 1
        content = messages[-1].content
        assert isinstance(content, str)
        output = PublisherOutput.model_validate_json(content)
        assert output.all_succeeded is True
        assert len(output.receipts) == 1
        receipt = output.receipts[0]
        assert receipt.platform == "x"
        assert receipt.status == "published"
        assert receipt.external_id == "190001234567890"
        assert receipt.url == "https://x.com/i/web/status/190001234567890"

        ledger = get_ledger()
        assert ledger.has(receipt.idempotency_key)
        assert ledger.persist_path is not None and ledger.persist_path.is_file()


class TestPublisherReplay:
    """Real XPublisher + durable SideEffectLedger guarantees zero duplicate X posts."""

    @pytest.mark.asyncio
    async def test_full_flow_replay_no_duplicate(self) -> None:
        post_fn = _counting_post_fn()
        x_adapter = XPublisher(post_fn=post_fn)
        publisher = Publisher(x_adapter=x_adapter, require_safety=True)
        initial = _base_state(thread_id="int-replay-thread")

        # First execution posts once and persists the idempotency entry to disk.
        partial1 = await publisher(initial)
        merged1 = merge_state(initial, partial1, caller="publisher")
        assert merged1["published"] is True
        assert post_fn.await_count == 1

        out1 = PublisherOutput.model_validate_json(str(merged1["messages"][-1].content))
        idem_key = out1.receipts[0].idempotency_key
        assert get_ledger().has(idem_key)

        # Same-process replay hits in-memory SideEffectLedger — zero second post!
        partial2 = await publisher(merged1)
        merged2 = merge_state(merged1, partial2, caller="publisher")
        assert merged2["published"] is True
        assert post_fn.await_count == 1

        # Simulate process restart: drop in-memory singleton so get_ledger() reloads from disk.
        reset_ledger(in_memory=False)
        publisher_after_restart = Publisher(
            x_adapter=XPublisher(post_fn=post_fn),
            require_safety=True,
        )
        partial3 = await publisher_after_restart(merged2)
        merged3 = merge_state(merged2, partial3, caller="publisher")
        assert merged3["published"] is True
        assert post_fn.await_count == 1

        out3 = PublisherOutput.model_validate_json(str(merged3["messages"][-1].content))
        assert out3.all_succeeded is True
        assert out3.receipts[0].external_id == "190001234567890"
        assert out3.receipts[0].url == "https://x.com/i/web/status/190001234567890"


class TestPublisherGates:
    """Safety and human-approval gates fail closed before touching XPublisher."""

    @pytest.mark.asyncio
    async def test_safety_gate_blocks_missing_or_failed_safety(self) -> None:
        post_fn = _counting_post_fn()
        publisher = Publisher(x_adapter=XPublisher(post_fn=post_fn), require_safety=True)

        # Missing safety report -> blocked
        missing_partial = await publisher(_base_state(safety_report=None))
        assert missing_partial["published"] is None
        assert post_fn.await_count == 0

        # Failed / blocked safety report -> PublishRequest invariant blocks publish
        failed_safety = _safety(
            passed=False,
            risk_score=0.92,
            recommended_action="block",
            flags=[
                SafetyFlag(
                    category="x_policy",
                    severity="high",
                    description="Coordinated spam policy violation detected.",
                    source_text_snippet="spam",
                    confidence=0.99,
                )
            ],
        )
        blocked_partial = await publisher(_base_state(safety_report=failed_safety))
        assert blocked_partial["published"] is None
        assert post_fn.await_count == 0
        assert get_ledger().size == 0

    @pytest.mark.asyncio
    async def test_full_flow_no_auto_publish_on_timeout(self) -> None:
        post_fn = _counting_post_fn()
        publisher = Publisher(x_adapter=XPublisher(post_fn=post_fn), require_safety=True)
        initial = _base_state(human_approved=None)

        with pytest.raises(HumanGateBypassError):
            await publisher(initial)

        post_fn.assert_not_awaited()
        assert get_ledger().size == 0

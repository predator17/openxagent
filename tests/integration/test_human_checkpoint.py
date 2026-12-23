"""Integration tests for Human Checkpoint flow — TG-1 through TG-10.

Uses a minimal StateGraph with Supervisor + Human Checkpoint nodes,
real notification dispatch (mocked at httpx/smtplib boundary),
real EscalationTimer (virtual clock), and real merge_state.

Test groups:
    - TG-1: notify → approve → publisher
    - TG-2: notify → feedback → editor
    - TG-3: escalation 30/60/120
    - TG-4: X timeout auto-pause still blocks
    - TG-5: auto-pause → resume
    - TG-6: idempotency (no duplicate notifications)

References:
    - PRD US-04, Doc #4 F-08
    - AT-053..AT-058
    - BR-01, BR-11, BR-13
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any
from unittest.mock import AsyncMock, MagicMock

from langgraph.checkpoint.memory import MemorySaver
from langgraph.graph import END, StateGraph
from langgraph.types import Command
import pytest

from openxagent.graph.state import DEFAULT_ITERATION_COUNT, GraphState
from openxagent.models.base import CostBreakdown, TraceMetadata
from openxagent.models.critic import CriticOutput, RubricScore
from openxagent.models.routing import RoutingDecision
from openxagent.models.safety import SafetyOutput
from openxagent.models.user import HumanCheckpointDecision, UserFeedback
from openxagent.models.writer import (
    WriterOutput,
    XThreadAdaptation,
)
from openxagent.tools.notifications import ChannelRegistry

# ---------------------------------------------------------------------------
# Paths
# ---------------------------------------------------------------------------

REPO_ROOT = Path(__file__).resolve()
for _ in range(20):
    if (REPO_ROOT / ".git").exists():
        break
    REPO_ROOT = REPO_ROOT.parent
else:
    msg = "Could not find repo root"
    raise RuntimeError(msg)

ROUTING_YAML = REPO_ROOT / "config" / "routing-v1.0.yaml"


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

_T0 = datetime(2026, 5, 17, 10, 0, 0, tzinfo=UTC)
_TRACE = TraceMetadata.unset()


def _rubric_score(dimension: str, score: float) -> RubricScore:
    weights: dict[str, float] = {
        "engagement_potential": 0.25,
        "clarity_readability": 0.20,
        "emotional_resonance": 0.20,
        "trend_mood_alignment": 0.15,
        "factual_accuracy": 0.10,
        "platform_optimization": 0.05,
        "visual_synergy": 0.05,
    }
    return RubricScore(
        dimension=dimension,
        weight=weights[dimension],
        score=score,
        rationale=f"Rationale for {dimension}.",
    )


def _critic_output(score: float = 85.0) -> CriticOutput:
    dims = [
        "engagement_potential",
        "clarity_readability",
        "emotional_resonance",
        "trend_mood_alignment",
        "factual_accuracy",
        "platform_optimization",
        "visual_synergy",
    ]
    rubric = [_rubric_score(d, score) for d in dims]
    return CriticOutput(
        iteration=0,
        overall_score=score,
        weighted_average=sum(r.weight * r.score for r in rubric),
        rubric=rubric,
        rubric_failures=[],
        revise_suggestions=["Improve."],
        factual_accuracy_pct=95.0,
        quality_band="green",
        trace=_TRACE,
    )


def _writer_output(md: str = "# Test Article\n\nContent here.\n") -> WriterOutput:
    return WriterOutput(
        draft_markdown=md,
        x_thread=XThreadAdaptation(thread_posts=["Post"]),
        confidence_score=0.85,
        sources=["https://example.com"],
        trace=_TRACE,
    )


def _safety_output(passed: bool = True) -> SafetyOutput:
    return SafetyOutput(
        passed=passed,
        risk_score=0.1 if passed else 0.9,
        recommended_action="approve" if passed else "block",
        trace=_TRACE,
    )


def _valid_token(state: GraphState | None = None) -> str:
    """Valid HMAC token for the given state's idempotency key (E-2)."""
    from openxagent.models.tools import make_idempotency_key
    from openxagent.tools.notifications import generate_hmac_token

    s = state if state is not None else _base_state()
    raw_demand = s.get("user_demand", "unknown") or "unknown"
    ic = s.get("iteration_count", {})
    iteration = sum(v for v in ic.values()) if ic else 0
    key = make_idempotency_key(raw_demand[:50], "human", iteration)
    return generate_hmac_token(key, thread_id=raw_demand[:50], decision="approve")


def _base_state(**overrides: Any) -> GraphState:
    state: GraphState = {
        "messages": [],
        "user_demand": "Write about AI",
        "topic_proposal": None,
        "research_brief": None,
        "current_draft": _writer_output(),
        "visual_assets": None,
        "safety_report": _safety_output(),
        "human_approved": None,
        "critic_history": [_critic_output()],
        "feedback_history": [],
        "draft_history": [_writer_output()],
        "routing_decision": RoutingDecision(
            next_node="human",
            reason="safety_approved",
            max_iterations_remaining=45,
        ),
        "iteration_count": dict(DEFAULT_ITERATION_COUNT),
    }
    state.update(overrides)  # type: ignore[typeddict-item]
    return state


def _mock_registry() -> MagicMock:
    """Create a mock ChannelRegistry that tracks dispatch calls."""
    from openxagent.models.tools import ToolEnvelope
    from openxagent.tools.notifications import NotificationReceipt

    registry = MagicMock()
    envelope: ToolEnvelope[NotificationReceipt] = ToolEnvelope(
        ok=True,
        value=NotificationReceipt(channel="telegram"),
        cost=CostBreakdown(llm_usd=0.0, total_usd=0.0),
        latency_ms=50,
        idempotency_key="key",
        tool_name="telegram",
        tool_version="1.0",
    )
    registry.dispatch = AsyncMock(return_value=envelope)
    return registry


def _route_after_checkpoint(state: GraphState) -> str:
    """Conditional edge after human checkpoint."""
    approved = state.get("human_approved")
    if approved is True:
        return "publisher"
    # Feedback/revision routes back to editor
    feedback = state.get("feedback_history", [])
    if feedback and feedback[-1].sentiment == "revise":
        return "editor"
    return str(END)


async def _fake_editor(_state: GraphState) -> dict[str, Any]:
    """Fake editor node that returns updated draft."""
    return {
        "current_draft": _writer_output(md="# Revised\n\nBetter content.\n"),
    }


def _build_checkpoint_graph(
    _checkpoint_decision: HumanCheckpointDecision,
    registry: Any,
    now_fn: Any = None,
    checkpointer: Any = None,
    publisher_calls: list[GraphState] | None = None,
) -> Any:
    """Build a minimal StateGraph with Human Checkpoint node.

    Uses a checkpointer and the Command(resume=...) pattern to handle
    the interrupt flow in tests.

    Audit F-22/F-37: *checkpointer* is injectable so AT-057 can resume
    on the SAME thread with the SAME saver across two compiled graphs.
    """
    from openxagent.graph.interrupts import human_checkpoint

    if now_fn is None:

        def now_fn() -> datetime:
            return _T0

    async def _checkpoint_node(state: GraphState) -> dict[str, Any]:
        return await human_checkpoint(
            state,
            channel_registry=registry,
            now_fn=now_fn,
        )

    async def _recording_publisher(state: GraphState) -> dict[str, Any]:
        if publisher_calls is not None:
            publisher_calls.append(state)
        return {"published": True}

    graph = StateGraph(GraphState)
    graph.add_node("human_checkpoint", _checkpoint_node)
    graph.add_node("publisher", _recording_publisher)
    graph.add_node("editor", _fake_editor)  # type: ignore[arg-type]

    graph.add_conditional_edges(
        "human_checkpoint",
        _route_after_checkpoint,
        {
            "publisher": "publisher",
            "editor": "editor",
            END: END,
        },
    )
    graph.add_edge("publisher", END)
    graph.add_edge("editor", END)
    graph.set_entry_point("human_checkpoint")

    checkpointer = checkpointer if checkpointer is not None else MemorySaver()
    return graph.compile(checkpointer=checkpointer)


# ===================================================================
# Integration tests
# ===================================================================


class TestFullCheckpointFlow:
    """Integration tests for the full Human Checkpoint flow."""

    @pytest.mark.asyncio
    async def test_tg1_notify_approve_publish(self) -> None:
        """TG-1 (AT-053): interrupt → notify → user approves → publisher."""
        import uuid

        registry = _mock_registry()
        publisher_calls: list[GraphState] = []
        decision = HumanCheckpointDecision(
            approved=True,
            hmac_token=_valid_token(),
            channel="telegram",
        )

        graph = _build_checkpoint_graph(
            decision,
            registry,
            publisher_calls=publisher_calls,
        )
        state = _base_state()
        config = {"configurable": {"thread_id": str(uuid.uuid4())}}

        # First invoke hits the interrupt
        result = await graph.ainvoke(state, config)
        # Graph is paused at interrupt — dispatch was called, publisher NOT yet reached
        assert registry.dispatch.call_count == 1
        assert len(publisher_calls) == 0

        # Resume with approval decision
        result = await graph.ainvoke(Command(resume=decision), config)
        # Publisher actually executed and marked published=True
        assert result.get("human_approved") is True
        assert result.get("published") is True
        assert len(publisher_calls) == 1

    @pytest.mark.asyncio
    async def test_tg2_notify_feedback_editor(self) -> None:
        """TG-2 (AT-054): notify → user requests changes → editor."""
        import uuid

        registry = _mock_registry()
        publisher_calls: list[GraphState] = []
        decision = HumanCheckpointDecision(
            approved=False,
            feedback=UserFeedback(
                free_text="Rewrite the intro",
                sentiment="revise",
                received_at=_T0,
            ),
            channel="telegram",
        )

        graph = _build_checkpoint_graph(
            decision,
            registry,
            publisher_calls=publisher_calls,
        )
        state = _base_state()
        config = {"configurable": {"thread_id": str(uuid.uuid4())}}

        # First invoke hits interrupt
        result = await graph.ainvoke(state, config)
        assert registry.dispatch.call_count == 1

        # Resume with feedback -> routes to editor, never publisher
        result = await graph.ainvoke(Command(resume=decision), config)
        feedback = result.get("feedback_history", [])
        assert len(feedback) >= 1
        assert feedback[-1].sentiment == "revise"
        assert len(publisher_calls) == 0
        assert result.get("published") is not True
        assert result["current_draft"].draft_markdown.startswith("# Revised")

    def test_tg3_escalation_30_60_120(self) -> None:
        """TG-3 (AT-055): Escalation through tiers 0→1→2→3."""
        from openxagent.graph.escalation_timer import EscalationTimer

        timer = EscalationTimer(
            escalation_minutes=[30, 60, 120],
            now=lambda: _T0,
        )
        timer.start(now_fn=lambda: _T0)

        # Tier 0: no escalation
        assert timer.check_escalation(now_fn=lambda: _T0) == 0

        # Tier 1: 30 min
        assert timer.check_escalation(now_fn=lambda: _T0 + timedelta(minutes=30)) == 1

        # Tier 2: 60 min
        assert timer.check_escalation(now_fn=lambda: _T0 + timedelta(minutes=60)) == 2

        # Tier 3: 120 min → auto-pause
        assert timer.check_escalation(now_fn=lambda: _T0 + timedelta(minutes=120)) == 3
        assert timer.auto_paused

    @pytest.mark.asyncio
    async def test_tg4_timeout_still_blocks(self) -> None:
        """TG-4 (AT-056): X timeout + all escalations → still requires approval."""
        import uuid

        registry = _mock_registry()
        publisher_calls: list[GraphState] = []
        decision = HumanCheckpointDecision(
            approved=False,
            auto_paused=True,
            timeout_tier=3,
            feedback=UserFeedback(
                free_text="X timeout auto-paused",
                sentiment="reject",
                received_at=_T0,
            ),
            channel="email",
        )

        graph = _build_checkpoint_graph(
            decision,
            registry,
            publisher_calls=publisher_calls,
        )
        state = _base_state()
        config = {"configurable": {"thread_id": str(uuid.uuid4())}}

        # First invoke
        await graph.ainvoke(state, config)
        # Resume with auto-pause decision
        result = await graph.ainvoke(Command(resume=decision), config)
        # Must NOT auto-publish
        assert result.get("human_approved") is not True
        assert result.get("published") is not True
        assert len(publisher_calls) == 0

    @pytest.mark.asyncio
    async def test_tg5_resume_after_auto_pause(self) -> None:
        """TG-5 (AT-057): Auto-paused → SAME-thread resume → approves.

        Audit F-22/F-37 (replaces the legacy fresh-thread phase 2 per
        F-58): the previous version "resumed" with a fresh graph + fresh
        thread, which never exercised checkpoint restore — deleting the
        resume mechanism left it green. This version shares ONE
        checkpointer and ONE thread_id across the pause and the resume,
        so the approval run starts from the persisted checkpoint state.
        """
        import uuid

        registry = _mock_registry()
        checkpointer = MemorySaver()
        publisher_calls: list[GraphState] = []

        # Phase 1: Auto-pause
        pause_decision = HumanCheckpointDecision(
            approved=False,
            auto_paused=True,
            timeout_tier=3,
            feedback=UserFeedback(
                free_text="Auto-paused",
                sentiment="reject",
                received_at=_T0,
            ),
            channel="email",
        )

        graph = _build_checkpoint_graph(
            pause_decision,
            registry,
            checkpointer=checkpointer,
            publisher_calls=publisher_calls,
        )
        state = _base_state()
        thread_id = str(uuid.uuid4())
        config = {"configurable": {"thread_id": thread_id}}

        # First invoke hits interrupt
        await graph.ainvoke(state, config)
        # Resume with auto-pause → graph terminates (routes to END)
        result1 = await graph.ainvoke(Command(resume=pause_decision), config)
        assert result1.get("human_approved") is not True
        assert result1.get("published") is not True
        assert len(publisher_calls) == 0
        # Feedback indicates auto-pause
        fb1 = result1.get("feedback_history", [])
        assert len(fb1) >= 1
        assert fb1[-1].sentiment == "reject"

        # Phase 2 (AT-057): user manually resumes and approves on the
        # SAME thread with the SAME checkpointer — the new turn starts
        # from the checkpointed phase-1 state (append-only reducers
        # concatenate; bare fields overwrite), not from scratch.
        approval_decision = HumanCheckpointDecision(
            approved=True,
            hmac_token=_valid_token(),
            channel="telegram",
        )
        graph2 = _build_checkpoint_graph(
            approval_decision,
            registry,
            checkpointer=checkpointer,
            publisher_calls=publisher_calls,
        )
        await graph2.ainvoke(state, config)
        result2 = await graph2.ainvoke(Command(resume=approval_decision), config)
        assert result2.get("human_approved") is True
        assert result2.get("published") is True
        assert len(publisher_calls) == 1
        # Same-thread lineage: phase-1 reject feedback is still present
        # in the resumed run's history (proves checkpoint restore).
        fb2 = result2.get("feedback_history", [])
        assert any(f.sentiment == "reject" for f in fb2)

    @pytest.mark.asyncio
    async def test_tg6_multiple_notifications_no_duplicates(self) -> None:
        """TG-6 (AT-058): Full flow with checkpoint replay → zero duplicates.

        Verifies that when the node re-executes after resume (LangGraph
        behavior), the ChannelRegistry's idempotency tracking prevents
        duplicate notification dispatches.
        """
        import uuid

        # Use a real ChannelRegistry with a counting adapter
        call_count = 0

        class CountingAdapter:
            adapter_name: str = "telegram"

            async def send(self, _payload: Any, **kw: Any) -> Any:
                nonlocal call_count
                call_count += 1
                from openxagent.models.tools import ToolEnvelope
                from openxagent.tools.notifications import NotificationReceipt

                return ToolEnvelope(
                    ok=True,
                    value=NotificationReceipt(channel="telegram"),
                    cost=CostBreakdown(llm_usd=0.0, total_usd=0.0),
                    latency_ms=50,
                    idempotency_key=kw.get("idempotency_key", ""),
                    tool_name="telegram",
                    tool_version="1.0",
                )

        registry = ChannelRegistry(
            channels=[("telegram", CountingAdapter())],  # type: ignore[list-item]
        )

        decision = HumanCheckpointDecision(
            approved=True,
            hmac_token=_valid_token(),
            channel="telegram",
        )

        publisher_calls: list[GraphState] = []
        graph = _build_checkpoint_graph(
            decision,
            registry,
            publisher_calls=publisher_calls,
        )
        state = _base_state()
        config = {"configurable": {"thread_id": str(uuid.uuid4())}}

        # First invoke hits interrupt
        await graph.ainvoke(state, config)
        first_count = call_count
        assert first_count >= 1  # Notification sent

        # Resume with approval
        result = await graph.ainvoke(Command(resume=decision), config)
        assert result.get("human_approved") is True
        assert result.get("published") is True
        assert len(publisher_calls) == 1

        # The adapter should have been called exactly once per
        # unique idempotency key (BR-11). With LangGraph re-execution,
        # the node runs twice but the registry deduplicates.
        assert call_count == first_count  # No additional calls

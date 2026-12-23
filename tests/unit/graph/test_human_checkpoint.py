"""Unit tests for Human Checkpoint node — SLA dispatch, feedback, approval, idempotency.

References:
    - PRD US-04 (Human Checkpoint)
    - Doc #4 F-08, BR-01, BR-13
    - Doc #7 §17
    - EC-08a, EC-08d, AC-08.1, AC-08.4
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from openxagent.graph.state import DEFAULT_ITERATION_COUNT, GraphState
from openxagent.models.base import CostBreakdown, TraceMetadata
from openxagent.models.critic import CriticOutput, RubricScore
from openxagent.models.safety import SafetyOutput
from openxagent.models.scout import TopicProposal
from openxagent.models.user import (
    HumanCheckpointDecision,
    TopicSelectionDecision,
    UserFeedback,
)
from openxagent.models.writer import (
    WriterOutput,
    XThreadAdaptation,
)

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

_T0 = datetime(2026, 5, 17, 10, 0, 0, tzinfo=UTC)
_TRACE = TraceMetadata.unset()


def _rubric_score(
    dimension: str = "engagement_potential",
    score: float = 80.0,
) -> RubricScore:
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
        rationale=f"Score rationale for {dimension}.",
    )


def _critic_output(overall_score: float = 75.0) -> CriticOutput:
    rubric = [
        _rubric_score(d, overall_score)
        for d in [
            "engagement_potential",
            "clarity_readability",
            "emotional_resonance",
            "trend_mood_alignment",
            "factual_accuracy",
            "platform_optimization",
            "visual_synergy",
        ]
    ]
    weighted_avg = sum(r.weight * r.score for r in rubric)
    return CriticOutput(
        iteration=0,
        overall_score=overall_score,
        weighted_average=weighted_avg,
        rubric=rubric,
        rubric_failures=[],
        revise_suggestions=["Improve."],
        factual_accuracy_pct=95.0,
        quality_band="amber",
        trace=_TRACE,
    )


def _writer_output(markdown: str = "# Test\n\nContent here.\n") -> WriterOutput:
    return WriterOutput(
        draft_markdown=markdown,
        x_thread=XThreadAdaptation(thread_posts=["Test post"]),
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


def _base_state(**overrides: Any) -> GraphState:
    """Build a GraphState ready for the human checkpoint."""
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
        "routing_decision": None,
        "iteration_count": dict(DEFAULT_ITERATION_COUNT),
    }
    state.update(overrides)  # type: ignore[typeddict-item]
    return state


def _valid_token(state: GraphState | None = None) -> str:
    """Compute the valid HMAC token for the given state's idempotency key.

    Mirrors the derivation in human_checkpoint (line 221-225):
    thread_id = user_demand[:50], iteration = sum(iteration_count values).
    Used by existing tests that exercise approval to satisfy E-2 HMAC
    verification without changing what they actually assert.
    """
    from openxagent.models.tools import make_idempotency_key
    from openxagent.tools.notifications import generate_hmac_token

    s = state if state is not None else _base_state()
    tid = s.get("thread_id")
    raw_demand = str(tid) if tid else (s.get("user_demand", "unknown") or "unknown")[:50]
    ic = s.get("iteration_count", {})
    iteration = sum(v for v in ic.values()) if ic else 0
    key = make_idempotency_key(raw_demand, "human", iteration)
    return generate_hmac_token(key, thread_id=raw_demand, decision="approve")


def _mock_registry(ok: bool = True) -> MagicMock:
    """Create a mock ChannelRegistry."""
    from openxagent.models.tools import ToolEnvelope
    from openxagent.tools.notifications import NotificationReceipt

    registry = MagicMock()
    envelope: ToolEnvelope[NotificationReceipt] = ToolEnvelope(
        ok=ok,
        value=NotificationReceipt(channel="telegram") if ok else None,
        cost=CostBreakdown(llm_usd=0.0, total_usd=0.0),
        latency_ms=50,
        idempotency_key="key",
        tool_name="telegram",
        tool_version="1.0",
    )
    registry.dispatch = AsyncMock(return_value=envelope)
    return registry


# ===================================================================
# Test 19: Checkpoint dispatches notification within SLA
# ===================================================================


class TestHumanCheckpointNode:
    """Unit tests for the human_checkpoint node function."""

    @pytest.mark.asyncio
    async def test_dispatches_notification_within_sla(self) -> None:
        """Test 19: Notification sent within 30 s (virtual clock)."""
        from openxagent.graph.interrupts import human_checkpoint

        state = _base_state()
        registry = _mock_registry()

        times = iter([_T0, _T0])

        def now_fn() -> datetime:
            return next(times)

        with patch(
            "openxagent.graph.interrupts.interrupt",
            return_value=HumanCheckpointDecision(
                approved=True,
                hmac_token=_valid_token(),
                channel="telegram",
            ),
        ):
            result = await human_checkpoint(
                state,
                channel_registry=registry,
                now_fn=now_fn,
            )

        # Notification was dispatched
        registry.dispatch.assert_called_once()
        # Result contains human_approved=True
        assert result.get("human_approved") is True

    @pytest.mark.asyncio
    async def test_appends_feedback_on_approval(self) -> None:
        """Test 20: feedback_history gets UserFeedback(sentiment='approve')."""
        from openxagent.graph.interrupts import human_checkpoint

        state = _base_state()
        registry = _mock_registry()

        with patch(
            "openxagent.graph.interrupts.interrupt",
            return_value=HumanCheckpointDecision(
                approved=True,
                hmac_token=_valid_token(),
                channel="telegram",
            ),
        ):
            result = await human_checkpoint(
                state,
                channel_registry=registry,
                now_fn=lambda: _T0,
            )

        feedback = result.get("feedback_history", [])
        assert len(feedback) >= 1
        # The last entry should be an approval
        assert feedback[-1].sentiment == "approve"

    @pytest.mark.asyncio
    async def test_writes_last_notified_draft_hash_for_checkpoint(
        self,
    ) -> None:
        """E-1 (TASK-027 expanded scope): human_checkpoint must write
        ``_last_notified_draft_hash`` back into its return delta so the
        checkpointer persists it. Without this, EC-08a stale-draft
        detection is a no-op across interrupt cycles (the key is read
        on line 214 but never written — a ghost-key bug).

        Source: TASK-023 L-01 carry-over, now unblocked by TASK-027's
        SqliteSaver checkpoint persistence.
        """
        from openxagent.graph.interrupts import human_checkpoint

        state = _base_state()
        state["current_draft"] = _writer_output(markdown="# Fresh draft\n")
        registry = _mock_registry()

        with patch(
            "openxagent.graph.interrupts.interrupt",
            return_value=HumanCheckpointDecision(
                approved=True,
                hmac_token=_valid_token(),
                channel="telegram",
            ),
        ):
            result = await human_checkpoint(
                state,
                channel_registry=registry,
                now_fn=lambda: _T0,
            )

        hash_msg = "human_checkpoint must write declared channel last_notified_draft_hash"
        assert "last_notified_draft_hash" in result, hash_msg
        written_hash = result["last_notified_draft_hash"]
        assert written_hash, "hash must be non-empty for a non-empty draft"
        from openxagent.graph.interrupts import _compute_draft_hash

        assert state["current_draft"] is not None
        expected = _compute_draft_hash(state["current_draft"].draft_markdown)
        assert written_hash == expected, f"wrote {written_hash!r} but expected {expected!r}"

    @pytest.mark.asyncio
    async def test_appends_feedback_on_revision(self) -> None:
        """Test 21: feedback_history gets UserFeedback(sentiment='revise')."""
        from openxagent.graph.interrupts import human_checkpoint

        state = _base_state()
        registry = _mock_registry()

        with patch(
            "openxagent.graph.interrupts.interrupt",
            return_value=HumanCheckpointDecision(
                approved=False,
                feedback=UserFeedback(
                    free_text="Fix the intro",
                    sentiment="revise",
                    received_at=_T0,
                ),
                channel="telegram",
            ),
        ):
            result = await human_checkpoint(
                state,
                channel_registry=registry,
                now_fn=lambda: _T0,
            )

        feedback = result.get("feedback_history", [])
        assert len(feedback) >= 1
        assert feedback[-1].sentiment == "revise"
        assert feedback[-1].free_text == "Fix the intro"
        # human_approved should NOT be True on revision
        assert result.get("human_approved") is not True

    @pytest.mark.asyncio
    async def test_no_auto_publish_on_timeout(self) -> None:
        """Test 22: 120-min timeout → auto_pause, never routes to publisher."""
        from openxagent.graph.interrupts import human_checkpoint

        state = _base_state()
        registry = _mock_registry()

        # Simulate 120 min timeout by setting escalation tier 3
        with patch(
            "openxagent.graph.interrupts.interrupt",
            return_value=HumanCheckpointDecision(
                approved=False,
                auto_paused=True,
                timeout_tier=3,
                feedback=UserFeedback(
                    free_text="Auto-paused after 120 min timeout",
                    sentiment="reject",
                    received_at=_T0,
                ),
                channel="email",
            ),
        ):
            result = await human_checkpoint(
                state,
                channel_registry=registry,
                now_fn=lambda: _T0 + timedelta(minutes=120),
            )

        # Must NOT set human_approved = True (BR-01)
        assert result.get("human_approved") is not True
        # Must have feedback indicating the pause
        feedback = result.get("feedback_history", [])
        assert len(feedback) >= 1

    @pytest.mark.asyncio
    async def test_x_auto_pause_never_approves(self) -> None:
        """X draft + timeout tier 3 → auto-pause, never auto-approves."""
        from openxagent.graph.interrupts import human_checkpoint
        from openxagent.models.routing import RoutingDecision

        state = _base_state()
        state["routing_decision"] = RoutingDecision(
            next_node="human",
            reason="x review required",
            max_iterations_remaining=45,
        )
        registry = _mock_registry()

        with patch(
            "openxagent.graph.interrupts.interrupt",
            return_value=HumanCheckpointDecision(
                approved=False,
                auto_paused=True,
                timeout_tier=3,
                feedback=UserFeedback(
                    free_text="X draft auto-paused",
                    sentiment="reject",
                    received_at=_T0,
                ),
                channel="email",
            ),
        ):
            result = await human_checkpoint(
                state,
                channel_registry=registry,
                now_fn=lambda: _T0 + timedelta(minutes=120),
                platform="x",
            )

        assert result.get("human_approved") is False
        assert result.get("revision_requested") is False

    @pytest.mark.asyncio
    async def test_idempotency_no_duplicate(self) -> None:
        """Test 24: Re-invoke with same state → notification sent only once."""
        from openxagent.graph.interrupts import human_checkpoint
        from openxagent.tools.notifications import ChannelRegistry, NotificationPayload

        # Use a real adapter mock with call counting
        call_count = 0

        class CountingAdapter:
            adapter_name: str = "telegram"

            async def send(self, _payload: NotificationPayload, **kw: Any) -> Any:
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

        state = _base_state()

        decision = HumanCheckpointDecision(
            approved=True,
            hmac_token=_valid_token(),
            channel="telegram",
        )

        with patch(
            "openxagent.graph.interrupts.interrupt",
            return_value=decision,
        ):
            await human_checkpoint(
                state,
                channel_registry=registry,
                now_fn=lambda: _T0,
                idempotency_key="thread-1:human:0",
            )

        # Second invocation with same key
        with patch(
            "openxagent.graph.interrupts.interrupt",
            return_value=decision,
        ):
            await human_checkpoint(
                state,
                channel_registry=registry,
                now_fn=lambda: _T0,
                idempotency_key="thread-1:human:0",
            )

        # Adapter should have been called only once (BR-11)
        assert call_count == 1

    @pytest.mark.asyncio
    async def test_stale_draft_rejected(self) -> None:
        """Test 25: Hash mismatch on approval → reject, ask refresh."""
        from openxagent.graph.interrupts import human_checkpoint

        state = _base_state()
        # Set the declared draft hash tracker
        state["last_notified_draft_hash"] = "sha256:original"
        # Now the draft has been modified
        state["current_draft"] = _writer_output(markdown="# Modified draft\n")
        registry = _mock_registry()

        with patch(
            "openxagent.graph.interrupts.interrupt",
            return_value=HumanCheckpointDecision(
                approved=True,
                hmac_token=_valid_token(),
                channel="telegram",
            ),
        ):
            result = await human_checkpoint(
                state,
                channel_registry=registry,
                now_fn=lambda: _T0,
            )

        # Stale approval should be rejected
        # The result should indicate the approval was not honored
        feedback = result.get("feedback_history", [])
        assert len(feedback) >= 1, "Expected stale-draft feedback but got none"
        assert any(
            "stale" in fb.free_text.lower() or "hash" in fb.free_text.lower() for fb in feedback
        )

    @pytest.mark.asyncio
    async def test_approval_and_change_treated_as_change(self) -> None:
        """Test 26: approval + feedback → treated as change (EC-08d).

        EC-08d requires that approved=True WITH feedback is treated as a
        change request, not an approval. The code branch at
        interrupts.py:96 checks ``decision.approved and
        decision.feedback is not None``.
        """
        from openxagent.graph.interrupts import human_checkpoint

        state = _base_state()
        registry = _mock_registry()

        # User sends both approval AND feedback — exercises EC-08d branch
        with patch(
            "openxagent.graph.interrupts.interrupt",
            return_value=HumanCheckpointDecision(
                approved=True,
                feedback=UserFeedback(
                    free_text="Approve but fix the title",
                    sentiment="revise",
                    received_at=_T0,
                ),
                hmac_token=_valid_token(),
                channel="telegram",
            ),
        ):
            result = await human_checkpoint(
                state,
                channel_registry=registry,
                now_fn=lambda: _T0,
            )

        # Should NOT auto-approve when feedback is also provided (EC-08d)
        assert result.get("human_approved") is None
        feedback = result.get("feedback_history", [])
        assert len(feedback) >= 1
        assert feedback[-1].sentiment == "revise"
        assert feedback[-1].free_text == "Approve but fix the title"


class TestCriticTargetScale:
    """Verify _get_critic_target returns the unified 0-100 quality target (85.0)."""

    def test_critic_target_scaled_to_hundred(self) -> None:
        from openxagent.graph.interrupts import _DEFAULT_CRITIC_QUALITY_MIN, _get_critic_target

        result = _get_critic_target()
        assert result == _DEFAULT_CRITIC_QUALITY_MIN
        assert result == pytest.approx(85.0)

    def test_critic_target_notification_body_scaled(self) -> None:
        from openxagent.graph.interrupts import _build_payload

        state = _base_state()
        payload = _build_payload(state, "# Test draft", "sha256:abc", "t:human:0", "x")
        assert payload.critic_target == pytest.approx(85.0)
        assert payload.platform == "x"

    def test_build_payload_emits_hmac_signed_approve_and_reject_urls(self) -> None:
        """Wave 2B: approve_url and reject_url include valid &token=<hmac> signatures."""
        from urllib.parse import parse_qs, urlparse

        from openxagent.graph.interrupts import _build_payload
        from openxagent.tools.notifications import verify_hmac_token

        state = _base_state(thread_id="camp-hmac-99")
        idem_key = "camp-hmac-99:human:0"
        payload = _build_payload(state, "# Launch thread", "sha256:def", idem_key, "x")

        tokens_by_action: dict[str, str] = {}
        for url, expected_action in (
            (payload.approve_url, "approve"),
            (payload.reject_url, "reject"),
        ):
            parsed = urlparse(url)
            assert parsed.path == f"/api/campaigns/camp-hmac-99/{expected_action}"
            qs = parse_qs(parsed.query)
            assert qs["key"] == [idem_key]
            assert "token" in qs and len(qs["token"][0]) >= 16
            tok = qs["token"][0]
            tokens_by_action[expected_action] = tok
            assert (
                verify_hmac_token(
                    idem_key,
                    tok,
                    thread_id="camp-hmac-99",
                    decision=expected_action,
                )
                is True
            )
        # Decision-bound tokens are distinct so reject can never replay on approve
        assert tokens_by_action["approve"] != tokens_by_action["reject"]
        assert (
            verify_hmac_token(
                idem_key,
                tokens_by_action["reject"],
                thread_id="camp-hmac-99",
                decision="approve",
            )
            is False
        )


class TestHumanCheckpointHmacVerification:
    """E-2 (TASK-027 expanded scope): the resume payload must carry an
    HMAC token that ``human_checkpoint`` verifies against the
    idempotency key before honouring the decision (AC-08.5).

    Source: TASK-023 M-01 carry-over (generate_hmac_token existed but no
    verification); unblocked by TASK-027's Command(resume=...) round-trip
    through the persisted checkpoint.
    """

    @pytest.mark.asyncio
    async def test_valid_hmac_token_accepted(self) -> None:
        """A resume decision with a valid HMAC token is honoured."""
        from openxagent.graph.interrupts import human_checkpoint
        from openxagent.tools.notifications import generate_hmac_token

        state = _base_state()
        state["current_draft"] = _writer_output(markdown="# Draft\n")
        registry = _mock_registry()

        # The idempotency key is deterministic from state; compute the
        # matching token the way a real callback handler would.
        # We let human_checkpoint compute its own key, so we sign the
        # same key here. To keep the test deterministic, set a fixed
        # iteration_count so make_idempotency_key is stable.
        from openxagent.models.tools import make_idempotency_key

        raw_demand = state.get("user_demand", "unknown") or "unknown"
        expected_key = make_idempotency_key(raw_demand[:50], "human", 0)
        token = generate_hmac_token(
            expected_key,
            thread_id=raw_demand[:50],
            decision="approve",
        )

        with patch(
            "openxagent.graph.interrupts.interrupt",
            return_value=HumanCheckpointDecision(
                approved=True,
                channel="telegram",
                hmac_token=token,
            ),
        ):
            result = await human_checkpoint(
                state,
                channel_registry=registry,
                now_fn=lambda: _T0,
            )

        hmac_ok_msg = "valid HMAC token must allow the decision through"
        assert result.get("human_approved") is True, hmac_ok_msg

    @pytest.mark.asyncio
    async def test_invalid_hmac_token_rejected(self) -> None:
        """A resume decision with a tampered/invalid HMAC token is
        rejected — human_approved must NOT be set True."""
        from openxagent.graph.interrupts import human_checkpoint

        state = _base_state()
        state["current_draft"] = _writer_output(markdown="# Draft\n")
        registry = _mock_registry()

        with patch(
            "openxagent.graph.interrupts.interrupt",
            return_value=HumanCheckpointDecision(
                approved=True,
                channel="telegram",
                hmac_token="tampered-token-not-valid",  # noqa: S106
            ),
        ):
            result = await human_checkpoint(
                state,
                channel_registry=registry,
                now_fn=lambda: _T0,
            )

        hmac_bad_msg = "invalid HMAC token must block approval (AC-08.5 tamper-resistance)"
        assert result.get("human_approved") is not True, hmac_bad_msg

    @pytest.mark.asyncio
    async def test_missing_hmac_token_rejected(self) -> None:
        """A resume decision with NO token is rejected (tamper resistance)."""
        from openxagent.graph.interrupts import human_checkpoint

        state = _base_state()
        state["current_draft"] = _writer_output(markdown="# Draft\n")
        registry = _mock_registry()

        with patch(
            "openxagent.graph.interrupts.interrupt",
            return_value=HumanCheckpointDecision(
                approved=True,
                channel="telegram",
                # hmac_token intentionally omitted
            ),
        ):
            result = await human_checkpoint(
                state,
                channel_registry=registry,
                now_fn=lambda: _T0,
            )

        assert result.get("human_approved") is not True, "missing HMAC token must block approval"

    @pytest.mark.asyncio
    async def test_interrupt_exposes_kind_and_thread_id_key_and_applies_edited_posts(
        self,
    ) -> None:
        """Audit C-08: interrupt exposes kind+idempotency_key and applies inline edited_posts."""
        from openxagent.graph.interrupts import human_checkpoint

        state = _base_state(thread_id="camp-123")
        captured: dict[str, Any] = {}

        def _fake_interrupt(value: Any) -> HumanCheckpointDecision:
            captured["value"] = value
            return HumanCheckpointDecision(
                approved=True,
                hmac_token=_valid_token(state),
                edited_posts=["Inline hook 1/2", "Inline takeaway 2/2"],
                channel="ui",
            )

        with patch("openxagent.graph.interrupts.interrupt", side_effect=_fake_interrupt):
            result = await human_checkpoint(state, now_fn=lambda: _T0)

        assert captured["value"]["kind"] == "human_review"
        assert captured["value"]["idempotency_key"] == "camp-123:human:0"
        assert result["human_approved"] is True
        assert result["edited_thread_posts"] == ["Inline hook 1/2", "Inline takeaway 2/2"]
        assert result["current_draft"].x_thread.thread_posts == [
            "Inline hook 1/2",
            "Inline takeaway 2/2",
        ]


class TestTopicCheckpointNode:
    """Verify topic_checkpoint exposes alternatives and applies TopicSelectionDecision."""

    @pytest.mark.asyncio
    async def test_topic_checkpoint_selects_and_refines_angle(self) -> None:
        from openxagent.graph.interrupts import topic_checkpoint
        from openxagent.models.base import Citation

        cit = Citation(url="https://x.com/test", title="X signal")
        alt0 = TopicProposal(
            title="Angle 0",
            angle="First take",
            target_platform="x",
            rationale="Solid",
            virality_score=0.7,
            mood_alignment=0.5,
            projected_engagement=500.0,
            citations=[cit],
        )
        alt1 = TopicProposal(
            title="Angle 1",
            angle="Contrarian take",
            target_platform="x",
            rationale="Higher shareability",
            virality_score=0.9,
            mood_alignment=0.8,
            projected_engagement=1500.0,
            citations=[cit],
        )
        state = _base_state(
            thread_id="camp-topic-1",
            topic_proposal=alt0,
            topic_alternatives=[alt0, alt1],
        )
        captured: dict[str, Any] = {}

        def _fake_interrupt(value: Any) -> TopicSelectionDecision:
            captured["value"] = value
            return TopicSelectionDecision(
                selected_index=1,
                custom_title="Sharper Contrarian Title",
            )

        with patch("openxagent.graph.interrupts.interrupt", side_effect=_fake_interrupt):
            result = await topic_checkpoint(state)

        assert captured["value"]["kind"] == "topic_selection"
        assert captured["value"]["idempotency_key"] == "camp-topic-1:topic_checkpoint:0"
        assert len(captured["value"]["alternatives"]) == 2
        assert result["topic_confirmed"] is True
        assert result["selected_topic_index"] == 1
        assert result["topic_proposal"].title == "Sharper Contrarian Title"
        assert result["topic_proposal"].angle == "Contrarian take"

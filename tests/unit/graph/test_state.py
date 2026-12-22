"""Tests for GraphState TypedDict, reducers, EphemeralState, and merge_state.

References:
    - HLD §6.1 (GraphState verbatim from PRD)
    - HLD §4.3 (agent access matrix)
    - Doc #7 §5 (GraphState frozen anchor — Annotated reducers)
    - BR-02 (single-writer guard for iteration_count, routing_decision)
    - BR-15 (append-only reducers for messages, critic_history, feedback_history)
    - CT-graphstate-001 (byte-for-byte parity with Doc #7 §5)
"""

from __future__ import annotations

from datetime import UTC, datetime
import operator
from typing import Annotated, get_args, get_type_hints
from uuid import UUID, uuid4

from langchain_core.messages import AIMessage, HumanMessage
from langgraph.graph.message import add_messages
import pytest

from pred17ator.graph.reducers import REDUCERS
from pred17ator.graph.state import EphemeralState, GraphState, merge_state
from pred17ator.models.base import (
    _ITERATION_KEY_VALUES,
    Citation,
    CostBreakdown,
    TraceMetadata,
)
from pred17ator.models.critic import CriticOutput, RubricScore
from pred17ator.models.research import ResearchBrief, ResearchClaim
from pred17ator.models.routing import RoutingDecision
from pred17ator.models.safety import SafetyOutput
from pred17ator.models.scout import TopicProposal
from pred17ator.models.user import UserFeedback
from pred17ator.models.visual import VisualAsset, VisualOutput
from pred17ator.models.writer import (
    WriterOutput,
    XThreadAdaptation,
)

# ---------------------------------------------------------------------------
# Helpers — fixture factories
# ---------------------------------------------------------------------------


def _trace(node_name: str = "test") -> TraceMetadata:
    """Minimal valid TraceMetadata for use in test fixtures."""
    return TraceMetadata(
        run_id=UUID("00000000-0000-0000-0000-000000000001"),
        node_name=node_name,
        iteration=0,
        cost=CostBreakdown(llm_usd=0.01, total_usd=0.01),
        latency_ms=100,
    )


def _make_routing_decision(**overrides: object) -> RoutingDecision:
    """Build a valid RoutingDecision with sensible defaults."""
    defaults: dict[str, object] = {
        "next_node": "writer",
        "reason": "Test routing decision",
        "max_iterations_remaining": 10,
        "cost_so_far_usd": 0.5,
        "cost_cap_usd": 5.0,
    }
    defaults.update(overrides)
    return RoutingDecision(**defaults)


def _make_rubric_score(
    dimension: str = "engagement_potential",
    weight: float = 0.25,
    score: float = 80.0,
) -> RubricScore:
    """Build a valid RubricScore with sensible defaults."""
    return RubricScore(
        dimension=dimension,
        weight=weight,
        score=score,
        rationale="Test rationale for the dimension score.",
    )


def _make_critic_output(**overrides: object) -> CriticOutput:
    """Build a valid CriticOutput with a full 7-dimension rubric."""
    rubric = [
        _make_rubric_score("engagement_potential", 0.25, 80.0),
        _make_rubric_score("clarity_readability", 0.20, 75.0),
        _make_rubric_score("emotional_resonance", 0.20, 70.0),
        _make_rubric_score("trend_mood_alignment", 0.15, 65.0),
        _make_rubric_score("factual_accuracy", 0.10, 90.0),
        _make_rubric_score("platform_optimization", 0.05, 85.0),
        _make_rubric_score("visual_synergy", 0.05, 60.0),
    ]
    weighted_avg = sum(r.weight * r.score for r in rubric)
    overall = sum(r.score for r in rubric) / len(rubric)
    defaults: dict[str, object] = {
        "iteration": 0,
        "overall_score": overall,
        "rubric": rubric,
        "weighted_average": weighted_avg,
        "factual_accuracy_pct": 95.0,
        "quality_band": "amber",
        "trace": _trace("critic"),
    }
    defaults.update(overrides)
    return CriticOutput(**defaults)


def _make_writer_output(**overrides: object) -> WriterOutput:
    """Build a valid WriterOutput with sensible defaults."""
    defaults: dict[str, object] = {
        "draft_markdown": "# Test Article\n\nThis is a test article.",
        "x_thread": XThreadAdaptation(
            thread_posts=["Test post"],
        ),
        "confidence_score": 0.85,
        "sources": ["https://example.com"],
        "trace": _trace("writer"),
    }
    defaults.update(overrides)
    return WriterOutput(**defaults)


def _make_feedback(**overrides: object) -> UserFeedback:
    """Build a valid UserFeedback with sensible defaults."""
    defaults: dict[str, object] = {
        "free_text": "Looks good, minor tweaks needed.",
        "sentiment": "revise",
        "received_at": datetime.now(UTC),
    }
    defaults.update(overrides)
    return UserFeedback(**defaults)


def _make_topic_proposal(**overrides: object) -> TopicProposal:
    """Build a valid TopicProposal with sensible defaults."""
    defaults: dict[str, object] = {
        "title": "Test Topic",
        "angle": "Test angle for the topic proposal.",
        "target_platform": "x",
        "rationale": "Test rationale for why this topic matters.",
        "virality_score": 0.7,
        "mood_alignment": 0.5,
        "projected_engagement": 1000.0,
        "citations": [
            Citation(
                url="https://example.com",
                title="Test Source",
                accessed_at=datetime.now(UTC),
                snippet="A test snippet.",
                source_type="web",
            ),
        ],
        "trace": _trace("topic"),
    }
    defaults.update(overrides)
    return TopicProposal(**defaults)


def _default_iteration_count() -> dict[str, int]:
    """Return the default zeroed iteration_count with all IterationKey keys."""
    return {
        "editor_critic": 0,
        "researcher": 0,
        "human_editor": 0,
        "safety": 0,
    }


# ===================================================================
# A. GraphState TypedDict structure
# ===================================================================


class TestGraphStateStructure:
    """Verify all 11 fields are defined on GraphState TypedDict."""

    def test_field_messages_exists(self) -> None:
        """messages field must be present on GraphState."""
        assert "messages" in GraphState.__annotations__

    def test_field_user_demand_exists(self) -> None:
        """user_demand field must be present on GraphState."""
        assert "user_demand" in GraphState.__annotations__

    def test_field_topic_proposal_exists(self) -> None:
        """topic_proposal field must be present on GraphState."""
        assert "topic_proposal" in GraphState.__annotations__

    def test_field_research_brief_exists(self) -> None:
        """research_brief field must be present on GraphState."""
        assert "research_brief" in GraphState.__annotations__

    def test_field_current_draft_exists(self) -> None:
        """current_draft field must be present on GraphState."""
        assert "current_draft" in GraphState.__annotations__

    def test_field_visual_assets_exists(self) -> None:
        """visual_assets field must be present on GraphState."""
        assert "visual_assets" in GraphState.__annotations__

    def test_field_safety_report_exists(self) -> None:
        """safety_report field must be present on GraphState."""
        assert "safety_report" in GraphState.__annotations__

    def test_field_routing_decision_exists(self) -> None:
        """routing_decision field must be present on GraphState."""
        assert "routing_decision" in GraphState.__annotations__

    def test_field_critic_history_exists(self) -> None:
        """critic_history field must be present on GraphState."""
        assert "critic_history" in GraphState.__annotations__

    def test_field_feedback_history_exists(self) -> None:
        """feedback_history field must be present on GraphState."""
        assert "feedback_history" in GraphState.__annotations__

    def test_field_iteration_count_exists(self) -> None:
        """iteration_count field must be present on GraphState."""
        assert "iteration_count" in GraphState.__annotations__

    def test_field_draft_history_exists(self) -> None:
        """draft_history field must be present on GraphState."""
        assert "draft_history" in GraphState.__annotations__

    def test_total_fields_is_38(self) -> None:
        """GraphState declares all 38 X-studio checkpointed channels (zero ghost keys)."""
        assert len(GraphState.__annotations__) == 38
        for required_channel in (
            "thread_id",
            "post_mode",
            "llm_provider",
            "reasoning_model",
            "image_model",
            "video_model",
            "thinking_level",
            "topic_alternatives",
            "selected_topic_index",
            "topic_confirmed",
            "pause_for_topic_selection",
            "edited_thread_posts",
            "visual_references",
            "visual_attempted",
            "generate_images",
            "generate_video",
            "image_count",
            "safety_agent_enabled",
            "revision_requested",
            "last_notified_draft_hash",
            "dry_run",
            "analytics_report",
        ):
            assert required_channel in GraphState.__annotations__

    def test_empty_dict_is_valid_state(self) -> None:
        """Initial empty state {} is valid (total=False TypedDict).

        total=False means no keys are required — the dict can be truly
        empty with zero fields populated.
        """
        state: GraphState = {}
        assert len(state) == 0

    def test_each_field_accepts_none(self) -> None:
        """All fields should accept None (total=False semantics)."""
        state: GraphState = {
            "messages": None,  # type: ignore[typeddict-item]
            "user_demand": None,
            "topic_proposal": None,
            "research_brief": None,
            "current_draft": None,
            "visual_assets": None,
            "safety_report": None,
            "human_approved": None,
            "published": None,
            "critic_history": None,  # type: ignore[typeddict-item]
            "feedback_history": None,  # type: ignore[typeddict-item]
            "routing_decision": None,
            "iteration_count": None,  # type: ignore[typeddict-item]
        }
        assert state["user_demand"] is None
        assert state["topic_proposal"] is None

    def test_reducers_dict_covers_all_fields(self) -> None:
        """REDUCERS dict must have an entry for every GraphState field."""
        state_fields = set(GraphState.__annotations__.keys())
        reducer_fields = set(REDUCERS.keys())
        assert reducer_fields == state_fields, (
            f"Missing REDUCERS entries: {state_fields - reducer_fields}. "
            f"Extra REDUCERS entries: {reducer_fields - state_fields}."
        )


# ===================================================================
# B. Reducer: messages append via add_messages
# ===================================================================


class TestMessagesReducer:
    """Verify add_messages reducer semantics for the messages field."""

    def test_append_to_empty_messages(self) -> None:
        """Appending a BaseMessage to an empty list produces a single-item list."""
        reducer = REDUCERS["messages"]
        msg = HumanMessage(content="Hello")
        result = reducer([], [msg])
        assert len(result) == 1
        assert result[0].content == "Hello"

    def test_append_multiple_messages(self) -> None:
        """Appending multiple messages extends the list."""
        reducer = REDUCERS["messages"]
        existing = [HumanMessage(content="Hi")]
        new = [AIMessage(content="Hello"), HumanMessage(content="How are you?")]
        result = reducer(existing, new)
        assert len(result) == 3

    def test_deduplication_by_message_id(self) -> None:
        """add_messages overwrites existing messages with the same ID."""
        reducer = REDUCERS["messages"]
        msg_id = "msg-001"
        original = HumanMessage(content="Original", id=msg_id)
        updated = HumanMessage(content="Updated", id=msg_id)
        result = reducer([original], [updated])
        assert len(result) == 1
        assert result[0].content == "Updated"

    def test_non_basemessage_rejected(self) -> None:
        """add_messages raises TypeError for non-BaseMessage items."""
        reducer = REDUCERS["messages"]
        with pytest.raises((TypeError, AttributeError)):
            reducer([], "not a list of messages")

    def test_none_left_hand_side(self) -> None:
        """add_messages handles None on left side (initial empty state)."""
        reducer = REDUCERS["messages"]
        msg = HumanMessage(content="First message")
        result = reducer(None, [msg])
        assert len(result) == 1


# ===================================================================
# C. Reducer: critic_history append via operator.add
# ===================================================================


class TestCriticHistoryReducer:
    """Verify operator.add reducer semantics for critic_history."""

    def test_append_to_empty_history(self) -> None:
        """Appending a CriticOutput to empty history produces a list with it."""
        reducer = REDUCERS["critic_history"]
        critic = _make_critic_output()
        result = reducer([], [critic])
        assert len(result) == 1

    def test_append_multiple_concatenates(self) -> None:
        """Appending multiple CriticOutputs concatenates the lists."""
        reducer = REDUCERS["critic_history"]
        c1 = _make_critic_output()
        c2 = _make_critic_output()
        result = reducer([c1], [c2])
        assert len(result) == 2

    def test_empty_append_is_noop(self) -> None:
        """Appending an empty list is a no-op (identity)."""
        reducer = REDUCERS["critic_history"]
        c1 = _make_critic_output()
        result = reducer([c1], [])
        assert len(result) == 1

    def test_both_empty_produces_empty(self) -> None:
        """Empty + empty = empty (identity for both sides)."""
        reducer = REDUCERS["critic_history"]
        result = reducer([], [])
        assert result == []


# ===================================================================
# D. Reducer: feedback_history append via operator.add
# ===================================================================


class TestFeedbackHistoryReducer:
    """Verify operator.add reducer semantics for feedback_history."""

    def test_append_to_empty_history(self) -> None:
        """Appending a UserFeedback to empty history produces a list."""
        reducer = REDUCERS["feedback_history"]
        fb = _make_feedback()
        result = reducer([], [fb])
        assert len(result) == 1

    def test_append_multiple_concatenates(self) -> None:
        """Appending multiple UserFeedbacks concatenates the lists."""
        reducer = REDUCERS["feedback_history"]
        fb1 = _make_feedback()
        fb2 = _make_feedback(free_text="Second feedback")
        result = reducer([fb1], [fb2])
        assert len(result) == 2

    def test_empty_append_is_noop(self) -> None:
        """Appending an empty list is a no-op."""
        reducer = REDUCERS["feedback_history"]
        fb1 = _make_feedback()
        result = reducer([fb1], [])
        assert len(result) == 1

    def test_both_empty_produces_empty(self) -> None:
        """Empty + empty = empty."""
        reducer = REDUCERS["feedback_history"]
        result = reducer([], [])
        assert result == []


# ===================================================================
# D2. Reducer: draft_history append via operator.add (TASK-022)
# ===================================================================


class TestDraftHistoryReducer:
    """Verify operator.add reducer semantics for draft_history."""

    def test_append_to_empty_history(self) -> None:
        """Appending a WriterOutput to empty history produces a list."""
        reducer = REDUCERS["draft_history"]
        draft = _make_writer_output()
        result = reducer([], [draft])
        assert len(result) == 1

    def test_append_multiple_concatenates(self) -> None:
        """Appending multiple WriterOutputs concatenates the lists."""
        reducer = REDUCERS["draft_history"]
        d1 = _make_writer_output(draft_markdown="# Draft 1")
        d2 = _make_writer_output(draft_markdown="# Draft 2")
        result = reducer([d1], [d2])
        assert len(result) == 2

    def test_empty_append_is_noop(self) -> None:
        """Appending an empty list is a no-op."""
        reducer = REDUCERS["draft_history"]
        d1 = _make_writer_output()
        result = reducer([d1], [])
        assert len(result) == 1

    def test_both_empty_produces_empty(self) -> None:
        """Empty + empty = empty."""
        reducer = REDUCERS["draft_history"]
        result = reducer([], [])
        assert result == []

    def test_merge_state_draft_history(self) -> None:
        """merge_state concatenates draft_history entries."""
        d1 = _make_writer_output(draft_markdown="# Draft 1")
        d2 = _make_writer_output(draft_markdown="# Draft 2")
        prev: GraphState = {"draft_history": [d1]}
        result = merge_state(
            prev,
            {"draft_history": [d2]},
            caller="editor",
        )
        assert len(result["draft_history"]) == 2
        assert result["draft_history"][0] is d1
        assert result["draft_history"][1] is d2


# ===================================================================
# E. Reducer: overwrite semantics
# ===================================================================


class TestOverwriteSemantics:
    """Verify overwrite semantics for non-append fields."""

    def test_current_draft_overwrite(self) -> None:
        """Overwriting current_draft replaces the previous value."""
        draft1 = _make_writer_output(draft_markdown="# Draft 1")
        draft2 = _make_writer_output(draft_markdown="# Draft 2")
        reducer = REDUCERS["current_draft"]
        result = reducer(draft1, draft2)
        assert result == draft2

    def test_routing_decision_overwrite(self) -> None:
        """Overwriting routing_decision replaces the previous value."""
        rd1 = _make_routing_decision(next_node="writer")
        rd2 = _make_routing_decision(next_node="critic")
        reducer = REDUCERS["routing_decision"]
        result = reducer(rd1, rd2)
        assert result == rd2

    def test_iteration_count_overwrite(self) -> None:
        """Overwriting iteration_count replaces the previous value."""
        ic1 = {"editor_critic": 0, "researcher": 0, "human_editor": 0, "safety": 0}
        ic2 = {"editor_critic": 1, "researcher": 0, "human_editor": 0, "safety": 0}
        reducer = REDUCERS["iteration_count"]
        result = reducer(ic1, ic2)
        assert result == ic2

    def test_topic_proposal_overwrite(self) -> None:
        """Overwriting topic_proposal replaces the previous value."""
        tp1 = _make_topic_proposal(title="Topic A")
        tp2 = _make_topic_proposal(title="Topic B")
        reducer = REDUCERS["topic_proposal"]
        result = reducer(tp1, tp2)
        assert result == tp2

    def test_user_demand_overwrite(self) -> None:
        """Overwriting user_demand replaces the previous value."""
        reducer = REDUCERS["user_demand"]
        result = reducer("old demand", "new demand")
        assert result == "new demand"

    def test_research_brief_overwrite(self) -> None:
        """Overwriting research_brief replaces the previous value."""
        rb1 = ResearchBrief(
            topic_id=UUID(int=1),
            summary="Brief 1",
            key_facts=[
                ResearchClaim(
                    claim=f"Claim {i}",
                    citations=[
                        Citation(
                            url="https://example.com",
                            title="Source",
                            accessed_at=datetime.now(UTC),
                            snippet="A snippet.",
                            source_type="web",
                        ),
                    ],
                    confidence=0.9,
                )
                for i in range(3)
            ],
            trace=_trace("researcher"),
        )
        rb2 = ResearchBrief(
            topic_id=UUID(int=2),
            summary="Brief 2",
            key_facts=[
                ResearchClaim(
                    claim=f"Fact {i}",
                    citations=[
                        Citation(
                            url="https://example.com",
                            title="Source",
                            accessed_at=datetime.now(UTC),
                            snippet="A snippet.",
                            source_type="web",
                        ),
                    ],
                    confidence=0.8,
                )
                for i in range(3)
            ],
            trace=_trace("researcher"),
        )
        reducer = REDUCERS["research_brief"]
        result = reducer(rb1, rb2)
        assert result == rb2

    def test_visual_assets_overwrite(self) -> None:
        """Overwriting visual_assets replaces the previous value."""
        asset = VisualAsset(
            asset_id=uuid4(),
            kind="image",
            uri="https://example.com/img.png",
            mime_type="image/png",
            width_px=1024,
            height_px=768,
            prompt="test prompt",
            clip_similarity=0.9,
            provider="openrouter.image",
            cost_usd=0.01,
        )
        vo1 = VisualOutput(
            assets=[asset],
            avg_clip_similarity=0.9,
            style_consistency_passed=True,
            trace=_trace("visual"),
        )
        vo2 = VisualOutput(
            assets=[asset],
            avg_clip_similarity=0.9,
            style_consistency_passed=True,
            trace=_trace("visual"),
        )
        reducer = REDUCERS["visual_assets"]
        result = reducer(vo1, vo2)
        assert result == vo2

    def test_safety_report_overwrite(self) -> None:
        """Overwriting safety_report replaces the previous value."""
        sr1 = SafetyOutput(
            passed=True,
            risk_score=0.1,
            recommended_action="approve",
            trace=_trace("safety"),
        )
        sr2 = SafetyOutput(
            passed=False,
            risk_score=0.5,
            recommended_action="revise",
            trace=_trace("safety"),
        )
        reducer = REDUCERS["safety_report"]
        result = reducer(sr1, sr2)
        assert result == sr2


# ===================================================================
# F. BR-02: Single-writer guard
# ===================================================================


class TestSingleWriterGuard:
    """Verify BR-02: only Supervisor can mutate iteration_count and routing_decision."""

    def test_supervisor_can_mutate_iteration_count(self) -> None:
        """Supervisor caller is allowed to mutate iteration_count."""
        prev: GraphState = {
            "iteration_count": _default_iteration_count(),
        }
        new_count = {
            "editor_critic": 1,
            "researcher": 0,
            "human_editor": 0,
            "safety": 0,
        }
        result = merge_state(
            prev,
            {"iteration_count": new_count},
            caller="supervisor",
        )
        assert result["iteration_count"]["editor_critic"] == 1

    def test_supervisor_can_mutate_routing_decision(self) -> None:
        """Supervisor caller is allowed to mutate routing_decision."""
        rd = _make_routing_decision(next_node="writer")
        prev: GraphState = {"routing_decision": rd}
        new_rd = _make_routing_decision(next_node="critic")
        result = merge_state(
            prev,
            {"routing_decision": new_rd},
            caller="supervisor",
        )
        assert result["routing_decision"] is not None
        assert result["routing_decision"].next_node == "critic"

    def test_writer_cannot_mutate_iteration_count(self) -> None:
        """Writer caller is denied iteration_count mutation (BR-02)."""
        prev: GraphState = {
            "iteration_count": _default_iteration_count(),
        }
        new_count = {
            "editor_critic": 1,
            "researcher": 0,
            "human_editor": 0,
            "safety": 0,
        }
        with pytest.raises(RuntimeError, match="iteration_count"):
            merge_state(
                prev,
                {"iteration_count": new_count},
                caller="writer",
            )

    def test_critic_cannot_mutate_routing_decision(self) -> None:
        """Critic caller is denied routing_decision mutation (BR-02)."""
        rd = _make_routing_decision()
        prev: GraphState = {"routing_decision": rd}
        new_rd = _make_routing_decision(next_node="end")
        with pytest.raises(RuntimeError, match="routing_decision"):
            merge_state(
                prev,
                {"routing_decision": new_rd},
                caller="critic",
            )

    def test_editor_cannot_mutate_iteration_count(self) -> None:
        """Editor caller is denied iteration_count mutation (BR-02)."""
        prev: GraphState = {
            "iteration_count": _default_iteration_count(),
        }
        new_count = {
            "editor_critic": 2,
            "researcher": 0,
            "human_editor": 0,
            "safety": 0,
        }
        with pytest.raises(RuntimeError, match="iteration_count"):
            merge_state(
                prev,
                {"iteration_count": new_count},
                caller="editor",
            )

    @pytest.mark.parametrize(
        "agent",
        [
            "scout",
            "topic",
            "researcher",
            "writer",
            "visual",
            "editor",
            "critic",
            "safety",
            "human",
            "publisher",
            "analyst",
        ],
    )
    def test_non_supervisor_rejected_iteration_count(
        self,
        agent: str,
    ) -> None:
        """All non-Supervisor agents are denied iteration_count mutation."""
        prev: GraphState = {
            "iteration_count": _default_iteration_count(),
        }
        new_count = {
            "editor_critic": 1,
            "researcher": 0,
            "human_editor": 0,
            "safety": 0,
        }
        with pytest.raises(RuntimeError, match="iteration_count"):
            merge_state(
                prev,
                {"iteration_count": new_count},
                caller=agent,
            )

    @pytest.mark.parametrize(
        "agent",
        [
            "scout",
            "topic",
            "researcher",
            "writer",
            "visual",
            "editor",
            "critic",
            "safety",
            "human",
            "publisher",
            "analyst",
        ],
    )
    def test_non_supervisor_rejected_routing_decision(
        self,
        agent: str,
    ) -> None:
        """All non-Supervisor agents are denied routing_decision mutation."""
        rd = _make_routing_decision()
        prev: GraphState = {"routing_decision": rd}
        new_rd = _make_routing_decision(next_node="end")
        with pytest.raises(RuntimeError, match="routing_decision"):
            merge_state(
                prev,
                {"routing_decision": new_rd},
                caller=agent,
            )


# ===================================================================
# G. EphemeralState exclusion
# ===================================================================


class TestEphemeralStateExclusion:
    """Verify ephemeral fields are excluded from GraphState checkpointing."""

    def test_tool_cache_not_in_graph_state(self) -> None:
        """tool_cache must NOT be a key in GraphState."""
        assert "tool_cache" not in GraphState.__annotations__

    def test_ephemeral_state_has_tool_cache(self) -> None:
        """EphemeralState must have its own tool_cache field."""
        assert "tool_cache" in EphemeralState.__annotations__

    def test_checkpoint_dict_excludes_ephemeral(self) -> None:
        """Checkpoint dict produced via merge_state excludes ephemeral keys."""
        prev: GraphState = {
            "messages": [],
            "user_demand": "test",
            "iteration_count": _default_iteration_count(),
        }
        result = merge_state(
            prev,
            {"user_demand": "updated test"},
            caller="supervisor",
        )
        # merge_state only produces GraphState keys.
        checkpoint_keys = set(result.keys())
        ephemeral_keys = {"tool_cache", "prompt_render_buffer"}
        assert checkpoint_keys.isdisjoint(ephemeral_keys)


# ===================================================================
# H. merge_state helper
# ===================================================================


class TestMergeState:
    """Verify merge_state helper combines prev and partial correctly."""

    def test_empty_prev_partial_returns_partial(self) -> None:
        """Merging with empty prev and partial returns the partial dict."""
        result = merge_state(
            {},
            {"user_demand": "Write about AI"},
            caller="supervisor",
        )
        assert result["user_demand"] == "Write about AI"

    def test_append_fields_concatenate(self) -> None:
        """merge_state concatenates append fields (critic_history)."""
        c1 = _make_critic_output()
        c2 = _make_critic_output()
        prev: GraphState = {"critic_history": [c1]}
        result = merge_state(
            prev,
            {"critic_history": [c2]},
            caller="critic",
        )
        assert len(result["critic_history"]) == 2

    def test_overwrite_fields_replace(self) -> None:
        """merge_state replaces overwrite fields (current_draft)."""
        draft1 = _make_writer_output(draft_markdown="# Draft 1")
        draft2 = _make_writer_output(draft_markdown="# Draft 2")
        prev: GraphState = {"current_draft": draft1}
        result = merge_state(
            prev,
            {"current_draft": draft2},
            caller="writer",
        )
        assert result["current_draft"] == draft2

    def test_both_append_and_overwrite(self) -> None:
        """merge_state handles a mix of append and overwrite fields."""
        c1 = _make_critic_output()
        c2 = _make_critic_output()
        draft1 = _make_writer_output(draft_markdown="# Draft 1")
        draft2 = _make_writer_output(draft_markdown="# Draft 2")
        rd = _make_routing_decision()
        prev: GraphState = {
            "current_draft": draft1,
            "critic_history": [c1],
            "routing_decision": rd,
        }
        result = merge_state(
            prev,
            {
                "current_draft": draft2,
                "critic_history": [c2],
            },
            caller="critic",
        )
        assert result["current_draft"] == draft2
        assert len(result["critic_history"]) == 2
        # routing_decision should be unchanged (not in partial).
        assert result["routing_decision"] == rd

    def test_none_previous_append_field(self) -> None:
        """merge_state with None-valued append field in prev still appends."""
        c1 = _make_critic_output()
        prev: GraphState = {"critic_history": None}  # type: ignore[typeddict-item]
        result = merge_state(
            prev,
            {"critic_history": [c1]},
            caller="critic",
        )
        assert len(result["critic_history"]) == 1

    def test_none_previous_messages_field(self) -> None:
        """merge_state handles None previous value for messages (add_messages)."""
        msg = HumanMessage(content="test")
        result = merge_state(
            {"messages": None},  # type: ignore[typeddict-item]
            {"messages": [msg]},
            caller="supervisor",
        )
        assert len(result["messages"]) == 1
        assert result["messages"][0].content == "test"


# ===================================================================
# I. IterationCounters type alias
# ===================================================================


class TestIterationCounters:
    """Verify IterationCounters type alias and default value."""

    def test_valid_keys_accepted(self) -> None:
        """IterationCounters accepts the four canonical keys."""
        valid_keys: set[str] = set(_ITERATION_KEY_VALUES)
        ic: dict[str, int] = dict.fromkeys(valid_keys, 0)
        assert set(ic.keys()) == valid_keys

    def test_default_is_all_zeros(self) -> None:
        """Default iteration_count is all-zeros dict."""
        default = _default_iteration_count()
        for key in ("editor_critic", "researcher", "human_editor", "safety"):
            assert default[key] == 0


class TestAnnotatedReducersMatchDoc7:
    """CT-graphstate-001 — GraphState field annotations must carry the
    reducer metadata declared in Doc #7 §5 (frozen anchor).

    LangGraph's ``StateGraph`` reads ``Annotated[type, reducer]`` metadata
    via ``get_type_hints(..., include_extras=True)`` to wire its channel
    reducers. The separate ``REDUCERS`` dispatch table is kept for the
    runtime ``merge_state`` helper, but the *annotations themselves* are
    the byte-for-byte contract (Doc #7 §5).

    Per Doc #7 §5 the reducer-bearing fields are:
        * ``messages``            -> ``Annotated[..., add_messages]``
        * ``critic_history``      -> ``Annotated[..., operator.add]``
        * ``feedback_history``    -> ``Annotated[..., operator.add]``
        * ``draft_history``       -> ``Annotated[..., operator.add]``
    All other fields are bare (overwrite semantics, no Annotated metadata).
    """

    @staticmethod
    def _extras() -> dict[str, object]:
        """Return GraphState hints with Annotated metadata preserved."""
        return get_type_hints(GraphState, include_extras=True)

    def test_messages_carries_add_messages_reducer(self) -> None:
        """messages must be Annotated with langgraph add_messages."""
        hints = self._extras()
        meta = get_args(hints["messages"])
        assert len(meta) >= 2
        assert meta[1] is add_messages

    def test_critic_history_carries_operator_add(self) -> None:
        """critic_history must be Annotated with operator.add."""
        hints = self._extras()
        meta = get_args(hints["critic_history"])
        assert len(meta) >= 2
        assert meta[1] is operator.add

    def test_feedback_history_carries_operator_add(self) -> None:
        """feedback_history must be Annotated with operator.add."""
        hints = self._extras()
        meta = get_args(hints["feedback_history"])
        assert len(meta) >= 2
        assert meta[1] is operator.add

    def test_draft_history_carries_operator_add(self) -> None:
        """draft_history must be Annotated with operator.add."""
        hints = self._extras()
        meta = get_args(hints["draft_history"])
        assert len(meta) >= 2
        assert meta[1] is operator.add

    def test_overwrite_fields_are_not_annotated(self) -> None:
        """Overwrite fields must be bare types (no Annotated metadata).

        Doc #7 §5 declares these without Annotated; LangGraph applies
        last-write-wins by default for unannotated fields.
        """
        import typing

        hints = self._extras()
        overwrite_fields = (
            "user_demand",
            "topic_proposal",
            "research_brief",
            "current_draft",
            "visual_assets",
            "safety_report",
            "human_approved",
            "published",
            # Audit F-25/F-26: anchor amended 14 -> 16 fields in lockstep
            # with Doc #7 §5 and graph/state.py (the parity mechanism).
            "last_best_draft",
            "phase3_enabled",
            "routing_decision",
            "iteration_count",
        )
        for field in overwrite_fields:
            assert typing.get_origin(hints[field]) is not Annotated, (
                f"{field} must not carry Annotated metadata "
                f"(overwrite semantics); got {hints[field]!r}"
            )

    def test_reducer_metadata_matches_doc7_byte_for_byte(self) -> None:
        """CT-graphstate-001 byte-for-byte: the four reducer-bearing
        fields must resolve to the exact (type, reducer) pairs Doc #7 §5
        declares. This is the contract-test body.
        """
        hints = self._extras()
        expected: dict[str, object] = {
            "messages": add_messages,
            "critic_history": operator.add,
            "feedback_history": operator.add,
            "draft_history": operator.add,
        }
        for field, expected_reducer in expected.items():
            meta = get_args(hints[field])
            assert len(meta) >= 2, f"{field} must be Annotated; got bare {hints[field]!r}"
            red_msg = f"{field} reducer is {meta[1]!r}, expected {expected_reducer!r}"
            assert meta[1] is expected_reducer, red_msg

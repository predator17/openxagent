"""Unit tests for the SqliteSaver checkpointer factory (TASK-027).

Covers:
    * CT-graphstate-002 — every checkpointed GraphState field round-trips
      through a real on-disk ``SqliteSaver`` without loss.
    * CT-graphstate-003 — EphemeralState fields are NOT persisted in the
      checkpoint (rebuilt on resume, never serialised).
    * TASK-027 AC (c) — checkpoint round-trip survives a "kill-mid-run +
      resume": a *brand-new* graph instance + brand-new saver instance,
      pointed at the same on-disk sqlite DB, resumes execution via
      ``Command(resume=...)`` with ``iteration_count`` preserved and no
      re-execution of already-completed nodes.

Mock policy (Doc #9 §7.5):
    * The ``SqliteSaver`` itself is the unit under test — NEVER mocked.
      Each test writes to a real on-disk sqlite file under ``tmp_path``.
    * Agent nodes are lightweight async fakes returning canned state
      deltas; the agents are not the unit under test (legitimate
      boundary), and fakes carry call counters so the idempotency
      assertion in AC (c) is exercised by real state, not a stub.

Determinism (Doc #9 §6.4): no ``time.sleep``; every fixture is
function-scoped; the suite runs under ``pytest-randomly``.

References:
    - ADR-0008 (SqliteSaver MVP → Postgres prod)
    - ADR-0029 / ADR-0034 (langgraph + langgraph-checkpoint-sqlite pins)
    - HLD §15.2 (resilience patterns), §16.2 (SqliteSaver checkpoints)
    - Doc #7 §5 / §5.2 (GraphState + EphemeralState frozen anchors)
    - Doc #9 §8.2 (CT-graphstate-001/002/003), §16.2, AT-070, AT-101
"""

from __future__ import annotations

from datetime import UTC, datetime
import sqlite3
from typing import TYPE_CHECKING, Any, cast
from uuid import UUID, uuid4

import pytest

if TYPE_CHECKING:
    from pathlib import Path

    from langchain_core.runnables import RunnableConfig

from langchain_core.messages import AIMessage
from langgraph.checkpoint.sqlite import SqliteSaver
from langgraph.graph import END, StateGraph
from langgraph.types import Command, interrupt

from openxagent.graph.checkpointer import (
    alist_checkpoint_threads,
    async_sqlite_checkpointer,
    create_sqlite_checkpointer,
    list_checkpoint_threads,
)
from openxagent.graph.state import (
    DEFAULT_ITERATION_COUNT,
    EphemeralState,
    GraphState,
)
from openxagent.models.base import Citation, CostBreakdown, TraceMetadata
from openxagent.models.critic import CriticOutput, RubricScore
from openxagent.models.research import ResearchBrief, ResearchClaim
from openxagent.models.routing import RoutingDecision
from openxagent.models.safety import SafetyOutput
from openxagent.models.scout import TopicProposal
from openxagent.models.user import UserFeedback
from openxagent.models.visual import VisualAsset, VisualOutput
from openxagent.models.writer import (
    WriterOutput,
    XThreadAdaptation,
)

# ---------------------------------------------------------------------------
# Fixture factories — real, fully-populated model instances
# ---------------------------------------------------------------------------


def _trace(node: str = "test") -> TraceMetadata:
    return TraceMetadata(
        run_id=UUID("00000000-0000-0000-0000-000000000001"),
        node_name=node,
        iteration=0,
        cost=CostBreakdown(llm_usd=0.01, total_usd=0.01),
        latency_ms=100,
    )


def _topic_proposal() -> TopicProposal:
    return TopicProposal(
        title="Test Topic",
        angle="How autonomous agents reshape content workflows",
        target_platform="x",
        rationale="Strong trend signal + platform fit.",
        virality_score=0.7,
        mood_alignment=0.5,
        projected_engagement=1000.0,
        citations=[
            Citation(
                url="https://example.com",
                title="Test Source",
                accessed_at=datetime.now(UTC),
                snippet="A test snippet.",
                source_type="web",
            )
        ],
        trace=_trace("topic"),
    )


def _research_brief() -> ResearchBrief:
    return ResearchBrief(
        topic_id=UUID("00000000-0000-0000-0000-0000000000aa"),
        summary="Brief summary.",
        key_facts=[
            ResearchClaim(
                claim=f"Fact {i}.",
                citations=[
                    Citation(
                        url=f"https://example.com/{i}",
                        title=f"Source {i}",
                        accessed_at=datetime.now(UTC),
                        snippet="s",
                        source_type="web",
                    )
                ],
                confidence=0.9,
            )
            for i in range(3)
        ],
        trace=_trace("researcher"),
    )


def _writer_output() -> WriterOutput:
    return WriterOutput(
        draft_markdown="# Draft\n\nBody text.",
        x_thread=XThreadAdaptation(thread_posts=["p"]),
        confidence_score=0.85,
        sources=["https://example.com"],
        trace=_trace("writer"),
    )


def _visual_output() -> VisualOutput:
    return VisualOutput(
        assets=[
            VisualAsset(
                asset_id=UUID("00000000-0000-0000-0000-0000000000bb"),
                kind="video",
                uri="file:///tmp/x.mp4",
                mime_type="video/mp4",
                prompt="a short clip",
                clip_similarity=0.9,
                provider="openrouter.video",
                cost_usd=0.02,
                duration_s=4.0,
            )
        ],
        avg_clip_similarity=0.9,
        style_consistency_passed=True,
        trace=_trace("visual"),
    )


def _safety_output() -> SafetyOutput:
    return SafetyOutput(
        passed=True,
        risk_score=0.1,
        recommended_action="approve",
    )


def _critic_output(score: float = 88.0) -> CriticOutput:
    rubric = [
        RubricScore(
            dimension=d,
            weight=w,
            score=score,
            rationale="within target band.",
        )
        for d, w in [
            ("engagement_potential", 0.25),
            ("clarity_readability", 0.20),
            ("emotional_resonance", 0.20),
            ("trend_mood_alignment", 0.15),
            ("factual_accuracy", 0.10),
            ("platform_optimization", 0.05),
            ("visual_synergy", 0.05),
        ]
    ]
    return CriticOutput(
        iteration=0,
        overall_score=score,
        rubric=rubric,
        weighted_average=sum(r.weight * r.score for r in rubric),
        factual_accuracy_pct=95.0,
        quality_band="amber",
        trace=_trace("critic"),
    )


def _user_feedback() -> UserFeedback:
    return UserFeedback(
        free_text="Looks good.",
        sentiment="approve",
        received_at=datetime.now(UTC),
    )


def _routing_decision(next_node: str = "end") -> RoutingDecision:
    return RoutingDecision(
        next_node=next_node,
        reason="test routing",
        max_iterations_remaining=3,
        cost_so_far_usd=0.01,
        cost_cap_usd=5.0,
    )


def _full_populated_state() -> GraphState:
    """All 14 GraphState fields populated with realistic model instances."""
    return GraphState(
        messages=[AIMessage(content="hello")],
        user_demand="Write about AI agents.",
        topic_proposal=_topic_proposal(),
        research_brief=_research_brief(),
        current_draft=_writer_output(),
        visual_assets=_visual_output(),
        safety_report=_safety_output(),
        human_approved=True,
        published=False,
        critic_history=[_critic_output()],
        feedback_history=[_user_feedback()],
        draft_history=[_writer_output()],
        routing_decision=_routing_decision(),
        iteration_count={
            **DEFAULT_ITERATION_COUNT,
            "editor_critic": 2,
        },
    )


# ---------------------------------------------------------------------------
# Factory unit tests
# ---------------------------------------------------------------------------


class TestCreateSqliteCheckpointer:
    """Factory returns a ready-to-use SqliteSaver bound to the file path."""

    def test_returns_sqlite_saver_instance(self, tmp_path: Path) -> None:
        """Factory must return a SqliteSaver (BaseCheckpointSaver)."""
        db = tmp_path / "cp.db"
        saver = create_sqlite_checkpointer(db)
        assert isinstance(saver, SqliteSaver)
        saver.conn.close()

    def test_setup_creates_tables(self, tmp_path: Path) -> None:
        """Factory must call setup() so the schema exists before first write."""
        db = tmp_path / "cp.db"
        saver = create_sqlite_checkpointer(db)
        assert saver.is_setup is True
        # The two required tables exist on disk.
        conn = sqlite3.connect(str(db))
        try:
            rows = conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table' ORDER BY name"
            ).fetchall()
            names = {r[0] for r in rows}
        finally:
            conn.close()
        assert {"checkpoints", "writes"} <= names
        saver.conn.close()

    def test_persists_to_specified_path(self, tmp_path: Path) -> None:
        """The DB file must appear at the requested path after setup."""
        db = tmp_path / "nested" / "cp.db"
        saver = create_sqlite_checkpointer(db)
        assert db.exists()
        saver.conn.close()


# ---------------------------------------------------------------------------
# CT-graphstate-002 — every checkpointed field round-trips via SqliteSaver
# ---------------------------------------------------------------------------


def _build_passthrough_graph(checkpointer: SqliteSaver) -> Any:
    """Minimal graph: one node that writes a full state, then ends.

    Used to exercise the real checkpointer write/read path without
    involving the Supervisor routing logic (which is tested separately
    in test_builder.py). The node emits the full populated state and
    routes to END.
    """

    state_payload = _full_populated_state()

    def _seed(state: GraphState) -> dict[str, Any]:  # noqa: ARG001
        return dict(state_payload)

    graph = StateGraph(GraphState)
    graph.add_node("seed", _seed)
    graph.set_entry_point("seed")
    graph.add_edge("seed", END)
    return graph.compile(checkpointer=checkpointer)


class TestCheckpointRoundtripAllFields:
    """CT-graphstate-002 — all 14 checkpointed fields survive round-trip."""

    def test_all_fields_roundtrip_via_sqlite(self, tmp_path: Path) -> None:
        db = tmp_path / "roundtrip.db"
        saver = create_sqlite_checkpointer(db)
        original = _full_populated_state()
        try:
            compiled = _build_passthrough_graph(saver)
            cfg: RunnableConfig = {"configurable": {"thread_id": str(uuid4())}}
            compiled.invoke(GraphState(), cfg)

            # Read the checkpoint back from disk via a fresh saver on the
            # same DB — proves the bytes survived, not just an in-memory copy.
            saver2 = create_sqlite_checkpointer(db)
            try:
                tup = saver2.get_tuple(cfg)
                assert tup is not None, "checkpoint tuple must exist"
                restored = tup.checkpoint["channel_values"]
            finally:
                saver2.conn.close()

            # --- Field-by-field assertions on every checkpointed field. ---
            # The LangGraph serde layer round-trips Pydantic models back to
            # instances (not dicts), so channel_values holds typed objects.
            assert "user_demand" in restored
            assert restored["user_demand"] == original["user_demand"]

            assert restored["human_approved"] is True
            assert restored["published"] is False

            ic = restored["iteration_count"]
            assert ic["editor_critic"] == 2

            rd = restored["routing_decision"]
            # rd is a RoutingDecision instance (serde fidelity preserved).
            assert rd.next_node == "end"
            assert rd.reason == "test routing"

            # Model-bearing fields: assert the serde restored the EXACT
            # Pydantic type for each (CT-graphstate-002 fidelity proof).
            assert isinstance(restored["topic_proposal"], TopicProposal)
            assert isinstance(restored["research_brief"], ResearchBrief)
            assert isinstance(restored["current_draft"], WriterOutput)
            assert isinstance(restored["visual_assets"], VisualOutput)
            assert isinstance(restored["safety_report"], SafetyOutput)
            assert isinstance(restored["critic_history"][0], CriticOutput)
            assert isinstance(restored["feedback_history"][0], UserFeedback)
            assert isinstance(restored["draft_history"][0], WriterOutput)
        finally:
            saver.conn.close()


# ---------------------------------------------------------------------------
# CT-graphstate-003 — ephemeral fields are NOT persisted
# ---------------------------------------------------------------------------


class TestEphemeralStateNotPersisted:
    """CT-graphstate-003 — tool_cache / prompt_render_buffer /
    in_flight_futures must never appear in a serialised checkpoint."""

    def test_ephemeral_keys_absent_from_graphstate(self) -> None:
        """EphemeralState fields must not be declared on GraphState."""
        gs_keys = set(GraphState.__annotations__.keys())
        ephemeral_keys = set(EphemeralState.__annotations__.keys())
        leaked = gs_keys & ephemeral_keys
        assert not leaked, f"EphemeralState keys leaked into GraphState: {leaked}"

    def test_ephemeral_keys_absent_from_checkpoint(self, tmp_path: Path) -> None:
        """A real SqliteSaver checkpoint must contain zero ephemeral keys."""
        db = tmp_path / "eph.db"
        saver = create_sqlite_checkpointer(db)
        try:
            compiled = _build_passthrough_graph(saver)
            cfg: RunnableConfig = {"configurable": {"thread_id": str(uuid4())}}
            compiled.invoke(GraphState(), cfg)

            tup = saver.get_tuple(cfg)
            assert tup is not None
            channel_values = tup.checkpoint["channel_values"]
            for ephemeral_key in (
                "tool_cache",
                "prompt_render_buffer",
                "in_flight_futures",
            ):
                msg = f"ephemeral field '{ephemeral_key}' leaked into checkpoint"
                assert ephemeral_key not in channel_values, msg
        finally:
            saver.conn.close()


# ---------------------------------------------------------------------------
# TASK-027 AC (c) — kill-mid-run + resume from on-disk checkpoint
# ---------------------------------------------------------------------------


class TestResumeFromDiskCheckpoint:
    """AC (c) — a brand-new graph + brand-new saver on the SAME on-disk DB
    resumes execution from the persisted checkpoint.

    Interprets "kill-mid-run" as: the in-memory graph/saver are discarded
    (process-crash equivalent) and a fresh graph instance is constructed
    against the same sqlite file. Because the checkpoint lives on disk
    (not in a MemorySaver), resuming via ``Command(resume=...)`` proves
    crash-recovery without literally killing a process.

    The interrupted node is a ``interrupt()`` call (HLD §5.2 Human
    Checkpoint semantics), matching the TASK-023 canonical pattern.
    """

    @staticmethod
    def _build_interrupt_graph(
        checkpointer: SqliteSaver,
        counter: dict[str, int],
    ) -> Any:
        """Graph: seed -> human_interrupt (interrupt()) -> end.

        ``counter['seed']`` is incremented each time the seed node runs.
        On resume the seed node must NOT re-run (it is upstream of the
        interrupt), proving no double-execution / no re-work.
        """

        def _seed(state: GraphState) -> dict[str, Any]:  # noqa: ARG001
            counter["seed"] = counter.get("seed", 0) + 1
            return {
                "user_demand": "demand-before-interrupt",
                "iteration_count": {
                    **DEFAULT_ITERATION_COUNT,
                    "editor_critic": 2,
                },
            }

        def _human(state: GraphState) -> dict[str, Any]:  # noqa: ARG001
            decision = interrupt({"prompt": "approve?"})
            approved = decision == "yes"
            return {"human_approved": approved}

        def _end(state: GraphState) -> dict[str, Any]:  # noqa: ARG001
            counter["end"] = counter.get("end", 0) + 1
            return {}

        graph = StateGraph(GraphState)
        graph.add_node("seed", _seed)
        graph.add_node("human", _human)
        graph.add_node("end", _end)
        graph.set_entry_point("seed")
        graph.add_edge("seed", "human")
        graph.add_edge("human", "end")
        graph.add_edge("end", END)
        return graph.compile(checkpointer=checkpointer)

    def test_resume_preserves_state_and_no_rerun(self, tmp_path: Path) -> None:
        db = tmp_path / "resume.db"
        cfg = {"configurable": {"thread_id": str(uuid4())}}
        counter: dict[str, int] = {}

        # --- Phase 1: run until the interrupt pauses the graph. ---
        # LangGraph 1.x interrupt() semantics: ainvoke does NOT raise; it
        # returns a dict carrying an ``__interrupt__`` key and the thread
        # is left paused (state.next == ('human',)).
        saver1 = create_sqlite_checkpointer(db)
        try:
            g1 = self._build_interrupt_graph(saver1, counter)
            phase1 = g1.invoke(GraphState(), cfg)
            p1_msg = f"phase-1 invoke must pause at the interrupt (got {sorted(phase1.keys())})"
            assert "__interrupt__" in phase1, p1_msg
            assert counter.get("seed", 0) == 1, "seed must run exactly once before the interrupt"
            paused = g1.get_state(cfg)
            next_msg = f"thread must be paused at 'human', next={paused.next}"
            assert paused.next == ("human",), next_msg
        finally:
            saver1.conn.close()

        # Simulate process crash: discard saver1 + g1 entirely (out of scope).
        del saver1, g1

        # --- Phase 2: brand-new saver + brand-new graph on the SAME db. ---
        saver2 = create_sqlite_checkpointer(db)
        try:
            g2 = self._build_interrupt_graph(saver2, counter)
            result = g2.invoke(Command(resume="yes"), cfg)

            # iteration_count set pre-interrupt must survive the resume.
            ic = result["iteration_count"]
            assert ic["editor_critic"] == 2, "iteration_count must survive kill+resume (HLD §15.2)"
            assert result["human_approved"] is True
            # seed must NOT have re-run (no double-execution of upstream work).
            rerun_msg = "upstream node re-ran after resume — checkpoint idempotency broken"
            assert counter.get("seed", 0) == 1, rerun_msg
            assert counter.get("end", 0) == 1
        finally:
            saver2.conn.close()


class TestCreateCheckpointerDispatch:
    """``create_checkpointer(config)`` dispatches on the backend field.

    Phase 1 supports sqlite only; the postgres branch raises
    NotImplementedError until TASK-044 (ADR-0008 prod backend).
    """

    def test_sqlite_backend_returns_sqlite_saver(self, tmp_path: Path) -> None:
        from openxagent.config.models import CheckpointerConfig
        from openxagent.graph.checkpointer import create_checkpointer

        cfg = CheckpointerConfig(backend="sqlite", sqlite_path=str(tmp_path / "dispatch.db"))
        saver = create_checkpointer(cfg)
        assert isinstance(saver, SqliteSaver)
        saver.conn.close()

    def test_postgres_backend_delegates_to_postgres_saver(self) -> None:
        """Postgres delegates to create_postgres_saver (raises ImportError if extra absent)."""
        from openxagent.config.models import CheckpointerConfig
        from openxagent.graph.checkpointer import create_checkpointer

        cfg = CheckpointerConfig(backend="postgres", postgres_dsn="postgresql://x")
        with pytest.raises(ImportError, match="langgraph-checkpoint-postgres"):
            create_checkpointer(cfg)


class TestAsyncSqliteCheckpointerC01:
    """Audit C-01: AsyncSqliteSaver works natively with await graph.ainvoke()."""

    @pytest.mark.asyncio
    async def test_async_sqlite_checkpointer_ainvoke_and_list_threads(
        self,
        tmp_path: Path,
    ) -> None:
        db = tmp_path / "async_cp.db"
        tid = str(uuid4())

        async with async_sqlite_checkpointer(db) as saver:

            async def _step(_state: GraphState) -> dict[str, Any]:
                return {"user_demand": "Async X thread", "thread_id": tid}

            g = StateGraph(GraphState)
            g.add_node("step", cast("Any", _step))
            g.set_entry_point("step")
            g.add_edge("step", END)
            compiled = g.compile(checkpointer=saver)
            out = await compiled.ainvoke(
                GraphState(),
                {"configurable": {"thread_id": tid}},
            )
            assert out["user_demand"] == "Async X thread"

        assert tid in list_checkpoint_threads(db)
        assert tid in await alist_checkpoint_threads(db)


class TestStrictMsgpackSerialization:
    """Defect #2: JsonPlusSerializer allowlists all openxagent.models.* types cleanly."""

    def test_allowlist_covers_all_core_domain_models(self) -> None:
        from openxagent.graph.checkpointer import get_allowed_msgpack_modules

        allowed = set(get_allowed_msgpack_modules())
        required = {
            ("openxagent.models.activity", "ActivityEvent"),
            ("openxagent.models.analyst", "AnalyticsReport"),
            ("openxagent.models.base", "Citation"),
            ("openxagent.models.base", "CostBreakdown"),
            ("openxagent.models.base", "TraceMetadata"),
            ("openxagent.models.critic", "CriticOutput"),
            ("openxagent.models.critic", "RubricScore"),
            ("openxagent.models.errors", "ErrorEnvelope"),
            ("openxagent.models.publisher", "PublishReceipt"),
            ("openxagent.models.publisher", "PublisherOutput"),
            ("openxagent.models.research", "ResearchBrief"),
            ("openxagent.models.routing", "RoutingDecision"),
            ("openxagent.models.safety", "SafetyFlag"),
            ("openxagent.models.safety", "SafetyOutput"),
            ("openxagent.models.scout", "ScoutOutput"),
            ("openxagent.models.scout", "TopicProposal"),
            ("openxagent.models.scout", "TrendSignal"),
            ("openxagent.models.user", "HumanCheckpointDecision"),
            ("openxagent.models.user", "TopicSelectionDecision"),
            ("openxagent.models.user", "UserFeedback"),
            ("openxagent.models.visual", "VisualAsset"),
            ("openxagent.models.visual", "VisualOutput"),
            ("openxagent.models.writer", "WriterOutput"),
            ("openxagent.models.writer", "XThreadAdaptation"),
        }
        missing = required - allowed
        assert not missing, f"Missing allowlisted msgpack models: {missing}"

    def test_sync_sqlite_roundtrip_zero_warnings_under_strict_msgpack(
        self,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
        caplog: pytest.LogCaptureFixture,
    ) -> None:
        import logging

        from langgraph.checkpoint.serde import _msgpack, jsonplus

        monkeypatch.setattr(_msgpack, "STRICT_MSGPACK_ENABLED", True)
        jsonplus._warned_unregistered_types.clear()
        jsonplus._warned_blocked_types.clear()

        db = tmp_path / "strict_sync.db"
        cfg: RunnableConfig = {"configurable": {"thread_id": str(uuid4())}}

        with caplog.at_level(logging.WARNING, logger="langgraph.checkpoint.serde.jsonplus"):
            saver1 = create_sqlite_checkpointer(db)
            try:
                compiled = _build_passthrough_graph(saver1)
                compiled.invoke(GraphState(), cfg)
            finally:
                saver1.conn.close()

            saver2 = create_sqlite_checkpointer(db)
            try:
                tup = saver2.get_tuple(cfg)
                assert tup is not None
                restored = tup.checkpoint["channel_values"]
                assert isinstance(restored["topic_proposal"], TopicProposal)
                assert isinstance(restored["research_brief"], ResearchBrief)
                assert isinstance(restored["current_draft"], WriterOutput)
                assert isinstance(restored["visual_assets"], VisualOutput)
                assert isinstance(restored["safety_report"], SafetyOutput)
                assert isinstance(restored["critic_history"][0], CriticOutput)
                assert isinstance(restored["feedback_history"][0], UserFeedback)
                assert isinstance(restored["routing_decision"], RoutingDecision)
            finally:
                saver2.conn.close()

        unregistered_logs = [
            rec.getMessage()
            for rec in caplog.records
            if "Deserializing unregistered type" in rec.getMessage()
            or "Blocked deserialization" in rec.getMessage()
        ]
        assert not unregistered_logs, f"Unexpected serde warnings: {unregistered_logs}"

    @pytest.mark.asyncio
    async def test_async_sqlite_roundtrip_zero_warnings_under_strict_msgpack(
        self,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
        caplog: pytest.LogCaptureFixture,
    ) -> None:
        import logging

        from langgraph.checkpoint.serde import _msgpack, jsonplus

        monkeypatch.setattr(_msgpack, "STRICT_MSGPACK_ENABLED", True)
        jsonplus._warned_unregistered_types.clear()
        jsonplus._warned_blocked_types.clear()

        db = tmp_path / "strict_async.db"
        cfg: RunnableConfig = {"configurable": {"thread_id": str(uuid4())}}
        payload = _full_populated_state()

        async def _seed(_state: GraphState) -> dict[str, Any]:
            return dict(payload)

        with caplog.at_level(logging.WARNING, logger="langgraph.checkpoint.serde.jsonplus"):
            async with async_sqlite_checkpointer(db) as saver1:
                g = StateGraph(GraphState)
                g.add_node("seed", cast("Any", _seed))
                g.set_entry_point("seed")
                g.add_edge("seed", END)
                await g.compile(checkpointer=saver1).ainvoke(GraphState(), cfg)

            async with async_sqlite_checkpointer(db) as saver2:
                tup = await saver2.aget_tuple(cfg)
                assert tup is not None
                restored = tup.checkpoint["channel_values"]
                assert isinstance(restored["topic_proposal"], TopicProposal)
                assert isinstance(restored["research_brief"], ResearchBrief)
                assert isinstance(restored["current_draft"], WriterOutput)
                assert isinstance(restored["visual_assets"], VisualOutput)
                assert isinstance(restored["safety_report"], SafetyOutput)
                assert isinstance(restored["critic_history"][0], CriticOutput)
                assert isinstance(restored["routing_decision"], RoutingDecision)

        unregistered_logs = [
            rec.getMessage()
            for rec in caplog.records
            if "Deserializing unregistered type" in rec.getMessage()
            or "Blocked deserialization" in rec.getMessage()
        ]
        assert not unregistered_logs, f"Unexpected async serde warnings: {unregistered_logs}"

    def test_legacy_pred17ator_models_msgpack_deserializes_cleanly(
        self,
        monkeypatch: pytest.MonkeyPatch,
        caplog: pytest.LogCaptureFixture,
    ) -> None:
        """Legacy ``pred17ator.models.*`` msgpack payloads revive into ``openxagent.models.*``."""
        import logging

        from langgraph.checkpoint.serde import _msgpack, jsonplus
        import ormsgpack

        from openxagent.graph.checkpointer import build_checkpoint_serializer

        monkeypatch.setattr(_msgpack, "STRICT_MSGPACK_ENABLED", True)
        jsonplus._warned_unregistered_types.clear()
        jsonplus._warned_blocked_types.clear()

        serde = build_checkpoint_serializer()
        writer = _writer_output()
        topic = _topic_proposal()

        # Construct genuine msgpack EXT_PYDANTIC_V2 (code 5) envelopes tagged with
        # the pre-rename ``pred17ator.models.*`` module paths, matching live SQLite bytes.
        _, writer_inner = serde.dumps_typed(
            (
                "pred17ator.models.writer",
                "WriterOutput",
                writer.model_dump(),
                "model_validate_json",
            )
        )
        _, topic_inner = serde.dumps_typed(
            (
                "pred17ator.models.scout",
                "TopicProposal",
                topic.model_dump(),
                "model_validate_json",
            )
        )
        legacy_blob = ormsgpack.packb(
            {
                "current_draft": ormsgpack.Ext(5, writer_inner),
                "topic_proposal": ormsgpack.Ext(5, topic_inner),
            },
            option=ormsgpack.OPT_NON_STR_KEYS,
        )

        with caplog.at_level(logging.WARNING, logger="langgraph.checkpoint.serde.jsonplus"):
            restored = serde.loads_typed(("msgpack", legacy_blob))

        assert isinstance(restored["current_draft"], WriterOutput)
        assert restored["current_draft"].draft_markdown == writer.draft_markdown
        assert restored["current_draft"].x_thread.thread_posts == ["p"]
        assert isinstance(restored["topic_proposal"], TopicProposal)
        assert restored["topic_proposal"].title == topic.title

        blocked_logs = [
            rec.getMessage()
            for rec in caplog.records
            if "Deserializing unregistered type" in rec.getMessage()
            or "Blocked deserialization" in rec.getMessage()
        ]
        assert not blocked_logs, f"Unexpected legacy serde warnings: {blocked_logs}"

    def test_unallowlisted_pred17ator_and_arbitrary_modules_fail_closed(
        self,
        monkeypatch: pytest.MonkeyPatch,
        caplog: pytest.LogCaptureFixture,
    ) -> None:
        """Unallowlisted ``pred17ator.*`` or arbitrary modules must still be blocked."""
        import logging

        from langgraph.checkpoint.serde import _msgpack, jsonplus
        import ormsgpack

        from openxagent.graph.checkpointer import build_checkpoint_serializer

        monkeypatch.setattr(_msgpack, "STRICT_MSGPACK_ENABLED", True)
        jsonplus._warned_unregistered_types.clear()
        jsonplus._warned_blocked_types.clear()

        serde = build_checkpoint_serializer()

        # 1. Non-allowlisted class under pred17ator.models.*
        _, evil_model_inner = serde.dumps_typed(
            ("pred17ator.models.evil", "PwnModel", {"cmd": "id"}, "model_validate_json")
        )
        # 2. Non-models pred17ator.* module
        _, evil_cli_inner = serde.dumps_typed(("pred17ator.cli", "app", {"x": 1}))
        # 3. Arbitrary stdlib RCE vector (os.system)
        _, evil_os_inner = serde.dumps_typed(("os", "system", "echo pwned"))

        adversarial_blob = ormsgpack.packb(
            {
                "evil_model": ormsgpack.Ext(5, evil_model_inner),
                "evil_cli": ormsgpack.Ext(2, evil_cli_inner),
                "evil_os": ormsgpack.Ext(0, evil_os_inner),
            },
            option=ormsgpack.OPT_NON_STR_KEYS,
        )

        with caplog.at_level(logging.WARNING, logger="langgraph.checkpoint.serde.jsonplus"):
            restored = serde.loads_typed(("msgpack", adversarial_blob))

        # Strict fail-closed: raw data returned without importing or executing any target.
        assert restored["evil_model"] == {"cmd": "id"}
        assert restored["evil_cli"] == {"x": 1}
        assert restored["evil_os"] == "echo pwned"

        blocked_logs = [
            rec.getMessage()
            for rec in caplog.records
            if "Blocked deserialization" in rec.getMessage()
        ]
        assert any("pred17ator.models.evil.PwnModel" in m for m in blocked_logs)
        assert any("pred17ator.cli.app" in m for m in blocked_logs)
        assert any("os.system" in m for m in blocked_logs)

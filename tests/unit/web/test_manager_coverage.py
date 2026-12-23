"""Comprehensive coverage tests for ``web/manager.py``, ``web/routes.py``, and ``web/app.py``.

Exercises:
    - SQLite crash recovery (corrupt rows, interrupted running states, teardown).
    - Default LangGraph / Supervisor / media tool wiring & checkpointer lifecycle.
    - Pipeline streaming: ``BudgetExceededError`` -> ``capped``, generic errors -> ``failed``,
      ``_project_messages`` (alternatives, scout signals, publisher receipts, malformed JSON),
      routing ``node_start`` events, and snapshot-interrupt recovery.
    - Inline editing, concurrent ``PATCH /thread``, shared ``$5.00`` global budget cap enforcement,
      AI Polish error/full-thread/single-tweet/budget branches, media regen tool-protocol fallback
      and error wrapping, review reject/conflict/HMAC paths, publish validation/error branches,
      and active-task cancellation on delete.
    - FastAPI route error translations (404/409/422/403/402/502 + re-raise), media serving
      (0-byte 200, open-ended/malformed HTTP Range 206/416, unknown MIME fallback, 404),
      WebSocket disconnect/reconnect subscriber cleanup, and static SPA traversal guards.
"""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime
from pathlib import Path
import sqlite3
from types import SimpleNamespace
from typing import TYPE_CHECKING, Any
from unittest.mock import AsyncMock, MagicMock, patch
from uuid import uuid4

from fastapi import HTTPException
from fastapi.testclient import TestClient
import pytest

from openxagent.config.models import CostConfig
from openxagent.models.activity import ActivityEvent
from openxagent.models.base import CostBreakdown, TraceMetadata
from openxagent.models.errors import (
    BudgetExceededError,
    CredentialsMissingError,
    ErrorEnvelope,
)
from openxagent.models.publisher import PublishReceipt
from openxagent.models.safety import SafetyOutput
from openxagent.models.tools import ImageGenOutput, PublisherOutputEnvelope, ToolEnvelope
from openxagent.models.visual import VisualAsset
from openxagent.observability.cost import CostTracker
from openxagent.web.app import _resolve_static_asset, create_app
from openxagent.web.graph_wiring import default_env_status as _default_env_status
from openxagent.web.manager import (
    _MAX_ACTIVITY_LOG_ITEMS,
    _MAX_LIVE_THINKING_CHARS,
    _MAX_STORED_EVENTS,
    CampaignBudgetError,
    CampaignConflictError,
    CampaignManager,
    CampaignNotFoundError,
    CampaignValidationError,
    MediaGenerationError,
    PublishExecutionError,
    _as_float,
    _as_int,
    _coerce_catalog_item,
    _coerce_catalog_response,
    _curated_fallback_catalog,
    _parse_critic,
    _parse_media_assets,
    _parse_publish_receipt,
    _parse_safety,
    _parse_scout_signals,
    _parse_topic_item,
    _render_thread_markdown,
)
from openxagent.web.routes import _detect_mime_type, _parse_byte_range, _raise_http
from openxagent.web.schemas import (
    CampaignDetail,
    InterruptDetail,
    PatchThreadRequest,
    PipelineEventItem,
    PolishRequest,
    PublishCampaignRequest,
    RegenerateMediaRequest,
    ResumeCampaignRequest,
    ReviewRequest,
    SafetyDetail,
    SelectTopicRequest,
    XThreadDetail,
    utc_now_iso,
)

if TYPE_CHECKING:
    from collections.abc import AsyncIterator


def _budget_err() -> BudgetExceededError:
    return BudgetExceededError(
        ErrorEnvelope(
            code="budget.exceeded",
            message="Global $5.00 cap exceeded",
            severity="high",
            retryable=False,
            occurred_at=datetime.now(UTC),
        )
    )


def _seed_campaign(
    manager: CampaignManager,
    *,
    thread_id: str = "camp-1",
    status: Any = "awaiting_review",
    posts: list[str] | None = None,
    human_approved: bool = False,
    safety_passed: bool = True,
    interrupt: InterruptDetail | None = None,
) -> CampaignDetail:
    camp = CampaignDetail(
        thread_id=thread_id,
        demand="Test demand",
        mode="thread",
        status=status,
        human_approved=human_approved,
        interrupt=interrupt,
        safety=SafetyDetail(
            passed=safety_passed,
            risk_score=0.05 if safety_passed else 0.9,
            recommended_action="approve" if safety_passed else "block",
            flags=[],
        ),
        x_thread=XThreadDetail(posts=posts) if posts is not None else None,
        created_at=utc_now_iso(),
        updated_at=utc_now_iso(),
    )
    manager._campaigns[thread_id] = camp
    return camp


def _make_manager(tmp_path: Path, **kwargs: Any) -> CampaignManager:
    return CampaignManager(
        campaigns_db_path=tmp_path / "campaigns.sqlite",
        checkpoints_db_path=tmp_path / "checkpoints.sqlite",
        cost_ledger_db_path=tmp_path / "cost.sqlite",
        drafts_dir=tmp_path / "drafts",
        env_status_fn=lambda: (True, True, False),
        **kwargs,
    )


# ---------------------------------------------------------------------------
# Pure helper & parser coverage (web/manager.py lines 215-960)
# ---------------------------------------------------------------------------


class TestManagerHelpersAndParsers:
    """Cover edge-case coercions, parsers, and env detection helpers."""

    def test_env_status_and_numeric_coercions(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setenv("OPENROUTER_API_KEY", "or-test")
        monkeypatch.setenv("GEMINI_API_KEY", "gem-test")
        monkeypatch.setenv("OPENXAGENT_X_OAUTH2_ACCESS_TOKEN", "x-tok")
        assert _default_env_status() == (True, True, True)

        assert _as_float("3.14") == pytest.approx(3.14)
        assert _as_float("bad", 1.5) == pytest.approx(1.5)
        assert _as_int(True) == 1
        assert _as_int(2.9) == 2
        assert _as_int("42") == 42
        assert _as_int("nope", 7) == 7
        assert _render_thread_markdown([]) == ""
        assert _render_thread_markdown(["solo"]) == "solo"

    def test_catalog_and_domain_parsers_edge_cases(self) -> None:
        fallback = _curated_fallback_catalog("gemini")
        assert _coerce_catalog_response(fallback, "gemini") is fallback
        assert _coerce_catalog_response(None, "openrouter").live is False
        assert _coerce_catalog_item("not-a-dict", "openrouter", "reasoning") is None
        coerced = _coerce_catalog_response(
            {"thinking_levels": ["invalid"], "reasoning": "not-a-list"},
            "openrouter",
        )
        assert "max" in coerced.thinking_levels
        assert coerced.reasoning == []

        assert _parse_topic_item("bad", 0) is None
        assert _parse_scout_signals("not-a-list") == []
        assert _parse_scout_signals(["bad", {"keyword": ""}]) == []
        assert _parse_critic({"no_score": 1}) is None
        critic = _parse_critic({"overall_score": 88, "rubric": ["skip", {"dimension": "clarity"}]})
        assert critic is not None and len(critic.rubric) == 1

        assert _parse_safety({"no_passed": True}) is None
        safety = _parse_safety(
            {"passed": False, "flags": ["skip", {"category": "x_policy", "description": "bad"}]}
        )
        assert safety is not None and len(safety.flags) == 1

        assert _parse_media_assets(["skip-non-dict"]) == []
        assert _parse_publish_receipt("bad") is None
        assert _parse_publish_receipt({"receipts": ["bad"]}) is None
        assert _parse_publish_receipt({"foo": "bar"}) is None
        parsed_err = _parse_publish_receipt(
            {
                "external_id": "123",
                "status": "failed",
                "url": "https://x.com/i/web/status/123",
                "error": {"message": "rate limited"},
            }
        )
        assert parsed_err is not None
        assert parsed_err.error == "rate limited"
        assert parsed_err.tweet_urls == ["https://x.com/i/web/status/123"]
        parsed_str_err = _parse_publish_receipt(
            {"external_id": "124", "status": "failed", "error": "boom"}
        )
        assert parsed_str_err is not None and parsed_str_err.error == "boom"


# ---------------------------------------------------------------------------
# Startup recovery, shutdown teardown, checkpointer, and default graph build
# ---------------------------------------------------------------------------


class TestManagerLifecycleAndDefaultGraph:
    """Cover startup crash recovery, checkpointer teardown, and default graph construction."""

    @pytest.mark.asyncio
    async def test_startup_recovery_and_shutdown_teardown(self, tmp_path: Path) -> None:
        db_path = tmp_path / "campaigns.sqlite"
        conn = sqlite3.connect(db_path)
        conn.execute("""
            CREATE TABLE campaigns (
                thread_id TEXT PRIMARY KEY,
                demand TEXT NOT NULL,
                mode TEXT NOT NULL,
                status TEXT NOT NULL,
                active_node TEXT,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                payload_json TEXT NOT NULL
            )
            """)
        now = utc_now_iso()
        running_topic = CampaignDetail(
            thread_id="t-topic",
            demand="D1",
            status="running",
            interrupt=InterruptDetail(kind="topic_selection", idempotency_key="k1"),
            created_at=now,
            updated_at=now,
        )
        running_review = CampaignDetail(
            thread_id="t-review",
            demand="D2",
            status="running",
            interrupt=InterruptDetail(kind="human_review", idempotency_key="k2"),
            created_at=now,
            updated_at=now,
        )
        running_orphan = CampaignDetail(
            thread_id="t-orphan",
            demand="D3",
            status="running",
            active_node="writer",
            pipeline_events=[
                PipelineEventItem(
                    type="node_end", node="researcher", message="Completed researcher"
                ),
                PipelineEventItem(
                    type="node_end", node="supervisor", message="Completed supervisor"
                ),
            ],
            created_at=now,
            updated_at=now,
        )
        for tid, payload in [
            ("t-corrupt", "{not-valid-json"),
            ("t-topic", running_topic.model_dump_json()),
            ("t-review", running_review.model_dump_json()),
            ("t-orphan", running_orphan.model_dump_json()),
        ]:
            conn.execute(
                "INSERT INTO campaigns VALUES (?, 'd', 'thread', 'running', NULL, ?, ?, ?)",
                (tid, now, now, payload),
            )
        conn.commit()
        conn.close()

        manager = _make_manager(tmp_path)
        await manager.startup()
        # Calling startup a second time is an idempotent no-op
        await manager.startup()

        assert "t-corrupt" not in manager._campaigns
        assert manager._campaigns["t-topic"].status == "awaiting_topic"
        assert manager._campaigns["t-review"].status == "awaiting_review"
        assert manager._campaigns["t-orphan"].status == "interrupted"
        assert manager._campaigns["t-orphan"].resumable is True
        assert manager._campaigns["t-orphan"].last_completed_node == "researcher"
        assert "Interrupted by server restart" in (manager._campaigns["t-orphan"].error or "")

        # Exercise checkpointer creation via AsyncSqliteSaver CM and clean __aexit__ on shutdown
        cp = await manager._get_or_create_checkpointer()
        assert cp is not None
        assert await manager._get_or_create_checkpointer() is cp
        await manager.shutdown()

        # Also test shutdown closing a direct checkpointer with async conn.close()
        manager2 = _make_manager(tmp_path)
        await manager2.startup()
        fake_close = AsyncMock()
        manager2._checkpointer = SimpleNamespace(conn=SimpleNamespace(close=fake_close))
        await manager2.shutdown()
        fake_close.assert_awaited_once()

    @pytest.mark.asyncio
    async def test_build_default_graph_wires_all_nodes_and_media_tools(
        self, tmp_path: Path
    ) -> None:
        manager = _make_manager(tmp_path)
        await manager.startup()
        camp = _seed_campaign(manager, thread_id="t-default-graph")
        try:
            with patch("openxagent.memory.chroma_store.ChromaStore", return_value=MagicMock()):
                compiled = manager._build_default_graph(camp, checkpointer=None)
            assert compiled is not None
            assert hasattr(compiled, "astream")
            # Also exercise _get_or_create_graph default path (no graph_factory)
            with patch.object(manager, "_build_default_graph", return_value=compiled):
                g = await manager._get_or_create_graph(camp)
            assert g is compiled

            # Verify _build_x_search_tool wires cost_tracker, thread_id, backend, grok_model
            from openxagent.tools.search.x_search import XSearchTool

            x_tool: Any = manager._build_x_search_tool(XSearchTool, camp.thread_id)
            assert getattr(x_tool, "_thread_id", None) == camp.thread_id
            assert getattr(x_tool, "_cost_tracker", None) is manager.cost_tracker

            # Verify _build_supervisor forwards campaign budget_cap_usd
            from openxagent.agents._rule_engine import _RuleEngine
            from openxagent.agents.supervisor import Supervisor

            camp.config.budget_cap_usd = 12.5
            sup: Any = manager._build_supervisor(
                Supervisor,
                _RuleEngine(Path("config/routing-v1.0.yaml")),
                None,
                camp,
            )
            assert sup._cost_cap_usd == pytest.approx(12.5)
        finally:
            await manager.shutdown()


# ---------------------------------------------------------------------------
# Pipeline execution, messages projection, events, concurrency, and budget race
# ---------------------------------------------------------------------------


class TestManagerPipelineAndWorkflowErrors:
    """Cover streaming errors, message projections, event cap, delete cancel, and review paths."""

    @pytest.mark.asyncio
    async def test_pipeline_step_budget_capped_generic_error_and_message_projection(
        self, tmp_path: Path
    ) -> None:
        class _BudgetGraph:
            async def astream(self, *_args: Any, **_kw: Any) -> AsyncIterator[dict[str, object]]:
                yield {
                    "scout": {
                        "messages": [
                            SimpleNamespace(
                                additional_kwargs={
                                    "alternatives": [
                                        {"title": "Angle A", "angle": "Sharp hook"},
                                    ]
                                },
                                content='{"signals": [{"keyword": "AI", "platform": "x"}]}',
                            ),
                            SimpleNamespace(additional_kwargs={}, content="{broken json"),
                            SimpleNamespace(additional_kwargs={}, content="plain text"),
                        ],
                        "routing_decision": {"next_node": "writer"},
                    }
                }
                yield {
                    "publisher": {
                        "messages": [
                            SimpleNamespace(
                                additional_kwargs={},
                                content=(
                                    '{"receipts": [{"external_id": "99", "status": "dry_run_ok"}]}'
                                ),
                            )
                        ],
                        "publish_receipt": {"external_id": "100", "status": "published"},
                    }
                }
                raise _budget_err()

            async def aget_state(self, _cfg: dict[str, object]) -> object:
                return SimpleNamespace(values={}, tasks=(), next=())

        manager = _make_manager(
            tmp_path,
            graph_factory=lambda _tid, _cfg, _cp: _BudgetGraph(),
        )
        await manager.startup()
        try:
            camp = _seed_campaign(manager, thread_id="t-cap", status="running")
            await manager._run_pipeline_step("t-cap", {"user_demand": "cap me"})
            assert camp.status == "capped"
            assert camp.resumable is True
            assert camp.last_completed_node == "publisher"
            assert camp.scout_signals and camp.scout_signals[0].keyword == "AI"
            assert camp.topic_alternatives and camp.topic_alternatives[0].title == "Angle A"
            assert camp.publish_receipt is not None
            assert camp.publish_receipt.external_id == "100"
            # Verify Defect #7 ordering: node_end(scout) precedes node_start(writer)
            ev_pairs = [(e.type, e.node) for e in camp.pipeline_events]
            assert ev_pairs.index(("node_end", "scout")) < ev_pairs.index(("node_start", "writer"))

            # Generic exception transitions to failed
            class _BrokenGraph:
                async def astream(self, *_a: Any, **_k: Any) -> AsyncIterator[dict[str, object]]:
                    empty: list[dict[str, object]] = []
                    for item in empty:
                        yield item
                    raise RuntimeError("unexpected graph crash")

                async def aget_state(self, _cfg: dict[str, object]) -> object:
                    return SimpleNamespace(values={}, tasks=(), next=())

            manager._graphs["t-fail"] = _BrokenGraph()
            camp_fail = _seed_campaign(manager, thread_id="t-fail", status="running")
            await manager._run_pipeline_step("t-fail", {"user_demand": "boom"})
            assert camp_fail.status == "failed"
            assert "unexpected graph crash" in (camp_fail.error or "")

            # _run_pipeline_step for unknown thread is a safe no-op
            await manager._run_pipeline_step("missing-thread", {})

            # _emit_event caps stored events at _MAX_STORED_EVENTS + subscribe 404
            with pytest.raises(CampaignNotFoundError):
                manager.subscribe("no-such-camp")
            q = manager.subscribe("t-cap")
            for idx in range(_MAX_STORED_EVENTS + 10):
                manager._emit_event(camp, "state_update", message=f"ev-{idx}")
            assert len(camp.pipeline_events) == _MAX_STORED_EVENTS

            # _handle_activity_event caps live_thinking & activity_log and resets on node switch
            manager._handle_activity_event(
                camp,
                ActivityEvent(kind="thinking_delta", node="scout", title="t", delta="A" * 100),
            )
            manager._handle_activity_event(
                camp,
                ActivityEvent(
                    kind="thinking_delta",
                    node="writer",
                    title="t",
                    delta="B" * (_MAX_LIVE_THINKING_CHARS + 50),
                ),
            )
            assert len(camp.live_thinking) == _MAX_LIVE_THINKING_CHARS
            assert set(camp.live_thinking) == {"B"}

            for idx in range(_MAX_ACTIVITY_LOG_ITEMS + 10):
                manager._handle_activity_event(
                    camp,
                    ActivityEvent(kind="activity", node="writer", title=f"act-{idx}"),
                )
            assert len(camp.activity_log) == _MAX_ACTIVITY_LOG_ITEMS

            # _apply_resume_overrides maps provider switch + explicit image/video overrides
            overrides = manager._apply_resume_overrides(
                camp,
                ResumeCampaignRequest(
                    provider="gemini",
                    image_model="gemini-nano-banana-3-pro",
                    video_model="gemini-omni-1.2-flash",
                ),
            )
            assert overrides["llm_provider"] == "gemini"
            assert overrides["reasoning_model"] == "gemini-4-neon"
            assert overrides["image_model"] == "gemini-nano-banana-3-pro"
            assert overrides["video_model"] == "gemini-omni-1.2-flash"

            manager.unsubscribe("t-cap", q)
        finally:
            await manager.shutdown()

    @pytest.mark.asyncio
    async def test_select_topic_review_delete_and_publish_validation_branches(
        self, tmp_path: Path
    ) -> None:
        manager = _make_manager(
            tmp_path,
            graph_factory=lambda _tid, _cfg, _cp: SimpleNamespace(
                astream=MagicMock(),
                aget_state=AsyncMock(side_effect=RuntimeError("no checkpoint")),
            ),
        )
        await manager.startup()
        try:
            # select_topic conflict when status != awaiting_topic
            _seed_campaign(manager, thread_id="t-sel", status="awaiting_review")
            with pytest.raises(CampaignConflictError):
                await manager.select_topic("t-sel", SelectTopicRequest(index=0))

            # select_topic with empty alternatives: fails without custom_title, succeeds with it
            camp_sel = manager._campaigns["t-sel"]
            camp_sel.status = "awaiting_topic"
            camp_sel.topic_alternatives = []
            with pytest.raises(CampaignValidationError, match="no custom_title"):
                await manager.select_topic("t-sel", SelectTopicRequest(index=0))

            with patch.object(manager, "_spawn_pipeline_task"):
                updated = await manager.select_topic(
                    "t-sel",
                    SelectTopicRequest(index=0, custom_title="My Custom Angle"),
                )
            assert updated.selected_topic is not None
            assert updated.selected_topic.title == "My Custom Angle"

            # submit_review conflict + reject decision (no pending interrupt fallback)
            camp_rev = _seed_campaign(manager, thread_id="t-rev", status="running")
            with pytest.raises(CampaignConflictError):
                await manager.submit_review("t-rev", ReviewRequest(decision="reject"))
            camp_rev.status = "awaiting_review"
            rejected = await manager.submit_review(
                "t-rev",
                ReviewRequest(decision="reject", feedback="Off-brand"),
            )
            assert rejected.status == "failed"
            assert rejected.human_approved is False
            assert rejected.error == "Off-brand"

            # publish_campaign empty & whitespace post validation
            _seed_campaign(
                manager,
                thread_id="t-pub-empty",
                status="approved",
                human_approved=True,
                posts=[],
            )
            with pytest.raises(CampaignValidationError, match="no X posts"):
                await manager.publish_campaign("t-pub-empty", PublishCampaignRequest(dry_run=True))

            manager._campaigns["t-pub-empty"].x_thread = XThreadDetail(posts=["   "])
            with pytest.raises(CampaignValidationError, match="is empty"):
                await manager.publish_campaign("t-pub-empty", PublishCampaignRequest(dry_run=True))

            # delete_campaign cancels an active background task cleanly
            async def _hang() -> None:
                await asyncio.sleep(60)

            active_task = asyncio.create_task(_hang())
            _seed_campaign(manager, thread_id="t-del", status="running")
            manager._tasks["t-del"] = active_task
            del_resp = await manager.delete_campaign("t-del")
            assert del_resp.deleted is True
            assert active_task.cancelled()

            # Concurrent PATCH /thread updates leave a consistent persisted thread
            _seed_campaign(manager, thread_id="t-conc", posts=["Init"])
            await asyncio.gather(
                manager.patch_thread("t-conc", PatchThreadRequest(posts=["Edit A"])),
                manager.patch_thread("t-conc", PatchThreadRequest(posts=["Edit B"])),
            )
            final = await manager.get_campaign("t-conc")
            assert final.x_thread is not None
            assert final.x_thread.posts in (["Edit A"], ["Edit B"])
        finally:
            await manager.shutdown()

    @pytest.mark.asyncio
    async def test_polish_media_and_publish_default_paths_and_shared_budget_cap(
        self, tmp_path: Path
    ) -> None:
        tracker = CostTracker(
            config=CostConfig(
                per_run_cap_usd=5.0,
                warn_pct=0.8,
                expected_per_run_min_usd=0.05,
                expected_per_run_max_usd=5.0,
            ),
            db_path=tmp_path / "shared_cost.sqlite",
            global_cap_usd=5.0,
        )
        manager = _make_manager(tmp_path, cost_tracker=tracker, global_budget_cap_usd=5.0)
        await manager.startup()
        try:
            # Polish conflict when no draft
            _seed_campaign(manager, thread_id="t-pol", posts=None)
            with pytest.raises(CampaignConflictError):
                await manager.polish_thread("t-pol", PolishRequest(instruction="Tighten"))

            camp = _seed_campaign(manager, thread_id="t-pol", posts=["Post one", "Post two"])

            # _default_polish full-thread happy path + error branches
            fake_gw = MagicMock()
            fake_gw.complete = AsyncMock(
                return_value=SimpleNamespace(content={"posts": ["Sharper 1", "Sharper 2"]})
            )
            with patch.object(manager, "_build_llm_gateway", return_value=fake_gw):
                res = await manager.polish_thread("t-pol", PolishRequest(instruction="Punchy"))
            assert res.x_thread is not None and res.x_thread.posts == ["Sharper 1", "Sharper 2"]

            # Non-dict JSON, empty single tweet, empty posts list, and in-flight BudgetExceededError
            fake_gw.complete = AsyncMock(return_value=SimpleNamespace(content='["not-a-dict"]'))
            with (
                patch.object(manager, "_build_llm_gateway", return_value=fake_gw),
                pytest.raises(CampaignValidationError, match="JSON object"),
            ):
                await manager._default_polish(camp, ["A"], PolishRequest(instruction="x"))

            fake_gw.complete = AsyncMock(return_value=SimpleNamespace(content='{"post": "   "}'))
            with (
                patch.object(manager, "_build_llm_gateway", return_value=fake_gw),
                pytest.raises(CampaignValidationError, match="empty tweet"),
            ):
                await manager._default_polish(
                    camp, ["A"], PolishRequest(instruction="x", tweet_index=0)
                )

            fake_gw.complete = AsyncMock(return_value=SimpleNamespace(content='{"posts": []}'))
            with (
                patch.object(manager, "_build_llm_gateway", return_value=fake_gw),
                pytest.raises(CampaignValidationError, match="non-empty 'posts'"),
            ):
                await manager._default_polish(camp, ["A"], PolishRequest(instruction="x"))

            fake_gw.complete = AsyncMock(side_effect=_budget_err())
            with (
                patch.object(manager, "_build_llm_gateway", return_value=fake_gw),
                pytest.raises(CampaignBudgetError, match="during polish"),
            ):
                await manager.polish_thread("t-pol", PolishRequest(instruction="capped"))
            assert camp.status == "capped"

            # Shared $5.00 global budget cap blocks a SECOND campaign once spend hits $5.00
            tracker.record_call(thread_id="t-other", agent="visual", cost_usd=4.99)
            _seed_campaign(manager, thread_id="t-second", posts=["Draft"])
            with pytest.raises(CampaignBudgetError, match="before media generation"):
                await manager.regenerate_media(
                    "t-second",
                    RegenerateMediaRequest(kind="image", prompt="hero"),
                )
        finally:
            await manager.shutdown()

    @pytest.mark.asyncio
    async def test_default_media_tool_protocol_fallback_and_publish_errors(
        self, tmp_path: Path
    ) -> None:
        manager = _make_manager(tmp_path)
        await manager.startup()
        try:
            camp = _seed_campaign(
                manager,
                thread_id="t-med",
                status="approved",
                human_approved=True,
                posts=["Hello X"],
            )

            # Callable-only (no generate_image/generate_video) tool fallback -> ok & error
            asset_img = VisualAsset(
                asset_id=uuid4(),
                kind="image",
                uri=f"file://{tmp_path / 'a.png'}",
                mime_type="image/png",
                width_px=640,
                height_px=360,
                prompt="hero",
                provider="openrouter/google/gemini-nano-banana-3",
                cost_usd=0.025,
            )
            asset_vid = VisualAsset(
                asset_id=uuid4(),
                kind="video",
                uri=f"file://{tmp_path / 'a.mp4'}",
                mime_type="video/mp4",
                width_px=1280,
                height_px=720,
                duration_s=4.0,
                prompt="clip",
                provider="openrouter/google/gemini-omni-1.2-flash",
                cost_usd=0.28,
            )

            class _ToolOnlyAdapter:
                def __init__(self, env: object) -> None:
                    self._env = env

                async def __call__(self, _payload: object, *, idempotency_key: str) -> object:
                    _ = idempotency_key
                    return self._env

            ok_img_env = ToolEnvelope[ImageGenOutput](
                ok=True,
                value=ImageGenOutput(asset=asset_img),
                cost=CostBreakdown(llm_usd=0.0, media_usd=0.025, total_usd=0.025),
                latency_ms=10,
                idempotency_key="k1",
                tool_name="openrouter.image",
                tool_version="1.0",
            )
            with patch.object(
                manager, "_instantiate_media_adapter", return_value=_ToolOnlyAdapter(ok_img_env)
            ):
                item_img = await manager._default_generate_image(
                    camp, RegenerateMediaRequest(kind="image", prompt="hero", style="editorial")
                )
            assert item_img.kind == "image"

            fail_env = SimpleNamespace(ok=False, value=None, error=SimpleNamespace(message="bad"))
            with (
                patch.object(
                    manager, "_instantiate_media_adapter", return_value=_ToolOnlyAdapter(fail_env)
                ),
                pytest.raises(MediaGenerationError, match="bad"),
            ):
                await manager._default_generate_image(
                    camp, RegenerateMediaRequest(kind="image", prompt="hero")
                )

            ok_vid_env = ToolEnvelope[ImageGenOutput](
                ok=True,
                value=ImageGenOutput(asset=asset_vid),
                cost=CostBreakdown(llm_usd=0.0, media_usd=0.28, total_usd=0.28),
                latency_ms=10,
                idempotency_key="k2",
                tool_name="openrouter.video",
                tool_version="1.0",
            )
            with patch.object(
                manager, "_instantiate_media_adapter", return_value=_ToolOnlyAdapter(ok_vid_env)
            ):
                item_vid = await manager._default_generate_video(
                    camp, RegenerateMediaRequest(kind="video", prompt="clip", style="cinematic")
                )
            assert item_vid.kind == "video"

            with (
                patch.object(
                    manager, "_instantiate_media_adapter", return_value=_ToolOnlyAdapter(fail_env)
                ),
                pytest.raises(MediaGenerationError, match="bad"),
            ):
                await manager._default_generate_video(
                    camp, RegenerateMediaRequest(kind="video", prompt="clip")
                )

            # _invoke_media_generator translates in-flight BudgetExceededError & generic Exception
            with (
                patch.object(manager, "_default_generate_image", side_effect=_budget_err()),
                pytest.raises(CampaignBudgetError),
            ):
                await manager._invoke_media_generator(
                    camp, RegenerateMediaRequest(kind="image", prompt="x")
                )
            with (
                patch.object(manager, "_default_generate_image", side_effect=RuntimeError("boom")),
                pytest.raises(MediaGenerationError, match="boom"),
            ):
                await manager._invoke_media_generator(
                    camp, RegenerateMediaRequest(kind="image", prompt="x")
                )

            # _default_publish_x error branches: CredentialsMissing, generic error, non-ok envelope
            class _FakeXPub:
                def __init__(self, outcome: object) -> None:
                    self._outcome = outcome

                async def __call__(self, _payload: object, *, idempotency_key: str) -> object:
                    _ = idempotency_key
                    if isinstance(self._outcome, BaseException):
                        raise self._outcome
                    return self._outcome

            cred_err = CredentialsMissingError(
                ErrorEnvelope(
                    code="tool.publisher.x.credentials_missing",
                    message="no creds",
                    severity="high",
                    retryable=False,
                    occurred_at=datetime.now(UTC),
                )
            )
            with (
                patch("openxagent.tools.publishing.x.XPublisher", lambda: _FakeXPub(cred_err)),
                pytest.raises(PublishExecutionError) as exc_cred,
            ):
                await manager._default_publish_x(camp, False, "k-live")
            assert exc_cred.value.code == "credentials_missing"

            with (
                patch(
                    "openxagent.tools.publishing.x.XPublisher",
                    lambda: _FakeXPub(RuntimeError("network down")),
                ),
                pytest.raises(PublishExecutionError, match="network down"),
            ):
                await manager._default_publish_x(camp, False, "k-live")

            non_ok_auth = ToolEnvelope[PublisherOutputEnvelope](
                ok=False,
                error=ErrorEnvelope(
                    code="auth_failed",
                    message="bad credential",
                    severity="high",
                    retryable=False,
                    occurred_at=datetime.now(UTC),
                ),
                cost=CostBreakdown(llm_usd=0.0, total_usd=0.0),
                latency_ms=1,
                idempotency_key="k-live",
                tool_name="publisher.x",
                tool_version="1.0",
            )
            with (
                patch("openxagent.tools.publishing.x.XPublisher", lambda: _FakeXPub(non_ok_auth)),
                pytest.raises(PublishExecutionError) as exc_auth,
            ):
                await manager._default_publish_x(camp, False, "k-live")
            assert exc_auth.value.code == "credentials_missing"

            ok_receipt = PublishReceipt(
                platform="x",
                external_id="x-1",
                status="dry_run_ok",
                cost_usd=0.0,
                latency_ms=1,
                idempotency_key="k-dry",
                trace=TraceMetadata.unset(),
            )
            ok_pub_env = ToolEnvelope[PublisherOutputEnvelope](
                ok=True,
                value=PublisherOutputEnvelope(receipt=ok_receipt),
                cost=CostBreakdown(llm_usd=0.0, total_usd=0.0),
                latency_ms=1,
                idempotency_key="k-dry",
                tool_name="publisher.x",
                tool_version="1.0",
            )
            with (
                patch("openxagent.tools.publishing.x.XPublisher", lambda: _FakeXPub(ok_pub_env)),
                patch("openxagent.web.manager._parse_publish_receipt", return_value=None),
                pytest.raises(PublishExecutionError, match="invalid receipt"),
            ):
                await manager._default_publish_x(camp, True, "k-dry")
        finally:
            await manager.shutdown()


# ---------------------------------------------------------------------------
# FastAPI Routes, Media Range Serving, WebSocket Lifecycle, and SPA Security
# ---------------------------------------------------------------------------


def _isolate_default_data_env(monkeypatch: pytest.MonkeyPatch, root: Path) -> None:
    """Point all Settings runtime storage env vars at *root* and disable dotenv."""
    monkeypatch.setattr("openxagent.web.app.load_dotenv", lambda **_kw: False)
    for var, target in (
        ("OPENXAGENT_DATA_DIR", root),
        ("OPENXAGENT_CAMPAIGNS_DB_PATH", root / "campaigns.sqlite"),
        ("OPENXAGENT_CHECKPOINTER__SQLITE_PATH", root / "checkpoints.sqlite"),
        ("OPENXAGENT_COST_LEDGER_PATH", root / "cost_ledger.sqlite"),
        ("OPENXAGENT_DRAFTS_DIR", root / "drafts"),
        ("OPENXAGENT_CHROMA_PATH", root / "chroma"),
        ("OPENXAGENT_X_TOKEN_STORE_PATH", root / "x_tokens.sqlite"),
    ):
        monkeypatch.setenv(var, str(target))


class TestRoutesAndAppEdgeCases:
    """Cover ``_raise_http``, malformed HTTP Ranges, 0-byte media, WS cleanup, and SPA guards."""

    def test_raise_http_mappings_and_range_parser_edges(self, tmp_path: Path) -> None:
        with pytest.raises(HTTPException) as exc_media:
            _raise_http(MediaGenerationError("upstream down"))
        assert exc_media.value.status_code == 502

        with pytest.raises(HTTPException) as exc_pub:
            _raise_http(PublishExecutionError("x 500", code="publish_failed"))
        assert exc_pub.value.status_code == 502

        with pytest.raises(HTTPException) as exc_unhandled:
            _raise_http(RuntimeError("sensitive-internal-secret-path"))
        assert exc_unhandled.value.status_code == 500
        assert "sensitive-internal-secret-path" not in str(exc_unhandled.value.detail)

        # _parse_byte_range edge cases
        assert _parse_byte_range("items=0-5", 100) is None
        assert _parse_byte_range("bytes=5", 100) is None
        assert _parse_byte_range("bytes=-", 100) is None
        assert _parse_byte_range("bytes=-0", 100) is None
        assert _parse_byte_range("bytes=-10", 100) == (90, 99)
        assert _parse_byte_range("bytes=10-", 100) == (10, 99)
        assert _parse_byte_range("bytes=80-10", 100) is None
        assert _detect_mime_type(tmp_path / "blob.unknownext123") == "application/octet-stream"

    def test_default_create_app_uses_isolated_settings_without_static_index(
        self,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        """Verify create_app(manager=None) initializes cleanly against isolated Settings paths."""
        from openxagent.settings import get_settings

        static_dir = tmp_path / "static"
        static_dir.mkdir()
        _isolate_default_data_env(monkeypatch, tmp_path / "default_app_data")
        get_settings.cache_clear()
        try:
            app_default = create_app(static_dir=static_dir)
            assert app_default.state.campaign_manager is not None
        finally:
            get_settings.cache_clear()

    def test_routes_media_ws_and_static_traversal(self, tmp_path: Path) -> None:
        # Static asset helper traversal & symlink escape
        static_dir = tmp_path / "static"
        static_dir.mkdir()
        outside = tmp_path / "secret.txt"
        outside.write_text("secret", encoding="utf-8")
        symlink = static_dir / "escape.txt"
        symlink.symlink_to(outside)

        assert _resolve_static_asset(static_dir, "../secret.txt") is None
        assert _resolve_static_asset(static_dir, ".env") is None
        assert _resolve_static_asset(static_dir, "escape.txt") is None

        manager = _make_manager(tmp_path)
        images_dir = manager.drafts_dir / "images"
        images_dir.mkdir(parents=True, exist_ok=True)
        (images_dir / "empty.png").write_bytes(b"")
        (images_dir / "sample.png").write_bytes(b"0123456789ABCDEF")
        (images_dir / "sample.bin").write_bytes(b"0123456789ABCDEF")

        app = create_app(manager=manager, static_dir=static_dir)
        with TestClient(app) as client:
            # Missing index.html serves placeholder HTML
            resp_root = client.get("/")
            assert resp_root.status_code == 200
            assert "openxagent X Studio API" in resp_root.text

            # Static traversal rejected with 400
            assert client.get("/%2e%2e/secret.txt").status_code == 400

            # Media 404, 0-byte 200, malformed Range 416, and disallowed extension 400
            assert client.get("/api/media/images/missing.png").status_code == 404
            r_empty = client.get("/api/media/images/empty.png")
            assert r_empty.status_code == 200 and r_empty.content == b""

            r_bad_range = client.get(
                "/api/media/images/sample.png", headers={"Range": "bytes=abc-def"}
            )
            assert r_bad_range.status_code == 416
            r_ok = client.get("/api/media/images/sample.png")
            assert (
                r_ok.status_code == 200
                and r_ok.content == b"0123456789ABCDEF"
                and r_ok.headers["cache-control"] == "private, no-store"
            )
            assert client.get("/api/media/images/sample.bin").status_code == 400

            # Route 404 translations across endpoints (resume, patch, polish, regen, review, etc.)
            assert client.get("/api/campaigns/nope").status_code == 404
            assert client.post("/api/campaigns/nope/resume", json={}).status_code == 404
            assert (
                client.post("/api/campaigns/nope/select-topic", json={"index": 0}).status_code
                == 404
            )
            assert (
                client.patch("/api/campaigns/nope/thread", json={"posts": ["hi"]}).status_code
                == 404
            )
            assert (
                client.post("/api/campaigns/nope/polish", json={"instruction": "x"}).status_code
                == 404
            )
            assert (
                client.post(
                    "/api/campaigns/nope/media/regenerate",
                    json={"kind": "image", "prompt": "hero"},
                ).status_code
                == 404
            )
            assert (
                client.post("/api/campaigns/nope/review", json={"decision": "approve"}).status_code
                == 404
            )
            assert (
                client.post("/api/campaigns/nope/publish", json={"dry_run": True}).status_code
                == 404
            )
            assert client.delete("/api/campaigns/nope").status_code == 404

            # HMAC reject tampering returns 403
            r_hmac = client.get("/api/campaigns/nope/reject?key=k1&token=bad-token")
            assert r_hmac.status_code == 403

            # WebSocket connect -> receives snapshot -> disconnect cleans up _subscribers
            _seed_campaign(manager, thread_id="ws-camp", posts=["Hello"])
            with client.websocket_connect("/api/campaigns/ws-camp/stream") as ws:
                snap = ws.receive_json()
                assert snap["type"] == "snapshot"
                assert "Connected" in snap["message"]
                assert snap["data"]["status"] == "awaiting_review"
                assert "cost" in snap["data"]
                assert "activity_log" in snap["data"]
                assert "live_thinking" in snap["data"]
            assert "ws-camp" not in manager._subscribers


class TestOnDemandSafetyCoverage:
    """Cover default SafetyAgent path, global budget cap 402, fail-closed, and edit re-eval."""

    @pytest.mark.asyncio
    async def test_default_on_demand_safety_uses_low_thinking_and_respects_global_cap(
        self, tmp_path: Path
    ) -> None:
        manager = _make_manager(tmp_path, global_budget_cap_usd=5.0)
        await manager.startup()
        try:
            camp = _seed_campaign(
                manager,
                thread_id="t-default-safe",
                status="capped",
                posts=["Clean X post about Python 3.14."],
            )
            camp.safety = None
            camp.error = "Per-campaign cap hit"

            gateway_calls: list[dict[str, object]] = []
            fake_gateway = SimpleNamespace(cost_tracker=manager.cost_tracker)

            def _capture_gateway(**kwargs: object) -> Any:
                gateway_calls.append(dict(kwargs))
                return fake_gateway

            class _FakeSafetyAgent:
                def __init__(self, **_kwargs: object) -> None:
                    pass

                async def __call__(self, state: dict[str, Any]) -> dict[str, Any]:
                    assert state["current_draft"].x_thread.thread_posts == [
                        "Clean X post about Python 3.14."
                    ]
                    return {
                        "safety_report": SafetyOutput(
                            passed=True,
                            risk_score=0.02,
                            flags=[],
                            recommended_action="approve",
                            trace=TraceMetadata(
                                run_id=uuid4(),
                                node_name="safety",
                                iteration=0,
                                cost=CostBreakdown(llm_usd=0.005, total_usd=0.005),
                                latency_ms=12,
                            ),
                        )
                    }

            with (
                patch.object(manager, "_build_llm_gateway", side_effect=_capture_gateway),
                patch("openxagent.agents.safety.SafetyAgent", _FakeSafetyAgent),
            ):
                approved = await manager.submit_review(
                    "t-default-safe", ReviewRequest(decision="approve")
                )

            assert approved.status == "approved"
            assert approved.human_approved is True
            assert approved.safety is not None and approved.safety.passed is True
            assert gateway_calls[0]["thinking_level"] == "low"

            # Global budget exhausted -> on-demand safety BudgetExceededError maps to 402
            camp_budget = _seed_campaign(
                manager,
                thread_id="t-global-cap",
                status="capped",
                posts=["Another tweet"],
            )
            camp_budget.safety = None
            with pytest.raises(BudgetExceededError):
                manager.cost_tracker.record_call("other-thread", "writer", 5.5)

            class _BudgetFailSafetyAgent:
                def __init__(self, **_kwargs: object) -> None:
                    pass

                async def __call__(self, _state: dict[str, Any]) -> dict[str, Any]:
                    raise _budget_err()

            with (
                patch.object(manager, "_build_llm_gateway", return_value=fake_gateway),
                patch("openxagent.agents.safety.SafetyAgent", _BudgetFailSafetyAgent),
                pytest.raises(CampaignBudgetError, match="safety verification"),
            ):
                await manager.submit_review("t-global-cap", ReviewRequest(decision="approve"))
            assert manager._global_budget_cap_usd == 5.0
        finally:
            await manager.shutdown()

    @pytest.mark.asyncio
    async def test_unparseable_safety_fails_closed_and_edited_posts_reevaluate(
        self, tmp_path: Path
    ) -> None:
        async def _bad_payload(_campaign: CampaignDetail) -> Any:
            return {"not_a_safety_object": True}

        manager = _make_manager(tmp_path / "bad", safety_evaluator=_bad_payload)
        await manager.startup()
        try:
            camp = _seed_campaign(
                manager,
                thread_id="t-unparseable",
                status="capped",
                posts=["Draft text"],
            )
            camp.safety = None
            with pytest.raises(CampaignConflictError, match="failed safety checks"):
                await manager.submit_review("t-unparseable", ReviewRequest(decision="approve"))
            updated = await manager.get_campaign("t-unparseable")
            assert updated.human_approved is False
            assert updated.safety is not None
            assert updated.safety.passed is False
            assert updated.safety.recommended_action == "block"
        finally:
            await manager.shutdown()

        # Previously failed safety re-evaluates and succeeds once edited draft passes
        async def _clean_if_fixed(campaign: CampaignDetail) -> SafetyDetail:
            assert campaign.x_thread is not None
            ok = "BAD" not in campaign.x_thread.posts[0]
            return SafetyDetail(
                passed=ok,
                risk_score=0.05 if ok else 0.9,
                recommended_action="approve" if ok else "block",
                flags=[],
            )

        manager2 = _make_manager(tmp_path / "reeval", safety_evaluator=_clean_if_fixed)
        await manager2.startup()
        try:
            camp2 = _seed_campaign(
                manager2,
                thread_id="t-reeval",
                status="capped",
                posts=["BAD tweet"],
                safety_passed=False,
            )
            res = await manager2.submit_review(
                "t-reeval",
                ReviewRequest(decision="approve", edited_posts=["Clean fixed tweet"]),
            )
            assert res.status == "approved"
            assert res.human_approved is True
            assert res.safety is not None and res.safety.passed is True
            assert camp2.x_thread is not None and camp2.x_thread.posts == ["Clean fixed tweet"]
        finally:
            await manager2.shutdown()

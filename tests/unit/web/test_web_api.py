"""Comprehensive offline tests for the openxagent FastAPI Web Backend & API.

Covers every REST endpoint, real LangGraph interrupt()/Command(resume=...) flow,
WebSocket live event streaming, inline tweet edits, AI polish, media regeneration,
HMAC deep-link verification, path-traversal guards + HTTP Range MP4 streaming,
X Dry-Run / Live publish gates, persistent SQLite restart recovery, budget cap
enforcement, and SPA fallback routing — all with $0.00 OpenRouter spend.
"""

from __future__ import annotations

import asyncio
import sqlite3
import time
from typing import Any, TypedDict
from uuid import uuid4

from fastapi.testclient import TestClient
from langgraph.checkpoint.memory import MemorySaver
from langgraph.graph import END, StateGraph
from langgraph.types import interrupt
import pytest

from openxagent.config.models import CostConfig
from openxagent.models.activity import emit_activity
from openxagent.models.base import CostBreakdown, TraceMetadata
from openxagent.models.errors import BudgetExceededError
from openxagent.models.safety import SafetyOutput
from openxagent.observability.cost import CostTracker
from openxagent.tools.notifications import generate_hmac_token, verify_hmac_token
from openxagent.web.app import create_app
from openxagent.web.manager import CampaignManager, PublishExecutionError
from openxagent.web.schemas import (
    DEFAULT_IMAGE_MODEL,
    DEFAULT_REASONING_MODEL,
    DEFAULT_VIDEO_MODEL,
    CampaignConfig,
    CampaignDetail,
    CampaignStatus,
    MediaAssetItem,
    PublishReceiptItem,
    RegenerateMediaRequest,
    SafetyDetail,
    SafetyFlagItem,
    XThreadDetail,
    utc_now_iso,
)

# ---------------------------------------------------------------------------
# Deterministic real LangGraph StateGraph fixture (real interrupt + resume)
# ---------------------------------------------------------------------------


def _keep_latest(prev: Any, new: Any) -> Any:
    return new if new is not None else prev


class _FakeGraphState(TypedDict, total=False):
    user_demand: str
    pause_for_topic_selection: bool
    scout_signals: list[dict[str, Any]]
    topic_alternatives: list[dict[str, Any]]
    topic_proposal: dict[str, Any]
    current_draft: dict[str, Any]
    visual_assets: dict[str, Any]
    critic_history: list[dict[str, Any]]
    safety_report: dict[str, Any]
    human_approved: bool | None
    revision_requested: bool
    revision_feedback: str


def _make_discovery_nodes(
    thread_id: str,
    cost_tracker: CostTracker,
    step_delay_s: float,
) -> tuple[Any, Any, Any]:
    """Create scout, topic, and topic_checkpoint nodes for the test StateGraph."""

    async def scout_node(state: _FakeGraphState) -> dict[str, Any]:
        if step_delay_s > 0:
            await asyncio.sleep(step_delay_s)
        cost_tracker.record_call(
            thread_id=thread_id,
            agent="scout",
            cost_usd=0.012,
            model=DEFAULT_REASONING_MODEL,
            modality="text",
        )
        return {
            "scout_signals": [
                {
                    "keyword": state.get("user_demand", "AI")[:24],
                    "platform": "x",
                    "virality_score": 0.88,
                    "sentiment_score": 0.45,
                    "sample_posts": ["Big launch today on X!"],
                }
            ]
        }

    async def topic_node(state: _FakeGraphState) -> dict[str, Any]:
        demand = state.get("user_demand", "AI Agents")
        alts = [
            {
                "title": f"Angle 1: {demand} benchmarks",
                "angle": "Lead with crisp numbers",
                "rationale": "High bookmark rate on X",
                "virality_score": 0.91,
                "mood_alignment": 0.6,
                "projected_engagement": 24000.0,
                "citations": [
                    {
                        "url": "https://x.com/example/status/1",
                        "title": "X benchmark thread",
                        "snippet": "Real latency numbers",
                        "source_type": "x",
                    }
                ],
            },
            {
                "title": f"Angle 2: Contrarian take on {demand}",
                "angle": "Challenge conventional wisdom",
                "rationale": "Drives reply threads",
                "virality_score": 0.85,
                "mood_alignment": 0.3,
                "projected_engagement": 18500.0,
                "citations": [],
            },
            {
                "title": f"Angle 3: 60-second playbook for {demand}",
                "angle": "Actionable checklist",
                "rationale": "Strong repost velocity",
                "virality_score": 0.82,
                "mood_alignment": 0.7,
                "projected_engagement": 15000.0,
                "citations": [],
            },
        ]
        return {"topic_alternatives": alts, "topic_proposal": alts[0]}

    async def topic_checkpoint_node(state: _FakeGraphState) -> dict[str, Any]:
        if not state.get("pause_for_topic_selection", True):
            return {}
        alts = state.get("topic_alternatives", [])
        decision = interrupt(
            {
                "kind": "topic_selection",
                "alternatives": alts,
                "idempotency_key": f"{thread_id}:topic:0",
            }
        )
        idx = (
            getattr(decision, "selected_index", None)
            if not isinstance(decision, dict)
            else decision.get("selected_index", 0)
        )
        custom_title = (
            getattr(decision, "custom_title", None)
            if not isinstance(decision, dict)
            else decision.get("custom_title")
        )
        chosen = dict(alts[idx or 0])
        if custom_title:
            chosen["title"] = custom_title
        return {"topic_proposal": chosen}

    return scout_node, topic_node, topic_checkpoint_node


def _make_review_nodes(thread_id: str, safety_passes: bool) -> tuple[Any, Any, Any]:
    """Create critic/safety, human interrupt, and editor revision nodes."""

    async def critic_safety_node(_state: _FakeGraphState) -> dict[str, Any]:
        return {
            "critic_history": [
                {
                    "iteration": 1,
                    "overall_score": 91.5,
                    "weighted_average": 91.5,
                    "quality_band": "green",
                    "rubric": [
                        {
                            "dimension": "engagement_potential",
                            "weight": 0.25,
                            "score": 94.0,
                            "rationale": "Strong hook and clear numeric proof.",
                        }
                    ],
                    "rubric_failures": [],
                    "revise_suggestions": ["Consider adding one concrete chart."],
                    "factual_accuracy_pct": 98.0,
                }
            ],
            "safety_report": {
                "passed": safety_passes,
                "risk_score": 0.04 if safety_passes else 0.85,
                "recommended_action": "approve" if safety_passes else "block",
                "flags": (
                    []
                    if safety_passes
                    else [
                        {
                            "category": "policy_risk",
                            "severity": "high",
                            "description": "Blocked policy test flag",
                            "source_text_snippet": "unsafe claim",
                        }
                    ]
                ),
            },
        }

    async def human_node(_state: _FakeGraphState) -> dict[str, Any]:
        ikey = f"{thread_id}:human:0"
        decision = interrupt(
            {
                "kind": "human_review",
                "idempotency_key": ikey,
                "platform": "x",
            }
        )
        approved = bool(getattr(decision, "approved", False))
        hmac_token = getattr(decision, "hmac_token", None)
        feedback = getattr(decision, "feedback", None)
        sentiment = getattr(feedback, "sentiment", "reject") if feedback is not None else "approve"

        if approved:
            if not verify_hmac_token(
                ikey,
                hmac_token,
                thread_id=thread_id,
                decision="approve",
            ):
                return {"human_approved": False, "revision_requested": False}
            return {"human_approved": True, "revision_requested": False}
        if sentiment == "revise":
            return {
                "human_approved": False,
                "revision_requested": True,
                "revision_feedback": getattr(feedback, "free_text", "Revise"),
            }
        return {"human_approved": False, "revision_requested": False}

    async def editor_node(state: _FakeGraphState) -> dict[str, Any]:
        fb = state.get("revision_feedback", "Tighten copy")
        posts = list(state.get("current_draft", {}).get("x_thread", {}).get("thread_posts", []))
        if posts:
            posts[0] = f"{posts[0][:220]} [Revised: {fb[:30]}]"
        return {
            "current_draft": {
                "draft_markdown": "\n\n---\n\n".join(posts),
                "x_thread": {"thread_posts": posts, "hashtags": ["#AI"]},
            },
            "revision_requested": False,
        }

    return critic_safety_node, human_node, editor_node


def _build_fake_langgraph(
    thread_id: str,
    config: CampaignConfig,
    _checkpointer: object,
    *,
    cost_tracker: CostTracker,
    drafts_dir_images: Any,
    safety_passes: bool = True,
    step_delay_s: float = 0.0,
) -> Any:
    """Build a genuine compiled LangGraph using real ``interrupt()`` & ``MemorySaver``."""
    sample_png = drafts_dir_images / f"{thread_id}_hero.png"
    sample_png.parent.mkdir(parents=True, exist_ok=True)
    if not sample_png.exists():
        sample_png.write_bytes(b"\x89PNG\r\n\x1a\n" + b"\x00" * 32)

    scout_node, topic_node, topic_checkpoint_node = _make_discovery_nodes(
        thread_id, cost_tracker, step_delay_s
    )
    critic_safety_node, human_node, editor_node = _make_review_nodes(thread_id, safety_passes)

    async def writer_node(state: _FakeGraphState) -> dict[str, Any]:
        if step_delay_s > 0:
            await asyncio.sleep(step_delay_s)
        title = state.get("topic_proposal", {}).get("title", "AI Thread")
        posts = [
            f"1/ {title} — here is what actually matters #AI #BuildInPublic",
            "2/ Cut latency by 42% with async SQLite checkpoints and zero-bloat prompts.",
            "3/ Full breakdown below. Bookmark this thread for your next launch.",
        ]
        if config.mode == "single":
            posts = [posts[0]]
        cost_tracker.record_call(
            thread_id=thread_id,
            agent="writer",
            cost_usd=0.025,
            model=DEFAULT_REASONING_MODEL,
            modality="text",
        )
        return {
            "current_draft": {
                "draft_markdown": "\n\n---\n\n".join(posts),
                "x_thread": {
                    "thread_posts": posts,
                    "hashtags": ["#AI", "#BuildInPublic"],
                    "estimated_impressions": 32000,
                },
            }
        }

    async def visual_node(_state: _FakeGraphState) -> dict[str, Any]:
        if not config.generate_images:
            return {}
        cost_tracker.record_call(
            thread_id=thread_id,
            agent="visual",
            cost_usd=0.025,
            model=DEFAULT_IMAGE_MODEL,
            modality="image",
        )
        return {
            "visual_assets": {
                "assets": [
                    {
                        "asset_id": str(uuid4()),
                        "kind": "image",
                        "uri": str(sample_png),
                        "mime_type": "image/png",
                        "width_px": 1280,
                        "height_px": 720,
                        "prompt": "Minimal obsidian X hero graphic",
                        "provider": f"openrouter/{DEFAULT_IMAGE_MODEL}",
                        "cost_usd": 0.025,
                        "attached_tweet_index": 0,
                    }
                ]
            }
        }

    def route_after_human(state: _FakeGraphState) -> str:
        return "editor" if state.get("revision_requested") else str(END)

    sg = StateGraph(_FakeGraphState)
    for name, fn in (
        ("scout", scout_node),
        ("topic", topic_node),
        ("topic_checkpoint", topic_checkpoint_node),
        ("writer", writer_node),
        ("visual", visual_node),
        ("critic_safety", critic_safety_node),
        ("human", human_node),
        ("editor", editor_node),
    ):
        sg.add_node(name, fn)
    sg.set_entry_point("scout")
    for src, dst in (
        ("scout", "topic"),
        ("topic", "topic_checkpoint"),
        ("topic_checkpoint", "writer"),
        ("writer", "visual"),
        ("visual", "critic_safety"),
        ("critic_safety", "human"),
        ("editor", "human"),
    ):
        sg.add_edge(src, dst)
    sg.add_conditional_edges("human", route_after_human, {"editor": "editor", str(END): str(END)})
    return sg.compile(checkpointer=MemorySaver())


def _wait_for_status(
    client: TestClient,
    thread_id: str,
    expected: set[str],
    *,
    timeout_s: float = 5.0,
) -> dict[str, Any]:
    """Poll ``GET /api/campaigns/{thread_id}`` briefly until campaign reaches an expected status."""
    deadline = time.monotonic() + timeout_s
    last: dict[str, Any] = {}
    while time.monotonic() < deadline:
        resp = client.get(f"/api/campaigns/{thread_id}")
        assert resp.status_code == 200
        raw = resp.json()
        assert isinstance(raw, dict)
        last = dict(raw)
        if last["status"] in expected:
            return last
        time.sleep(0.02)
    pytest.fail(f"Timed out waiting for status in {expected}; last={last.get('status')}")


def _make_manager(
    tmp_path: Any,
    *,
    safety_passes: bool = True,
    step_delay_s: float = 0.0,
    global_cap_usd: float = 5.0,
    x_live_creds_missing: bool = False,
    gemini_configured: bool = True,
    catalog_service: Any = None,
    safety_evaluator: Any = None,
    hmac_generator: Any = None,
) -> CampaignManager:
    """Create a fully isolated offline CampaignManager with real SQLite + real LangGraph."""
    drafts_dir = tmp_path / "drafts"
    (drafts_dir / "images").mkdir(parents=True, exist_ok=True)
    (drafts_dir / "videos").mkdir(parents=True, exist_ok=True)

    cost_cfg = CostConfig(
        per_run_cap_usd=global_cap_usd,
        warn_pct=0.80,
        expected_per_run_min_usd=0.05,
        expected_per_run_max_usd=global_cap_usd,
    )
    tracker = CostTracker(
        config=cost_cfg,
        db_path=tmp_path / "cost_ledger.sqlite",
        global_cap_usd=global_cap_usd,
    )

    def graph_factory(tid: str, cfg: CampaignConfig, cp: object) -> Any:
        return _build_fake_langgraph(
            tid,
            cfg,
            cp,
            cost_tracker=tracker,
            drafts_dir_images=drafts_dir / "images",
            safety_passes=safety_passes,
            step_delay_s=step_delay_s,
        )

    async def fake_polish(
        posts: list[str],
        instruction: str,
        tweet_index: int | None,
        tid: str,
    ) -> list[str]:
        tracker.record_call(
            thread_id=tid,
            agent="polish",
            cost_usd=0.004,
            model=DEFAULT_REASONING_MODEL,
            modality="text",
        )
        updated = list(posts)
        if tweet_index is not None:
            updated[tweet_index] = f"[Polished: {instruction}] {updated[tweet_index]}"[:280]
            return updated
        return [f"[Polished: {instruction}] {p}"[:280] for p in updated]

    async def fake_image_gen(
        req: RegenerateMediaRequest,
        tid: str,
        ddir: Any,
    ) -> MediaAssetItem:
        fname = f"regen_{uuid4().hex[:8]}.png"
        (ddir / "images" / fname).write_bytes(b"\x89PNG\r\n\x1a\n" + b"\x01" * 16)
        tracker.record_call(
            thread_id=tid,
            agent="visual",
            cost_usd=0.025,
            model=DEFAULT_IMAGE_MODEL,
            modality="image",
        )
        return MediaAssetItem(
            asset_id=req.asset_id or str(uuid4()),
            kind="image",
            url=f"/api/media/images/{fname}",
            filename=fname,
            mime_type="image/png",
            width_px=1024,
            height_px=576,
            prompt=req.prompt,
            style=req.style,
            aspect_ratio=req.aspect_ratio,
            provider=f"openrouter/{DEFAULT_IMAGE_MODEL}",
            cost_usd=0.025,
            attached_tweet_index=req.attached_tweet_index,
        )

    async def fake_video_gen(
        req: RegenerateMediaRequest,
        tid: str,
        ddir: Any,
    ) -> MediaAssetItem:
        fname = f"clip_{uuid4().hex[:8]}.mp4"
        (ddir / "videos" / fname).write_bytes(b"0123456789abcdefghij0123456789")
        tracker.record_call(
            thread_id=tid,
            agent="visual",
            cost_usd=0.12,
            model=DEFAULT_VIDEO_MODEL,
            modality="video",
        )
        return MediaAssetItem(
            asset_id=req.asset_id or str(uuid4()),
            kind="video",
            url=f"/api/media/videos/{fname}",
            filename=fname,
            mime_type="video/mp4",
            width_px=1280,
            height_px=720,
            duration_s=4.0,
            prompt=req.prompt,
            style=req.style,
            aspect_ratio=req.aspect_ratio,
            provider=f"openrouter/{DEFAULT_VIDEO_MODEL}",
            cost_usd=0.12,
            attached_tweet_index=req.attached_tweet_index,
        )

    async def fake_x_publish(
        campaign: Any,
        dry_run: bool,
        idempotency_key: str,
    ) -> PublishReceiptItem:
        if not dry_run and x_live_creds_missing:
            raise PublishExecutionError(
                "X API credentials missing",
                code="credentials_missing",
            )
        status = "dry_run_ok" if dry_run else "published"
        ext_id = f"dry_{campaign.thread_id}" if dry_run else f"189000{campaign.thread_id[-4:]}"
        url = None if dry_run else f"https://x.com/openxagent/status/{ext_id}"
        return PublishReceiptItem(
            platform="x",
            external_id=ext_id,
            url=url,
            status=status,
            dry_run=dry_run,
            idempotency_key=idempotency_key,
            tweet_urls=[url] if url else [],
        )

    async def default_offline_safety(_campaign: CampaignDetail) -> SafetyDetail:
        if safety_passes:
            return SafetyDetail(
                passed=True,
                risk_score=0.05,
                recommended_action="approve",
                flags=[],
            )
        return SafetyDetail(
            passed=False,
            risk_score=0.92,
            recommended_action="block",
            flags=[
                SafetyFlagItem(
                    category="policy_risk",
                    severity="high",
                    description="Blocked by test safety gate",
                )
            ],
        )

    return CampaignManager(
        campaigns_db_path=tmp_path / "campaigns.sqlite",
        checkpoints_db_path=tmp_path / "checkpoints.sqlite",
        cost_ledger_db_path=tmp_path / "cost_ledger.sqlite",
        drafts_dir=drafts_dir,
        global_budget_cap_usd=global_cap_usd,
        cost_tracker=tracker,
        graph_factory=graph_factory,
        polish_fn=fake_polish,
        image_generator=fake_image_gen,
        video_generator=fake_video_gen,
        x_publish_fn=fake_x_publish,
        safety_evaluator=safety_evaluator or default_offline_safety,
        hmac_generator=hmac_generator,
        env_status_fn=lambda: (True, gemini_configured, not x_live_creds_missing),
        catalog_service=catalog_service,
    )


# ---------------------------------------------------------------------------
# 1. Health & SPA Static Routing
# ---------------------------------------------------------------------------


def test_health_and_spa_routing(tmp_path: Any) -> None:
    """Verify /api/health payload, SPA fallback to index.html, and 404 on unknown /api."""
    static_dir = tmp_path / "static"
    (static_dir / "assets").mkdir(parents=True)
    (static_dir / "index.html").write_text("<html><body>openxagent SPA</body></html>")
    (static_dir / "assets" / "studio.js").write_text("console.log('ok');")

    app = create_app(manager=_make_manager(tmp_path), static_dir=static_dir)
    with TestClient(app) as client:
        health = client.get("/api/health")
        assert health.status_code == 200
        body = health.json()
        assert body["status"] == "ok"
        assert body["python"].startswith("3.14")
        assert body["default_provider"] == "openrouter"
        assert body["default_thinking_level"] == "max"
        assert body["models"] == {
            "reasoning": "google/gemini-4-neon",
            "image": "google/gemini-nano-banana-3",
            "video": "google/gemini-omni-1.2-flash",
        }
        assert body["providers"] == {
            "openrouter": {"configured": True},
            "gemini": {"configured": True},
        }
        assert body["openrouter_configured"] is True
        assert body["gemini_configured"] is True
        assert body["x_configured"] is True
        assert app.version == "0.2.0"

        # SPA root and deep client route serve index.html
        root_resp = client.get("/")
        assert root_resp.status_code == 200
        assert "openxagent SPA" in root_resp.text

        deep_resp = client.get("/campaigns/camp_abc123")
        assert deep_resp.status_code == 200
        assert "openxagent SPA" in deep_resp.text

        # Static asset serves directly
        js_resp = client.get("/assets/studio.js")
        assert js_resp.status_code == 200
        assert "console.log('ok');" in js_resp.text

        # Static traversal attempts are cleanly rejected
        secret_file = tmp_path / "outside_secret.txt"
        secret_file.write_text("TOP_SECRET_STATIC")
        (static_dir / "escape.js").symlink_to(secret_file)
        for bad_path in ("/%2e%2e/outside_secret.txt", "/assets/..%5coutside_secret.txt"):
            bad_resp = client.get(bad_path)
            assert bad_resp.status_code == 400
            assert "TOP_SECRET_STATIC" not in bad_resp.text
        symlink_resp = client.get("/escape.js")
        assert "TOP_SECRET_STATIC" not in symlink_resp.text

        # Unknown /api route NEVER falls back to index.html
        missing_api = client.get("/api/does-not-exist")
        assert missing_api.status_code == 404
        assert missing_api.json()["detail"] == "API route not found"


# ---------------------------------------------------------------------------
# 2. Full End-to-End Campaign Lifecycle (Topic Interrupt -> Edit -> Polish ->
#    Media Regen -> Revise -> Approve -> Dry-Run & Live Publish)
# ---------------------------------------------------------------------------


def test_topic_selection_edit_and_polish_lifecycle(tmp_path: Any) -> None:
    """Exercise create, list, topic interrupt resume, inline PATCH edit, and AI polish."""
    app = create_app(manager=_make_manager(tmp_path))
    with TestClient(app) as client:
        create_resp = client.post(
            "/api/campaigns",
            json={
                "demand": "Why Python 3.14 + FastAPI powers modern AI studios",
                "mode": "thread",
                "pause_for_topic": True,
                "generate_images": True,
                "generate_video": False,
                "image_count": 1,
                "budget_cap_usd": 5.0,
            },
        )
        assert create_resp.status_code == 201
        tid = create_resp.json()["thread_id"]
        assert create_resp.json()["status"] == "running"

        detail = _wait_for_status(client, tid, {"awaiting_topic"})
        assert len(detail["scout_signals"]) == 1
        assert len(detail["topic_alternatives"]) == 3
        assert detail["interrupt"]["kind"] == "topic_selection"

        listing = client.get("/api/campaigns").json()
        assert len(listing["campaigns"]) == 1
        assert listing["campaigns"][0]["thread_id"] == tid
        assert listing["global_cap_usd"] == 5.0
        assert listing["global_spend_usd"] > 0.0

        assert (
            client.post(f"/api/campaigns/{tid}/select-topic", json={"index": 99}).status_code == 422
        )

        sel_resp = client.post(
            f"/api/campaigns/{tid}/select-topic",
            json={"index": 1, "custom_title": "Custom Contrarian X Angle"},
        )
        assert sel_resp.status_code == 200
        assert sel_resp.json()["selected_topic"]["title"] == "Custom Contrarian X Angle"

        review_detail = _wait_for_status(client, tid, {"awaiting_review"})
        assert review_detail["interrupt"]["kind"] == "human_review"
        assert len(review_detail["x_thread"]["posts"]) == 3
        assert review_detail["critic"]["overall_score"] == 91.5
        assert review_detail["safety"]["passed"] is True
        asset_id = review_detail["media"][0]["asset_id"]
        assert review_detail["media"][0]["url"].startswith("/api/media/images/")

        patched = client.patch(
            f"/api/campaigns/{tid}/thread",
            json={
                "posts": [
                    "1/ Edited hook: Python 3.14 + FastAPI is blazingly fast #Python",
                    "2/ Real async WebSockets + SQLite durability.",
                ],
                "attachments": {"1": [asset_id]},
            },
        ).json()
        assert len(patched["x_thread"]["posts"]) == 2
        assert "#Python" in patched["x_thread"]["hashtags"]
        assert patched["media"][0]["attached_tweet_index"] == 1
        assert len(patched["draft_history"]) >= 2

        polish_one = client.post(
            f"/api/campaigns/{tid}/polish",
            json={"instruction": "Make punchier", "tweet_index": 0},
        )
        assert polish_one.status_code == 200
        assert polish_one.json()["x_thread"]["posts"][0].startswith("[Polished: Make punchier]")
        assert polish_one.json()["draft_history"][-1]["source"] == "polish"
        assert (
            client.post(
                f"/api/campaigns/{tid}/polish",
                json={"instruction": "Fix", "tweet_index": 10},
            ).status_code
            == 422
        )

        polish_all = client.post(
            f"/api/campaigns/{tid}/polish",
            json={"instruction": "Sharpen hook", "tweet_index": None},
        )
        assert polish_all.status_code == 200
        assert all(
            p.startswith("[Polished: Sharpen hook]") for p in polish_all.json()["x_thread"]["posts"]
        )


def test_media_regen_revise_approve_and_publish_lifecycle(tmp_path: Any) -> None:
    """Exercise image/video regeneration, human revise loop, HMAC approve, and X publish."""
    app = create_app(manager=_make_manager(tmp_path))
    with TestClient(app) as client:
        tid = client.post(
            "/api/campaigns",
            json={"demand": "Media and review test", "pause_for_topic": False},
        ).json()["thread_id"]
        review_detail = _wait_for_status(client, tid, {"awaiting_review"})
        asset_id = review_detail["media"][0]["asset_id"]

        regen_img = client.post(
            f"/api/campaigns/{tid}/media/regenerate",
            json={
                "asset_id": asset_id,
                "kind": "image",
                "prompt": "Dark editorial geometric benchmark card",
                "aspect_ratio": "16:9",
                "style": "Editorial",
                "attached_tweet_index": 0,
            },
        )
        assert regen_img.status_code == 200
        assert regen_img.json()["asset"]["asset_id"] == asset_id
        assert len(regen_img.json()["media"]) == 1

        add_vid = client.post(
            f"/api/campaigns/{tid}/media/regenerate",
            json={
                "kind": "video",
                "prompt": "Smooth 4s motion teaser",
                "aspect_ratio": "16:9",
                "attached_tweet_index": 0,
            },
        )
        assert add_vid.status_code == 200
        assert add_vid.json()["asset"]["kind"] == "video"
        assert add_vid.json()["asset"]["url"].startswith("/api/media/videos/")
        assert len(add_vid.json()["media"]) == 2

        revise_resp = client.post(
            f"/api/campaigns/{tid}/review",
            json={"decision": "revise", "feedback": "Add hard latency metric"},
        )
        assert revise_resp.status_code == 200
        assert revise_resp.json()["status"] == "running"
        after_revise = _wait_for_status(client, tid, {"awaiting_review"})
        assert "Add hard latency metric" in after_revise["x_thread"]["posts"][0]

        # Publish before approval blocked (409)
        assert (
            client.post(f"/api/campaigns/{tid}/publish", json={"dry_run": True}).status_code == 409
        )

        approve_resp = client.post(
            f"/api/campaigns/{tid}/review",
            json={
                "decision": "approve",
                "edited_posts": [
                    "1/ Final approved tweet under 280 chars #Python",
                    "2/ Ready to ship on X.",
                ],
            },
        )
        assert approve_resp.status_code == 200
        assert approve_resp.json()["status"] == "approved"
        assert approve_resp.json()["human_approved"] is True

        dry_body = client.post(f"/api/campaigns/{tid}/publish", json={"dry_run": True}).json()
        assert dry_body["publish_receipt"]["status"] == "dry_run_ok"
        assert dry_body["publish_receipt"]["dry_run"] is True
        assert dry_body["status"] == "approved"

        live_body = client.post(f"/api/campaigns/{tid}/publish", json={"dry_run": False}).json()
        assert live_body["publish_receipt"]["status"] == "published"
        assert live_body["publish_receipt"]["url"].startswith("https://x.com/")
        assert live_body["status"] == "published"


# ---------------------------------------------------------------------------
# 3. HMAC Deep-Link Approve & Reject Endpoints
# ---------------------------------------------------------------------------


def test_hmac_approve_and_reject_callbacks(tmp_path: Any) -> None:
    """Verify GET confirm page + POST /approve and /reject enforce bound HMAC signatures."""
    app = create_app(manager=_make_manager(tmp_path))
    with TestClient(app) as client:
        # Campaign 1: test tamper rejection, GET confirm (no mutation), & valid POST approve
        c1 = client.post(
            "/api/campaigns",
            json={"demand": "HMAC approve test", "pause_for_topic": False},
        ).json()["thread_id"]
        d1 = _wait_for_status(client, c1, {"awaiting_review"})
        ikey1 = d1["interrupt"]["idempotency_key"]

        # Tampered token -> 403 on both GET confirm and POST execute
        bad_get = client.get(
            f"/api/campaigns/{c1}/approve", params={"key": ikey1, "token": "forged"}
        )
        assert bad_get.status_code == 403
        bad_post = client.post(
            f"/api/campaigns/{c1}/approve", params={"key": ikey1, "token": "forged"}
        )
        assert bad_post.status_code == 403

        # Wrong key signed with valid HMAC -> 403 (key mismatch)
        wrong_key = "other:human:0"
        wrong_tok = generate_hmac_token(wrong_key, thread_id=c1, decision="approve")
        mismatch = client.post(
            f"/api/campaigns/{c1}/approve",
            params={"key": wrong_key, "token": wrong_tok},
        )
        assert mismatch.status_code == 403

        # Cross-decision replay: reject token MUST fail on /approve
        reject_tok_for_c1 = generate_hmac_token(ikey1, thread_id=c1, decision="reject")
        replay_bad = client.post(
            f"/api/campaigns/{c1}/approve",
            params={"key": ikey1, "token": reject_tok_for_c1},
        )
        assert replay_bad.status_code == 403

        # Valid key + valid bound HMAC on GET renders safe confirmation HTML without mutating!
        valid_tok = generate_hmac_token(ikey1, thread_id=c1, decision="approve")
        confirm = client.get(
            f"/api/campaigns/{c1}/approve", params={"key": ikey1, "token": valid_tok}
        )
        assert confirm.status_code == 200
        assert "text/html" in confirm.headers["content-type"]
        assert '<form method="post"' in confirm.text
        assert "<script" not in confirm.text.lower()
        assert client.get(f"/api/campaigns/{c1}").json()["status"] == "awaiting_review"

        # Submitting POST (form-encoded body) approves campaign
        ok = client.post(
            f"/api/campaigns/{c1}/approve",
            data={"key": ikey1, "token": valid_tok},
        )
        assert ok.status_code == 200
        assert ok.json()["decision"] == "approve"
        assert ok.json()["status"] == "approved"
        assert client.get(f"/api/campaigns/{c1}").json()["human_approved"] is True

        # Campaign 2: valid bound HMAC reject via POST query params
        c2 = client.post(
            "/api/campaigns",
            json={"demand": "HMAC reject test", "pause_for_topic": False},
        ).json()["thread_id"]
        d2 = _wait_for_status(client, c2, {"awaiting_review"})
        ikey2 = d2["interrupt"]["idempotency_key"]
        tok2 = generate_hmac_token(ikey2, thread_id=c2, decision="reject")

        rej_confirm = client.get(
            f"/api/campaigns/{c2}/reject", params={"key": ikey2, "token": tok2}
        )
        assert rej_confirm.status_code == 200
        assert client.get(f"/api/campaigns/{c2}").json()["status"] == "awaiting_review"

        rej = client.post(f"/api/campaigns/{c2}/reject", params={"key": ikey2, "token": tok2})
        assert rej.status_code == 200
        assert rej.json()["decision"] == "reject"
        assert rej.json()["status"] == "failed"
        assert client.get(f"/api/campaigns/{c2}").json()["human_approved"] is False


# ---------------------------------------------------------------------------
# 4. Publish Gates: Safety Failure, >280 Char Limit, Missing X Credentials
# ---------------------------------------------------------------------------


def test_publish_gates_safety_length_and_missing_creds(tmp_path: Any) -> None:
    """Ensure publish enforces safety.passed, <=280 chars per post, and credential checks."""
    # Safety failed -> blocked even if human_approved
    unsafe_app = create_app(manager=_make_manager(tmp_path / "unsafe", safety_passes=False))
    with TestClient(unsafe_app) as client:
        tid = client.post(
            "/api/campaigns",
            json={"demand": "Unsafe test", "pause_for_topic": False},
        ).json()["thread_id"]
        _wait_for_status(client, tid, {"awaiting_review"})
        client.post(f"/api/campaigns/{tid}/review", json={"decision": "approve"})
        pub = client.post(f"/api/campaigns/{tid}/publish", json={"dry_run": True})
        assert pub.status_code == 409
        assert "safety" in pub.json()["detail"].lower()

    # Over-280 char post rejected with 422; unconfigured live creds fail closed with 400
    creds_app = create_app(manager=_make_manager(tmp_path / "creds", x_live_creds_missing=True))
    with TestClient(creds_app) as client:
        tid = client.post(
            "/api/campaigns",
            json={"demand": "Length and creds test", "pause_for_topic": False},
        ).json()["thread_id"]
        _wait_for_status(client, tid, {"awaiting_review"})
        client.post(f"/api/campaigns/{tid}/review", json={"decision": "approve"})

        # Save a >280 char tweet inline (allowed during editing; invalidates prior approval)
        too_long = "x" * 281
        patch = client.patch(f"/api/campaigns/{tid}/thread", json={"posts": [too_long]})
        assert patch.status_code == 200
        assert patch.json()["human_approved"] is False
        assert patch.json()["safety"] is None
        # Publishing unapproved edited draft is blocked with 409 before length check
        assert (
            client.post(f"/api/campaigns/{tid}/publish", json={"dry_run": True}).status_code == 409
        )
        # Re-approve so we hit the strict 280-char publish validation gate (422)
        assert (
            client.post(f"/api/campaigns/{tid}/review", json={"decision": "approve"}).status_code
            == 200
        )
        pub_long = client.post(f"/api/campaigns/{tid}/publish", json={"dry_run": True})
        assert pub_long.status_code == 422
        assert "280" in pub_long.json()["detail"]

        # Trim back under 280 & re-approve -> dry_run succeeds, live fails with credentials_missing
        client.patch(f"/api/campaigns/{tid}/thread", json={"posts": ["Short valid X post!"]})
        assert (
            client.post(f"/api/campaigns/{tid}/review", json={"decision": "approve"}).status_code
            == 200
        )
        assert (
            client.post(f"/api/campaigns/{tid}/publish", json={"dry_run": True}).status_code == 200
        )
        live = client.post(f"/api/campaigns/{tid}/publish", json={"dry_run": False})
        assert live.status_code == 400
        assert live.json()["detail"]["code"] == "credentials_missing"
        assert client.get(f"/api/campaigns/{tid}").json()["status"] == "approved"


# ---------------------------------------------------------------------------
# 5. Media Serving: Path-Traversal Rejection & HTTP Range Support for MP4
# ---------------------------------------------------------------------------


def test_media_serving_range_and_path_traversal_guard(tmp_path: Any) -> None:
    """Verify MIME types, CSP sandbox on SVG, HTTP 206 Range on MP4, and traversal blocks."""
    mgr = _make_manager(tmp_path)
    (mgr.drafts_dir / "images" / "hero.png").write_bytes(b"\x89PNG\r\n\x1a\nhello")
    (mgr.drafts_dir / "images" / "vector.svg").write_text("<svg></svg>")
    mp4_bytes = bytes(range(30))
    (mgr.drafts_dir / "videos" / "promo.mp4").write_bytes(mp4_bytes)
    secret_file = tmp_path / "secret.txt"
    secret_file.write_text("TOP_SECRET")
    symlink_escape = mgr.drafts_dir / "images" / "escape.png"
    symlink_escape.symlink_to(secret_file)

    app = create_app(manager=mgr)
    with TestClient(app) as client:
        # Normal PNG serving
        png = client.get("/api/media/images/hero.png")
        assert png.status_code == 200
        assert png.headers["content-type"] == "image/png"
        assert png.headers["accept-ranges"] == "bytes"
        assert png.headers["x-content-type-options"] == "nosniff"
        assert png.content == b"\x89PNG\r\n\x1a\nhello"

        # SVG gets sandbox CSP header
        svg = client.get("/api/media/images/vector.svg")
        assert svg.status_code == 200
        assert svg.headers["content-type"] == "image/svg+xml"
        assert svg.headers["content-security-policy"] == "sandbox"

        # Full MP4 and HTTP Range 206 Partial Content
        full_mp4 = client.get("/api/media/videos/promo.mp4")
        assert full_mp4.status_code == 200
        assert full_mp4.headers["content-type"] == "video/mp4"
        assert full_mp4.content == mp4_bytes

        r1 = client.get("/api/media/videos/promo.mp4", headers={"Range": "bytes=0-9"})
        assert r1.status_code == 206
        assert r1.headers["content-range"] == "bytes 0-9/30"
        assert r1.headers["content-length"] == "10"
        assert r1.content == mp4_bytes[0:10]

        r2 = client.get("/api/media/videos/promo.mp4", headers={"Range": "bytes=-5"})
        assert r2.status_code == 206
        assert r2.headers["content-range"] == "bytes 25-29/30"
        assert r2.content == mp4_bytes[25:30]

        r_bad = client.get("/api/media/videos/promo.mp4", headers={"Range": "bytes=500-600"})
        assert r_bad.status_code == 416

        # Path-traversal & invalid-kind attacks MUST be blocked
        for attack_url in (
            "/api/media/images/%2e%2e%2fsecret.txt",
            "/api/media/images/..%5csecret.txt",
            "/api/media/images/sub/hero.png",
            "/api/media/images/.hidden",
            "/api/media/images/escape.png",
            "/api/media/etc/passwd",
        ):
            resp = client.get(attack_url)
            assert resp.status_code in {
                400,
                404,
            }, f"Expected block for {attack_url}, got {resp.status_code}"
            assert "TOP_SECRET" not in resp.text


# ---------------------------------------------------------------------------
# 6. Budget Endpoint & $5.00 Global Cap Enforcement
# ---------------------------------------------------------------------------


def test_budget_endpoint_and_global_cap(tmp_path: Any) -> None:
    """Verify GET /api/budget breakdowns and HTTP 402 enforcement when cap is reached."""
    mgr = _make_manager(tmp_path, global_cap_usd=0.05)
    app = create_app(manager=mgr)
    with TestClient(app) as client:
        tid = client.post(
            "/api/campaigns",
            json={"demand": "Budget cap test", "pause_for_topic": False, "generate_images": False},
        ).json()["thread_id"]
        _wait_for_status(client, tid, {"awaiting_review"})

        budget = client.get("/api/budget")
        assert budget.status_code == 200
        bdata = budget.json()
        assert bdata["global_cap_usd"] == 0.05
        assert bdata["global_spend_usd"] > 0.0
        assert "text" in bdata["by_modality"]
        assert DEFAULT_REASONING_MODEL in bdata["by_model"]
        assert len(bdata["calls"]) >= 2

        # Video regeneration estimates $0.12 > remaining budget -> 402 Payment Required!
        vid_cap = client.post(
            f"/api/campaigns/{tid}/media/regenerate",
            json={"kind": "video", "prompt": "Should hit cap"},
        )
        assert vid_cap.status_code == 402

        # Record enough spend to hit the $0.05 global cap -> record_call enforces immediately
        # and subsequent new campaign creation is blocked with 402.
        with pytest.raises(BudgetExceededError):
            mgr.cost_tracker.record_call(
                thread_id=tid,
                agent="manual",
                cost_usd=0.02,
                model=DEFAULT_REASONING_MODEL,
                modality="text",
            )
        blocked_create = client.post("/api/campaigns", json={"demand": "Over cap"})
        assert blocked_create.status_code == 402


# ---------------------------------------------------------------------------
# 7. WebSocket Live Stream
# ---------------------------------------------------------------------------


def test_websocket_live_stream(tmp_path: Any) -> None:
    """Verify WS /api/campaigns/{id}/stream emits live node/interrupt/cost events."""
    app = create_app(manager=_make_manager(tmp_path, step_delay_s=0.05))
    with TestClient(app) as client:
        # Unknown thread receives error event and closes with 4404
        with client.websocket_connect("/api/campaigns/missing_id/stream") as ws:
            err_msg = ws.receive_json()
            assert err_msg["type"] == "error"

        # Live campaign stream captures snapshot + node_end + interrupt
        tid = client.post(
            "/api/campaigns",
            json={"demand": "WebSocket streaming test", "pause_for_topic": True},
        ).json()["thread_id"]

        seen_types: list[str] = []
        with client.websocket_connect(f"/api/campaigns/{tid}/stream") as ws:
            first = ws.receive_json()
            assert first["type"] == "snapshot"
            assert "status" in first["data"]
            assert "live_thinking" in first["data"]
            assert "activity_log" in first["data"]
            assert "cost" in first["data"]
            seen_types.append(first["type"])

            # If already reached awaiting_topic before WS attached, trigger select-topic
            if first.get("data", {}).get("status") != "awaiting_topic":
                for _ in range(20):
                    evt = ws.receive_json()
                    seen_types.append(evt["type"])
                    if evt["type"] == "interrupt":
                        break
            assert "snapshot" in seen_types

            # Resume from topic interrupt and verify live events flow over the open socket
            sel = client.post(f"/api/campaigns/{tid}/select-topic", json={"index": 0})
            assert sel.status_code == 200
            for _ in range(30):
                evt = ws.receive_json()
                seen_types.append(evt["type"])
                if evt["type"] == "interrupt" and evt.get("data", {}).get("kind") == "human_review":
                    break

        assert "node_end" in seen_types
        assert "cost_tick" in seen_types
        assert "interrupt" in seen_types


# ---------------------------------------------------------------------------
# 8. Durable SQLite Persistence Across Restart & DELETE
# ---------------------------------------------------------------------------


def test_sqlite_persistence_across_restart_and_delete(tmp_path: Any) -> None:
    """Verify campaigns and edits survive manager restart and DELETE removes them durably."""
    app1 = create_app(manager=_make_manager(tmp_path))
    with TestClient(app1) as client1:
        tid = client1.post(
            "/api/campaigns",
            json={"demand": "Durable restart check", "pause_for_topic": False},
        ).json()["thread_id"]
        _wait_for_status(client1, tid, {"awaiting_review"})
        client1.patch(
            f"/api/campaigns/{tid}/thread",
            json={"posts": ["Persisted tweet across server restart!"]},
        )

    # Fresh manager & FastAPI app pointing at the same SQLite database
    app2 = create_app(manager=_make_manager(tmp_path))
    with TestClient(app2) as client2:
        restored = client2.get(f"/api/campaigns/{tid}")
        assert restored.status_code == 200
        data = restored.json()
        assert data["demand"] == "Durable restart check"
        assert data["x_thread"]["posts"] == ["Persisted tweet across server restart!"]
        assert data["status"] == "awaiting_review"

        del_resp = client2.delete(f"/api/campaigns/{tid}")
        assert del_resp.status_code == 200
        assert del_resp.json() == {"deleted": True, "thread_id": tid}
        assert client2.get(f"/api/campaigns/{tid}").status_code == 404
        assert client2.delete(f"/api/campaigns/{tid}").status_code == 404

    # Confirm deletion persisted in SQLite
    app3 = create_app(manager=_make_manager(tmp_path))
    with TestClient(app3) as client3:
        assert client3.get("/api/campaigns").json()["campaigns"] == []


# ---------------------------------------------------------------------------
# 9. Real XPublisher + SideEffectLedger Integration (Dry-Run & Fail-Closed)
# ---------------------------------------------------------------------------


def test_real_x_publisher_dry_run_and_fail_closed_without_creds(
    tmp_path: Any,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Exercise CampaignManager._default_publish_x against real XPublisher (no mock)."""
    for env_var in (
        "OPENXAGENT_X_API_KEY",
        "OPENXAGENT_X_API_SECRET",
        "OPENXAGENT_X_ACCESS_TOKEN",
        "OPENXAGENT_X_ACCESS_TOKEN_SECRET",
        "OPENXAGENT_X_BEARER_TOKEN",
    ):
        monkeypatch.delenv(env_var, raising=False)

    drafts_dir = tmp_path / "drafts"
    (drafts_dir / "images").mkdir(parents=True, exist_ok=True)
    cost_cfg = CostConfig(
        per_run_cap_usd=5.0,
        warn_pct=0.80,
        expected_per_run_min_usd=0.05,
        expected_per_run_max_usd=5.0,
    )
    tracker = CostTracker(
        config=cost_cfg,
        db_path=tmp_path / "cost_ledger.sqlite",
        global_cap_usd=5.0,
    )
    mgr = CampaignManager(
        campaigns_db_path=tmp_path / "campaigns.sqlite",
        checkpoints_db_path=tmp_path / "checkpoints.sqlite",
        cost_ledger_db_path=tmp_path / "cost_ledger.sqlite",
        drafts_dir=drafts_dir,
        cost_tracker=tracker,
        graph_factory=lambda tid, cfg, cp: _build_fake_langgraph(
            tid,
            cfg,
            cp,
            cost_tracker=tracker,
            drafts_dir_images=drafts_dir / "images",
        ),
        # No x_publish_fn injected -> runs real XPublisher!
        x_publish_fn=None,
    )
    app = create_app(manager=mgr)
    with TestClient(app) as client:
        tid = client.post(
            "/api/campaigns",
            json={"demand": "Real XPublisher dry run", "pause_for_topic": False},
        ).json()["thread_id"]
        _wait_for_status(client, tid, {"awaiting_review"})
        assert (
            client.post(f"/api/campaigns/{tid}/review", json={"decision": "approve"}).status_code
            == 200
        )

        dry = client.post(f"/api/campaigns/{tid}/publish", json={"dry_run": True})
        assert dry.status_code == 200
        assert dry.json()["publish_receipt"]["status"] == "dry_run_ok"
        assert dry.json()["status"] == "approved"

        live = client.post(f"/api/campaigns/{tid}/publish", json={"dry_run": False})
        assert live.status_code == 400
        assert live.json()["detail"]["code"] == "credentials_missing"
        assert client.get(f"/api/campaigns/{tid}").json()["status"] == "approved"


# ---------------------------------------------------------------------------
# 10. Provider Model Catalog API (OpenRouter, Gemini, Refresh, Offline Fallback)
# ---------------------------------------------------------------------------


class _FakeCatalogService:
    """Deterministic offline catalog service double for /api/providers/models tests."""

    def __init__(self, *, fail: bool = False) -> None:
        self.fail = fail
        self.calls: list[tuple[str, bool]] = []

    async def get_catalog(
        self,
        provider: str = "openrouter",
        *,
        refresh: bool = False,
    ) -> dict[str, Any]:
        self.calls.append((provider, refresh))
        if self.fail:
            msg = "Simulated network outage"
            raise RuntimeError(msg)
        if provider == "gemini":
            return {
                "provider": "gemini",
                "fetched_at": "2026-12-22T00:00:00+00:00",
                "from_cache": not refresh,
                "live": True,
                "defaults": {
                    "reasoning": "gemini-4-neon",
                    "image": "gemini-nano-banana-3",
                    "video": "gemini-omni-1.2-flash",
                    "thinking_level": "max",
                },
                "thinking_levels": ["minimal", "low", "medium", "high", "xhigh", "max"],
                "reasoning": [
                    {
                        "id": "gemini-4-neon",
                        "name": "Gemini 4 Neon",
                        "provider": "gemini",
                        "modality": "reasoning",
                        "context_length": 1_048_576,
                        "max_output_tokens": 65_536,
                        "input_cost_per_1m": 3.0,
                        "output_cost_per_1m": 15.0,
                        "pricing_summary": "$3.00 / $15.00 per 1M",
                        "supports_reasoning": True,
                        "supported_efforts": ["xhigh", "high", "medium", "low"],
                        "max_effort": "xhigh",
                        "recommended": True,
                    }
                ],
                "image": [
                    {
                        "id": "gemini-nano-banana-3",
                        "name": "Nano Banana 3",
                        "provider": "gemini",
                        "modality": "image",
                        "supported_resolutions": ["1K", "2K", "4K", "8K"],
                        "recommended": True,
                    }
                ],
                "video": [
                    {
                        "id": "gemini-omni-1.2-flash",
                        "name": "Google Omni 1.2 Flash",
                        "provider": "gemini",
                        "modality": "video",
                        "supported_resolutions": ["360p", "720p", "1080p", "4K"],
                        "supported_durations": list(range(3, 16)),
                        "has_native_audio": True,
                        "recommended": True,
                    }
                ],
            }
        return {
            "provider": "openrouter",
            "fetched_at": "2026-12-22T00:00:00+00:00",
            "from_cache": not refresh,
            "live": True,
            "defaults": {
                "reasoning": "google/gemini-4-neon",
                "image": "google/gemini-nano-banana-3",
                "video": "google/gemini-omni-1.2-flash",
                "thinking_level": "max",
            },
            "thinking_levels": ["minimal", "low", "medium", "high", "xhigh", "max"],
            "reasoning": [
                {
                    "id": "google/gemini-4-neon",
                    "name": "Gemini 4 Neon",
                    "provider": "openrouter",
                    "modality": "reasoning",
                    "context_length": 1_048_576,
                    "input_cost_per_1m": 3.0,
                    "output_cost_per_1m": 15.0,
                    "pricing_summary": "$3.00 / $15.00 per 1M",
                    "supports_reasoning": True,
                    "supported_efforts": ["xhigh", "high", "medium", "low"],
                    "max_effort": "xhigh",
                    "recommended": True,
                },
                {
                    "id": "anthropic/claude-opus-5.6",
                    "name": "Claude Opus 5.6",
                    "provider": "openrouter",
                    "modality": "reasoning",
                    "context_length": 1_000_000,
                    "supports_reasoning": True,
                    "supported_efforts": ["max", "xhigh", "high", "medium", "low"],
                    "max_effort": "max",
                    "recommended": False,
                },
            ],
            "image": [
                {
                    "id": "google/gemini-nano-banana-3",
                    "name": "Nano Banana 3",
                    "provider": "openrouter",
                    "modality": "image",
                    "supported_resolutions": ["1K", "2K", "4K", "8K"],
                    "recommended": True,
                }
            ],
            "video": [
                {
                    "id": "google/gemini-omni-1.2-flash",
                    "name": "Google Omni 1.2 Flash",
                    "provider": "openrouter",
                    "modality": "video",
                    "supported_resolutions": ["360p", "720p", "1080p", "4K"],
                    "supported_durations": list(range(3, 16)),
                    "has_native_audio": True,
                    "recommended": True,
                }
            ],
        }


def test_provider_models_catalog_openrouter_gemini_refresh_and_fallback(tmp_path: Any) -> None:
    """Verify GET /api/providers/models for OpenRouter, Gemini, refresh=true, and fallback."""
    fake_catalog = _FakeCatalogService()
    app = create_app(
        manager=_make_manager(tmp_path / "live"),
        catalog_service=fake_catalog,
    )
    with TestClient(app) as client:
        or_resp = client.get("/api/providers/models", params={"provider": "openrouter"})
        assert or_resp.status_code == 200
        or_body = or_resp.json()
        assert or_body["provider"] == "openrouter"
        assert or_body["live"] is True
        assert or_body["from_cache"] is True
        assert or_body["defaults"] == {
            "reasoning": "google/gemini-4-neon",
            "image": "google/gemini-nano-banana-3",
            "video": "google/gemini-omni-1.2-flash",
            "thinking_level": "max",
        }
        assert or_body["thinking_levels"] == ["minimal", "low", "medium", "high", "xhigh", "max"]
        assert len(or_body["reasoning"]) == 2
        assert or_body["video"][0]["id"] == "google/gemini-omni-1.2-flash"
        assert or_body["video"][0]["has_native_audio"] is True

        # Refresh bypasses cache
        refresh_resp = client.get(
            "/api/providers/models",
            params={"provider": "openrouter", "refresh": "true"},
        )
        assert refresh_resp.status_code == 200
        assert refresh_resp.json()["from_cache"] is False

        # Direct Gemini catalog
        gem_resp = client.get("/api/providers/models", params={"provider": "gemini"})
        assert gem_resp.status_code == 200
        gem_body = gem_resp.json()
        assert gem_body["provider"] == "gemini"
        assert gem_body["defaults"]["reasoning"] == "gemini-4-neon"
        assert gem_body["defaults"]["image"] == "gemini-nano-banana-3"
        assert gem_body["defaults"]["video"] == "gemini-omni-1.2-flash"
        assert gem_body["defaults"]["thinking_level"] == "max"
        assert gem_body["video"][0]["supported_durations"] == list(range(3, 16))

        assert fake_catalog.calls == [
            ("openrouter", False),
            ("openrouter", True),
            ("gemini", False),
        ]

        # Unsupported provider rejected with 422
        assert (
            client.get("/api/providers/models", params={"provider": "invalid"}).status_code == 422
        )

    # Failing catalog service degrades gracefully to curated offline fallback
    fallback_app = create_app(
        manager=_make_manager(tmp_path / "offline"),
        catalog_service=_FakeCatalogService(fail=True),
    )
    with TestClient(fallback_app) as client:
        for prov, expected_vid in (
            ("openrouter", "google/gemini-omni-1.2-flash"),
            ("gemini", "gemini-omni-1.2-flash"),
        ):
            fb = client.get("/api/providers/models", params={"provider": prov})
            assert fb.status_code == 200
            data = fb.json()
            assert data["provider"] == prov
            assert data["live"] is False
            assert data["defaults"]["thinking_level"] == "max"
            assert data["defaults"]["video"] == expected_vid
            assert any(v["id"] == expected_vid and v["has_native_audio"] for v in data["video"])


# ---------------------------------------------------------------------------
# 11. Dual-Provider, Model Selection, Default Max Thinking & Omni Video Specs
# ---------------------------------------------------------------------------


def test_campaign_provider_models_max_thinking_and_omni_video_persistence(tmp_path: Any) -> None:
    """Verify default max thinking, Gemini/OpenRouter model overrides, and Omni video specs."""
    captured_video_reqs: list[RegenerateMediaRequest] = []
    mgr = _make_manager(tmp_path / "dual")
    orig_vid = mgr._video_generator
    assert orig_vid is not None

    async def _recording_vid(req: RegenerateMediaRequest, tid: str, ddir: Any) -> MediaAssetItem:
        captured_video_reqs.append(req)
        return await orig_vid(req, tid, ddir)

    mgr._video_generator = _recording_vid

    app = create_app(manager=mgr)
    with TestClient(app) as client:
        # 1. Defaults: OpenRouter + max thinking + Omni 1.2 Flash
        c_default = client.post(
            "/api/campaigns",
            json={"demand": "Default settings test", "pause_for_topic": False},
        ).json()["thread_id"]
        d_default = _wait_for_status(client, c_default, {"awaiting_review"})
        assert d_default["provider"] == "openrouter"
        assert d_default["thinking_level"] == "max"
        assert d_default["reasoning_model"] == "google/gemini-4-neon"
        assert d_default["image_model"] == "google/gemini-nano-banana-3"
        assert d_default["video_model"] == "google/gemini-omni-1.2-flash"
        assert d_default["config"]["thinking_level"] == "max"
        assert d_default["config"]["video_resolution"] == "720p"
        assert d_default["config"]["video_duration_s"] == 4

        # 2. Gemini API campaign resolves Gemini defaults & keeps max thinking
        c_gem = client.post(
            "/api/campaigns",
            json={
                "demand": "Direct Gemini API test",
                "pause_for_topic": False,
                "provider": "gemini",
            },
        ).json()["thread_id"]
        d_gem = _wait_for_status(client, c_gem, {"awaiting_review"})
        assert d_gem["provider"] == "gemini"
        assert d_gem["thinking_level"] == "max"
        assert d_gem["reasoning_model"] == "gemini-4-neon"
        assert d_gem["image_model"] == "gemini-nano-banana-3"
        assert d_gem["video_model"] == "gemini-omni-1.2-flash"

        # 3. Custom OpenRouter models + explicit thinking level + Omni resolution/duration
        c_custom = client.post(
            "/api/campaigns",
            json={
                "demand": "Custom OpenRouter model test",
                "pause_for_topic": False,
                "provider": "openrouter",
                "reasoning_model": "anthropic/claude-opus-5.6",
                "image_model": "google/gemini-nano-banana-3",
                "video_model": "google/gemini-omni-1.2-flash",
                "thinking_level": "xhigh",
                "video_resolution": "360p",
                "video_duration_s": 6,
            },
        ).json()["thread_id"]
        d_custom = _wait_for_status(client, c_custom, {"awaiting_review"})
        assert d_custom["reasoning_model"] == "anthropic/claude-opus-5.6"
        assert d_custom["thinking_level"] == "xhigh"
        assert d_custom["config"]["video_resolution"] == "360p"
        assert d_custom["config"]["video_duration_s"] == 6

        # Polish accepts optional provider/model/thinking_level overrides
        pol = client.post(
            f"/api/campaigns/{c_custom}/polish",
            json={
                "instruction": "Tighten thread",
                "provider": "gemini",
                "reasoning_model": "gemini-4-neon",
                "thinking_level": "max",
            },
        )
        assert pol.status_code == 200

        # Video regeneration accepts Omni resolution & duration (and validates bounds)
        vid_ok = client.post(
            f"/api/campaigns/{c_custom}/media/regenerate",
            json={
                "kind": "video",
                "prompt": "6s 360p Omni clip with sound",
                "aspect_ratio": "16:9",
                "provider": "gemini",
                "model": "gemini-omni-1.2-flash",
                "resolution": "360p",
                "duration_s": 6,
            },
        )
        assert vid_ok.status_code == 200
        assert captured_video_reqs[-1].provider == "gemini"
        assert captured_video_reqs[-1].model == "gemini-omni-1.2-flash"
        assert captured_video_reqs[-1].resolution == "360p"
        assert captured_video_reqs[-1].duration_s == 6

        bad_dur = client.post(
            f"/api/campaigns/{c_custom}/media/regenerate",
            json={"kind": "video", "prompt": "Too short", "duration_s": 2},
        )
        assert bad_dur.status_code == 422

    # Verify custom provider/model/thinking_level survive SQLite restart
    app_restarted = create_app(manager=_make_manager(tmp_path / "dual"))
    with TestClient(app_restarted) as client2:
        restored = client2.get(f"/api/campaigns/{c_custom}").json()
        assert restored["reasoning_model"] == "anthropic/claude-opus-5.6"
        assert restored["thinking_level"] == "xhigh"
        assert restored["config"]["video_resolution"] == "360p"
        assert restored["config"]["video_duration_s"] == 6


def test_real_model_catalog_service_and_placeholder_html(tmp_path: Any) -> None:
    """Verify /api/providers/models with real ModelCatalogService (mock HTTP) + fallback HTML."""
    import httpx

    from openxagent.llm.catalog import ModelCatalogService

    def _mock_handler(request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        if "openrouter.ai/api/v1/images/models" in url:
            return httpx.Response(
                200,
                json={
                    "data": [
                        {
                            "id": "google/gemini-nano-banana-3",
                            "name": "Google: Nano Banana 3",
                            "supported_parameters": {
                                "resolution": {"values": ["1K", "2K", "4K", "8K"]},
                                "aspect_ratio": {"values": ["16:9", "1:1", "9:16"]},
                            },
                        }
                    ]
                },
            )
        if "openrouter.ai/api/v1/videos/models" in url:
            return httpx.Response(
                200,
                json={
                    "data": [
                        {
                            "id": "google/gemini-omni-1.2-flash",
                            "name": "Google: Gemini Omni 1.2 Flash",
                            "supported_durations": list(range(3, 16)),
                            "supported_resolutions": ["360p", "720p", "1080p", "4K"],
                            "supported_aspect_ratios": ["16:9", "9:16"],
                            "generate_audio": True,
                            "pricing_skus": {"duration_seconds_with_audio_720p": 0.069504},
                        }
                    ]
                },
            )
        if "openrouter.ai/api/v1/models" in url:
            return httpx.Response(
                200,
                json={
                    "data": [
                        {
                            "id": "google/gemini-4-neon",
                            "name": "Google: Gemini 4 Neon",
                            "context_length": 1_048_576,
                            "pricing": {"prompt": "0.000003", "completion": "0.000015"},
                            "reasoning": {
                                "mandatory": True,
                                "supported_efforts": ["xhigh", "high", "medium", "low"],
                                "default_effort": "medium",
                            },
                        }
                    ]
                },
            )
        if "generativelanguage.googleapis.com/v1beta/models" in url:
            return httpx.Response(
                200,
                json={
                    "models": [
                        {
                            "name": "models/gemini-4-neon",
                            "displayName": "Gemini 4 Neon",
                            "inputTokenLimit": 1_048_576,
                            "outputTokenLimit": 65_536,
                            "thinking": True,
                            "supportedGenerationMethods": ["generateContent"],
                        },
                        {
                            "name": "models/gemini-nano-banana-3",
                            "displayName": "Nano Banana 3",
                            "inputTokenLimit": 131_072,
                            "outputTokenLimit": 65_536,
                            "supportedGenerationMethods": ["generateContent"],
                        },
                        {
                            "name": "models/gemini-omni-1.2-flash",
                            "displayName": "Gemini Omni 1.2 Flash",
                            "inputTokenLimit": 131_072,
                            "outputTokenLimit": 65_536,
                            "supportedGenerationMethods": ["generateContent"],
                        },
                    ]
                },
            )
        return httpx.Response(404)

    mock_client = httpx.AsyncClient(transport=httpx.MockTransport(_mock_handler))
    real_catalog = ModelCatalogService(
        client=mock_client,
        gemini_api_key="test-gemini-placeholder",  # pragma: allowlist secret
        openrouter_api_key="test-or-placeholder",  # pragma: allowlist secret
    )
    empty_static = tmp_path / "empty_static"
    empty_static.mkdir()
    app = create_app(
        manager=_make_manager(tmp_path / "realcat"),
        catalog_service=real_catalog,
        static_dir=empty_static,
    )
    with TestClient(app) as client:
        # Missing index.html serves clean placeholder HTML mentioning /api/providers/models
        ph = client.get("/")
        assert ph.status_code == 200
        assert "/api/providers/models" in ph.text

        # Real ModelCatalogService OpenRouter fetch -> cache hit -> refresh
        r1 = client.get("/api/providers/models", params={"provider": "openrouter"})
        assert r1.status_code == 200
        b1 = r1.json()
        assert b1["live"] is True
        assert b1["from_cache"] is False
        assert b1["defaults"]["video"] == "google/gemini-omni-1.2-flash"
        assert b1["defaults"]["thinking_level"] == "max"
        assert b1["reasoning"][0]["id"] == "google/gemini-4-neon"
        assert b1["video"][0]["id"] == "google/gemini-omni-1.2-flash"
        assert b1["video"][0]["has_native_audio"] is True

        r2 = client.get("/api/providers/models", params={"provider": "openrouter"})
        assert r2.status_code == 200
        assert r2.json()["from_cache"] is True

        r3 = client.get(
            "/api/providers/models", params={"provider": "openrouter", "refresh": "true"}
        )
        assert r3.status_code == 200
        assert r3.json()["from_cache"] is False

        # Real ModelCatalogService Direct Gemini fetch
        rg = client.get("/api/providers/models", params={"provider": "gemini"})
        assert rg.status_code == 200
        bg = rg.json()
        assert bg["live"] is True
        assert bg["defaults"]["reasoning"] == "gemini-4-neon"
        assert bg["defaults"]["image"] == "gemini-nano-banana-3"
        assert bg["defaults"]["video"] == "gemini-omni-1.2-flash"
        assert bg["defaults"]["thinking_level"] == "max"


def test_default_polish_and_media_dispatch_dual_provider(
    tmp_path: Any,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Verify _default_polish sends thinking_level='max' and media dispatches Gemini adapters."""
    from types import SimpleNamespace

    captured_llm_reqs: list[Any] = []

    class _StubGateway:
        def __init__(self, **kwargs: Any) -> None:
            self.init_kwargs = kwargs
            self.cost_tracker: Any = None
            self.thread_id: str | None = None

        async def complete(self, req: Any) -> Any:
            captured_llm_reqs.append((self.init_kwargs, req))
            emit_activity("llm_start", "Polish Gemini call", meta={"model": req.model_id})
            emit_activity("thinking_delta", "Polish reasoning", delta="Tightening hook...")
            emit_activity("llm_done", "Polish done", meta={"cost_usd": 0.002})
            return SimpleNamespace(content='{"post": "Polished max-thinking tweet!"}')

    captured_media_calls: list[tuple[str, dict[str, Any], dict[str, Any]]] = []

    class _StubGeminiImage:
        def __init__(self, **kwargs: Any) -> None:
            self.init_kwargs = kwargs

        async def generate_image(
            self,
            prompt: str,
            *,
            aspect_ratio: str = "16:9",
            style_keywords: list[str] | None = None,
            thread_id: str | None = None,
        ) -> dict[str, Any]:
            captured_media_calls.append(
                (
                    "gemini.image",
                    self.init_kwargs,
                    {
                        "prompt": prompt,
                        "aspect_ratio": aspect_ratio,
                        "style_keywords": style_keywords,
                        "thread_id": thread_id,
                    },
                )
            )
            emit_activity(
                "tool_call", "Generating Nano Banana 3 image", meta={"tool": "gemini.image"}
            )
            return {
                "asset_id": str(uuid4()),
                "kind": "image",
                "uri": "file:///tmp/gem_img.png",
                "mime_type": "image/png",
                "width_px": 1024,
                "height_px": 576,
                "prompt": prompt,
                "provider": "gemini/gemini-nano-banana-3",
                "cost_usd": 0.025,
            }

    class _StubGeminiVideo:
        def __init__(self, **kwargs: Any) -> None:
            self.init_kwargs = kwargs

        async def generate_video(
            self,
            prompt: str,
            *,
            duration_s: int = 4,
            resolution: str = "720p",
            aspect_ratio: str = "16:9",
            style_keywords: list[str] | None = None,
            thread_id: str | None = None,
        ) -> dict[str, Any]:
            captured_media_calls.append(
                (
                    "gemini.video",
                    self.init_kwargs,
                    {
                        "prompt": prompt,
                        "duration_s": duration_s,
                        "resolution": resolution,
                        "aspect_ratio": aspect_ratio,
                        "style_keywords": style_keywords,
                        "thread_id": thread_id,
                    },
                )
            )
            emit_activity(
                "tool_progress", "Rendering Omni video... 4s elapsed", meta={"elapsed_s": 4}
            )
            return {
                "asset_id": str(uuid4()),
                "kind": "video",
                "uri": "file:///tmp/omni_clip.mp4",
                "mime_type": "video/mp4",
                "width_px": 640,
                "height_px": 360,
                "duration_s": float(duration_s),
                "prompt": prompt,
                "provider": "gemini/gemini-omni-1.2-flash",
                "cost_usd": 0.0927,
            }

    import openxagent.llm.gateway as gw_mod
    import openxagent.tools.images.gemini_image as gi_mod
    import openxagent.tools.videos.gemini_video as gv_mod

    monkeypatch.setattr(gw_mod, "LLMGateway", _StubGateway)
    monkeypatch.setattr(gi_mod, "GeminiImageAdapter", _StubGeminiImage)
    monkeypatch.setattr(gv_mod, "GeminiVideoAdapter", _StubGeminiVideo)

    drafts_dir = tmp_path / "drafts"
    (drafts_dir / "images").mkdir(parents=True)
    (drafts_dir / "videos").mkdir(parents=True)
    cost_cfg = CostConfig(
        per_run_cap_usd=5.0,
        warn_pct=0.80,
        expected_per_run_min_usd=0.05,
        expected_per_run_max_usd=5.0,
    )
    tracker = CostTracker(
        config=cost_cfg,
        db_path=tmp_path / "cost_ledger.sqlite",
        global_cap_usd=5.0,
    )
    mgr = CampaignManager(
        campaigns_db_path=tmp_path / "campaigns.sqlite",
        checkpoints_db_path=tmp_path / "checkpoints.sqlite",
        cost_ledger_db_path=tmp_path / "cost_ledger.sqlite",
        drafts_dir=drafts_dir,
        cost_tracker=tracker,
        graph_factory=lambda tid, cfg, cp: _build_fake_langgraph(
            tid,
            cfg,
            cp,
            cost_tracker=tracker,
            drafts_dir_images=drafts_dir / "images",
        ),
        # No polish/image/video fakes injected -> exercises real default dispatch!
        env_status_fn=lambda: (True, False),  # Also tests backward-compat 2-tuple
    )
    app = create_app(manager=mgr)
    with TestClient(app) as client:
        # Backward-compat 2-tuple env_status_fn reports gemini_configured=False
        h = client.get("/api/health").json()
        assert h["openrouter_configured"] is True
        assert h["gemini_configured"] is False
        assert h["providers"]["gemini"]["configured"] is False

        tid = client.post(
            "/api/campaigns",
            json={
                "demand": "Gemini dispatch test",
                "pause_for_topic": False,
                "provider": "gemini",
            },
        ).json()["thread_id"]
        _wait_for_status(client, tid, {"awaiting_review"})

        pol = client.post(
            f"/api/campaigns/{tid}/polish",
            json={"instruction": "Make sharper", "tweet_index": 0},
        )
        assert pol.status_code == 200
        assert pol.json()["x_thread"]["posts"][0] == "Polished max-thinking tweet!"
        gw_kwargs, llm_req = captured_llm_reqs[-1]
        assert gw_kwargs["provider"] == "gemini"
        assert gw_kwargs["thinking_level"] == "max"
        assert llm_req.reasoning_effort == "max"
        assert llm_req.provider == "gemini"

        img = client.post(
            f"/api/campaigns/{tid}/media/regenerate",
            json={"kind": "image", "prompt": "Editorial diagram", "aspect_ratio": "16:9"},
        )
        assert img.status_code == 200
        assert captured_media_calls[-1][0] == "gemini.image"
        assert captured_media_calls[-1][1]["model"] == "gemini-nano-banana-3"

        vid = client.post(
            f"/api/campaigns/{tid}/media/regenerate",
            json={
                "kind": "video",
                "prompt": "Motion teaser with native audio",
                "aspect_ratio": "16:9",
                "resolution": "360p",
                "duration_s": 5,
            },
        )
        assert vid.status_code == 200
        assert captured_media_calls[-1][0] == "gemini.video"
        assert captured_media_calls[-1][1]["model"] == "gemini-omni-1.2-flash"
        assert captured_media_calls[-1][2]["resolution"] == "360p"
        assert captured_media_calls[-1][2]["duration_s"] == 5

        final_detail = client.get(f"/api/campaigns/{tid}").json()
        titles = {item["title"] for item in final_detail["activity_log"]}
        assert {
            "Polish Gemini call",
            "Generating Nano Banana 3 image",
            "Rendering Omni video... 4s elapsed",
        } <= titles
        assert "Tightening hook..." in final_detail["live_thinking"]


# ---------------------------------------------------------------------------
# 12. Universal Resume from Real Persisted SQLite Checkpoints + Defect #7 Order
# ---------------------------------------------------------------------------


class _HubGraphState(TypedDict, total=False):
    user_demand: str
    llm_provider: str
    reasoning_model: str
    thinking_level: str
    stage: str
    routing_decision: dict[str, str]
    scout_signals: list[dict[str, Any]]
    topic_alternatives: list[dict[str, Any]]
    topic_proposal: dict[str, Any]
    current_draft: dict[str, Any]
    critic_history: list[dict[str, Any]]
    safety_report: dict[str, Any]
    human_approved: bool | None


def _build_hub_checkpoint_graph(
    thread_id: str,
    checkpointer: Any,
    *,
    executed_nodes: list[str],
    fail_on_writer_once: list[bool],
    pause_on_topic: bool = False,
) -> Any:
    """Build a real hub-and-spoke StateGraph backed by real ``AsyncSqliteSaver``."""

    async def guard_node(_state: _HubGraphState) -> dict[str, Any]:
        executed_nodes.append("guard")
        return {"stage": "guarded"}

    async def supervisor_node(state: _HubGraphState) -> dict[str, Any]:
        executed_nodes.append("supervisor")
        stage = state.get("stage", "guarded")
        mapping = {
            "guarded": "scout",
            "scouted": "topic",
            "topicked": "topic_checkpoint" if pause_on_topic else "researcher",
            "topic_confirmed": "researcher",
            "researched": "writer",
            "written": "human",
            "reviewed": "end",
        }
        return {"routing_decision": {"next_node": mapping.get(stage, "end")}}

    async def scout_node(state: _HubGraphState) -> dict[str, Any]:
        executed_nodes.append("scout")
        return {
            "stage": "scouted",
            "scout_signals": [
                {
                    "keyword": state.get("user_demand", "AI")[:20],
                    "platform": "x",
                    "virality_score": 0.9,
                    "sentiment_score": 0.5,
                    "sample_posts": ["Trending on X"],
                }
            ],
        }

    async def topic_node(_state: _HubGraphState) -> dict[str, Any]:
        executed_nodes.append("topic")
        alt = {
            "title": "Checkpoint Resume Angle",
            "angle": "Zero wasted work",
            "rationale": "Resumes right at writer",
            "virality_score": 0.92,
            "mood_alignment": 0.5,
            "projected_engagement": 22000.0,
            "citations": [],
        }
        return {"stage": "topicked", "topic_alternatives": [alt], "topic_proposal": alt}

    async def topic_checkpoint_node(state: _HubGraphState) -> dict[str, Any]:
        executed_nodes.append("topic_checkpoint")
        interrupt(
            {
                "kind": "topic_selection",
                "alternatives": state.get("topic_alternatives", []),
                "idempotency_key": f"{thread_id}:topic:0",
            }
        )
        return {"stage": "topic_confirmed"}

    async def researcher_node(_state: _HubGraphState) -> dict[str, Any]:
        executed_nodes.append("researcher")
        return {"stage": "researched"}

    async def writer_node(state: _HubGraphState) -> dict[str, Any]:
        executed_nodes.append("writer")
        if fail_on_writer_once and fail_on_writer_once[0]:
            fail_on_writer_once[0] = False
            msg = "Simulated crash inside writer after researcher completed"
            raise RuntimeError(msg)
        model_tag = state.get("reasoning_model") or DEFAULT_REASONING_MODEL
        posts = [
            f"1/ Resumed cleanly at writer ({model_tag}) #AI",
            "2/ Zero repeated scout, topic, or researcher work.",
        ]
        return {
            "stage": "written",
            "current_draft": {
                "draft_markdown": "\n\n---\n\n".join(posts),
                "x_thread": {"thread_posts": posts, "hashtags": ["#AI"]},
            },
            "safety_report": {
                "passed": True,
                "risk_score": 0.02,
                "recommended_action": "approve",
                "flags": [],
            },
        }

    async def human_node(_state: _HubGraphState) -> dict[str, Any]:
        executed_nodes.append("human")
        interrupt(
            {
                "kind": "human_review",
                "idempotency_key": f"{thread_id}:human:0",
                "platform": "x",
            }
        )
        return {"stage": "reviewed", "human_approved": True}

    sg: Any = StateGraph(_HubGraphState)
    nodes: tuple[tuple[str, Any], ...] = (
        ("guard", guard_node),
        ("supervisor", supervisor_node),
        ("scout", scout_node),
        ("topic", topic_node),
        ("topic_checkpoint", topic_checkpoint_node),
        ("researcher", researcher_node),
        ("writer", writer_node),
        ("human", human_node),
    )
    for name, fn in nodes:
        sg.add_node(name, fn)
    sg.set_entry_point("guard")
    sg.add_edge("guard", "supervisor")
    for spoke in ("scout", "topic", "topic_checkpoint", "researcher", "writer", "human"):
        sg.add_edge(spoke, "supervisor")
    sg.add_conditional_edges(
        "supervisor",
        lambda st: (
            str(END)
            if (st.get("routing_decision") or {}).get("next_node", "end") == "end"
            else str((st.get("routing_decision") or {})["next_node"])
        ),
        {
            "scout": "scout",
            "topic": "topic",
            "topic_checkpoint": "topic_checkpoint",
            "researcher": "researcher",
            "writer": "writer",
            "human": "human",
            str(END): str(END),
        },
    )
    return sg.compile(checkpointer=checkpointer)


def _mark_row_running_in_sqlite(db_path: Any, thread_id: str, active_node: str) -> None:
    """Simulate a crashed server leaving ``status='running'`` on disk in SQLite."""
    from openxagent.web.schemas import CampaignDetail as _CampDetail

    with sqlite3.connect(db_path) as conn:
        raw_payload = conn.execute(
            "SELECT payload_json FROM campaigns WHERE thread_id = ?", (thread_id,)
        ).fetchone()[0]
        row = _CampDetail.model_validate_json(raw_payload)
        row.status = "running"
        row.error = None
        row.active_node = active_node
        conn.execute(
            "UPDATE campaigns SET status = 'running', active_node = ?, payload_json = ? "
            "WHERE thread_id = ?",
            (active_node, row.model_dump_json(), thread_id),
        )
        conn.commit()


def test_universal_resume_real_sqlite_checkpoint_after_researcher(tmp_path: Any) -> None:
    """Verify real AsyncSqliteSaver resume picks up at writer without re-running researcher."""
    executed_run1: list[str] = []
    fail_once = [True]

    def _make_cp_manager(executed: list[str], fail_flag: list[bool]) -> CampaignManager:
        return CampaignManager(
            campaigns_db_path=tmp_path / "campaigns.sqlite",
            checkpoints_db_path=tmp_path / "checkpoints.sqlite",
            cost_ledger_db_path=tmp_path / "cost_ledger.sqlite",
            drafts_dir=tmp_path / "drafts",
            graph_factory=lambda tid, _cfg, cp: _build_hub_checkpoint_graph(
                tid,
                cp,
                executed_nodes=executed,
                fail_on_writer_once=fail_flag,
            ),
            env_status_fn=lambda: (True, True, False),
        )

    # Run 1: executes guard -> scout -> topic -> researcher -> supervisor(writer) -> writer fails!
    app1 = create_app(manager=_make_cp_manager(executed_run1, fail_once))
    with TestClient(app1) as client1:
        tid = client1.post(
            "/api/campaigns",
            json={"demand": "Resume from researcher checkpoint", "pause_for_topic": False},
        ).json()["thread_id"]
        failed_detail = _wait_for_status(client1, tid, {"failed"})
        assert failed_detail["resumable"] is True
        assert failed_detail["last_completed_node"] == "researcher"
        assert "writer" in (failed_detail["error"] or "")

        # Defect #7 check: every supervisor node_end strictly precedes its routed node_start!
        events = failed_detail["pipeline_events"]
        for idx, ev in enumerate(events):
            if ev["type"] == "node_start" and ev["message"].startswith("Routing to "):
                assert idx > 0
                prev_non_cost = next(
                    (e for e in reversed(events[:idx]) if e["type"] != "cost_tick"),
                    None,
                )
                assert prev_non_cost is not None
                assert prev_non_cost["type"] == "node_end"
                assert prev_non_cost["node"] == "supervisor"

    # Simulate an interrupted-by-server-restart row in SQLite (like camp_5a9f1ab58cc9).
    _mark_row_running_in_sqlite(tmp_path / "campaigns.sqlite", tid, "writer")

    assert "researcher" in executed_run1
    assert "scout" in executed_run1

    # Run 2 (fresh process/manager sharing exact checkpoints.sqlite & campaigns.sqlite):
    executed_run2: list[str] = []
    app2 = create_app(manager=_make_cp_manager(executed_run2, [False]))
    with TestClient(app2) as client2:
        # Startup automatically marks previously running campaign as interrupted + resumable!
        before_resume = client2.get(f"/api/campaigns/{tid}").json()
        assert before_resume["status"] == "interrupted"
        assert before_resume["resumable"] is True
        assert before_resume["last_completed_node"] == "researcher"
        assert "Interrupted by server restart" in (before_resume["error"] or "")

        listing = client2.get("/api/campaigns").json()["campaigns"]
        assert listing[0]["status"] == "interrupted"
        assert listing[0]["resumable"] is True
        assert listing[0]["last_completed_node"] == "researcher"

        # Resume with {} -> executes writer -> human without re-running earlier nodes!
        res = client2.post(f"/api/campaigns/{tid}/resume", json={})
        assert res.status_code == 200
        assert res.json()["status"] == "running"
        assert res.json()["error"] is None

        after_resume = _wait_for_status(client2, tid, {"awaiting_review"})
        assert after_resume["resumable"] is False
        assert after_resume["interrupt"]["kind"] == "human_review"
        assert after_resume["x_thread"]["posts"][0].startswith("1/ Resumed cleanly at writer")
        assert any(
            "Resuming from checkpoint (next: writer)" in item["title"]
            for item in after_resume["activity_log"]
        )

    # CRITICAL GUARANTEE: scout, topic, and researcher NEVER ran in Run 2!
    assert executed_run2 == ["writer", "supervisor", "human"]


def test_universal_resume_case_a_interrupt_restore(tmp_path: Any) -> None:
    """Verify Case A restores waiting topic_checkpoint interrupt without re-running nodes."""
    exec_a: list[str] = []
    mgr_a = CampaignManager(
        campaigns_db_path=tmp_path / "a_campaigns.sqlite",
        checkpoints_db_path=tmp_path / "a_checkpoints.sqlite",
        cost_ledger_db_path=tmp_path / "a_cost.sqlite",
        drafts_dir=tmp_path / "a_drafts",
        graph_factory=lambda tid, _cfg, cp: _build_hub_checkpoint_graph(
            tid,
            cp,
            executed_nodes=exec_a,
            fail_on_writer_once=[False],
            pause_on_topic=True,
        ),
        env_status_fn=lambda: (True, True, False),
    )
    app_a = create_app(manager=mgr_a)
    with TestClient(app_a) as client:
        tid = client.post(
            "/api/campaigns",
            json={"demand": "Interrupt restore check", "pause_for_topic": True},
        ).json()["thread_id"]
        _wait_for_status(client, tid, {"awaiting_topic"})

        # Graceful no-op resume when already awaiting_topic (200 OK)
        noop = client.post(f"/api/campaigns/{tid}/resume")
        assert noop.status_code == 200
        assert noop.json()["status"] == "awaiting_topic"

        # Mark failed manually while checkpoint still holds topic_checkpoint interrupt
        camp = mgr_a._campaigns[tid]
        camp.status = "failed"
        camp.interrupt = None
        camp.error = "Transient error"
        count_before = len(exec_a)

        restored = client.post(f"/api/campaigns/{tid}/resume", json={})
        assert restored.status_code == 200
        rdata = restored.json()
        assert rdata["status"] == "awaiting_topic"
        assert rdata["error"] is None
        assert rdata["interrupt"]["kind"] == "topic_selection"
        assert len(exec_a) == count_before  # Zero nodes re-executed!


def test_universal_resume_case_c_restart_overrides_and_guards(tmp_path: Any) -> None:
    """Verify Case C restart + overrides, capped budget raise, and 409/404 status guards."""
    fail_node1 = [True]

    def _case_c_factory(_tid: str, _cfg: CampaignConfig, cp: Any) -> Any:
        async def _entry(state: _HubGraphState) -> dict[str, Any]:
            if fail_node1[0]:
                fail_node1[0] = False
                msg = "Failed before node 1 saved"
                raise RuntimeError(msg)
            posts = [f"Restarted with {state.get('llm_provider')}/{state.get('reasoning_model')}"]
            return {
                "current_draft": {
                    "draft_markdown": posts[0],
                    "x_thread": {"thread_posts": posts, "hashtags": []},
                },
                "safety_report": {"passed": True, "risk_score": 0.01, "flags": []},
            }

        sg: Any = StateGraph(_HubGraphState)
        sg.add_node("entry", _entry)
        sg.set_entry_point("entry")
        sg.add_edge("entry", END)
        return sg.compile(checkpointer=cp)

    cost_cfg = CostConfig(
        per_run_cap_usd=5.0,
        warn_pct=0.80,
        expected_per_run_min_usd=0.05,
        expected_per_run_max_usd=5.0,
    )
    tracker = CostTracker(
        config=cost_cfg,
        db_path=tmp_path / "c_cost.sqlite",
        global_cap_usd=5.0,
    )
    mgr_c = CampaignManager(
        campaigns_db_path=tmp_path / "c_campaigns.sqlite",
        checkpoints_db_path=tmp_path / "c_checkpoints.sqlite",
        cost_ledger_db_path=tmp_path / "c_cost.sqlite",
        drafts_dir=tmp_path / "c_drafts",
        cost_tracker=tracker,
        graph_factory=_case_c_factory,
        env_status_fn=lambda: (True, True, False),
    )
    app_c = create_app(manager=mgr_c)
    with TestClient(app_c) as client:
        assert client.post("/api/campaigns/missing_tid/resume", json={}).status_code == 404

        tid = client.post(
            "/api/campaigns",
            json={"demand": "Fail before node 1", "pause_for_topic": False, "budget_cap_usd": 0.05},
        ).json()["thread_id"]
        _wait_for_status(client, tid, {"failed"})

        # Simulate per-campaign cap hit ($0.05 spent on $0.05 campaign cap, $5.00 global cap)
        with pytest.raises(BudgetExceededError):
            tracker.record_call(
                thread_id=tid,
                agent="writer",
                cost_usd=0.05,
                model=DEFAULT_REASONING_MODEL,
                modality="text",
            )
        mgr_c._campaigns[tid].status = "capped"

        # Resuming without raising budget_cap_usd is blocked (402)
        assert client.post(f"/api/campaigns/{tid}/resume", json={}).status_code == 402

        # Raising budget_cap_usd + switching provider/model/thinking succeeds!
        res = client.post(
            f"/api/campaigns/{tid}/resume",
            json={
                "budget_cap_usd": 2.5,
                "provider": "gemini",
                "reasoning_model": "gemini-4-hydrogen",
                "thinking_level": "high",
            },
        )
        assert res.status_code == 200
        body = res.json()
        assert body["provider"] == "gemini"
        assert body["reasoning_model"] == "gemini-4-hydrogen"
        assert body["thinking_level"] == "high"
        assert body["config"]["budget_cap_usd"] == 2.5

        done = _wait_for_status(client, tid, {"awaiting_review"})
        assert "gemini/gemini-4-hydrogen" in done["x_thread"]["posts"][0]

        # Status conflicts: running / approved / published -> 409
        blocked_statuses: tuple[CampaignStatus, ...] = ("running", "approved", "published")
        for blocked_status in blocked_statuses:
            mgr_c._campaigns[tid].status = blocked_status
            assert client.post(f"/api/campaigns/{tid}/resume", json={}).status_code == 409


# ---------------------------------------------------------------------------
# 13. Live Streaming Thinking & Tool Activity Events Over WebSocket
# ---------------------------------------------------------------------------


def _build_activity_stream_graph(_tid: str, _cfg: CampaignConfig, cp: Any) -> Any:
    """Build a single-node StateGraph emitting live thinking, token, tool, and LLM activities."""

    async def scout_node(_state: _HubGraphState) -> dict[str, Any]:
        await asyncio.sleep(0.06)
        emit_activity(
            "llm_start",
            "Calling Gemini 4 Neon",
            node="scout",
            meta={"model": DEFAULT_REASONING_MODEL, "provider": "openrouter"},
        )
        emit_activity("thinking_delta", "Scout thinking", node="scout", delta="Checking X... ")
        emit_activity(
            "thinking_delta",
            "Scout thinking",
            node="scout",
            delta="synthesizing signals.",
        )
        emit_activity("tool_call", "Searching X: AI agents", node="scout", meta={"query": "AI"})
        emit_activity(
            "tool_result",
            "X search offline (401)",
            node="scout",
            detail="Using model-estimated signals",
            meta={"x_search_degraded": True, "status_code": 401},
        )
        emit_activity("token_delta", "Scout output", node="scout", delta='{"signals": []}')
        emit_activity(
            "llm_done",
            "Gemini 4 Neon done",
            node="scout",
            meta={"cost_usd": 0.01, "latency_ms": 120},
        )
        return {
            "current_draft": {
                "draft_markdown": "Live streamed draft",
                "x_thread": {"thread_posts": ["Live streamed draft #AI"], "hashtags": ["#AI"]},
            },
            "safety_report": {"passed": True, "risk_score": 0.01, "flags": []},
        }

    sg: Any = StateGraph(_HubGraphState)
    sg.add_node("scout", scout_node)
    sg.set_entry_point("scout")
    sg.add_edge("scout", END)
    return sg.compile(checkpointer=cp)


def test_live_activity_thinking_ws_stream_and_persistence(tmp_path: Any) -> None:
    """Verify activity_scope fans out thinking/token/tool/LLM events live and persists logs."""
    mgr1 = CampaignManager(
        campaigns_db_path=tmp_path / "campaigns.sqlite",
        checkpoints_db_path=tmp_path / "checkpoints.sqlite",
        cost_ledger_db_path=tmp_path / "cost_ledger.sqlite",
        drafts_dir=tmp_path / "drafts",
        graph_factory=_build_activity_stream_graph,
        env_status_fn=lambda: (True, True, False),
    )
    app1 = create_app(manager=mgr1)
    with TestClient(app1) as client1:
        tid = client1.post(
            "/api/campaigns",
            json={"demand": "Live streaming activity check", "pause_for_topic": False},
        ).json()["thread_id"]

        frames: list[dict[str, Any]] = []
        with client1.websocket_connect(f"/api/campaigns/{tid}/stream") as ws:
            snap = ws.receive_json()
            assert snap["type"] == "snapshot"
            frames.append(snap)
            if snap["data"]["status"] == "running":
                for _ in range(40):
                    msg = ws.receive_json()
                    frames.append(msg)
                    if msg["type"] == "done":
                        break

        frame_types = {f["type"] for f in frames}
        assert {
            "thinking_delta",
            "token_delta",
            "tool_call",
            "tool_result",
            "llm_start",
            "llm_done",
        } <= frame_types
        thinking_deltas = "".join(f["delta"] for f in frames if f["type"] == "thinking_delta")
        assert "Checking X..." in thinking_deltas
        assert "synthesizing signals." in thinking_deltas

        detail = client1.get(f"/api/campaigns/{tid}").json()
        assert detail["x_search_degraded"] is True
        assert "Checking X..." in detail["live_thinking"]
        assert len(detail["activity_log"]) >= 4

        # Reconnecting WS client gets full snapshot immediately!
        with client1.websocket_connect(f"/api/campaigns/{tid}/stream") as ws2:
            snap2 = ws2.receive_json()
            assert snap2["type"] == "snapshot"
            assert snap2["data"]["x_search_degraded"] is True
            assert "Checking X..." in snap2["data"]["live_thinking"]
            assert len(snap2["data"]["activity_log"]) >= 4
            assert "total_usd" in snap2["data"]["cost"]

        summary = client1.get("/api/campaigns").json()["campaigns"][0]
        assert summary["x_search_degraded"] is True
        assert summary["last_completed_node"] == "scout"

    # Persisted activity_log & x_search_degraded survive full restart!
    with TestClient(create_app(manager=_make_manager(tmp_path))) as client2:
        restored = client2.get(f"/api/campaigns/{tid}").json()
        assert restored["x_search_degraded"] is True
        assert len(restored["activity_log"]) >= 4
        assert restored["last_completed_node"] == "scout"


# ---------------------------------------------------------------------------
# 14. D10/D11 Global Cap Endpoint, Global-Cap Resume, Case A $0 Restore,
#     Granular Media Parameter Forwarding & Grok 4.7 Health Status
# ---------------------------------------------------------------------------


def test_patch_budget_cap_persists_and_global_cap_resume_succeeds(tmp_path: Any) -> None:
    """Verify PATCH /api/budget/cap, D10/D11 global-cap resume, and Case A $0 restore."""
    db_cost = tmp_path / "d10_cost.sqlite"
    db_camp = tmp_path / "d10_campaigns.sqlite"
    db_cp = tmp_path / "d10_checkpoints.sqlite"
    drafts_dir = tmp_path / "d10_drafts"
    (drafts_dir / "images").mkdir(parents=True, exist_ok=True)
    (drafts_dir / "videos").mkdir(parents=True, exist_ok=True)

    tracker = CostTracker(
        config=CostConfig(
            per_run_cap_usd=5.0,
            warn_pct=0.80,
            expected_per_run_min_usd=0.05,
            expected_per_run_max_usd=5.0,
        ),
        db_path=db_cost,
        global_cap_usd=5.0,
    )

    def _d10_graph_factory(tid: str, cfg: CampaignConfig, cp: Any) -> Any:
        if "Globally capped" not in tid and not cfg.pause_for_topic:
            # 2-node mid-pipeline graph that blows past $5.00 global cap on node 2
            async def step1(_s: _FakeGraphState) -> dict[str, Any]:
                return {"topic_proposal": {"title": "Cap test", "angle": "Mid-run cap"}}

            async def step2(_s: _FakeGraphState) -> dict[str, Any]:
                if tracker.get_global_spend() < 5.0:
                    tracker.record_call(
                        thread_id="historical_camp",
                        agent="writer",
                        cost_usd=5.26,
                        model=DEFAULT_REASONING_MODEL,
                        modality="text",
                    )
                return {
                    "current_draft": {
                        "draft_markdown": "Recovered after cap raise",
                        "x_thread": {"thread_posts": ["Recovered after global cap raise! #AI"]},
                    },
                    "safety_report": {"passed": True, "risk_score": 0.01, "flags": []},
                }

            sg: Any = StateGraph(_FakeGraphState)
            sg.add_node("scout", step1)
            sg.add_node("writer", step2)
            sg.set_entry_point("scout")
            sg.add_edge("scout", "writer")
            sg.add_edge("writer", END)
            return sg.compile(checkpointer=cp)
        return _build_fake_langgraph(
            tid, cfg, cp, cost_tracker=tracker, drafts_dir_images=drafts_dir / "images"
        )

    mgr = CampaignManager(
        campaigns_db_path=db_camp,
        checkpoints_db_path=db_cp,
        cost_ledger_db_path=db_cost,
        drafts_dir=drafts_dir,
        global_budget_cap_usd=5.0,
        cost_tracker=tracker,
        graph_factory=_d10_graph_factory,
        env_status_fn=lambda: (True, True, False),
    )

    with TestClient(create_app(manager=mgr)) as client:
        # 1. Health reports Grok 4.7 Live X search backend
        health = client.get("/api/health").json()
        assert health["x_search_backend"] == "grok"
        assert health["grok_x_search_model"] == "x-ai/grok-4.7"

        # 2. Launch a campaign that pauses at topic_checkpoint (Case A test)
        tid_case_a = client.post(
            "/api/campaigns",
            json={"demand": "Case A interrupt under global cap", "pause_for_topic": True},
        ).json()["thread_id"]
        _wait_for_status(client, tid_case_a, {"awaiting_topic"})

        # 3. Launch a second campaign that hits global cap mid-pipeline (Case B -> capped!)
        tid_capped = client.post(
            "/api/campaigns",
            json={"demand": "Globally capped campaign", "pause_for_topic": False},
        ).json()["thread_id"]
        _wait_for_status(client, tid_capped, {"capped"})
        mgr._campaigns[tid_case_a].status = "interrupted"

        # Case A (waiting interrupt restore) costs $0 -> MUST succeed even when globally capped!
        res_a = client.post(f"/api/campaigns/{tid_case_a}/resume", json={})
        assert res_a.status_code == 200
        assert res_a.json()["status"] == "awaiting_topic"

        # Resuming mid-pipeline capped campaign WITHOUT raising cap still returns 402
        assert client.post(f"/api/campaigns/{tid_capped}/resume", json={}).status_code == 402

        # Raising budget_cap_usd auto-extends global cap and succeeds (200 OK!)
        res_auto = client.post(
            f"/api/campaigns/{tid_capped}/resume",
            json={"budget_cap_usd": 8.0},
        )
        assert res_auto.status_code == 200
        assert res_auto.json()["config"]["budget_cap_usd"] == 8.0
        done_capped = _wait_for_status(client, tid_capped, {"awaiting_review"})
        assert "Recovered after global cap raise" in done_capped["x_thread"]["posts"][0]

        budget_after_auto = client.get("/api/budget").json()
        assert budget_after_auto["global_cap_usd"] > budget_after_auto["global_spend_usd"]

        # PATCH /api/budget/cap raises and persists cap cleanly
        patch_resp = client.patch("/api/budget/cap", json={"global_cap_usd": 25.0})
        assert patch_resp.status_code == 200
        assert patch_resp.json()["global_cap_usd"] == 25.0

        # Invalid cap rejected with 422
        assert client.patch("/api/budget/cap", json={"global_cap_usd": 0.0}).status_code == 422
        assert client.patch("/api/budget/cap", json={"global_cap_usd": 999.0}).status_code == 422

    # Persisted $25.00 global cap survives full restart!
    mgr_restarted = CampaignManager(
        campaigns_db_path=db_camp,
        checkpoints_db_path=db_cp,
        cost_ledger_db_path=db_cost,
        drafts_dir=drafts_dir,
        global_budget_cap_usd=5.0,
        env_status_fn=lambda: (True, True, False),
    )
    with TestClient(create_app(manager=mgr_restarted)) as client2:
        assert client2.get("/api/budget").json()["global_cap_usd"] == 25.0


def test_create_app_honors_settings_global_cost_cap_usd(
    tmp_path: Any,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Verify create_app() wires Settings.global_cost_cap_usd & isolated data/ paths."""
    from openxagent.settings import get_settings

    monkeypatch.setattr("openxagent.web.app.load_dotenv", lambda **_kw: False)
    monkeypatch.setenv("OPENXAGENT_GLOBAL_COST_CAP_USD", "18.5")
    monkeypatch.setenv("OPENXAGENT_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("OPENXAGENT_CAMPAIGNS_DB_PATH", str(tmp_path / "campaigns.sqlite"))
    monkeypatch.setenv("OPENXAGENT_CHECKPOINTER__SQLITE_PATH", str(tmp_path / "checkpoints.sqlite"))
    monkeypatch.setenv("OPENXAGENT_COST_LEDGER_PATH", str(tmp_path / "cost_ledger.sqlite"))
    monkeypatch.setenv("OPENXAGENT_DRAFTS_DIR", str(tmp_path / "drafts"))
    monkeypatch.setenv("OPENXAGENT_CHROMA_PATH", str(tmp_path / "chroma"))
    monkeypatch.setenv("OPENXAGENT_X_TOKEN_STORE_PATH", str(tmp_path / "x_tokens.sqlite"))
    get_settings.cache_clear()
    try:
        app = create_app()
        assert app.state.campaign_manager._global_budget_cap_usd == pytest.approx(18.5)
    finally:
        get_settings.cache_clear()


def test_granular_media_parameters_create_resume_and_regenerate(tmp_path: Any) -> None:
    """Verify all granular image & video parameters persist and forward end-to-end."""
    captured_reqs: list[RegenerateMediaRequest] = []
    mgr = _make_manager(tmp_path / "media_params")
    orig_img = mgr._image_generator
    orig_vid = mgr._video_generator
    assert orig_img is not None and orig_vid is not None

    async def _rec_img(req: RegenerateMediaRequest, tid: str, ddir: Any) -> MediaAssetItem:
        captured_reqs.append(req)
        return await orig_img(req, tid, ddir)

    async def _rec_vid(req: RegenerateMediaRequest, tid: str, ddir: Any) -> MediaAssetItem:
        captured_reqs.append(req)
        return await orig_vid(req, tid, ddir)

    mgr._image_generator = _rec_img
    mgr._video_generator = _rec_vid

    with TestClient(create_app(manager=mgr)) as client:
        create_resp = client.post(
            "/api/campaigns",
            json={
                "demand": "Granular media parameter check",
                "pause_for_topic": False,
                "generate_images": True,
                "generate_video": True,
                "image_count": 3,
                "image_resolution": "2K",
                "image_aspect_ratio": "4:5",
                "image_background": "transparent",
                "image_output_format": "webp",
                "image_output_quality": 85,
                "image_style_preset": "cinematic",
                "image_negative_prompt": "watermark",
                "image_seed": 42,
                "video_resolution": "1080p",
                "video_aspect_ratio": "9:16",
                "video_duration_s": 8,
                "video_generate_audio": False,
                "video_audio_prompt": "Synth pulse",
                "video_fps": 30,
                "video_camera_motion": "dolly_in",
                "video_negative_prompt": "shaky",
                "video_seed": 99,
            },
        )
        assert create_resp.status_code == 201
        tid = create_resp.json()["thread_id"]
        detail = _wait_for_status(client, tid, {"awaiting_review"})
        cfg = detail["config"]
        expected_cfg = {
            "image_count": 3,
            "image_resolution": "2K",
            "image_aspect_ratio": "4:5",
            "image_background": "transparent",
            "image_output_format": "webp",
            "image_output_quality": 85,
            "image_style_preset": "cinematic",
            "image_negative_prompt": "watermark",
            "image_seed": 42,
            "video_resolution": "1080p",
            "video_aspect_ratio": "9:16",
            "video_duration_s": 8,
            "video_generate_audio": False,
            "video_audio_prompt": "Synth pulse",
            "video_fps": 30,
            "video_camera_motion": "dolly_in",
            "video_negative_prompt": "shaky",
            "video_seed": 99,
        }
        for key, expected_val in expected_cfg.items():
            assert cfg[key] == expected_val

        # Regenerate image with prefixed Studio contract fields (zero 422!)
        r_img = client.post(
            f"/api/campaigns/{tid}/media/regenerate",
            json={
                "kind": "image",
                "prompt": "Obsidian gold hero",
                "image_resolution": "4K",
                "image_aspect_ratio": "21:9",
                "image_background": "transparent",
                "image_output_format": "webp",
                "image_output_quality": 90,
                "image_style_preset": "cyber_noir",
                "image_negative_prompt": "text",
            },
        )
        assert r_img.status_code == 200
        assert captured_reqs[-1].image_resolution == "4K"
        assert captured_reqs[-1].image_aspect_ratio == "21:9"
        assert captured_reqs[-1].image_output_format == "webp"
        assert r_img.json()["asset"]["resolution"] == "4K"
        assert r_img.json()["asset"]["aspect_ratio"] == "21:9"
        assert r_img.json()["asset"]["output_format"] == "webp"

        # Regenerate video with prefixed Studio contract fields
        r_vid = client.post(
            f"/api/campaigns/{tid}/media/regenerate",
            json={
                "kind": "video",
                "prompt": "Dynamic launch teaser",
                "video_resolution": "1080p",
                "video_aspect_ratio": "9:16",
                "video_duration_s": 10,
                "video_generate_audio": True,
                "video_audio_prompt": "Ambient orchestral rise",
                "video_fps": 60,
                "video_camera_motion": "orbit",
                "video_negative_prompt": "flicker",
                "video_seed": 77,
            },
        )
        assert r_vid.status_code == 200
        assert captured_reqs[-1].video_fps == 60
        assert captured_reqs[-1].video_camera_motion == "orbit"
        assert captured_reqs[-1].video_audio_prompt == "Ambient orchestral rise"
        assert r_vid.json()["asset"]["fps"] == 60
        assert r_vid.json()["asset"]["has_audio"] is True

        # Resume accepts media overrides cleanly
        mgr._campaigns[tid].status = "failed"
        res_override = client.post(
            f"/api/campaigns/{tid}/resume",
            json={
                "image_resolution": "4K",
                "video_duration_s": 12,
                "video_fps": 60,
            },
        )
        assert res_override.status_code == 200
        assert res_override.json()["config"]["image_resolution"] == "4K"
        assert res_override.json()["config"]["video_duration_s"] == 12
        assert res_override.json()["config"]["video_fps"] == 60


# ---------------------------------------------------------------------------
# 16. Paused / Capped Draft Approval with On-Demand Safety Gate
# ---------------------------------------------------------------------------


def _seed_paused_campaign(
    manager: CampaignManager,
    *,
    thread_id: str,
    status: CampaignStatus = "capped",
    posts: list[str] | None = None,
    safety: SafetyDetail | None = None,
    budget_cap_usd: float = 0.50,
    error: str | None = "Campaign budget cap ($0.50) reached",
) -> CampaignDetail:
    now = utc_now_iso()
    detail = CampaignDetail(
        thread_id=thread_id,
        demand="Capped draft review & publish recovery test",
        mode="thread",
        status=status,
        active_node=None,
        last_completed_node="writer" if posts else "researcher",
        human_approved=False,
        config=CampaignConfig(budget_cap_usd=budget_cap_usd),
        x_thread=XThreadDetail(posts=posts) if posts is not None else None,
        safety=safety,
        error=error,
        created_at=now,
        updated_at=now,
    )
    manager._campaigns[thread_id] = detail
    return detail


def test_capped_campaign_approve_runs_on_demand_safety_and_unlocks_publish(
    tmp_path: Any,
) -> None:
    """Approving a capped/interrupted/failed draft with safety=None runs safety & unlocks X."""
    safety_calls: list[str] = []
    hmac_keys: list[str] = []
    mgr_holder: list[CampaignManager] = []

    async def fake_safety(campaign: CampaignDetail) -> SafetyDetail:
        safety_calls.append(campaign.thread_id)
        # Verify per-campaign cap allowance bump lets safety record real cost under global cap!
        mgr_holder[0].cost_tracker.record_call(
            thread_id=campaign.thread_id,
            agent="safety",
            cost_usd=0.008,
            model=DEFAULT_REASONING_MODEL,
            modality="text",
        )
        return SafetyDetail(
            passed=True,
            risk_score=0.04,
            recommended_action="approve",
            flags=[],
        )

    def tracking_hmac(key: str, *, thread_id: str = "", decision: str = "") -> str:
        hmac_keys.append(key)
        return generate_hmac_token(key, thread_id=thread_id, decision=decision)

    mgr = _make_manager(
        tmp_path,
        global_cap_usd=5.0,
        safety_evaluator=fake_safety,
        hmac_generator=tracking_hmac,
    )
    mgr_holder.append(mgr)

    with TestClient(create_app(manager=mgr)) as client:
        # 1. Capped campaign (spent $0.52 against $0.50 thread cap, global $0.52 < $5.00)
        tid = "camp_capped_draft1"
        mgr._set_tracker_thread_cap(tid, 0.50)
        with pytest.raises(BudgetExceededError):
            mgr.cost_tracker.record_call(
                thread_id=tid,
                agent="editor",
                cost_usd=0.52,
                model=DEFAULT_REASONING_MODEL,
                modality="text",
            )
        _seed_paused_campaign(
            mgr,
            thread_id=tid,
            status="capped",
            posts=["1/ Ship fast with safety gates intact #AI", "2/ Verified on X."],
            safety=None,
            budget_cap_usd=0.50,
            error="Campaign budget exceeded: $0.52 >= $0.50",
        )

        # Publishing BEFORE approval is still blocked (409)
        pre_pub = client.post(f"/api/campaigns/{tid}/publish", json={"dry_run": True})
        assert pre_pub.status_code == 409
        assert "human-approved" in pre_pub.json()["detail"].lower()

        # Approve capped draft -> triggers on-demand safety, signs HMAC, clears error
        approve_resp = client.post(
            f"/api/campaigns/{tid}/review",
            json={
                "decision": "approve",
                "edited_posts": [
                    "1/ Edited hook ready for X #AI",
                    "2/ Safety verified before launch.",
                ],
            },
        )
        assert approve_resp.status_code == 200
        body = approve_resp.json()
        assert safety_calls == [tid]
        assert len(hmac_keys) == 1
        assert body["status"] == "approved"
        assert body["human_approved"] is True
        assert body["resumable"] is False
        assert body["error"] is None
        assert body["interrupt"] is None
        assert body["active_node"] is None
        assert body["last_completed_node"] == "human"
        assert body["safety"] is not None
        assert body["safety"]["passed"] is True
        assert body["safety"]["recommended_action"] == "approve"
        assert body["x_thread"]["posts"][0] == "1/ Edited hook ready for X #AI"
        assert body["cost"]["total_usd"] >= 0.528
        human_events = [
            e
            for e in body["pipeline_events"]
            if e["type"] == "state_update" and e["node"] == "human"
        ]
        assert any(
            e["message"] == "Approved by reviewer (safety verified)"
            and e["data"] == {"decision": "approve", "human_approved": True, "status": "approved"}
            for e in human_events
        )

        # Persisted state matches and immediately unlocks Dry-Run publish (200 OK!)
        fetched = client.get(f"/api/campaigns/{tid}").json()
        assert fetched["status"] == "approved"
        assert fetched["human_approved"] is True

        dry_pub = client.post(f"/api/campaigns/{tid}/publish", json={"dry_run": True})
        assert dry_pub.status_code == 200
        assert dry_pub.json()["publish_receipt"]["status"] == "dry_run_ok"


def test_interrupted_and_failed_drafts_approve_via_safety_output(tmp_path: Any) -> None:
    """Interrupted & failed campaigns with drafts approve cleanly via SafetyOutput hook."""

    async def fake_safety_output(_campaign: CampaignDetail) -> SafetyOutput:
        return SafetyOutput(
            passed=True,
            risk_score=0.03,
            flags=[],
            recommended_action="approve",
            moderation_models=[DEFAULT_REASONING_MODEL],
            trace=TraceMetadata(
                run_id=uuid4(),
                node_name="safety",
                iteration=0,
                cost=CostBreakdown(llm_usd=0.006, total_usd=0.006),
                latency_ms=35,
            ),
        )

    mgr = _make_manager(tmp_path, safety_evaluator=fake_safety_output)
    with TestClient(create_app(manager=mgr)) as client:
        _seed_paused_campaign(
            mgr,
            thread_id="camp_interrupted_out",
            status="interrupted",
            posts=["Interrupted thread ready after restart."],
            safety=None,
            error="Interrupted by server restart",
        )
        int_resp = client.post(
            "/api/campaigns/camp_interrupted_out/review",
            json={"decision": "approve"},
        )
        assert int_resp.status_code == 200
        assert int_resp.json()["status"] == "approved"
        assert int_resp.json()["human_approved"] is True
        assert int_resp.json()["safety"]["passed"] is True

        _seed_paused_campaign(
            mgr,
            thread_id="camp_failed_draft",
            status="failed",
            posts=["Draft written before downstream visual error."],
            safety=None,
            error="Transient upstream error",
        )
        fail_resp = client.post(
            "/api/campaigns/camp_failed_draft/review",
            json={"decision": "approve"},
        )
        assert fail_resp.status_code == 200
        assert fail_resp.json()["status"] == "approved"
        assert fail_resp.json()["error"] is None


def test_capped_campaign_approve_blocked_by_on_demand_safety(tmp_path: Any) -> None:
    """Failed on-demand safety returns 409, persists safety report, and keeps unapproved."""

    async def blocking_safety(campaign: CampaignDetail) -> SafetyDetail:
        if campaign.thread_id == "camp_block_action":
            return SafetyDetail(
                passed=True,
                risk_score=0.82,
                recommended_action="block",
                flags=[],
            )
        return SafetyDetail(
            passed=False,
            risk_score=0.91,
            recommended_action="block",
            flags=[
                SafetyFlagItem(
                    category="pii_leak",
                    severity="high",
                    description="Detected credential or personal email in tweet.",
                    source_text_snippet="secret@example.com",
                    rule_id="pii_regex_scan",
                    confidence=1.0,
                )
            ],
        )

    mgr = _make_manager(tmp_path, safety_evaluator=blocking_safety)
    with TestClient(create_app(manager=mgr)) as client:
        tid = "camp_unsafe_capped"
        _seed_paused_campaign(
            mgr,
            thread_id=tid,
            status="capped",
            posts=["Contact me at secret@example.com for API keys."],
            safety=None,
        )

        resp = client.post(f"/api/campaigns/{tid}/review", json={"decision": "approve"})
        assert resp.status_code == 409
        assert "failed safety checks" in resp.json()["detail"].lower()

        persisted = client.get(f"/api/campaigns/{tid}").json()
        assert persisted["human_approved"] is False
        assert persisted["status"] == "capped"
        assert persisted["safety"] is not None
        assert persisted["safety"]["passed"] is False
        assert persisted["safety"]["recommended_action"] == "block"
        assert len(persisted["safety"]["flags"]) == 1
        assert persisted["safety"]["flags"][0]["category"] == "pii_leak"

        # Publish remains strictly blocked on safety (409)
        pub = client.post(f"/api/campaigns/{tid}/publish", json={"dry_run": True})
        assert pub.status_code == 409
        assert "safety" in pub.json()["detail"].lower()

        # Also block when recommended_action == "block" even if passed flag were True
        _seed_paused_campaign(
            mgr,
            thread_id="camp_block_action",
            status="capped",
            posts=["Borderline draft."],
            safety=None,
        )
        block_resp = client.post(
            "/api/campaigns/camp_block_action/review",
            json={"decision": "approve"},
        )
        assert block_resp.status_code == 409
        assert client.get("/api/campaigns/camp_block_action").json()["human_approved"] is False


def test_capped_campaign_approve_without_tweets_and_status_guards(tmp_path: Any) -> None:
    """Approving a capped draft without tweets or in non-reviewable states returns 409."""
    called = False

    async def should_not_run(_campaign: CampaignDetail) -> SafetyDetail:
        nonlocal called
        called = True
        return SafetyDetail(passed=True, risk_score=0.0, recommended_action="approve", flags=[])

    mgr = _make_manager(tmp_path, safety_evaluator=should_not_run)
    with TestClient(create_app(manager=mgr)) as client:
        # Capped with x_thread=None -> 409
        _seed_paused_campaign(mgr, thread_id="camp_no_thread", status="capped", posts=None)
        r_none = client.post("/api/campaigns/camp_no_thread/review", json={"decision": "approve"})
        assert r_none.status_code == 409

        # Capped with empty posts -> 409
        _seed_paused_campaign(mgr, thread_id="camp_empty_posts", status="capped", posts=[])
        r_empty = client.post(
            "/api/campaigns/camp_empty_posts/review",
            json={"decision": "approve"},
        )
        assert r_empty.status_code == 409

        # Non-reviewable statuses (running, awaiting_topic, published) -> 409 even with posts
        for bad_status in ("running", "awaiting_topic", "published"):
            tid = f"camp_bad_{bad_status}"
            _seed_paused_campaign(mgr, thread_id=tid, status=bad_status, posts=["Has tweet"])
            r_bad = client.post(f"/api/campaigns/{tid}/review", json={"decision": "approve"})
            assert r_bad.status_code == 409

        # Revise on approved or capped (no active human_review interrupt) -> 409
        _seed_paused_campaign(
            mgr,
            thread_id="camp_approved_revise",
            status="approved",
            posts=["Already approved"],
            safety=SafetyDetail(passed=True, risk_score=0.01, recommended_action="approve"),
        )
        assert (
            client.post(
                "/api/campaigns/camp_approved_revise/review",
                json={"decision": "revise", "feedback": "Tighten hook"},
            ).status_code
            == 409
        )
        assert (
            client.post(
                "/api/campaigns/camp_no_thread/review",
                json={"decision": "revise", "feedback": "Tighten hook"},
            ).status_code
            == 409
        )
        assert called is False


def test_capped_campaign_reject_marks_rejected_cleanly(tmp_path: Any) -> None:
    """Rejecting a capped/paused campaign transitions it cleanly to failed & resumable."""
    called = False

    async def should_not_run(_campaign: CampaignDetail) -> SafetyDetail:
        nonlocal called
        called = True
        return SafetyDetail(passed=True, risk_score=0.0, recommended_action="approve", flags=[])

    mgr = _make_manager(tmp_path, safety_evaluator=should_not_run)
    with TestClient(create_app(manager=mgr)) as client:
        tid = "camp_capped_reject"
        _seed_paused_campaign(
            mgr,
            thread_id=tid,
            status="capped",
            posts=["Draft to reject"],
            safety=None,
        )

        resp = client.post(
            f"/api/campaigns/{tid}/review",
            json={"decision": "reject", "feedback": "Angle is off-brand"},
        )
        assert resp.status_code == 200
        body = resp.json()
        assert body["status"] == "failed"
        assert body["human_approved"] is False
        assert body["resumable"] is True
        assert body["error"] == "Angle is off-brand"
        assert body["last_completed_node"] == "human"
        assert called is False

        persisted = client.get(f"/api/campaigns/{tid}").json()
        assert persisted["status"] == "failed"
        assert persisted["error"] == "Angle is off-brand"


# ---------------------------------------------------------------------------
# 16. Compiled React Studio Static Bundle & Wave 2B Web Hardening Invariants
# ---------------------------------------------------------------------------


class TestStudioStaticBundle:
    """Verify the compiled React SPA bundle exists and is served cleanly by FastAPI."""

    def test_static_bundle_exists_and_served(self, tmp_path: Any) -> None:
        from pathlib import Path

        repo_root = Path(__file__).resolve().parents[3]
        static_dir = repo_root / "src" / "openxagent" / "web" / "static"
        index_html = static_dir / "index.html"
        assert index_html.is_file(), "Run `npm run build` in frontend/ first"

        app = create_app(manager=_make_manager(tmp_path), static_dir=static_dir)
        with TestClient(app) as client:
            resp = client.get("/")
            assert resp.status_code == 200
            assert '<div id="root"></div>' in resp.text
            assert "openxagent" in resp.text.lower()

            health = client.get("/api/health")
            assert health.status_code == 200
            assert health.json()["status"] == "ok"


def test_p0_1_patch_and_polish_invalidate_safety_and_block_publish(tmp_path: Any) -> None:
    """P0 #1: Mutating PATCH /thread or POST /polish resets safety & approval until re-approved."""
    safety_runs: list[str] = []

    async def counting_safety(campaign: CampaignDetail) -> SafetyDetail:
        safety_runs.append(campaign.thread_id)
        return SafetyDetail(passed=True, risk_score=0.03, recommended_action="approve", flags=[])

    mgr = _make_manager(tmp_path, safety_evaluator=counting_safety)
    with TestClient(create_app(manager=mgr)) as client:
        tid = client.post(
            "/api/campaigns",
            json={"demand": "P0-1 edit invalidation test", "pause_for_topic": False},
        ).json()["thread_id"]
        _wait_for_status(client, tid, {"awaiting_review"})

        # Initial approval succeeds cleanly
        approved = client.post(f"/api/campaigns/{tid}/review", json={"decision": "approve"})
        assert approved.status_code == 200
        assert approved.json()["status"] == "approved"
        assert approved.json()["human_approved"] is True
        original_posts = list(approved.json()["x_thread"]["posts"])

        # Non-mutating PATCH (same posts, attachment-only update) MUST preserve approval
        noop_patch = client.patch(
            f"/api/campaigns/{tid}/thread",
            json={"posts": original_posts, "attachments": {"0": []}},
        )
        assert noop_patch.status_code == 200
        assert noop_patch.json()["status"] == "approved"
        assert noop_patch.json()["human_approved"] is True
        assert noop_patch.json()["safety"] is not None

        # Mutating PATCH resets safety=None, human_approved=False, approved -> awaiting_review
        mut_patch = client.patch(
            f"/api/campaigns/{tid}/thread",
            json={"posts": ["Edited unreviewed claim post #AI"]},
        )
        assert mut_patch.status_code == 200
        body = mut_patch.json()
        assert body["safety"] is None
        assert body["human_approved"] is False
        assert body["status"] == "awaiting_review"

        # Publish is blocked with 409 until re-approved
        assert (
            client.post(f"/api/campaigns/{tid}/publish", json={"dry_run": True}).status_code == 409
        )

        # Re-approval invokes on-demand safety and restores publish readiness
        reapproved = client.post(f"/api/campaigns/{tid}/review", json={"decision": "approve"})
        assert reapproved.status_code == 200
        assert reapproved.json()["status"] == "approved"
        assert reapproved.json()["human_approved"] is True
        assert reapproved.json()["safety"]["passed"] is True
        assert len(safety_runs) == 1
        assert (
            client.post(f"/api/campaigns/{tid}/publish", json={"dry_run": True}).status_code == 200
        )

        # POST /polish mutates text -> resets safety/approval and downgrades status
        polished = client.post(
            f"/api/campaigns/{tid}/polish",
            json={"instruction": "Make punchier"},
        )
        assert polished.status_code == 200
        pbody = polished.json()
        assert pbody["safety"] is None
        assert pbody["human_approved"] is False
        assert pbody["status"] == "awaiting_review"

        # Publish blocked again until re-approved after polish
        assert (
            client.post(f"/api/campaigns/{tid}/publish", json={"dry_run": True}).status_code == 409
        )
        reapproved2 = client.post(f"/api/campaigns/{tid}/review", json={"decision": "approve"})
        assert reapproved2.status_code == 200
        assert len(safety_runs) == 2
        assert (
            client.post(f"/api/campaigns/{tid}/publish", json={"dry_run": True}).status_code == 200
        )


def test_p0_2_hmac_deep_links_signed_and_gated(tmp_path: Any) -> None:
    """P0 #2: interrupts._build_payload emits signed URLs & handle_hmac_decision enforces gates."""
    from urllib.parse import parse_qs, urlparse

    from openxagent.graph.interrupts import _build_payload
    from openxagent.graph.state import DEFAULT_ITERATION_COUNT

    # 1. graph/interrupts.py:_build_payload emits signed &token= approve/reject URLs
    idem_key = "camp_hmac_signed:human:1"
    payload = _build_payload(
        {
            "thread_id": "camp_hmac_signed",
            "user_demand": "Signed deep link test",
            "critic_history": [],
            "safety_report": SafetyOutput(
                passed=True,
                risk_score=0.05,
                recommended_action="approve",
                trace=TraceMetadata.unset(),
            ),
            "iteration_count": dict(DEFAULT_ITERATION_COUNT),
        },
        draft_text="1/ Signed X thread",
        draft_hash="sha256:abc",
        idempotency_key=idem_key,
    )
    approve_qs = parse_qs(urlparse(payload.approve_url).query)
    reject_qs = parse_qs(urlparse(payload.reject_url).query)
    assert approve_qs["key"] == [idem_key]
    assert reject_qs["key"] == [idem_key]
    assert len(approve_qs.get("token", [""])[0]) >= 32
    assert approve_qs["token"] != reject_qs["token"]
    assert (
        verify_hmac_token(
            idem_key,
            approve_qs["token"][0],
            thread_id="camp_hmac_signed",
            decision="approve",
        )
        is True
    )
    assert (
        verify_hmac_token(
            idem_key,
            reject_qs["token"][0],
            thread_id="camp_hmac_signed",
            decision="approve",
        )
        is False
    )

    mgr = _make_manager(tmp_path)
    with TestClient(create_app(manager=mgr)) as client:
        # 2. Live campaign paused at human_review accepts signed deep-link token from _build_payload
        tid = client.post(
            "/api/campaigns",
            json={"demand": "Signed deep link approval", "pause_for_topic": False},
        ).json()["thread_id"]
        review = _wait_for_status(client, tid, {"awaiting_review"})
        live_key = review["interrupt"]["idempotency_key"]
        signed_payload = _build_payload(
            {
                "thread_id": tid,
                "user_demand": "Signed deep link approval",
                "critic_history": [],
                "iteration_count": dict(DEFAULT_ITERATION_COUNT),
            },
            draft_text="Draft body",
            draft_hash="sha256:def",
            idempotency_key=live_key,
        )
        live_qs = parse_qs(urlparse(signed_payload.approve_url).query)
        signed_token = live_qs["token"][0]

        # Tampered token rejected with 403
        assert (
            client.post(
                f"/api/campaigns/{tid}/approve",
                params={"key": live_key, "token": "tampered-token"},
            ).status_code
            == 403
        )

        # GET confirmation page succeeds without mutating campaign
        confirm_resp = client.get(
            f"/api/campaigns/{tid}/approve",
            params={"key": live_key, "token": signed_token},
        )
        assert confirm_resp.status_code == 200
        assert client.get(f"/api/campaigns/{tid}").json()["status"] == "awaiting_review"

        # Valid signed token on POST approves campaign (200)
        ok_resp = client.post(
            f"/api/campaigns/{tid}/approve",
            params={"key": live_key, "token": signed_token},
        )
        assert ok_resp.status_code == 200
        assert ok_resp.json()["status"] == "approved"

        # 3. handle_hmac_decision blocks non-awaiting_review statuses (published, running, approved)
        for blocked_status in ("published", "running", "approved"):
            bad_tid = f"camp_hmac_{blocked_status}"
            _seed_paused_campaign(
                mgr,
                thread_id=bad_tid,
                status=blocked_status,
                posts=["Status gate test"],
                safety=SafetyDetail(passed=True, risk_score=0.01, recommended_action="approve"),
            )
            k = f"{bad_tid}:human:1"
            t = generate_hmac_token(k, thread_id=bad_tid, decision="approve")
            resp = client.post(
                f"/api/campaigns/{bad_tid}/approve",
                params={"key": k, "token": t},
            )
            assert resp.status_code == 409, f"Expected 409 for status={blocked_status}"

        # 4. handle_hmac_decision blocks failed/missing safety even in awaiting_review
        for name, safety_obj in (
            (
                "failed",
                SafetyDetail(passed=False, risk_score=0.91, recommended_action="block", flags=[]),
            ),
            ("missing", None),
        ):
            unsafe_tid = f"camp_hmac_unsafe_{name}"
            _seed_paused_campaign(
                mgr,
                thread_id=unsafe_tid,
                status="awaiting_review",
                posts=["Unsafe HMAC attempt"],
                safety=safety_obj,
            )
            k = f"{unsafe_tid}:human:1"
            t = generate_hmac_token(k, thread_id=unsafe_tid, decision="approve")
            resp = client.post(
                f"/api/campaigns/{unsafe_tid}/approve",
                params={"key": k, "token": t},
            )
            assert resp.status_code == 409, f"Expected 409 for safety={name}"


def test_create_app_forwards_all_settings_data_paths(
    tmp_path: Any,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Verify create_app() forwards every Settings data/ path into CampaignManager."""
    from pathlib import Path

    from openxagent.settings import get_settings

    root = Path(tmp_path) / "custom_data"
    campaigns_db = root / "campaigns.sqlite"
    checkpoints_db = root / "checkpoints.sqlite"
    cost_db = root / "cost_ledger.sqlite"
    drafts_dir = root / "drafts"
    chroma_dir = root / "chroma"
    x_tokens_db = root / "x_tokens.sqlite"

    monkeypatch.setattr("openxagent.web.app.load_dotenv", lambda **_kw: False)
    monkeypatch.setenv("OPENXAGENT_DATA_DIR", str(root))
    monkeypatch.setenv("OPENXAGENT_CAMPAIGNS_DB_PATH", str(campaigns_db))
    monkeypatch.setenv("OPENXAGENT_CHECKPOINTER__SQLITE_PATH", str(checkpoints_db))
    monkeypatch.setenv("OPENXAGENT_COST_LEDGER_PATH", str(cost_db))
    monkeypatch.setenv("OPENXAGENT_DRAFTS_DIR", str(drafts_dir))
    monkeypatch.setenv("OPENXAGENT_CHROMA_PATH", str(chroma_dir))
    monkeypatch.setenv("OPENXAGENT_X_TOKEN_STORE_PATH", str(x_tokens_db))
    get_settings.cache_clear()
    try:
        app = create_app()
        mgr = app.state.campaign_manager
        assert Path(mgr._campaigns_db_path) == campaigns_db
        assert Path(mgr._checkpoints_db_path) == checkpoints_db
        assert mgr._cost_ledger_db_path == cost_db
        assert mgr.drafts_dir == drafts_dir
        assert mgr._chroma_path == chroma_dir
        assert Path(mgr._x_token_store.db_path) == x_tokens_db

        with TestClient(app) as client:
            assert client.get("/api/health").status_code == 200
        assert campaigns_db.is_file()
        assert cost_db.is_file()
    finally:
        get_settings.cache_clear()


def test_get_budget_exact_sql_totals_past_200_calls(tmp_path: Any) -> None:
    """Verify GET /api/budget uses SQL GROUP BY totals accurately past 200 calls."""
    mgr = _make_manager(tmp_path, global_cap_usd=50.0)
    with TestClient(create_app(manager=mgr)) as client:
        tracker = mgr.cost_tracker
        tracker.set_thread_cap("camp_bulk_budget", 50.0)
        for _ in range(205):
            tracker.record_call(
                thread_id="camp_bulk_budget",
                agent="writer",
                cost_usd=0.001,
                model=DEFAULT_REASONING_MODEL,
                modality="text",
            )
        for _ in range(5):
            tracker.record_call(
                thread_id="camp_bulk_budget",
                agent="visual",
                cost_usd=0.025,
                model=DEFAULT_IMAGE_MODEL,
                modality="image",
            )
        for _ in range(5):
            tracker.record_call(
                thread_id="camp_bulk_budget",
                agent="visual",
                cost_usd=0.12,
                model=DEFAULT_VIDEO_MODEL,
                modality="video",
            )

        resp = client.get("/api/budget")
        assert resp.status_code == 200
        body = resp.json()
        # Recent call ledger is capped at 200 rows, while aggregates sum ALL 215 SQL rows!
        assert len(body["calls"]) == 200
        assert body["global_spend_usd"] == pytest.approx(0.93, abs=1e-6)
        assert body["by_modality"]["text"] == pytest.approx(0.205, abs=1e-6)
        assert body["by_modality"]["image"] == pytest.approx(0.125, abs=1e-6)
        assert body["by_modality"]["video"] == pytest.approx(0.60, abs=1e-6)
        assert body["by_model"][DEFAULT_REASONING_MODEL] == pytest.approx(0.205, abs=1e-6)
        assert body["by_model"][DEFAULT_IMAGE_MODEL] == pytest.approx(0.125, abs=1e-6)
        assert body["by_model"][DEFAULT_VIDEO_MODEL] == pytest.approx(0.60, abs=1e-6)


def test_get_health_returns_configured_settings_models(
    tmp_path: Any,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Verify GET /api/health reports configured Settings reasoning/image/video models."""
    from openxagent.settings import get_settings

    mgr = _make_manager(tmp_path)
    with TestClient(create_app(manager=mgr)) as client:
        # Custom OpenRouter model overrides
        monkeypatch.setenv("OPENXAGENT_LLM_PROVIDER", "openrouter")
        monkeypatch.setenv("OPENXAGENT_REASONING_MODEL", "anthropic/claude-opus-4.6")
        monkeypatch.setenv("OPENXAGENT_IMAGE_MODEL", "openai/gpt-image-1")
        monkeypatch.setenv("OPENXAGENT_VIDEO_MODEL", "google/veo-3.1-lite")
        get_settings.cache_clear()
        try:
            body = client.get("/api/health").json()
            assert body["default_provider"] == "openrouter"
            assert body["models"] == {
                "reasoning": "anthropic/claude-opus-4.6",
                "image": "openai/gpt-image-1",
                "video": "google/veo-3.1-lite",
            }

            # Direct Gemini provider resolves Gemini defaults when OpenRouter defaults are set
            monkeypatch.setenv("OPENXAGENT_LLM_PROVIDER", "gemini")
            monkeypatch.setenv("OPENXAGENT_REASONING_MODEL", DEFAULT_REASONING_MODEL)
            monkeypatch.setenv("OPENXAGENT_IMAGE_MODEL", DEFAULT_IMAGE_MODEL)
            monkeypatch.setenv("OPENXAGENT_VIDEO_MODEL", DEFAULT_VIDEO_MODEL)
            get_settings.cache_clear()
            gem_body = client.get("/api/health").json()
            assert gem_body["default_provider"] == "gemini"
            assert gem_body["models"]["reasoning"] == "gemini-4-neon"
            assert gem_body["models"]["image"] == "gemini-nano-banana-3"
            assert gem_body["models"]["video"] == "gemini-omni-1.2-flash"
        finally:
            get_settings.cache_clear()


def test_delete_campaign_cleans_up_orphaned_media_and_checkpoints(tmp_path: Any) -> None:
    """Verify DELETE /api/campaigns/{id} removes exclusive drafts/ media & checkpoint rows."""
    mgr = _make_manager(tmp_path)
    own_img = mgr.drafts_dir / "images" / "orphan_a.png"
    shared_img = mgr.drafts_dir / "images" / "shared_ab.png"
    own_vid = mgr.drafts_dir / "videos" / "orphan_a.mp4"
    own_img.write_bytes(b"\x89PNG\r\n\x1a\n" + b"\x01" * 16)
    shared_img.write_bytes(b"\x89PNG\r\n\x1a\n" + b"\x02" * 16)
    own_vid.write_bytes(b"\x00\x00\x00\x18ftypmp42" + b"\x00" * 32)

    # Populate real checkpoints.sqlite tables for both campaigns
    cp_db = tmp_path / "checkpoints.sqlite"
    with sqlite3.connect(cp_db) as conn:
        conn.execute("CREATE TABLE checkpoints (thread_id TEXT, checkpoint_id TEXT)")
        conn.execute("CREATE TABLE writes (thread_id TEXT, task_id TEXT)")
        conn.execute("INSERT INTO checkpoints VALUES (?, ?)", ("camp_del_a", "cp-a1"))
        conn.execute("INSERT INTO checkpoints VALUES (?, ?)", ("camp_del_b", "cp-b1"))
        conn.execute("INSERT INTO writes VALUES (?, ?)", ("camp_del_a", "w-a1"))
        conn.execute("INSERT INTO writes VALUES (?, ?)", ("camp_del_b", "w-b1"))
        conn.commit()

    with TestClient(create_app(manager=mgr)) as client:
        _seed_paused_campaign(mgr, thread_id="camp_del_a", status="awaiting_review", posts=["A"])
        _seed_paused_campaign(mgr, thread_id="camp_del_b", status="awaiting_review", posts=["B"])
        mgr._campaigns["camp_del_a"].media = [
            MediaAssetItem(
                asset_id="a-img",
                kind="image",
                url="/api/media/images/orphan_a.png",
                filename="orphan_a.png",
                mime_type="image/png",
                prompt="Orphan image",
                provider=f"openrouter/{DEFAULT_IMAGE_MODEL}",
            ),
            MediaAssetItem(
                asset_id="shared-img",
                kind="image",
                url="/api/media/images/shared_ab.png",
                filename="shared_ab.png",
                mime_type="image/png",
                prompt="Shared image",
                provider=f"openrouter/{DEFAULT_IMAGE_MODEL}",
            ),
            MediaAssetItem(
                asset_id="a-vid",
                kind="video",
                url="/api/media/videos/orphan_a.mp4",
                filename="orphan_a.mp4",
                mime_type="video/mp4",
                prompt="Orphan video",
                provider=f"openrouter/{DEFAULT_VIDEO_MODEL}",
            ),
        ]
        mgr._campaigns["camp_del_b"].media = [
            MediaAssetItem(
                asset_id="shared-img-b",
                kind="image",
                url="/api/media/images/shared_ab.png",
                filename="shared_ab.png",
                mime_type="image/png",
                prompt="Shared image",
                provider=f"openrouter/{DEFAULT_IMAGE_MODEL}",
            ),
        ]

        del_resp = client.delete("/api/campaigns/camp_del_a")
        assert del_resp.status_code == 200
        assert del_resp.json() == {"deleted": True, "thread_id": "camp_del_a"}

    assert not own_img.exists(), "Orphaned campaign image must be deleted"
    assert not own_vid.exists(), "Orphaned campaign video must be deleted"
    assert shared_img.exists(), "Media still referenced by another campaign must be preserved"

    with sqlite3.connect(cp_db) as conn:
        cp_rows = conn.execute("SELECT thread_id FROM checkpoints").fetchall()
        wr_rows = conn.execute("SELECT thread_id FROM writes").fetchall()
    assert cp_rows == [("camp_del_b",)]
    assert wr_rows == [("camp_del_b",)]


def test_web_error_paths_range_416_negative_cap_and_502_failures(tmp_path: Any) -> None:
    """Cover 416 Range Not Satisfiable, negative PATCH /budget/cap 422, & 502 media/publish."""

    async def failing_image_gen(
        _req: RegenerateMediaRequest,
        _tid: str,
        _ddir: Any,
    ) -> MediaAssetItem:
        msg = "Upstream Nano Banana 3 503"
        raise RuntimeError(msg)

    async def failing_publish(
        _campaign: CampaignDetail,
        _dry_run: bool,
        _idem_key: str,
    ) -> PublishReceiptItem:
        raise PublishExecutionError("X API returned 500", code="publish_failed")

    mgr = _make_manager(tmp_path)
    mgr._image_generator = failing_image_gen
    mgr._x_publish_fn = failing_publish

    vid_bytes = b"0123456789ABCDEF"
    (mgr.drafts_dir / "videos" / "err_clip.mp4").write_bytes(vid_bytes)

    with TestClient(create_app(manager=mgr)) as client:
        # 1. HTTP 416 Range Not Satisfiable (out-of-bounds + malformed)
        r_oob = client.get(
            "/api/media/videos/err_clip.mp4",
            headers={"Range": "bytes=999-1000"},
        )
        assert r_oob.status_code == 416
        assert r_oob.headers["content-range"] == f"bytes */{len(vid_bytes)}"

        r_bad = client.get(
            "/api/media/videos/err_clip.mp4",
            headers={"Range": "bytes=not-a-range"},
        )
        assert r_bad.status_code == 416

        # 2. Negative PATCH /api/budget/cap rejected with 422
        assert client.patch("/api/budget/cap", json={"global_cap_usd": -5.0}).status_code == 422

        # 3. 502 Bad Gateway on media generation failure and publish execution failure
        _seed_paused_campaign(
            mgr,
            thread_id="camp_err_502",
            status="approved",
            posts=["Valid tweet under 280 chars"],
            safety=SafetyDetail(passed=True, risk_score=0.02, recommended_action="approve"),
        )
        mgr._campaigns["camp_err_502"].human_approved = True

        r_media_502 = client.post(
            "/api/campaigns/camp_err_502/media/regenerate",
            json={"kind": "image", "prompt": "Hero card"},
        )
        assert r_media_502.status_code == 502
        assert "Upstream Nano Banana 3 503" in r_media_502.json()["detail"]

        r_pub_502 = client.post(
            "/api/campaigns/camp_err_502/publish",
            json={"dry_run": False},
        )
        assert r_pub_502.status_code == 502
        assert r_pub_502.json()["detail"]["code"] == "publish_failed"

        # 4. Resuming an already-running campaign returns 409 Conflict
        _seed_paused_campaign(
            mgr,
            thread_id="camp_running_409",
            status="running",
            posts=["In flight"],
        )
        r_conflict = client.post("/api/campaigns/camp_running_409/resume", json={})
        assert r_conflict.status_code == 409


@pytest.mark.asyncio
async def test_concurrent_resume_conflict_409_and_manager_cap_validation(tmp_path: Any) -> None:
    """Per-campaign lock enforces 409 on concurrent resume & manager rejects negative/NaN caps."""
    from openxagent.web.errors import CampaignConflictError, CampaignValidationError

    gate = asyncio.Event()

    def _slow_graph_factory(_tid: str, _cfg: CampaignConfig, _cp: Any) -> Any:
        async def slow_node(_s: _FakeGraphState) -> dict[str, Any]:
            await gate.wait()
            return {
                "current_draft": {
                    "draft_markdown": "Done",
                    "x_thread": {"thread_posts": ["Done"]},
                }
            }

        sg: Any = StateGraph(_FakeGraphState)
        sg.add_node("writer", slow_node)
        sg.set_entry_point("writer")
        sg.add_edge("writer", END)
        return sg.compile(checkpointer=MemorySaver())

    race_mgr = _make_manager(tmp_path / "race")
    race_mgr._graph_factory = _slow_graph_factory
    await race_mgr.startup()
    try:
        with pytest.raises(CampaignValidationError):
            await race_mgr.update_global_budget_cap(-1.0)
        with pytest.raises(CampaignValidationError):
            await race_mgr.update_global_budget_cap(float("nan"))

        _seed_paused_campaign(
            race_mgr,
            thread_id="camp_race",
            status="interrupted",
            posts=[],
        )
        res1, res2 = await asyncio.gather(
            race_mgr.resume_campaign("camp_race"),
            race_mgr.resume_campaign("camp_race"),
            return_exceptions=True,
        )
        successes = [r for r in (res1, res2) if isinstance(r, CampaignDetail)]
        conflicts = [r for r in (res1, res2) if isinstance(r, CampaignConflictError)]
        assert len(successes) == 1
        assert len(conflicts) == 1
    finally:
        gate.set()
        await race_mgr.shutdown()

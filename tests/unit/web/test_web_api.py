"""Comprehensive offline tests for the pred17ator FastAPI Web Backend & API.

Covers every REST endpoint, real LangGraph interrupt()/Command(resume=...) flow,
WebSocket live event streaming, inline tweet edits, AI polish, media regeneration,
HMAC deep-link verification, path-traversal guards + HTTP Range MP4 streaming,
X Dry-Run / Live publish gates, persistent SQLite restart recovery, budget cap
enforcement, and SPA fallback routing — all with $0.00 OpenRouter spend.
"""

from __future__ import annotations

import asyncio
import time
from typing import Any, TypedDict
from uuid import uuid4

from fastapi.testclient import TestClient
from langgraph.checkpoint.memory import MemorySaver
from langgraph.graph import END, StateGraph
from langgraph.types import interrupt
import pytest

from pred17ator.config.models import CostConfig
from pred17ator.models.errors import BudgetExceededError
from pred17ator.observability.cost import CostTracker
from pred17ator.tools.notifications import generate_hmac_token, verify_hmac_token
from pred17ator.web.app import create_app
from pred17ator.web.manager import CampaignManager, PublishExecutionError, _record_tracker_call
from pred17ator.web.schemas import (
    DEFAULT_IMAGE_MODEL,
    DEFAULT_REASONING_MODEL,
    DEFAULT_VIDEO_MODEL,
    CampaignConfig,
    MediaAssetItem,
    PublishReceiptItem,
    RegenerateMediaRequest,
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
        _record_tracker_call(
            cost_tracker,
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
            if not verify_hmac_token(ikey, hmac_token):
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
        _record_tracker_call(
            cost_tracker,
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
        _record_tracker_call(
            cost_tracker,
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
        _record_tracker_call(
            tracker,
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
        _record_tracker_call(
            tracker,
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
        _record_tracker_call(
            tracker,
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
        url = None if dry_run else f"https://x.com/pred17ator/status/{ext_id}"
        return PublishReceiptItem(
            platform="x",
            external_id=ext_id,
            url=url,
            status=status,
            dry_run=dry_run,
            idempotency_key=idempotency_key,
            tweet_urls=[url] if url else [],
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
        env_status_fn=lambda: (True, not x_live_creds_missing),
    )


# ---------------------------------------------------------------------------
# 1. Health & SPA Static Routing
# ---------------------------------------------------------------------------


def test_health_and_spa_routing(tmp_path: Any) -> None:
    """Verify /api/health payload, SPA fallback to index.html, and 404 on unknown /api."""
    static_dir = tmp_path / "static"
    (static_dir / "assets").mkdir(parents=True)
    (static_dir / "index.html").write_text("<html><body>pred17ator SPA</body></html>")
    (static_dir / "assets" / "studio.js").write_text("console.log('ok');")

    app = create_app(manager=_make_manager(tmp_path), static_dir=static_dir)
    with TestClient(app) as client:
        health = client.get("/api/health")
        assert health.status_code == 200
        body = health.json()
        assert body["status"] == "ok"
        assert body["python"].startswith("3.14")
        assert body["models"] == {
            "reasoning": "google/gemini-4-neon",
            "image": "google/gemini-nano-banana-3",
            "video": "google/veo-3.1-lite",
        }
        assert body["openrouter_configured"] is True
        assert body["x_configured"] is True

        # SPA root and deep client route serve index.html
        root_resp = client.get("/")
        assert root_resp.status_code == 200
        assert "pred17ator SPA" in root_resp.text

        deep_resp = client.get("/campaigns/camp_abc123")
        assert deep_resp.status_code == 200
        assert "pred17ator SPA" in deep_resp.text

        # Static asset serves directly
        js_resp = client.get("/assets/studio.js")
        assert js_resp.status_code == 200
        assert "console.log('ok');" in js_resp.text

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
    """Verify GET /approve and /reject enforce HMAC signatures & idempotency keys."""
    app = create_app(manager=_make_manager(tmp_path))
    with TestClient(app) as client:
        # Campaign 1: test tamper rejection + valid approve
        c1 = client.post(
            "/api/campaigns",
            json={"demand": "HMAC approve test", "pause_for_topic": False},
        ).json()["thread_id"]
        d1 = _wait_for_status(client, c1, {"awaiting_review"})
        ikey1 = d1["interrupt"]["idempotency_key"]

        # Tampered token -> 403
        bad = client.get(f"/api/campaigns/{c1}/approve", params={"key": ikey1, "token": "forged"})
        assert bad.status_code == 403

        # Wrong key signed with valid HMAC -> 403 (key mismatch)
        wrong_key = "other:human:0"
        wrong_tok = generate_hmac_token(wrong_key)
        mismatch = client.get(
            f"/api/campaigns/{c1}/approve",
            params={"key": wrong_key, "token": wrong_tok},
        )
        assert mismatch.status_code == 403

        # Valid key + valid HMAC -> 200 approved
        valid_tok = generate_hmac_token(ikey1)
        ok = client.get(f"/api/campaigns/{c1}/approve", params={"key": ikey1, "token": valid_tok})
        assert ok.status_code == 200
        assert ok.json()["decision"] == "approve"
        assert ok.json()["status"] == "approved"
        assert client.get(f"/api/campaigns/{c1}").json()["human_approved"] is True

        # Campaign 2: valid HMAC reject
        c2 = client.post(
            "/api/campaigns",
            json={"demand": "HMAC reject test", "pause_for_topic": False},
        ).json()["thread_id"]
        d2 = _wait_for_status(client, c2, {"awaiting_review"})
        ikey2 = d2["interrupt"]["idempotency_key"]
        tok2 = generate_hmac_token(ikey2)

        rej = client.get(f"/api/campaigns/{c2}/reject", params={"key": ikey2, "token": tok2})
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

        # Save a >280 char tweet inline (allowed during editing)
        too_long = "x" * 281
        patch = client.patch(f"/api/campaigns/{tid}/thread", json={"posts": [too_long]})
        assert patch.status_code == 200
        pub_long = client.post(f"/api/campaigns/{tid}/publish", json={"dry_run": True})
        assert pub_long.status_code == 422
        assert "280" in pub_long.json()["detail"]

        # Trim back under 280 -> dry_run succeeds, live fails cleanly with credentials_missing
        client.patch(f"/api/campaigns/{tid}/thread", json={"posts": ["Short valid X post!"]})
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
            _record_tracker_call(
                mgr.cost_tracker,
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
            assert first["type"] == "state_update"
            seen_types.append(first["type"])

            # If already reached awaiting_topic before WS attached, trigger select-topic
            if first.get("data", {}).get("status") != "awaiting_topic":
                for _ in range(20):
                    evt = ws.receive_json()
                    seen_types.append(evt["type"])
                    if evt["type"] == "interrupt":
                        break
            assert "state_update" in seen_types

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
        "PRED17_X_API_KEY",
        "PRED17_X_API_SECRET",
        "PRED17_X_ACCESS_TOKEN",
        "PRED17_X_ACCESS_TOKEN_SECRET",
        "PRED17_X_BEARER_TOKEN",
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

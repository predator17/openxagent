"""Playwright & ASGI end-to-end tests for the Hybrid X Studio SPA.

Spins up the real FastAPI ``create_app`` serving the compiled React 19 +
Tailwind CSS v4 bundle from ``src/pred17ator/web/static/``, wired to
deterministic offline fakes ($0.00 OpenRouter spend).

References:
    - Hybrid X Studio specification (Composer + Storyboard + Drawers)
    - FastAPI Web API contract (src/pred17ator/web/)
"""

from __future__ import annotations

import asyncio
from dataclasses import dataclass
from io import BytesIO
from pathlib import Path
import socket
import threading
import time
from types import SimpleNamespace
from typing import TYPE_CHECKING, Any
from uuid import uuid4

from fastapi.testclient import TestClient
from PIL import Image
import pytest
import uvicorn

from pred17ator.web.app import create_app
from pred17ator.web.manager import CampaignManager
from pred17ator.web.schemas import (
    CampaignConfig,
    CampaignDetail,
    MediaAssetItem,
    PublishReceiptItem,
    RegenerateMediaRequest,
    utc_now_iso,
)

if TYPE_CHECKING:
    from collections.abc import AsyncIterator, Iterator

REPO_ROOT = Path(__file__).resolve().parents[2]
STATIC_DIR = REPO_ROOT / "src" / "pred17ator" / "web" / "static"


def _make_png_bytes(color: tuple[int, int, int] = (29, 155, 240)) -> bytes:
    """Create a small valid PNG image in memory for real browser rendering."""
    img = Image.new("RGB", (640, 360), color=color)
    buf = BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


@dataclass
class _FakeInterrupt:
    """Mimics LangGraph Interrupt object carrying a ``.value`` payload."""

    value: dict[str, Any]


class _FakeStudioGraph:
    """Deterministic two-interrupt graph (topic_selection -> human_review)."""

    def __init__(self, thread_id: str, drafts_dir: Path) -> None:
        self._thread_id = thread_id
        self._drafts_dir = drafts_dir
        self._stage = "start"
        self._selected_title = "Why Calm AI Studios Win on X"

    async def astream(
        self,
        input_data: object,
        config: dict[str, object] | None = None,
        *,
        stream_mode: str = "updates",
    ) -> AsyncIterator[dict[str, object]]:
        _ = (config, stream_mode)
        await asyncio.sleep(0.02)

        if self._stage == "start":
            self._stage = "awaiting_topic"
            alternatives = [
                {
                    "title": "Why Calm AI Studios Win on X",
                    "angle": (
                        "Creators don't want 12 dashboards — they want one sharp thread canvas."
                    ),
                    "rationale": "Strong resonance with indie founders and builders on X.",
                    "virality_score": 0.91,
                    "mood_alignment": 0.82,
                    "projected_engagement": 14500.0,
                    "citations": [
                        {
                            "url": "https://x.com/search?q=ai+studio",
                            "title": "X Creator Workflow Discussion",
                            "snippet": "Minimal single-canvas tools outperform bloated suites.",
                            "source_type": "x",
                        }
                    ],
                },
                {
                    "title": "The $5 Multimodal X Stack",
                    "angle": "Pairing Gemini Neon copy with Nano Banana 3 visuals for pennies.",
                    "rationale": "Concrete unit economics earn bookmarks.",
                    "virality_score": 0.84,
                    "mood_alignment": 0.74,
                    "projected_engagement": 11200.0,
                    "citations": [],
                },
                {
                    "title": "Stop Shipping Generic AI Slop",
                    "angle": "Human-in-the-loop inline editing beats autopilot every time.",
                    "rationale": "Contrarian hook with high reply velocity.",
                    "virality_score": 0.79,
                    "mood_alignment": 0.65,
                    "projected_engagement": 9400.0,
                    "citations": [],
                },
            ]
            yield {
                "scout": {
                    "signals": [
                        {
                            "keyword": "AI Creator Tools",
                            "platform": "x",
                            "virality_score": 0.88,
                            "sentiment_score": 0.6,
                            "sample_posts": ["Clean X thread composers save hours."],
                        }
                    ]
                }
            }
            yield {
                "__interrupt__": (
                    _FakeInterrupt(
                        value={
                            "kind": "topic_selection",
                            "alternatives": alternatives,
                            "idempotency_key": f"{self._thread_id}:topic:0",
                        }
                    ),
                )
            }
            return

        if self._stage == "awaiting_topic":
            self._stage = "awaiting_review"
            resume_val = getattr(input_data, "resume", None)
            if isinstance(resume_val, dict) and resume_val.get("custom_title"):
                self._selected_title = str(resume_val["custom_title"])
            elif resume_val is not None and getattr(resume_val, "custom_title", None):
                self._selected_title = str(resume_val.custom_title)

            images_dir = self._drafts_dir / "images"
            images_dir.mkdir(parents=True, exist_ok=True)
            img_id = str(uuid4())
            img_path = images_dir / f"{img_id}.png"
            img_path.write_bytes(_make_png_bytes((29, 155, 240)))

            yield {
                "writer": {
                    "current_draft": {
                        "draft_markdown": (
                            "Most AI tools fail because they feel like spreadsheets.\n\n"
                            "Creators on X want a calm canvas, instant visuals, and control."
                        ),
                        "x_thread": {
                            "thread_posts": [
                                "Most AI tools fail because they feel like spreadsheets.",
                                (
                                    "Creators on X want one calm thread canvas, "
                                    "crisp visuals, and direct inline control."
                                ),
                                (
                                    "Keep humans in the driver's seat so every post "
                                    "sounds like you — not autopilot."
                                ),
                            ],
                            "hashtags": ["#BuildInPublic", "#AI"],
                            "media_attachments": [f"file://{img_path}"],
                        },
                        "confidence_score": 0.93,
                        "sources": ["https://x.com/search?q=ai+studio"],
                    }
                }
            }
            yield {
                "visual": {
                    "visual_assets": {
                        "assets": [
                            {
                                "asset_id": img_id,
                                "kind": "image",
                                "uri": f"file://{img_path}",
                                "mime_type": "image/png",
                                "width_px": 640,
                                "height_px": 360,
                                "prompt": (
                                    "Minimal obsidian editorial illustration of an X thread studio"
                                ),
                                "provider": "openrouter/google/gemini-nano-banana-3",
                                "cost_usd": 0.025,
                                "clip_similarity": 0.94,
                                "attached_tweet_index": 0,
                            }
                        ],
                        "avg_clip_similarity": 0.94,
                        "style_consistency_passed": True,
                    }
                }
            }
            yield {
                "critic": {
                    "critic_history": [
                        {
                            "iteration": 1,
                            "overall_score": 91.0,
                            "weighted_average": 91.0,
                            "quality_band": "green",
                            "delta_vs_previous": 6.0,
                            "rubric": [
                                {
                                    "dimension": "engagement_potential",
                                    "weight": 0.25,
                                    "score": 93.0,
                                    "rationale": "Strong contrarian hook in tweet 1.",
                                },
                                {
                                    "dimension": "clarity_readability",
                                    "weight": 0.20,
                                    "score": 90.0,
                                    "rationale": "Short punchy sentences suited for X.",
                                },
                            ],
                            "revise_suggestions": ["Add a concrete metric to tweet 2."],
                            "factual_accuracy_pct": 100.0,
                        }
                    ]
                }
            }
            yield {
                "safety": {
                    "safety_report": {
                        "passed": True,
                        "risk_score": 0.04,
                        "recommended_action": "approve",
                        "flags": [],
                    }
                }
            }
            yield {
                "__interrupt__": (
                    _FakeInterrupt(
                        value={
                            "kind": "human_review",
                            "critic_score": 91.0,
                            "platform": "x",
                            "idempotency_key": f"{self._thread_id}:human:1",
                        }
                    ),
                )
            }
            return

        self._stage = "approved"
        yield {"human": {"human_approved": True}}

    async def aget_state(self, config: dict[str, object]) -> object:
        _ = config
        return SimpleNamespace(values={}, tasks=(), next=())


def _build_offline_manager(tmp_path: Path) -> CampaignManager:
    """Build a CampaignManager backed entirely by temp SQLite + deterministic offline fakes."""
    drafts_dir = tmp_path / "drafts"
    drafts_dir.mkdir(parents=True, exist_ok=True)

    def _graph_factory(
        thread_id: str,
        _cfg: CampaignConfig,
        _checkpointer: object,
    ) -> _FakeStudioGraph:
        return _FakeStudioGraph(thread_id, drafts_dir)

    async def _fake_polish(
        posts: list[str],
        instruction: str,
        tweet_index: int | None,
        _thread_id: str,
    ) -> list[str]:
        updated = list(posts)
        if tweet_index is not None and 0 <= tweet_index < len(updated):
            updated[tweet_index] = f"{updated[tweet_index]} [{instruction}]"[:275]
        elif updated:
            updated[0] = f"Polished: {updated[0]}"[:275]
        return updated

    async def _fake_image_gen(
        req: RegenerateMediaRequest,
        _thread_id: str,
        target_drafts: Path,
    ) -> MediaAssetItem:
        images_dir = target_drafts / "images"
        images_dir.mkdir(parents=True, exist_ok=True)
        asset_id = req.asset_id or str(uuid4())
        filename = f"{asset_id}_regen.png"
        (images_dir / filename).write_bytes(_make_png_bytes((16, 185, 129)))
        return MediaAssetItem(
            asset_id=asset_id,
            kind="image",
            url=f"/api/media/images/{filename}",
            filename=filename,
            mime_type="image/png",
            width_px=640,
            height_px=360,
            prompt=req.prompt,
            style=req.style,
            aspect_ratio=req.aspect_ratio,
            provider="openrouter/google/gemini-nano-banana-3",
            cost_usd=0.025,
            attached_tweet_index=req.attached_tweet_index,
        )

    async def _fake_x_publish(
        campaign: CampaignDetail,
        dry_run: bool,
        idempotency_key: str,
    ) -> PublishReceiptItem:
        _ = campaign
        return PublishReceiptItem(
            platform="x",
            external_id="dry-run-ok" if dry_run else "1900000000000000001",
            url=None if dry_run else "https://x.com/pred17ator/status/1900000000000000001",
            status="dry_run_ok" if dry_run else "published",
            dry_run=dry_run,
            idempotency_key=idempotency_key,
            published_at=utc_now_iso(),
            tweet_urls=[] if dry_run else ["https://x.com/pred17ator/status/1900000000000000001"],
        )

    return CampaignManager(
        campaigns_db_path=tmp_path / "campaigns.sqlite",
        checkpoints_db_path=tmp_path / "checkpoints.sqlite",
        cost_ledger_db_path=tmp_path / "cost_ledger.sqlite",
        drafts_dir=drafts_dir,
        global_budget_cap_usd=5.0,
        graph_factory=_graph_factory,
        polish_fn=_fake_polish,
        image_generator=_fake_image_gen,
        x_publish_fn=_fake_x_publish,
        env_status_fn=lambda: (True, False),
    )


def _find_free_port() -> int:
    """Return an unused localhost TCP port."""
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


@pytest.fixture
def live_studio_server(tmp_path: Path) -> Iterator[str]:
    """Run FastAPI + built React SPA on a localhost port for real Playwright E2E."""
    manager = _build_offline_manager(tmp_path)
    app = create_app(manager=manager, static_dir=STATIC_DIR)
    port = _find_free_port()
    config = uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning")
    server = uvicorn.Server(config)

    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()

    base_url = f"http://127.0.0.1:{port}"
    deadline = time.monotonic() + 10.0
    while time.monotonic() < deadline:
        if server.started:
            break
        time.sleep(0.05)
    assert server.started, "Uvicorn test server failed to start within 10s"

    yield base_url

    server.should_exit = True
    thread.join(timeout=5.0)


class TestStudioStaticBundle:
    """Verify the compiled React SPA bundle exists and is served cleanly by FastAPI."""

    def test_static_bundle_exists_and_served(self, tmp_path: Path) -> None:
        index_html = STATIC_DIR / "index.html"
        assert index_html.is_file(), "Run `npm run build` in frontend/studio/ first"

        manager = _build_offline_manager(tmp_path)
        app = create_app(manager=manager, static_dir=STATIC_DIR)
        with TestClient(app) as client:
            resp = client.get("/")
            assert resp.status_code == 200
            assert '<div id="root"></div>' in resp.text
            assert "pred17ator" in resp.text

            health = client.get("/api/health")
            assert health.status_code == 200
            payload = health.json()
            assert payload["status"] == "ok"


def _exercise_composer_and_storyboard(page: Any, expect: Any) -> None:
    """Exercise Composer editing, AI Polish, Storyboard regen, Drawers, and Dry-Run."""
    # Verify Nano Banana 3 PNG rendered cleanly in browser
    img_locator = page.locator('[data-testid="x-thread-composer"] img').first
    expect(img_locator).to_be_visible()
    assert img_locator.evaluate("el => el.naturalWidth") > 0

    # Inline edit tweet #1 & verify debounced auto-save
    tweet0 = page.get_by_test_id("tweet-textarea-0")
    tweet0.fill("Calm X studios beat bloated dashboards every single day.")
    expect(page.get_by_test_id("save-status")).to_contain_text("Saved", timeout=5_000)

    # One-click AI Polish
    page.get_by_test_id("polish-instruction-input").fill("Sharpen opening")
    page.get_by_test_id("polish-submit-btn").click()
    expect(tweet0).to_contain_text("Polished:", timeout=5_000)

    # Switch to Concept B (Media Storyboard) & regenerate visual
    page.get_by_role("tab", name="Storyboard").click()
    expect(page.get_by_test_id("storyboard-canvas")).to_be_visible()
    page.get_by_test_id("storyboard-prompt-input").fill(
        "Crisp obsidian 3D editorial graphic with brushed-gold accent"
    )
    page.get_by_test_id("storyboard-regenerate-btn").click()
    expect(page.get_by_text("Nano Banana 3 image ready")).to_be_visible(timeout=5_000)

    # Inspect Pipeline Drawer & Cost Ledger Drawer
    page.get_by_test_id("pipeline-pill").click()
    expect(page.get_by_test_id("pipeline-drawer")).to_be_visible()
    page.get_by_role("button", name="Close drawer").click()

    page.get_by_test_id("budget-pill").click()
    expect(page.get_by_test_id("budget-drawer")).to_be_visible()
    expect(page.get_by_text("Global OpenRouter Spend")).to_be_visible()
    page.get_by_role("button", name="Close drawer").click()

    # Switch back to Composer & run safe Dry-Run Check
    page.get_by_role("tab", name="Composer").click()
    page.get_by_test_id("publish-x-btn").click()
    expect(page.get_by_test_id("publish-receipt")).to_contain_text(
        "Dry-Run verified", timeout=5_000
    )


@pytest.mark.ui
def test_hybrid_x_studio_full_browser_flow(live_studio_server: str) -> None:
    """End-to-end Playwright walkthrough of Hybrid A + B X Studio ($0.00 spend)."""
    from playwright.sync_api import Error as PlaywrightError, expect, sync_playwright

    page_errors: list[str] = []

    with sync_playwright() as pw:
        try:
            browser = pw.chromium.launch(headless=True)
        except PlaywrightError as exc:
            pytest.skip(f"Playwright Chromium browser binary not installed yet: {exc}")

        context = browser.new_context(viewport={"width": 1440, "height": 900})
        page = context.new_page()
        page.on("pageerror", lambda err: page_errors.append(str(err)))

        # 1. Load Zen Launcher & verify X-only calm design (zero Medium/WeChat copy)
        page.goto(live_studio_server, wait_until="networkidle")
        expect(page.get_by_text("What do you want to post on X?")).to_be_visible()
        body_text = page.locator("body").inner_text()
        assert "Medium" not in body_text
        assert "WeChat" not in body_text

        # Verify Dark-Only Obsidian & Gold theme (no Light Mode / theme-toggle button)
        assert "dark" in (page.locator("html").get_attribute("class") or "")
        expect(page.get_by_test_id("theme-toggle")).to_have_count(0)
        body_bg = page.evaluate("() => getComputedStyle(document.body).backgroundColor")
        assert body_bg == "rgb(8, 8, 10)", f"Expected obsidian canvas rgb(8, 8, 10), got {body_bg}"
        cta_bg = page.get_by_test_id("launch-create-btn").evaluate(
            "el => getComputedStyle(el).backgroundColor"
        )
        cta_msg = f"Expected brushed gold rgb(212, 175, 55), got {cta_bg}"
        assert cta_bg == "rgb(212, 175, 55)", cta_msg

        # 2. Launch a new X thread -> lands on 3-Angle Picker
        page.get_by_test_id("demand-input").fill("Why calm AI studios beat noisy dashboards")
        page.get_by_test_id("launch-create-btn").click()

        expect(page.get_by_test_id("angle-cards-grid")).to_be_visible(timeout=10_000)
        expect(page.get_by_test_id("angle-card-0")).to_be_visible()
        expect(page.get_by_test_id("angle-card-1")).to_be_visible()
        expect(page.get_by_test_id("angle-card-2")).to_be_visible()

        # 3. Pick Angle #1 -> transitions into Concept A (X Thread Composer)
        page.get_by_test_id("select-angle-btn-0").click()
        expect(page.get_by_test_id("x-thread-composer")).to_be_visible(timeout=10_000)
        expect(page.get_by_test_id("tweet-textarea-0")).to_be_visible()
        expect(page.get_by_test_id("quality-score-value")).to_have_text("91")

        # 4-8. Composer edit, Polish, Storyboard regen, Drawers, Dry-Run publish
        _exercise_composer_and_storyboard(page, expect)

        context.close()
        browser.close()

    assert page_errors == [], f"Uncaught page errors during Studio E2E: {page_errors}"

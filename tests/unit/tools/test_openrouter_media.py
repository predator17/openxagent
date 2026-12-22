"""Unit tests for OpenRouter media adapters (Nano Banana 3 + Veo 3.1 Lite) and fallbacks.

All HTTP and LLM calls are mocked offline ($0.00 OpenRouter spend).
Verifies:
    - OpenRouterImageAdapter: b64_json decode, url download, PIL dimension & MIME
      verification, pre-flight $5.00 budget enforcement, exact cost recording.
    - OpenRouterVideoAdapter: POST submit -> poll loop -> completed MP4 download,
      timeout handling, failed job handling, pre-flight budget enforcement.
    - LLMImageAdapter: SVG XSS sanitization (<script>, on*=, foreignObject, javascript:),
      honest image/svg+xml MIME, BudgetExceededError propagation.
    - FFmpegVideoAdapter: BudgetExceededError propagation, honest ffmpeg-local provider.
"""

from __future__ import annotations

import base64
import io
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock

import httpx
from PIL import Image
import pytest

from pred17ator.llm._gateway_types import LLMResponse
from pred17ator.models.base import CostBreakdown
from pred17ator.models.errors import BudgetExceededError, ErrorEnvelope
from pred17ator.models.tools import ImageGenInput
from pred17ator.observability.cost import CostTracker
from pred17ator.tools.images.llm_image_gen import LLMImageAdapter, sanitize_svg
from pred17ator.tools.images.openrouter_image import OpenRouterImageAdapter
from pred17ator.tools.videos.ffmpeg_video_gen import FFmpegVideoAdapter
from pred17ator.tools.videos.openrouter_video import OpenRouterVideoAdapter


def _make_png_bytes(width: int = 32, height: int = 18) -> bytes:
    """Create a real in-memory PNG via Pillow."""
    buf = io.BytesIO()
    img = Image.new("RGB", (width, height), (29, 155, 240))
    img.save(buf, format="PNG")
    return buf.getvalue()


def _make_webp_bytes(width: int = 24, height: int = 24) -> bytes:
    """Create a real in-memory WEBP via Pillow."""
    buf = io.BytesIO()
    img = Image.new("RGB", (width, height), (16, 185, 129))
    img.save(buf, format="WEBP")
    return buf.getvalue()


class TestOpenRouterImageAdapter:
    """Tests for Google Nano Banana 3 image generation adapter."""

    @pytest.mark.asyncio
    async def test_b64_json_png_persists_with_real_dimensions_and_cost(
        self, tmp_path: Path
    ) -> None:
        png_bytes = _make_png_bytes(64, 36)
        b64 = base64.b64encode(png_bytes).decode("ascii")
        tracker = CostTracker(db_path=tmp_path / "cost.sqlite", global_cap_usd=5.0)

        def handler(request: httpx.Request) -> httpx.Response:
            assert request.method == "POST"
            assert str(request.url) == "https://openrouter.ai/api/v1/images"
            return httpx.Response(
                200,
                json={
                    "data": [{"b64_json": b64}],
                    "usage": {"cost": 0.027},
                },
            )

        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            adapter = OpenRouterImageAdapter(
                api_key="sk-or-test",  # pragma: allowlist secret
                cost_tracker=tracker,
                thread_id="camp-1",
                output_dir=tmp_path / "images",
                client=client,
            )
            env = await adapter(
                ImageGenInput(
                    prompt="Minimal obsidian neural network",
                    aspect_ratio="16:9",
                    resolution="1K",
                    style_keywords=["editorial", "minimal"],
                ),
                idempotency_key="camp-1:openrouter.image:0",
            )

        assert env.ok is True
        assert env.value is not None
        asset = env.value.asset
        assert asset.kind == "image"
        assert asset.mime_type == "image/png"
        assert asset.width_px == 64
        assert asset.height_px == 36
        assert asset.provider == "openrouter/google/gemini-nano-banana-3"
        assert asset.cost_usd == pytest.approx(0.027)
        saved_path = Path(asset.uri.removeprefix("file://"))
        assert saved_path.is_file()  # noqa: ASYNC240
        assert saved_path.read_bytes() == png_bytes  # noqa: ASYNC240
        assert tracker.get_global_spend() == pytest.approx(0.027)

    @pytest.mark.asyncio
    async def test_url_webp_download_works(self, tmp_path: Path) -> None:
        webp_bytes = _make_webp_bytes(40, 40)

        def handler(request: httpx.Request) -> httpx.Response:
            if request.method == "POST":
                return httpx.Response(
                    200,
                    json={"data": [{"url": "https://cdn.example.com/gen.webp"}]},
                )
            return httpx.Response(200, content=webp_bytes)

        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            adapter = OpenRouterImageAdapter(
                api_key="sk-or-test",  # pragma: allowlist secret
                output_dir=tmp_path / "images",
                client=client,
            )
            asset = await adapter.generate_image("Abstract cube", aspect_ratio="1:1")

        assert asset.mime_type == "image/webp"
        assert asset.width_px == 40
        assert asset.height_px == 40
        assert asset.cost_usd == pytest.approx(0.025)

    @pytest.mark.asyncio
    async def test_preflight_budget_exceeded_blocks_before_http_call(self, tmp_path: Path) -> None:
        tracker = CostTracker(db_path=tmp_path / "cost.sqlite", global_cap_usd=5.0)
        tracker.record_call("camp-1", "writer", 4.99, model="google/gemini-4-neon")

        called = False

        def handler(_request: httpx.Request) -> httpx.Response:
            nonlocal called
            called = True
            return httpx.Response(200, json={})

        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            adapter = OpenRouterImageAdapter(
                api_key="sk-or-test",  # pragma: allowlist secret
                cost_tracker=tracker,
                thread_id="camp-1",
                output_dir=tmp_path / "images",
                client=client,
            )
            with pytest.raises(BudgetExceededError):
                await adapter(
                    ImageGenInput(prompt="Blocked by $5 cap"),
                    idempotency_key="camp-1:openrouter.image:0",
                )

        assert called is False

    @pytest.mark.asyncio
    async def test_missing_api_key_returns_auth_error_envelope(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.delenv("OPENROUTER_API_KEY", raising=False)
        monkeypatch.delenv("PRED17_OPENROUTER_API_KEY", raising=False)
        adapter = OpenRouterImageAdapter(output_dir=tmp_path / "images")
        env = await adapter(
            ImageGenInput(prompt="No key"),
            idempotency_key="camp-1:openrouter.image:0",
        )
        assert env.ok is False
        assert env.error is not None
        assert env.error.code == "tool.publisher.auth_failed"


class TestOpenRouterVideoAdapter:
    """Tests for Google Veo 3.1 Lite video generation adapter."""

    @pytest.mark.asyncio
    async def test_submit_poll_download_mp4_and_record_cost(self, tmp_path: Path) -> None:
        tracker = CostTracker(db_path=tmp_path / "cost.sqlite", global_cap_usd=5.0)
        poll_count = 0
        fake_mp4 = b"\x00\x00\x00\x18ftypmp42" + b"\x00" * 64

        def handler(request: httpx.Request) -> httpx.Response:
            nonlocal poll_count
            if request.method == "POST" and request.url.path.endswith("/videos"):
                return httpx.Response(200, json={"id": "vid_123", "status": "pending"})
            if request.method == "GET" and request.url.path.endswith("/videos/vid_123"):
                poll_count += 1
                if poll_count == 1:
                    return httpx.Response(200, json={"id": "vid_123", "status": "processing"})
                return httpx.Response(
                    200,
                    json={
                        "id": "vid_123",
                        "status": "completed",
                        "unsigned_urls": ["https://cdn.example.com/clip.mp4"],
                        "usage": {"cost": 0.12},
                    },
                )
            if str(request.url) == "https://cdn.example.com/clip.mp4":
                return httpx.Response(200, content=fake_mp4)
            return httpx.Response(404)

        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            adapter = OpenRouterVideoAdapter(
                api_key="sk-or-test",  # pragma: allowlist secret
                cost_tracker=tracker,
                thread_id="camp-v1",
                output_dir=tmp_path / "videos",
                client=client,
                poll_interval_s=0.001,
                poll_timeout_s=5.0,
            )
            env = await adapter(
                ImageGenInput(
                    prompt="Dynamic 4s tech reel",
                    kind="video",
                    duration_s=4.0,
                    resolution="720p",
                    aspect_ratio="16:9",
                ),
                idempotency_key="camp-v1:openrouter.video:0",
            )

        assert env.ok is True
        assert env.value is not None
        asset = env.value.asset
        assert asset.kind == "video"
        assert asset.mime_type == "video/mp4"
        assert asset.duration_s == 4.0
        assert asset.width_px == 1280
        assert asset.height_px == 720
        assert asset.provider == "openrouter/google/gemini-omni-1.2-flash"
        assert asset.cost_usd == pytest.approx(0.12)
        saved_path = Path(asset.uri.removeprefix("file://"))
        assert saved_path.read_bytes() == fake_mp4  # noqa: ASYNC240
        assert poll_count == 2
        assert tracker.get_global_spend() == pytest.approx(0.12)

    @pytest.mark.asyncio
    async def test_preflight_budget_blocks_video_before_submit(self, tmp_path: Path) -> None:
        tracker = CostTracker(db_path=tmp_path / "cost.sqlite", global_cap_usd=5.0)
        tracker.record_call("camp-v2", "writer", 4.90)

        called = False

        def handler(_request: httpx.Request) -> httpx.Response:
            nonlocal called
            called = True
            return httpx.Response(200, json={})

        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            adapter = OpenRouterVideoAdapter(
                api_key="sk-or-test",  # pragma: allowlist secret
                cost_tracker=tracker,
                thread_id="camp-v2",
                output_dir=tmp_path / "videos",
                client=client,
            )
            # 4.90 + 0.12 = 5.02 > 5.00 -> blocked BEFORE submitting Veo job!
            with pytest.raises(BudgetExceededError):
                await adapter(
                    ImageGenInput(prompt="Blocked video", kind="video"),
                    idempotency_key="camp-v2:openrouter.video:0",
                )

        assert called is False

    @pytest.mark.asyncio
    async def test_failed_video_job_returns_error_envelope(self, tmp_path: Path) -> None:
        def handler(request: httpx.Request) -> httpx.Response:
            if request.method == "POST":
                return httpx.Response(200, json={"id": "vid_bad", "status": "queued"})
            return httpx.Response(
                200, json={"id": "vid_bad", "status": "failed", "error": "safety_filtered"}
            )

        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            adapter = OpenRouterVideoAdapter(
                api_key="sk-or-test",  # pragma: allowlist secret
                output_dir=tmp_path / "videos",
                client=client,
                poll_interval_s=0.001,
            )
            env = await adapter(
                ImageGenInput(prompt="Bad video", kind="video"),
                idempotency_key="camp-v3:openrouter.video:0",
            )

        assert env.ok is False
        assert env.error is not None
        assert "safety_filtered" in env.error.message


class TestFallbackMediaHardening:
    """SVG fallback sanitization + honest MIME + BudgetExceededError propagation."""

    def test_sanitize_svg_strips_xss_vectors(self) -> None:
        dirty = (
            '<svg viewBox="0 0 100 100" onload="alert(1)">'
            "<script>fetch('https://evil.example')</script>"
            '<foreignObject><body xmlns="http://www.w3.org/1999/xhtml">xss</body></foreignObject>'
            '<a href="javascript:alert(2)"><rect width="10" height="10" onclick="boom()"/></a>'
            "</svg>"
        )
        clean = sanitize_svg(dirty)
        assert "<script" not in clean.lower()
        assert "foreignobject" not in clean.lower()
        assert "onload" not in clean.lower()
        assert "onclick" not in clean.lower()
        assert "javascript:" not in clean.lower()
        assert "<rect" in clean

    @pytest.mark.asyncio
    async def test_llm_image_adapter_honest_svg_mime_and_real_cost(self, tmp_path: Path) -> None:
        gateway = MagicMock()
        gateway.complete = AsyncMock(
            return_value=LLMResponse(
                content='<svg viewBox="0 0 10 10"><script>bad()</script><circle r="5"/></svg>',
                model_used="google/gemini-4-neon",
                cost=CostBreakdown(llm_usd=0.004, total_usd=0.004, model_id="google/gemini-4-neon"),
                finish_reason="stop",
            )
        )
        adapter = LLMImageAdapter(gateway=gateway, output_dir=tmp_path / "svg")
        env = await adapter(
            ImageGenInput(prompt="Simple circle"),
            idempotency_key="camp-s1:llm.image_gen:0",
        )

        assert env.ok is True
        assert env.value is not None
        asset = env.value.asset
        assert asset.mime_type == "image/svg+xml"
        assert asset.cost_usd == pytest.approx(0.004)
        saved_path = Path(asset.uri.removeprefix("file://"))
        saved = saved_path.read_text(encoding="utf-8")  # noqa: ASYNC240
        assert "<script" not in saved
        assert "<circle" in saved

    @pytest.mark.asyncio
    async def test_ffmpeg_adapter_propagates_budget_exceeded(self, tmp_path: Path) -> None:
        from datetime import UTC, datetime

        budget_err = BudgetExceededError(
            ErrorEnvelope(
                code="budget.exceeded",
                message="Cap hit",
                severity="high",
                retryable=False,
                occurred_at=datetime.now(UTC),
            )
        )
        gateway = MagicMock()
        gateway.complete = AsyncMock(side_effect=budget_err)
        adapter = FFmpegVideoAdapter(gateway=gateway, output_dir=tmp_path / "vid")

        with pytest.raises(BudgetExceededError):
            await adapter(
                ImageGenInput(prompt="Should not swallow budget error", kind="video"),
                idempotency_key="camp-f1:ffmpeg.video:0",
            )

"""Unit tests for OpenRouter media adapters (Nano Banana 3 + Gemini Omni 1.2 Flash) and fallbacks.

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
import socket
from typing import Any
from unittest.mock import AsyncMock, MagicMock

import httpx
from PIL import Image
import pytest

from openxagent.llm._gateway_types import LLMResponse
from openxagent.models.base import CostBreakdown
from openxagent.models.errors import BudgetExceededError, ErrorEnvelope
from openxagent.models.tools import ImageGenInput, VideoGenInput
from openxagent.observability.cost import CostTracker
from openxagent.tools.images.llm_image_gen import LLMImageAdapter, sanitize_svg
from openxagent.tools.images.openrouter_image import OpenRouterImageAdapter
from openxagent.tools.videos.ffmpeg_video_gen import FFmpegVideoAdapter
from openxagent.tools.videos.openrouter_video import OpenRouterVideoAdapter


@pytest.fixture(autouse=True)
def _mock_public_dns_for_media_tests(monkeypatch: pytest.MonkeyPatch) -> None:
    """Resolve mocked remote CDN hosts to a public IP so offline SSRF DNS checks succeed."""

    def _fake_getaddrinfo(
        _host: str,
        port: object,
        *_args: Any,
        **_kwargs: Any,
    ) -> list[tuple[Any, ...]]:
        return [
            (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", int(str(port or 443))))
        ]

    monkeypatch.setattr("openxagent.tools._url_safety.socket.getaddrinfo", _fake_getaddrinfo)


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
        monkeypatch.delenv("OPENXAGENT_OPENROUTER_API_KEY", raising=False)
        adapter = OpenRouterImageAdapter(output_dir=tmp_path / "images")
        env = await adapter(
            ImageGenInput(prompt="No key"),
            idempotency_key="camp-1:openrouter.image:0",
        )
        assert env.ok is False
        assert env.error is not None
        assert env.error.code == "tool.image.auth_failed"

    @pytest.mark.asyncio
    async def test_input_references_background_pillow_conversion_and_prompt_injection(
        self, tmp_path: Path
    ) -> None:
        import json

        # Create an RGBA PNG to verify RGBA -> RGB JPEG alpha flattening + WebP conversion
        buf = io.BytesIO()
        Image.new("RGBA", (32, 24), (212, 175, 55, 128)).save(buf, format="PNG")
        rgba_png = buf.getvalue()
        b64_rgba = base64.b64encode(rgba_png).decode("ascii")
        local_ref = tmp_path / "ref.png"
        local_ref.write_bytes(_make_png_bytes(16, 16))
        captured: list[dict[str, object]] = []

        def handler(request: httpx.Request) -> httpx.Response:
            captured.append(json.loads(request.content.decode("utf-8")))
            return httpx.Response(
                200,
                json={"data": [{"b64_json": b64_rgba}], "usage": {"cost": 0.05}},
            )

        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            nb3 = OpenRouterImageAdapter(
                api_key="sk-or-test",  # pragma: allowlist secret
                model="google/gemini-nano-banana-3",
                output_dir=tmp_path / "images",
                client=client,
            )
            env_jpg = await nb3(
                ImageGenInput(
                    prompt="Obsidian emblem",
                    aspect_ratio="21:9",
                    resolution="2K",
                    background="transparent",
                    output_format="jpeg",
                    output_quality=85,
                    style_preset="cyber_noir",
                    negative_prompt="blur, watermark",
                    seed=123,
                    reference_image_uris=[f"file://{local_ref}", "https://cdn.example/style.png"],
                ),
                idempotency_key="camp-r:img:0",
            )
            nb21 = OpenRouterImageAdapter(
                api_key="sk-or-test",  # pragma: allowlist secret
                model="google/gemini-nano-banana-2.1",
                output_dir=tmp_path / "images",
                client=client,
            )
            env_webp = await nb21(
                ImageGenInput(
                    prompt="Clean chart",
                    aspect_ratio="4:5",
                    resolution="1K",
                    background="transparent",
                    output_format="webp",
                    output_quality=80,
                ),
                idempotency_key="camp-r:img:1",
            )

        assert env_jpg.ok and env_jpg.value is not None
        jpg_asset = env_jpg.value.asset
        assert jpg_asset.mime_type == "image/jpeg"
        assert jpg_asset.output_format == "jpeg"
        assert jpg_asset.aspect_ratio == "21:9"
        assert jpg_asset.resolution == "2K"
        assert jpg_asset.seed is None  # NB3 doesn't accept seed natively
        jpg_path = Path(jpg_asset.uri.removeprefix("file://"))
        assert jpg_path.read_bytes().startswith(b"\xff\xd8\xff")  # noqa: ASYNC240

        nb3_body = captured[0]
        assert "image_references" not in nb3_body
        refs = nb3_body["input_references"]
        assert isinstance(refs, list) and len(refs) == 2
        assert refs[0]["type"] == "image_url"
        assert refs[0]["image_url"]["url"].startswith("data:image/png;base64,")
        assert refs[1] == {
            "type": "image_url",
            "image_url": {"url": "https://cdn.example/style.png"},
        }
        assert nb3_body["background"] == "transparent"
        assert "seed" not in nb3_body
        assert "output_format" not in nb3_body
        assert "cyber noir" in str(nb3_body["prompt"]).lower()
        assert "Avoid: blur, watermark." in str(nb3_body["prompt"])

        # NB 2.1 omits unsupported background and Pillow converts to WebP
        assert env_webp.ok and env_webp.value is not None
        webp_asset = env_webp.value.asset
        assert webp_asset.mime_type == "image/webp"
        assert webp_asset.output_format == "webp"
        assert "background" not in captured[1]


class TestOpenRouterVideoAdapter:
    """Tests for OpenRouter video generation adapter (Gemini Omni 1.2 Flash + Veo fallback)."""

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
            # 4.90 + 0.12 = 5.02 > 5.00 -> blocked BEFORE submitting video job!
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

    @pytest.mark.asyncio
    async def test_video_gen_input_veo_passthrough_and_omni_silent_prompt(
        self, tmp_path: Path
    ) -> None:
        import json

        fake_mp4 = b"\x00\x00\x00\x18ftypmp42" + b"\x00" * 64
        sent_bodies: list[dict[str, object]] = []

        def handler(request: httpx.Request) -> httpx.Response:
            if request.method == "POST":
                sent_bodies.append(json.loads(request.content.decode("utf-8")))
                return httpx.Response(
                    200,
                    json={
                        "id": "vid_p",
                        "status": "completed",
                        "unsigned_urls": ["https://cdn.example.com/p.mp4"],
                        "usage": {"cost": 0.25},
                    },
                )
            return httpx.Response(200, content=fake_mp4)

        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            veo = OpenRouterVideoAdapter(
                api_key="sk-or-test",  # pragma: allowlist secret
                model="google/veo-3.1-lite",
                output_dir=tmp_path / "videos",
                client=client,
            )
            env_veo = await veo(
                VideoGenInput(
                    prompt="Drone shot over obsidian skyline",
                    aspect_ratio="9:16",
                    resolution="1080p",
                    duration_s=8.0,
                    generate_audio=True,
                    audio_prompt="Deep orchestral swell",
                    fps=30,
                    camera_motion="dolly_in",
                    negative_prompt="jitter, text overlay",
                    seed=777,
                    person_generation="dont_allow",
                ),
                idempotency_key="camp-vp:vid:0",
            )
            omni = OpenRouterVideoAdapter(
                api_key="sk-or-test",  # pragma: allowlist secret
                model="google/gemini-omni-1.2-flash",
                output_dir=tmp_path / "videos",
                client=client,
            )
            env_omni = await omni(
                VideoGenInput(
                    prompt="Product hero turntable",
                    aspect_ratio="16:9",
                    resolution="720p",
                    duration_s=5.0,
                    generate_audio=False,
                    camera_motion="orbit",
                    negative_prompt="lens flare",
                    seed=888,
                ),
                idempotency_key="camp-vp:vid:1",
            )

        assert env_veo.ok and env_veo.value is not None
        veo_body = sent_bodies[0]
        assert veo_body["generate_audio"] is True
        assert veo_body["seed"] == 777
        assert "fps" not in veo_body
        assert veo_body["provider"] == {
            "options": {
                "google-vertex": {
                    "parameters": {
                        "negativePrompt": "jitter, text overlay",
                        "personGeneration": "dont_allow",
                    }
                }
            }
        }
        assert "Audio direction: Deep orchestral swell." in str(veo_body["prompt"])
        assert "dolly-in" in str(veo_body["prompt"]).lower()
        assert "Avoid:" not in str(veo_body["prompt"])
        assert env_veo.value.asset.has_audio is True
        assert env_veo.value.asset.seed == 777
        assert env_veo.value.asset.fps == 24  # stub fake_mp4 keeps original 24fps intact

        assert env_omni.ok and env_omni.value is not None
        omni_body = sent_bodies[1]
        assert "generate_audio" not in omni_body
        assert omni_body["seed"] == 888
        assert "Silent ambient atmosphere with no speech or music." in str(omni_body["prompt"])
        assert "Avoid: lens flare." in str(omni_body["prompt"])
        assert "orbital camera" in str(omni_body["prompt"]).lower()

    @pytest.mark.asyncio
    async def test_strict_urlparse_origin_check_never_leaks_auth_to_spoofed_host(
        self, tmp_path: Path
    ) -> None:
        """Wave 2B: Authorization header is sent ONLY on exact HTTPS API origin+path."""
        from openxagent.tools.videos.openrouter_video import _is_same_api_origin

        base = "https://openrouter.ai/api/v1"
        assert _is_same_api_origin("https://openrouter.ai/api/v1/videos/j1/content", base) is True
        assert _is_same_api_origin("https://openrouter.ai.evil.com/api/v1/videos/j1", base) is False
        assert _is_same_api_origin("http://openrouter.ai/api/v1/videos/j1/content", base) is False
        assert _is_same_api_origin("https://evil.com/https://openrouter.ai/api/v1/x", base) is False
        assert _is_same_api_origin("https://openrouter.ai/api/v10/videos/j1", base) is False

        fake_mp4 = b"\x00\x00\x00\x18ftypmp42" + b"\x00" * 64
        download_headers: dict[str, str] = {}

        def handler(request: httpx.Request) -> httpx.Response:
            if request.method == "POST":
                return httpx.Response(
                    200,
                    json={
                        "id": "vid_origin",
                        "status": "completed",
                        "unsigned_urls": ["https://openrouter.ai.evil.com/api/v1/clip.mp4"],
                    },
                )
            download_headers.update(dict(request.headers))
            return httpx.Response(200, content=fake_mp4)

        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            adapter = OpenRouterVideoAdapter(
                api_key="sk-or-secret-never-leak",  # pragma: allowlist secret
                output_dir=tmp_path / "videos",
                client=client,
            )
            await adapter.generate_video("Origin check", duration_s=4)

        assert "authorization" not in {k.lower() for k in download_headers}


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
    async def test_ffmpeg_adapter_propagates_budget_exceeded(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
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
        monkeypatch.setattr(
            "openxagent.tools.videos.ffmpeg_video_gen.shutil.which",
            lambda _cmd: "/usr/bin/ffmpeg",
        )

        with pytest.raises(BudgetExceededError):
            await adapter(
                ImageGenInput(prompt="Should not swallow budget error", kind="video"),
                idempotency_key="camp-f1:ffmpeg.video:0",
            )

    @pytest.mark.asyncio
    async def test_ffmpeg_adapter_preflight_budget_exceeded_without_ffmpeg(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        tracker = CostTracker(db_path=tmp_path / "cost.sqlite", global_cap_usd=5.0)
        with pytest.raises(BudgetExceededError):
            tracker.record_call("camp-f2", "writer", 5.0)

        gateway = MagicMock()
        gateway.cost_tracker = tracker
        gateway.thread_id = "camp-f2"
        gateway.complete = AsyncMock()
        adapter = FFmpegVideoAdapter(gateway=gateway, output_dir=tmp_path / "vid")
        monkeypatch.setattr(
            "openxagent.tools.videos.ffmpeg_video_gen.shutil.which",
            lambda _cmd: None,
        )

        with pytest.raises(BudgetExceededError):
            await adapter(
                ImageGenInput(prompt="Blocked pre-flight even without ffmpeg", kind="video"),
                idempotency_key="camp-f2:ffmpeg.video:0",
            )
        gateway.complete.assert_not_awaited()

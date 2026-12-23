"""Unit tests for Direct Gemini API media adapters & Omni 1.2 Flash OpenRouter behavior."""

from __future__ import annotations

import base64
import io
import json
import socket
from typing import TYPE_CHECKING, Any

import httpx
from PIL import Image
import pytest

from openxagent.models.errors import BudgetExceededError
from openxagent.models.tools import ImageGenInput, VideoGenInput
from openxagent.observability.cost import CostTracker
from openxagent.tools.images.gemini_image import GeminiImageAdapter
from openxagent.tools.videos.gemini_video import GeminiVideoAdapter
from openxagent.tools.videos.openrouter_video import OpenRouterVideoAdapter

if TYPE_CHECKING:
    from pathlib import Path


@pytest.fixture(autouse=True)
def _mock_public_dns_for_gemini_media_tests(monkeypatch: pytest.MonkeyPatch) -> None:
    """Resolve mocked remote CDN/Gemini hosts to a public IP for offline unit tests."""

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


def _make_png(width: int = 48, height: int = 27) -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (width, height), (29, 155, 240)).save(buf, format="PNG")
    return buf.getvalue()


class TestGeminiImageAdapter:
    """Tests for Direct Gemini API Nano Banana 3 image generation."""

    @pytest.mark.asyncio
    async def test_generate_image_omits_forbidden_params_and_skips_thought_parts(
        self, tmp_path: Path
    ) -> None:
        png_bytes = _make_png(64, 36)
        b64_img = base64.b64encode(png_bytes).decode("ascii")
        tracker = CostTracker(db_path=tmp_path / "cost.sqlite", global_cap_usd=5.0)
        captured_body: dict[str, object] = {}

        def handler(request: httpx.Request) -> httpx.Response:
            assert request.method == "POST"
            assert request.headers.get("x-goog-api-key") == "gem-key-1"
            assert "key=" not in str(request.url)
            assert request.url.path.endswith("/models/gemini-nano-banana-3:generateContent")
            captured_body.update(json.loads(request.content.decode("utf-8")))
            return httpx.Response(
                200,
                json={
                    "candidates": [
                        {
                            "content": {
                                "role": "model",
                                "parts": [
                                    {"thought": True, "text": "planning layout"},
                                    {"text": "Generated visual:"},
                                    {
                                        "inlineData": {
                                            "mimeType": "image/png",
                                            "data": b64_img,
                                        }
                                    },
                                ],
                            }
                        }
                    ],
                    "usageMetadata": {
                        "promptTokenCount": 100,
                        "candidatesTokenCount": 1000,
                        "totalTokenCount": 1100,
                    },
                },
            )

        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            adapter = GeminiImageAdapter(
                api_key="gem-key-1",  # pragma: allowlist secret
                model="google/gemini-nano-banana-3",
                cost_tracker=tracker,
                thread_id="camp-g1",
                output_dir=tmp_path / "images",
                client=client,
            )
            env = await adapter(
                ImageGenInput(
                    prompt="Clean neon architecture",
                    aspect_ratio="16:9",
                    resolution="2K",
                ),
                idempotency_key="camp-g1:gemini.image:0",
            )

        assert env.ok is True
        assert env.value is not None
        asset = env.value.asset
        assert asset.provider == "gemini/gemini-nano-banana-3"
        assert asset.width_px == 64
        assert asset.height_px == 36
        assert asset.mime_type == "image/png"
        gen_cfg = captured_body["generationConfig"]
        assert isinstance(gen_cfg, dict)
        assert gen_cfg["responseModalities"] == ["TEXT", "IMAGE"]
        assert gen_cfg["imageConfig"]["imageSize"] == "2K"
        for forbidden in ("temperature", "topP", "topK", "seed", "maxOutputTokens"):
            assert forbidden not in gen_cfg
        assert tracker.get_global_spend() > 0.0

    @pytest.mark.asyncio
    async def test_preflight_budget_and_missing_key(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        for var in ("OPENXAGENT_GEMINI_API_KEY", "GEMINI_API_KEY", "GOOGLE_API_KEY"):
            monkeypatch.delenv(var, raising=False)
        adapter_nokey = GeminiImageAdapter(output_dir=tmp_path / "images")
        env = await adapter_nokey(
            ImageGenInput(prompt="no key"),
            idempotency_key="camp-nokey:gemini.image:0",
        )
        assert env.ok is False
        assert env.error is not None
        assert env.error.code == "tool.image.auth_failed"

        tracker = CostTracker(db_path=tmp_path / "cost.sqlite", global_cap_usd=5.0)
        tracker.record_call("camp-cap", "writer", 4.99)
        adapter_cap = GeminiImageAdapter(
            api_key="gem-key-1",  # pragma: allowlist secret
            cost_tracker=tracker,
            thread_id="camp-cap",
            output_dir=tmp_path / "images",
        )
        with pytest.raises(BudgetExceededError):
            await adapter_cap(
                ImageGenInput(prompt="over cap"),
                idempotency_key="camp-cap:gemini.image:0",
            )

    @pytest.mark.asyncio
    async def test_inline_references_conditional_background_and_webp_conversion(
        self, tmp_path: Path
    ) -> None:
        png_bytes = _make_png(40, 24)
        b64_img = base64.b64encode(png_bytes).decode("ascii")
        ref_file = tmp_path / "brand_ref.png"
        ref_file.write_bytes(png_bytes)
        bodies: list[dict[str, object]] = []

        def handler(request: httpx.Request) -> httpx.Response:
            bodies.append(json.loads(request.content.decode("utf-8")))
            return httpx.Response(
                200,
                json={
                    "candidates": [
                        {
                            "content": {
                                "parts": [
                                    {"inlineData": {"mimeType": "image/png", "data": b64_img}}
                                ]
                            }
                        }
                    ]
                },
            )

        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            nb3 = GeminiImageAdapter(
                api_key="gem-key",  # pragma: allowlist secret
                model="gemini-nano-banana-3",
                output_dir=tmp_path / "images",
                client=client,
            )
            env_nb3 = await nb3(
                ImageGenInput(
                    prompt="Luxury gold card",
                    aspect_ratio="4:5",
                    resolution="4K",
                    background="transparent",
                    output_format="webp",
                    output_quality=88,
                    style_preset="editorial",
                    negative_prompt="clipart",
                    seed=999,
                    reference_image_uris=[f"file://{ref_file}"],
                ),
                idempotency_key="camp-gr:img:0",
            )
            nb21 = GeminiImageAdapter(
                api_key="gem-key",  # pragma: allowlist secret
                model="gemini-nano-banana-2.1",
                output_dir=tmp_path / "images",
                client=client,
            )
            env_nb21 = await nb21(
                ImageGenInput(
                    prompt="Simple card",
                    background="transparent",
                ),
                idempotency_key="camp-gr:img:1",
            )

        assert env_nb3.ok and env_nb3.value is not None
        assert env_nb3.value.asset.mime_type == "image/webp"
        assert env_nb3.value.asset.output_format == "webp"
        assert env_nb3.value.asset.resolution == "4K"
        assert env_nb3.value.asset.aspect_ratio == "4:5"

        parts = bodies[0]["contents"][0]["parts"]  # type: ignore[index]
        assert len(parts) == 2
        assert parts[0]["inlineData"]["mimeType"] == "image/png"
        assert "editorial" in parts[1]["text"].lower()
        assert "Avoid: clipart." in parts[1]["text"]
        gen_cfg = bodies[0]["generationConfig"]
        assert isinstance(gen_cfg, dict)
        assert gen_cfg["imageConfig"]["background"] == "transparent"
        assert "seed" not in gen_cfg

        # NB 2.1 omits background cleanly
        assert env_nb21.ok
        gen_cfg_21 = bodies[1]["generationConfig"]
        assert isinstance(gen_cfg_21, dict)
        assert "background" not in gen_cfg_21["imageConfig"]


class TestGeminiVideoAdapter:
    """Tests for Direct Gemini Interactions API Omni 1.2 Flash video generation."""

    @pytest.mark.asyncio
    async def test_submit_poll_and_download_uri(self, tmp_path: Path) -> None:
        tracker = CostTracker(db_path=tmp_path / "cost.sqlite", global_cap_usd=5.0)
        fake_mp4 = b"\x00\x00\x00\x18ftypmp42" + b"\x00" * 64
        polls = 0

        def handler(request: httpx.Request) -> httpx.Response:
            nonlocal polls
            if request.method == "POST" and request.url.path.endswith("/v1beta/interactions"):
                assert request.headers.get("x-goog-api-key") == "gem-v-key"
                payload = json.loads(request.content.decode("utf-8"))
                assert payload["model"] == "gemini-omni-1.2-flash"
                assert payload["background"] is True
                assert payload["generation_config"]["video_config"] == {"task": "text_to_video"}
                assert payload["response_format"]["aspect_ratio"] == "16:9"
                assert payload["response_format"]["resolution"] == "720p"
                assert payload["response_format"]["duration"] == "4s"
                assert payload["response_format"]["delivery"] == "uri"
                return httpx.Response(
                    200,
                    json={"id": "interactions/int_001", "status": "in_progress"},
                )
            if request.method == "GET" and request.url.path.endswith(
                "/v1beta/interactions/int_001"
            ):
                polls += 1
                if polls == 1:
                    return httpx.Response(
                        200,
                        json={"id": "interactions/int_001", "status": "throttled"},
                    )
                return httpx.Response(
                    200,
                    json={
                        "id": "interactions/int_001",
                        "status": "completed",
                        "outputs": [
                            {
                                "type": "video",
                                "mime_type": "video/mp4",
                                "uri": "https://generativelanguage.googleapis.com/v1beta/files/v1.mp4?alt=media",
                            }
                        ],
                    },
                )
            if request.method == "GET" and "/files/v1.mp4" in str(request.url):
                assert request.headers.get("x-goog-api-key") == "gem-v-key"
                return httpx.Response(200, content=fake_mp4)
            return httpx.Response(404)

        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            adapter = GeminiVideoAdapter(
                api_key="gem-v-key",  # pragma: allowlist secret
                model="google/gemini-omni-1.2-flash",
                cost_tracker=tracker,
                thread_id="camp-gv1",
                output_dir=tmp_path / "videos",
                client=client,
                poll_interval_s=0.001,
                poll_timeout_s=5.0,
            )
            env = await adapter(
                ImageGenInput(
                    prompt="4s editorial motion reel",
                    kind="video",
                    duration_s=4.0,
                    resolution="720p",
                    aspect_ratio="16:9",
                ),
                idempotency_key="camp-gv1:gemini.video:0",
            )

        assert env.ok is True
        assert env.value is not None
        asset = env.value.asset
        assert asset.provider == "gemini/gemini-omni-1.2-flash"
        assert asset.duration_s == 4.0
        assert asset.width_px == 1280
        assert asset.height_px == 720
        assert asset.cost_usd == pytest.approx(4 * 0.069504)
        assert polls == 2
        assert tracker.get_global_spend() == pytest.approx(4 * 0.069504)

    @pytest.mark.asyncio
    async def test_inline_steps_base64_video_supported(self, tmp_path: Path) -> None:
        fake_mp4 = b"\x00\x00\x00\x18ftypmp42" + b"\x01" * 40
        b64_mp4 = base64.b64encode(fake_mp4).decode("ascii")

        def handler(_request: httpx.Request) -> httpx.Response:
            return httpx.Response(
                200,
                json={
                    "id": "int_inline",
                    "status": "completed",
                    "steps": [
                        {
                            "type": "model_output",
                            "content": [{"type": "video", "data": b64_mp4}],
                        }
                    ],
                },
            )

        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            adapter = GeminiVideoAdapter(
                api_key="gem-v-key",  # pragma: allowlist secret
                output_dir=tmp_path / "videos",
                client=client,
            )
            asset = await adapter.generate_video("Quick clip", duration_s=3, resolution="360p")

        assert asset.width_px == 640
        assert asset.height_px == 360
        assert asset.duration_s == 3.0
        assert asset.cost_usd == pytest.approx(3 * 0.023172)

    @pytest.mark.asyncio
    async def test_storage_off_retries_stateless_synchronous_mode(self, tmp_path: Path) -> None:
        fake_mp4 = b"\x00\x00\x00\x18ftypmp42" + b"\x03" * 40
        b64_mp4 = base64.b64encode(fake_mp4).decode("ascii")
        payloads: list[dict[str, object]] = []

        def handler(request: httpx.Request) -> httpx.Response:
            body = json.loads(request.content.decode("utf-8"))
            payloads.append(body)
            if len(payloads) == 1:
                return httpx.Response(
                    400,
                    json={"error": {"message": "Storage is off for this project."}},
                )
            return httpx.Response(
                200,
                json={
                    "id": "int_stateless",
                    "status": "completed",
                    "outputs": [{"type": "video", "mime_type": "video/mp4", "data": b64_mp4}],
                },
            )

        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            adapter = GeminiVideoAdapter(
                api_key="gem-v-key",  # pragma: allowlist secret
                output_dir=tmp_path / "videos",
                client=client,
            )
            asset = await adapter.generate_video("Stateless clip", duration_s=3, resolution="360p")

        assert len(payloads) == 2
        assert payloads[0]["background"] is True
        assert payloads[1]["background"] is False
        assert payloads[1]["store"] is False
        assert asset.provider == "gemini/gemini-omni-1.2-flash"

    @pytest.mark.asyncio
    async def test_video_gen_input_4k_lowercase_and_prompt_directions(self, tmp_path: Path) -> None:
        fake_mp4 = b"\x00\x00\x00\x18ftypmp42" + b"\x05" * 40
        b64_mp4 = base64.b64encode(fake_mp4).decode("ascii")
        captured: dict[str, object] = {}

        def handler(request: httpx.Request) -> httpx.Response:
            captured.update(json.loads(request.content.decode("utf-8")))
            return httpx.Response(
                200,
                json={
                    "id": "int_4k",
                    "status": "completed",
                    "outputs": [{"type": "video", "mime_type": "video/mp4", "data": b64_mp4}],
                },
            )

        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            adapter = GeminiVideoAdapter(
                api_key="gem-v-key",  # pragma: allowlist secret
                output_dir=tmp_path / "videos",
                client=client,
            )
            env = await adapter(
                VideoGenInput(
                    prompt="4K watch macro",
                    aspect_ratio="9:16",
                    resolution="4K",
                    duration_s=10.0,
                    generate_audio=True,
                    audio_prompt="Ticking precision chronometer",
                    camera_motion="slow_pan",
                    negative_prompt="dust",
                ),
                idempotency_key="camp-g4k:vid:0",
            )

        assert env.ok and env.value is not None
        assert captured["response_format"]["resolution"] == "4k"  # type: ignore[index]
        assert captured["response_format"]["duration"] == "10s"  # type: ignore[index]
        prompt_sent = str(captured["input"][0]["text"])  # type: ignore[index]
        assert "horizontal camera pan" in prompt_sent.lower()
        assert "Audio direction: Ticking precision chronometer." in prompt_sent
        assert "Avoid: dust." in prompt_sent
        assert env.value.asset.resolution == "4K"
        assert env.value.asset.aspect_ratio == "9:16"
        assert env.value.asset.fps == 24
        assert env.value.asset.has_audio is True

    @pytest.mark.asyncio
    async def test_strict_urlparse_origin_check_never_leaks_api_key_to_spoofed_host(
        self, tmp_path: Path
    ) -> None:
        """Wave 2B: x-goog-api-key header is sent ONLY to trusted HTTPS Gemini netlocs."""
        from openxagent.tools.videos.gemini_video import _is_trusted_gemini_download_url

        base = "https://generativelanguage.googleapis.com/v1beta"
        assert (
            _is_trusted_gemini_download_url(
                "https://generativelanguage.googleapis.com/v1beta/files/v1.mp4", base
            )
            is True
        )
        assert (
            _is_trusted_gemini_download_url(
                "https://evil.com/generativelanguage.googleapis.com/v1beta/files/v1.mp4", base
            )
            is False
        )
        assert (
            _is_trusted_gemini_download_url(
                "http://generativelanguage.googleapis.com/v1beta/files/v1.mp4", base
            )
            is False
        )
        assert (
            _is_trusted_gemini_download_url(
                "https://generativelanguage.googleapis.com.evil.com/files/v1.mp4", base
            )
            is False
        )

        fake_mp4 = b"\x00\x00\x00\x18ftypmp42" + b"\x06" * 40
        download_headers: dict[str, str] = {}

        def handler(request: httpx.Request) -> httpx.Response:
            if request.method == "POST":
                return httpx.Response(
                    200,
                    json={
                        "id": "int_spoof",
                        "status": "completed",
                        "outputs": [
                            {
                                "type": "video",
                                "mime_type": "video/mp4",
                                "uri": "https://evil.com/generativelanguage.googleapis.com/v1.mp4",
                            }
                        ],
                    },
                )
            download_headers.update(dict(request.headers))
            return httpx.Response(200, content=fake_mp4)

        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            adapter = GeminiVideoAdapter(
                api_key="gem-secret-never-leak",  # pragma: allowlist secret
                output_dir=tmp_path / "videos",
                client=client,
            )
            await adapter.generate_video("Origin check", duration_s=3, resolution="360p")

        assert "x-goog-api-key" not in {k.lower() for k in download_headers}


class TestOpenRouterOmniVideoPayload:
    """Verify OpenRouterVideoAdapter omits generate_audio on Omni and supports 360p/4K/3..15s."""

    @pytest.mark.asyncio
    async def test_omni_storage_off_falls_back_to_vertex_veo(self, tmp_path: Path) -> None:
        fake_mp4 = b"\x00\x00\x00\x18ftypmp42" + b"\x04" * 40
        submitted: list[dict[str, object]] = []

        def handler(request: httpx.Request) -> httpx.Response:
            if request.method == "POST":
                body = json.loads(request.content.decode("utf-8"))
                submitted.append(body)
                if body["model"] == "google/gemini-omni-1.2-flash":
                    return httpx.Response(
                        400,
                        json={"error": {"message": "HTTP 400: Storage is off for this project"}},
                    )
                return httpx.Response(
                    200,
                    json={
                        "id": "or_veo_fb",
                        "status": "completed",
                        "unsigned_urls": ["https://cdn.example.com/veo.mp4"],
                        "usage": {"cost": 0.12},
                    },
                )
            return httpx.Response(200, content=fake_mp4)

        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            adapter = OpenRouterVideoAdapter(
                api_key="sk-or-test",  # pragma: allowlist secret
                output_dir=tmp_path / "videos",
                client=client,
            )
            asset = await adapter.generate_video("Fallback test", duration_s=3, resolution="360p")

        assert len(submitted) == 2
        assert submitted[0]["model"] == "google/gemini-omni-1.2-flash"
        assert submitted[1]["model"] == "google/veo-3.1-lite"
        assert submitted[1]["duration"] == 4
        assert submitted[1]["resolution"] == "720p"
        assert submitted[1]["generate_audio"] is False
        assert asset.provider == "openrouter/google/veo-3.1-lite"
        assert asset.cost_usd == pytest.approx(0.12)

    @pytest.mark.asyncio
    async def test_omni_omits_generate_audio_and_supports_360p_and_12s(
        self, tmp_path: Path
    ) -> None:
        fake_mp4 = b"\x00\x00\x00\x18ftypmp42" + b"\x02" * 40
        sent_payload: dict[str, object] = {}

        def handler(request: httpx.Request) -> httpx.Response:
            if request.method == "POST":
                sent_payload.update(json.loads(request.content.decode("utf-8")))
                return httpx.Response(
                    200,
                    json={
                        "id": "or_omni_1",
                        "status": "completed",
                        "unsigned_urls": ["https://cdn.example.com/omni.mp4"],
                    },
                )
            return httpx.Response(200, content=fake_mp4)

        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            adapter = OpenRouterVideoAdapter(
                api_key="sk-or-test",  # pragma: allowlist secret
                output_dir=tmp_path / "videos",
                client=client,
            )
            asset = await adapter.generate_video(
                "Omni test clip",
                duration_s=12,
                resolution="360p",
                aspect_ratio="9:16",
            )

        assert sent_payload["model"] == "google/gemini-omni-1.2-flash"
        assert sent_payload["duration"] == 12
        assert sent_payload["resolution"] == "360p"
        assert "generate_audio" not in sent_payload
        assert asset.width_px == 360
        assert asset.height_px == 640
        assert asset.cost_usd == pytest.approx(12 * 0.023172)

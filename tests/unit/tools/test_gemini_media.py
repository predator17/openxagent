"""Unit tests for Direct Gemini API media adapters & Omni 1.2 Flash OpenRouter behavior."""

from __future__ import annotations

import base64
import io
import json
from typing import TYPE_CHECKING

import httpx
from PIL import Image
import pytest

from pred17ator.models.errors import BudgetExceededError
from pred17ator.models.tools import ImageGenInput
from pred17ator.observability.cost import CostTracker
from pred17ator.tools.images.gemini_image import GeminiImageAdapter
from pred17ator.tools.videos.gemini_video import GeminiVideoAdapter
from pred17ator.tools.videos.openrouter_video import OpenRouterVideoAdapter

if TYPE_CHECKING:
    from pathlib import Path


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
        for var in ("PRED17_GEMINI_API_KEY", "GEMINI_API_KEY", "GOOGLE_API_KEY"):
            monkeypatch.delenv(var, raising=False)
        adapter_nokey = GeminiImageAdapter(output_dir=tmp_path / "images")
        env = await adapter_nokey(
            ImageGenInput(prompt="no key"),
            idempotency_key="camp-nokey:gemini.image:0",
        )
        assert env.ok is False
        assert env.error is not None
        assert env.error.code == "tool.publisher.auth_failed"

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

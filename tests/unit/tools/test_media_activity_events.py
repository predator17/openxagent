"""Unit tests for live tool_call / tool_progress / tool_result events on media adapters."""

from __future__ import annotations

import base64
import io
import socket
from typing import TYPE_CHECKING, Any
from unittest.mock import AsyncMock, MagicMock

import httpx
from PIL import Image
import pytest

from openxagent.models.activity import ActivityEvent, activity_scope
from openxagent.tools.images.gemini_image import GeminiImageAdapter
from openxagent.tools.images.openrouter_image import OpenRouterImageAdapter
from openxagent.tools.videos.gemini_video import GeminiVideoAdapter
from openxagent.tools.videos.openrouter_video import OpenRouterVideoAdapter

if TYPE_CHECKING:
    from pathlib import Path


@pytest.fixture(autouse=True)
def _mock_public_dns_for_activity_tests(monkeypatch: pytest.MonkeyPatch) -> None:
    """Resolve mocked CDN hosts to a public IP for offline media download tests."""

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


def _png_bytes(width: int = 32, height: int = 18) -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (width, height), color=(12, 12, 16)).save(buf, format="PNG")
    return buf.getvalue()


def _mock_resp(json_data: dict[str, Any] | None = None, content: bytes = b"") -> MagicMock:
    resp = MagicMock(spec=httpx.Response)
    resp.status_code = 200
    resp.raise_for_status = MagicMock()
    resp.json.return_value = json_data or {}
    resp.content = content
    resp.text = ""
    return resp


class TestMediaAdapterActivityEvents:
    """Verify tool_call, tool_progress, and tool_result events across all 4 media tools."""

    @pytest.mark.asyncio
    async def test_openrouter_image_emits_call_and_result(self, tmp_path: Path) -> None:
        b64 = base64.b64encode(_png_bytes(64, 36)).decode()
        client = MagicMock(spec=httpx.AsyncClient)
        client.post = AsyncMock(
            return_value=_mock_resp({"data": [{"b64_json": b64}], "usage": {"cost": 0.025}})
        )
        adapter = OpenRouterImageAdapter(
            api_key="test-key",  # pragma: allowlist secret
            output_dir=tmp_path,
            client=client,
        )
        events: list[ActivityEvent] = []
        with activity_scope(events.append, node="visual"):
            asset = await adapter.generate_image("editorial scene", resolution="1K")

        assert asset.width_px == 64
        assert [e.kind for e in events] == ["tool_call", "tool_result"]
        assert events[0].meta["resolution"] == "1K"
        assert events[0].meta["aspect_ratio"] == "16:9"
        assert events[1].meta["width_px"] == 64
        assert events[1].meta["height_px"] == 36
        assert events[1].meta["cost_usd"] == pytest.approx(0.025)

    @pytest.mark.asyncio
    async def test_gemini_image_emits_call_and_result(self, tmp_path: Path) -> None:
        b64 = base64.b64encode(_png_bytes(48, 27)).decode()
        client = MagicMock(spec=httpx.AsyncClient)
        client.post = AsyncMock(
            return_value=_mock_resp(
                {
                    "candidates": [
                        {
                            "content": {
                                "parts": [
                                    {"inlineData": {"mimeType": "image/png", "data": b64}},
                                ]
                            }
                        }
                    ]
                }
            )
        )
        adapter = GeminiImageAdapter(
            api_key="test-gem-key",  # pragma: allowlist secret
            output_dir=tmp_path,
            client=client,
        )
        events: list[ActivityEvent] = []
        with activity_scope(events.append, node="visual"):
            asset = await adapter.generate_image("minimal dark hardware", resolution="2K")

        assert asset.width_px == 48
        assert [e.kind for e in events] == ["tool_call", "tool_result"]
        assert events[0].meta["resolution"] == "2K"
        assert events[1].meta["width_px"] == 48

    @pytest.mark.asyncio
    async def test_openrouter_video_emits_call_progress_and_result(self, tmp_path: Path) -> None:
        mp4 = b"\x00\x00\x00\x18ftypmp42" + b"\x00" * 64
        client = MagicMock(spec=httpx.AsyncClient)
        client.post = AsyncMock(return_value=_mock_resp({"id": "vid_123", "status": "queued"}))
        client.get = AsyncMock(
            side_effect=[
                _mock_resp({"id": "vid_123", "status": "processing"}),
                _mock_resp(
                    {
                        "id": "vid_123",
                        "status": "completed",
                        "video_url": "https://cdn.example.com/v.mp4",
                        "usage": {"cost": 0.278},
                    }
                ),
                _mock_resp(content=mp4),
            ]
        )
        adapter = OpenRouterVideoAdapter(
            api_key="test-key",  # pragma: allowlist secret
            output_dir=tmp_path,
            client=client,
            poll_interval_s=0.001,
        )
        events: list[ActivityEvent] = []
        with activity_scope(events.append, node="visual"):
            asset = await adapter.generate_video("cinematic macro", duration_s=4, resolution="720p")

        assert asset.duration_s == 4.0
        kinds = [e.kind for e in events]
        assert kinds == ["tool_call", "tool_progress", "tool_result"]
        assert "Rendering video..." in events[1].title
        assert "status: processing" in events[1].title
        assert events[2].meta["duration_s"] == 4.0
        assert events[2].meta["cost_usd"] == pytest.approx(0.278)

    @pytest.mark.asyncio
    async def test_gemini_video_emits_call_progress_and_result(self, tmp_path: Path) -> None:
        mp4 = b"\x00\x00\x00\x18ftypmp42" + b"\x00" * 64
        client = MagicMock(spec=httpx.AsyncClient)
        client.post = AsyncMock(return_value=_mock_resp({"id": "int_456", "status": "in_progress"}))
        client.get = AsyncMock(
            side_effect=[
                _mock_resp({"id": "int_456", "status": "processing"}),
                _mock_resp(
                    {
                        "id": "int_456",
                        "status": "completed",
                        "outputs": [{"type": "video", "data": base64.b64encode(mp4).decode()}],
                    }
                ),
            ]
        )
        adapter = GeminiVideoAdapter(
            api_key="test-gem-key",  # pragma: allowlist secret
            output_dir=tmp_path,
            client=client,
            poll_interval_s=0.001,
        )
        events: list[ActivityEvent] = []
        with activity_scope(events.append, node="visual"):
            asset = await adapter.generate_video("kinetic typography", duration_s=4)

        assert asset.duration_s == 4.0
        kinds = [e.kind for e in events]
        assert kinds == ["tool_call", "tool_progress", "tool_result"]
        assert "Rendering video..." in events[1].title
        assert "status: processing" in events[1].title
        assert events[2].meta["duration_s"] == 4.0

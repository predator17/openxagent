"""Comprehensive coverage tests for media adapters, X publisher, resilience, and re-exports.

Covers:
    - ``tools/videos/ffmpeg_video_gen.py`` (storyboard JSON/fallback, PIL slide
      render + word wrapping + mocked ffmpeg mux, missing binary, non-zero rc,
      BudgetExceededError propagation, error envelope).
    - ``tools/videos/openrouter_video.py`` & ``tools/videos/gemini_video.py``
      (download URL/source extraction variants, tiny MP4 guard, missing keys,
      legacy CostTracker TypeError fallback, poll failure/timeout, HTTP
      4xx/429/5xx retryability, owns_client teardown).
    - ``tools/images/openrouter_image.py`` & ``tools/images/gemini_image.py``
      (JPEG/invalid magic bytes, 14-reference cap, data: URI prefixes,
      malformed/thought-only responses, usage cost fallback, HTTP 4xx/429/5xx,
      owns_client teardown).
    - ``tools/publishing/x.py`` (``_validate_request`` negative paths,
      ``_file_uri_to_path``, mocked Tweepy v2 + v1.1 media upload, missing
      tweet_id, empty ledger entry replay error).
    - ``tools/resilience.py`` (missing YAML defaults, half-open transition /
      max-calls / re-close, non-retryable ``Pred17atorError``,
      ``make_resilient_node``).
    - ``tools/base.py`` and ``llm/budget.py`` re-export facades.
"""

from __future__ import annotations

import base64
from datetime import UTC, datetime
import io
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch
from uuid import uuid4

import httpx
from PIL import Image
import pytest

from pred17ator.llm import budget as llm_budget
from pred17ator.models.base import CostBreakdown, TraceMetadata
from pred17ator.models.errors import (
    BudgetExceededError,
    ErrorEnvelope,
    Pred17atorError,
)
from pred17ator.models.publisher import PublishRequest
from pred17ator.models.safety import SafetyOutput
from pred17ator.models.tools import ImageGenInput, PublisherInput
from pred17ator.models.visual import VisualAsset, VisualOutput
from pred17ator.models.writer import WriterOutput, XThreadAdaptation
from pred17ator.tools import base as tools_base
from pred17ator.tools.images.gemini_image import (
    GeminiImageAdapter,
    _estimate_cost_from_usage,
    _extract_inline_image_bytes,
)
from pred17ator.tools.images.openrouter_image import (
    OpenRouterImageAdapter,
    _detect_image_mime,
    _inspect_and_save_image,
)
from pred17ator.tools.publishing.x import XPublisher, _file_uri_to_path
from pred17ator.tools.resilience import (
    CircuitBreakerConfig,
    CircuitOpenError,
    Resilient,
    RetryPolicy,
    load_resilience_config,
    make_resilient_node,
)
from pred17ator.tools.videos.ffmpeg_video_gen import FFmpegVideoAdapter, _find_font
from pred17ator.tools.videos.gemini_video import (
    GeminiVideoAdapter,
    _build_poll_url,
    _extract_video_from_items,
    _extract_video_source,
)
from pred17ator.tools.videos.openrouter_video import (
    OpenRouterVideoAdapter,
    _estimate_video_cost_usd,
    _extract_download_url,
    _normalize_resolution,
    _save_mp4,
)


def _make_image_bytes(fmt: str = "PNG") -> bytes:
    img = Image.new("RGB", (64, 48), color=(30, 120, 220))
    buf = io.BytesIO()
    img.save(buf, format=fmt)
    return buf.getvalue()


def _budget_error() -> BudgetExceededError:
    return BudgetExceededError(
        ErrorEnvelope(
            code="budget.exceeded",
            message="cap reached",
            severity="high",
            retryable=False,
            occurred_at=datetime.now(UTC),
        )
    )


def _http_status_error(status: int, url: str = "https://api.example/test") -> httpx.HTTPStatusError:
    req = httpx.Request("POST", url)
    resp = httpx.Response(status, request=req, text="err")
    return httpx.HTTPStatusError(f"HTTP {status}", request=req, response=resp)


class _LegacyCostTracker:
    """CostTracker stub accepting legacy signatures (triggers TypeError fallback)."""

    def __init__(self) -> None:
        self.checked: list[str] = []
        self.recorded: list[tuple[str, str, float]] = []

    def check_budget(self, thread_id: str) -> None:
        self.checked.append(thread_id)

    def record_call(self, *, thread_id: str, agent: str, cost_usd: float) -> None:
        self.recorded.append((thread_id, agent, cost_usd))


# ---------------------------------------------------------------------------
# Facade re-exports (tools/base.py & llm/budget.py)
# ---------------------------------------------------------------------------


def test_reexport_facades_expose_expected_symbols() -> None:
    for sym in tools_base.__all__:
        assert hasattr(tools_base, sym)
    for sym in llm_budget.__all__:
        assert hasattr(llm_budget, sym)


# ---------------------------------------------------------------------------
# Section: FFmpegVideoAdapter coverage
# ---------------------------------------------------------------------------


class TestFFmpegVideoAdapterCoverage:
    """Cover storyboard parsing, PIL slide rendering, mocked ffmpeg mux, and error paths."""

    @pytest.mark.asyncio
    async def test_missing_ffmpeg_binary_returns_error_envelope(self, tmp_path: Path) -> None:
        gw = MagicMock()
        adapter = FFmpegVideoAdapter(gw, output_dir=tmp_path)
        with patch("pred17ator.tools.videos.ffmpeg_video_gen.shutil.which", return_value=None):
            env = await adapter(
                ImageGenInput(prompt="Promo video"),
                idempotency_key="t1:ffmpeg:0",
            )
        assert env.ok is False
        assert env.error is not None
        assert env.error.code == "video.gen_failed"
        assert "ffmpeg binary not found" in env.error.message

    @pytest.mark.asyncio
    async def test_happy_path_fenced_json_storyboard_and_mocked_ffmpeg(
        self, tmp_path: Path
    ) -> None:
        gw = MagicMock()
        gw.complete = AsyncMock(
            return_value=SimpleNamespace(
                content=(
                    '```json\n{"slides": [\n'
                    '  "skip-non-dict",\n'
                    '  {"headline": "", "body": "ignored"},\n'
                    '  {"headline": "A Very Long Headline That Wraps Across Lines On Canvas", '
                    '"body": "Concise supporting subtitle that also wraps nicely in Pillow."},\n'
                    '  {"headline": "Second Slide", "body": ""}\n'
                    "]}\n```"
                ),
                cost=CostBreakdown(llm_usd=0.002, total_usd=0.002),
            )
        )
        adapter = FFmpegVideoAdapter(gw, output_dir=tmp_path)

        def _fake_subprocess_run(cmd: list[str], **_kwargs: object) -> SimpleNamespace:
            Path(cmd[-1]).write_bytes(b"\x00\x00\x00\x18ftypmp42" + b"\x00" * 64)
            return SimpleNamespace(returncode=0, stderr="")

        with (
            patch(
                "pred17ator.tools.videos.ffmpeg_video_gen.shutil.which",
                return_value="/usr/bin/ffmpeg",
            ),
            patch(
                "pred17ator.tools.videos.ffmpeg_video_gen.subprocess.run",
                side_effect=_fake_subprocess_run,
            ),
        ):
            env = await adapter(
                ImageGenInput(prompt="Build AI content studios"),
                idempotency_key="t2:ffmpeg:0",
            )

        assert env.ok is True
        assert env.value is not None
        assert env.value.asset.provider == "ffmpeg-local"
        assert env.value.asset.duration_s == 3.0
        assert env.cost.llm_usd == pytest.approx(0.002)

    @pytest.mark.asyncio
    async def test_malformed_storyboard_falls_back_and_handles_ffmpeg_failure(
        self, tmp_path: Path
    ) -> None:
        gw = MagicMock()
        gw.complete = AsyncMock(
            return_value=SimpleNamespace(
                content="prefix {broken json} suffix",
                cost=CostBreakdown(llm_usd=0.001, total_usd=0.001),
            )
        )
        adapter = FFmpegVideoAdapter(gw, output_dir=tmp_path)

        with (
            patch(
                "pred17ator.tools.videos.ffmpeg_video_gen.shutil.which",
                return_value="/usr/bin/ffmpeg",
            ),
            patch(
                "pred17ator.tools.videos.ffmpeg_video_gen.subprocess.run",
                return_value=SimpleNamespace(returncode=1, stderr="codec error"),
            ),
            patch("pred17ator.tools.videos.ffmpeg_video_gen._find_font", return_value=""),
        ):
            env = await adapter(
                ImageGenInput(prompt="Fallback slide title"),
                idempotency_key="t3:ffmpeg:0",
            )

        assert env.ok is False
        assert env.error is not None
        assert "ffmpeg failed (rc=1)" in env.error.message

    @pytest.mark.asyncio
    async def test_storyboard_gateway_error_and_budget_exceeded(self, tmp_path: Path) -> None:
        gw = MagicMock()
        gw.complete = AsyncMock(side_effect=RuntimeError("llm boom"))
        adapter = FFmpegVideoAdapter(gw, output_dir=tmp_path)
        slides, cost = await adapter._storyboard("Title line\nsecond line")
        assert slides == [("Title line", "Generated by pred17ator")]
        assert cost == 0.0

        # JSON extraction helper branches
        assert FFmpegVideoAdapter._extract_json("plain text no braces") == {}
        assert FFmpegVideoAdapter._extract_json('note {"slides": []} end') == {"slides": []}

        # BudgetExceededError must propagate loudly
        gw.complete = AsyncMock(side_effect=_budget_error())
        with (
            patch(
                "pred17ator.tools.videos.ffmpeg_video_gen.shutil.which",
                return_value="/usr/bin/ffmpeg",
            ),
            pytest.raises(BudgetExceededError),
        ):
            await adapter(ImageGenInput(prompt="Over budget"), idempotency_key="t4:ffmpeg:0")

    def test_find_font_and_draw_wrapped_fallback_branches(self) -> None:
        # _find_font returns "" when no candidate exists
        with patch("pred17ator.tools.videos.ffmpeg_video_gen._FONT_CANDIDATES", ["/no/such.ttf"]):
            assert _find_font() == ""

        # _draw_wrapped fallback when font lacks getbbox (AttributeError branch)
        img = Image.new("RGB", (400, 200), (0, 0, 0))
        from PIL import ImageDraw

        draw = ImageDraw.Draw(img)

        class _NoGetBboxFont:
            pass

        with (
            patch.object(draw, "textbbox", return_value=(0, 0, 120, 20)),
            patch.object(draw, "text"),
        ):
            FFmpegVideoAdapter._draw_wrapped(
                draw,
                "one two three four",
                _NoGetBboxFont(),  # type: ignore[arg-type]
                (255, 255, 255),
                (0, 0, 150, 100),
            )


# ---------------------------------------------------------------------------
# OpenRouterImageAdapter & GeminiImageAdapter
# ---------------------------------------------------------------------------


class TestImageAdaptersCoverage:
    """Cover uncovered MIME, reference-cap, data-URI, usage, HTTP, and close branches."""

    def test_openrouter_mime_and_save_validation(self, tmp_path: Path) -> None:
        jpg_bytes = _make_image_bytes("JPEG")
        assert _detect_image_mime(jpg_bytes) == "image/jpeg"
        path, mime, w, h = _inspect_and_save_image(jpg_bytes, tmp_path, "img1")
        assert path.suffix == ".jpg"
        assert mime == "image/jpeg"
        assert (w, h) == (64, 48)

        with pytest.raises(ValueError, match="not a valid PNG, WEBP, or JPEG"):
            _detect_image_mime(b"not-an-image")

    @pytest.mark.asyncio
    async def test_openrouter_image_refs_data_uri_legacy_tracker_and_errors(
        self, tmp_path: Path
    ) -> None:
        png_b64 = base64.b64encode(_make_image_bytes("PNG")).decode()
        captured_bodies: list[dict[str, Any]] = []

        def _handler(request: httpx.Request) -> httpx.Response:
            import json

            captured_bodies.append(json.loads(request.content))
            return httpx.Response(
                200,
                json={"data": [{"b64_json": f"data:image/png;base64,{png_b64}"}], "usage": {}},
            )

        client = httpx.AsyncClient(transport=httpx.MockTransport(_handler))
        tracker = _LegacyCostTracker()
        adapter = OpenRouterImageAdapter(
            api_key="or-key",  # pragma: allowlist secret
            cost_tracker=tracker,
            output_dir=tmp_path,
            client=client,
        )
        refs = [f"https://cdn.example/{i}.png" for i in range(20)]
        asset = await adapter.generate_image("hero", reference_image_uris=refs, thread_id="t-img")
        assert asset.mime_type == "image/png"
        assert "image_references" not in captured_bodies[0]
        assert len(captured_bodies[0]["input_references"]) == 14
        assert captured_bodies[0]["input_references"][0] == {
            "type": "image_url",
            "image_url": {"url": "https://cdn.example/0.png"},
        }
        assert tracker.checked == ["t-img"]
        assert len(tracker.recorded) == 1

        # data: URI in 'url' field + malformed payloads
        raw = await OpenRouterImageAdapter._extract_image_bytes(
            {"data": [{"url": f"data:image/png;base64,{png_b64}"}]},
            client,
        )
        assert raw.startswith(b"\x89PNG")
        with pytest.raises(ValueError, match="missing 'data'"):
            await OpenRouterImageAdapter._extract_image_bytes({}, client)
        with pytest.raises(TypeError, match="must be an object"):
            await OpenRouterImageAdapter._extract_image_bytes({"data": ["bad"]}, client)
        with pytest.raises(ValueError, match="neither 'b64_json' nor 'url'"):
            await OpenRouterImageAdapter._extract_image_bytes({"data": [{}]}, client)
        await client.aclose()

        # owns_client teardown path
        fake_client = MagicMock()
        fake_client.post = AsyncMock(side_effect=_http_status_error(400))
        fake_client.aclose = AsyncMock()
        owned_adapter = OpenRouterImageAdapter(
            api_key="or-key",  # pragma: allowlist secret
            output_dir=tmp_path,
        )
        with patch("httpx.AsyncClient", return_value=fake_client):
            env_400 = await owned_adapter(
                ImageGenInput(prompt="bad request"),
                idempotency_key="t:img:0",
            )
        assert env_400.ok is False
        assert env_400.error is not None
        assert env_400.error.retryable is False
        fake_client.aclose.assert_awaited_once()

        # 429 retryable envelope
        fake_client.post = AsyncMock(side_effect=_http_status_error(429))
        with patch("httpx.AsyncClient", return_value=fake_client):
            env_429 = await owned_adapter(
                ImageGenInput(prompt="rate limited"),
                idempotency_key="t:img:1",
            )
        assert env_429.ok is False
        assert env_429.error is not None
        assert env_429.error.retryable is True

    @pytest.mark.asyncio
    async def test_gemini_image_helpers_legacy_tracker_and_http_envelopes(
        self, tmp_path: Path
    ) -> None:
        assert _estimate_cost_from_usage({}, 0.025) == 0.025
        assert _estimate_cost_from_usage({"usageMetadata": {"promptTokenCount": 0}}, 0.025) == 0.025

        with pytest.raises(ValueError, match="missing 'candidates'"):
            _extract_inline_image_bytes({})
        with pytest.raises(ValueError, match="no non-thought inlineData"):
            _extract_inline_image_bytes(
                {
                    "candidates": [
                        "non-dict",
                        {"content": "non-dict"},
                        {"content": {"parts": "non-list"}},
                        {
                            "content": {
                                "parts": [
                                    "non-dict",
                                    {"thought": True, "inlineData": {"data": "AAAA"}},
                                    {"inlineData": {"data": ""}},
                                ]
                            }
                        },
                    ]
                }
            )

        png_b64 = base64.b64encode(_make_image_bytes("PNG")).decode()
        tracker = _LegacyCostTracker()
        fake_client = MagicMock()
        fake_resp = MagicMock()
        fake_resp.raise_for_status = MagicMock()
        fake_resp.json.return_value = {
            "candidates": [{"content": {"parts": [{"inlineData": {"data": png_b64}}]}}]
        }
        fake_client.post = AsyncMock(return_value=fake_resp)
        fake_client.aclose = AsyncMock()

        adapter = GeminiImageAdapter(
            api_key="gem-key",  # pragma: allowlist secret
            cost_tracker=tracker,
            output_dir=tmp_path,
        )
        with patch("httpx.AsyncClient", return_value=fake_client):
            ok_env = await adapter(ImageGenInput(prompt="clean"), idempotency_key="tg:img:0")
        assert ok_env.ok is True
        fake_client.aclose.assert_awaited_once()
        assert tracker.checked == ["tg"]
        assert len(tracker.recorded) == 1

        # HTTP 400 non-retryable & HTTP 503 retryable
        fake_client.post = AsyncMock(side_effect=_http_status_error(400))
        with patch("httpx.AsyncClient", return_value=fake_client):
            err_400 = await adapter(ImageGenInput(prompt="bad"), idempotency_key="tg:img:1")
        assert err_400.ok is False and err_400.error is not None
        assert err_400.error.retryable is False

        fake_client.post = AsyncMock(side_effect=_http_status_error(503))
        with patch("httpx.AsyncClient", return_value=fake_client):
            err_503 = await adapter(ImageGenInput(prompt="down"), idempotency_key="tg:img:2")
        assert err_503.ok is False and err_503.error is not None
        assert err_503.error.retryable is True


# ---------------------------------------------------------------------------
# OpenRouterVideoAdapter & GeminiVideoAdapter
# ---------------------------------------------------------------------------


class TestVideoAdaptersCoverage:
    """Cover uncovered URL extraction, timeout, non-omni, missing key, and error envelopes."""

    def test_openrouter_video_pure_helpers(self, tmp_path: Path) -> None:
        assert _normalize_resolution("4k") == "4K"
        assert _estimate_video_cost_usd(4, "720p", True, model="google/veo-3.1-lite") == 0.2
        assert (
            _extract_download_url({"video_url": "https://v.example/a.mp4"}, "https://b", "j1")
            == "https://v.example/a.mp4"
        )
        assert (
            _extract_download_url(
                {"output": {"video_url": "https://v.example/b.mp4"}}, "https://b", "j1"
            )
            == "https://v.example/b.mp4"
        )
        assert (
            _extract_download_url({"data": [{"url": "https://v.example/c.mp4"}]}, "https://b", "j1")
            == "https://v.example/c.mp4"
        )
        assert (
            _extract_download_url({}, "https://openrouter.ai/api/v1", "job-9")
            == "https://openrouter.ai/api/v1/videos/job-9/content"
        )
        with pytest.raises(ValueError, match="too small"):
            _save_mp4(b"tiny", tmp_path, "vid1")

    @pytest.mark.asyncio
    async def test_openrouter_video_missing_key_veo_timeout_and_http_errors(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.delenv("PRED17_OPENROUTER_API_KEY", raising=False)
        monkeypatch.delenv("OPENROUTER_API_KEY", raising=False)
        no_key = OpenRouterVideoAdapter(output_dir=tmp_path)
        env_key = await no_key(ImageGenInput(prompt="clip"), idempotency_key="t:vid:0")
        assert env_key.ok is False
        assert env_key.error is not None
        assert env_key.error.code == "tool.publisher.auth_failed"

        # Non-omni Veo path + legacy tracker + owns_client close
        tracker = _LegacyCostTracker()
        fake_client = MagicMock()
        post_resp = MagicMock()
        post_resp.raise_for_status = MagicMock()
        post_resp.json.return_value = {
            "id": "job-veo",
            "status": "completed",
            "video_url": "https://cdn.example/veo.mp4",
        }
        dl_resp = MagicMock()
        dl_resp.raise_for_status = MagicMock()
        dl_resp.content = b"\x00\x00\x00\x18ftypmp42" + b"\x00" * 32
        fake_client.post = AsyncMock(return_value=post_resp)
        fake_client.get = AsyncMock(return_value=dl_resp)
        fake_client.aclose = AsyncMock()

        veo = OpenRouterVideoAdapter(
            api_key="or-key",  # pragma: allowlist secret
            model="google/veo-3.1-lite",
            cost_tracker=tracker,
            output_dir=tmp_path,
        )
        with patch("httpx.AsyncClient", return_value=fake_client):
            asset = await veo.generate_video("veo clip", duration_s=4, generate_audio=False)
        assert asset.provider == "openrouter/google/veo-3.1-lite"
        sent_body = fake_client.post.call_args.kwargs["json"]
        assert sent_body["generate_audio"] is False
        fake_client.aclose.assert_awaited_once()

        # Missing job id when queued
        post_resp.json.return_value = {"status": "queued"}
        with (
            patch("httpx.AsyncClient", return_value=fake_client),
            pytest.raises(RuntimeError, match="missing job 'id'"),
        ):
            await veo.generate_video("missing id")

        # Poll timeout -> video_timeout envelope
        post_resp.json.return_value = {"id": "job-slow", "status": "queued"}
        poll_resp = MagicMock()
        poll_resp.raise_for_status = MagicMock()
        poll_resp.json.return_value = {"id": "job-slow", "status": "processing"}
        fake_client.get = AsyncMock(return_value=poll_resp)
        slow = OpenRouterVideoAdapter(
            api_key="or-key",  # pragma: allowlist secret
            output_dir=tmp_path,
            poll_interval_s=0.001,
            poll_timeout_s=0.0,
        )
        with patch("httpx.AsyncClient", return_value=fake_client):
            env_to = await slow(ImageGenInput(prompt="slow"), idempotency_key="t:vid:to")
        assert env_to.ok is False and env_to.error is not None
        assert env_to.error.code == "tool.openrouter.video_timeout"

        # HTTP 400 non-retryable envelope
        fake_client.post = AsyncMock(side_effect=_http_status_error(400))
        with patch("httpx.AsyncClient", return_value=fake_client):
            env_400 = await slow(ImageGenInput(prompt="bad"), idempotency_key="t:vid:400")
        assert env_400.ok is False and env_400.error is not None
        assert env_400.error.retryable is False

    @pytest.mark.asyncio
    async def test_gemini_video_helpers_and_inline_success(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        assert (
            _build_poll_url("https://api.example/v1beta", "interactions/abc")
            == "https://api.example/v1beta/interactions/abc"
        )
        assert (
            _build_poll_url("https://api.example/v1beta", "abc")
            == "https://api.example/v1beta/interactions/abc"
        )
        assert _extract_video_from_items("not-a-list") == (None, None)
        b64_mp4 = base64.b64encode(b"\x00\x00\x00\x18ftypmp42" + b"\x00" * 32).decode()
        uri, raw = _extract_video_source(
            {
                "outputs": ["non-dict", {"type": "text", "text": "hi"}],
                "steps": [
                    "non-dict",
                    {"content": [{"type": "video", "data": b64_mp4}]},
                ],
            }
        )
        assert uri is None and raw is not None and len(raw) >= 16

        for env_key in ("PRED17_GEMINI_API_KEY", "GEMINI_API_KEY", "GOOGLE_API_KEY"):
            monkeypatch.delenv(env_key, raising=False)
        no_key = GeminiVideoAdapter(output_dir=tmp_path)
        env_no_key = await no_key(ImageGenInput(prompt="clip"), idempotency_key="g:v:0")
        assert env_no_key.ok is False and env_no_key.error is not None
        assert env_no_key.error.code == "tool.publisher.auth_failed"

        tracker = _LegacyCostTracker()
        fake_client = MagicMock()
        post_resp = MagicMock()
        post_resp.raise_for_status = MagicMock()
        post_resp.json.return_value = {
            "status": "completed",
            "outputs": [{"mime_type": "video/mp4", "data": b64_mp4}],
        }
        fake_client.post = AsyncMock(return_value=post_resp)
        fake_client.aclose = AsyncMock()
        adapter = GeminiVideoAdapter(
            api_key="gem-key",  # pragma: allowlist secret
            cost_tracker=tracker,
            output_dir=tmp_path,
            poll_interval_s=0.001,
            poll_timeout_s=0.0,
        )
        with patch("httpx.AsyncClient", return_value=fake_client):
            ok_env = await adapter(ImageGenInput(prompt="inline"), idempotency_key="g:v:1")
        assert ok_env.ok is True
        fake_client.aclose.assert_awaited_once()
        assert len(tracker.recorded) == 1

    @pytest.mark.asyncio
    async def test_gemini_video_poll_failures_and_envelopes(self, tmp_path: Path) -> None:
        fake_client = MagicMock()
        post_resp = MagicMock()
        post_resp.raise_for_status = MagicMock()
        fake_client.post = AsyncMock(return_value=post_resp)
        fake_client.aclose = AsyncMock()
        adapter = GeminiVideoAdapter(
            api_key="gem-key",  # pragma: allowlist secret
            output_dir=tmp_path,
            poll_interval_s=0.001,
            poll_timeout_s=0.0,
        )

        post_resp.json.return_value = {"status": "running"}
        with (
            patch("httpx.AsyncClient", return_value=fake_client),
            pytest.raises(RuntimeError, match="missing 'id'"),
        ):
            await adapter.generate_video("no id")

        post_resp.json.return_value = {"status": "completed", "outputs": []}
        with (
            patch("httpx.AsyncClient", return_value=fake_client),
            pytest.raises(RuntimeError, match="without video URI or data"),
        ):
            await adapter.generate_video("empty output")

        post_resp.json.return_value = {"id": "int-1", "status": "running"}
        poll_resp = MagicMock()
        poll_resp.raise_for_status = MagicMock()
        poll_resp.json.return_value = {"id": "int-1", "status": "failed", "error": "safety"}
        fake_client.get = AsyncMock(return_value=poll_resp)
        with patch("httpx.AsyncClient", return_value=fake_client):
            env_fail = await adapter(ImageGenInput(prompt="fail"), idempotency_key="g:v:fail")
        assert env_fail.ok is False and env_fail.error is not None
        assert "failed: safety" in env_fail.error.message

        poll_resp.json.return_value = {"id": "int-1", "status": "running"}
        with patch("httpx.AsyncClient", return_value=fake_client):
            env_to = await adapter(ImageGenInput(prompt="timeout"), idempotency_key="g:v:to")
        assert env_to.ok is False and env_to.error is not None
        assert env_to.error.code == "tool.gemini.video_timeout"

        fake_client.post = AsyncMock(side_effect=_http_status_error(400))
        with patch("httpx.AsyncClient", return_value=fake_client):
            env_400 = await adapter(ImageGenInput(prompt="400"), idempotency_key="g:v:400")
        assert env_400.ok is False and env_400.error is not None
        assert env_400.error.retryable is False

        budget_tracker = MagicMock()
        budget_tracker.check_budget.side_effect = _budget_error()
        capped = GeminiVideoAdapter(
            api_key="gem-key",  # pragma: allowlist secret
            cost_tracker=budget_tracker,
            output_dir=tmp_path,
        )
        with pytest.raises(BudgetExceededError):
            await capped(ImageGenInput(prompt="capped"), idempotency_key="g:v:cap")


# ---------------------------------------------------------------------------
# Section: XPublisher coverage
# ---------------------------------------------------------------------------


class TestXPublisherCoverage:
    """Cover validation failures, URI conversion, Tweepy v1.1/v2 sync path, and replay errors."""

    def test_file_uri_to_path_and_validate_request_errors(self, tmp_path: Path) -> None:
        sample = tmp_path / "a.png"
        assert _file_uri_to_path(f"file://{sample}") == sample
        assert _file_uri_to_path("relative/a.png") == Path("relative/a.png")
        assert _file_uri_to_path("https://example.com/a.png") is None

        # Validate negative branches via duck-typed PublishRequest objects
        bad_safety = SimpleNamespace(
            safety=SimpleNamespace(recommended_action="block"),
            draft=SimpleNamespace(x_thread=SimpleNamespace(thread_posts=["ok"])),
        )
        with pytest.raises(ValueError, match="not 'approve'"):
            XPublisher._validate_request(bad_safety)  # type: ignore[arg-type]

        empty_posts = SimpleNamespace(
            safety=SimpleNamespace(recommended_action="approve"),
            draft=SimpleNamespace(x_thread=SimpleNamespace(thread_posts=[])),
        )
        with pytest.raises(ValueError, match="at least one post"):
            XPublisher._validate_request(empty_posts)  # type: ignore[arg-type]

        ws_post = SimpleNamespace(
            safety=SimpleNamespace(recommended_action="approve"),
            draft=SimpleNamespace(x_thread=SimpleNamespace(thread_posts=["   "])),
        )
        with pytest.raises(ValueError, match="is empty"):
            XPublisher._validate_request(ws_post)  # type: ignore[arg-type]

        over_post = SimpleNamespace(
            safety=SimpleNamespace(recommended_action="approve"),
            draft=SimpleNamespace(x_thread=SimpleNamespace(thread_posts=["x" * 281])),
        )
        with pytest.raises(ValueError, match="exceeds 280 chars"):
            XPublisher._validate_request(over_post)  # type: ignore[arg-type]

        with pytest.raises(ValueError, match="has no result payload"):
            XPublisher._replayed_envelope("k1", SimpleNamespace(result_json=""))

    @pytest.mark.asyncio
    async def test_dry_run_validation_failure_returns_non_retryable_error(self) -> None:
        draft = WriterOutput(
            draft_markdown="hello",
            x_thread=XThreadAdaptation(thread_posts=["hello"]),
            confidence_score=0.9,
        )
        safety = SafetyOutput(passed=True, risk_score=0.05, recommended_action="approve")
        req = PublishRequest(
            platform="x",
            draft=draft,
            safety=safety,
            idempotency_key="k-dry-bad",
            dry_run=True,
        )
        pub = XPublisher()
        with patch.object(XPublisher, "_validate_request", side_effect=ValueError("post is empty")):
            env = await pub(PublisherInput(request=req), idempotency_key="k-dry-bad")
        assert env.ok is False and env.error is not None
        assert env.error.retryable is False
        assert "is empty" in env.error.message

    @pytest.mark.asyncio
    async def test_post_via_x_api_v2_uploads_media_and_handles_missing_tweet_id(
        self, tmp_path: Path
    ) -> None:
        import json

        img_file = tmp_path / "hero.png"
        img_file.write_bytes(_make_image_bytes("PNG"))
        draft = WriterOutput(
            draft_markdown="t1\n\nt2",
            x_thread=XThreadAdaptation(thread_posts=["Tweet 1", "Tweet 2"]),
            confidence_score=0.95,
        )
        safety = SafetyOutput(passed=True, risk_score=0.02, recommended_action="approve")
        visuals = VisualOutput(
            assets=[
                VisualAsset(
                    asset_id=uuid4(),
                    kind="image",
                    uri=f"file://{img_file}",
                    mime_type="image/png",
                    width_px=64,
                    height_px=48,
                    prompt="hero",
                    provider="openrouter/google/gemini-nano-banana-3",
                    cost_usd=0.025,
                    attached_tweet_index=0,
                )
            ],
            avg_clip_similarity=0.9,
            style_consistency_passed=True,
            trace=TraceMetadata.unset(),
        )
        req = PublishRequest(
            platform="x",
            draft=draft,
            visuals=visuals,
            safety=safety,
            idempotency_key="k-live-1",
            dry_run=False,
        )

        created_calls: list[dict[str, Any]] = []
        return_empty_id = False

        def _handler(request: httpx.Request) -> httpx.Response:
            if str(request.url).endswith("/2/media/upload"):
                return httpx.Response(200, json={"data": {"id": "98765"}})
            if str(request.url).endswith("/2/tweets"):
                payload = json.loads(request.content.decode("utf-8"))
                created_calls.append(payload)
                if return_empty_id:
                    return httpx.Response(201, json={"data": {}})
                return httpx.Response(201, json={"data": {"id": f"tw-{len(created_calls)}"}})
            raise AssertionError(f"Unexpected URL: {request.url}")

        async with httpx.AsyncClient(transport=httpx.MockTransport(_handler)) as client:
            pub = XPublisher(
                api_key="ak",  # pragma: allowlist secret
                api_secret="as",  # noqa: S106  # pragma: allowlist secret
                access_token="at",  # noqa: S106
                access_token_secret="ats",  # noqa: S106  # pragma: allowlist secret
                http_client=client,
            )
            res = await pub._post_via_x_api_v2(req)
            assert res["tweet_id"] == "tw-1"
            assert res["tweet_ids"] == ["tw-1", "tw-2"]
            assert created_calls[0]["media"] == {"media_ids": ["98765"]}
            assert created_calls[1]["reply"] == {"in_reply_to_tweet_id": "tw-1"}

            # Missing tweet id raises RuntimeError
            return_empty_id = True
            with pytest.raises(RuntimeError, match="returned no tweet id"):
                await pub._post_via_x_api_v2(req)


# ---------------------------------------------------------------------------
# Section: Resilience layer coverage
# ---------------------------------------------------------------------------


class TestResilienceCoverage:
    """Cover missing config defaults, half-open transitions, non-retryable errors, and helper."""

    def test_load_resilience_config_missing_file_uses_defaults(self, tmp_path: Path) -> None:
        retry, cb = load_resilience_config(tmp_path / "does-not-exist.yaml")
        assert retry.max_attempts == 3
        assert cb.failure_threshold == 5

    @pytest.mark.asyncio
    async def test_non_retryable_pred17ator_error_and_half_open_lifecycle(self) -> None:
        non_retry_err = Pred17atorError(
            ErrorEnvelope(
                code="tool.bad_input",
                message="nope",
                severity="medium",
                retryable=False,
                occurred_at=datetime.now(UTC),
            )
        )
        res = Resilient(
            RetryPolicy(max_attempts=3, initial_delay_ms=1, max_delay_ms=2),
            CircuitBreakerConfig(
                failure_threshold=1,
                recovery_timeout_ms=10,
                half_open_max_calls=1,
            ),
            node_name="visual",
        )
        assert res._is_retryable(CircuitOpenError("visual")) is False
        assert res._is_retryable(non_retry_err) is False

        calls = 0

        async def _always_fail() -> str:
            nonlocal calls
            calls += 1
            raise non_retry_err

        wrapped_fail = res.wrap(_always_fail)
        with pytest.raises(Pred17atorError):
            await wrapped_fail()
        # Non-retryable error must NOT retry (calls == 1) and must trip circuit (threshold=1)
        assert calls == 1
        assert res.state == "open"

        # Advance monotonic clock past recovery_timeout_ms -> transitions to half_open
        res._state.opened_at -= 1.0
        await res._check_circuit()
        assert res.state == "half_open"
        # Second concurrent call in half_open exceeds half_open_max_calls=1 -> CircuitOpenError
        with pytest.raises(CircuitOpenError):
            await res._check_circuit()

        # Reset half_open_calls and succeed -> closes circuit cleanly
        res._state.half_open_calls = 0

        async def _succeed() -> str:
            return "recovered"

        assert await res.wrap(_succeed)() == "recovered"
        assert res.state == "closed"

        # make_resilient_node convenience helper + zero-attempt defensive return None
        node = make_resilient_node(
            _succeed,
            node_name="helper",
            retry_policy=RetryPolicy(max_attempts=0),
        )
        assert await node() is None

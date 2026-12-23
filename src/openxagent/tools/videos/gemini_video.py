"""Direct Google Gemini API Video Generation adapter — Gemini Omni 1.2 Flash.

Generates real MP4 videos with native synchronized audio via Google's
Interactions API:
``POST https://generativelanguage.googleapis.com/v1beta/interactions``
(``background: true``) -> poll ``GET .../interactions/{id}`` until
``completed`` / ``succeeded`` -> download output URI with ``x-goog-api-key``
(or decode inline base64 MP4) and persist to disk.
"""

from __future__ import annotations

import asyncio
import base64
from datetime import UTC, datetime
from pathlib import Path
import time
from typing import Any, ClassVar
from urllib.parse import urlparse
from uuid import uuid4

import httpx
import structlog

from openxagent.models.activity import emit_activity
from openxagent.models.base import CostBreakdown
from openxagent.models.errors import (
    BudgetExceededError,
    CredentialsMissingError,
    ErrorEnvelope,
)
from openxagent.models.tools import ImageGenInput, ImageGenOutput, ToolEnvelope, VideoGenInput
from openxagent.models.visual import VisualAsset
from openxagent.settings import resolve_gemini_api_key
from openxagent.tools._url_safety import validate_egress_url
from openxagent.tools.videos.openrouter_video import (
    _DEFAULT_FPS,
    _RESOLUTION_DIMS,
    OMNI_PER_SECOND_USD,
    _compose_video_prompt,
    _normalize_resolution,
    _resample_video_fps,
    _save_mp4,
)

logger = structlog.get_logger(__name__)

DEFAULT_GEMINI_VIDEO_MODEL = "gemini-omni-1.2-flash"
DEFAULT_GEMINI_BASE_URL = "https://generativelanguage.googleapis.com/v1beta"
_DEFAULT_OUTPUT_DIR = Path("data/drafts/videos")
_DEFAULT_DURATION_S = 4
_DEFAULT_RESOLUTION = "720p"
_HTTP_4XX_MIN = 400
_HTTP_5XX_MIN = 500


def _strip_google_prefix(model: str) -> str:
    bare = model.strip()
    for prefix in ("openrouter/", "gemini/", "google/", "models/"):
        bare = bare.removeprefix(prefix)
    return bare or DEFAULT_GEMINI_VIDEO_MODEL


def _is_trusted_gemini_download_url(uri: str, base_url: str) -> bool:
    """Return True iff *uri* uses HTTPS and targets Gemini's exact API host."""
    parsed_uri = urlparse(uri)
    if parsed_uri.scheme.lower() != "https" or not parsed_uri.netloc:
        return False
    allowed_netlocs = {"generativelanguage.googleapis.com"}
    parsed_base = urlparse(base_url)
    if parsed_base.scheme.lower() == "https" and parsed_base.netloc:
        allowed_netlocs.add(parsed_base.netloc.lower())
    return parsed_uri.netloc.lower() in allowed_netlocs


def _build_poll_url(base_url: str, interaction_id: str) -> str:
    cleaned = interaction_id.strip().lstrip("/")
    if cleaned.startswith("interactions/"):
        return f"{base_url.rstrip('/')}/{cleaned}"
    return f"{base_url.rstrip('/')}/interactions/{cleaned}"


def _extract_video_from_items(items: object) -> tuple[str | None, bytes | None]:
    """Scan a list of output/content dicts for a video URI or inline base64 payload."""
    if not isinstance(items, list):
        return None, None
    for item in items:
        if not isinstance(item, dict):
            continue
        is_video = item.get("type") == "video" or str(item.get("mime_type", "")).startswith(
            "video/"
        )
        if not is_video:
            continue
        uri = item.get("uri") or item.get("url") or item.get("file_uri")
        if isinstance(uri, str) and uri.strip():
            return uri.strip(), None
        b64 = item.get("data")
        if isinstance(b64, str) and b64.strip():
            return None, base64.b64decode(b64.strip())
    return None, None


def _extract_video_source(payload: dict[str, Any]) -> tuple[str | None, bytes | None]:
    """Locate ``(uri, inline_bytes)`` from Gemini Interactions API response."""
    output_video = payload.get("output_video")
    if isinstance(output_video, dict):
        uri, data = _extract_video_from_items([{**output_video, "type": "video"}])
        if uri is not None or data is not None:
            return uri, data

    uri, data = _extract_video_from_items(payload.get("outputs"))
    if uri is not None or data is not None:
        return uri, data

    steps = payload.get("steps")
    if isinstance(steps, list):
        for step in steps:
            if not isinstance(step, dict):
                continue
            uri, data = _extract_video_from_items(step.get("content"))
            if uri is not None or data is not None:
                return uri, data

    return None, None


class GeminiVideoAdapter:
    """Direct Google Gemini API video adapter (Gemini Omni 1.2 Flash).

    Implements ``Tool[ImageGenInput, ImageGenOutput]`` and exposes
    ``generate_video()`` mirroring ``OpenRouterVideoAdapter``.
    """

    name: ClassVar[str] = "gemini.video"
    version: ClassVar[str] = "1.0"
    input_model: ClassVar[type[ImageGenInput]] = ImageGenInput
    output_model: ClassVar[type[ImageGenOutput]] = ImageGenOutput
    is_idempotent: ClassVar[bool] = True
    idempotency_key_template: ClassVar[str] = "{thread_id}:gemini.video:{iteration}"

    def __init__(
        self,
        *,
        api_key: str | None = None,
        model: str = DEFAULT_GEMINI_VIDEO_MODEL,
        base_url: str = DEFAULT_GEMINI_BASE_URL,
        cost_tracker: Any | None = None,  # noqa: ANN401
        thread_id: str | None = None,
        output_dir: Path | str = _DEFAULT_OUTPUT_DIR,
        client: httpx.AsyncClient | None = None,
        poll_interval_s: float = 3.0,
        poll_timeout_s: float = 300.0,
    ) -> None:
        """Initialise the Direct Gemini Interactions API video adapter."""
        self._api_key = api_key
        self._model = _strip_google_prefix(model)
        self._base_url = base_url.rstrip("/")
        self._cost_tracker = cost_tracker
        self._thread_id = thread_id
        self._output_dir = Path(output_dir)
        self._client = client
        self._poll_interval_s = poll_interval_s
        self._poll_timeout_s = poll_timeout_s

    def _resolve_api_key(self) -> str:
        """Return configured Gemini API key or raise CredentialsMissingError."""
        key = resolve_gemini_api_key(explicit=self._api_key)
        if key:
            return key
        raise CredentialsMissingError(
            ErrorEnvelope(
                code="tool.video.auth_failed",
                message="GEMINI_API_KEY is not configured for direct Gemini video generation",
                severity="high",
                retryable=False,
                occurred_at=datetime.now(UTC),
            )
        )

    def _check_preflight_budget(self, thread_id: str, estimated_usd: float) -> None:
        if self._cost_tracker is None:
            return
        try:
            self._cost_tracker.check_budget(thread_id, estimated_usd=estimated_usd)
        except TypeError:
            self._cost_tracker.check_budget(thread_id)

    def _record_cost(self, thread_id: str, cost_usd: float, latency_ms: int) -> None:
        if self._cost_tracker is None:
            return
        try:
            self._cost_tracker.record_call(
                thread_id=thread_id,
                agent="visual_artist",
                cost_usd=cost_usd,
                model=f"gemini/{self._model}",
                modality="video",
                latency_ms=latency_ms,
                status="ok",
            )
        except TypeError:
            self._cost_tracker.record_call(
                thread_id=thread_id,
                agent="visual_artist",
                cost_usd=cost_usd,
            )

    async def _submit_interaction(
        self,
        client: httpx.AsyncClient,
        body: dict[str, Any],
        headers: dict[str, str],
    ) -> dict[str, Any]:
        """Submit ``POST /v1beta/interactions``, retrying stateless if project storage is off."""
        submit_resp = await client.post(
            f"{self._base_url}/interactions",
            json=body,
            headers=headers,
        )
        if (
            submit_resp.status_code == _HTTP_4XX_MIN
            and "storage is off" in submit_resp.text.lower()
        ):
            # Google AI Studio projects with Interactions storage disabled reject
            # background=true; retry stateless synchronous mode (store=false).
            logger.warning(
                "gemini_video_storage_off_stateless_retry",
                model=self._model,
            )
            stateless_fmt = {
                k: v for k, v in dict(body["response_format"]).items() if k != "delivery"
            }
            stateless_body: dict[str, Any] = {
                **body,
                "background": False,
                "store": False,
                "response_format": stateless_fmt,
            }
            submit_resp = await client.post(
                f"{self._base_url}/interactions",
                json=stateless_body,
                headers=headers,
            )
        submit_resp.raise_for_status()
        payload: dict[str, Any] = submit_resp.json()
        return payload

    async def _resolve_mp4_bytes(
        self,
        client: httpx.AsyncClient,
        job: dict[str, Any],
        headers: dict[str, str],
        api_key: str,
        *,
        started_at: float | None = None,
    ) -> bytes:
        """Poll if needed and return raw MP4 bytes from inline data or download URI."""
        status = str(job.get("status", "")).lower()
        uri, inline_bytes = _extract_video_source(job)
        if (
            uri is None
            and inline_bytes is None
            and status not in {"completed", "complete", "succeeded"}
        ):
            interaction_id = str(job.get("id") or "")
            if not interaction_id:
                msg = f"Gemini Interactions response missing 'id': {job}"
                raise RuntimeError(msg)
            job = await self._poll_until_done(
                client,
                interaction_id,
                headers,
                started_at=started_at,
            )
            uri, inline_bytes = _extract_video_source(job)

        if inline_bytes is not None:
            return inline_bytes
        if uri is not None:
            safe_uri = await asyncio.to_thread(validate_egress_url, uri)
            dl_headers = (
                {"x-goog-api-key": api_key}
                if _is_trusted_gemini_download_url(safe_uri, self._base_url)
                else {}
            )
            dl_resp = await client.get(safe_uri, headers=dl_headers, follow_redirects=False)
            dl_resp.raise_for_status()
            return dl_resp.content
        msg = f"Gemini Interactions job completed without video URI or data: {job}"
        raise RuntimeError(msg)

    async def generate_video(
        self,
        prompt: str,
        *,
        duration_s: int = _DEFAULT_DURATION_S,
        resolution: str = _DEFAULT_RESOLUTION,
        aspect_ratio: str = "16:9",
        generate_audio: bool | None = None,
        audio_prompt: str | None = None,
        fps: int = _DEFAULT_FPS,
        camera_motion: str | None = None,
        negative_prompt: str | None = None,
        seed: int | None = None,  # noqa: ARG002
        person_generation: str | None = None,  # noqa: ARG002
        style_keywords: list[str] | None = None,
        thread_id: str | None = None,
    ) -> VisualAsset:
        """Submit, poll, download, and persist an MP4 clip via Gemini Interactions API."""
        tid = thread_id or self._thread_id or "default"
        norm_res = _normalize_resolution(resolution)
        if norm_res not in {"360p", "720p", "1080p", "4K"}:
            norm_res = _DEFAULT_RESOLUTION
        norm_aspect = aspect_ratio if aspect_ratio in {"16:9", "9:16"} else "16:9"
        max_dur = 10 if "1.1" in self._model else 15
        dur_int = max(3, min(max_dur, int(duration_s)))
        rate = OMNI_PER_SECOND_USD.get(norm_res, OMNI_PER_SECOND_USD["720p"])
        estimated_usd = round(dur_int * rate, 6)

        # Iron-clad pre-flight budget guard BEFORE touching the network.
        self._check_preflight_budget(tid, estimated_usd)
        api_key = self._resolve_api_key()

        effective_prompt = _compose_video_prompt(
            prompt,
            camera_motion=camera_motion,
            audio_prompt=audio_prompt,
            negative_prompt=negative_prompt,
            suppress_audio_via_prompt=(generate_audio is False),
            inject_negative_prompt=True,
        )
        headers = {
            "x-goog-api-key": api_key,
            "Content-Type": "application/json",
        }
        api_res = "4k" if norm_res == "4K" else norm_res
        body: dict[str, Any] = {
            "model": self._model,
            "background": True,
            "input": [{"type": "text", "text": effective_prompt}],
            "response_format": {
                "type": "video",
                "aspect_ratio": norm_aspect,
                "resolution": api_res,
                "duration": f"{dur_int}s",
                "delivery": "uri",
            },
            "generation_config": {
                "video_config": {
                    "task": "text_to_video",
                }
            },
        }

        t0 = time.monotonic()
        emit_activity(
            "tool_call",
            f"Generating video (gemini/{self._model})",
            detail=f"{dur_int}s · {norm_res} · {norm_aspect}",
            meta={
                "tool": self.name,
                "model": f"gemini/{self._model}",
                "duration_s": dur_int,
                "resolution": norm_res,
                "aspect_ratio": norm_aspect,
            },
        )
        owns_client = self._client is None
        client = self._client or httpx.AsyncClient(timeout=httpx.Timeout(self._poll_timeout_s))
        try:
            job = await self._submit_interaction(client, body, headers)
            mp4_bytes = await self._resolve_mp4_bytes(
                client,
                job,
                headers,
                api_key,
                started_at=t0,
            )
        except Exception as exc:
            emit_activity(
                "tool_result",
                f"Video generation failed (gemini/{self._model})",
                detail=str(exc)[:180],
                meta={
                    "tool": self.name,
                    "model": f"gemini/{self._model}",
                    "ok": False,
                    "latency_ms": int((time.monotonic() - t0) * 1000),
                },
            )
            raise
        finally:
            if owns_client:
                await client.aclose()

        latency_ms = int((time.monotonic() - t0) * 1000)
        asset_id = uuid4()
        filepath = await asyncio.to_thread(_save_mp4, mp4_bytes, self._output_dir, str(asset_id))
        actual_fps = (
            await asyncio.to_thread(_resample_video_fps, filepath, fps)
            if fps != _DEFAULT_FPS
            else _DEFAULT_FPS
        )

        self._record_cost(tid, estimated_usd, latency_ms)

        width, height = _RESOLUTION_DIMS.get((norm_res, norm_aspect), (1280, 720))

        emit_activity(
            "tool_result",
            f"Generated video ({dur_int}s {norm_res}, {width}x{height})",
            detail=f"gemini/{self._model} · {latency_ms}ms · ${estimated_usd:.4f}",
            meta={
                "tool": self.name,
                "model": f"gemini/{self._model}",
                "width_px": width,
                "height_px": height,
                "duration_s": float(dur_int),
                "resolution": norm_res,
                "aspect_ratio": norm_aspect,
                "fps": actual_fps,
                "has_audio": True,
                "cost_usd": estimated_usd,
                "latency_ms": latency_ms,
            },
        )

        logger.info(
            "gemini_video_generated",
            model=self._model,
            file=str(filepath),
            duration_s=dur_int,
            resolution=norm_res,
            fps=actual_fps,
            cost_usd=estimated_usd,
            latency_ms=latency_ms,
        )

        return VisualAsset(
            asset_id=asset_id,
            kind="video",
            uri=f"file://{filepath.resolve()}",
            mime_type="video/mp4",
            width_px=width,
            height_px=height,
            duration_s=float(dur_int),
            prompt=prompt,
            reference_image_ids=[],
            style_keywords=list(style_keywords or []),
            clip_similarity=1.0,
            provider=f"gemini/{self._model}",
            cost_usd=estimated_usd,
            resolution=norm_res,
            aspect_ratio=norm_aspect,
            fps=actual_fps,
            has_audio=True,
            output_format="mp4",
        )

    async def _poll_until_done(
        self,
        client: httpx.AsyncClient,
        interaction_id: str,
        headers: dict[str, str],
        *,
        started_at: float | None = None,
    ) -> dict[str, Any]:
        """Poll ``GET /v1beta/interactions/{id}`` until completed, failed, or timed out."""
        poll_start = started_at if started_at is not None else time.monotonic()
        deadline = time.monotonic() + self._poll_timeout_s
        poll_url = _build_poll_url(self._base_url, interaction_id)
        poll_iter = 0

        while True:
            poll_resp = await client.get(poll_url, headers=headers)
            poll_resp.raise_for_status()
            job: dict[str, Any] = poll_resp.json()
            status = str(job.get("status", "")).lower()

            if status in {"completed", "complete", "succeeded"}:
                return job
            if status in {"failed", "error", "cancelled", "canceled", "incomplete"}:
                detail = job.get("error") or job.get("message") or status
                msg = f"Gemini video interaction {interaction_id} failed: {detail}"
                raise RuntimeError(msg)

            poll_iter += 1
            elapsed_s = int(max(0.0, time.monotonic() - poll_start))
            display_status = status or "processing"
            emit_activity(
                "tool_progress",
                f"Rendering video... {elapsed_s}s elapsed (status: {display_status})",
                detail=f"Interaction {interaction_id[:24]} · poll #{poll_iter}",
                meta={
                    "tool": self.name,
                    "interaction_id": interaction_id,
                    "status": display_status,
                    "elapsed_s": elapsed_s,
                    "poll_iteration": poll_iter,
                },
            )

            remaining = deadline - time.monotonic()
            if remaining <= 0.0:
                msg = (
                    f"Gemini video interaction {interaction_id} timed out after "
                    f"{self._poll_timeout_s:.1f}s (last status={status!r})"
                )
                raise TimeoutError(msg)

            await asyncio.sleep(min(self._poll_interval_s, remaining))

    async def __call__(
        self,
        payload: ImageGenInput | VideoGenInput,
        *,
        idempotency_key: str,
    ) -> ToolEnvelope[ImageGenOutput]:
        """Execute video generation following the universal Tool protocol."""
        t0 = time.monotonic()
        tid = self._thread_id or idempotency_key.split(":", 1)[0] or "default"
        dur = int(payload.duration_s) if payload.duration_s is not None else _DEFAULT_DURATION_S
        res = _normalize_resolution(payload.resolution)

        try:
            asset = await self.generate_video(
                payload.prompt,
                duration_s=dur,
                resolution=res,
                aspect_ratio=payload.aspect_ratio,
                generate_audio=payload.generate_audio,
                audio_prompt=payload.audio_prompt,
                fps=payload.fps,
                camera_motion=payload.camera_motion,
                negative_prompt=payload.negative_prompt,
                seed=payload.seed,
                person_generation=payload.person_generation,
                style_keywords=payload.style_keywords,
                thread_id=tid,
            )
        except BudgetExceededError:
            raise
        except CredentialsMissingError as exc:
            logger.warning("gemini_video_credentials_missing", error=str(exc))
            return ToolEnvelope[ImageGenOutput](
                ok=False,
                error=exc.envelope,
                cost=CostBreakdown(llm_usd=0.0, media_usd=0.0, total_usd=0.0),
                latency_ms=int((time.monotonic() - t0) * 1000),
                idempotency_key=idempotency_key,
                tool_name=self.name,
                tool_version=self.version,
            )
        except Exception as exc:
            retryable = True
            code = "tool.gemini.video_failed"
            if isinstance(exc, TimeoutError):
                code = "tool.gemini.video_timeout"
            elif isinstance(exc, httpx.HTTPStatusError):
                status = exc.response.status_code
                retryable = status >= _HTTP_5XX_MIN or status == 429  # noqa: PLR2004
                if _HTTP_4XX_MIN <= status < _HTTP_5XX_MIN and status != 429:  # noqa: PLR2004
                    retryable = False
            logger.warning("gemini_video_failed", error=str(exc), code=code)
            return ToolEnvelope[ImageGenOutput](
                ok=False,
                error=ErrorEnvelope(
                    code=code,
                    message=str(exc)[:500],
                    severity="medium",
                    retryable=retryable,
                    occurred_at=datetime.now(UTC),
                ),
                cost=CostBreakdown(llm_usd=0.0, media_usd=0.0, total_usd=0.0),
                latency_ms=int((time.monotonic() - t0) * 1000),
                idempotency_key=idempotency_key,
                tool_name=self.name,
                tool_version=self.version,
            )

        latency_ms = int((time.monotonic() - t0) * 1000)
        return ToolEnvelope[ImageGenOutput](
            ok=True,
            value=ImageGenOutput(asset=asset),
            cost=CostBreakdown(
                llm_usd=0.0,
                media_usd=asset.cost_usd,
                total_usd=asset.cost_usd,
                model_id=self._model,
            ),
            latency_ms=latency_ms,
            idempotency_key=idempotency_key,
            tool_name=self.name,
            tool_version=self.version,
        )

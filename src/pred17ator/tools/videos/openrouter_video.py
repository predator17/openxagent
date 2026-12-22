"""OpenRouter Video Generation adapter — Google Gemini Omni 1.2 Flash.

Generates real MP4 videos with native synchronized audio via OpenRouter's
asynchronous video API: ``POST /api/v1/videos`` -> poll
``GET /api/v1/videos/{id}`` until ``completed`` / ``failed`` -> download MP4
to disk.

Defaults to ``google/gemini-omni-1.2-flash`` (``duration=4``,
``resolution="720p"``, ``aspect_ratio="16:9"``, ~$0.278 with native audio),
supports ``360p`` / ``720p`` / ``1080p`` / ``4K`` and ``3..15s``, omits
``generate_audio`` for Omni models (native audio is always on), enforces
iron-clad pre-flight budget checks, and records actual spend into
``CostTracker``.

References:
    - OpenRouter Videos API: ``POST https://openrouter.ai/api/v1/videos``
    - PRD US-03 (Visual Artist)
"""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime
import math
import os
from pathlib import Path
import time
from typing import Any, ClassVar
from uuid import uuid4

import httpx
import structlog

from pred17ator.models.activity import emit_activity
from pred17ator.models.base import CostBreakdown
from pred17ator.models.errors import (
    BudgetExceededError,
    CredentialsMissingError,
    ErrorEnvelope,
)
from pred17ator.models.tools import ImageGenInput, ImageGenOutput, ToolEnvelope
from pred17ator.models.visual import VisualAsset

logger = structlog.get_logger(__name__)

DEFAULT_VIDEO_MODEL = "google/gemini-omni-1.2-flash"
FALLBACK_VERTEX_VIDEO_MODEL = "google/veo-3.1-lite"
DEFAULT_OPENROUTER_BASE_URL = "https://openrouter.ai/api/v1"
_DEFAULT_OUTPUT_DIR = Path("drafts/videos")
_DEFAULT_DURATION_S = 4
_DEFAULT_RESOLUTION = "720p"
_HTTP_4XX_MIN = 400
_HTTP_5XX_MIN = 500
_MIN_MP4_BYTES = 16
_SUPPORTED_RESOLUTIONS = frozenset({"360p", "720p", "1080p", "4K"})

# Verified Google Gemini Omni 1.2 Flash per-second USD pricing (native audio included).
OMNI_PER_SECOND_USD: dict[str, float] = {
    "360p": 0.023172,
    "720p": 0.069504,
    "1080p": 0.104256,
    "4K": 0.208512,
}

# Verified Veo 3.1 Lite per-second USD pricing: (resolution, generate_audio) -> $/sec.
_VEO_PER_SECOND_USD: dict[tuple[str, bool], float] = {
    ("720p", False): 0.03,
    ("720p", True): 0.05,
    ("1080p", False): 0.05,
    ("1080p", True): 0.08,
}

_RESOLUTION_DIMS: dict[tuple[str, str], tuple[int, int]] = {
    ("360p", "16:9"): (640, 360),
    ("360p", "9:16"): (360, 640),
    ("720p", "16:9"): (1280, 720),
    ("720p", "9:16"): (720, 1280),
    ("1080p", "16:9"): (1920, 1080),
    ("1080p", "9:16"): (1080, 1920),
    ("4K", "16:9"): (3840, 2160),
    ("4K", "9:16"): (2160, 3840),
}


def _is_omni_model(model: str) -> bool:
    return "gemini-omni" in model.lower()


def _normalize_resolution(resolution: str) -> str:
    raw = resolution.strip()
    if raw.lower() == "4k":
        return "4K"
    return raw if raw in _SUPPORTED_RESOLUTIONS else _DEFAULT_RESOLUTION


def _estimate_video_cost_usd(
    duration_s: int,
    resolution: str,
    generate_audio: bool,
    *,
    model: str = DEFAULT_VIDEO_MODEL,
) -> float:
    """Compute video cost estimate from model, duration, resolution, and audio."""
    if _is_omni_model(model):
        rate = OMNI_PER_SECOND_USD.get(resolution, OMNI_PER_SECOND_USD["720p"])
        return round(duration_s * rate, 6)
    rate = _VEO_PER_SECOND_USD.get((resolution, generate_audio), 0.05)
    return round(duration_s * rate, 6)


def _extract_video_cost(data: dict[str, Any], fallback_usd: float) -> float:
    """Extract authoritative USD cost from OpenRouter video job payload."""
    for container in (data.get("usage"), data):
        if isinstance(container, dict):
            raw = container.get("cost")
            if (
                isinstance(raw, (int, float))
                and not isinstance(raw, bool)
                and math.isfinite(float(raw))
                and float(raw) >= 0.0
            ):
                return float(raw)
    return fallback_usd


def _extract_download_url(job: dict[str, Any], base_url: str, job_id: str) -> str:
    """Locate the MP4 download URL from a completed OpenRouter video job."""
    unsigned = job.get("unsigned_urls")
    if isinstance(unsigned, list) and unsigned and isinstance(unsigned[0], str):
        return unsigned[0]

    for key in ("video_url", "url", "download_url"):
        val = job.get(key)
        if isinstance(val, str) and val.strip():
            return val.strip()

    output = job.get("output")
    if isinstance(output, dict):
        for key in ("url", "video_url"):
            val = output.get(key)
            if isinstance(val, str) and val.strip():
                return val.strip()

    items = job.get("data")
    if isinstance(items, list) and items and isinstance(items[0], dict):
        val = items[0].get("url")
        if isinstance(val, str) and val.strip():
            return val.strip()

    return f"{base_url.rstrip('/')}/videos/{job_id}/content"


def _save_mp4(raw: bytes, output_dir: Path, asset_id: str) -> Path:
    """Verify non-empty video payload and write MP4 file to disk."""
    if len(raw) < _MIN_MP4_BYTES:
        msg = f"Downloaded video payload too small ({len(raw)} bytes)"
        raise ValueError(msg)
    output_dir.mkdir(parents=True, exist_ok=True)
    filepath = output_dir / f"{asset_id}.mp4"
    filepath.write_bytes(raw)
    return filepath


class OpenRouterVideoAdapter:
    """Real video generation adapter backed by OpenRouter Google Gemini Omni 1.2 Flash.

    Implements the universal ``Tool[ImageGenInput, ImageGenOutput]`` protocol
    and exposes ``generate_video()`` for direct Studio API regeneration calls.
    """

    name: ClassVar[str] = "openrouter.video"
    version: ClassVar[str] = "1.0"
    input_model: ClassVar[type[ImageGenInput]] = ImageGenInput
    output_model: ClassVar[type[ImageGenOutput]] = ImageGenOutput
    is_idempotent: ClassVar[bool] = True
    idempotency_key_template: ClassVar[str] = "{thread_id}:openrouter.video:{iteration}"

    def __init__(
        self,
        *,
        api_key: str | None = None,
        model: str = DEFAULT_VIDEO_MODEL,
        base_url: str = DEFAULT_OPENROUTER_BASE_URL,
        cost_tracker: Any | None = None,  # noqa: ANN401
        thread_id: str | None = None,
        output_dir: Path | str = _DEFAULT_OUTPUT_DIR,
        client: httpx.AsyncClient | None = None,
        poll_interval_s: float = 3.0,
        poll_timeout_s: float = 300.0,
        generate_audio: bool | None = None,
        fallback_model: str | None = FALLBACK_VERTEX_VIDEO_MODEL,
    ) -> None:
        """Initialise the OpenRouter video adapter."""
        self._api_key = api_key
        self._model = model
        self._base_url = base_url.rstrip("/")
        self._cost_tracker = cost_tracker
        self._thread_id = thread_id
        self._output_dir = Path(output_dir)
        self._client = client
        self._poll_interval_s = poll_interval_s
        self._poll_timeout_s = poll_timeout_s
        self._generate_audio = generate_audio
        self._fallback_model = fallback_model

    def _resolve_api_key(self) -> str:
        """Return configured OpenRouter API key or raise CredentialsMissingError."""
        key = (
            self._api_key
            or os.environ.get("PRED17_OPENROUTER_API_KEY", "").strip()  # noqa: TID251
            or os.environ.get("OPENROUTER_API_KEY", "").strip()  # noqa: TID251
        )
        if not key:
            raise CredentialsMissingError(
                ErrorEnvelope(
                    code="tool.publisher.auth_failed",
                    message="OPENROUTER_API_KEY is not configured for video generation",
                    severity="high",
                    retryable=False,
                    occurred_at=datetime.now(UTC),
                )
            )
        return key

    def _check_preflight_budget(self, thread_id: str, estimated_usd: float) -> None:
        """Enforce pre-flight budget check before submitting a paid video job."""
        if self._cost_tracker is None:
            return
        try:
            self._cost_tracker.check_budget(thread_id, estimated_usd=estimated_usd)
        except TypeError:
            self._cost_tracker.check_budget(thread_id)

    def _record_cost(
        self,
        thread_id: str,
        cost_usd: float,
        latency_ms: int,
        *,
        model: str | None = None,
    ) -> None:
        """Record video generation spend into ``cost_tracker``."""
        if self._cost_tracker is None:
            return
        recorded_model = model or self._model
        try:
            self._cost_tracker.record_call(
                thread_id=thread_id,
                agent="visual_artist",
                cost_usd=cost_usd,
                model=recorded_model,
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

    @staticmethod
    def _build_request_body(
        model: str,
        prompt: str,
        *,
        duration_s: int,
        resolution: str,
        aspect_ratio: str,
        generate_audio: bool | None,
    ) -> tuple[dict[str, Any], int, str, bool]:
        """Normalise parameters and construct the OpenRouter ``/videos`` JSON body."""
        is_omni = _is_omni_model(model)
        norm_res = _normalize_resolution(resolution)
        norm_aspect = aspect_ratio if aspect_ratio in {"16:9", "9:16"} else "16:9"
        if is_omni:
            max_dur = 10 if "1.1" in model else 15
            dur_int = max(3, min(max_dur, int(duration_s)))
            audio = True
        else:
            norm_res = norm_res if norm_res in {"720p", "1080p"} else _DEFAULT_RESOLUTION
            dur_int = 4 if duration_s <= 4 else (6 if duration_s <= 6 else 8)  # noqa: PLR2004
            audio = bool(generate_audio) if generate_audio is not None else False

        body: dict[str, Any] = {
            "model": model,
            "prompt": prompt,
            "duration": dur_int,
            "resolution": norm_res,
            "aspect_ratio": norm_aspect,
        }
        # Omni models always emit native audio and do NOT accept generate_audio toggle.
        if not is_omni:
            body["generate_audio"] = audio
        return body, dur_int, norm_res, audio

    async def _submit_and_download(
        self,
        client: httpx.AsyncClient,
        *,
        tid: str,
        active_model: str,
        body: dict[str, Any],
        prompt: str,
        duration_s: int,
        resolution: str,
        norm_aspect: str,
        effective_audio_pref: bool | None,
        dur_int: int,
        norm_res: str,
        estimated_usd: float,
        headers: dict[str, str],
        api_key: str,
        started_at: float,
    ) -> tuple[dict[str, Any], bytes, str, int, str, float]:
        """Submit video job (with Veo fallback), poll until done, and download MP4 bytes."""
        submit_resp = await client.post(
            f"{self._base_url}/videos",
            json=body,
            headers=headers,
        )
        if (
            submit_resp.status_code == _HTTP_4XX_MIN
            and _is_omni_model(active_model)
            and self._fallback_model
            and self._fallback_model != active_model
            and "storage is off" in submit_resp.text.lower()
        ):
            # OpenRouter's google-ai-studio upstream currently has Interactions storage
            # disabled; transparently fall back to Vertex-hosted Veo on OpenRouter.
            logger.warning(
                "openrouter_omni_upstream_storage_off_fallback",
                primary_model=active_model,
                fallback_model=self._fallback_model,
            )
            active_model = self._fallback_model
            body, dur_int, norm_res, audio = self._build_request_body(
                active_model,
                prompt,
                duration_s=duration_s,
                resolution=resolution,
                aspect_ratio=norm_aspect,
                generate_audio=effective_audio_pref,
            )
            estimated_usd = _estimate_video_cost_usd(
                dur_int,
                norm_res,
                audio,
                model=active_model,
            )
            self._check_preflight_budget(tid, estimated_usd)
            submit_resp = await client.post(
                f"{self._base_url}/videos",
                json=body,
                headers=headers,
            )
        submit_resp.raise_for_status()
        job: dict[str, Any] = submit_resp.json()

        job_id = str(job.get("id", ""))
        status = str(job.get("status", "")).lower()

        if status not in {"completed", "succeeded"}:
            if not job_id:
                msg = f"OpenRouter video response missing job 'id': {job}"
                raise RuntimeError(msg)
            job = await self._poll_until_done(
                client,
                job_id,
                headers,
                started_at=started_at,
            )

        download_url = _extract_download_url(job, self._base_url, job_id)
        dl_headers = (
            {"Authorization": f"Bearer {api_key}"} if self._base_url in download_url else {}
        )
        dl_resp = await client.get(download_url, headers=dl_headers)
        dl_resp.raise_for_status()
        return job, dl_resp.content, active_model, dur_int, norm_res, estimated_usd

    async def generate_video(
        self,
        prompt: str,
        *,
        duration_s: int = _DEFAULT_DURATION_S,
        resolution: str = _DEFAULT_RESOLUTION,
        aspect_ratio: str = "16:9",
        generate_audio: bool | None = None,
        style_keywords: list[str] | None = None,
        thread_id: str | None = None,
    ) -> VisualAsset:
        """Submit, poll, download, and persist an MP4 clip via OpenRouter.

        Raises:
            BudgetExceededError: If campaign or global cap would be breached.
            CredentialsMissingError: If ``OPENROUTER_API_KEY`` is missing.
            TimeoutError: If polling exceeds ``poll_timeout_s``.
            RuntimeError: If the provider reports job failure.
        """
        tid = thread_id or self._thread_id or "default"
        norm_aspect = aspect_ratio if aspect_ratio in {"16:9", "9:16"} else "16:9"
        active_model = self._model
        effective_audio_pref = self._generate_audio if generate_audio is None else generate_audio
        body, dur_int, norm_res, audio = self._build_request_body(
            active_model,
            prompt,
            duration_s=duration_s,
            resolution=resolution,
            aspect_ratio=norm_aspect,
            generate_audio=effective_audio_pref,
        )
        estimated_usd = _estimate_video_cost_usd(
            dur_int,
            norm_res,
            audio,
            model=active_model,
        )

        # Iron-clad pre-flight budget guard BEFORE touching the network.
        self._check_preflight_budget(tid, estimated_usd)
        api_key = self._resolve_api_key()

        headers = {
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
            "HTTP-Referer": "https://pred17ator.local",
            "X-Title": "pred17ator",
        }

        t0 = time.monotonic()
        emit_activity(
            "tool_call",
            f"Generating video ({active_model})",
            detail=f"{dur_int}s · {norm_res} · {norm_aspect}",
            meta={
                "tool": self.name,
                "model": active_model,
                "duration_s": dur_int,
                "resolution": norm_res,
                "aspect_ratio": norm_aspect,
            },
        )
        owns_client = self._client is None
        client = self._client or httpx.AsyncClient(timeout=httpx.Timeout(60.0))
        try:
            (
                job,
                mp4_bytes,
                active_model,
                dur_int,
                norm_res,
                estimated_usd,
            ) = await self._submit_and_download(
                client,
                tid=tid,
                active_model=active_model,
                body=body,
                prompt=prompt,
                duration_s=duration_s,
                resolution=resolution,
                norm_aspect=norm_aspect,
                effective_audio_pref=effective_audio_pref,
                dur_int=dur_int,
                norm_res=norm_res,
                estimated_usd=estimated_usd,
                headers=headers,
                api_key=api_key,
                started_at=t0,
            )
        except Exception as exc:
            emit_activity(
                "tool_result",
                f"Video generation failed ({active_model})",
                detail=str(exc)[:180],
                meta={
                    "tool": self.name,
                    "model": active_model,
                    "ok": False,
                    "latency_ms": int((time.monotonic() - t0) * 1000),
                },
            )
            raise
        finally:
            if owns_client:
                await client.aclose()

        latency_ms = int((time.monotonic() - t0) * 1000)
        cost_usd = _extract_video_cost(job, estimated_usd)

        asset_id = uuid4()
        filepath = await asyncio.to_thread(_save_mp4, mp4_bytes, self._output_dir, str(asset_id))

        # Record cost (raises BudgetExceededError if this job pushed spend over cap).
        self._record_cost(tid, cost_usd, latency_ms, model=active_model)

        width, height = _RESOLUTION_DIMS.get((norm_res, norm_aspect), (1280, 720))

        emit_activity(
            "tool_result",
            f"Generated video ({dur_int}s {norm_res}, {width}x{height})",
            detail=f"{active_model} · {latency_ms}ms · ${cost_usd:.4f}",
            meta={
                "tool": self.name,
                "model": active_model,
                "width_px": width,
                "height_px": height,
                "duration_s": float(dur_int),
                "resolution": norm_res,
                "cost_usd": cost_usd,
                "latency_ms": latency_ms,
            },
        )

        logger.info(
            "openrouter_video_generated",
            model=active_model,
            file=str(filepath),
            duration_s=dur_int,
            resolution=norm_res,
            cost_usd=cost_usd,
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
            provider=f"openrouter/{active_model}",
            cost_usd=cost_usd,
        )

    async def _poll_until_done(
        self,
        client: httpx.AsyncClient,
        job_id: str,
        headers: dict[str, str],
        *,
        started_at: float | None = None,
    ) -> dict[str, Any]:
        """Poll ``GET /api/v1/videos/{job_id}`` until completed, failed, or timed out."""
        poll_start = started_at if started_at is not None else time.monotonic()
        deadline = time.monotonic() + self._poll_timeout_s
        poll_url = f"{self._base_url}/videos/{job_id}"
        poll_iter = 0

        while True:
            poll_resp = await client.get(poll_url, headers=headers)
            poll_resp.raise_for_status()
            job: dict[str, Any] = poll_resp.json()
            status = str(job.get("status", "")).lower()

            if status in {"completed", "succeeded"}:
                return job
            if status in {"failed", "error", "cancelled"}:
                detail = job.get("error") or job.get("message") or status
                msg = f"OpenRouter video job {job_id} failed: {detail}"
                raise RuntimeError(msg)

            poll_iter += 1
            elapsed_s = int(max(0.0, time.monotonic() - poll_start))
            display_status = status or "processing"
            emit_activity(
                "tool_progress",
                f"Rendering video... {elapsed_s}s elapsed (status: {display_status})",
                detail=f"Job {job_id[:24]} · poll #{poll_iter}",
                meta={
                    "tool": self.name,
                    "job_id": job_id,
                    "status": display_status,
                    "elapsed_s": elapsed_s,
                    "poll_iteration": poll_iter,
                },
            )

            remaining = deadline - time.monotonic()
            if remaining <= 0.0:
                msg = (
                    f"OpenRouter video job {job_id} timed out after "
                    f"{self._poll_timeout_s:.1f}s (last status={status!r})"
                )
                raise TimeoutError(msg)

            await asyncio.sleep(min(self._poll_interval_s, remaining))

    async def __call__(
        self,
        payload: ImageGenInput,
        *,
        idempotency_key: str,
    ) -> ToolEnvelope[ImageGenOutput]:
        """Execute video generation following the universal Tool protocol.

        ``BudgetExceededError`` is NEVER swallowed.
        """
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
                style_keywords=payload.style_keywords,
                thread_id=tid,
            )
        except BudgetExceededError:
            raise
        except CredentialsMissingError as exc:
            logger.warning("openrouter_video_credentials_missing", error=str(exc))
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
            code = "tool.openrouter.video_failed"
            if isinstance(exc, TimeoutError):
                code = "tool.openrouter.video_timeout"
            elif isinstance(exc, httpx.HTTPStatusError):
                status = exc.response.status_code
                retryable = status >= _HTTP_5XX_MIN or status == 429  # noqa: PLR2004
                if _HTTP_4XX_MIN <= status < _HTTP_5XX_MIN and status != 429:  # noqa: PLR2004
                    retryable = False
            logger.warning("openrouter_video_failed", error=str(exc), code=code)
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

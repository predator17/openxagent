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
from contextlib import suppress
from datetime import UTC, datetime
import math
from pathlib import Path
import shutil
import subprocess  # nosec B404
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
from openxagent.settings import resolve_openrouter_api_key
from openxagent.tools._url_safety import validate_egress_url

logger = structlog.get_logger(__name__)

DEFAULT_VIDEO_MODEL = "google/gemini-omni-1.2-flash"
FALLBACK_VERTEX_VIDEO_MODEL = "google/veo-3.1-lite"
DEFAULT_OPENROUTER_BASE_URL = "https://openrouter.ai/api/v1"
_DEFAULT_OUTPUT_DIR = Path("data/drafts/videos")
_DEFAULT_DURATION_S = 4
_DEFAULT_RESOLUTION = "720p"
_DEFAULT_FPS = 24
_HTTP_4XX_MIN = 400
_HTTP_5XX_MIN = 500
_MIN_MP4_BYTES = 16
_SUPPORTED_RESOLUTIONS = frozenset({"360p", "480p", "720p", "1080p", "4K"})
_EXTENDED_ASPECT_RATIOS = frozenset({"16:9", "9:16", "1:1", "4:3", "3:4", "21:9"})

# Verified Google Gemini Omni 1.2 Flash per-second USD pricing (native audio included).
OMNI_PER_SECOND_USD: dict[str, float] = {
    "360p": 0.023172,
    "480p": 0.040000,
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
    ("4K", False): 0.12,
    ("4K", True): 0.18,
}

_RESOLUTION_DIMS: dict[tuple[str, str], tuple[int, int]] = {
    ("360p", "16:9"): (640, 360),
    ("360p", "9:16"): (360, 640),
    ("360p", "1:1"): (480, 480),
    ("360p", "4:3"): (480, 360),
    ("360p", "3:4"): (360, 480),
    ("360p", "21:9"): (840, 360),
    ("480p", "16:9"): (854, 480),
    ("480p", "9:16"): (480, 854),
    ("480p", "1:1"): (480, 480),
    ("480p", "4:3"): (640, 480),
    ("480p", "3:4"): (480, 640),
    ("480p", "21:9"): (1120, 480),
    ("720p", "16:9"): (1280, 720),
    ("720p", "9:16"): (720, 1280),
    ("720p", "1:1"): (720, 720),
    ("720p", "4:3"): (960, 720),
    ("720p", "3:4"): (720, 960),
    ("720p", "21:9"): (1680, 720),
    ("1080p", "16:9"): (1920, 1080),
    ("1080p", "9:16"): (1080, 1920),
    ("1080p", "1:1"): (1080, 1080),
    ("1080p", "4:3"): (1440, 1080),
    ("1080p", "3:4"): (1080, 1440),
    ("1080p", "21:9"): (2520, 1080),
    ("4K", "16:9"): (3840, 2160),
    ("4K", "9:16"): (2160, 3840),
    ("4K", "1:1"): (2160, 2160),
    ("4K", "4:3"): (2880, 2160),
    ("4K", "3:4"): (2160, 2880),
    ("4K", "21:9"): (5040, 2160),
}

_CAMERA_MOTION_PROMPTS: dict[str, str] = {
    "static": "Locked-off tripod static camera shot.",
    "slow_pan": "Smooth slow horizontal camera pan across the scene.",
    "dolly_in": "Cinematic slow dolly-in camera movement toward the subject.",
    "tracking": "Fluid tracking camera following the main subject.",
    "orbit": "Smooth orbital camera arc around the subject.",
    "handheld": "Subtle natural handheld documentary camera movement.",
}

_AUDIO_TOGGLE_MODEL_TOKENS: tuple[str, ...] = (
    "veo-3.1",
    "veo-3",
    "seedance",
    "happywan",
    "grok-imagine-video",
)


def _is_omni_model(model: str) -> bool:
    return "gemini-omni" in model.lower()


def _is_veo_model(model: str) -> bool:
    lower = model.lower()
    return "veo-3.1" in lower or "veo-3" in lower


def _supports_audio_toggle(model: str) -> bool:
    """Return True when *model* natively accepts boolean ``generate_audio``."""
    if _is_omni_model(model):
        return False
    lower = model.lower()
    return any(tok in lower for tok in _AUDIO_TOGGLE_MODEL_TOKENS)


def _compose_video_prompt(
    prompt: str,
    *,
    camera_motion: str | None = None,
    audio_prompt: str | None = None,
    negative_prompt: str | None = None,
    suppress_audio_via_prompt: bool = False,
    inject_negative_prompt: bool = True,
) -> str:
    """Append camera motion, audio direction, and negative prompt cues cleanly."""
    parts = [prompt.strip()]
    cam = (camera_motion or "").strip()
    if cam:
        parts.append(_CAMERA_MOTION_PROMPTS.get(cam.lower(), f"Camera motion: {cam}."))
    if suppress_audio_via_prompt:
        parts.append("Silent ambient atmosphere with no speech or music.")
    else:
        aud = (audio_prompt or "").strip()
        if aud:
            parts.append(f"Audio direction: {aud}.")
    neg = (negative_prompt or "").strip()
    if inject_negative_prompt and neg:
        parts.append(f"Avoid: {neg}.")
    return " ".join(p for p in parts if p)


def _resample_video_fps(filepath: Path, target_fps: int) -> int:
    """Optionally resample MP4 framerate with ``ffmpeg``; keeps original intact on failure."""
    if target_fps <= 0 or target_fps == _DEFAULT_FPS:
        return _DEFAULT_FPS
    ffmpeg_bin = shutil.which("ffmpeg")
    if not ffmpeg_bin:
        logger.debug("video_fps_resample_skipped_no_ffmpeg", target_fps=target_fps)
        return _DEFAULT_FPS
    tmp_path = filepath.with_name(f"{filepath.stem}_fps{target_fps}.mp4")
    cmd = [
        ffmpeg_bin,
        "-y",
        "-loglevel",
        "error",
        "-i",
        str(filepath),
        "-filter:v",
        f"fps={target_fps}",
        "-c:v",
        "libx264",
        "-pix_fmt",
        "yuv420p",
        "-c:a",
        "copy",
        str(tmp_path),
    ]
    try:
        res = subprocess.run(  # noqa: S603  # nosec B603
            cmd,
            capture_output=True,
            text=True,
            timeout=120,
            check=False,
        )
        if res.returncode == 0 and tmp_path.is_file() and tmp_path.stat().st_size >= _MIN_MP4_BYTES:
            tmp_path.replace(filepath)
            return target_fps
        logger.debug(
            "video_fps_resample_failed_keeping_original",
            target_fps=target_fps,
            returncode=res.returncode,
        )
    except Exception as exc:
        logger.debug("video_fps_resample_error", target_fps=target_fps, error=str(exc))
    finally:
        with suppress(OSError):
            if tmp_path.exists():
                tmp_path.unlink()
    return _DEFAULT_FPS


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


def _is_same_api_origin(download_url: str, base_url: str) -> bool:
    """Return True iff *download_url* shares HTTPS origin & base path with *base_url*."""
    parsed_dl = urlparse(download_url)
    parsed_base = urlparse(base_url)
    if parsed_dl.scheme.lower() != "https" or parsed_base.scheme.lower() != "https":
        return False
    if not parsed_dl.netloc or parsed_dl.netloc.lower() != parsed_base.netloc.lower():
        return False
    base_path = parsed_base.path.rstrip("/")
    if not base_path:
        return True
    return parsed_dl.path == base_path or parsed_dl.path.startswith(f"{base_path}/")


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
        key = resolve_openrouter_api_key(explicit=self._api_key)
        if not key:
            raise CredentialsMissingError(
                ErrorEnvelope(
                    code="tool.video.auth_failed",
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
        audio_prompt: str | None = None,
        camera_motion: str | None = None,
        negative_prompt: str | None = None,
        seed: int | None = None,
        person_generation: str | None = None,
    ) -> tuple[dict[str, Any], int, str, str, bool]:
        """Normalise parameters and construct the OpenRouter ``/videos`` JSON body."""
        is_omni = _is_omni_model(model)
        is_veo = _is_veo_model(model)
        can_toggle_audio = _supports_audio_toggle(model)
        norm_res = _normalize_resolution(resolution)
        if is_omni or is_veo:
            norm_aspect = aspect_ratio if aspect_ratio in {"16:9", "9:16"} else "16:9"
        else:
            norm_aspect = aspect_ratio if aspect_ratio in _EXTENDED_ASPECT_RATIOS else "16:9"

        if is_omni:
            max_dur = 10 if "1.1" in model else 15
            dur_int = max(3, min(max_dur, int(duration_s)))
            if norm_res not in {"360p", "720p", "1080p", "4K"}:
                norm_res = _DEFAULT_RESOLUTION
            audio = True
        elif is_veo:
            allowed_veo_res = (
                {"720p", "1080p"} if "lite" in model.lower() else {"720p", "1080p", "4K"}
            )
            norm_res = norm_res if norm_res in allowed_veo_res else _DEFAULT_RESOLUTION
            dur_int = 4 if duration_s <= 4 else (6 if duration_s <= 6 else 8)  # noqa: PLR2004
            audio = bool(generate_audio) if generate_audio is not None else False
        else:
            dur_int = max(3, min(30, int(duration_s)))
            audio = bool(generate_audio) if generate_audio is not None else False

        effective_prompt = _compose_video_prompt(
            prompt,
            camera_motion=camera_motion,
            audio_prompt=audio_prompt,
            negative_prompt=negative_prompt,
            suppress_audio_via_prompt=(is_omni and generate_audio is False),
            inject_negative_prompt=(not is_veo),
        )

        body: dict[str, Any] = {
            "model": model,
            "prompt": effective_prompt,
            "duration": dur_int,
            "resolution": norm_res,
            "aspect_ratio": norm_aspect,
        }
        # Only send generate_audio when model declares toggle support; omit on Omni.
        if can_toggle_audio:
            body["generate_audio"] = audio
        if seed is not None:
            body["seed"] = seed

        if is_veo:
            vertex_params: dict[str, Any] = {}
            neg_clean = (negative_prompt or "").strip()
            if neg_clean:
                vertex_params["negativePrompt"] = neg_clean
            person_clean = (person_generation or "").strip()
            if person_clean:
                vertex_params["personGeneration"] = person_clean
            if vertex_params:
                body["provider"] = {
                    "options": {
                        "google-vertex": {
                            "parameters": vertex_params,
                        }
                    }
                }

        return body, dur_int, norm_res, norm_aspect, audio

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
        audio_prompt: str | None,
        camera_motion: str | None,
        negative_prompt: str | None,
        seed: int | None,
        person_generation: str | None,
        dur_int: int,
        norm_res: str,
        audio: bool,
        estimated_usd: float,
        headers: dict[str, str],
        api_key: str,
        started_at: float,
    ) -> tuple[dict[str, Any], bytes, str, int, str, str, bool, float]:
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
            body, dur_int, norm_res, norm_aspect, audio = self._build_request_body(
                active_model,
                prompt,
                duration_s=duration_s,
                resolution=resolution,
                aspect_ratio=norm_aspect,
                generate_audio=effective_audio_pref,
                audio_prompt=audio_prompt,
                camera_motion=camera_motion,
                negative_prompt=negative_prompt,
                seed=seed,
                person_generation=person_generation,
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
        safe_download_url = await asyncio.to_thread(validate_egress_url, download_url)
        dl_headers = (
            {"Authorization": f"Bearer {api_key}"}
            if _is_same_api_origin(safe_download_url, self._base_url)
            else {}
        )
        dl_resp = await client.get(safe_download_url, headers=dl_headers, follow_redirects=False)
        dl_resp.raise_for_status()
        return (
            job,
            dl_resp.content,
            active_model,
            dur_int,
            norm_res,
            norm_aspect,
            audio,
            estimated_usd,
        )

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
        seed: int | None = None,
        person_generation: str | None = None,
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
        active_model = self._model
        effective_audio_pref = self._generate_audio if generate_audio is None else generate_audio
        body, dur_int, norm_res, norm_aspect, audio = self._build_request_body(
            active_model,
            prompt,
            duration_s=duration_s,
            resolution=resolution,
            aspect_ratio=aspect_ratio,
            generate_audio=effective_audio_pref,
            audio_prompt=audio_prompt,
            camera_motion=camera_motion,
            negative_prompt=negative_prompt,
            seed=seed,
            person_generation=person_generation,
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
            "HTTP-Referer": "https://openxagent.local",
            "X-Title": "openxagent",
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
                norm_aspect,
                audio,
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
                audio_prompt=audio_prompt,
                camera_motion=camera_motion,
                negative_prompt=negative_prompt,
                seed=seed,
                person_generation=person_generation,
                dur_int=dur_int,
                norm_res=norm_res,
                audio=audio,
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
        actual_fps = (
            await asyncio.to_thread(_resample_video_fps, filepath, fps)
            if fps != _DEFAULT_FPS
            else _DEFAULT_FPS
        )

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
                "aspect_ratio": norm_aspect,
                "fps": actual_fps,
                "has_audio": audio,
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
            fps=actual_fps,
            has_audio=audio,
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
            resolution=norm_res,
            aspect_ratio=norm_aspect,
            fps=actual_fps,
            has_audio=audio,
            output_format="mp4",
            seed=seed,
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
        payload: ImageGenInput | VideoGenInput,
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
        actual_model = asset.provider.removeprefix("openrouter/") or self._model
        return ToolEnvelope[ImageGenOutput](
            ok=True,
            value=ImageGenOutput(asset=asset),
            cost=CostBreakdown(
                llm_usd=0.0,
                media_usd=asset.cost_usd,
                total_usd=asset.cost_usd,
                model_id=actual_model,
            ),
            latency_ms=latency_ms,
            idempotency_key=idempotency_key,
            tool_name=self.name,
            tool_version=self.version,
        )

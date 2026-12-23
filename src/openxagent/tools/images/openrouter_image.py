"""OpenRouter Image Generation adapter — Google Nano Banana 3.

Generates real raster images via OpenRouter's ``POST /api/v1/images`` endpoint
using ``google/gemini-nano-banana-3`` (default), verifies image integrity and
pixel dimensions with Pillow, enforces pre-flight budget caps, and records exact
spend into ``CostTracker``.

References:
    - OpenRouter Images API: ``POST https://openrouter.ai/api/v1/images``
    - PRD US-03 (Visual Artist)
"""

from __future__ import annotations

import asyncio
import base64
from datetime import UTC, datetime
import io
import math
from pathlib import Path
import time
from typing import Any, ClassVar, Literal
from uuid import uuid4

import httpx
from PIL import Image
import structlog

from openxagent.models.activity import emit_activity
from openxagent.models.base import CostBreakdown
from openxagent.models.errors import (
    BudgetExceededError,
    CredentialsMissingError,
    ErrorEnvelope,
)
from openxagent.models.tools import ImageGenInput, ImageGenOutput, ToolEnvelope
from openxagent.models.visual import VisualAsset
from openxagent.settings import get_settings, resolve_data_path, resolve_openrouter_api_key
from openxagent.tools._url_safety import resolve_safe_local_reference, validate_egress_url

logger = structlog.get_logger(__name__)

DEFAULT_IMAGE_MODEL = "google/gemini-nano-banana-3"
DEFAULT_OPENROUTER_IMAGES_URL = "https://openrouter.ai/api/v1/images"
_DEFAULT_OUTPUT_DIR = Path("data/drafts/images")
_MAX_REFERENCE_IMAGES = 14
_HTTP_4XX_MIN = 400
_HTTP_5XX_MIN = 500

_RESOLUTION_ESTIMATE_USD: dict[str, float] = {
    "512": 0.015,
    "0.5K": 0.015,
    "1K": 0.025,
    "2K": 0.050,
    "4K": 0.080,
    "8K": 0.160,
}

_ImageMime = Literal["image/png", "image/webp", "image/jpeg"]

_MIME_TO_EXT: dict[str, str] = {
    "image/png": "png",
    "image/webp": "webp",
    "image/jpeg": "jpg",
}

_FORMAT_TO_MIME: dict[str, _ImageMime] = {
    "png": "image/png",
    "jpeg": "image/jpeg",
    "jpg": "image/jpeg",
    "webp": "image/webp",
}

_STYLE_PRESET_PROMPTS: dict[str, str] = {
    "editorial": "clean high-contrast editorial magazine illustration",
    "photoreal": "photorealistic photography, natural lighting, sharp lens detail",
    "cinematic": "cinematic film still, dramatic lighting, anamorphic depth of field",
    "minimalist": "minimalist modern graphic composition, clean negative space",
    "3d_render": "studio 3D octane render, tactile materials, soft rim lighting",
    "cyber_noir": "cyber noir obsidian aesthetic, moody chiaroscuro, brushed gold accents",
}

_BACKGROUND_SUPPORTED_TOKENS: tuple[str, ...] = (
    "nano-banana-3",
    "gpt-image-2",
    "gpt-image-1",
    "seedream-5-5",
    "seedream-5.5",
    "mai-image-2.7",
)

_NATIVE_SEED_TOKENS: tuple[str, ...] = (
    "flux.2",
    "seedream-4.5",
    "seedream-5",
    "qwen-image",
    "krea",
)

_NATIVE_FORMAT_TOKENS: tuple[str, ...] = (
    "gpt-image",
    "flux.2",
    "flux-3",
    "seedream-5",
    "muse-image",
)


def _model_supports_background(model: str) -> bool:
    """Return True when *model* natively accepts the ``background`` parameter."""
    lower = model.lower()
    return any(tok in lower for tok in _BACKGROUND_SUPPORTED_TOKENS)


def _model_supports_native_seed(model: str) -> bool:
    """Return True when *model* natively accepts the ``seed`` parameter on OpenRouter."""
    lower = model.lower()
    return any(tok in lower for tok in _NATIVE_SEED_TOKENS)


def _model_supports_native_output_format(model: str) -> bool:
    """Return True when *model* natively accepts ``output_format`` on OpenRouter."""
    lower = model.lower()
    return any(tok in lower for tok in _NATIVE_FORMAT_TOKENS)


def _compose_image_prompt(
    prompt: str,
    *,
    style_preset: str | None = None,
    negative_prompt: str | None = None,
) -> str:
    """Append optional style preset and negative prompt direction cleanly."""
    parts = [prompt.strip()]
    preset = (style_preset or "").strip()
    if preset:
        desc = _STYLE_PRESET_PROMPTS.get(preset.lower(), preset)
        parts.append(f"Style: {desc}.")
    neg = (negative_prompt or "").strip()
    if neg:
        parts.append(f"Avoid: {neg}.")
    return " ".join(p for p in parts if p)


def _resolve_allowed_reference_dir(
    output_dir: Path,
    default_output_dir: Path,
    explicit: Path | str | None = None,
) -> Path:
    """Resolve the directory confining local reference-image reads."""
    if explicit is not None:
        return Path(explicit)
    if output_dir == default_output_dir:
        return resolve_data_path(get_settings().drafts_dir, "drafts")
    resolved_out = output_dir.resolve()
    if resolved_out.name == "images" and resolved_out.parent != resolved_out.parent.parent:
        return resolved_out.parent
    return resolved_out


def _format_input_references(
    reference_image_uris: list[str],
    *,
    allowed_dir: Path | None = None,
) -> list[dict[str, Any]]:
    """Build OpenRouter ``input_references`` image_url objects from URIs or confined local files."""
    effective_allowed = (
        allowed_dir
        if allowed_dir is not None
        else resolve_data_path(get_settings().drafts_dir, "drafts")
    )
    formatted: list[dict[str, Any]] = []
    for raw_uri in list(reference_image_uris)[:_MAX_REFERENCE_IMAGES]:
        cleaned = raw_uri.strip()
        if not cleaned:
            continue
        is_remote = cleaned.startswith(("http://", "https://", "data:"))
        if cleaned.startswith("file://") or not is_remote:
            local_path = resolve_safe_local_reference(cleaned, effective_allowed)
            if not local_path.is_file():
                continue
            raw_bytes = local_path.read_bytes()
            ref_mime = _detect_image_mime(raw_bytes)
            b64 = base64.b64encode(raw_bytes).decode("ascii")
            url_val = f"data:{ref_mime};base64,{b64}"
        else:
            url_val = cleaned
        formatted.append({"type": "image_url", "image_url": {"url": url_val}})
    return formatted


def _detect_image_mime(raw: bytes) -> _ImageMime:
    """Inspect magic bytes to determine real raster image MIME type."""
    if raw.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if len(raw) >= 12 and raw[:4] == b"RIFF" and raw[8:12] == b"WEBP":  # noqa: PLR2004
        return "image/webp"
    if raw.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    msg = "Downloaded image payload is not a valid PNG, WEBP, or JPEG image"
    raise ValueError(msg)


def _inspect_and_save_image(
    raw: bytes,
    output_dir: Path,
    asset_id: str,
    *,
    output_format: str | None = None,
    output_quality: int = 92,
) -> tuple[Path, _ImageMime, int, int]:
    """Verify bytes via Pillow, optionally transcode format, and persist to disk."""
    mime = _detect_image_mime(raw)
    with Image.open(io.BytesIO(raw)) as img:
        img.verify()
    with Image.open(io.BytesIO(raw)) as img:
        width, height = img.size

    if width < 1 or height < 1:
        msg = f"Invalid decoded image dimensions: {width}x{height}"
        raise ValueError(msg)

    target_mime: _ImageMime = mime
    if output_format is not None:
        mapped = _FORMAT_TO_MIME.get(output_format.strip().lower())
        if mapped is not None:
            target_mime = mapped

    quality = max(50, min(100, int(output_quality)))
    out_bytes = raw
    if target_mime != mime:
        buf = io.BytesIO()
        with Image.open(io.BytesIO(raw)) as src:
            if target_mime == "image/jpeg":
                if src.mode in {"RGBA", "LA"} or (src.mode == "P" and "transparency" in src.info):
                    rgba = src.convert("RGBA")
                    bg = Image.new("RGB", rgba.size, (255, 255, 255))
                    bg.paste(rgba, mask=rgba.split()[3])
                    rgb = bg
                else:
                    rgb = src.convert("RGB")
                rgb.save(buf, format="JPEG", quality=quality, optimize=True)
            elif target_mime == "image/webp":
                src.save(buf, format="WEBP", quality=quality)
            else:
                src.save(buf, format="PNG")
        out_bytes = buf.getvalue()
        mime = target_mime

    output_dir.mkdir(parents=True, exist_ok=True)
    ext = _MIME_TO_EXT[mime]
    filepath = output_dir / f"{asset_id}.{ext}"
    filepath.write_bytes(out_bytes)
    return filepath, mime, width, height


def _extract_response_cost(data: dict[str, Any], fallback_usd: float) -> float:
    """Extract authoritative USD cost from OpenRouter response usage."""
    usage = data.get("usage")
    if isinstance(usage, dict):
        raw = usage.get("cost")
        if (
            isinstance(raw, (int, float))
            and not isinstance(raw, bool)
            and math.isfinite(float(raw))
            and float(raw) >= 0.0
        ):
            return float(raw)
    return fallback_usd


class OpenRouterImageAdapter:
    """Real image generation adapter backed by OpenRouter Google Nano Banana 3.

    Implements the universal ``Tool[ImageGenInput, ImageGenOutput]`` protocol
    and exposes ``generate_image()`` for direct Studio API regeneration calls.
    """

    name: ClassVar[str] = "openrouter.image"
    version: ClassVar[str] = "1.0"
    input_model: ClassVar[type[ImageGenInput]] = ImageGenInput
    output_model: ClassVar[type[ImageGenOutput]] = ImageGenOutput
    is_idempotent: ClassVar[bool] = True
    idempotency_key_template: ClassVar[str] = "{thread_id}:openrouter.image:{iteration}"

    def __init__(
        self,
        *,
        api_key: str | None = None,
        model: str = DEFAULT_IMAGE_MODEL,
        endpoint: str = DEFAULT_OPENROUTER_IMAGES_URL,
        cost_tracker: Any | None = None,  # noqa: ANN401
        thread_id: str | None = None,
        output_dir: Path | str = _DEFAULT_OUTPUT_DIR,
        allowed_reference_dir: Path | str | None = None,
        client: httpx.AsyncClient | None = None,
        timeout_s: float = 120.0,
    ) -> None:
        """Initialise the OpenRouter image adapter."""
        self._api_key = api_key
        self._model = model
        self._endpoint = endpoint
        self._cost_tracker = cost_tracker
        self._thread_id = thread_id
        self._output_dir = Path(output_dir)
        self._allowed_reference_dir = _resolve_allowed_reference_dir(
            self._output_dir,
            _DEFAULT_OUTPUT_DIR,
            allowed_reference_dir,
        )
        self._client = client
        self._timeout_s = timeout_s

    def _resolve_api_key(self) -> str:
        """Return configured OpenRouter API key or raise CredentialsMissingError."""
        key = resolve_openrouter_api_key(explicit=self._api_key)
        if not key:
            raise CredentialsMissingError(
                ErrorEnvelope(
                    code="tool.image.auth_failed",
                    message="OPENROUTER_API_KEY is not configured for image generation",
                    severity="high",
                    retryable=False,
                    occurred_at=datetime.now(UTC),
                )
            )
        return key

    def _check_preflight_budget(self, thread_id: str, estimated_usd: float) -> None:
        """Enforce pre-flight budget check before dispatching paid image call."""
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
    ) -> None:
        """Record image generation cost into ``cost_tracker``."""
        if self._cost_tracker is None:
            return
        try:
            self._cost_tracker.record_call(
                thread_id=thread_id,
                agent="visual_artist",
                cost_usd=cost_usd,
                model=self._model,
                modality="image",
                latency_ms=latency_ms,
                status="ok",
            )
        except TypeError:
            self._cost_tracker.record_call(
                thread_id=thread_id,
                agent="visual_artist",
                cost_usd=cost_usd,
            )

    async def generate_image(
        self,
        prompt: str,
        *,
        aspect_ratio: str = "16:9",
        resolution: str = "1K",
        background: str | None = None,
        output_format: str | None = None,
        output_quality: int = 92,
        style_preset: str | None = None,
        negative_prompt: str | None = None,
        seed: int | None = None,
        style_keywords: list[str] | None = None,
        reference_image_uris: list[str] | None = None,
        thread_id: str | None = None,
    ) -> VisualAsset:
        """Generate a raster image via OpenRouter Nano Banana 3 and persist to disk.

        Raises:
            BudgetExceededError: When campaign or global budget cap is breached.
            CredentialsMissingError: When ``OPENROUTER_API_KEY`` is missing.
            RuntimeError / ValueError / httpx.HTTPError: On provider or decode errors.
        """
        tid = thread_id or self._thread_id or "default"
        estimated_usd = _RESOLUTION_ESTIMATE_USD.get(resolution, 0.025)

        # Iron-clad pre-flight budget guard BEFORE touching the network.
        self._check_preflight_budget(tid, estimated_usd)
        api_key = self._resolve_api_key()

        effective_prompt = _compose_image_prompt(
            prompt,
            style_preset=style_preset,
            negative_prompt=negative_prompt,
        )
        body: dict[str, Any] = {
            "model": self._model,
            "prompt": effective_prompt,
            "resolution": resolution,
            "aspect_ratio": aspect_ratio,
            "response_format": "b64_json",
        }
        if background is not None and _model_supports_background(self._model):
            body["background"] = background
        if seed is not None and _model_supports_native_seed(self._model):
            body["seed"] = seed
        if output_format is not None and _model_supports_native_output_format(self._model):
            body["output_format"] = output_format
        if reference_image_uris:
            refs = await asyncio.to_thread(
                _format_input_references,
                reference_image_uris,
                allowed_dir=self._allowed_reference_dir,
            )
            if refs:
                body["input_references"] = refs

        headers = {
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
            "HTTP-Referer": "https://openxagent.local",
            "X-Title": "openxagent",
        }

        t0 = time.monotonic()
        emit_activity(
            "tool_call",
            f"Generating image ({self._model})",
            detail=f"{resolution} · {aspect_ratio}",
            meta={
                "tool": self.name,
                "model": self._model,
                "resolution": resolution,
                "aspect_ratio": aspect_ratio,
            },
        )
        owns_client = self._client is None
        client = self._client or httpx.AsyncClient(timeout=httpx.Timeout(self._timeout_s))
        try:
            resp = await client.post(self._endpoint, json=body, headers=headers)
            resp.raise_for_status()
            resp_json: dict[str, Any] = resp.json()
            raw_bytes = await self._extract_image_bytes(resp_json, client)
        except Exception as exc:
            emit_activity(
                "tool_result",
                f"Image generation failed ({self._model})",
                detail=str(exc)[:180],
                meta={
                    "tool": self.name,
                    "model": self._model,
                    "ok": False,
                    "latency_ms": int((time.monotonic() - t0) * 1000),
                },
            )
            raise
        finally:
            if owns_client:
                await client.aclose()

        latency_ms = int((time.monotonic() - t0) * 1000)
        cost_usd = _extract_response_cost(resp_json, estimated_usd)

        asset_id = uuid4()
        filepath, mime, width, height = await asyncio.to_thread(
            _inspect_and_save_image,
            raw_bytes,
            self._output_dir,
            str(asset_id),
            output_format=output_format,
            output_quality=output_quality,
        )

        # Record cost (may raise BudgetExceededError if this call crossed cap).
        self._record_cost(tid, cost_usd, latency_ms)

        out_fmt = mime.split("/", 1)[-1]
        emit_activity(
            "tool_result",
            f"Generated image ({width}x{height})",
            detail=f"{self._model} · {latency_ms}ms · ${cost_usd:.4f}",
            meta={
                "tool": self.name,
                "model": self._model,
                "width_px": width,
                "height_px": height,
                "mime_type": mime,
                "output_format": out_fmt,
                "cost_usd": cost_usd,
                "latency_ms": latency_ms,
            },
        )

        logger.info(
            "openrouter_image_generated",
            model=self._model,
            file=str(filepath),
            mime_type=mime,
            width_px=width,
            height_px=height,
            cost_usd=cost_usd,
            latency_ms=latency_ms,
        )

        return VisualAsset(
            asset_id=asset_id,
            kind="image",
            uri=f"file://{filepath.resolve()}",
            mime_type=mime,
            width_px=width,
            height_px=height,
            prompt=prompt,
            reference_image_ids=[],
            style_keywords=list(style_keywords or []),
            clip_similarity=1.0,
            provider=f"openrouter/{self._model}",
            cost_usd=cost_usd,
            resolution=resolution,
            aspect_ratio=aspect_ratio,
            output_format=out_fmt,
            seed=seed if (seed is not None and _model_supports_native_seed(self._model)) else None,
        )

    @staticmethod
    async def _extract_image_bytes(
        resp_json: dict[str, Any],
        client: httpx.AsyncClient,
    ) -> bytes:
        """Decode ``b64_json`` or download ``url`` from OpenRouter image response."""
        items = resp_json.get("data")
        if not isinstance(items, list) or not items:
            msg = f"OpenRouter image response missing 'data' entries: {resp_json}"
            raise ValueError(msg)

        first = items[0]
        if not isinstance(first, dict):
            msg = "OpenRouter image response data[0] must be an object"
            raise TypeError(msg)

        b64_data = first.get("b64_json")
        if isinstance(b64_data, str) and b64_data.strip():
            payload_str = b64_data.strip()
            if payload_str.startswith("data:") and "," in payload_str:
                payload_str = payload_str.split(",", 1)[1]
            return base64.b64decode(payload_str)

        url = first.get("url")
        if isinstance(url, str) and url.strip():
            if url.startswith("data:") and "," in url:
                return base64.b64decode(url.split(",", 1)[1])
            safe_url = await asyncio.to_thread(validate_egress_url, url)
            dl = await client.get(safe_url, follow_redirects=False)
            dl.raise_for_status()
            return dl.content

        msg = "OpenRouter image response data[0] contains neither 'b64_json' nor 'url'"
        raise ValueError(msg)

    async def __call__(
        self,
        payload: ImageGenInput,
        *,
        idempotency_key: str,
    ) -> ToolEnvelope[ImageGenOutput]:
        """Execute image generation following the universal Tool protocol.

        ``BudgetExceededError`` is NEVER swallowed — it propagates loudly so
        budget ceilings cannot be bypassed.
        """
        t0 = time.monotonic()
        tid = self._thread_id or idempotency_key.split(":", 1)[0] or "default"
        try:
            asset = await self.generate_image(
                payload.prompt,
                aspect_ratio=payload.aspect_ratio,
                resolution=payload.resolution,
                background=payload.background,
                output_format=payload.output_format,
                output_quality=payload.output_quality,
                style_preset=payload.style_preset,
                negative_prompt=payload.negative_prompt,
                seed=payload.seed,
                style_keywords=payload.style_keywords,
                reference_image_uris=payload.reference_image_uris,
                thread_id=tid,
            )
        except BudgetExceededError:
            raise
        except CredentialsMissingError as exc:
            logger.warning("openrouter_image_credentials_missing", error=str(exc))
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
            if isinstance(exc, httpx.HTTPStatusError):
                status = exc.response.status_code
                retryable = status >= _HTTP_5XX_MIN or status == 429  # noqa: PLR2004
                if _HTTP_4XX_MIN <= status < _HTTP_5XX_MIN and status != 429:  # noqa: PLR2004
                    retryable = False
            logger.warning("openrouter_image_failed", error=str(exc), retryable=retryable)
            return ToolEnvelope[ImageGenOutput](
                ok=False,
                error=ErrorEnvelope(
                    code="tool.openrouter.image_failed",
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

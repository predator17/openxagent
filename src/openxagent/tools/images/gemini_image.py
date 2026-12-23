"""Direct Google Gemini API Image Generation adapter — Nano Banana 3.

Generates real raster images via Google's native REST endpoint:
``POST https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent``
using ``gemini-nano-banana-3`` (default) with ``x-goog-api-key`` authentication,
``responseModalities: ["TEXT", "IMAGE"]``, and ``imageConfig`` — omitting
sampling parameters (``temperature``/``topP``/``topK``/``seed``/``maxOutputTokens``)
that Nano Banana 3 rejects with ``400 INVALID_ARGUMENT``.

Skips any ``thought: true`` parts, verifies magic bytes & Pillow dimensions,
enforces iron-clad pre-flight budget caps, and records spend into ``CostTracker``.
"""

from __future__ import annotations

import asyncio
import base64
from datetime import UTC, datetime
from pathlib import Path
import time
from typing import Any, ClassVar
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
from openxagent.models.tools import ImageGenInput, ImageGenOutput, ToolEnvelope
from openxagent.models.visual import VisualAsset
from openxagent.settings import get_settings, resolve_data_path, resolve_gemini_api_key
from openxagent.tools._url_safety import resolve_safe_local_reference
from openxagent.tools.images.openrouter_image import (
    _MAX_REFERENCE_IMAGES,
    _RESOLUTION_ESTIMATE_USD,
    _compose_image_prompt,
    _detect_image_mime,
    _inspect_and_save_image,
    _resolve_allowed_reference_dir,
)

logger = structlog.get_logger(__name__)

DEFAULT_GEMINI_IMAGE_MODEL = "gemini-nano-banana-3"
DEFAULT_GEMINI_BASE_URL = "https://generativelanguage.googleapis.com/v1beta"
_DEFAULT_OUTPUT_DIR = Path("data/drafts/images")
_HTTP_4XX_MIN = 400
_HTTP_5XX_MIN = 500
_VALID_RESOLUTIONS = frozenset({"512", "1K", "2K", "4K", "8K"})

# Nano Banana 3 verified per-token pricing: $1.50/1M input, $30.00/1M image output.
_NB3_INPUT_PER_TOKEN = 1.50 / 1_000_000.0
_NB3_OUTPUT_PER_TOKEN = 30.00 / 1_000_000.0


def _strip_google_prefix(model: str) -> str:
    bare = model.strip()
    for prefix in ("openrouter/", "gemini/", "google/", "models/"):
        bare = bare.removeprefix(prefix)
    return bare or DEFAULT_GEMINI_IMAGE_MODEL


def _estimate_cost_from_usage(data: dict[str, Any], fallback_usd: float) -> float:
    """Estimate USD cost from Gemini ``usageMetadata`` when present."""
    usage = data.get("usageMetadata")
    if not isinstance(usage, dict):
        return fallback_usd
    prompt_toks = usage.get("promptTokenCount")
    cand_toks = usage.get("candidatesTokenCount")
    if (
        isinstance(prompt_toks, int)
        and isinstance(cand_toks, int)
        and (prompt_toks + cand_toks) > 0
    ):
        est = prompt_toks * _NB3_INPUT_PER_TOKEN + cand_toks * _NB3_OUTPUT_PER_TOKEN
        return round(max(est, 0.0001), 6)
    return fallback_usd


def _build_reference_inline_parts(
    reference_image_uris: list[str],
    *,
    allowed_dir: Path | None = None,
) -> list[dict[str, Any]]:
    """Load confined local reference images or data URIs as Gemini ``inlineData`` parts."""
    effective_allowed = (
        allowed_dir
        if allowed_dir is not None
        else resolve_data_path(get_settings().drafts_dir, "drafts")
    )
    parts: list[dict[str, Any]] = []
    for raw_uri in list(reference_image_uris)[:_MAX_REFERENCE_IMAGES]:
        cleaned = raw_uri.strip()
        if not cleaned:
            continue
        if cleaned.startswith("data:") and "," in cleaned:
            header, b64_payload = cleaned.split(",", 1)
            mime = header.removeprefix("data:").split(";", 1)[0].strip() or "image/png"
            if b64_payload.strip():
                parts.append({"inlineData": {"mimeType": mime, "data": b64_payload.strip()}})
            continue
        if cleaned.startswith(("http://", "https://")):
            continue
        local_path = resolve_safe_local_reference(cleaned, effective_allowed)
        if not local_path.is_file():
            continue
        try:
            raw_bytes = local_path.read_bytes()
            ref_mime = _detect_image_mime(raw_bytes)
        except Exception as exc:
            logger.debug("gemini_image_reference_skipped", uri=cleaned, error=str(exc))
            continue
        parts.append(
            {
                "inlineData": {
                    "mimeType": ref_mime,
                    "data": base64.b64encode(raw_bytes).decode("ascii"),
                }
            }
        )
    return parts


def _gemini_supports_background(model: str) -> bool:
    """Only Nano Banana 3 supports ``imageConfig.background`` on Direct Gemini API."""
    return "nano-banana-3" in model.lower()


def _extract_inline_image_bytes(resp_json: dict[str, Any]) -> bytes:
    """Extract first non-thought base64 ``inlineData`` image payload from candidates."""
    candidates = resp_json.get("candidates")
    if not isinstance(candidates, list) or not candidates:
        msg = f"Gemini image response missing 'candidates': {resp_json}"
        raise ValueError(msg)

    for candidate in candidates:
        if not isinstance(candidate, dict):
            continue
        content = candidate.get("content")
        if not isinstance(content, dict):
            continue
        parts = content.get("parts")
        if not isinstance(parts, list):
            continue
        for part in parts:
            if not isinstance(part, dict) or part.get("thought") is True:
                continue
            inline = part.get("inlineData") or part.get("inline_data")
            if isinstance(inline, dict):
                b64_data = inline.get("data")
                if isinstance(b64_data, str) and b64_data.strip():
                    return base64.b64decode(b64_data.strip())

    msg = "Gemini image response contained no non-thought inlineData image part"
    raise ValueError(msg)


class GeminiImageAdapter:
    """Direct Google Gemini API image generation adapter (Nano Banana 3).

    Implements the universal ``Tool[ImageGenInput, ImageGenOutput]`` protocol
    and exposes ``generate_image()`` mirroring ``OpenRouterImageAdapter``.
    """

    name: ClassVar[str] = "gemini.image"
    version: ClassVar[str] = "1.0"
    input_model: ClassVar[type[ImageGenInput]] = ImageGenInput
    output_model: ClassVar[type[ImageGenOutput]] = ImageGenOutput
    is_idempotent: ClassVar[bool] = True
    idempotency_key_template: ClassVar[str] = "{thread_id}:gemini.image:{iteration}"

    def __init__(
        self,
        *,
        api_key: str | None = None,
        model: str = DEFAULT_GEMINI_IMAGE_MODEL,
        endpoint: str | None = None,
        cost_tracker: Any | None = None,  # noqa: ANN401
        thread_id: str | None = None,
        output_dir: Path | str = _DEFAULT_OUTPUT_DIR,
        allowed_reference_dir: Path | str | None = None,
        client: httpx.AsyncClient | None = None,
        timeout_s: float = 180.0,
    ) -> None:
        """Initialise the Direct Gemini API image adapter."""
        self._api_key = api_key
        self._model = _strip_google_prefix(model)
        self._endpoint = (
            endpoint or f"{DEFAULT_GEMINI_BASE_URL}/models/{self._model}:generateContent"
        )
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
        """Return configured Gemini API key or raise CredentialsMissingError."""
        key = resolve_gemini_api_key(explicit=self._api_key)
        if key:
            return key
        raise CredentialsMissingError(
            ErrorEnvelope(
                code="tool.image.auth_failed",
                message="GEMINI_API_KEY is not configured for direct Gemini image generation",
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
        seed: int | None = None,  # noqa: ARG002
        style_keywords: list[str] | None = None,
        reference_image_uris: list[str] | None = None,
        thread_id: str | None = None,
    ) -> VisualAsset:
        """Generate a raster image via Direct Gemini API and persist to disk."""
        tid = thread_id or self._thread_id or "default"
        norm_res = resolution if resolution in _VALID_RESOLUTIONS else "1K"
        estimated_usd = _RESOLUTION_ESTIMATE_USD.get(norm_res, 0.025)

        # Iron-clad pre-flight budget guard BEFORE touching the network.
        self._check_preflight_budget(tid, estimated_usd)
        api_key = self._resolve_api_key()

        effective_prompt = _compose_image_prompt(
            prompt,
            style_preset=style_preset,
            negative_prompt=negative_prompt,
        )
        parts: list[dict[str, Any]] = []
        if reference_image_uris:
            ref_parts = await asyncio.to_thread(
                _build_reference_inline_parts,
                reference_image_uris,
                allowed_dir=self._allowed_reference_dir,
            )
            parts.extend(ref_parts)
        parts.append({"text": effective_prompt})

        image_config: dict[str, Any] = {
            "aspectRatio": aspect_ratio,
            "imageSize": norm_res,
        }
        if background is not None and _gemini_supports_background(self._model):
            image_config["background"] = background

        # Nano Banana 3 forbids temperature/topP/topK/seed/maxOutputTokens.
        body: dict[str, Any] = {
            "contents": [
                {
                    "role": "user",
                    "parts": parts,
                }
            ],
            "generationConfig": {
                "responseModalities": ["TEXT", "IMAGE"],
                "imageConfig": image_config,
            },
        }
        headers = {
            "x-goog-api-key": api_key,
            "Content-Type": "application/json",
        }

        t0 = time.monotonic()
        emit_activity(
            "tool_call",
            f"Generating image (gemini/{self._model})",
            detail=f"{norm_res} · {aspect_ratio}",
            meta={
                "tool": self.name,
                "model": f"gemini/{self._model}",
                "resolution": norm_res,
                "aspect_ratio": aspect_ratio,
            },
        )
        owns_client = self._client is None
        client = self._client or httpx.AsyncClient(timeout=httpx.Timeout(self._timeout_s))
        try:
            resp = await client.post(self._endpoint, json=body, headers=headers)
            resp.raise_for_status()
            resp_json: dict[str, Any] = resp.json()
            raw_bytes = _extract_inline_image_bytes(resp_json)
        except Exception as exc:
            emit_activity(
                "tool_result",
                f"Image generation failed (gemini/{self._model})",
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
        cost_usd = _estimate_cost_from_usage(resp_json, estimated_usd)

        asset_id = uuid4()
        filepath, mime, width, height = await asyncio.to_thread(
            _inspect_and_save_image,
            raw_bytes,
            self._output_dir,
            str(asset_id),
            output_format=output_format,
            output_quality=output_quality,
        )

        self._record_cost(tid, cost_usd, latency_ms)

        out_fmt = mime.split("/", 1)[-1]
        emit_activity(
            "tool_result",
            f"Generated image ({width}x{height})",
            detail=f"gemini/{self._model} · {latency_ms}ms · ${cost_usd:.4f}",
            meta={
                "tool": self.name,
                "model": f"gemini/{self._model}",
                "width_px": width,
                "height_px": height,
                "mime_type": mime,
                "output_format": out_fmt,
                "cost_usd": cost_usd,
                "latency_ms": latency_ms,
            },
        )

        logger.info(
            "gemini_image_generated",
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
            provider=f"gemini/{self._model}",
            cost_usd=cost_usd,
            resolution=norm_res,
            aspect_ratio=aspect_ratio,
            output_format=out_fmt,
        )

    async def __call__(
        self,
        payload: ImageGenInput,
        *,
        idempotency_key: str,
    ) -> ToolEnvelope[ImageGenOutput]:
        """Execute image generation following the universal Tool protocol."""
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
            logger.warning("gemini_image_credentials_missing", error=str(exc))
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
            logger.warning("gemini_image_failed", error=str(exc), retryable=retryable)
            return ToolEnvelope[ImageGenOutput](
                ok=False,
                error=ErrorEnvelope(
                    code="tool.gemini.image_failed",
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

"""FFmpeg-backed fallback video generation adapter (secondary to Gemini Omni 1.2 Flash).

Generates a short MP4 video locally by:
1. Asking ``LLMGateway`` (``google/gemini-4-neon``) for a 3-slide storyboard.
2. Rendering each slide to a PNG frame with Pillow inside a managed temporary
   directory (auto-cleaned on exit — zero ``/tmp`` leaks).
3. Stitching the frames into an MP4 with the system ``ffmpeg`` binary.

Propagates ``BudgetExceededError`` loudly, stamps honest ``provider="ffmpeg-local"``
and ``name="ffmpeg.video"``, and reports real gateway cost.
"""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime
import json
from pathlib import Path
import re
import shutil
import subprocess  # nosec B404
import tempfile
import time
from typing import TYPE_CHECKING, ClassVar
from uuid import uuid4

import structlog

from openxagent.models.base import CostBreakdown
from openxagent.models.errors import BudgetExceededError, ErrorEnvelope
from openxagent.models.tools import ImageGenInput, ImageGenOutput, ToolEnvelope
from openxagent.models.visual import VisualAsset

if TYPE_CHECKING:
    from PIL import ImageDraw, ImageFont

    from openxagent.llm.gateway import LLMGateway

logger = structlog.get_logger(__name__)

_VIDEO_DIR = Path("data/drafts/videos")
_DEFAULT_STORYBOARD_MODEL = "google/gemini-4-neon"

# Slide geometry — 16:9, manageable file size.
_WIDTH = 1280
_HEIGHT = 720
_SECONDS_PER_SLIDE = 3.0
_FPS = 24

_FONT_CANDIDATES = [
    "/usr/share/fonts/dejavu-sans-fonts/DejaVuSans-Bold.ttf",
    "/usr/share/fonts/dejavu/DejaVuSans-Bold.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
    "/usr/share/fonts/liberation-sans/LiberationSans-Bold.ttf",
]


def _find_font() -> str:
    """Return the first existing font path, or empty string if none."""
    for candidate in _FONT_CANDIDATES:
        if Path(candidate).is_file():
            return candidate
    return ""


class FFmpegVideoAdapter:
    """Local fallback video generation adapter: PIL slides + ffmpeg mux into MP4."""

    name: ClassVar[str] = "ffmpeg.video"
    version: ClassVar[str] = "1.0"
    input_model: ClassVar[type[ImageGenInput]] = ImageGenInput
    output_model: ClassVar[type[ImageGenOutput]] = ImageGenOutput
    is_idempotent: ClassVar[bool] = True
    idempotency_key_template: ClassVar[str] = "{thread_id}:ffmpeg.video:{iteration}"

    def __init__(
        self,
        gateway: LLMGateway,
        *,
        model_id: str = _DEFAULT_STORYBOARD_MODEL,
        output_dir: Path | str = _VIDEO_DIR,
    ) -> None:
        """Initialise with an LLM gateway for storyboard generation."""
        self._gateway = gateway
        self._model_id = model_id
        self._output_dir = Path(output_dir)

    def _preflight_budget_check(self) -> None:
        """Enforce gateway budget caps before host-binary checks or LLM calls."""
        cost_tracker = getattr(self._gateway, "cost_tracker", None)
        thread_id = getattr(self._gateway, "thread_id", None)
        check_budget = getattr(cost_tracker, "check_budget", None)
        if isinstance(thread_id, str) and thread_id and callable(check_budget):
            check_budget(thread_id)

    async def __call__(
        self,
        payload: ImageGenInput,
        *,
        idempotency_key: str,
    ) -> ToolEnvelope[ImageGenOutput]:
        """Generate a short MP4 locally from the prompt/article context."""
        t0 = time.monotonic()
        logger.info("ffmpeg_video_start", prompt=payload.prompt[:100])

        self._preflight_budget_check()

        if not shutil.which("ffmpeg"):
            logger.warning("ffmpeg_video_no_ffmpeg")
            return self._error_envelope("ffmpeg binary not found on PATH", idempotency_key)

        try:
            slides, llm_cost = await self._storyboard(payload.prompt)
            mp4_path = await asyncio.to_thread(self._render_video, slides, payload.prompt)
        except BudgetExceededError:
            raise
        except Exception as exc:
            logger.warning("ffmpeg_video_failed", error=str(exc))
            return self._error_envelope(str(exc), idempotency_key)

        duration_s = round(len(slides) * _SECONDS_PER_SLIDE, 2)
        asset_id = uuid4()
        asset = VisualAsset(
            asset_id=asset_id,
            kind="video",
            uri=f"file://{mp4_path.resolve()}",
            mime_type="video/mp4",
            width_px=_WIDTH,
            height_px=_HEIGHT,
            duration_s=duration_s,
            prompt=payload.prompt,
            reference_image_ids=[],
            style_keywords=payload.style_keywords,
            clip_similarity=1.0,
            provider="ffmpeg-local",
            cost_usd=llm_cost,
        )

        latency_ms = int((time.monotonic() - t0) * 1000)
        logger.info(
            "ffmpeg_video_complete",
            file=str(mp4_path),
            slides=len(slides),
            duration_s=duration_s,
            cost_usd=llm_cost,
        )

        return ToolEnvelope[ImageGenOutput](
            ok=True,
            value=ImageGenOutput(asset=asset),
            cost=CostBreakdown(
                llm_usd=llm_cost,
                media_usd=0.0,
                total_usd=llm_cost,
                model_id=self._model_id,
            ),
            latency_ms=latency_ms,
            idempotency_key=idempotency_key,
            tool_name=self.name,
            tool_version=self.version,
        )

    # ------------------------------------------------------------------
    # Storyboard via LLM
    # ------------------------------------------------------------------

    async def _storyboard(self, prompt: str) -> tuple[list[tuple[str, str]], float]:
        """Ask the LLM for a 3-slide (headline, body) storyboard.

        Propagates ``BudgetExceededError``; falls back to a deterministic
        1-slide storyboard on transient/formatting errors.
        """
        from openxagent.llm._gateway_types import LLMRequest

        request = LLMRequest(
            messages=[
                {
                    "role": "system",
                    "content": (
                        "You are a video storyboard writer. Given a topic, "
                        "produce exactly 3 slides for a short promo video. "
                        "Respond as STRICT JSON: an object with key 'slides' "
                        "mapping to an array of 3 objects, each with 'headline' "
                        "(<= 8 words) and 'body' (one short sentence). "
                        "No markdown, no explanation, only the JSON object."
                    ),
                },
                {"role": "user", "content": f"Topic: {prompt}"},
            ],
            model_id=self._model_id,
            temperature=0.6,
            max_tokens=600,
            timeout_s=30.0,
            tags=["video_gen", "storyboard"],
        )

        llm_cost = 0.0
        try:
            response = await self._gateway.complete(request)
            llm_cost = float(response.cost.total_usd)
            content = (
                response.content if isinstance(response.content, str) else str(response.content)
            )
            parsed = self._extract_json(content)
            if isinstance(parsed, dict) and isinstance(parsed.get("slides"), list):
                slides: list[tuple[str, str]] = []
                for item in parsed["slides"][:3]:
                    if not isinstance(item, dict):
                        continue
                    headline = str(item.get("headline", "")).strip()
                    body = str(item.get("body", "")).strip()
                    if headline:
                        slides.append((headline, body))
                if slides:
                    return slides, llm_cost
        except BudgetExceededError:
            raise
        except Exception as exc:
            logger.debug("ffmpeg_video_storyboard_failed", error=str(exc))

        title = prompt.strip().split("\n")[0][:60] or "openxagent"
        return [(title, "Generated by openxagent")], llm_cost

    @staticmethod
    def _extract_json(text: str) -> object:
        """Best-effort extraction of a JSON object from an LLM response."""
        fence = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", text, re.DOTALL)
        candidate = fence.group(1) if fence else text
        try:
            return json.loads(candidate)
        except json.JSONDecodeError:
            match = re.search(r"\{.*\}", candidate, re.DOTALL)
            if match:
                try:
                    return json.loads(match.group(0))
                except json.JSONDecodeError:
                    return {}
            return {}

    # ------------------------------------------------------------------
    # Rendering (PIL slides + ffmpeg) — runs in a worker thread
    # ------------------------------------------------------------------

    def _render_video(
        self,
        slides: list[tuple[str, str]],
        prompt: str,
    ) -> Path:
        """Render slides to PNGs in an auto-cleaned temp dir and mux into MP4."""
        from PIL import Image, ImageDraw, ImageFilter, ImageFont

        self._output_dir.mkdir(parents=True, exist_ok=True)
        palettes = [
            ((15, 23, 42), (56, 189, 248), (226, 232, 240)),
            ((30, 27, 75), (129, 140, 248), (224, 231, 255)),
            ((20, 40, 30), (52, 211, 153), (209, 250, 229)),
        ]
        h = abs(hash(prompt)) % len(palettes)

        font_path = _find_font()
        headline_size = 64
        body_size = 36
        try:
            headline_font = (
                ImageFont.truetype(font_path, headline_size)
                if font_path
                else ImageFont.load_default()
            )
            body_font = (
                ImageFont.truetype(font_path, body_size) if font_path else ImageFont.load_default()
            )
        except OSError:
            headline_font = body_font = ImageFont.load_default()

        mp4_id = uuid4()
        mp4_path = self._output_dir / f"{mp4_id}.mp4"

        with tempfile.TemporaryDirectory(prefix="openxagent_video_") as tmpdir:
            out_dir = Path(tmpdir)
            frame_paths: list[Path] = []

            for i, (headline, body) in enumerate(slides):
                bg, accent, text_color = palettes[(h + i) % len(palettes)]
                img = Image.new("RGB", (_WIDTH, _HEIGHT), bg)
                draw = ImageDraw.Draw(img)

                draw.rectangle([0, 0, 12, _HEIGHT], fill=accent)
                glow = Image.new("RGB", (_WIDTH, _HEIGHT), bg)
                gdraw = ImageDraw.Draw(glow)
                gdraw.ellipse(
                    [_WIDTH // 2 - 300, _HEIGHT // 2 - 200, _WIDTH // 2 + 300, _HEIGHT // 2 + 200],
                    fill=accent,
                )
                glow = glow.filter(ImageFilter.GaussianBlur(120))
                img = Image.blend(img, glow, 0.18)
                draw = ImageDraw.Draw(img)

                self._draw_wrapped(
                    draw,
                    headline,
                    headline_font,
                    text_color,
                    box=(120, _HEIGHT // 2 - 140, _WIDTH - 120, _HEIGHT // 2 - 20),
                    align="left",
                )
                if body:
                    self._draw_wrapped(
                        draw,
                        body,
                        body_font,
                        accent,
                        box=(120, _HEIGHT // 2 + 20, _WIDTH - 120, _HEIGHT // 2 + 160),
                        align="left",
                    )
                draw.text(
                    (120, 60),
                    f"{i + 1} / {len(slides)}",
                    font=body_font,
                    fill=text_color,
                )

                frame_path = out_dir / f"slide_{i:03d}.png"
                img.save(frame_path, "PNG")
                frame_paths.append(frame_path)

            cmd: list[str] = ["ffmpeg", "-y", "-loglevel", "error"]
            for fp in frame_paths:
                cmd.extend(["-loop", "1", "-t", str(_SECONDS_PER_SLIDE), "-i", str(fp)])

            concat_inputs = "".join(f"[{i}:v]" for i in range(len(frame_paths)))
            n = len(frame_paths)
            cmd.extend(
                [
                    "-filter_complex",
                    f"{concat_inputs}concat=n={n}:v=1[v]",
                    "-map",
                    "[v]",
                    "-r",
                    str(_FPS),
                    "-c:v",
                    "libx264",
                    "-pix_fmt",
                    "yuv420p",
                    "-crf",
                    "23",
                    str(mp4_path),
                ]
            )

            logger.debug("ffmpeg_video_invoke", cmd=" ".join(cmd[:6]) + " ...")
            result = subprocess.run(  # noqa: S603  # nosec B603
                cmd,
                capture_output=True,
                text=True,
                timeout=120,
                check=False,
            )
            if result.returncode != 0 or not mp4_path.is_file():
                msg = f"ffmpeg failed (rc={result.returncode}): {result.stderr[-500:]}"
                raise RuntimeError(msg)

        return mp4_path

    @staticmethod
    def _draw_wrapped(  # noqa: PLR0917
        draw: ImageDraw.ImageDraw,
        text: str,
        font: ImageFont.FreeTypeFont | ImageFont.ImageFont,
        fill: tuple[int, int, int],
        box: tuple[int, int, int, int],
        align: str = "left",
    ) -> None:
        """Draw word-wrapped text within a bounding box."""
        x0, y0, x1, _y1 = box
        max_w = x1 - x0
        words = text.split()
        lines: list[str] = []
        cur = ""
        for word in words:
            trial = f"{cur} {word}".strip()
            try:
                bbox = font.getbbox(trial)
                w = bbox[2] - bbox[0]
            except AttributeError:
                bbox = draw.textbbox((0, 0), trial, font=font)
                w = bbox[2] - bbox[0]
            if w <= max_w or not cur:
                cur = trial
            else:
                lines.append(cur)
                cur = word
        if cur:
            lines.append(cur)

        y = y0
        for line in lines[:4]:
            draw.text((x0, y), line, font=font, fill=fill, align=align)
            try:
                bbox = font.getbbox(line)
                line_h = int((bbox[3] - bbox[1]) * 1.35)
            except AttributeError:
                bbox = draw.textbbox((0, 0), line, font=font)
                line_h = int((bbox[3] - bbox[1]) * 1.35)
            y += line_h

    # ------------------------------------------------------------------
    # Error helper
    # ------------------------------------------------------------------

    @staticmethod
    def _error_envelope(message: str, idempotency_key: str) -> ToolEnvelope[ImageGenOutput]:
        """Build an error ToolEnvelope for video generation failure."""
        return ToolEnvelope[ImageGenOutput](
            ok=False,
            error=ErrorEnvelope(
                code="video.gen_failed",
                message=message,
                severity="medium",
                retryable=True,
                occurred_at=datetime.now(UTC),
            ),
            cost=CostBreakdown(llm_usd=0.0, media_usd=0.0, total_usd=0.0),
            latency_ms=0,
            idempotency_key=idempotency_key,
            tool_name="ffmpeg.video",
            tool_version="1.0",
        )

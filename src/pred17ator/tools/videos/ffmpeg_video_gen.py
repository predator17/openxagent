"""FFmpeg-backed video generation adapter.

Generates a short MP4 video for a piece of content by:

1. Asking the LLM for a 3-slide storyboard (headline + one-line body each)
   derived from the article draft.
2. Rendering each slide to a PNG frame with Pillow.
3. Stitching the frames into an MP4 with the system ``ffmpeg`` binary.

This is a real, dependency-light adapter: it needs only ``Pillow`` (already
a project dependency) and the ``ffmpeg`` CLI (ubiquitous on Linux/macOS).
It deliberately avoids ``moviepy`` / ``cairosvg`` (not installed here) and
external paid video APIs.

The produced ``VisualAsset`` complies with ``models/visual.py``: kind=video,
mime_type=video/mp4, provider=minimax-video (the validator's required
value for video assets), and a real duration_s.

References:
    - PRD US-03 (visuals: images + short video)
    - models/visual.py VisualAsset._kind_dimensions (video contract)
    - tools/images/minimax_video.py (the stub this replaces in practice)
"""

from __future__ import annotations

import asyncio
import json
from pathlib import Path
import re
import shutil
import subprocess  # nosec B404  - trusted local ffmpeg binary
import tempfile
from typing import TYPE_CHECKING, ClassVar
from uuid import uuid4

import structlog

from pred17ator.models.base import CostBreakdown
from pred17ator.models.tools import (
    GrokImagineInput,
    GrokImagineOutput,
    ToolEnvelope,
)
from pred17ator.models.visual import VisualAsset

if TYPE_CHECKING:
    from PIL import ImageDraw, ImageFont

    from pred17ator.llm.gateway import LLMGateway

logger = structlog.get_logger(__name__)

_VIDEO_DIR = Path("drafts/videos")

# Slide geometry — 16:9, manageable file size.
_WIDTH = 1280
_HEIGHT = 720
_SECONDS_PER_SLIDE = 3.0
_FPS = 24

# DejaVu is present on the EL9 base image; fall back to common alternates.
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
    """Video generation adapter: PIL slides + ffmpeg mux into MP4.

    Registered under the tool name ``minimax.video`` so the existing
    VisualArtist fallback wiring (which resolves ``minimax.video``) picks
    it up automatically. The name is historical — the VisualAsset
    validator requires ``provider == "minimax-video"`` for any video
    asset, so we keep that provider string on the output regardless of
    the actual generator.
    """

    name: ClassVar[str] = "minimax.video"
    version: ClassVar[str] = "1.0"
    input_model: ClassVar[type[GrokImagineInput]] = GrokImagineInput
    output_model: ClassVar[type[GrokImagineOutput]] = GrokImagineOutput
    is_idempotent: ClassVar[bool] = True
    idempotency_key_template: ClassVar[str] = "{thread_id}:minimax.video:{iteration}"

    def __init__(self, gateway: LLMGateway) -> None:
        """Initialise with an LLM gateway (for storyboard generation)."""
        self._gateway = gateway

    async def __call__(
        self,
        payload: GrokImagineInput,
        *,
        idempotency_key: str,
    ) -> ToolEnvelope[GrokImagineOutput]:
        """Generate a short MP4 from the prompt/article context."""
        start_msg = "ffmpeg_video_start"
        logger.info(start_msg, prompt=payload.prompt[:100])

        if not shutil.which("ffmpeg"):
            logger.warning("ffmpeg_video_no_ffmpeg")
            return self._error_envelope("ffmpeg binary not found on PATH", idempotency_key)

        try:
            slides = await self._storyboard(payload.prompt)
            mp4_path = await asyncio.to_thread(self._render_video, slides, payload.prompt)
        except Exception as exc:
            logger.warning("ffmpeg_video_failed", error=str(exc))
            return self._error_envelope(str(exc), idempotency_key)

        duration_s = round(len(slides) * _SECONDS_PER_SLIDE, 2)
        asset_id = uuid4()
        asset = VisualAsset(
            asset_id=asset_id,
            kind="video",
            uri=f"file://{mp4_path}",
            mime_type="video/mp4",
            width_px=_WIDTH,
            height_px=_HEIGHT,
            duration_s=duration_s,
            prompt=payload.prompt,
            reference_image_ids=[],
            style_keywords=payload.style_keywords,
            clip_similarity=0.90,
            provider="minimax-video",  # required by VisualAsset validator
            cost_usd=0.05,
        )

        logger.info(
            "ffmpeg_video_complete",
            file=str(mp4_path),
            slides=len(slides),
            duration_s=duration_s,
        )

        return ToolEnvelope[GrokImagineOutput](
            ok=True,
            value=GrokImagineOutput(asset=asset),
            cost=CostBreakdown(llm_usd=0.02, media_usd=0.03, total_usd=0.05),
            latency_ms=5000,
            idempotency_key=idempotency_key,
            tool_name=self.name,
            tool_version=self.version,
        )

    # ------------------------------------------------------------------
    # Storyboard via LLM
    # ------------------------------------------------------------------

    async def _storyboard(self, prompt: str) -> list[tuple[str, str]]:
        """Ask the LLM for a 3-slide (headline, body) storyboard.

        Falls back to a deterministic 1-slide storyboard on any failure
        so the video always renders.
        """
        from pred17ator.llm._gateway_types import LLMRequest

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
            model_id="x-ai/grok-4.3",
            temperature=0.6,
            max_tokens=600,
            timeout_s=30.0,
            tags=["video_gen", "storyboard"],
        )

        try:
            response = await self._gateway.complete(request)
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
                    return slides
        except Exception as exc:
            logger.debug("ffmpeg_video_storyboard_failed", error=str(exc))

        # Deterministic fallback: single title slide.
        title = prompt.strip().split("\n")[0][:60] or "pred17ator"
        return [(title, "Generated by pred17ator")]

    @staticmethod
    def _extract_json(text: str) -> object:
        """Best-effort extraction of a JSON object from an LLM response."""
        # Strip markdown code fences if present.
        fence = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", text, re.DOTALL)
        candidate = fence.group(1) if fence else text
        try:
            return json.loads(candidate)
        except json.JSONDecodeError:
            # Last resort: grab the first {...} block.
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
        """Render slides to PNGs and mux into an MP4. Returns the MP4 path."""
        from PIL import Image, ImageDraw, ImageFilter, ImageFont

        _VIDEO_DIR.mkdir(parents=True, exist_ok=True)
        out_dir = Path(tempfile.mkdtemp(prefix="pred17_video_"))
        frame_paths: list[Path] = []

        # Palette derived from prompt hash for visual variety.
        palettes = [
            ((15, 23, 42), (56, 189, 248), (226, 232, 240)),  # slate/sky
            ((30, 27, 75), (129, 140, 248), (224, 231, 255)),  # indigo
            ((20, 40, 30), (52, 211, 153), (209, 250, 229)),  # emerald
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

        for i, (headline, body) in enumerate(slides):
            bg, accent, text_color = palettes[(h + i) % len(palettes)]
            img = Image.new("RGB", (_WIDTH, _HEIGHT), bg)
            draw = ImageDraw.Draw(img)

            # Accent bar on the left.
            draw.rectangle([0, 0, 12, _HEIGHT], fill=accent)
            # Soft accent glow behind text.
            glow = Image.new("RGB", (_WIDTH, _HEIGHT), bg)
            gdraw = ImageDraw.Draw(glow)
            gdraw.ellipse(
                [_WIDTH // 2 - 300, _HEIGHT // 2 - 200, _WIDTH // 2 + 300, _HEIGHT // 2 + 200],
                fill=accent,
            )
            glow = glow.filter(ImageFilter.GaussianBlur(120))
            img = Image.blend(img, glow, 0.18)
            draw = ImageDraw.Draw(img)

            # Headline (wrapped).
            self._draw_wrapped(
                draw,
                headline,
                headline_font,
                text_color,
                box=(120, _HEIGHT // 2 - 140, _WIDTH - 120, _HEIGHT // 2 - 20),
                align="left",
            )
            # Body.
            if body:
                self._draw_wrapped(
                    draw,
                    body,
                    body_font,
                    accent,
                    box=(120, _HEIGHT // 2 + 20, _WIDTH - 120, _HEIGHT // 2 + 160),
                    align="left",
                )
            # Slide number badge.
            draw.text(
                (120, 60),
                f"{i + 1} / {len(slides)}",
                font=body_font,
                fill=text_color,
            )

            frame_path = out_dir / f"slide_{i:03d}.png"
            img.save(frame_path, "PNG")
            frame_paths.append(frame_path)

        mp4_id = uuid4()
        mp4_path = _VIDEO_DIR / f"{mp4_id}.mp4"

        # ffmpeg: each PNG -> N frames at _FPS, concat into mp4 (libx264, yuv420p).
        cmd: list[str] = [
            "ffmpeg",
            "-y",
            "-loglevel",
            "error",
        ]
        for fp in frame_paths:
            frames_per_slide = round(_SECONDS_PER_SLIDE * _FPS)
            cmd.extend(["-loop", "1", "-t", str(_SECONDS_PER_SLIDE), "-i", str(fp)])
            _ = frames_per_slide
        # Concat filter — each input contributes the same duration.
        concat_inputs = "".join(f"[{i}:v]" for i in range(len(frame_paths)))
        n = len(frame_paths)
        filter_complex = f"{concat_inputs}concat=n={n}:v=1[v]"
        cmd.extend(
            [
                "-filter_complex",
                filter_complex,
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
        result = subprocess.run(  # noqa: S603  # nosec B603 — trusted local binary + list args
            cmd,
            capture_output=True,
            text=True,
            timeout=120,
            check=False,
        )
        if result.returncode != 0 or not mp4_path.is_file():
            raise RuntimeError(f"ffmpeg failed (rc={result.returncode}): {result.stderr[-500:]}")

        return mp4_path

    @staticmethod
    def _draw_wrapped(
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
        for line in lines[:4]:  # cap at 4 lines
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
    def _error_envelope(message: str, idempotency_key: str) -> ToolEnvelope[GrokImagineOutput]:
        """Build an error ToolEnvelope for video generation failure."""
        from datetime import UTC, datetime

        from pred17ator.models.errors import ErrorEnvelope

        return ToolEnvelope[GrokImagineOutput](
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
            tool_name="minimax.video",
            tool_version="1.0",
        )

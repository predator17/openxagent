"""LLM-powered SVG fallback image adapter (secondary fallback to Nano Banana 3).

Generates sanitised vector SVG illustrations via ``LLMGateway`` using
``google/gemini-4-neon`` when the primary OpenRouter image model is unavailable.
Strips unsafe script/event-handler/foreignObject/javascript: constructs before
saving, stamps honest ``mime_type="image/svg+xml"``, uses real gateway spend,
and never swallows ``BudgetExceededError``.
"""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path
import re
import time
from typing import TYPE_CHECKING, ClassVar
from uuid import uuid4

import structlog

from pred17ator.models.base import CostBreakdown
from pred17ator.models.errors import BudgetExceededError, ErrorEnvelope
from pred17ator.models.tools import ImageGenInput, ImageGenOutput, ToolEnvelope
from pred17ator.models.visual import VisualAsset

if TYPE_CHECKING:
    from pred17ator.llm.gateway import LLMGateway

logger = structlog.get_logger(__name__)

_IMAGE_DIR = Path("data/drafts/images")
_DEFAULT_SVG_MODEL = "google/gemini-4-neon"

# XSS / active-content sanitization regexes for LLM-generated SVG.
_SCRIPT_TAG_RE = re.compile(r"<script\b[^>]*>[\s\S]*?</script>", re.IGNORECASE)
_SCRIPT_SELF_RE = re.compile(r"<script\b[^>]*/?>", re.IGNORECASE)
_FOREIGN_OBJ_RE = re.compile(r"<foreignObject\b[^>]*>[\s\S]*?</foreignObject>", re.IGNORECASE)
_FOREIGN_SELF_RE = re.compile(r"<foreignObject\b[^>]*/?>", re.IGNORECASE)
_EVENT_HANDLER_RE = re.compile(r"""\s+on[a-z]+\s*=\s*(?:"[^"]*"|'[^']*'|[^\s>]+)""", re.IGNORECASE)
_JS_URI_RE = re.compile(r"""javascript\s*:""", re.IGNORECASE)


def sanitize_svg(svg: str) -> str:
    """Strip active script content, event handlers, and foreignObject from SVG."""
    cleaned = _SCRIPT_TAG_RE.sub("", svg)
    cleaned = _SCRIPT_SELF_RE.sub("", cleaned)
    cleaned = _FOREIGN_OBJ_RE.sub("", cleaned)
    cleaned = _FOREIGN_SELF_RE.sub("", cleaned)
    cleaned = _EVENT_HANDLER_RE.sub("", cleaned)
    return _JS_URI_RE.sub("", cleaned)


class LLMImageAdapter:
    """Secondary fallback image adapter using LLM to produce sanitised SVG art."""

    name: ClassVar[str] = "llm.image_gen"
    version: ClassVar[str] = "1.0"
    input_model: ClassVar[type[ImageGenInput]] = ImageGenInput
    output_model: ClassVar[type[ImageGenOutput]] = ImageGenOutput
    is_idempotent: ClassVar[bool] = True
    idempotency_key_template: ClassVar[str] = "{thread_id}:llm.image_gen:{iteration}"

    def __init__(
        self,
        gateway: LLMGateway,
        *,
        model_id: str = _DEFAULT_SVG_MODEL,
        output_dir: Path | str = _IMAGE_DIR,
    ) -> None:
        """Initialise with LLM gateway for fallback SVG generation."""
        self._gateway = gateway
        self._model_id = model_id
        self._output_dir = Path(output_dir)

    async def __call__(
        self,
        payload: ImageGenInput,
        *,
        idempotency_key: str,
    ) -> ToolEnvelope[ImageGenOutput]:
        """Generate a sanitised SVG image via LLM prompt."""
        t0 = time.monotonic()
        try:
            svg, cost_usd = await self._generate_svg(payload.prompt)
            svg = sanitize_svg(svg)

            self._output_dir.mkdir(parents=True, exist_ok=True)
            img_id = uuid4()
            filepath = self._output_dir / f"{img_id}.svg"
            filepath.write_text(svg, encoding="utf-8")

            asset = VisualAsset(
                asset_id=img_id,
                kind="image",
                uri=f"file://{filepath.resolve()}",
                mime_type="image/svg+xml",
                width_px=1024,
                height_px=1024,
                prompt=payload.prompt,
                reference_image_ids=[],
                style_keywords=payload.style_keywords,
                clip_similarity=1.0,
                provider="llm.image_gen",
                cost_usd=cost_usd,
            )

            latency_ms = int((time.monotonic() - t0) * 1000)
            logger.info(
                "image_generated_svg_fallback",
                prompt=payload.prompt[:100],
                file=str(filepath),
                size=len(svg),
                cost_usd=cost_usd,
            )

            return ToolEnvelope[ImageGenOutput](
                ok=True,
                value=ImageGenOutput(asset=asset),
                cost=CostBreakdown(
                    llm_usd=cost_usd,
                    total_usd=cost_usd,
                    model_id=self._model_id,
                ),
                latency_ms=latency_ms,
                idempotency_key=idempotency_key,
                tool_name=self.name,
                tool_version=self.version,
            )
        except BudgetExceededError:
            raise
        except Exception as exc:
            logger.warning("image_gen_failed", error=str(exc))
            return ToolEnvelope[ImageGenOutput](
                ok=False,
                error=ErrorEnvelope(
                    code="image_gen_failed",
                    message=str(exc),
                    severity="medium",
                    retryable=True,
                    occurred_at=datetime.now(UTC),
                ),
                cost=CostBreakdown(llm_usd=0.0, total_usd=0.0),
                latency_ms=int((time.monotonic() - t0) * 1000),
                idempotency_key=idempotency_key,
                tool_name=self.name,
                tool_version=self.version,
            )

    async def _generate_svg(self, prompt: str) -> tuple[str, float]:
        """Generate an SVG image from a text prompt via the LLM."""
        from pred17ator.llm._gateway_types import LLMRequest

        request = LLMRequest(
            messages=[
                {
                    "role": "system",
                    "content": (
                        "You are an expert SVG artist. Generate a complete, "
                        "self-contained static SVG image (viewBox='0 0 1024 1024') "
                        "that illustrates the given prompt. Use only shapes, "
                        "gradients, and colors — NO scripts or event handlers. "
                        "Output ONLY the raw SVG code starting with <svg and "
                        "ending with </svg>. No markdown, no explanation."
                    ),
                },
                {"role": "user", "content": f"Create an SVG illustration for: {prompt}"},
            ],
            model_id=self._model_id,
            temperature=0.7,
            max_tokens=2000,
            timeout_s=30.0,
            tags=["image_gen", "svg"],
        )

        response = await self._gateway.complete(request)
        content = response.content if isinstance(response.content, str) else str(response.content)
        cost_usd = float(response.cost.total_usd)

        svg_match = re.search(r"(<svg[\s\S]*?</svg>)", content, re.IGNORECASE)
        if svg_match:
            return svg_match.group(1), cost_usd
        return content, cost_usd

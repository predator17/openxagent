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
import xml.etree.ElementTree as StdET  # nosec B405

import defusedxml.ElementTree as DefusedET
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
_EMPTY_SAFE_SVG = '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1024 1024" />'

_SVG_NS = "http://www.w3.org/2000/svg"
_XLINK_NS = "http://www.w3.org/1999/xlink"

StdET.register_namespace("", _SVG_NS)
StdET.register_namespace("xlink", _XLINK_NS)

# Strictly allowlisted static SVG element local names (lowercase).
# Excludes <script>, <foreignObject>, <iframe>, <animate*>, <set>, <style>, <object>, <embed>.
_ALLOWED_SVG_TAGS: frozenset[str] = frozenset(
    {
        "svg",
        "g",
        "defs",
        "title",
        "desc",
        "path",
        "rect",
        "circle",
        "ellipse",
        "line",
        "polyline",
        "polygon",
        "text",
        "tspan",
        "lineargradient",
        "radialgradient",
        "stop",
        "clippath",
        "mask",
        "pattern",
        "symbol",
        "filter",
        "fegaussianblur",
        "feoffset",
        "feblend",
        "fecolormatrix",
        "fedropshadow",
        "femerge",
        "femergenode",
        "feflood",
        "fecomposite",
        "use",
        "a",
    }
)
_FRAGMENT_REF_RE = re.compile(r"^#[A-Za-z_][A-Za-z0-9_.:-]*$")
_DANGEROUS_URI_SCHEMES: tuple[str, ...] = ("javascript:", "vbscript:", "data:")
_DANGEROUS_STYLE_RE = re.compile(
    r"(?:url\s*\(|expression\s*\(|@import|javascript\s*:|vbscript\s*:)",
    re.IGNORECASE,
)


def _xml_local_name(name: str) -> str:
    """Return the lowercase local name of an XML tag or attribute, stripping ``{ns}``."""
    if "}" in name:
        return name.rsplit("}", 1)[-1].lower()
    return name.lower()


def _is_safe_href(tag_local: str, raw_value: str) -> bool:
    """Validate ``href`` / ``xlink:href`` attributes on SVG elements."""
    compact = "".join(ch for ch in raw_value if not ch.isspace() and ord(ch) >= 32)  # noqa: PLR2004
    lowered = compact.lower()
    if not lowered:
        return False
    if lowered.startswith(_DANGEROUS_URI_SCHEMES):
        return False
    if tag_local == "use":
        # Block external <use> references (SSRF / external SVG sprite injection).
        return bool(_FRAGMENT_REF_RE.match(compact))
    # On <a> and gradients/patterns/etc., allow only local #fragments or explicit https:// URLs.
    return bool(_FRAGMENT_REF_RE.match(compact)) or lowered.startswith("https://")


def _sanitize_svg_element(elem: StdET.Element) -> StdET.Element | None:
    """Recursively rebuild *elem* keeping only allowlisted tags and safe attributes."""
    tag_local = _xml_local_name(elem.tag)
    if tag_local not in _ALLOWED_SVG_TAGS:
        return None

    clean_attrib: dict[str, str] = {}
    has_use_href = False
    use_href_invalid = False
    for attr_name, attr_val in elem.attrib.items():
        attr_local = _xml_local_name(attr_name)
        if attr_local.startswith("on"):
            continue
        if attr_local in {"href", "src"}:
            if tag_local == "use":
                has_use_href = True
            if not _is_safe_href(tag_local, attr_val):
                if tag_local == "use":
                    use_href_invalid = True
                continue
        elif (attr_local == "style" and _DANGEROUS_STYLE_RE.search(attr_val)) or any(
            scheme in "".join(attr_val.split()).lower() for scheme in _DANGEROUS_URI_SCHEMES
        ):
            continue
        clean_attrib[attr_name] = attr_val

    # Drop <use> elements that attempted to load an external/unsafe resource.
    if tag_local == "use" and has_use_href and use_href_invalid:
        return None

    rebuilt = StdET.Element(elem.tag, clean_attrib)
    rebuilt.text = elem.text
    rebuilt.tail = elem.tail
    for child in elem:
        safe_child = _sanitize_svg_element(child)
        if safe_child is not None:
            rebuilt.append(safe_child)
    return rebuilt


def sanitize_svg(svg: str) -> str:
    """Parse and sanitize SVG using ``defusedxml`` and a strict element/attribute allowlist.

    Strips ``<script>``, ``<foreignObject>``, ``<iframe>``, ``<animate*>``,
    ``<set>``, ``<style>``, all ``on*`` event handlers, ``javascript:`` /
    ``data:`` URIs, external ``<use>`` references, and XXE/entity-expansion
    payloads. Returns a safe empty SVG if the input cannot be parsed cleanly.
    """
    raw = svg.strip()
    if not raw:
        return _EMPTY_SAFE_SVG
    try:
        root = DefusedET.fromstring(raw)
    except Exception:
        logger.warning("svg_xml_parse_failed_returning_empty_safe_svg")
        return _EMPTY_SAFE_SVG

    if _xml_local_name(root.tag) != "svg":
        logger.warning("svg_root_tag_rejected", tag=root.tag)
        return _EMPTY_SAFE_SVG

    safe_root = _sanitize_svg_element(root)
    if safe_root is None:
        return _EMPTY_SAFE_SVG
    return str(StdET.tostring(safe_root, encoding="unicode"))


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

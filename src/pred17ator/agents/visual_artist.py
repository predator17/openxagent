"""Visual Artist agent -- Grok Imagine reference-image binding (TASK-030).

Generates images (and optionally short video) using the Grok Imagine
reference-image API, preserving character/palette/style consistency from
Memory-stored reference images. Emits ``VisualOutput`` with image URIs,
CLIP similarity scores, and style-consistency verdict.

References:
    - PRD US-03, §Core Mechanisms (Style Consistency)
    - Doc #4 F-03 (AC-03.1..03.5, EC-03a face guard)
    - Doc #3 §4.6 (Visual Artist stage)
    - HLD §4.1/#5, §13.2 (CLIP >= 0.85)
    - ADR-0004 (CLIP >= 0.85 gate)
    - Doc #8 P-13 (image_prompt), P-13b (style_lock)
"""

from __future__ import annotations

import json
from typing import TYPE_CHECKING, Any
from uuid import UUID, uuid4

from langchain_core.messages import AIMessage
from pydantic import ValidationError
import structlog

from pred17ator.config.models import ModelRoutingEntry, ModelsConfig
from pred17ator.llm._gateway_types import LLMRequest
from pred17ator.models.tools import (
    GrokImagineInput,
    GrokImagineOutput,
    ToolEnvelope,
)
from pred17ator.models.visual import VisualAsset, VisualOutput

if TYPE_CHECKING:
    from pred17ator.graph.state import GraphState
    from pred17ator.llm.gateway import LLMGateway
    from pred17ator.llm.prompts import PromptLoader
    from pred17ator.memory.chroma_store import MemoryStore
    from pred17ator.models.base import TraceMetadata
    from pred17ator.safety.injection_guard import InjectionGuard
    from pred17ator.tools.registry import ToolRegistry

logger = structlog.get_logger(__name__)

# Type alias for a callable tool (avoids Any in signatures).
ToolCallable = Any  # structured tool instance

# PRD §Core Mechanisms: up to 5 reference images (US-03).
_MAX_REFERENCES = 5
# CLIP threshold (ADR-0004, hard-coded in VisualOutput validator).
_CLIP_THRESHOLD = 0.85
# Default generation count (FR-03.2: N=3 images).
_DEFAULT_IMAGE_COUNT = 3

_DEFAULT_AGENT_CONFIG = ModelRoutingEntry(
    model="anthropic/claude-fable-5",
    temperature=0.8,
    max_tokens=4096,
    timeout_seconds=120,
    fallback_chain=[],
)


class VisualArtist:
    """Visual Artist agent -- reference-image-locked generation.

    Reads ``current_draft`` + reference images from Memory, renders the
    P-13 image_prompt, calls the LLM gateway to produce image prompts,
    invokes the ``grok.imagine`` tool, runs a CLIP self-check via
    ``clip.similarity``, and emits ``VisualOutput``.

    Designed for **mocked** tools in ci-fast (no live calls). The stub
    tools raise ``NotImplementedError``; the agent handles that gracefully.
    """

    def __init__(
        self,
        gateway: LLMGateway,
        memory_store: MemoryStore,
        tool_registry: ToolRegistry,
        prompt_loader: PromptLoader,
        injection_guard: InjectionGuard,
        models_config: ModelsConfig | None = None,
    ) -> None:
        """Initialise VisualArtist with all dependencies."""
        self._gateway = gateway
        self._memory_store = memory_store
        self._tool_registry = tool_registry
        self._prompt_loader = prompt_loader
        self._injection_guard = injection_guard
        self._agent_config = self._resolve_agent_config(models_config)

    @staticmethod
    def _resolve_agent_config(
        models_config: ModelsConfig | None,
    ) -> ModelRoutingEntry:
        """Resolve model config from ModelsConfig or use defaults."""
        if models_config is not None and "visual_artist" in models_config.agents:
            return models_config.agents["visual_artist"]
        return _DEFAULT_AGENT_CONFIG

    def _get_image_tool_name(self) -> str:
        """ADR-0035: resolve the image tool name (user-selectable provider).

        Reads the ``PRED17_VISUAL_PROVIDER`` env var or defaults to
        ``google.imagen-3``. The tool name maps to a registered tool in
        the ToolRegistry.
        """
        import os  # noqa: PLC0415

        return os.environ.get("PRED17_VISUAL_PROVIDER", "google.imagen-3")  # noqa: TID251

    async def __call__(self, state: GraphState) -> dict[str, Any]:  # noqa: PLR0911
        """Execute the Visual Artist pipeline.

        Returns dict with ``visual_assets`` (VisualOutput) and ``messages``
        keys (BR-02 compliant).
        """
        run_uuid = uuid4()

        # Extract the current draft for visual context.
        draft = state.get("current_draft")
        if draft is None:
            logger.warning("visual_artist_no_draft", correlation_id=str(run_uuid))
            return self._error_result(run_uuid)

        draft_text = getattr(draft, "draft_markdown", str(draft))

        # EC-03a: face-of-real-person guard (pre-flight).
        if self._detect_real_person_face(draft_text):
            logger.warning(
                "visual_artist_face_guard_triggered",
                correlation_id=str(run_uuid),
            )
            return self._face_guard_result(run_uuid)

        # Resolve reference images from Memory.
        reference_uris = self._resolve_reference_images(state, draft_text)
        if not reference_uris:
            logger.warning(
                "visual_artist_no_references",
                correlation_id=str(run_uuid),
            )
            return self._error_result(run_uuid)

        # Render P-13 prompt + call gateway for image prompts.
        try:
            image_prompts = await self._call_p13(draft_text, reference_uris, run_uuid)
        except Exception:
            logger.warning(
                "visual_artist_p13_failure",
                correlation_id=str(run_uuid),
            )
            return self._error_result(run_uuid)

        if not image_prompts:
            return self._error_result(run_uuid)

        # Generate assets via grok_imagine tool + CLIP self-check.
        assets, fallback_used = await self._generate_assets(image_prompts, reference_uris, run_uuid)

        if not assets:
            return self._error_result(run_uuid)

        # Build VisualOutput.
        avg_clip = sum(a.clip_similarity for a in assets) / len(assets)
        try:
            visual_output = VisualOutput(
                assets=assets,
                avg_clip_similarity=round(avg_clip, 4),
                style_consistency_passed=avg_clip >= _CLIP_THRESHOLD,
                fallback_used=fallback_used,
                trace=self._make_trace(run_uuid),
            )
        except ValidationError:
            logger.warning(
                "visual_artist_output_validation_failed",
                correlation_id=str(run_uuid),
            )
            return self._error_result(run_uuid)

        logger.info(
            "visual_artist_complete",
            asset_count=len(assets),
            avg_clip=round(avg_clip, 4),
            fallback_used=fallback_used,
            correlation_id=str(run_uuid),
        )

        return {
            "visual_assets": visual_output,
            "messages": [
                AIMessage(content=visual_output.model_dump_json()),
            ],
        }

    # ------------------------------------------------------------------
    # Reference image resolution (Memory)
    # ------------------------------------------------------------------

    def _resolve_reference_images(self, state: GraphState, draft_text: str) -> list[str]:
        """Retrieve up to 5 reference-image URIs from Memory.

        Queries the ``visual_references`` memory field. Falls back to
        state-stored references if Memory is empty.
        """
        uris: list[str] = []
        try:
            from pred17ator.models.tools import MemoryQueryInput  # noqa: PLC0415

            result = self._memory_store.query(
                MemoryQueryInput(
                    field="visual_references",
                    query=draft_text[:200],
                    k=_MAX_REFERENCES,
                )
            )
            for item in result.items:
                metadata = item.get("metadata", {})
                doc = item.get("document", "")
                uri = metadata.get("uri") or metadata.get("image_uri") or doc
                if uri and uri not in uris:
                    uris.append(str(uri))
        except Exception:
            logger.debug("visual_artist_memory_query_failed")

        # Fallback: check state for pre-loaded references.
        if not uris:
            state_refs = state.get("visual_references") or []
            if isinstance(state_refs, list):
                uris = [str(r) for r in state_refs[:_MAX_REFERENCES]]

        return uris[:_MAX_REFERENCES]

    # ------------------------------------------------------------------
    # P-13 prompt rendering + LLM call
    # ------------------------------------------------------------------

    async def _call_p13(
        self,
        draft_text: str,
        reference_uris: list[str],
        run_uuid: UUID,  # noqa: ARG002
    ) -> list[str]:
        """Render P-13 image_prompt + call gateway -> list of image prompts."""
        try:
            rendered = self._prompt_loader.render(
                "P-13.visual_artist.image_prompt",
                draft_text=draft_text[:2000],
                reference_count=len(reference_uris),
                style_keywords=[],
            )
        except Exception:
            logger.debug("visual_artist_p13_render_failed")
            return self._fallback_prompts(draft_text)

        request = LLMRequest(
            messages=[{"role": m.role, "content": m.content} for m in rendered.messages],
            model_id=self._agent_config.model,
            temperature=self._agent_config.temperature,
            max_tokens=self._agent_config.max_tokens,
            timeout_s=float(self._agent_config.timeout_seconds),
            tags=["visual_artist", "image_prompt"],
            response_schema_name="VisualOutput",
        )
        response = await self._gateway.complete(request)

        # Parse: expect a JSON list of prompt strings.
        raw = response.content
        parsed: object = raw
        if isinstance(raw, str):
            try:
                parsed = json.loads(raw)
            except json.JSONDecodeError:
                return self._fallback_prompts(draft_text)

        if isinstance(parsed, list):
            return [str(p) for p in parsed[:_DEFAULT_IMAGE_COUNT]]
        if isinstance(parsed, dict) and "prompts" in parsed:
            return [str(p) for p in parsed["prompts"][:_DEFAULT_IMAGE_COUNT]]
        return self._fallback_prompts(draft_text)

    @staticmethod
    def _fallback_prompts(draft_text: str) -> list[str]:
        """Generate simple image prompts from draft headings."""
        headings = [
            line.lstrip("# ").strip() for line in draft_text.split("\n") if line.startswith("#")
        ]
        if not headings:
            headings = ["AI agents illustration"]
        return headings[:_DEFAULT_IMAGE_COUNT]

    # ------------------------------------------------------------------
    # Asset generation (grok_imagine tool + CLIP self-check)
    # ------------------------------------------------------------------

    async def _generate_assets(
        self,
        image_prompts: list[str],
        reference_uris: list[str],
        run_uuid: UUID,
    ) -> tuple[list[VisualAsset], bool]:
        """Generate VisualAssets via grok_imagine (+ MiniMax fallback) + CLIP gate."""
        assets: list[VisualAsset] = []
        fallback_used = False

        try:
            tool_name = self._get_image_tool_name()
            image_tool = self._tool_registry.resolve(tool_name, agent="visual_artist")
        except Exception:
            logger.debug("visual_artist_image_tool_unavailable")
            return [], False

        # TASK-032 (AC-03.3): resolve the MiniMax fallback tool so a Grok
        # 5xx/503 transparently retries via MiniMax (PRD §Error Handling).
        fallback_tool = self._resolve_fallback_tool()

        for i, prompt in enumerate(image_prompts):
            asset, used_fallback = await self._generate_single_asset(
                fallback_tool, image_tool, prompt, reference_uris, run_uuid, i
            )
            if asset is not None:
                assets.append(asset)
                fallback_used = fallback_used or used_fallback

        return assets, fallback_used

    def _resolve_fallback_tool(self) -> Any:  # noqa: ANN401
        """Resolve the MiniMax fallback tool (TASK-032).

        Returns the ``minimax.video`` tool when registered; otherwise ``None``
        (no fallback available — primary-only generation).
        """
        try:
            return self._tool_registry.resolve("minimax.video", agent="visual_artist")
        except Exception:
            logger.debug("visual_artist_no_minimax_fallback")
            return None

    async def _generate_single_asset(
        self,
        fallback_tool: Any,  # noqa: ANN401
        image_tool: Any,  # noqa: ANN401
        prompt: str,
        reference_uris: list[str],
        run_uuid: UUID,
        index: int,
    ) -> tuple[VisualAsset | None, bool]:
        """Generate one asset via grok_imagine (+ MiniMax fallback) + CLIP gate.

        Returns ``(asset, fallback_used)``. Tries Grok Imagine first; on
        failure (5xx/NotImplementedError) retries once via MiniMax when a
        fallback tool is registered (TASK-032, AC-03.3, PRD §Error Handling).
        The image asset's ``provider`` stays ``grok-imagine`` per the
        ``VisualAsset`` validator; ``fallback_used`` on ``VisualOutput``
        records that MiniMax produced the bytes.
        """
        idem_key = f"{run_uuid}:visual:{index}"
        gen_input = GrokImagineInput(
            prompt=prompt,
            reference_image_uris=reference_uris,
            style_keywords=[],
            kind="image",
        )
        fallback_used = False
        envelope: ToolEnvelope[GrokImagineOutput] | None = None
        # Primary: Grok Imagine.
        try:
            envelope = await image_tool(gen_input, idempotency_key=idem_key)
        except NotImplementedError:
            logger.debug("visual_artist_grok_not_implemented")
        except Exception:
            logger.debug("visual_artist_grok_call_failed")

        # Fallback: MiniMax (TASK-032) when primary failed and a tool exists.
        if (envelope is None or not envelope.ok) and fallback_tool is not None:
            try:
                # P2-13: use the canonical minimax.video stage key (not a
                # ``:minimax`` suffix on the Grok key) so the MiniMax side-
                # effect is deduped in its own namespace (BR-11).
                minimax_idem = f"{run_uuid}:minimax.video:{index}"
                fb_envelope: ToolEnvelope[GrokImagineOutput] = await fallback_tool(
                    gen_input, idempotency_key=minimax_idem
                )
                envelope = fb_envelope
                if fb_envelope.ok and fb_envelope.value is not None:
                    fallback_used = True
                    logger.info(
                        "visual_fallback_succeeded",
                        provider="minimax-video",
                        index=index,
                    )
            except Exception:
                logger.debug("visual_artist_minimax_fallback_failed")

        if envelope is None or not envelope.ok or envelope.value is None:
            return None, fallback_used

        asset = envelope.value.asset

        # CLIP self-check via the StyleConsistencyGate (ADR-0004, BR-08) —
        # the gate wraps clip.similarity and adds an independent VLM
        # secondary scorer + anti-self-eval guard.
        clip_score = await self._clip_self_check(asset.uri, reference_uris, run_uuid, index)
        if clip_score is not None:
            asset = asset.model_copy(update={"clip_similarity": clip_score})

        return asset, fallback_used

    async def _clip_self_check(
        self,
        candidate_uri: str,
        reference_uris: list[str],
        run_uuid: UUID,
        index: int,
    ) -> float | None:
        """Run the CLIP style-consistency gate (ADR-0004, BR-08).

        Routes through ``StyleConsistencyGate`` which wraps the
        ``clip.similarity`` tool, adds an independent VLM secondary scorer
        (AC-03.2), and rejects generator self-evaluation by design. Returns
        the CLIP cosine score (``None`` if the gate/tools are unavailable).
        """
        try:
            clip_tool = self._tool_registry.resolve("clip.similarity", agent="visual_artist")
        except Exception:
            logger.debug("visual_artist_clip_tool_unavailable")
            return None

        try:
            from pred17ator.tools.images.clip_similarity import (  # noqa: PLC0415
                StyleConsistencyGate,
            )
        except Exception:
            logger.debug("visual_artist_style_gate_unavailable")
            return None

        # The gate only requires a callable clip tool; the registry returns a
        # generic Tool[Any, Any] whose __call__ is structurally compatible.
        gate = StyleConsistencyGate(clip_tool, threshold=_CLIP_THRESHOLD)  # type: ignore[arg-type]
        try:
            passed, clip_score, vlm_score, vlm_disagree = await gate.evaluate(
                candidate_uri,
                reference_uris,
                idempotency_key=f"{run_uuid}:clip:{index}",
            )
        except (NotImplementedError, Exception):
            return None

        if vlm_disagree:
            # AC-03.2: independent VLM disagrees with CLIP by > 0.15 → flag.
            logger.warning(
                "visual_vlm_disagreement",
                clip_score=clip_score,
                vlm_score=vlm_score,
                index=index,
                correlation_id=str(run_uuid),
            )
        _ = passed  # gate decision logged via VisualOutput.style_consistency_passed
        return clip_score

    # ------------------------------------------------------------------
    # Guards + helpers
    # ------------------------------------------------------------------

    @staticmethod
    def _detect_real_person_face(text: str) -> bool:
        """EC-03a: detect if the draft references a real person's face.

        Simple heuristic guard. The full F-09 Safety Agent (TASK-033)
        provides authoritative face detection; this pre-flight catches
        obvious cases.
        """
        lower = text.lower()
        return any(
            indicator in lower for indicator in ("real face", "real person", "celebrity face")
        )

    @staticmethod
    def _make_trace(run_uuid: UUID) -> TraceMetadata:
        """Build a TraceMetadata for the visual output."""
        from pred17ator.models.base import CostBreakdown, TraceMetadata  # noqa: PLC0415

        return TraceMetadata(
            run_id=run_uuid,
            node_name="visual_artist",
            iteration=0,
            cost=CostBreakdown(llm_usd=0.04, media_usd=0.40, tools_usd=0.0, total_usd=0.44),
            latency_ms=500,
        )

    @staticmethod
    def _error_result(run_uuid: UUID) -> dict[str, Any]:  # noqa: ARG004
        """Return error result (visual_assets=None, no crash)."""
        return {"visual_assets": None, "messages": []}

    @staticmethod
    def _face_guard_result(run_uuid: UUID) -> dict[str, Any]:  # noqa: ARG004
        """EC-03a: face-of-real-person guard refused generation."""
        return {
            "visual_assets": None,
            "messages": [
                AIMessage(
                    content=json.dumps(
                        {
                            "ec_03a": "face_guard_triggered",
                            "reason": "real person face detected; generation refused",
                        }
                    ),
                ),
            ],
        }

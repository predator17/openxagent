"""Visual Artist agent -- Nano Banana 3 (images) + Gemini Omni 1.2 Flash (video).

Supports dual providers (OpenRouter ``openrouter.image`` / ``openrouter.video``
and Direct Google Gemini API ``gemini.image`` / ``gemini.video``) with explicit
offline fallbacks (``llm.image_gen``, ``ffmpeg.video``), cold-start compatibility
(0 reference images), deterministic idempotency keys
(``{thread_id}:visual:{iteration}:{idx}``), honored ``StyleConsistencyGate``
verdicts, and strict ``BudgetExceededError`` propagation.
"""

from __future__ import annotations

import json
import time
from typing import TYPE_CHECKING, Any, cast
from uuid import UUID, uuid4

from langchain_core.messages import AIMessage
from pydantic import ValidationError
import structlog

from pred17ator.agents.base import (
    DEFAULT_REASONING_MODEL,
    build_trace_from_response,
    complete_with_schema,
    parse_llm_json,
)
from pred17ator.config.models import ModelRoutingEntry, ModelsConfig
from pred17ator.llm._gateway_types import LLMRequest
from pred17ator.models.activity import activity_node, emit_activity
from pred17ator.models.base import CostBreakdown, TraceMetadata
from pred17ator.models.errors import BudgetExceededError
from pred17ator.models.tools import (
    ImageAspectRatio,
    ImageBackground,
    ImageGenInput,
    ImageGenOutput,
    ImageOutputFormat,
    ToolEnvelope,
    VideoFps,
)
from pred17ator.models.visual import VisualAsset, VisualOutput
from pred17ator.settings import get_settings

if TYPE_CHECKING:
    from collections.abc import Mapping

    from pred17ator.graph.state import GraphState
    from pred17ator.llm.gateway import LLMGateway
    from pred17ator.llm.prompts import PromptLoader
    from pred17ator.memory.chroma_store import MemoryStore
    from pred17ator.safety.injection_guard import InjectionGuard
    from pred17ator.tools.registry import ToolRegistry

logger = structlog.get_logger(__name__)

_MAX_REFERENCES = 5
_CLIP_THRESHOLD = 0.85
_DEFAULT_IMAGE_COUNT = 2
_P13_PROMPT_ID = "P-13.visual_artist.image_prompt"
_VALID_IMAGE_RATIOS: frozenset[str] = frozenset(
    {
        "1:1",
        "16:9",
        "9:16",
        "4:5",
        "3:4",
        "4:3",
        "3:2",
        "2:3",
        "21:9",
        "5:4",
        "1:4",
        "4:1",
        "1:8",
        "8:1",
    }
)
_VALID_IMAGE_BACKGROUNDS: frozenset[str] = frozenset({"auto", "opaque", "transparent"})
_VALID_IMAGE_FORMATS: frozenset[str] = frozenset({"png", "jpeg", "webp"})
_VALID_VIDEO_FPS: frozenset[int] = frozenset({24, 30, 60})

_DEFAULT_AGENT_CONFIG = ModelRoutingEntry(
    model=DEFAULT_REASONING_MODEL,
    temperature=0.7,
    max_tokens=2048,
    timeout_seconds=60,
    fallback_chain=[DEFAULT_REASONING_MODEL],
)


class VisualArtist:
    """Visual Artist agent -- Nano Banana 3 images & Gemini Omni 1.2 Flash clips."""

    def __init__(  # noqa: PLR0917
        self,
        gateway: LLMGateway,
        memory_store: MemoryStore,
        tool_registry: ToolRegistry,
        prompt_loader: PromptLoader,
        injection_guard: InjectionGuard,
        models_config: ModelsConfig | None = None,
        media_config: Mapping[str, Any] | None = None,
    ) -> None:
        """Initialise VisualArtist with all dependencies and optional media settings."""
        self._gateway = gateway
        self._memory_store = memory_store
        self._tool_registry = tool_registry
        self._prompt_loader = prompt_loader
        self._injection_guard = injection_guard
        self._agent_config = self._resolve_agent_config(models_config)
        self._media_config: dict[str, Any] = dict(media_config) if media_config else {}

    def _resolve_media_param(
        self,
        state: GraphState | None,
        key: str,
        default: object,
    ) -> Any:  # noqa: ANN401
        """Read a media setting from state, nested ``media_config``, or instance config."""
        raw_state = cast("Mapping[str, Any]", state) if state is not None else {}
        if raw_state.get(key) is not None:
            return raw_state[key]
        nested = raw_state.get("media_config")
        if isinstance(nested, dict) and nested.get(key) is not None:
            return nested[key]
        if self._media_config.get(key) is not None:
            return self._media_config[key]
        return default

    @staticmethod
    def _resolve_agent_config(
        models_config: ModelsConfig | None,
    ) -> ModelRoutingEntry:
        """Resolve model config from ModelsConfig or use defaults."""
        if models_config is not None and "visual_artist" in models_config.agents:
            return models_config.agents["visual_artist"]
        return _DEFAULT_AGENT_CONFIG

    @staticmethod
    def _get_image_tool_name(provider: str | None = None) -> str:
        """Resolve primary image tool name from active provider or typed Settings."""
        if provider == "gemini":
            return "gemini.image"
        if provider == "openrouter":
            return "openrouter.image"
        try:
            settings = get_settings()
        except Exception:
            return "openrouter.image"
        else:
            if settings.llm_provider == "gemini":
                return "gemini.image"
            return settings.visual_provider or "openrouter.image"

    @staticmethod
    def _get_video_tool_name(provider: str | None = None) -> str:
        """Resolve primary video tool name from active provider or typed Settings."""
        if provider == "gemini":
            return "gemini.video"
        if provider == "openrouter":
            return "openrouter.video"
        try:
            settings = get_settings()
        except Exception:
            return "openrouter.video"
        else:
            if settings.llm_provider == "gemini":
                return "gemini.video"
            return settings.video_provider or "openrouter.video"

    def _build_visual_output(
        self,
        *,
        assets: list[VisualAsset],
        reference_uris: list[str],
        gate_passed: bool,
        fallback_used: bool,
        llm_cost_usd: float,
        run_uuid: UUID,
        iteration: int,
        latency_ms: int,
    ) -> dict[str, Any]:
        """Assemble and validate VisualOutput state update from generated assets."""
        avg_clip = sum(a.clip_similarity for a in assets) / len(assets)
        media_usd = round(sum(a.cost_usd for a in assets), 8)
        total_usd = round(llm_cost_usd + media_usd, 8)

        trace = TraceMetadata(
            run_id=run_uuid,
            node_name="visual_artist",
            iteration=iteration,
            cost=CostBreakdown(
                llm_usd=llm_cost_usd,
                media_usd=media_usd,
                tools_usd=0.0,
                total_usd=total_usd,
                model_id=self._agent_config.model,
            ),
            latency_ms=latency_ms,
        )

        style_passed = (gate_passed and avg_clip >= _CLIP_THRESHOLD) if reference_uris else True

        try:
            visual_output = VisualOutput(
                assets=assets,
                avg_clip_similarity=round(avg_clip, 4),
                style_consistency_passed=style_passed,
                fallback_used=fallback_used,
                trace=trace,
            )
        except ValidationError:
            logger.warning(
                "visual_artist_output_validation_failed",
                correlation_id=str(run_uuid),
            )
            return self._error_result(run_uuid)

        emit_activity(
            "activity",
            f"Prepared {len(assets)} visual asset(s)",
            detail=f"Media spend ${media_usd:.4f} · {latency_ms}ms",
            meta={
                "asset_count": len(assets),
                "media_usd": media_usd,
                "fallback_used": fallback_used,
            },
        )
        logger.info(
            "visual_artist_complete",
            asset_count=len(assets),
            avg_clip=round(avg_clip, 4),
            style_consistency_passed=style_passed,
            fallback_used=fallback_used,
            total_usd=total_usd,
            correlation_id=str(run_uuid),
        )
        return {
            "visual_assets": visual_output,
            "visual_attempted": True,
            "messages": [AIMessage(content=visual_output.model_dump_json())],
        }

    async def __call__(self, state: GraphState) -> dict[str, Any]:
        """Execute the Visual Artist pipeline (cold-start compatible)."""
        with activity_node("visual"):
            run_uuid = uuid4()
            start = time.monotonic()

            draft = state.get("current_draft")
            if draft is None:
                logger.warning("visual_artist_no_draft", correlation_id=str(run_uuid))
                return self._error_result(run_uuid)

            draft_text = getattr(draft, "draft_markdown", str(draft))

            if self._detect_real_person_face(draft_text):
                logger.warning(
                    "visual_artist_face_guard_triggered",
                    correlation_id=str(run_uuid),
                )
                emit_activity(
                    "activity",
                    "Visual face guard blocked real-person request",
                    detail="Refused generation per face-safety policy",
                )
                return self._face_guard_result(run_uuid)

            generate_images = state.get("generate_images")
            if generate_images is None:
                generate_images = True
            generate_video = bool(state.get("generate_video") is True)
            raw_image_count = state.get("image_count")
            image_count = (
                int(raw_image_count) if raw_image_count is not None else _DEFAULT_IMAGE_COUNT
            )
            image_count = max(0, min(image_count, 4)) if generate_images else 0

            active_provider = state.get("llm_provider") or getattr(self._gateway, "provider", None)
            thread_key = str(state.get("thread_id") or run_uuid)
            iteration = int((state.get("iteration_count") or {}).get("visual", 0))

            reference_uris = self._resolve_reference_images(state, draft_text)
            media_plan = f"{image_count} image(s)" + (" + 1 video" if generate_video else "")
            emit_activity(
                "activity",
                f"Crafting visual prompts ({media_plan})",
                detail=f"Provider: {active_provider or 'default'}",
                meta={
                    "image_count": image_count,
                    "generate_video": generate_video,
                    "reference_count": len(reference_uris),
                },
            )

            image_prompts, video_prompt, llm_cost_usd = await self._call_p13(
                draft_text=draft_text,
                reference_uris=reference_uris,
                image_count=image_count,
                include_video=generate_video,
                run_uuid=run_uuid,
            )

            assets: list[VisualAsset] = []
            fallback_used = False
            gate_passed = True

            if generate_images and image_count > 0 and image_prompts:
                img_assets, img_fb, img_gate_passed = await self._generate_images(
                    image_prompts[:image_count],
                    reference_uris,
                    state=state,
                    thread_key=thread_key,
                    iteration=iteration,
                    provider=active_provider,
                )
                assets.extend(img_assets)
                fallback_used = fallback_used or img_fb
                gate_passed = gate_passed and img_gate_passed

            if generate_video:
                vid_prompt = video_prompt or (
                    image_prompts[0] if image_prompts else draft_text[:300]
                )
                vid_asset, vid_fb = await self._generate_video(
                    vid_prompt,
                    reference_uris,
                    state=state,
                    thread_key=thread_key,
                    iteration=iteration,
                    provider=active_provider,
                )
                if vid_asset is not None:
                    # Place video on tweet 0 and spread any images to tweet 1+ so X
                    # media rules (1 video OR 1-4 images per tweet) never collide.
                    vid_asset = vid_asset.model_copy(update={"attached_tweet_index": 0})
                    if assets:
                        assets = [
                            a.model_copy(
                                update={
                                    "attached_tweet_index": (
                                        (a.attached_tweet_index or 0) + 1
                                        if a.kind == "image"
                                        else a.attached_tweet_index
                                    )
                                }
                            )
                            for a in assets
                        ]
                    assets.append(vid_asset)
                    fallback_used = fallback_used or vid_fb

            if not assets:
                return self._error_result(run_uuid)

            return self._build_visual_output(
                assets=assets,
                reference_uris=reference_uris,
                gate_passed=gate_passed,
                fallback_used=fallback_used,
                llm_cost_usd=llm_cost_usd,
                run_uuid=run_uuid,
                iteration=iteration,
                latency_ms=int((time.monotonic() - start) * 1000),
            )

    # ------------------------------------------------------------------
    # Reference image resolution (optional — cold start returns [])
    # ------------------------------------------------------------------

    def _resolve_reference_images(self, state: GraphState, draft_text: str) -> list[str]:
        """Retrieve optional reference-image URIs from Memory or state."""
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

        if not uris:
            state_refs = state.get("visual_references") or []
            if isinstance(state_refs, list):
                uris = [str(r) for r in state_refs[:_MAX_REFERENCES] if r]

        return uris[:_MAX_REFERENCES]

    # ------------------------------------------------------------------
    # P-13 prompt rendering + LLM call
    # ------------------------------------------------------------------

    async def _call_p13(
        self,
        *,
        draft_text: str,
        reference_uris: list[str],
        image_count: int,
        include_video: bool,
        run_uuid: UUID,  # noqa: ARG002
    ) -> tuple[list[str], str | None, float]:
        """Render P-13 image_prompt and call Gemini Neon for visual prompts."""
        try:
            rendered = self._prompt_loader.render(
                _P13_PROMPT_ID,
                draft_text=draft_text[:2500],
                image_count=max(1, image_count),
                include_video=include_video,
                reference_count=len(reference_uris),
                style_keywords="editorial, crisp, high-contrast, modern tech",
            )
        except Exception:
            logger.warning("visual_artist_p13_render_failed")
            return self._fallback_prompts(draft_text, max(1, image_count)), None, 0.0

        start = time.monotonic()
        try:
            request = LLMRequest(
                messages=[{"role": m.role, "content": m.content} for m in rendered.messages],
                model_id=self._agent_config.model,
                temperature=self._agent_config.temperature,
                max_tokens=self._agent_config.max_tokens,
                timeout_s=float(self._agent_config.timeout_seconds),
                tags=["visual_artist", "image_prompt"],
            )
            response = await complete_with_schema(
                self._gateway,
                request,
                fallback_chain=self._agent_config.fallback_chain or None,
            )
            trace = build_trace_from_response(
                run_uuid=uuid4(),
                node_name="visual_artist",
                response=response,
                latency_ms=int((time.monotonic() - start) * 1000),
            )
            llm_cost = trace.cost.llm_usd
            parsed = parse_llm_json(response.content)
        except BudgetExceededError:
            raise
        except Exception:
            logger.warning("visual_artist_p13_llm_failed")
            return self._fallback_prompts(draft_text, max(1, image_count)), None, 0.0

        video_prompt: str | None = None
        if isinstance(parsed, list):
            prompts = [str(p) for p in parsed if p]
        elif isinstance(parsed, dict):
            raw_prompts = parsed.get("prompts") or []
            prompts = [str(p) for p in raw_prompts if p] if isinstance(raw_prompts, list) else []
            vp = parsed.get("video_prompt")
            video_prompt = str(vp).strip() if isinstance(vp, str) and vp.strip() else None
        else:
            prompts = []

        if not prompts:
            prompts = self._fallback_prompts(draft_text, max(1, image_count))
        return prompts[: max(1, image_count)], video_prompt, llm_cost

    @staticmethod
    def _fallback_prompts(draft_text: str, count: int = _DEFAULT_IMAGE_COUNT) -> list[str]:
        """Derive clean fallback image prompts from draft headings."""
        headings = [
            line.lstrip("# ").strip() for line in draft_text.split("\n") if line.startswith("#")
        ]
        if not headings:
            first_line = draft_text.strip().split("\n")[0][:120] or "Editorial tech illustration"
            headings = [first_line]
        return [f"Clean editorial illustration representing: {h}" for h in headings[:count]]

    # ------------------------------------------------------------------
    # Tool resolution & generation (Nano Banana 3 + Gemini Omni 1.2 Flash)
    # ------------------------------------------------------------------

    def _resolve_tool(self, tool_name: str) -> Any | None:  # noqa: ANN401
        """Resolve a tool from ToolRegistry if registered for visual_artist."""
        try:
            return self._tool_registry.resolve(tool_name, agent="visual_artist")
        except Exception:
            return None

    def _resolve_image_params(self, state: GraphState | None = None) -> dict[str, Any]:
        """Resolve all image generation parameters from state or instance media_config."""
        raw_ratio = str(self._resolve_media_param(state, "image_aspect_ratio", "16:9"))
        aspect_ratio: ImageAspectRatio = (
            cast("ImageAspectRatio", raw_ratio) if raw_ratio in _VALID_IMAGE_RATIOS else "16:9"
        )
        raw_bg = self._resolve_media_param(state, "image_background", None)
        background: ImageBackground | None = (
            cast("ImageBackground", str(raw_bg))
            if raw_bg is not None and str(raw_bg) in _VALID_IMAGE_BACKGROUNDS
            else None
        )
        raw_fmt = str(self._resolve_media_param(state, "image_output_format", "png")).lower()
        output_format: ImageOutputFormat = (
            cast("ImageOutputFormat", raw_fmt) if raw_fmt in _VALID_IMAGE_FORMATS else "png"
        )
        raw_style = self._resolve_media_param(state, "image_style_preset", None)
        style_preset = str(raw_style).strip() if raw_style else None
        raw_neg = self._resolve_media_param(state, "image_negative_prompt", None)
        raw_seed = self._resolve_media_param(state, "image_seed", None)
        seed = (
            int(raw_seed) if isinstance(raw_seed, int) and not isinstance(raw_seed, bool) else None
        )
        return {
            "aspect_ratio": aspect_ratio,
            "resolution": str(self._resolve_media_param(state, "image_resolution", "1K")),
            "background": background,
            "output_format": output_format,
            "output_quality": max(
                50, min(100, int(self._resolve_media_param(state, "image_output_quality", 92)))
            ),
            "style_preset": style_preset,
            "style_keywords": [style_preset] if style_preset else [],
            "negative_prompt": str(raw_neg).strip() if raw_neg else None,
            "seed": seed,
        }

    async def _generate_images(  # noqa: PLR0912
        self,
        image_prompts: list[str],
        reference_uris: list[str],
        *,
        thread_key: str,
        iteration: int,
        provider: str | None,
        state: GraphState | None = None,
    ) -> tuple[list[VisualAsset], bool, bool]:
        """Generate images via active provider tool (fallback ``llm.image_gen``)."""
        preferred = self._get_image_tool_name(provider)
        primary = (
            self._resolve_tool(preferred)
            or self._resolve_tool("openrouter.image")
            or self._resolve_tool("gemini.image")
        )
        fallback = self._resolve_tool("llm.image_gen")
        if primary is None and fallback is None:
            logger.warning("visual_artist_no_image_tool_registered")
            return [], False, True

        img_params = self._resolve_image_params(state)
        assets: list[VisualAsset] = []
        fallback_used = False
        all_gates_passed = True

        for i, prompt in enumerate(image_prompts):
            gen_input = ImageGenInput(
                prompt=prompt,
                reference_image_uris=reference_uris,
                kind="image",
                **img_params,
            )
            envelope: ToolEnvelope[ImageGenOutput] | None = None
            used_fb = False
            idem_key = f"{thread_key}:visual:{iteration}:{i}"

            if primary is not None:
                try:
                    envelope = await primary(gen_input, idempotency_key=idem_key)
                except BudgetExceededError:
                    raise
                except Exception as exc:
                    logger.warning("visual_artist_primary_image_failed", index=i, error=str(exc))

            if (envelope is None or not envelope.ok) and fallback is not None:
                try:
                    envelope = await fallback(
                        gen_input,
                        idempotency_key=f"{thread_key}:visual_fallback:{iteration}:{i}",
                    )
                    if envelope.ok and envelope.value is not None:
                        used_fb = True
                except BudgetExceededError:
                    raise
                except Exception as exc:
                    logger.warning("visual_artist_fallback_image_failed", index=i, error=str(exc))

            if envelope is None or not envelope.ok or envelope.value is None:
                continue

            asset = envelope.value.asset
            if reference_uris:
                passed, clip_score, vlm_score = await self._clip_self_check(
                    asset.uri, reference_uris, thread_key, iteration, i
                )
                if passed is False:
                    all_gates_passed = False
                updates: dict[str, Any] = {"attached_tweet_index": i}
                if clip_score is not None:
                    updates["clip_similarity"] = clip_score
                if vlm_score is not None:
                    updates["vlm_secondary_score"] = vlm_score
                asset = asset.model_copy(update=updates)
            elif asset.attached_tweet_index is None:
                asset = asset.model_copy(update={"attached_tweet_index": i})

            assets.append(asset)
            fallback_used = fallback_used or used_fb

        return assets, fallback_used, all_gates_passed

    async def _generate_video(
        self,
        prompt: str,
        reference_uris: list[str],
        *,
        thread_key: str,
        iteration: int,
        provider: str | None,
        state: GraphState | None = None,
    ) -> tuple[VisualAsset | None, bool]:
        """Generate a video via active provider tool (fallback ``ffmpeg.video``)."""
        preferred = self._get_video_tool_name(provider)
        primary = (
            self._resolve_tool(preferred)
            or self._resolve_tool("openrouter.video")
            or self._resolve_tool("gemini.video")
        )
        fallback = self._resolve_tool("ffmpeg.video")
        if primary is None and fallback is None:
            logger.warning("visual_artist_no_video_tool_registered")
            return None, False

        raw_ratio = str(self._resolve_media_param(state, "video_aspect_ratio", "16:9"))
        aspect_ratio: ImageAspectRatio = (
            cast("ImageAspectRatio", raw_ratio) if raw_ratio in _VALID_IMAGE_RATIOS else "16:9"
        )
        resolution = str(self._resolve_media_param(state, "video_resolution", "720p"))
        raw_dur = self._resolve_media_param(state, "video_duration_s", 4.0)
        duration_s = max(3.0, min(30.0, float(raw_dur)))
        raw_audio = self._resolve_media_param(state, "video_generate_audio", True)
        generate_audio = bool(raw_audio) if raw_audio is not None else True
        raw_audio_prompt = self._resolve_media_param(state, "video_audio_prompt", None)
        audio_prompt = str(raw_audio_prompt).strip() if raw_audio_prompt else None
        raw_fps = int(self._resolve_media_param(state, "video_fps", 24))
        fps: VideoFps = cast("VideoFps", raw_fps) if raw_fps in _VALID_VIDEO_FPS else 24
        raw_cam = self._resolve_media_param(state, "video_camera_motion", None)
        camera_motion = str(raw_cam).strip() if raw_cam else None
        raw_neg = self._resolve_media_param(state, "video_negative_prompt", None)
        negative_prompt = str(raw_neg).strip() if raw_neg else None
        raw_seed = self._resolve_media_param(state, "video_seed", None)
        seed = (
            int(raw_seed) if isinstance(raw_seed, int) and not isinstance(raw_seed, bool) else None
        )
        raw_person = self._resolve_media_param(state, "video_person_generation", None)
        person_generation = str(raw_person).strip() if raw_person else None

        gen_input = ImageGenInput(
            prompt=prompt,
            reference_image_uris=reference_uris,
            style_keywords=[],
            aspect_ratio=aspect_ratio,
            kind="video",
            duration_s=duration_s,
            resolution=resolution,
            generate_audio=generate_audio,
            audio_prompt=audio_prompt,
            fps=fps,
            camera_motion=camera_motion,
            negative_prompt=negative_prompt,
            seed=seed,
            person_generation=person_generation,
        )
        envelope: ToolEnvelope[ImageGenOutput] | None = None
        used_fb = False

        if primary is not None:
            try:
                envelope = await primary(
                    gen_input,
                    idempotency_key=f"{thread_key}:visual_video:{iteration}:0",
                )
            except BudgetExceededError:
                raise
            except Exception as exc:
                logger.warning("visual_artist_primary_video_failed", error=str(exc))

        if (envelope is None or not envelope.ok) and fallback is not None:
            try:
                envelope = await fallback(
                    gen_input,
                    idempotency_key=f"{thread_key}:visual_video_fallback:{iteration}:0",
                )
                if envelope.ok and envelope.value is not None:
                    used_fb = True
            except BudgetExceededError:
                raise
            except Exception as exc:
                logger.warning("visual_artist_fallback_video_failed", error=str(exc))

        if envelope is None or not envelope.ok or envelope.value is None:
            return None, used_fb

        asset = envelope.value.asset
        if asset.attached_tweet_index is None:
            asset = asset.model_copy(update={"attached_tweet_index": 0})
        return asset, used_fb

    async def _clip_self_check(
        self,
        candidate_uri: str,
        reference_uris: list[str],
        thread_key: str,
        iteration: int,
        index: int,
    ) -> tuple[bool | None, float | None, float | None]:
        """Run CLIP style-consistency check when reference images exist."""
        clip_tool = self._resolve_tool("clip.similarity")
        if clip_tool is None:
            return None, None, None
        try:
            from pred17ator.tools.images.clip_similarity import (  # noqa: PLC0415
                StyleConsistencyGate,
            )

            gate = StyleConsistencyGate(clip_tool, threshold=_CLIP_THRESHOLD)
            passed, clip_score, vlm_score, vlm_disagree = await gate.evaluate(
                candidate_uri,
                reference_uris,
                idempotency_key=f"{thread_key}:clip:{iteration}:{index}",
            )
        except Exception:
            return None, None, None
        else:
            if vlm_disagree:
                logger.warning(
                    "visual_vlm_disagreement",
                    clip_score=clip_score,
                    vlm_score=vlm_score,
                    index=index,
                    thread_key=thread_key,
                )
            return passed, clip_score, vlm_score

    @staticmethod
    def _detect_real_person_face(text: str) -> bool:
        """Pre-flight guard against explicit real-person face requests."""
        lower = text.lower()
        return any(
            indicator in lower for indicator in ("real face", "real person", "celebrity face")
        )

    @staticmethod
    def _error_result(run_uuid: UUID) -> dict[str, Any]:  # noqa: ARG004
        """Return honest error result marking visual_attempted=True."""
        return {
            "visual_assets": None,
            "visual_attempted": True,
            "messages": [],
        }

    @staticmethod
    def _face_guard_result(run_uuid: UUID) -> dict[str, Any]:  # noqa: ARG004
        """Face guard refused generation."""
        return {
            "visual_assets": None,
            "visual_attempted": True,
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

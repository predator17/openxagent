"""Visual Artist agent tests -- Nano Banana 3 (images) + Gemini Omni 1.2 Flash (video).

Verifies:
- Cold-start compatibility (`reference_uris=[]` succeeds without CLIP refs).
- Primary `openrouter.image` -> fallback `llm.image_gen` & `openrouter.video` -> `ffmpeg.video`.
- Real `P-13.visual_artist.image_prompt` rendering with `google/gemini-4-neon`.
- `attached_tweet_index`, `visual_attempted=True`, `BudgetExceededError` propagation,
  real cost aggregation, and EC-03a face-of-real-person guard.
"""

from __future__ import annotations

import json
from types import SimpleNamespace
from typing import TYPE_CHECKING, Any
from unittest.mock import AsyncMock, MagicMock
from uuid import UUID, uuid4

import pytest

from openxagent.agents.visual_artist import VisualArtist
from openxagent.models.base import CostBreakdown
from openxagent.models.errors import BudgetExceededError, ErrorEnvelope
from openxagent.models.visual import VisualAsset, VisualOutput
from openxagent.models.writer import WriterOutput, XThreadAdaptation
from openxagent.safety.injection_guard import InjectionGuard

if TYPE_CHECKING:
    from openxagent.graph.state import GraphState


def _writer_output(markdown: str = "# AI Agents\n\n## Intro\n\nBody.\n") -> WriterOutput:
    return WriterOutput(
        draft_markdown=markdown,
        x_thread=XThreadAdaptation(thread_posts=["Post 1", "Post 2"]),
        confidence_score=0.9,
        sources=["https://x.com/test"],
    )


def _image_asset(
    uri: str = "file:///tmp/img1.png",
    clip: float = 0.90,
    asset_id: UUID | None = None,
    provider: str = "openrouter.image",
) -> VisualAsset:
    return VisualAsset(
        asset_id=asset_id or uuid4(),
        kind="image",
        uri=uri,
        mime_type="image/png",
        width_px=1376,
        height_px=768,
        prompt="Editorial diagram",
        clip_similarity=clip,
        provider=provider,
        cost_usd=0.04,
    )


def _video_asset(
    uri: str = "file:///tmp/clip.mp4",
    provider: str = "openrouter.video",
) -> VisualAsset:
    return VisualAsset(
        asset_id=uuid4(),
        kind="video",
        uri=uri,
        mime_type="video/mp4",
        duration_s=4.0,
        prompt="4s motion graphic",
        clip_similarity=1.0,
        provider=provider,
        cost_usd=0.12,
    )


def _mock_gateway(prompts: list[str] | None = None, video_prompt: str | None = None) -> AsyncMock:
    gw = AsyncMock()
    payload: dict[str, Any] = {"prompts": prompts or ["prompt 1", "prompt 2"]}
    if video_prompt:
        payload["video_prompt"] = video_prompt
    resp = MagicMock()
    resp.content = json.dumps(payload)
    resp.model_used = "google/gemini-4-neon"
    resp.cost = CostBreakdown(llm_usd=0.005, total_usd=0.005)
    resp.finish_reason = "stop"
    resp.fallback_chain_used = []
    gw.complete.return_value = resp
    return gw


def _mock_tool(asset: VisualAsset) -> AsyncMock:
    tool = AsyncMock()
    tool.return_value = SimpleNamespace(ok=True, value=SimpleNamespace(asset=asset))
    return tool


def _mock_clip_tool(score: float = 0.92) -> AsyncMock:
    tool = AsyncMock()
    tool.return_value = SimpleNamespace(
        ok=True,
        value=SimpleNamespace(cosine_avg=score, cosine_per_ref=[score], passed=score >= 0.85),
    )
    return tool


def _mock_registry(tools: dict[str, Any]) -> MagicMock:
    reg = MagicMock()

    def resolve(name: str, **kwargs: Any) -> Any:  # noqa: ARG001
        if name in tools:
            return tools[name]
        raise ValueError(f"unknown tool: {name}")

    reg.resolve = resolve
    return reg


def _mock_memory(refs: list[str] | None = None) -> MagicMock:
    store = MagicMock()
    result = MagicMock()
    result.items = [{"metadata": {"uri": r}, "document": ""} for r in (refs or [])]
    store.query.return_value = result
    return store


def _mock_loader() -> MagicMock:
    loader = MagicMock()
    rendered = MagicMock()
    rendered.messages = [
        MagicMock(role="system", content="sys"),
        MagicMock(role="user", content="user"),
    ]
    loader.render.return_value = rendered
    return loader


def _state(
    *,
    draft: WriterOutput | None = None,
    references: list[str] | None = None,
    generate_images: bool = True,
    generate_video: bool = False,
    image_count: int = 2,
) -> GraphState:
    return {
        "current_draft": draft or _writer_output(),
        "visual_references": references or [],
        "generate_images": generate_images,
        "generate_video": generate_video,
        "image_count": image_count,
        "messages": [],
        "iteration_count": {"editor_critic": 0, "researcher": 0, "human_editor": 0, "safety": 0},
    }


def _make_artist(
    *,
    gateway: Any = None,
    memory: Any = None,
    tools: Any = None,
    loader: Any = None,
) -> VisualArtist:
    default_tools = _mock_registry(
        {
            "openrouter.image": _mock_tool(_image_asset()),
            "clip.similarity": _mock_clip_tool(),
        }
    )
    return VisualArtist(
        gateway=gateway or _mock_gateway(),
        memory_store=memory or _mock_memory([]),
        tool_registry=tools or default_tools,
        prompt_loader=loader or _mock_loader(),
        injection_guard=InjectionGuard(),
    )


class TestVisualArtistColdStartAndOpenRouter:
    @pytest.mark.asyncio
    async def test_cold_start_without_reference_images_succeeds(self) -> None:
        """Audit C-07/H-09: empty Chroma + empty visual_references works cleanly."""
        img_tool = _mock_tool(_image_asset())
        loader = _mock_loader()
        artist = _make_artist(
            memory=_mock_memory([]),
            tools=_mock_registry({"openrouter.image": img_tool}),
            loader=loader,
        )
        result = await artist(_state(references=[]))
        assert result["visual_attempted"] is True
        vo = result["visual_assets"]
        assert isinstance(vo, VisualOutput)
        assert len(vo.assets) == 2
        assert vo.style_consistency_passed is True
        assert vo.assets[0].attached_tweet_index == 0
        assert vo.assets[1].attached_tweet_index == 1
        assert vo.trace.cost.llm_usd == pytest.approx(0.005)
        assert vo.trace.cost.media_usd == pytest.approx(0.08)
        assert loader.render.call_args[0][0] == "P-13.visual_artist.image_prompt"

    @pytest.mark.asyncio
    async def test_reference_uris_passed_and_clip_scored(self) -> None:
        refs = ["file:///ref1.png", "file:///ref2.png"]
        img_tool = _mock_tool(_image_asset())
        clip_tool = _mock_clip_tool(0.93)
        artist = _make_artist(
            memory=_mock_memory(refs),
            tools=_mock_registry({"openrouter.image": img_tool, "clip.similarity": clip_tool}),
        )
        result = await artist(_state(references=refs))
        call_input = img_tool.call_args[0][0]
        assert set(call_input.reference_image_uris) == set(refs)
        vo = result["visual_assets"]
        assert vo.assets[0].clip_similarity == pytest.approx(0.93)

    @pytest.mark.asyncio
    async def test_openrouter_video_generated_when_requested(self) -> None:
        img_tool = _mock_tool(_image_asset())
        vid_tool = _mock_tool(_video_asset())
        artist = _make_artist(
            gateway=_mock_gateway(prompts=["img prompt"], video_prompt="4s animated chart"),
            tools=_mock_registry({"openrouter.image": img_tool, "openrouter.video": vid_tool}),
        )
        result = await artist(_state(generate_images=True, generate_video=True, image_count=1))
        vo = result["visual_assets"]
        assert len(vo.assets) == 2
        assert {a.kind for a in vo.assets} == {"image", "video"}
        assert vo.trace.cost.media_usd == pytest.approx(0.16)

    @pytest.mark.asyncio
    async def test_fallback_to_llm_image_gen_when_openrouter_fails(self) -> None:
        failing = AsyncMock(side_effect=RuntimeError("openrouter 503"))
        svg_fallback = _mock_tool(_image_asset(provider="llm.image_gen"))
        artist = _make_artist(
            tools=_mock_registry({"openrouter.image": failing, "llm.image_gen": svg_fallback}),
        )
        result = await artist(_state(image_count=1))
        vo = result["visual_assets"]
        assert vo is not None
        assert vo.fallback_used is True

    @pytest.mark.asyncio
    async def test_budget_exceeded_propagates(self) -> None:
        from datetime import UTC, datetime

        err = BudgetExceededError(
            ErrorEnvelope(
                code="budget.exceeded",
                message="Cap $5.00 reached",
                severity="high",
                retryable=False,
                occurred_at=datetime.now(UTC),
            )
        )
        failing = AsyncMock(side_effect=err)
        artist = _make_artist(tools=_mock_registry({"openrouter.image": failing}))
        with pytest.raises(BudgetExceededError):
            await artist(_state(image_count=1))

    @pytest.mark.asyncio
    async def test_visual_artist_forwards_all_media_config_params(self) -> None:
        img_tool = _mock_tool(_image_asset())
        vid_tool = _mock_tool(_video_asset())
        media_cfg = {
            "image_resolution": "2K",
            "image_aspect_ratio": "4:5",
            "image_background": "transparent",
            "image_output_format": "webp",
            "image_output_quality": 82,
            "image_style_preset": "cinematic",
            "image_negative_prompt": "watermark, text",
            "image_seed": 42,
            "video_resolution": "1080p",
            "video_aspect_ratio": "9:16",
            "video_duration_s": 8,
            "video_generate_audio": False,
            "video_audio_prompt": "Minimalist synth pulse",
            "video_fps": 30,
            "video_camera_motion": "dolly_in",
            "video_negative_prompt": "shaky blur",
            "video_seed": 99,
        }
        artist = VisualArtist(
            gateway=_mock_gateway(prompts=["img prompt"], video_prompt="8s cinematic reel"),
            memory_store=_mock_memory([]),
            tool_registry=_mock_registry(
                {"openrouter.image": img_tool, "openrouter.video": vid_tool}
            ),
            prompt_loader=_mock_loader(),
            injection_guard=InjectionGuard(),
            media_config=media_cfg,
        )
        result = await artist(_state(generate_images=True, generate_video=True, image_count=1))
        assert result["visual_assets"] is not None

        img_in = img_tool.call_args[0][0]
        assert img_in.resolution == "2K"
        assert img_in.aspect_ratio == "4:5"
        assert img_in.background == "transparent"
        assert img_in.output_format == "webp"
        assert img_in.output_quality == 82
        assert img_in.style_preset == "cinematic"
        assert img_in.negative_prompt == "watermark, text"
        assert img_in.seed == 42

        vid_in = vid_tool.call_args[0][0]
        assert vid_in.resolution == "1080p"
        assert vid_in.aspect_ratio == "9:16"
        assert vid_in.duration_s == 8.0
        assert vid_in.generate_audio is False
        assert vid_in.audio_prompt == "Minimalist synth pulse"
        assert vid_in.fps == 30
        assert vid_in.camera_motion == "dolly_in"
        assert vid_in.negative_prompt == "shaky blur"
        assert vid_in.seed == 99


class TestFaceGuardAndNoDraft:
    @pytest.mark.asyncio
    async def test_face_guard_triggers_and_marks_attempted(self) -> None:
        draft = _writer_output(markdown="# Article about a real person face\n\nContent.")
        result = await _make_artist()(_state(draft=draft))
        assert result["visual_assets"] is None
        assert result["visual_attempted"] is True
        assert "face_guard_triggered" in result["messages"][0].content

    @pytest.mark.asyncio
    async def test_no_draft_returns_none_and_marks_attempted(self) -> None:
        result = await _make_artist()({"messages": [], "iteration_count": {}})
        assert result["visual_assets"] is None
        assert result["visual_attempted"] is True


class TestVisualArtistDualProviderAndPlacement:
    """Verify dual-provider dispatch, deterministic keys, CLIP gate, and media placement."""

    @pytest.mark.asyncio
    async def test_selects_gemini_tool_uses_deterministic_key_and_honors_clip_gate(self) -> None:
        from typing import ClassVar

        from openxagent.llm._gateway_types import LLMResponse
        from openxagent.models.tools import (
            ClipSimilarityInput,
            ClipSimilarityOutput,
            ImageGenInput,
            ImageGenOutput,
            ToolEnvelope,
        )
        from openxagent.tools.registry import ToolRegistry

        class _StubImageToolBase:
            name: ClassVar[str] = "stub.image"
            version: ClassVar[str] = "1.0"
            input_model: ClassVar[type[ImageGenInput]] = ImageGenInput
            output_model: ClassVar[type[ImageGenOutput]] = ImageGenOutput
            is_idempotent: ClassVar[bool] = True
            idempotency_key_template: ClassVar[str] = "{thread_id}:stub:{iteration}"

            def __init__(self) -> None:
                self.keys: list[str] = []

            async def __call__(
                self, payload: ImageGenInput, *, idempotency_key: str
            ) -> ToolEnvelope[ImageGenOutput]:
                self.keys.append(idempotency_key)
                asset = VisualAsset(
                    asset_id=uuid4(),
                    kind="image",
                    uri="file:///tmp/stub.png",
                    mime_type="image/png",
                    width_px=1280,
                    height_px=720,
                    prompt=payload.prompt,
                    provider=self.name,
                    cost_usd=0.02,
                )
                return ToolEnvelope[ImageGenOutput](
                    ok=True,
                    value=ImageGenOutput(asset=asset),
                    cost=CostBreakdown(llm_usd=0.0, media_usd=0.02, total_usd=0.02),
                    latency_ms=5,
                    idempotency_key=idempotency_key,
                    tool_name=self.name,
                    tool_version="1.0",
                )

        class _StubOpenRouterImageTool(_StubImageToolBase):
            name: ClassVar[str] = "openrouter.image"

        class _StubGeminiImageTool(_StubImageToolBase):
            name: ClassVar[str] = "gemini.image"

        class _FailingClipTool:
            name: ClassVar[str] = "clip.similarity"
            version: ClassVar[str] = "1.0"
            input_model: ClassVar[type[ClipSimilarityInput]] = ClipSimilarityInput
            output_model: ClassVar[type[ClipSimilarityOutput]] = ClipSimilarityOutput
            is_idempotent: ClassVar[bool] = True
            idempotency_key_template: ClassVar[str] = "{thread_id}:clip:{iteration}"

            async def __call__(
                self, payload: ClipSimilarityInput, *, idempotency_key: str
            ) -> ToolEnvelope[ClipSimilarityOutput]:
                return ToolEnvelope[ClipSimilarityOutput](
                    ok=True,
                    value=ClipSimilarityOutput(
                        cosine_avg=0.40,
                        cosine_per_ref=[0.40 for _ in payload.reference_uris],
                        passed=False,
                    ),
                    cost=CostBreakdown(llm_usd=0.0, total_usd=0.0),
                    latency_ms=2,
                    idempotency_key=idempotency_key,
                    tool_name=self.name,
                    tool_version="1.0",
                )

        gateway = MagicMock()
        gateway.provider = "gemini"
        gateway.complete = AsyncMock(
            return_value=LLMResponse(
                content='{"prompts": ["Sharp hero graphic"], "video_prompt": null}',
                model_used="gemini-4-neon",
                cost=CostBreakdown(llm_usd=0.01, total_usd=0.01),
                finish_reason="stop",
            )
        )
        tools = ToolRegistry()
        or_tool = _StubOpenRouterImageTool()
        gem_tool = _StubGeminiImageTool()
        tools.register(or_tool)
        tools.register(gem_tool)
        tools.register(_FailingClipTool())

        memory_store = MagicMock()
        memory_store.query.side_effect = RuntimeError("cold start")
        artist = VisualArtist(
            gateway=gateway,
            memory_store=memory_store,
            tool_registry=tools,
            prompt_loader=_mock_loader(),
            injection_guard=MagicMock(),
        )
        state: dict[str, Any] = {
            "thread_id": "thread-42",
            "llm_provider": "gemini",
            "current_draft": _writer_output(),
            "generate_images": True,
            "generate_video": False,
            "image_count": 1,
            "visual_references": ["file:///tmp/ref1.png"],
            "iteration_count": {"visual": 2},
        }
        result = await artist(state)  # type: ignore[arg-type]

        assert gem_tool.keys == ["thread-42:visual:2:0"]
        assert or_tool.keys == []
        vo = result["visual_assets"]
        assert vo is not None
        assert vo.style_consistency_passed is False
        assert vo.assets[0].provider == "gemini.image"

    @pytest.mark.asyncio
    async def test_image_count_zero_skips_images_and_still_generates_video(self) -> None:
        """Wave 2B: image_count=0 must NOT coerce to default count; generates video only."""
        img_tool = _mock_tool(_image_asset())
        vid_tool = _mock_tool(_video_asset())
        artist = VisualArtist(
            gateway=_mock_gateway(prompts=["ignored"], video_prompt="hero clip"),
            memory_store=_mock_memory([]),
            tool_registry=_mock_registry(
                {"openrouter.image": img_tool, "openrouter.video": vid_tool}
            ),
            prompt_loader=_mock_loader(),
            injection_guard=InjectionGuard(),
        )
        result = await artist(_state(generate_images=True, generate_video=True, image_count=0))
        img_tool.assert_not_called()
        vid_tool.assert_called_once()
        vo = result["visual_assets"]
        assert vo is not None
        assert len(vo.assets) == 1
        assert vo.assets[0].kind == "video"
        assert vo.assets[0].attached_tweet_index == 0

    @pytest.mark.asyncio
    async def test_video_placed_on_tweet_0_and_images_shifted_to_tweet_1_plus(self) -> None:
        """Wave 2B: when both video and images exist, video owns tweet 0 and images shift +1."""
        img_tool = _mock_tool(_image_asset())
        vid_tool = _mock_tool(_video_asset())
        artist = VisualArtist(
            gateway=_mock_gateway(prompts=["img one", "img two"], video_prompt="lead hero video"),
            memory_store=_mock_memory([]),
            tool_registry=_mock_registry(
                {"openrouter.image": img_tool, "openrouter.video": vid_tool}
            ),
            prompt_loader=_mock_loader(),
            injection_guard=InjectionGuard(),
        )
        result = await artist(_state(generate_images=True, generate_video=True, image_count=2))
        vo = result["visual_assets"]
        assert vo is not None
        videos = [a for a in vo.assets if a.kind == "video"]
        images = [a for a in vo.assets if a.kind == "image"]
        assert len(videos) == 1
        assert videos[0].attached_tweet_index == 0
        assert len(images) == 2
        assert [img.attached_tweet_index for img in images] == [1, 2]

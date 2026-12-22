"""Unit tests for Round 2 VisualArtist & PerformanceAnalyst fixes."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any, ClassVar
from unittest.mock import AsyncMock, MagicMock
from uuid import uuid4

from langchain_core.messages import AIMessage
import pytest

from pred17ator.agents.analyst import AnalyticsAdapter, PerformanceAnalyst
from pred17ator.agents.visual_artist import VisualArtist
from pred17ator.llm._gateway_types import LLMResponse
from pred17ator.models.analyst import EngagementMetrics
from pred17ator.models.base import CostBreakdown, TraceMetadata
from pred17ator.models.publisher import PublishReceipt
from pred17ator.models.tools import (
    ClipSimilarityInput,
    ClipSimilarityOutput,
    ImageGenInput,
    ImageGenOutput,
    ToolEnvelope,
)
from pred17ator.models.visual import VisualAsset
from pred17ator.models.writer import WriterOutput, XThreadAdaptation
from pred17ator.tools.registry import ToolRegistry


def _trace(node: str) -> TraceMetadata:
    return TraceMetadata(
        run_id=uuid4(),
        node_name=node,
        iteration=0,
        cost=CostBreakdown(llm_usd=0.0, total_usd=0.0),
        latency_ms=10,
    )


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


class _StubAnalyticsAdapter(AnalyticsAdapter):
    async def fetch_metrics(self, _receipt: PublishReceipt) -> EngagementMetrics:
        return EngagementMetrics(
            platform="x",
            impressions=2000,
            likes=120,
            comments=15,
            shares=25,
            captured_at=datetime.now(UTC),
        )


class TestVisualArtistRound2Fixes:
    """Verify dual-provider tool dispatch, deterministic idempotency keys, and CLIP gate."""

    @pytest.mark.asyncio
    async def test_selects_gemini_tool_uses_deterministic_key_and_honors_clip_gate(self) -> None:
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
        prompt_loader = MagicMock()
        rendered = MagicMock()
        msg = MagicMock(role="user", content="make prompt")
        rendered.messages = [msg]
        prompt_loader.render.return_value = rendered

        memory_store = MagicMock()
        memory_store.query.side_effect = RuntimeError("cold start")

        tools = ToolRegistry()
        or_tool = _StubOpenRouterImageTool()
        gem_tool = _StubGeminiImageTool()
        tools.register(or_tool)
        tools.register(gem_tool)
        tools.register(_FailingClipTool())

        artist = VisualArtist(
            gateway=gateway,
            memory_store=memory_store,
            tool_registry=tools,
            prompt_loader=prompt_loader,
            injection_guard=MagicMock(),
        )
        draft = WriterOutput(
            draft_markdown="# Launch\n\nNew X thread body.",
            x_thread=XThreadAdaptation(thread_posts=["Launch tweet"]),
            confidence_score=0.9,
            sources=["https://example.com"],
            trace=_trace("writer"),
        )
        state: dict[str, Any] = {
            "thread_id": "thread-42",
            "llm_provider": "gemini",
            "current_draft": draft,
            "generate_images": True,
            "generate_video": False,
            "image_count": 1,
            "visual_references": ["file:///tmp/ref1.png"],
            "iteration_count": {"visual": 2},
        }
        result = await artist(state)  # type: ignore[arg-type]

        assert len(gem_tool.keys) == 1
        assert len(or_tool.keys) == 0
        assert gem_tool.keys[0] == "thread-42:visual:2:0"
        vo = result["visual_assets"]
        assert vo is not None
        assert vo.style_consistency_passed is False
        assert vo.assets[0].provider == "gemini.image"


class TestPerformanceAnalystWriteback:
    """Verify PerformanceAnalyst invokes closed-loop memory writeback on live receipts."""

    @pytest.mark.asyncio
    async def test_analyst_triggers_memory_writeback_when_receipts_and_store_present(self) -> None:
        receipt = PublishReceipt(
            platform="x",
            external_id="tweet_999",
            url="https://x.com/i/status/tweet_999",
            status="published",
            cost_usd=0.0,
            latency_ms=10,
            idempotency_key="t-1:publisher.x:0",
            trace=_trace("publisher"),
        )
        memory_store = MagicMock()
        analyst = PerformanceAnalyst(
            gateway=MagicMock(),
            prompt_loader=MagicMock(),
            memory_store=memory_store,
            adapters={"x": _StubAnalyticsAdapter()},
        )
        state: dict[str, Any] = {
            "published": True,
            "messages": [
                AIMessage(content=f'{{"receipts": [{receipt.model_dump_json()}]}}'),
            ],
        }
        out = await analyst(state)  # type: ignore[arg-type]
        report = out["analytics_report"]
        assert report is not None
        assert len(report.metrics) == 1
        assert report.metrics[0].impressions == 2000
        assert memory_store.upsert.call_count == 1
        upsert_arg = memory_store.upsert.call_args.args[0]
        assert upsert_arg.field == "performance_metrics"
        assert upsert_arg.pii_redacted is True

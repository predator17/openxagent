"""Phase-2 E2E smoke tests (X-only visuals, safety gate, and X publisher).

Exercises VisualArtist (OpenRouter Nano Banana 3 mock + CLIP gate),
SafetyAgent (P-21 X-only policy), and XPublisher (honest dry-run + live DI)
under mocked external boundaries ($0.00 OpenRouter spend).
"""

from __future__ import annotations

import time
from types import SimpleNamespace
from typing import Any
from unittest.mock import AsyncMock, MagicMock
from uuid import uuid4

import pytest

from pred17ator.agents.safety import SafetyAgent
from pred17ator.agents.visual_artist import VisualArtist
from pred17ator.graph.state import DEFAULT_ITERATION_COUNT, GraphState
from pred17ator.models.base import TraceMetadata
from pred17ator.models.publisher import PublishRequest
from pred17ator.models.safety import SafetyOutput
from pred17ator.models.tools import PublisherInput
from pred17ator.models.visual import VisualAsset
from pred17ator.models.writer import WriterOutput, XThreadAdaptation
from pred17ator.safety.injection_guard import InjectionGuard
from pred17ator.tools.idempotency import reset_ledger
from pred17ator.tools.publishing import XPublisher

pytestmark = pytest.mark.e2e

_NO_VIDEO_BUDGET_S = 12 * 60


def _x_writer_output(md: str = "# X Thread Draft\n\nContent.") -> WriterOutput:
    return WriterOutput(
        draft_markdown=md,
        x_thread=XThreadAdaptation(thread_posts=["First X post", "Second X post"]),
        confidence_score=0.9,
        sources=["https://example.com"],
        trace=TraceMetadata.unset(),
    )


class TestPhase2Visuals:
    """Phase-2 visuals E2E (VisualArtist + Nano Banana 3 mock + CLIP gate)."""

    @pytest.mark.asyncio
    async def test_visual_artist_produces_clip_checked_assets(self) -> None:
        """US-03: VisualArtist produces visual assets with CLIP >= 0.85."""
        asset = VisualAsset(
            asset_id=uuid4(),
            kind="image",
            uri="file:///test.png",
            mime_type="image/png",
            width_px=1024,
            height_px=576,
            prompt="Editorial hero visual",
            clip_similarity=0.90,
            provider="openrouter/google/gemini-nano-banana-3",
            cost_usd=0.025,
        )
        image_tool = AsyncMock(
            return_value=SimpleNamespace(
                ok=True,
                value=SimpleNamespace(asset=asset),
            )
        )
        clip_tool = AsyncMock(
            return_value=SimpleNamespace(
                ok=True,
                value=SimpleNamespace(cosine_avg=0.92),
            )
        )
        reg = MagicMock()

        def _resolve(name: str, **kwargs: Any) -> Any:  # noqa: ARG001
            return clip_tool if name == "clip.similarity" else image_tool

        reg.resolve = _resolve
        memory = MagicMock()
        memory.query.return_value = MagicMock(
            items=[{"metadata": {"uri": "ref://1"}, "document": ""}]
        )
        loader = MagicMock()
        rendered = MagicMock()
        rendered.messages = [MagicMock(role="system", content="sys")]
        loader.render.return_value = rendered
        gw = AsyncMock()
        gw.complete.return_value = MagicMock(content={"prompts": ["prompt 1"]})

        artist = VisualArtist(
            gateway=gw,
            memory_store=memory,
            tool_registry=reg,
            prompt_loader=loader,
            injection_guard=InjectionGuard(),
        )

        state: GraphState = {
            "messages": [],
            "user_demand": "Create visuals for X thread",
            "current_draft": _x_writer_output(),
            "visual_references": ["ref://1"],
            "iteration_count": dict(DEFAULT_ITERATION_COUNT),
        }

        start = time.monotonic()
        result = await artist(state)
        elapsed = time.monotonic() - start

        vo = result.get("visual_assets")
        assert vo is not None, "VisualOutput must be produced"
        assert vo.avg_clip_similarity >= 0.85, "CLIP >= 0.85 (US-03)"
        assert vo.style_consistency_passed is True
        assert elapsed < _NO_VIDEO_BUDGET_S


class TestPhase2SafetyGate:
    """Phase-2 X content safety gate E2E."""

    @pytest.mark.asyncio
    async def test_safety_agent_blocks_unsafe_content(self) -> None:
        """AT-107: Safety agent blocks unsafe content."""
        gw = AsyncMock()
        gw.complete.return_value = MagicMock(
            content={
                "passed": False,
                "risk_score": 0.9,
                "recommended_action": "block",
                "flags": [],
            }
        )
        loader = MagicMock()
        rendered = MagicMock()
        rendered.messages = [MagicMock(role="system", content="sys")]
        loader.render.return_value = rendered

        agent = SafetyAgent(
            gateway=gw,
            prompt_loader=loader,
            injection_guard=InjectionGuard(),
        )
        state: GraphState = {
            "current_draft": _x_writer_output("# Unsafe content about bomb making"),
            "messages": [],
            "iteration_count": {},
        }
        result = await agent(state)
        so = result["safety_report"]
        assert so is not None
        assert so.recommended_action == "block"
        assert so.passed is False


class TestPhase2XPublish:
    """Phase-2 X-only publish E2E (dry-run + live DI)."""

    @pytest.mark.asyncio
    async def test_x_publisher_dry_run_and_live_receipts(self) -> None:
        """XPublisher returns dry_run_ok on dry_run and published on live DI."""
        reset_ledger()
        draft = _x_writer_output()
        safety = SafetyOutput(
            passed=True,
            risk_score=0.05,
            recommended_action="approve",
        )

        dry_req = PublishRequest(
            platform="x",
            draft=draft,
            visuals=None,
            safety=safety,
            idempotency_key="e2e-x-dry-0",
            dry_run=True,
        )
        live_req = PublishRequest(
            platform="x",
            draft=draft,
            visuals=None,
            safety=safety,
            idempotency_key="e2e-x-live-0",
            dry_run=False,
        )

        post_fn = AsyncMock(
            return_value={
                "tweet_id": "1900001",
                "url": "https://x.com/i/web/status/1900001",
            }
        )
        xpub = XPublisher(post_fn=post_fn)

        dry_result = await xpub(
            PublisherInput(request=dry_req),
            idempotency_key="e2e-x-dry-0",
        )
        live_result = await xpub(
            PublisherInput(request=live_req),
            idempotency_key="e2e-x-live-0",
        )
        reset_ledger()

        assert dry_result.ok is True
        assert dry_result.value is not None
        assert dry_result.value.receipt.platform == "x"
        assert dry_result.value.receipt.status == "dry_run_ok"

        assert live_result.ok is True
        assert live_result.value is not None
        assert live_result.value.receipt.platform == "x"
        assert live_result.value.receipt.status == "published"
        assert live_result.value.receipt.external_id == "1900001"

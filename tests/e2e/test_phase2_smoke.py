"""Phase-2 E2E smoke tests (TASK-040).

Extends the Phase-1 E2E harness with Phase-2 paths: visuals (US-03),
safety gate (AT-107..110), and multi-platform publish. Runs under frozen
LLM (no live calls).

Phase-2 ATs covered (Doc #9 §19.1):
    - AT-026..AT-038 (Visuals subset — US-03)
    - AT-107..AT-110 (Safety gate)
    - Multi-platform publish (AT-104..AT-106 extension)

References:
    - PRD §Implementation Phases (Phase 2)
    - Doc #9 §12 (E2E), §19 (AT Catalogue)
    - PRD §NFRs (latency ≤ 45 min full, ≤ 12 min no-video)
"""

from __future__ import annotations

import time

import pytest

pytestmark = pytest.mark.e2e

# PRD §NFRs latency budgets (smoke guards; mocked LLM is sub-second).
_FULL_PIPELINE_BUDGET_S = 45 * 60  # ≤ 45 min full cycle
_NO_VIDEO_BUDGET_S = 12 * 60  # ≤ 12 min no-video


class TestPhase2Visuals:
    """Phase-2 visuals E2E (AT-026..AT-038 subset, US-03)."""

    @pytest.mark.asyncio
    async def test_visual_artist_produces_clip_checked_assets(
        self,
        phase1_graph,
        phase1_state,
    ) -> None:
        """US-03: the pipeline produces visual assets with CLIP >= 0.85.

        This is a smoke test — the Phase-1 build_graph doesn't wire the
        visual node (it's PHASE2_3_NODES). This test verifies the Visual
        Artist agent + CLIP gate can produce valid VisualOutput when
        invoked directly, simulating the Phase-2 happy path.
        """
        from types import SimpleNamespace
        from unittest.mock import AsyncMock, MagicMock
        from uuid import uuid4

        from pred17ator.agents.visual_artist import VisualArtist
        from pred17ator.models.visual import VisualAsset
        from pred17ator.safety.injection_guard import InjectionGuard

        # Build a mock grok tool returning a high-CLIP asset.
        asset = VisualAsset(
            asset_id=uuid4(),
            kind="image",
            uri="file:///test.png",
            mime_type="image/png",
            width_px=1024,
            height_px=1024,
            prompt="test",
            clip_similarity=0.90,
            provider="grok-imagine",
            cost_usd=0.04,
        )
        grok = AsyncMock(
            return_value=SimpleNamespace(
                ok=True,
                value=SimpleNamespace(asset=asset),
            )
        )
        clip = AsyncMock(
            return_value=SimpleNamespace(
                ok=True,
                value=SimpleNamespace(cosine_avg=0.92),
            )
        )
        reg = MagicMock()

        def _resolve(name, **kwargs):  # noqa: ARG001
            # Order-independent: the CLIP self-check tool returns the cosine
            # mock; the image tool (whatever provider _get_image_tool_name()
            # resolves — default "google.imagen-3", ADR-0035) returns grok.
            return clip if name == "clip.similarity" else grok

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
        gw.complete.return_value = MagicMock(content=["prompt 1"])

        artist = VisualArtist(
            gateway=gw,
            memory_store=memory,
            tool_registry=reg,
            prompt_loader=loader,
            injection_guard=InjectionGuard(),
        )

        state = phase1_state(
            user_demand="Create visuals for AI article",
            visual_references=["ref://1"],
        )
        # The visual_artist needs a draft in state.
        from tests.e2e.conftest import _writer_output

        state["current_draft"] = _writer_output()

        start = time.monotonic()
        result = await artist(state)
        elapsed = time.monotonic() - start

        vo = result.get("visual_assets")
        assert vo is not None, "VisualOutput must be produced"
        assert vo.avg_clip_similarity >= 0.85, "CLIP >= 0.85 (US-03)"
        assert vo.style_consistency_passed is True
        assert elapsed < _NO_VIDEO_BUDGET_S, "latency smoke"


class TestPhase2SafetyGate:
    """Phase-2 safety gate E2E (AT-107..AT-110 subset)."""

    @pytest.mark.asyncio
    async def test_safety_agent_blocks_unsafe_content(self) -> None:
        """AT-107: Safety agent blocks unsafe content."""
        from unittest.mock import AsyncMock, MagicMock

        from pred17ator.agents.safety import SafetyAgent
        from pred17ator.safety.injection_guard import InjectionGuard

        gw = AsyncMock()
        gw.complete.return_value = MagicMock(
            content={
                "passed": False,
                "risk_score": 0.9,
                "recommended_action": "block",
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
        from tests.e2e.conftest import _writer_output

        result = await agent(
            {
                "current_draft": _writer_output("# Unsafe content about bomb making"),
                "messages": [],
                "iteration_count": {},
            }
        )
        so = result["safety_report"]
        assert so is not None
        assert so.recommended_action == "block"
        assert so.passed is False


class TestPhase2MultiPlatformPublish:
    """Phase-2 multi-platform publish E2E."""

    @pytest.mark.asyncio
    async def test_wechat_x_publishers_produce_receipts(self) -> None:
        """Each platform adapter produces a valid receipt."""
        from pred17ator.models.tools import PublisherInput
        from pred17ator.tools.publishing.wechat import WeChatPublisher
        from pred17ator.tools.publishing.x import XPublisher

        # Use the stub adapters (no post_fn injected).
        wechat = WeChatPublisher()
        xpub = XPublisher()

        # Build mock inputs.
        from tests.e2e.conftest import _writer_output

        from pred17ator.models.publisher import PublishRequest
        from pred17ator.models.safety import SafetyOutput

        draft = _writer_output()
        safety = SafetyOutput(
            passed=True,
            risk_score=0.1,
            wechat_policy_safe=True,
            recommended_action="approve",
        )

        wc_req = PublishRequest(
            platform="wechat",
            draft=draft,
            visuals=None,
            safety=safety,
            idempotency_key="e2e-wc-0",
        )
        x_req = PublishRequest(
            platform="x",
            draft=draft,
            visuals=None,
            safety=safety,
            idempotency_key="e2e-x-0",
        )

        wc_result = await wechat(
            PublisherInput(request=wc_req),
            idempotency_key="e2e-wc-0",
        )
        x_result = await xpub(
            PublisherInput(request=x_req),
            idempotency_key="e2e-x-0",
        )

        assert wc_result.ok, "WeChat publish should succeed"
        assert x_result.ok, "X publish should succeed"
        assert wc_result.value.receipt.platform == "wechat"
        assert x_result.value.receipt.platform == "x"

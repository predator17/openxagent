"""Visual Artist agent tests (TASK-030).

Covers ACs:
    (a) reference images passed to grok_imagine tool
    (b) VisualOutput populated with assets + CLIP scores
    (c) face-of-real-person guard refuses generation (EC-03a)
    (d) replay returns identical outputs

Mock policy: mocked LLMGateway.complete + mocked grok_imagine/clip tools
(MagicMock returning canned GrokImagineOutput/ClipSimilarityOutput). No
live calls.

References:
    - PRD US-03
    - Doc #4 F-03 (AC-03.1..03.5, EC-03a)
    - ADR-0004 (CLIP >= 0.85)
"""

from __future__ import annotations

import os

os.environ.pop("PRED17_VISUAL_PROVIDER", None)
os.environ["PRED17_VISUAL_PROVIDER"] = "grok.imagine"

from types import SimpleNamespace
from typing import Any
from unittest.mock import AsyncMock, MagicMock
from uuid import UUID, uuid4

import pytest

from pred17ator.agents.visual_artist import VisualArtist
from pred17ator.models.base import CostBreakdown, TraceMetadata
from pred17ator.models.tools import (  # noqa: F401 -- used in type refs
    ClipSimilarityOutput,
    GrokImagineOutput,
)
from pred17ator.models.visual import VisualAsset, VisualOutput
from pred17ator.models.writer import WriterOutput
from pred17ator.safety.injection_guard import InjectionGuard

_TRACE = TraceMetadata(
    run_id=UUID("00000000-0000-0000-0000-000000000030"),
    node_name="test",
    iteration=0,
    cost=CostBreakdown(llm_usd=0.0, total_usd=0.0),
    latency_ms=1,
)


# ---------------------------------------------------------------------------
# Fixture helpers
# ---------------------------------------------------------------------------


def _writer_output(markdown: str = "# AI Agents\n\n## Intro\n\nBody.\n") -> WriterOutput:
    from pred17ator.models.writer import (
        MediumAdaptation,
        WeChatAdaptation,
        XThreadAdaptation,
    )

    return WriterOutput(
        draft_markdown=markdown,
        medium=MediumAdaptation(title="T", subtitle="S", tags=["ai"]),
        wechat=WeChatAdaptation(
            title="T", summary="S", wechat_friendly_hooks=["h"], censorship_safe=True
        ),
        x_thread=XThreadAdaptation(thread_posts=["p"]),
        confidence_score=0.9,
        sources=["https://example.com"],
    )


def _visual_asset(
    uri: str = "file:///tmp/img1.png",
    clip: float = 0.90,
    asset_id: UUID | None = None,
) -> VisualAsset:
    return VisualAsset(
        asset_id=asset_id or uuid4(),
        kind="image",
        uri=uri,
        mime_type="image/png",
        width_px=1024,
        height_px=1024,
        prompt="a diagram",
        clip_similarity=clip,
        provider="grok-imagine",
        cost_usd=0.04,
    )


def _mock_gateway(prompts: list[str] | None = None) -> AsyncMock:
    """Mock gateway returning a JSON list of image prompts."""
    gw = AsyncMock()
    prompts = prompts or ["prompt 1", "prompt 2", "prompt 3"]
    resp = MagicMock()
    resp.content = prompts
    resp.model_used = "x-ai/grok-4.3"
    resp.cost = CostBreakdown(llm_usd=0.04, total_usd=0.04)
    resp.finish_reason = "stop"
    resp.fallback_chain_used = []
    gw.complete.return_value = resp
    return gw


def _mock_grok_tool(clip_score: float = 0.90) -> AsyncMock:
    """Mock grok.imagine tool returning a canned VisualAsset."""
    tool = AsyncMock()
    asset = _visual_asset(clip=clip_score)
    tool.return_value = SimpleNamespace(
        ok=True,
        value=SimpleNamespace(asset=asset),
    )
    return tool


def _mock_clip_tool(score: float = 0.90) -> AsyncMock:
    """Mock clip.similarity tool returning a canned score."""
    tool = AsyncMock()
    tool.return_value = SimpleNamespace(
        ok=True,
        value=SimpleNamespace(cosine_avg=score, cosine_per_ref=[score], passed=score >= 0.85),
    )
    return tool


def _mock_tool_registry(grok: AsyncMock | None = None, clip: AsyncMock | None = None) -> MagicMock:
    """Mock ToolRegistry resolving grok.imagine + clip.similarity."""
    reg = MagicMock()
    grok = grok or _mock_grok_tool()
    clip = clip or _mock_clip_tool()

    def resolve(name: str, **kwargs: Any) -> Any:  # noqa: ARG001
        if name == "grok.imagine":
            return grok
        if name == "clip.similarity":
            return clip
        raise ValueError("unknown tool")

    reg.resolve = resolve
    return reg


def _mock_memory(refs: list[str] | None = None) -> MagicMock:
    """Mock MemoryStore returning reference image URIs."""
    store = MagicMock()
    refs = refs or ["file:///ref1.png", "file:///ref2.png"]
    result = MagicMock()
    result.items = [{"metadata": {"uri": r}, "document": ""} for r in refs]
    store.query.return_value = result
    return store


def _mock_prompt_loader() -> MagicMock:
    loader = MagicMock()
    rendered = MagicMock()
    rendered.messages = [
        MagicMock(role="system", content="sys"),
        MagicMock(role="user", content="user"),
    ]
    loader.render.return_value = rendered
    return loader


def _state(
    draft: WriterOutput | None = None,
    references: list[str] | None = None,
) -> dict[str, Any]:
    return {
        "current_draft": draft or _writer_output(),
        "visual_references": references,
        "messages": [],
        "iteration_count": {
            "editor_critic": 0,
            "researcher": 0,
            "human_editor": 0,
            "safety": 0,
        },
    }


os.environ.pop("PRED17_VISUAL_PROVIDER", None)
os.environ["PRED17_VISUAL_PROVIDER"] = "grok.imagine"


def _make_artist(
    gateway=None,
    memory=None,
    tools=None,
    loader=None,
    guard=None,
) -> VisualArtist:
    return VisualArtist(
        gateway=gateway or _mock_gateway(),
        memory_store=memory or _mock_memory(),
        tool_registry=tools or _mock_tool_registry(),
        prompt_loader=loader or _mock_prompt_loader(),
        injection_guard=guard or InjectionGuard(),
    )


# ---------------------------------------------------------------------------
# AC (a) — reference images passed to grok_imagine
# ---------------------------------------------------------------------------


class TestReferenceImagesPassed:
    """AC-a: reference images from Memory are passed to the grok tool."""

    @pytest.mark.asyncio
    async def test_reference_uris_passed_to_grok(self) -> None:
        refs = ["file:///ref1.png", "file:///ref2.png", "file:///ref3.png"]
        grok = _mock_grok_tool()
        artist = _make_artist(memory=_mock_memory(refs), tools=_mock_tool_registry(grok=grok))
        await artist(_state(references=refs))
        # The grok tool was called with reference_image_uris = refs.
        assert grok.called
        call_input = grok.call_args[0][0]
        assert set(call_input.reference_image_uris) == set(refs)


# ---------------------------------------------------------------------------
# AC (b) — VisualOutput populated
# ---------------------------------------------------------------------------


class TestVisualOutputPopulated:
    """AC-b: VisualOutput is populated with assets + CLIP scores."""

    @pytest.mark.asyncio
    async def test_visual_output_has_assets(self) -> None:
        artist = _make_artist()
        result = await artist(_state())
        vo = result.get("visual_assets")
        assert vo is not None
        assert isinstance(vo, VisualOutput)
        assert len(vo.assets) >= 1
        assert vo.avg_clip_similarity >= 0.0

    @pytest.mark.asyncio
    async def test_clip_score_from_tool(self) -> None:
        clip = _mock_clip_tool(score=0.92)
        artist = _make_artist(tools=_mock_tool_registry(clip=clip))
        result = await artist(_state())
        vo = result["visual_assets"]
        assert vo.assets[0].clip_similarity == pytest.approx(0.92)
        assert vo.style_consistency_passed is True

    @pytest.mark.asyncio
    async def test_no_draft_returns_none(self) -> None:
        artist = _make_artist()
        result = await artist({"messages": [], "iteration_count": {}})
        assert result["visual_assets"] is None


# ---------------------------------------------------------------------------
# AC (c) — face-of-real-person guard (EC-03a)
# ---------------------------------------------------------------------------


class TestFaceGuard:
    """AC-c / EC-03a: face-of-real-person guard refuses generation."""

    @pytest.mark.asyncio
    async def test_face_guard_triggers(self) -> None:
        draft = _writer_output(markdown="# Article about a real person face\n\nContent.")
        artist = _make_artist()
        result = await artist(_state(draft=draft))
        assert result["visual_assets"] is None
        msg = result["messages"][0].content
        assert "face_guard_triggered" in msg

    @pytest.mark.asyncio
    async def test_no_face_proceeds(self) -> None:
        draft = _writer_output(markdown="# AI Agents Overview\n\nNo faces here.")
        artist = _make_artist()
        result = await artist(_state(draft=draft))
        assert result["visual_assets"] is not None


# ---------------------------------------------------------------------------
# AC (d) — replay determinism
# ---------------------------------------------------------------------------


class TestReplayDeterminism:
    """AC-d: replaying the same state + same mocks → identical outputs."""

    @pytest.mark.asyncio
    async def test_replay_produces_identical_assets(self) -> None:
        # Fixed UUIDs + fixed mock returns → deterministic output.
        fixed_id = UUID("00000000-0000-0000-0000-0000000000aa")
        grok = _mock_grok_tool()
        # Override the asset to have a fixed UUID.
        fixed_asset = _visual_asset(asset_id=fixed_id, clip=0.90)
        grok.return_value = SimpleNamespace(
            ok=True,
            value=SimpleNamespace(asset=fixed_asset),
        )
        artist1 = _make_artist(tools=_mock_tool_registry(grok=grok))
        artist2 = _make_artist(tools=_mock_tool_registry(grok=grok))
        state = _state()
        r1 = await artist1(state)
        r2 = await artist2(state)
        vo1, vo2 = r1["visual_assets"], r2["visual_assets"]
        assert vo1 is not None and vo2 is not None
        assert vo1.assets[0].asset_id == vo2.assets[0].asset_id
        assert vo1.avg_clip_similarity == vo2.avg_clip_similarity
        assert vo1.assets[0].uri == vo2.assets[0].uri


class TestMiniMaxFallbackWiring:
    """TASK-032 (AC-03.3): Grok->MiniMax fallback is wired into the agent."""

    @pytest.mark.asyncio
    async def test_minimax_fallback_used_when_grok_unavailable(self) -> None:
        """minimax.video registered + Grok fails -> generation falls back to MiniMax."""
        # Grok raises (simulated 5xx/NotImplementedError) so the agent
        # falls back to MiniMax (TASK-032, AC-03.3).
        grok = AsyncMock()
        grok.side_effect = NotImplementedError("grok unavailable")
        minimax = AsyncMock()
        # The fallback produces an image asset (provider stays grok-imagine
        # per the VisualAsset validator; fallback_used is the signal).
        minimax_asset = _visual_asset(clip=0.88)
        minimax.return_value = SimpleNamespace(ok=True, value=SimpleNamespace(asset=minimax_asset))
        reg = MagicMock()

        def resolve(name: str, **kwargs: Any) -> Any:  # noqa: ARG001
            if name == "grok.imagine":
                return grok
            if name == "clip.similarity":
                return _mock_clip_tool(0.88)
            if name == "minimax.video":
                return minimax
            raise ValueError("unknown tool")

        reg.resolve = resolve
        artist = _make_artist(tools=reg)
        result = await artist(_state())
        vo = result["visual_assets"]
        # MiniMax produced an asset → fallback_used reflected on the output.
        assert vo is not None
        assert len(vo.assets) >= 1
        assert vo.fallback_used is True

    @pytest.mark.asyncio
    async def test_no_fallback_when_minimax_not_registered(self) -> None:
        """Without a minimax.video tool, primary-only generation runs (no orchestrator)."""
        grok = _mock_grok_tool(0.90)
        reg = _mock_tool_registry(grok=grok)  # no minimax.video registered
        artist = _make_artist(tools=reg)
        result = await artist(_state())
        vo = result["visual_assets"]
        assert vo is not None
        assert vo.fallback_used is False

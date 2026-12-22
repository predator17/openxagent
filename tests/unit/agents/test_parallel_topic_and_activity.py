"""Unit tests for parallel TopicSelector (Defect #5) and agent activity events."""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime
import time
from typing import Any
from unittest.mock import AsyncMock, MagicMock
from uuid import UUID

from langchain_core.messages import AIMessage
import pytest

from pred17ator.agents._rule_engine import _RuleEngine
from pred17ator.agents.critic import Critic
from pred17ator.agents.editor import Editor
from pred17ator.agents.publisher import Publisher
from pred17ator.agents.researcher import Researcher
from pred17ator.agents.safety import SafetyAgent
from pred17ator.agents.scout import Scout
from pred17ator.agents.supervisor import Supervisor
from pred17ator.agents.topic_selector import TopicSelector
from pred17ator.agents.visual_artist import VisualArtist
from pred17ator.agents.writer import Writer
from pred17ator.graph.state import DEFAULT_ITERATION_COUNT, GraphState
from pred17ator.models.activity import ActivityEvent, activity_scope
from pred17ator.models.base import Citation, CostBreakdown, TraceMetadata
from pred17ator.models.critic import CriticOutput, RubricScore
from pred17ator.models.errors import BudgetExceededError, ErrorEnvelope
from pred17ator.models.publisher import PublishReceipt
from pred17ator.models.research import ResearchBrief, ResearchClaim
from pred17ator.models.safety import SafetyOutput
from pred17ator.models.scout import ScoutOutput, TopicProposal, TrendSignal
from pred17ator.models.tools import ImageGenOutput, PublisherOutputEnvelope, ToolEnvelope
from pred17ator.models.visual import VisualAsset
from pred17ator.models.writer import WriterOutput, XThreadAdaptation

_DT = datetime(2026, 12, 22, 12, 0, tzinfo=UTC)
_TRACE = TraceMetadata.unset()


def _citation() -> Citation:
    return Citation(
        url="https://x.com/trend/1",
        title="Signal",
        accessed_at=_DT,
        snippet="Evidence snippet",
        source_type="x",
    )


def _scout_output() -> ScoutOutput:
    return ScoutOutput(
        signals=[
            TrendSignal(
                keyword="AI Agents",
                platform="x",
                virality_score=0.9,
                sentiment_score=0.4,
                sample_posts=["Agents are shipping"],
                captured_at=_DT,
            )
        ],
        sanitized=True,
        trace=_TRACE,
    )


def _proposal(title: str = "Angle", virality: float = 0.85) -> TopicProposal:
    return TopicProposal(
        title=title,
        angle=f"Sharp take on {title}",
        target_platform="x",
        rationale="Strong engagement signal.",
        virality_score=virality,
        mood_alignment=0.5,
        projected_engagement=5000.0,
        citations=[_citation()],
        trace=_TRACE,
    )


def _brief() -> ResearchBrief:
    return ResearchBrief(
        topic_id=UUID("00000000-0000-0000-0000-000000000011"),
        summary="Verified summary of AI agent orchestration benchmarks.",
        key_facts=[
            ResearchClaim(claim="Claim 1", citations=[_citation()], confidence=0.95),
            ResearchClaim(claim="Claim 2", citations=[_citation()], confidence=0.90),
            ResearchClaim(claim="Claim 3", citations=[_citation()], confidence=0.88),
        ],
        trace=_TRACE,
    )


def _draft() -> WriterOutput:
    return WriterOutput(
        draft_markdown="# AI Agents\n\nConcise thread draft.",
        x_thread=XThreadAdaptation(thread_posts=["Post 1 about AI agents.", "Post 2 takeaways."]),
        confidence_score=0.9,
        sources=["https://x.com/trend/1"],
        trace=_TRACE,
    )


def _critic_output(score: float = 89.0) -> CriticOutput:
    rubric = [
        RubricScore(dimension=dim, weight=w, score=score, rationale="Strong quality band.")
        for dim, w in (
            ("engagement_potential", 0.25),
            ("clarity_readability", 0.20),
            ("emotional_resonance", 0.20),
            ("trend_mood_alignment", 0.15),
            ("factual_accuracy", 0.10),
            ("platform_optimization", 0.05),
            ("visual_synergy", 0.05),
        )
    ]
    return CriticOutput(
        iteration=0,
        overall_score=score,
        rubric=rubric,
        weighted_average=score,
        factual_accuracy_pct=95.0,
        quality_band="green",
        revise_suggestions=["Tighten hook"],
        trace=_TRACE,
    )


def _mock_loader() -> MagicMock:
    loader = MagicMock()
    rendered = MagicMock()
    rendered.messages = [
        MagicMock(role="system", content="system prompt"),
        MagicMock(role="user", content="user prompt"),
    ]
    loader.render.return_value = rendered
    return loader


def _llm_resp(content: str) -> MagicMock:
    return MagicMock(
        content=content,
        model_used="google/gemini-4-neon",
        cost=CostBreakdown(llm_usd=0.005, total_usd=0.005),
        finish_reason="stop",
        fallback_chain_used=[],
    )


class TestParallelTopicSelector:
    """Defect #5: TopicSelector runs all 3 distinct angle lenses concurrently."""

    @pytest.mark.asyncio
    async def test_generates_three_distinct_lens_proposals_concurrently(self) -> None:
        seen_prompts: list[str] = []

        async def _slow_complete(request: Any, **_kwargs: Any) -> MagicMock:
            idx = len(seen_prompts)
            seen_prompts.append(request.messages[-1]["content"])
            await asyncio.sleep(0.08)
            p = _proposal(title=f"Angle {idx + 1}", virality=0.9 - idx * 0.1)
            return _llm_resp(p.model_dump_json())

        gw = AsyncMock()
        gw.complete.side_effect = _slow_complete
        selector = TopicSelector(gateway=gw, prompt_loader=_mock_loader())

        state: GraphState = {
            "messages": [AIMessage(content=_scout_output().model_dump_json())],
            "user_demand": "AI agents",
            "iteration_count": dict(DEFAULT_ITERATION_COUNT),
        }

        events: list[ActivityEvent] = []
        t0 = time.monotonic()
        with activity_scope(events.append):
            result = await selector(state)
        elapsed = time.monotonic() - t0

        # Sequential would take >= 0.24s; parallel finishes in ~0.08s.
        assert elapsed < 0.20, f"Expected parallel execution (<0.20s), took {elapsed:.3f}s"
        assert len(result["topic_alternatives"]) == 3
        assert any("Contrarian" in p for p in seen_prompts)
        assert any("Data / Deep Breakdown" in p for p in seen_prompts)
        assert any("Builder / Story" in p for p in seen_prompts)
        assert any(
            e.kind == "activity" and e.node == "topic" and "in parallel" in e.title for e in events
        )

    @pytest.mark.asyncio
    async def test_parallel_topic_selector_propagates_budget_exceeded(self) -> None:
        budget_err = BudgetExceededError(
            ErrorEnvelope(
                code="budget.exceeded",
                message="Cap hit",
                severity="high",
                retryable=False,
                occurred_at=_DT,
            )
        )
        gw = AsyncMock()
        gw.complete.side_effect = [
            _llm_resp(_proposal("OK").model_dump_json()),
            budget_err,
            _llm_resp(_proposal("OK2").model_dump_json()),
        ]
        selector = TopicSelector(gateway=gw, prompt_loader=_mock_loader())
        state: GraphState = {
            "messages": [AIMessage(content=_scout_output().model_dump_json())],
            "user_demand": "AI agents",
            "iteration_count": dict(DEFAULT_ITERATION_COUNT),
        }
        with pytest.raises(BudgetExceededError):
            await selector(state)


class TestAllAgentsEmitActivityEvents:
    """Every core pipeline agent emits crisp activity events tagged with its node."""

    @pytest.mark.asyncio
    async def test_scout_researcher_writer_visual_emit_activity(self) -> None:
        guard = MagicMock()
        guard.check_clean.side_effect = lambda text, **_kw: text
        guard.check.side_effect = lambda text, **_kw: text

        memory = MagicMock()
        memory.query.return_value = MagicMock(items=[])

        registry = MagicMock()
        registry.resolve.side_effect = RuntimeError("no external tool")
        registry.list_tools.return_value = []

        loader = _mock_loader()

        # 1. Scout
        scout_gw = AsyncMock()
        scout_gw.complete.return_value = _llm_resp(_scout_output().model_dump_json())
        scout_events: list[ActivityEvent] = []
        with activity_scope(scout_events.append):
            await Scout(scout_gw, guard, registry, loader)(
                GraphState(user_demand="AI agents", messages=[])
            )
        assert any(e.node == "scout" and "trend signals" in e.title for e in scout_events)

        # 2. Researcher
        res_gw = AsyncMock()
        res_gw.complete.return_value = _llm_resp(_brief().model_dump_json())
        res_events: list[ActivityEvent] = []
        with activity_scope(res_events.append):
            await Researcher(res_gw, memory, registry, loader, guard)(
                GraphState(
                    topic_proposal=_proposal(),
                    iteration_count=dict(DEFAULT_ITERATION_COUNT),
                    messages=[],
                )
            )
        assert any(e.node == "researcher" and "citations" in e.title.lower() for e in res_events)

        # 3. Writer
        wr_gw = AsyncMock()
        wr_gw.complete.return_value = _llm_resp(_draft().model_dump_json())
        wr_events: list[ActivityEvent] = []
        with activity_scope(wr_events.append):
            await Writer(wr_gw, memory, loader, guard)(
                GraphState(
                    topic_proposal=_proposal(),
                    research_brief=_brief(),
                    post_mode="thread",
                    messages=[],
                )
            )
        assert any(e.node == "writer" and "Drafting X thread" in e.title for e in wr_events)

        # 4. VisualArtist
        vis_gw = AsyncMock()
        vis_gw.complete.return_value = _llm_resp('{"prompts": ["dark obsidian hardware"]}')
        fake_asset = VisualAsset(
            asset_id=UUID("00000000-0000-0000-0000-000000000099"),
            kind="image",
            uri="file:///tmp/x.png",
            mime_type="image/png",
            width_px=1280,
            height_px=720,
            prompt="dark obsidian hardware",
            clip_similarity=0.95,
            provider="openrouter/google/gemini-nano-banana-3",
            cost_usd=0.025,
        )
        fake_img_tool = AsyncMock(
            return_value=ToolEnvelope[ImageGenOutput](
                ok=True,
                value=ImageGenOutput(asset=fake_asset),
                cost=CostBreakdown(llm_usd=0.0, media_usd=0.025, total_usd=0.025),
                latency_ms=10,
                idempotency_key="k",
                tool_name="openrouter.image",
                tool_version="1.0",
            )
        )
        vis_reg = MagicMock()
        vis_reg.resolve.side_effect = lambda name, **_kw: (
            fake_img_tool if name == "openrouter.image" else None
        )
        vis_events: list[ActivityEvent] = []
        with activity_scope(vis_events.append):
            await VisualArtist(vis_gw, memory, vis_reg, loader, guard)(
                GraphState(current_draft=_draft(), image_count=1, messages=[])
            )
        assert any(e.node == "visual" and "visual" in e.title.lower() for e in vis_events)

    @pytest.mark.asyncio
    async def test_critic_editor_safety_publisher_supervisor_emit_activity(self) -> None:
        guard = MagicMock()
        guard.check_clean.side_effect = lambda text, **_kw: text
        guard.check.side_effect = lambda text, **_kw: text
        loader = _mock_loader()

        # 5. Critic
        cr_gw = AsyncMock()
        cr_gw.complete.return_value = _llm_resp(_critic_output().model_dump_json())
        cr_events: list[ActivityEvent] = []
        with activity_scope(cr_events.append):
            await Critic(cr_gw, loader)(
                GraphState(current_draft=_draft(), critic_history=[], messages=[])
            )
        assert any(e.node == "critic" and "7-dimension" in e.title for e in cr_events)

        # 6. Editor
        ed_gw = AsyncMock()
        ed_gw.complete.return_value = _llm_resp(_draft().model_dump_json())
        ed_events: list[ActivityEvent] = []
        with activity_scope(ed_events.append):
            await Editor(ed_gw, loader, guard)(
                GraphState(
                    current_draft=_draft(),
                    critic_history=[_critic_output(78.0)],
                    user_demand="AI agents",
                    messages=[],
                )
            )
        assert any(e.node == "editor" and "Refining" in e.title for e in ed_events)

        # 7. SafetyAgent
        sf_gw = AsyncMock()
        sf_gw.complete.return_value = _llm_resp(
            SafetyOutput(
                passed=True,
                risk_score=0.05,
                recommended_action="approve",
                trace=_TRACE,
            ).model_dump_json()
        )
        sf_events: list[ActivityEvent] = []
        with activity_scope(sf_events.append):
            await SafetyAgent(sf_gw, loader, guard)(GraphState(current_draft=_draft(), messages=[]))
        assert any(e.node == "safety" and "safety" in e.title.lower() for e in sf_events)

        # 8. Publisher
        receipt = PublishReceipt(
            platform="x",
            external_id="dry-1",
            url="https://x.com/i/status/dry-1",
            status="dry_run_ok",
            cost_usd=0.0,
            latency_ms=5,
            idempotency_key="t:publisher.x:1",
            trace=_TRACE,
        )
        x_adapter = AsyncMock(
            return_value=ToolEnvelope[PublisherOutputEnvelope](
                ok=True,
                value=PublisherOutputEnvelope(receipt=receipt),
                cost=CostBreakdown(llm_usd=0.0, total_usd=0.0),
                latency_ms=5,
                idempotency_key="t:publisher.x:1",
                tool_name="publisher.x",
                tool_version="1.0",
            )
        )
        pub_events: list[ActivityEvent] = []
        with activity_scope(pub_events.append):
            await Publisher(x_adapter=x_adapter)(
                GraphState(
                    human_approved=True,
                    current_draft=_draft(),
                    safety_report=SafetyOutput(
                        passed=True, risk_score=0.0, recommended_action="approve"
                    ),
                    dry_run=True,
                    messages=[],
                )
            )
        assert any(e.node == "publisher" and "X publish" in e.title for e in pub_events)

        # 9. Supervisor
        engine = MagicMock(spec=_RuleEngine)
        engine.evaluate.return_value = MagicMock(
            next_node="scout",
            rule_id="R01",
            description="Start with scout",
        )
        sup_events: list[ActivityEvent] = []
        with activity_scope(sup_events.append):
            await Supervisor(engine)(
                GraphState(iteration_count=dict(DEFAULT_ITERATION_COUNT), messages=[])
            )
        assert any(e.node == "supervisor" and "Routing to scout" in e.title for e in sup_events)

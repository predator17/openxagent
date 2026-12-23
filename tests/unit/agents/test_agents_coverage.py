"""Comprehensive unit tests for agent uncovered branches & edge cases.

Covers:
    - ``agents/scout.py``: ``_normalise_scout_payload`` edge cases, injection guard
      generic failure, tool allowlist reject, tool generic error, ``_call_llm``
      normalisation + ``BudgetExceededError`` + degraded output, prompt render error.
    - ``agents/visual_artist.py``: video generation (OpenRouter/Gemini/FFmpeg fallback +
      ``BudgetExceededError``), ``llm.image_gen`` fallback errors, ``_call_p13`` render
      error / list JSON / empty fallback / ``BudgetExceededError``, ``_fallback_prompts``
      without headings, ``_clip_self_check`` missing tool / error / ``vlm_disagree``.
    - ``agents/writer.py``: message extraction fallback, RAG sanitization/query errors,
      key aliasing, list/str/missing ``x_thread``, non-dict JSON, ``BudgetExceededError``,
      ``_build_platform_output``.
    - ``agents/safety.py``: injection block result, PII scan error, flag normalisation
      (unknown category/severity, short description, invalid confidence), ``BudgetExceededError``,
      ``_block_result`` & ``_error_result``.
    - ``agents/base.py`` & ``agents/_llm_fallback.py``: ``complete_with_schema`` signature
      fallback, ``parse_llm_json`` balanced-brace & non-str paths, ``_summarise_last_output``
      across all state stages, and inline prompt fallback.
    - ``agents/analyst.py``: writeback & error branches.
"""

from __future__ import annotations

from datetime import UTC, datetime
from types import SimpleNamespace
from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch
from uuid import uuid4

from langchain_core.messages import AIMessage
import pytest

from openxagent.agents import _llm_fallback
from openxagent.agents.analyst import PerformanceAnalyst
from openxagent.agents.base import (
    build_trace_from_response,
    complete_with_schema,
    parse_llm_json,
)
from openxagent.agents.safety import SafetyAgent
from openxagent.agents.scout import Scout, _normalise_scout_payload
from openxagent.agents.visual_artist import VisualArtist
from openxagent.agents.writer import Writer, _build_platform_output
from openxagent.config.models import ModelRoutingEntry, ModelsConfig
from openxagent.models.base import Citation, CostBreakdown, TraceMetadata
from openxagent.models.errors import BudgetExceededError, ErrorEnvelope
from openxagent.models.publisher import PublishReceipt
from openxagent.models.research import ResearchBrief, ResearchClaim
from openxagent.models.scout import ScoutOutput, TopicProposal
from openxagent.models.tools import ImageGenOutput, ToolEnvelope
from openxagent.models.visual import VisualAsset
from openxagent.models.writer import WriterOutput, XThreadAdaptation


def _budget_err() -> BudgetExceededError:
    return BudgetExceededError(
        ErrorEnvelope(
            code="budget.exceeded",
            message="cap hit",
            severity="high",
            retryable=False,
            occurred_at=datetime.now(UTC),
        )
    )


def _trace(node: str = "test") -> TraceMetadata:
    return TraceMetadata(
        run_id=uuid4(),
        node_name=node,
        iteration=0,
        cost=CostBreakdown(llm_usd=0.001, total_usd=0.001),
        latency_ms=5,
    )


def _fake_rendered() -> SimpleNamespace:
    return SimpleNamespace(
        messages=[SimpleNamespace(role="user", content="prompt body")],
    )


# ---------------------------------------------------------------------------
# agents/base.py & agents/_llm_fallback.py
# ---------------------------------------------------------------------------


class TestBaseAndLlmFallbackCoverage:
    """Cover shared LLM helpers and Supervisor P-03 fallback summary branches."""

    @pytest.mark.asyncio
    async def test_complete_with_schema_and_parse_llm_json_edges(self) -> None:
        # inspect.signature ValueError fallback passes kwargs directly
        called_kwargs: dict[str, Any] = {}

        async def _complete(_req: object, **kw: Any) -> str:
            called_kwargs.update(kw)
            return "ok"

        gw = SimpleNamespace(complete=_complete)
        with patch("inspect.signature", side_effect=ValueError("builtin")):
            res = await complete_with_schema(
                gw,
                {"m": 1},
                response_schema=ScoutOutput,
                fallback_chain=["m2"],
            )
        assert res == "ok"
        assert called_kwargs["response_schema"] is ScoutOutput
        assert called_kwargs["fallback_chain"] == ["m2"]

        # parse_llm_json: non-str JSONable, fenced JSON, and prose-wrapped array
        assert parse_llm_json(42) == 42
        assert parse_llm_json('```json\n{"a": 1}\n```') == {"a": 1}
        assert parse_llm_json("Here is output: [1, 2, 3] thanks!") == [1, 2, 3]
        assert parse_llm_json("broken {bad} then [7]") == [7]

        trace = build_trace_from_response(
            run_uuid=uuid4(),
            node_name="unit",
            response=SimpleNamespace(cost=None, model_used="google/gemini-4-neon"),
            latency_ms=12,
        )
        assert trace.cost.model_id == "google/gemini-4-neon"

    def test_llm_fallback_summaries_and_inline_prompt_fallback(self) -> None:
        topic = TopicProposal(
            title="Calm X Studios",
            angle="Minimalism",
            rationale="Works",
            virality_score=0.9,
            mood_alignment=0.8,
            projected_engagement=1000.0,
            citations=[Citation(url="https://x.com/i/status/1", title="X Post")],
            trace=_trace(),
        )
        assert _llm_fallback._summarise_last_output({"published": True}) == "published=True"
        st_safety: Any = {"safety_report": SimpleNamespace(recommended_action="block")}
        assert _llm_fallback._summarise_last_output(st_safety) == "safety=block"
        st_critic: Any = {"critic_history": [SimpleNamespace(overall_score=88.5)]}
        assert _llm_fallback._summarise_last_output(st_critic) == "critic_score=88.5"
        st_draft: Any = {"current_draft": object()}
        assert _llm_fallback._summarise_last_output(st_draft) == "draft_present=True"
        st_brief: Any = {"research_brief": object()}
        assert _llm_fallback._summarise_last_output(st_brief) == "research_complete=True"
        assert _llm_fallback._summarise_last_output({"topic_proposal": topic}).startswith(
            "topic=Calm X Studios"
        )

        # Inline fallback when PromptLoader raises
        with patch("openxagent.llm.prompts.PromptLoader.render", side_effect=RuntimeError("no")):
            msgs = _llm_fallback._render_fallback_prompt("writer", {"writer": 1}, {})
        assert len(msgs) == 2
        assert msgs[0]["role"] == "system"


# ---------------------------------------------------------------------------
# agents/scout.py
# ---------------------------------------------------------------------------


class TestScoutCoverage:
    """Cover ``_normalise_scout_payload`` and all Scout error/fallback branches."""

    def test_normalise_scout_payload_edges(self) -> None:
        trace = _trace("scout")
        with pytest.raises(TypeError, match="expected JSON object"):
            _normalise_scout_payload(["not-a-dict"], trace)

        out = _normalise_scout_payload(
            {
                "signals": "not-a-list",
            },
            trace,
        )
        assert out["signals"] == []

        cleaned = _normalise_scout_payload(
            {
                "signals": [
                    "skip-non-dict",
                    {"keyword": "   "},
                    {
                        "keyword": "Gemini 4",
                        "platform": "unknown_platform",
                        "virality_score": "bad-num",
                        "sentiment_score": "bad-sent",
                        "sample_posts": ["p" * 350, ""],
                    },
                ]
            },
            trace,
        )
        assert len(cleaned["signals"]) == 1
        sig = cleaned["signals"][0]
        assert sig["platform"] == "x"
        assert sig["virality_score"] == 0.5
        assert sig["sentiment_score"] == 0.0
        assert len(sig["sample_posts"][0]) == 280

    @pytest.mark.asyncio
    async def test_scout_error_normalisation_and_budget_branches(self) -> None:
        guard = MagicMock()
        guard.check_clean.side_effect = RuntimeError("guard glitch")
        tools = MagicMock()
        tools.resolve.return_value = AsyncMock(side_effect=RuntimeError("search crash"))
        tools.list_tools.return_value = []  # not allowed -> _resolve_tool returns None
        loader = MagicMock()
        loader.render.return_value = _fake_rendered()
        gw = MagicMock()
        gw.complete = AsyncMock(
            return_value=SimpleNamespace(
                content='{"signals": [{"keyword": "AI", "platform": "weird"}]}',
                cost=CostBreakdown(llm_usd=0.001, total_usd=0.001),
            )
        )

        scout = Scout(gw, guard, tools, loader)
        # Generic injection guard error returns ""
        assert scout._run_injection_guard("hello") == ""
        # Tool allowlist rejection returns None
        assert scout._resolve_tool() is None
        # _execute_tool generic exception returns None
        assert await scout._execute_tool(AsyncMock(side_effect=RuntimeError("boom")), "q") is None

        # _call_llm triggers _normalise_scout_payload when ScoutOutput.model_validate fails
        out = await scout._call_llm("ai", "", uuid4())
        assert len(out.signals) == 1
        assert out.signals[0].platform == "x"

        # BudgetExceededError propagates loudly
        gw.complete = AsyncMock(side_effect=_budget_err())
        with pytest.raises(BudgetExceededError):
            await scout._call_llm("ai", "", uuid4())

        # Generic LLM error returns honest empty degraded ScoutOutput
        gw.complete = AsyncMock(side_effect=RuntimeError("timeout"))
        degraded = await scout._call_llm("ai", "", uuid4())
        assert degraded.signals == []

        # Prompt render failure propagates from _build_messages
        loader.render.side_effect = ValueError("missing prompt")
        with pytest.raises(ValueError, match="missing prompt"):
            scout._build_messages("ai", "")


# ---------------------------------------------------------------------------
# agents/visual_artist.py
# ---------------------------------------------------------------------------


class TestVisualArtistCoverage:
    """Cover P-13 fallbacks, image/video tool fallbacks, BudgetExceededError, and CLIP check."""

    @pytest.mark.asyncio
    async def test_visual_artist_p13_and_image_fallback_branches(self) -> None:
        gw = MagicMock()
        memory = MagicMock()
        tools = MagicMock()
        loader = MagicMock()
        guard = MagicMock()
        artist = VisualArtist(gw, memory, tools, loader, guard)

        fb = artist._fallback_prompts("Plain first line without hash heading\nLine 2", count=1)
        assert "Plain first line" in fb[0]

        loader.render.side_effect = RuntimeError("render fail")
        prompts, vprompt, cost = await artist._call_p13(
            draft_text="Draft",
            reference_uris=[],
            image_count=1,
            include_video=False,
            run_uuid=uuid4(),
        )
        assert len(prompts) == 1 and vprompt is None and cost == 0.0

        loader.render.side_effect = None
        loader.render.return_value = _fake_rendered()
        gw.complete = AsyncMock(
            return_value=SimpleNamespace(
                content='["Neon studio shot", "Second visual"]',
                cost=CostBreakdown(llm_usd=0.002, total_usd=0.002),
            )
        )
        prompts_list, _, cost_list = await artist._call_p13(
            draft_text="Draft",
            reference_uris=[],
            image_count=2,
            include_video=False,
            run_uuid=uuid4(),
        )
        assert prompts_list == ["Neon studio shot", "Second visual"]
        assert cost_list == pytest.approx(0.002)

        gw.complete = AsyncMock(
            return_value=SimpleNamespace(
                content="12345",
                cost=CostBreakdown(llm_usd=0.0, total_usd=0.0),
            )
        )
        prompts_empty, _, _ = await artist._call_p13(
            draft_text="Draft",
            reference_uris=[],
            image_count=1,
            include_video=False,
            run_uuid=uuid4(),
        )
        assert len(prompts_empty) == 1

        gw.complete = AsyncMock(side_effect=_budget_err())
        with pytest.raises(BudgetExceededError):
            await artist._call_p13(
                draft_text="Draft",
                reference_uris=[],
                image_count=1,
                include_video=False,
                run_uuid=uuid4(),
            )

        tools.resolve.side_effect = KeyError("missing")
        assets, used_fb, gates = await artist._generate_images(
            ["p1"], [], thread_key="t1", iteration=0, provider="openrouter"
        )
        assert assets == [] and used_fb is False and gates is True

        fb_tool = AsyncMock(side_effect=RuntimeError("fb crash"))
        tools.resolve.side_effect = lambda name, **_kw: fb_tool if name == "llm.image_gen" else None
        assets2, _, _ = await artist._generate_images(
            ["p1"], [], thread_key="t1", iteration=0, provider="gemini"
        )
        assert assets2 == []

        fb_tool.side_effect = _budget_err()
        with pytest.raises(BudgetExceededError):
            await artist._generate_images(
                ["p1"], [], thread_key="t1", iteration=0, provider="gemini"
            )

    @pytest.mark.asyncio
    async def test_visual_artist_video_and_clip_branches(self) -> None:
        tools = MagicMock()
        artist = VisualArtist(MagicMock(), MagicMock(), tools, MagicMock(), MagicMock())

        tools.resolve.side_effect = KeyError("missing")
        vid_none, vid_fb = await artist._generate_video(
            "vp", [], thread_key="t1", iteration=0, provider="openrouter"
        )
        assert vid_none is None and vid_fb is False

        vid_asset = VisualAsset(
            asset_id=uuid4(),
            kind="video",
            uri="file:///tmp/out.mp4",
            mime_type="video/mp4",
            width_px=1280,
            height_px=720,
            duration_s=4.0,
            prompt="vp",
            provider="ffmpeg-local",
            cost_usd=0.0,
        )
        ok_vid_env = ToolEnvelope[ImageGenOutput](
            ok=True,
            value=ImageGenOutput(asset=vid_asset),
            cost=CostBreakdown(llm_usd=0.0, total_usd=0.0),
            latency_ms=10,
            idempotency_key="k",
            tool_name="ffmpeg.video",
            tool_version="1.0",
        )
        primary_vid = AsyncMock(side_effect=RuntimeError("api err"))
        fallback_vid = AsyncMock(return_value=ok_vid_env)

        def _resolve_vid(name: str, **_kw: object) -> object:
            if name == "gemini.video":
                return primary_vid
            if name == "ffmpeg.video":
                return fallback_vid
            raise KeyError(name)

        tools.resolve.side_effect = _resolve_vid
        v_res, v_used_fb = await artist._generate_video(
            "vp", [], thread_key="t1", iteration=0, provider="gemini"
        )
        assert v_res is not None and v_res.attached_tweet_index == 0 and v_used_fb is True

        primary_vid.side_effect = _budget_err()
        with pytest.raises(BudgetExceededError):
            await artist._generate_video("vp", [], thread_key="t1", iteration=0, provider="gemini")

        primary_vid.side_effect = RuntimeError("fail")
        fallback_vid.side_effect = RuntimeError("ffmpeg fail")
        v_none2, _ = await artist._generate_video(
            "vp", [], thread_key="t1", iteration=0, provider="gemini"
        )
        assert v_none2 is None

        fallback_vid.side_effect = _budget_err()
        with pytest.raises(BudgetExceededError):
            await artist._generate_video("vp", [], thread_key="t1", iteration=0, provider="gemini")

        tools.resolve.side_effect = KeyError("clip.similarity")
        assert await artist._clip_self_check("a.png", ["ref.png"], "t1", 0, 0) == (
            None,
            None,
            None,
        )

        tools.resolve.side_effect = lambda _name, **_kw: MagicMock()
        with patch(
            "openxagent.tools.images.clip_similarity.StyleConsistencyGate.evaluate",
            AsyncMock(side_effect=RuntimeError("clip err")),
        ):
            assert await artist._clip_self_check("a.png", ["ref.png"], "t1", 0, 0) == (
                None,
                None,
                None,
            )

        with patch(
            "openxagent.tools.images.clip_similarity.StyleConsistencyGate.evaluate",
            AsyncMock(return_value=(False, 0.85, 0.55, True)),
        ):
            assert await artist._clip_self_check("a.png", ["ref.png"], "t1", 0, 0) == (
                False,
                0.85,
                0.55,
            )


# ---------------------------------------------------------------------------
# agents/writer.py & agents/safety.py & agents/analyst.py
# ---------------------------------------------------------------------------


class TestWriterSafetyAndAnalystCoverage:
    """Cover Writer normalisation/fallback, Safety flag parsing/block, and Analyst writeback."""

    @pytest.mark.asyncio
    async def test_writer_extraction_aliases_and_error_branches(self) -> None:
        proposal = TopicProposal(
            title="AI Studios",
            angle="Calm UX",
            rationale="Resonates",
            virality_score=0.9,
            mood_alignment=0.8,
            projected_engagement=5000.0,
            citations=[Citation(url="https://x.com/i/status/2", title="Signal")],
            trace=_trace(),
        )
        cite = Citation(url="https://x.com/i/status/2", title="Signal")
        brief = ResearchBrief(
            summary="Research summary",
            key_facts=[
                ResearchClaim(claim="Fact 1", citations=[cite], confidence=0.9),
                ResearchClaim(claim="Fact 2", citations=[cite], confidence=0.9),
                ResearchClaim(claim="Fact 3", citations=[cite], confidence=0.9),
            ],
            trace=_trace(),
        )

        # Message-based extraction skips non-JSON and parses valid models
        state_msgs = {
            "messages": [
                AIMessage(content="not json"),
                AIMessage(content=proposal.model_dump_json()),
                AIMessage(content=brief.model_dump_json()),
            ]
        }
        assert Writer._extract_topic_proposal(state_msgs) is not None  # type: ignore[arg-type]
        assert Writer._extract_research_brief(state_msgs) is not None  # type: ignore[arg-type]

        gw = MagicMock()
        memory = MagicMock()
        memory.query.side_effect = RuntimeError("chroma down")
        loader = MagicMock()
        loader.render.return_value = _fake_rendered()
        guard = MagicMock()
        guard.check_clean.side_effect = RuntimeError("guard fail")

        writer = Writer(gw, memory, loader, guard)
        assert writer._sanitize_rag("context") == ""
        assert writer._call_rag(proposal) == ""

        # Non-dict JSON returns (None, False)
        gw.complete = AsyncMock(
            return_value=SimpleNamespace(
                content='["bad"]',
                cost=CostBreakdown(llm_usd=0.0, total_usd=0.0),
            )
        )
        out_none, _ = await writer._call_llm(proposal, brief, "", "", uuid4())
        assert out_none is None

        # Alias mapping + list x_thread + extra keys stripped + empty draft_markdown synthesized
        gw.complete = AsyncMock(
            return_value=SimpleNamespace(
                content=(
                    '{"posts": ["First sharp tweet", "Second sharp tweet"], '
                    '"draft": "", "extra_noise": 123}'
                ),
                cost=CostBreakdown(llm_usd=0.002, total_usd=0.002),
            )
        )
        out_list, _ = await writer._call_llm(proposal, brief, "", "", uuid4())
        assert out_list is not None
        assert len(out_list.x_thread.thread_posts) == 2
        assert "## Post 1" in out_list.draft_markdown

        # String x_thread & missing x_thread fallback to draft_markdown
        gw.complete = AsyncMock(
            return_value=SimpleNamespace(
                content='{"x_thread": "Single string tweet", "draft_markdown": "Body"}',
                cost=CostBreakdown(llm_usd=0.0, total_usd=0.0),
            )
        )
        out_str, _ = await writer._call_llm(proposal, brief, "", "", uuid4(), post_mode="single")
        assert out_str is not None and out_str.x_thread.mode == "single"

        gw.complete = AsyncMock(
            return_value=SimpleNamespace(
                content='{"x_thread": 999, "draft_markdown": "Fallback paragraph"}',
                cost=CostBreakdown(llm_usd=0.0, total_usd=0.0),
            )
        )
        out_fb, _ = await writer._call_llm(proposal, brief, "", "", uuid4())
        assert out_fb is not None and out_fb.x_thread.thread_posts == ["Fallback paragraph"]
        assert _build_platform_output(out_fb).x_thread.thread_posts

        # BudgetExceededError propagates
        gw.complete = AsyncMock(side_effect=_budget_err())
        with pytest.raises(BudgetExceededError):
            await writer._call_llm(proposal, brief, "", "", uuid4())

    @pytest.mark.asyncio
    async def test_safety_injection_block_flag_normalisation_and_budget(self) -> None:
        draft = WriterOutput(
            draft_markdown="Draft body",
            x_thread=XThreadAdaptation(thread_posts=["Tweet body"]),
            confidence_score=0.9,
        )
        entry = ModelRoutingEntry(
            model="google/gemini-4-neon",
            temperature=0.0,
            max_tokens=1024,
            timeout_seconds=30,
        )
        models_cfg = ModelsConfig(defaults=entry, agents={"safety": entry})
        gw = MagicMock()
        loader = MagicMock()
        loader.render.return_value = _fake_rendered()
        guard = MagicMock()
        guard.check.side_effect = RuntimeError("injected!")
        safety = SafetyAgent(gw, loader, guard, models_config=models_cfg)

        # Injection detected -> fail-closed block result
        blocked = await safety({"current_draft": draft})
        assert blocked["safety_report"].recommended_action == "block"
        assert blocked["safety_report"].passed is False

        # Flag normalisation edge cases (non-dict skipped, bad cat/sev/conf, short desc)
        built = SafetyAgent._build_safety_output(
            {
                "risk_score": 0.45,
                "recommended_action": "approve",
                "flags": [
                    "non-dict",
                    {
                        "category": "unknown_cat",
                        "severity": "extreme",
                        "description": "no",
                        "confidence": "nan-str",
                    },
                ],
            },
            trace=_trace("safety"),
            model_id="google/gemini-4-neon",
            extra_flags=[],
        )
        assert built.recommended_action == "revise"
        assert built.flags[0].category == "policy_risk"
        assert built.flags[0].severity == "medium"
        assert built.flags[0].confidence == 1.0

        # PII scan exception is swallowed cleanly & BudgetExceededError propagates
        with patch(
            "openxagent.observability.redaction.PIIScrubber.scrub",
            side_effect=RuntimeError("scrubber crash"),
        ):
            assert SafetyAgent._scan_pii("text") == []

        guard.check.side_effect = None
        gw.complete = AsyncMock(side_effect=_budget_err())
        with pytest.raises(BudgetExceededError):
            await safety({"current_draft": draft})

    @pytest.mark.asyncio
    async def test_analyst_writeback_and_missing_draft_paths(self) -> None:
        memory = MagicMock()
        analyst = PerformanceAnalyst(
            gateway=MagicMock(),
            prompt_loader=MagicMock(),
            memory_store=memory,
        )
        # Missing published / draft returns empty analytics_report safely
        unpub = await analyst({"published": False})
        assert unpub["analytics_report"] is None
        # Writeback failure is caught cleanly without crashing
        receipt = PublishReceipt(
            platform="x",
            external_id="12345",
            status="published",
            cost_usd=0.0,
            latency_ms=5,
            idempotency_key="k-an-1",
            trace=_trace("publisher"),
        )
        msg_bad = AIMessage(content='{"receipts": ["invalid"]}')
        msg_ok = AIMessage(
            content='{"receipts": [' + receipt.model_dump_json() + "]}",
        )
        with patch(
            "openxagent.memory.writeback.writeback_to_memory",
            AsyncMock(side_effect=RuntimeError("writeback err")),
        ):
            res = await analyst({"published": True, "messages": [msg_ok, msg_bad]})
        assert res["analytics_report"] is not None

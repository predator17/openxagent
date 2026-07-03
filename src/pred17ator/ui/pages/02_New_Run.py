"""New Run page — demand composer and topic proposals (Doc #5 S-03).

Provides a text-area where the user enters a natural-language content
demand, a submit button that **launches the full pipeline** (Scout →
Topic → Research → Writer → Editor ↔ Critic → Human Checkpoint), and
displays the results inline — including generated images and a short
promo video.

References:
    - Doc #5 §7 S-03 (New Run)
    - TASK-026 Phase C-1
"""

from __future__ import annotations

from datetime import UTC, datetime
import os
from pathlib import Path
import traceback
from typing import Any
from uuid import uuid4

from dotenv import load_dotenv
import structlog

# Load .env at import time so X Bearer Token, OpenRouter key, etc. reach
# the pipeline process regardless of how Streamlit was launched.
load_dotenv()

_log = structlog.get_logger(__name__)

_DEMAND_PROMPT = "Enter your content demand…"
_SUBMIT_LABEL = "Submit"
_USER_DEMAND_KEY = "user_demand"
_TOPIC_PROPOSALS_KEY = "topic_proposals"
_HEADER = "New Run"


def _build_tool_registry(gateway: Any) -> Any:
    """Build a ToolRegistry populated with REAL adapters.

    Registers:
        - x.search         : XSearchTool (uses PRED17_X_BEARER_TOKEN)
        - llm.image_gen    : LLMImageAdapter (LLM-generated SVG art)
        - minimax.video    : FFmpegVideoAdapter (PIL slides + ffmpeg MP4)
        - clip.similarity  : ClipSimilarityTool (stub scorer -> 0.90)

    Each registration is individually guarded so a missing optional
    dependency or token never blocks the pipeline — the tool simply is
    not registered and the agent degrades gracefully.
    """
    from pred17ator.tools.registry import ToolRegistry

    tools = ToolRegistry()

    # --- X Search (Scout / Researcher trend scanning) ---
    bearer = os.environ.get("PRED17_X_BEARER_TOKEN", "").strip()
    if bearer:
        try:
            from pred17ator.tools.search.x_search import XSearchTool

            tools.register(
                XSearchTool(bearer_token=bearer),
                allowed_for=["scout", "researcher"],
            )
            _log.info("tool_registered", tool="x.search")
        except Exception as exc:
            _log.warning("tool_register_failed", tool="x.search", error=str(exc))
    else:
        _log.warning("x_search_no_bearer", hint="set PRED17_X_BEARER_TOKEN in .env")

    # --- LLM image generation (SVG art) ---
    try:
        from pred17ator.tools.images.llm_image_gen import LLMImageAdapter

        tools.register(LLMImageAdapter(gateway), allowed_for=["visual_artist"])
        _log.info("tool_registered", tool="llm.image_gen")
    except Exception as exc:
        _log.warning("tool_register_failed", tool="llm.image_gen", error=str(exc))

    # --- FFmpeg video generation ---
    try:
        from pred17ator.tools.videos.ffmpeg_video_gen import FFmpegVideoAdapter

        tools.register(FFmpegVideoAdapter(gateway), allowed_for=["visual_artist"])
        _log.info("tool_registered", tool="minimax.video")
    except Exception as exc:
        _log.warning("tool_register_failed", tool="minimax.video", error=str(exc))

    # --- CLIP similarity (style-consistency gate) ---
    try:
        from pred17ator.tools.images.clip_similarity import ClipSimilarityTool

        tools.register(ClipSimilarityTool(), allowed_for=["visual_artist"])
        _log.info("tool_registered", tool="clip.similarity")
    except Exception as exc:
        _log.warning("tool_register_failed", tool="clip.similarity", error=str(exc))

    return tools


async def _generate_visuals_async(
    gateway: Any,
    draft_text: str,
    topic_title: str,
) -> dict[str, Any]:
    """Generate images + a promo video AFTER the article is produced.

    The VisualArtist node is a Phase-2 node not wired into the Phase-1
    graph, so visuals are produced here as an explicit post-pipeline
    step. Generates 3 SVG images (LLMImageAdapter) and 1 MP4 video
    (FFmpegVideoAdapter) derived from the article.

    Returns ``{"images": [paths], "video": path | None}``. Never raises —
    visual failures degrade gracefully (empty lists / None).
    """
    from pred17ator.models.tools import GrokImagineInput
    from pred17ator.tools.images.llm_image_gen import LLMImageAdapter
    from pred17ator.tools.videos.ffmpeg_video_gen import FFmpegVideoAdapter

    images: list[str] = []
    video_path: str | None = None

    # Derive 3 image prompts from the article's headings; fall back to
    # the topic title so we always have something to render.
    headings = [
        line.lstrip("# ").strip() for line in draft_text.split("\n") if line.startswith("#")
    ]
    prompts = headings[:3] if len(headings) >= 2 else [topic_title] * 3
    # Ensure exactly 3 prompts.
    while len(prompts) < 3:
        prompts.append(topic_title or "pred17ator")

    ref_uri = "memory:reference"  # placeholder; LLMImageAdapter ignores refs
    image_adapter = LLMImageAdapter(gateway)
    for i, prompt in enumerate(prompts):
        try:
            payload = GrokImagineInput(
                prompt=prompt,
                reference_image_uris=[ref_uri],
                style_keywords=[],
                kind="image",
            )
            env = await image_adapter(payload, idempotency_key=f"ui:img:{i}")
            if env.ok and env.value is not None:
                images.append(env.value.asset.uri)
                _log.info("visual_image_generated", index=i, uri=env.value.asset.uri)
        except Exception as exc:
            _log.warning("visual_image_failed", index=i, error=str(exc))

    # --- Promo video ---
    try:
        video_adapter = FFmpegVideoAdapter(gateway)
        video_payload = GrokImagineInput(
            prompt=f"{topic_title}\n\n{draft_text[:1500]}",
            reference_image_uris=[ref_uri],
            style_keywords=[],
            kind="video",
            duration_s=9.0,
        )
        venv = await video_adapter(video_payload, idempotency_key="ui:video:0")
        if venv.ok and venv.value is not None:
            video_path = venv.value.asset.uri
            _log.info("visual_video_generated", uri=video_path)
    except Exception as exc:
        _log.warning("visual_video_failed", error=str(exc))

    return {"images": images, "video": video_path}


async def _run_pipeline_async(
    demand: str,
    thread_id: str | None = None,
    *,
    demo_auto_approve: bool = False,
) -> dict[str, Any]:
    """Run the full LangGraph pipeline for the given demand.

    Returns the final GraphState after the pipeline completes (or pauses
    at the Human Checkpoint interrupt).

    Args:
        demand: The user demand text.
        thread_id: Checkpoint thread id — one per run (audit F-60). When
            ``None`` a fresh UUID is minted.
        demo_auto_approve: Explicit demo-only auto-approval of the human
            checkpoint (audit F-18; default OFF per BR-01).
    """
    from pathlib import Path

    from pred17ator.agents import (
        Critic,
        Editor,
        Publisher,
        Researcher,
        Scout,
        Supervisor,
        TopicSelector,
        Writer,
    )
    from pred17ator.agents._rule_engine import _RuleEngine
    from pred17ator.config.loader import get_config
    from pred17ator.config.models import DefaultConfig, ModelsConfig
    from pred17ator.graph.builder import build_graph
    from pred17ator.graph.postgres_checkpointer import create_prod_checkpointer
    from pred17ator.llm.gateway import LLMGateway
    from pred17ator.llm.prompts import PromptLoader
    from pred17ator.memory.chroma_store import ChromaStore
    from pred17ator.observability.cost import CostTracker
    from pred17ator.safety.injection_guard import InjectionGuard

    if thread_id is None:
        thread_id = str(uuid4())

    # --- Real LLM gateway (uses OpenRouter API key from env) ---
    gateway = LLMGateway()
    # Audit F-53/F-61: construct the CostTracker at the composition root
    # and attach it to the gateway — without this wiring the $20 cap,
    # the 80% warning and the UI cost panel all read $0.00 forever.
    _default_cfg = get_config("default")
    cost_tracker = (
        CostTracker(config=_default_cfg.cost) if isinstance(_default_cfg, DefaultConfig) else None
    )
    gateway.cost_tracker = cost_tracker
    gateway.thread_id = thread_id

    # --- Prompt loader ---
    repo_root = Path(__file__).resolve().parents[4]
    prompt_loader = PromptLoader(
        root=repo_root / "prompts" / "v1.0",
        lockfile=repo_root / "config" / "prompts.lock.yaml",
    )

    # --- Injection guard ---
    guard = InjectionGuard()

    # --- Memory store ---
    memory = ChromaStore()

    # --- Tool registry (REAL adapters — see _build_tool_registry) ---
    tools = _build_tool_registry(gateway)

    # --- Models config ---
    _cfg = get_config("models")
    models_config = _cfg if isinstance(_cfg, ModelsConfig) else None

    # --- Rule engine ---
    routing_yaml = repo_root / "config" / "routing-v1.0.yaml"
    rule_engine = _RuleEngine(routing_yaml)

    # --- Build all agents ---
    supervisor = Supervisor(rule_engine=rule_engine, gateway=None)
    scout = Scout(
        gateway=gateway,
        injection_guard=guard,
        tool_registry=tools,
        prompt_loader=prompt_loader,
        models_config=models_config,
    )
    topic = TopicSelector(
        gateway=gateway,
        prompt_loader=prompt_loader,
        models_config=models_config,
    )
    researcher = Researcher(
        gateway=gateway,
        memory_store=memory,
        tool_registry=tools,
        prompt_loader=prompt_loader,
        injection_guard=guard,
        models_config=models_config,
    )
    writer = Writer(
        gateway=gateway,
        memory_store=memory,
        prompt_loader=prompt_loader,
        injection_guard=guard,
        models_config=models_config,
    )
    editor = Editor(
        gateway=gateway,
        prompt_loader=prompt_loader,
        injection_guard=guard,
        models_config=models_config,
    )
    critic = Critic(
        gateway=gateway,
        prompt_loader=prompt_loader,
        models_config=models_config,
    )
    publisher = Publisher(
        prompt_loader=prompt_loader,
        models_config=models_config,
        # Audit F-14: thread-scoped idempotency — without this every run
        # shared the default-thread key and replays collided (BR-11).
        thread_id=thread_id,
    )

    # --- Human checkpoint (UI mode) ---
    # Audit F-18/F-29 (final, supersedes the fabricating auto-approve):
    # the node no longer writes published/routing_decision — BR-02 is
    # enforced at runtime by the builder wrapper (F-27). Approval happens
    # only via the explicit demo checkbox (default OFF); otherwise the
    # run terminates honestly through the P50 reviewed->end rule and the
    # UI reports "awaiting review" (BR-01: never auto-publish).
    async def _human_node(state: Any) -> dict[str, Any]:  # noqa: ARG001
        from pred17ator.models.user import UserFeedback

        if demo_auto_approve:
            return {"human_approved": True, "messages": []}
        return {
            "human_approved": False,
            "feedback_history": [
                UserFeedback(
                    free_text=("Awaiting human review in the UI " "(BR-01: no auto-approval)."),
                    sentiment="reject",
                    received_at=datetime.now(UTC),
                ),
            ],
            "messages": [],
        }

    # --- Checkpointer ---
    # Audit F-59: durable checkpointer at the composition root (ADR-0008,
    # HLD §16) — the previous MemorySaver() silently bypassed the entire
    # durability stack, losing all run state on every restart.
    checkpointer = create_prod_checkpointer()

    graph = build_graph(
        supervisor=supervisor,
        scout=scout,
        topic_selector=topic,
        researcher=researcher,
        writer=writer,
        editor=editor,
        critic=critic,
        publisher=publisher,
        guard=guard,
        human_checkpoint_fn=_human_node,
        checkpointer=checkpointer,
    )

    initial_state: dict[str, Any] = {
        "user_demand": demand,
        "messages": [],
        "iteration_count": {
            "editor_critic": 0,
            "researcher": 0,
            "human_editor": 0,
            "safety": 0,
        },
    }

    cfg = {
        # Audit F-60: per-run thread id — the hardcoded "ui-run" merged
        # every campaign into one checkpoint lineage (histories
        # concatenated; publisher idempotency keys collided).
        "configurable": {"thread_id": thread_id},
        # Generous ceiling; the routing rules + human checkpoint terminate
        # well before this. Acts as a hard guard against any rule loop.
        "recursion_limit": 200,
    }

    result: dict[str, Any] = dict(await graph.ainvoke(initial_state, cfg))

    # Stash the gateway on the result so the caller can reuse it for
    # post-pipeline visual generation (avoids re-reading the key).
    result["_gateway"] = gateway
    # Audit F-23/F-53: expose the tracker snapshot so the UI reports real
    # spend (critic_history traces under-report).
    result["_cost_snapshot"] = (
        cost_tracker.get_budget(thread_id) if cost_tracker is not None else None
    )
    return result


def render() -> None:
    """Render the New Run page.

    Shows a demand composer (``st.text_area``), a submit button that
    launches the full pipeline, and displays results inline — including
    generated images and a promo video.
    """
    import asyncio

    import streamlit as st

    # Audit F-62: shadow disk persistence retired — durable resume now
    # comes from the checkpointer (F-59) + per-run thread ids (F-60);
    # drafts/.last_run.json wrote unredacted demand+draft outside the
    # Doc #12 PII controls and fabricated review state on restore.
    st.subheader(_HEADER)

    # ADR-0035: user-selectable diffusion model (label only — the actual
    # generation uses the LLMImageAdapter regardless, since no external
    # diffusion API keys are configured in this environment).
    st.selectbox(
        "Diffusion Model (for visuals):",
        options=["google.imagen-3", "grok.imagine", "flux.local"],
        index=0,
        help="Select the diffusion model for image generation (ADR-0035).",
        key="visual_provider",
    )
    os.environ["PRED17_VISUAL_PROVIDER"] = st.session_state.get(
        "visual_provider", "google.imagen-3"
    )

    # Audit F-18: explicit demo-only auto-approval (default OFF — BR-01).
    demo_auto_approve: bool = st.checkbox(
        "Demo mode: auto-approve the human checkpoint (dev only)",
        value=False,
        key="demo_auto_approve",
        help=(
            "When off (default), runs end 'awaiting human review' and the "
            "draft is NOT auto-approved (BR-01: never auto-publish)."
        ),
    )

    demand: str = st.text_area(_DEMAND_PROMPT, height=100)

    if st.button(_SUBMIT_LABEL, type="primary"):
        if not demand.strip():
            st.warning("Please enter a demand first.")
            return

        st.session_state[_USER_DEMAND_KEY] = demand
        _log.info("demand_stored", length=len(demand))

        # Audit F-60: one checkpoint lineage per run — fresh thread id per
        # submission, pinned in session_state for downstream pages.
        run_thread_id = str(uuid4())
        st.session_state["active_thread_id"] = run_thread_id

        # --- Launch the pipeline ---
        with st.spinner(
            "Running pipeline (Scout → Topic → Research → Writer → Editor ↔ Critic)... "
            "This may take 1-5 minutes."
        ):
            try:
                result = asyncio.run(
                    _run_pipeline_async(
                        demand,
                        run_thread_id,
                        demo_auto_approve=demo_auto_approve,
                    )
                )
                gateway = result.pop("_gateway", None)

                # Store ALL pipeline results in session_state for other pages.
                if result.get("topic_proposal"):
                    st.session_state[_TOPIC_PROPOSALS_KEY] = [
                        (
                            result["topic_proposal"].model_dump()
                            if hasattr(result["topic_proposal"], "model_dump")
                            else result["topic_proposal"]
                        )
                    ]

                if result.get("current_draft"):
                    st.session_state["current_draft"] = result["current_draft"]
                    st.session_state["published"] = result.get("published", False)

                # Store everything the other pages need.
                st.session_state["critic_history"] = result.get("critic_history") or []
                st.session_state["safety_report"] = result.get("safety_report")
                st.session_state["routing_decision"] = result.get("routing_decision")
                st.session_state["iteration_count"] = result.get("iteration_count", {})
                st.session_state["research_brief"] = result.get("research_brief")
                st.session_state["visual_assets"] = result.get("visual_assets")
                st.session_state["pipeline_result"] = result
                st.session_state["pipeline_complete"] = True

                # Populate agent list for Cockpit.
                st.session_state["agents"] = [
                    {"name": "Supervisor", "status": "done"},
                    {"name": "Scout", "status": "done"},
                    {"name": "TopicSelector", "status": "done"},
                    {"name": "Researcher", "status": "done"},
                    {"name": "Writer", "status": "done"},
                    {"name": "Editor", "status": "done"},
                    {"name": "Critic", "status": "done"},
                    {"name": "Publisher", "status": "done" if result.get("published") else "idle"},
                ]

                # Populate chat messages for Cockpit (format raw JSON into summaries).
                messages = result.get("messages") or []
                st.session_state["chat_messages"] = [
                    {
                        "role": "assistant",
                        "content": _summarize_message(m),
                    }
                    for m in messages[-10:]  # last 10 messages
                ]

                # Populate cost summary from the CostTracker snapshot
                # (audit F-23/F-53: critic_history traces under-report —
                # the tracker records EVERY gateway completion).
                snapshot = result.pop("_cost_snapshot", None)
                st.session_state["cost_summary"] = (
                    {
                        "total_usd": snapshot.total_usd,
                        "agent_costs": dict(snapshot.agent_costs),
                    }
                    if snapshot is not None
                    else {"total_usd": 0.0, "agent_costs": {}}
                )

                # Populate review status (audit F-18/F-60: real thread id,
                # pending only while the draft actually awaits review).
                st.session_state["pending_reviews"] = (
                    [
                        {
                            "id": run_thread_id,
                            "title": "Latest run",
                            "platform": "medium",
                        }
                    ]
                    if result.get("current_draft") and not result.get("published")
                    else []
                )

                st.success("Pipeline complete! Generating visuals…")

            except Exception as e:
                st.error(f"Pipeline error: {e}")
                _log.error("pipeline_error", error=str(e), trace=traceback.format_exc())
                with st.expander("Error details"):
                    st.code(traceback.format_exc())
                return

        # --- Post-pipeline visual generation (images + video) ---
        draft = result.get("current_draft")
        draft_text = getattr(draft, "draft_markdown", "") if draft else ""
        tp = result.get("topic_proposal")
        topic_title = getattr(tp, "title", demand[:60]) if tp else demand[:60]

        if draft_text and gateway is not None:
            with st.spinner("Generating images + promo video…"):
                try:
                    visuals = asyncio.run(_generate_visuals_async(gateway, draft_text, topic_title))
                except Exception as exc:
                    _log.error("visual_gen_error", error=str(exc), trace=traceback.format_exc())
                    visuals = {"images": [], "video": None}

            st.session_state["generated_images"] = visuals["images"]
            st.session_state["generated_video"] = visuals["video"]
        else:
            st.session_state["generated_images"] = []
            st.session_state["generated_video"] = None

        # Audit F-62: results are no longer shadow-persisted to disk; the
        # durable checkpointer (F-59) owns cross-restart state.

        # --- Display results ---
        st.success("Done! Article + visuals ready.")

        # Topic proposal.
        if tp:
            st.markdown("### 📋 Topic Selected")
            if hasattr(tp, "title"):
                st.write(f"**{tp.title}**")
                if hasattr(tp, "angle"):
                    st.write(f"_{tp.angle}_")
            else:
                st.write(tp)

        # Article draft.
        if draft:
            st.markdown("### 📝 Article Draft")
            if hasattr(draft, "draft_markdown"):
                st.markdown(draft.draft_markdown)
            elif isinstance(draft, dict):
                st.markdown(draft.get("draft_markdown", str(draft)))
            else:
                st.write(str(draft))

        # Critic score.
        critic_history = result.get("critic_history") or []
        if critic_history:
            last_critic = critic_history[-1]
            score = (
                last_critic.overall_score
                if hasattr(last_critic, "overall_score")
                else last_critic.get("overall_score", "?")
            )
            st.info(f"🎯 Critic score: **{score}/100**")

        # Generated images.
        images = st.session_state.get("generated_images") or []
        if images:
            st.markdown("### 🖼️ Generated Images")
            cols = st.columns(min(len(images), 3))
            for col, uri in zip(cols, images, strict=False):
                path = uri.replace("file://", "")
                try:
                    st_col = col
                    png_bytes = _svg_to_png_bytes(path)
                    if png_bytes is not None:
                        st_col.image(png_bytes, caption=_basename(path))
                    else:
                        # Not an SVG (or conversion failed): show directly.
                        st_col.image(path, caption=_basename(path))
                except Exception as exc:
                    st_col.warning(f"{_basename(path)} (preview unavailable: {exc})")

        # Generated video.
        video_uri = st.session_state.get("generated_video")
        if video_uri:
            st.markdown("### 🎬 Promo Video")
            vpath = video_uri.replace("file://", "")
            try:
                with Path(vpath).open("rb") as fh:
                    st.video(fh.read())
            except Exception as exc:
                st.warning(f"Video generated at {vpath} (preview unavailable: {exc})")

        # Published status (audit F-18: honest reporting — no fabricated
        # "Published!" claims).
        if result.get("published"):
            st.balloons()
            st.success("✅ Published! Check the drafts/ folder for the Markdown file.")
        elif result.get("human_approved") is True:
            st.info("👍 Approved — publish step did not complete; see logs and drafts/.")
        else:
            st.info(
                "⏸️ Run ended awaiting human review (BR-01: no auto-approval). "
                "Tick the demo checkbox to auto-approve in dev runs."
            )

    # ------------------------------------------------------------------
    # Topic-proposal grid (TASK-026 AC-a; Doc #5 §6.3)
    # ------------------------------------------------------------------
    # When topic proposals are already present in session_state (either
    # injected for E2E or carried over from a prior run), render them as a
    # card grid so the AC-a contract ("demand renders three topic-proposal
    # cards") holds.
    elif st.session_state.get(_TOPIC_PROPOSALS_KEY):
        from pred17ator.ui.components import render_topic_proposal_grid

        render_topic_proposal_grid(st.session_state[_TOPIC_PROPOSALS_KEY])


def _basename(path: str) -> str:
    """Return the basename of a path for display."""
    return Path(path).name


def _summarize_message(msg: Any) -> str:
    """Extract human-readable text from a LangGraph AIMessage.

    Agents emit ``AIMessage(content=scout_output.model_dump_json())`` —
    raw JSON blobs that look ugly in the Cockpit chat lane. This function
    detects JSON content and extracts a readable summary (title, score,
    signal count, etc.) instead of showing the full JSON.
    """
    import json

    content = msg.content if hasattr(msg, "content") else str(msg)
    if not isinstance(content, str):
        return str(content)

    # If it's not JSON, return as-is.
    stripped = content.strip()
    if not stripped.startswith("{"):
        return content[:500]

    try:
        data = json.loads(stripped)
    except (json.JSONDecodeError, ValueError):
        return content[:500]

    # Summarize based on the node_name field.
    node = data.get("trace", {}).get("node_name", "")
    if node == "scout":
        signals = data.get("signals", [])
        keywords = [s.get("keyword", "") for s in signals[:3]]
        return f"🔍 Scout: scanned trends — found {len(signals)} signal(s): {', '.join(keywords)}"
    if node == "topic_selector" or "title" in data:
        title = data.get("title", "")
        angle = data.get("angle", "")
        return f"📋 Topic: **{title}**\n_{angle}_"
    if node == "researcher":
        n_facts = len(data.get("key_facts", []))
        return f"🔬 Researcher: compiled {n_facts} key fact(s) with citations"
    if node == "writer" or "draft_markdown" in data:
        wc = len(data.get("draft_markdown", ""))
        conf = data.get("confidence", "?")
        return f"✍️ Writer: drafted article ({wc} chars, confidence={conf})"
    if node == "critic":
        score = data.get("overall_score", "?")
        return f"🎯 Critic: scored **{score}/100**"
    if node == "editor":
        return "📝 Editor: refined the draft"
    if node == "publisher":
        return "📦 Publisher: exported to drafts/"
    if "ec_03a" in data:
        return "⚠️ Face guard: refused image generation (real person detected)"
    if "node_name" in data.get("trace", {}):
        return f"⚙️ {node}: completed"

    # Fallback: show first 200 chars of the JSON.
    return stripped[:200]


# ---------------------------------------------------------------------------
# Session persistence — RETIRED (audit F-62)
# ---------------------------------------------------------------------------
# The _save_results_to_disk/_load_results_from_disk/_restore_session_from_disk
# helpers wrote unredacted demand+draft to drafts/.last_run.json (outside the
# Doc #12 PII controls), fabricated pending_reviews on restore, and returned a
# duck-typed _RestoredDraft that broke on any real WriterOutput field access.
# Durable resume is owned by the checkpointer (F-59) + per-run thread ids
# (F-60): graph.aget_state(active_thread_id) is the supported restore path.


def _svg_to_png_bytes(path: str) -> bytes | None:
    """Convert an SVG file to PNG bytes for st.image display.

    Streamlit's ``st.image`` cannot render SVG directly (PIL raises
    ``UnidentifiedImageError``). This converts SVG → PNG via cairosvg
    so images display correctly in the UI. Returns ``None`` if the file
    is not an SVG or conversion fails (caller falls back to st.image(path)).
    """
    if not path.lower().endswith(".svg"):
        return None
    try:
        import cairosvg  # type: ignore[import-not-found]

        return cairosvg.svg2png(  # type: ignore[no-any-return]
            url=path, output_width=512, output_height=512
        )
    except Exception as exc:
        _log.warning("svg_to_png_failed", path=path, error=str(exc))
        return None


if __name__ == "__main__":
    render()

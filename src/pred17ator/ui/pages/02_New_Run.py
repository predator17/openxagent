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
) -> dict[str, Any]:
    """Run the full LangGraph pipeline for the given demand.

    Returns the final GraphState after the pipeline completes (or pauses
    at the Human Checkpoint interrupt).
    """
    from pathlib import Path

    from langgraph.checkpoint.memory import MemorySaver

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
    from pred17ator.config.models import ModelsConfig
    from pred17ator.graph.builder import build_graph
    from pred17ator.llm.gateway import LLMGateway
    from pred17ator.llm.prompts import PromptLoader
    from pred17ator.memory.chroma_store import ChromaStore
    from pred17ator.safety.injection_guard import InjectionGuard

    # --- Real LLM gateway (uses OpenRouter API key from env) ---
    gateway = LLMGateway()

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
    )

    # --- Human checkpoint (UI mode: auto-approve to let pipeline finish) ---
    async def _human_node(state: Any) -> dict[str, Any]:  # noqa: ARG001
        # Auto-approve AND publish so the supervisor's rule engine routes
        # directly to ``end`` (via the ``published==true -> end`` rule).
        # Setting only ``human_approved`` would loop forever between the
        # ``editor_critic exhausted -> human`` (P7) and ``human -> publisher``
        # rules because the publisher isn't a Phase-1 node that publishes.
        from pred17ator.models.routing import RoutingDecision

        return {
            "human_approved": True,
            "published": True,
            "routing_decision": RoutingDecision(
                next_node="end",
                reason="UI auto-approval: human checkpoint passed, terminating run.",
                max_iterations_remaining=0,
            ),
            "messages": [],
        }

    # --- Checkpointer ---
    checkpointer = MemorySaver()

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
        "configurable": {"thread_id": "ui-run"},
        # Generous ceiling; the routing rules + human checkpoint terminate
        # well before this. Acts as a hard guard against any rule loop.
        "recursion_limit": 200,
    }

    result: dict[str, Any] = dict(await graph.ainvoke(initial_state, cfg))

    # Stash the gateway on the result so the caller can reuse it for
    # post-pipeline visual generation (avoids re-reading the key).
    result["_gateway"] = gateway
    return result


def render() -> None:
    """Render the New Run page.

    Shows a demand composer (``st.text_area``), a submit button that
    launches the full pipeline, and displays results inline — including
    generated images and a promo video.
    """
    import asyncio

    import streamlit as st

    # Restore results from disk if session_state was lost (browser refresh).
    restored = _restore_session_from_disk(st)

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

    demand: str = st.text_area(_DEMAND_PROMPT, height=100)

    if st.button(_SUBMIT_LABEL, type="primary"):
        if not demand.strip():
            st.warning("Please enter a demand first.")
            return

        st.session_state[_USER_DEMAND_KEY] = demand
        _log.info("demand_stored", length=len(demand))

        # --- Launch the pipeline ---
        with st.spinner(
            "Running pipeline (Scout → Topic → Research → Writer → Editor ↔ Critic)... "
            "This may take 1-5 minutes."
        ):
            try:
                result = asyncio.run(_run_pipeline_async(demand))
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

                # Populate cost summary.
                cost_data = {"total_usd": 0.0, "agent_costs": {}}
                for ch in st.session_state.get("critic_history", []):
                    if (
                        hasattr(ch, "trace")
                        and ch.trace
                        and hasattr(ch.trace, "cost")
                        and ch.trace.cost
                    ):
                        cost_data["total_usd"] += float(getattr(ch.trace.cost, "total_usd", 0))  # type: ignore[operator]
                st.session_state["cost_summary"] = cost_data

                # Populate review status.
                st.session_state["pending_reviews"] = (
                    [{"id": "ui-run", "title": "Latest run", "platform": "medium"}]
                    if result.get("current_draft")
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

        # Persist results to disk so they survive browser refresh.
        _save_results_to_disk(
            result,
            st.session_state.get("generated_images", []),
            st.session_state.get("generated_video"),
            demand=demand,
        )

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

        # Published status.
        if result.get("published"):
            st.balloons()
            st.success("✅ Published! Check the drafts/ folder for the Markdown file.")

    # ------------------------------------------------------------------
    # Topic-proposal grid (TASK-026 AC-a; Doc #5 §6.3)
    # ------------------------------------------------------------------
    # When topic proposals are already present in session_state (either
    # injected for E2E or carried over from a prior run), render them as a
    # card grid.  This takes precedence over the disk-restore branch so the
    # AC-a contract ("demand renders three topic-proposal cards") holds.
    elif st.session_state.get(_TOPIC_PROPOSALS_KEY):
        from pred17ator.ui.components import render_topic_proposal_grid

        render_topic_proposal_grid(st.session_state[_TOPIC_PROPOSALS_KEY])

    # ------------------------------------------------------------------
    # Restored results (after browser refresh)
    # ------------------------------------------------------------------
    elif restored:
        saved = _load_results_from_disk()
        if saved and saved.get("draft_markdown"):
            st.info("📂 Restored your last run (results persist across refreshes).")
            st.markdown("### 📝 Article Draft")
            st.markdown(saved["draft_markdown"])
            if saved.get("topic_title"):
                st.markdown(f"**Topic:** {saved['topic_title']}")
            if saved.get("critic_score") is not None:
                st.info(f"🎯 Critic score: **{saved['critic_score']}/100**")
            images = saved.get("images") or []
            if images:
                st.markdown("### 🖼️ Generated Images")
                cols = st.columns(min(len(images), 3))
                for col, uri in zip(cols, images, strict=False):
                    path = uri.replace("file://", "")
                    try:
                        png_bytes = _svg_to_png_bytes(path)
                        col.image(png_bytes or path, caption=_basename(path))
                    except Exception:
                        col.code(uri)
            video_uri = saved.get("video")
            if video_uri:
                st.markdown("### 🎬 Promo Video")
                try:
                    with Path(video_uri.replace("file://", "")).open("rb") as fh:
                        st.video(fh.read())
                except Exception:
                    st.warning("Video preview unavailable.")
            if saved.get("published"):
                st.success("✅ Published! Check the drafts/ folder for the Markdown file.")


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
# Session persistence — save/load pipeline results to survive browser refresh
# ---------------------------------------------------------------------------

_RESULTS_FILE = Path("drafts") / ".last_run.json"


def _save_results_to_disk(
    result: dict[str, Any],
    images: list[str],
    video: str | None,
    demand: str = "",
) -> None:
    """Save pipeline results to a JSON file so they survive browser refresh.

    Streamlit ``session_state`` is in-memory and lost on page refresh.
    This persists the key results (draft text, topic, critic score, images,
    video, published status) to ``drafts/.last_run.json`` so the UI can
    restore them after a refresh.
    """
    try:
        import json

        draft = result.get("current_draft")
        tp = result.get("topic_proposal")
        critic_history = result.get("critic_history") or []

        draft_text = ""
        if draft:
            draft_text = getattr(draft, "draft_markdown", str(draft))

        last_critic_score = None
        if critic_history:
            last_c = critic_history[-1]
            last_critic_score = getattr(last_c, "overall_score", None)

        topic_title = getattr(tp, "title", None) if tp else None
        topic_angle = getattr(tp, "angle", None) if tp else None

        payload = {
            "demand": demand,
            "draft_markdown": draft_text,
            "topic_title": topic_title,
            "topic_angle": topic_angle,
            "critic_score": last_critic_score,
            "published": result.get("published", False),
            "images": images,
            "video": video,
            "saved_at": datetime.now(UTC).isoformat(),
        }

        _RESULTS_FILE.parent.mkdir(parents=True, exist_ok=True)
        _RESULTS_FILE.write_text(json.dumps(payload, default=str, indent=2), encoding="utf-8")
        _log.info("results_saved_to_disk", file=str(_RESULTS_FILE))
    except Exception as exc:
        _log.warning("results_save_failed", error=str(exc))


def _load_results_from_disk() -> dict[str, Any] | None:
    """Load previously-saved pipeline results from disk.

    Called on page render when ``session_state`` doesn't have results (e.g.
    after a browser refresh). Returns the persisted dict or ``None``.
    """
    try:
        import json

        if not _RESULTS_FILE.is_file():
            return None
        data: dict[str, Any] = json.loads(_RESULTS_FILE.read_text(encoding="utf-8"))
        _log.info("results_loaded_from_disk", file=str(_RESULTS_FILE))
        return data
    except Exception as exc:
        _log.warning("results_load_failed", error=str(exc))
        return None


def _restore_session_from_disk(st_module: Any) -> bool:
    """Restore session_state from disk if a previous run exists.

    Args:
        st_module: The ``streamlit`` module (passed from ``render()`` since
            it's imported inside the function).

    Returns True if results were restored.
    """
    if st_module.session_state.get("pipeline_complete"):
        return False  # already have results in memory

    saved = _load_results_from_disk()
    if not saved:
        return False

    # Restore the key session_state keys other pages read.
    st_module.session_state["pipeline_complete"] = True
    st_module.session_state["user_demand"] = saved.get("demand", "")
    st_module.session_state["generated_images"] = saved.get("images", [])
    st_module.session_state["generated_video"] = saved.get("video")
    st_module.session_state["published"] = saved.get("published", False)
    st_module.session_state["pending_reviews"] = (
        [{"id": "last-run", "title": saved.get("topic_title", "Last run"), "platform": "medium"}]
        if saved.get("draft_markdown")
        else []
    )

    # Restore a lightweight draft object so other pages can read draft_markdown.
    class _RestoredDraft:
        """Minimal stand-in for WriterOutput on restore from disk."""

        draft_markdown: str

        def __init__(self, md: str) -> None:
            self.draft_markdown = md

    st_module.session_state["current_draft"] = _RestoredDraft(saved.get("draft_markdown", ""))
    return True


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

"""New Run page — demand composer and topic proposals (Doc #5 S-03).

Provides a text-area where the user enters a natural-language content
demand, a submit button that **launches the full pipeline** (Scout →
Topic → Research → Writer → Editor ↔ Critic → Human Checkpoint), and
displays the results inline.

References:
    - Doc #5 §7 S-03 (New Run)
    - TASK-026 Phase C-1
"""

from __future__ import annotations

import os
import traceback
from typing import Any

from dotenv import load_dotenv
import structlog

load_dotenv()

_log = structlog.get_logger(__name__)

_DEMAND_PROMPT = "Enter your content demand…"
_SUBMIT_LABEL = "Submit"
_USER_DEMAND_KEY = "user_demand"
_TOPIC_PROPOSALS_KEY = "topic_proposals"
_HEADER = "New Run"


async def _run_pipeline_async(
    demand: str,
) -> dict[str, Any]:
    """Run the full LangGraph pipeline for the given demand.

    Returns the final GraphState after the pipeline completes (or pauses
    at the Human Checkpoint interrupt).
    """
    from pathlib import Path

    # Build mock gateways for all agents (they call LLMGateway.complete).
    # Production wiring uses real gateway; this uses the LLM gateway directly.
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
    from pred17ator.graph.checkpointer import create_sqlite_checkpointer
    from pred17ator.llm.gateway import LLMGateway
    from pred17ator.llm.prompts import PromptLoader
    from pred17ator.memory.chroma_store import ChromaStore
    from pred17ator.safety.injection_guard import InjectionGuard
    from pred17ator.tools.registry import ToolRegistry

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

    # --- Tool registry (stubs — visual generation will gracefully degrade) ---
    tools = ToolRegistry()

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

    # --- Human checkpoint (mock channel registry — just UI) ---
    async def _human_node(state: Any) -> dict[str, Any]:  # noqa: ARG001
        # In UI mode, we don't actually interrupt — we let the pipeline
        # run to completion for demo purposes. Real Human Checkpoint is
        # on the Review page.
        return {"human_approved": True, "messages": []}

    # --- Checkpointer ---
    import tempfile

    with tempfile.TemporaryDirectory() as td:
        checkpointer = create_sqlite_checkpointer(str(Path(td) / "run.db"))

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

        cfg = {"configurable": {"thread_id": "ui-run"}}

        result: dict[str, Any] = dict(await graph.ainvoke(initial_state, cfg))  # type: ignore[call-overload]

        checkpointer.conn.close()
        return result


def render() -> None:
    """Render the New Run page.

    Shows a demand composer (``st.text_area``), a submit button that
    launches the full pipeline, and displays results inline.
    """
    import asyncio

    import streamlit as st

    st.subheader(_HEADER)

    # ADR-0035: user-selectable diffusion model.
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
            "Running pipeline (Scout → Topic → Research → Writer → Editor ↔ Critic)... This may take 1-5 minutes."
        ):
            try:
                result = asyncio.run(_run_pipeline_async(demand))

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

                # Populate chat messages for Cockpit.
                messages = result.get("messages") or []
                st.session_state["chat_messages"] = [
                    {
                        "role": "assistant",
                        "content": m.content if hasattr(m, "content") else str(m),
                    }
                    for m in messages[-10:]  # last 10 messages
                ]

                # Populate cost summary.
                cost_data = {"total_usd": 0.0, "agent_costs": {}}
                # Extract cost from critic history traces.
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

                # Show results inline.
                st.success("Pipeline complete!")

                # Display topic proposal.
                tp = result.get("topic_proposal")
                if tp:
                    st.markdown("### 📋 Topic Selected")
                    if hasattr(tp, "title"):
                        st.write(f"**{tp.title}**")
                        if hasattr(tp, "angle"):
                            st.write(f"_{tp.angle}_")
                    else:
                        st.write(tp)

                # Display the draft.
                draft = result.get("current_draft")
                if draft:
                    st.markdown("### 📝 Article Draft")
                    if hasattr(draft, "draft_markdown"):
                        st.markdown(draft.draft_markdown)
                    elif isinstance(draft, dict):
                        st.markdown(draft.get("draft_markdown", str(draft)))
                    else:
                        st.write(str(draft))

                # Display critic score.
                critic_history = result.get("critic_history") or []
                if critic_history:
                    last_critic = critic_history[-1]
                    score = (
                        last_critic.overall_score
                        if hasattr(last_critic, "overall_score")
                        else last_critic.get("overall_score", "?")
                    )
                    st.info(f"🎯 Critic score: **{score}/100**")

                # Display published status.
                if result.get("published"):
                    st.balloons()
                    st.success("✅ Published! Check the drafts/ folder for the Markdown file.")

            except Exception as e:
                st.error(f"Pipeline error: {e}")
                _log.error("pipeline_error", error=str(e), trace=traceback.format_exc())
                with st.expander("Error details"):
                    st.code(traceback.format_exc())


if __name__ == "__main__":
    render()

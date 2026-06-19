"""pred17ator — Streamlit app entry point.

Run with: ``uv run streamlit run src/pred17ator/ui/app.py``

This is the multipage app shell. Streamlit auto-discovers pages in the
``pages/`` directory. This file renders the home page.

References:
    - PRD §UI/UX Design
    - Doc #5 (UI/UX Design Specifications)
"""

from __future__ import annotations

import os

import streamlit as st

# Load .env if python-dotenv is available (for local dev).
try:
    from dotenv import load_dotenv

    load_dotenv()
except ImportError:
    pass

st.set_page_config(
    page_title="pred17ator",
    page_icon="🤖",
    layout="wide",
    initial_sidebar_state="expanded",
)

# --- Sidebar: status ---
with st.sidebar:
    st.markdown("## 🤖 pred17ator")
    st.caption("Multi-agent content creation system")

    or_key = os.environ.get("PRED17_OPENROUTER_API_KEY", "")
    x_key = os.environ.get("PRED17_X_BEARER_TOKEN", "")

    st.markdown("---")
    st.markdown("### 🔑 Credentials")

    if or_key and or_key != "sk-or-...":
        st.success("✅ OpenRouter API key detected")
    else:
        st.error("❌ OpenRouter API key missing")

    if x_key:
        st.success("✅ X Bearer Token detected")
    else:
        st.warning("⚠️ X Bearer Token missing (trend scanning disabled)")

    st.markdown("---")
    env = os.environ.get("PRED17_ENV", "dev")
    st.caption(f"Environment: **{env}**")

    cost_cap = os.environ.get("PRED17_COST_CAP_USD", "20.0")
    st.caption(f"Cost cap: **${cost_cap}/campaign**")

    provider = os.environ.get("PRED17_VISUAL_PROVIDER", "google.imagen-3")
    st.caption(f"Diffusion model: **{provider}**")

# --- Main page ---
st.title("🤖 pred17ator")
st.markdown("---")

st.markdown(
    """
    ### Welcome to pred17ator

    A self-hosted, multi-agent content creation system powered by LangGraph.

    **How it works:**

    1. **📥 New Run** — Type a demand (e.g., "Write about AI agents for Medium")
    2. **🔧 Cockpit** — Watch the pipeline: Scout → Topic → Research → Write → Edit ↔ Critic
    3. **✅ Review** — Approve or revise at the Human Checkpoint
    4. **📤 Publish** — Get your article (Markdown export)
    5. **💰 Cost** — Track spending per campaign

    **The pipeline:**

    ```mermaid
    graph LR
        Demand --> Scout --> Topic --> Research
        Research --> Writer --> Editor <--> Critic
        Critic --> Human --> Publisher
    ```

    ---
    """
)

col1, col2, col3 = st.columns(3)

with col1:
    st.metric("Agents", "11")
    st.caption(
        "Scout, Topic, Researcher, Writer, Editor, Critic, Safety, Visual, Publisher, Analyst, Supervisor"
    )

with col2:
    st.metric("Platforms", "3+")
    st.caption("Medium (Markdown export), X (trend scan), WeChat (manual)")

with col3:
    st.metric("Cost Cap", "$20")
    st.caption("Per campaign (BR-07)")

st.markdown("---")
st.markdown("### 🚀 Get started")
st.markdown("Go to **📥 New Run** in the sidebar to create your first article.")

"""Test fixture Streamlit app — injects mock GraphState per scenario.

This app is launched as a subprocess by ``conftest.py`` for Playwright E2E
tests.  It reads the ``scenario`` query parameter, injects a canned
``GraphState`` snapshot into ``st.session_state``, and delegates rendering
to the **real** production page modules under
``src/pred17ator/ui/pages/``.

Per TASK-026 KD-6, E2E tests never invoke a live LangGraph; instead they
inject a deterministic state snapshot so the rendered DOM is reproducible
(Doc #9 §15 — deterministic layers never call a live LLM).

After the page renders, :func:`_expose_e2e_status` emits small
``E2E_STATUS:`` captions that let Playwright assert on session_state
mutations (e.g. the Approve click and the feedback round-trip) which are
otherwise invisible in the DOM.

References:
    - Doc #5 §3-§7 (page contracts)
    - Doc #9 §12 (Layer 6 E2E), §15 (deterministic layers)
    - TASK-026 Phase C-3, KD-6 (mock graph invocation)
"""

from __future__ import annotations

import importlib.util
from pathlib import Path
import sys
from typing import Any

import streamlit as st
import structlog

from pred17ator.ui.theme import inject_theme_css

_log = structlog.get_logger(__name__)

# Page modules live under the installed pred17ator package (digit-prefixed
# filenames cannot be imported via a normal ``import`` statement).
_PAGES_DIR = Path(__import__("pred17ator").__file__).resolve().parent / "ui" / "pages"

# Display name + agent status for all eleven front-of-house agents (Doc #5
# §4.3).  The Cockpit renders one AgentCard per entry.
_FRONT_OF_HOUSE_AGENTS: list[tuple[str, str]] = [
    ("Supervisor", "idle"),
    ("Scout", "done"),
    ("Topic Selector", "done"),
    ("Researcher", "done"),
    ("Writer", "working"),
    ("Visual Artist", "idle"),
    ("Editor", "idle"),
    ("Critic", "idle"),
    ("Safety", "idle"),
    ("Publisher", "idle"),
    ("Analyst", "idle"),
]

# Three realistic topic proposals (Doc #5 §6.3 TopicProposalGrid, AC-a).
_THREE_PROPOSALS: list[dict[str, Any]] = [
    {
        "title": "AI Trends 2026",
        "angle": "The generative-AI landscape",
        "virality_score": 0.85,
        "mood_alignment": 0.72,
        "target_platform": "medium",
        "rationale": "Sustained search momentum and broad appeal.",
    },
    {
        "title": "Quantum Computing Leap",
        "angle": "Error-correction breakthrough",
        "virality_score": 0.62,
        "mood_alignment": 0.55,
        "target_platform": "wechat",
        "rationale": "Niche but high-engagement technical audience.",
    },
    {
        "title": "Edge AI on Device",
        "angle": "On-device inference frontier",
        "virality_score": 0.78,
        "mood_alignment": 0.68,
        "target_platform": "x",
        "rationale": "Strong thread potential and developer reach.",
    },
]

# Scenario → (page filename, session_state snapshot).  The state dicts mirror
# the GraphState shapes consumed by each page's selectors (see
# state_binding.py and tests/unit/ui/test_pages.py).
SCENARIOS: dict[str, dict[str, Any]] = {
    "empty": {
        "page": "01_Home.py",
        "state": {},
    },
    "new_run": {
        "page": "02_New_Run.py",
        "state": {"topic_proposals": _THREE_PROPOSALS},
    },
    "cockpit": {
        "page": "03_Cockpit.py",
        "state": {
            "agents": [{"name": name, "status": status} for name, status in _FRONT_OF_HOUSE_AGENTS],
            "chat_messages": [
                {"role": "user", "content": "Write about AI trends"},
                {
                    "role": "assistant",
                    "content": "On it — drafting now.",
                    "agent_name": "Writer",
                },
            ],
            "routing_decision": {
                "next_node": "writer",
                "cost_so_far_usd": 4.5,
                "cost_cap_usd": 20.0,
            },
            "iteration_count": {
                "editor_critic": 1,
                "researcher": 1,
                "safety": 0,
                "human_editor": 0,
            },
            "current_draft": {"medium": {"title": "AI Trends 2026"}},
        },
    },
    "review": {
        "page": "04_Review.py",
        "state": {
            "current_draft": {
                "medium": {
                    "title": "AI Trends 2026",
                    "subtitle": "The generative frontier",
                },
                "wechat": {"title": "AI趋势2026", "summary": "生成式AI的前沿"},
                "x_thread": {"thread_posts": ["Post 1 of 3", "Post 2 of 3"]},
            },
            "critic_history": [
                {"overall_score": 88.0, "rubric": {"accuracy": 90, "style": 85}},
            ],
            "safety_report": {
                "recommended_action": "approve",
                "passed": True,
                "wechat_policy_safe": True,
            },
            "routing_decision": {
                "cost_so_far_usd": 6.0,
                "cost_cap_usd": 20.0,
                "next_node": "review",
            },
        },
    },
    "review_block": {
        "page": "04_Review.py",
        "state": {
            "current_draft": {"medium": {"title": "Draft pending"}},
            "critic_history": [{"overall_score": 60.0}],
            "safety_report": {
                "recommended_action": "block",
                "passed": False,
            },
            "routing_decision": {
                "cost_so_far_usd": 6.0,
                "cost_cap_usd": 20.0,
                "next_node": "review",
            },
        },
    },
    "publish": {
        "page": "05_Publish.py",
        "state": {
            "human_approved": True,
            "published": False,
            "publish_results": [],
        },
    },
    "cost_warning": {
        "page": "06_Cost.py",
        "state": {
            "cost_summary": {
                "total_usd": 17.0,
                "cap_usd": 20.0,
                "agent_costs": {
                    "writer": 8.0,
                    "researcher": 5.0,
                    "scout": 4.0,
                },
            },
        },
    },
}

_E2E_PREFIX = "E2E_STATUS"

# Module cache so Streamlit reruns do not re-exec the page file.
_PAGE_MODULE_CACHE: dict[str, Any] = {}


def _load_page(filename: str) -> Any:
    """Load a digit-prefixed page module by filename (cached).

    Page files start with a digit and cannot be imported with a normal
    ``import``; this helper resolves the file under ``ui/pages/`` and
    executes it once.  Subsequent calls return the cached module so that
    Streamlit script reruns remain cheap.

    Args:
        filename: Page file name relative to ``ui/pages/``.

    Returns:
        The loaded module object exposing a ``render()`` callable.
    """
    if filename in _PAGE_MODULE_CACHE:
        return _PAGE_MODULE_CACHE[filename]
    page_path = _PAGES_DIR / filename
    mod_name = f"_e2e_page_{filename.removesuffix('.py')}"
    if mod_name in sys.modules:
        module = sys.modules[mod_name]
    else:
        spec = importlib.util.spec_from_file_location(mod_name, page_path)
        assert spec is not None, f"Cannot create spec for {page_path}"
        assert spec.loader is not None, f"Missing loader for {page_path}"
        module = importlib.util.module_from_spec(spec)
        sys.modules[mod_name] = module
        spec.loader.exec_module(module)
    _PAGE_MODULE_CACHE[filename] = module
    return module


def _expose_e2e_status() -> None:
    """Render captions exposing session_state mutations for E2E assertion.

    These captions are a test-fixture-only affordance: they let Playwright
    verify that user actions (Approve click, feedback submit) actually
    mutated ``st.session_state`` into the expected ``UserFeedback`` /
    approval shape — the data round-trip that AC-b and AC-c require.
    """
    if st.session_state.get("human_approved"):
        st.caption(f"{_E2E_PREFIX}: human_approved=True")
    feedback = st.session_state.get("user_feedback")
    if isinstance(feedback, dict):
        text = str(feedback.get("free_text", ""))
        st.caption(f"{_E2E_PREFIX}: user_feedback stored ({len(text)} chars)")


def main() -> None:
    """Render the pred17ator E2E fixture app for the active scenario."""
    st.set_page_config(
        page_title="pred17ator (E2E)",
        page_icon="🦁",
        layout="wide",
        initial_sidebar_state="collapsed",
    )
    st.markdown(inject_theme_css(), unsafe_allow_html=True)

    scenario = st.query_params.get("scenario", "empty")
    _log.info("e2e_scenario", scenario=scenario)
    config = SCENARIOS.get(scenario, SCENARIOS["empty"])

    for key, value in config["state"].items():
        st.session_state[key] = value

    page = _load_page(config["page"])
    page.render()

    _expose_e2e_status()


if __name__ == "__main__":
    main()

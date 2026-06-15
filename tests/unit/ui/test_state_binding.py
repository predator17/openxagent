"""Unit tests for state_binding.py pure selector functions.

The selectors receive ``dict[str, Any]`` (GraphState serialised as a dict)
and return UI-ready data structures.  They are **pure functions** with no
Streamlit dependency and no GraphState writes.  They must handle empty
state gracefully and read attributes from both Pydantic model instances
and plain dicts.

References:
    - Doc #5 sections 3-7
    - TASK-026 Phase A
    - HLD §6.1 (GraphState fields)
"""

from __future__ import annotations

from datetime import UTC, datetime

import pytest

from pred17ator.ui.state_binding import (
    get_active_agent,
    get_cost_summary,
    get_critic_score,
    get_cycle_meters,
    get_draft_preview,
    get_safety_status,
    get_topic_proposals,
)

# ---------------------------------------------------------------------------
# Fixtures — realistic model instances
# ---------------------------------------------------------------------------


_NOW = datetime.now(UTC)


def _make_routing(
    next_node: str = "writer",
    cost_so_far: float = 5.0,
    cost_cap: float = 20.0,
) -> dict[str, object]:
    """Return a RoutingDecision-shaped dict for selector tests."""
    return {
        "next_node": next_node,
        "reason": "Routing to writer for draft generation.",
        "max_iterations_remaining": 5,
        "re_invoke_nodes": [],
        "rule_id": "R-01",
        "fallback_to_llm": False,
        "cost_so_far_usd": cost_so_far,
        "cost_cap_usd": cost_cap,
    }


def _make_safety_dict(
    action: str = "approve",
    passed: bool = True,
    wechat_safe: bool = True,
) -> dict[str, object]:
    """Return a SafetyOutput-shaped dict for selector tests."""
    return {
        "passed": passed,
        "risk_score": 0.1,
        "flags": [],
        "wechat_policy_safe": wechat_safe,
        "recommended_action": action,
    }


def _make_critic_dict(score: float = 82.0) -> dict[str, object]:
    """Return a CriticOutput-shaped dict for selector tests."""
    return {
        "iteration": 0,
        "overall_score": score,
        "weighted_average": score,
        "quality_band": "amber",
    }


def _make_draft_dict() -> dict[str, object]:
    """Return a WriterOutput-shaped dict for selector tests."""
    return {
        "draft_markdown": "# Title\n\nBody text.",
        "medium": {
            "title": "Medium Title",
            "subtitle": "Medium Subtitle",
            "tags": ["ai", "trends"],
        },
        "wechat": {
            "title": "WeChat Title",
            "summary": "WeChat summary.",
            "wechat_friendly_hooks": ["hook1"],
            "censorship_safe": True,
        },
        "x_thread": {
            "thread_posts": ["Post 1", "Post 2"],
        },
        "confidence_score": 0.9,
        "sources": ["https://example.com"],
    }


def _make_topic_dict() -> dict[str, object]:
    """Return a TopicProposal-shaped dict for selector tests."""
    return {
        "title": "The Rise of AI Agents",
        "angle": "A deep dive into multi-agent systems.",
        "target_platform": "medium",
        "rationale": "High virality + mood alignment.",
        "virality_score": 0.85,
        "mood_alignment": 0.7,
        "projected_engagement": 12000.0,
    }


# ---------------------------------------------------------------------------
# get_active_agent
# ---------------------------------------------------------------------------


class TestGetActiveAgent:
    """get_active_agent extracts next_node from routing_decision."""

    def test_get_active_agent_returns_routing_next_node(self) -> None:
        state: dict[str, object] = {
            "routing_decision": _make_routing(next_node="writer"),
        }
        assert get_active_agent(state) == "writer"

    def test_get_active_agent_empty_state(self) -> None:
        assert get_active_agent({}) is None

    def test_get_active_agent_no_routing_key(self) -> None:
        assert get_active_agent({"user_demand": "hello"}) is None

    def test_get_active_agent_other_node(self) -> None:
        state: dict[str, object] = {
            "routing_decision": _make_routing(next_node="critic"),
        }
        assert get_active_agent(state) == "critic"


# ---------------------------------------------------------------------------
# get_cycle_meters
# ---------------------------------------------------------------------------


class TestGetCycleMeters:
    """get_cycle_meters returns four labelled cycle counters with maxes."""

    def test_get_cycle_meters_all_four_counters(self) -> None:
        state: dict[str, object] = {
            "iteration_count": {
                "editor_critic": 2,
                "researcher": 1,
                "safety": 0,
                "human_editor": 3,
            },
        }
        meters = get_cycle_meters(state)
        assert len(meters) == 4
        by_label = {m["label"]: m for m in meters}
        assert by_label["editor_critic"] == {"label": "editor_critic", "current": 2, "max": 3}
        assert by_label["researcher"] == {"label": "researcher", "current": 1, "max": 2}
        assert by_label["safety"] == {"label": "safety", "current": 0, "max": 2}
        assert by_label["human_editor"] == {"label": "human_editor", "current": 3, "max": 5}

    def test_get_cycle_meters_empty_state(self) -> None:
        meters = get_cycle_meters({})
        assert len(meters) == 4
        for m in meters:
            assert m["current"] == 0

    def test_get_cycle_meters_partial_counters(self) -> None:
        """Missing counter keys default to 0."""
        state: dict[str, object] = {"iteration_count": {"editor_critic": 1}}
        meters = get_cycle_meters(state)
        by_label = {m["label"]: m for m in meters}
        assert by_label["editor_critic"]["current"] == 1
        assert by_label["researcher"]["current"] == 0


# ---------------------------------------------------------------------------
# get_critic_score
# ---------------------------------------------------------------------------


class TestGetCriticScore:
    """get_critic_score returns last score, delta, and quality band."""

    def test_get_critic_score_last_entry(self) -> None:
        state: dict[str, object] = {
            "critic_history": [
                _make_critic_dict(70.0),
                _make_critic_dict(82.5),
            ],
        }
        result = get_critic_score(state)
        assert result is not None
        assert result["score"] == 82.5

    def test_get_critic_score_empty_state(self) -> None:
        assert get_critic_score({}) is None

    def test_get_critic_score_delta(self) -> None:
        state: dict[str, object] = {
            "critic_history": [
                _make_critic_dict(75.0),
                _make_critic_dict(82.0),
            ],
        }
        result = get_critic_score(state)
        assert result is not None
        assert result["delta"] == 7.0

    def test_get_critic_score_delta_single_entry(self) -> None:
        state: dict[str, object] = {
            "critic_history": [_make_critic_dict(80.0)],
        }
        result = get_critic_score(state)
        assert result is not None
        assert result["delta"] is None

    def test_get_critic_score_band_green(self) -> None:
        state: dict[str, object] = {
            "critic_history": [_make_critic_dict(90.0)],
        }
        result = get_critic_score(state)
        assert result is not None
        assert result["band"] == "green"

    def test_get_critic_score_band_amber(self) -> None:
        state: dict[str, object] = {
            "critic_history": [_make_critic_dict(78.0)],
        }
        result = get_critic_score(state)
        assert result is not None
        assert result["band"] == "amber"

    def test_get_critic_score_band_red(self) -> None:
        state: dict[str, object] = {
            "critic_history": [_make_critic_dict(60.0)],
        }
        result = get_critic_score(state)
        assert result is not None
        assert result["band"] == "red"


# ---------------------------------------------------------------------------
# get_safety_status
# ---------------------------------------------------------------------------


class TestGetSafetyStatus:
    """get_safety_status maps recommended_action → color + passed flag."""

    def test_get_safety_status_block(self) -> None:
        state: dict[str, object] = {
            "safety_report": _make_safety_dict(
                action="block",
                passed=False,
            ),
        }
        result = get_safety_status(state)
        assert result["action"] == "block"
        assert result["color"] == "danger"
        assert result["passed"] is False

    def test_get_safety_status_approve(self) -> None:
        state: dict[str, object] = {
            "safety_report": _make_safety_dict(
                action="approve",
                passed=True,
            ),
        }
        result = get_safety_status(state)
        assert result["action"] == "approve"
        assert result["color"] == "success"
        assert result["passed"] is True

    def test_get_safety_status_revise(self) -> None:
        state: dict[str, object] = {
            "safety_report": _make_safety_dict(
                action="revise",
                passed=False,
            ),
        }
        result = get_safety_status(state)
        assert result["action"] == "revise"
        assert result["color"] == "warning"

    def test_get_safety_status_empty_state(self) -> None:
        result = get_safety_status({})
        assert result["action"] is None

    def test_get_safety_status_includes_wechat_safe(self) -> None:
        state: dict[str, object] = {
            "safety_report": _make_safety_dict(
                action="approve",
                passed=True,
                wechat_safe=True,
            ),
        }
        result = get_safety_status(state)
        assert result["wechat_safe"] is True


# ---------------------------------------------------------------------------
# get_draft_preview
# ---------------------------------------------------------------------------


class TestGetDraftPreview:
    """get_draft_preview returns per-platform preview dicts."""

    def test_get_draft_preview_platform_tabs(self) -> None:
        state: dict[str, object] = {
            "current_draft": _make_draft_dict(),
        }
        result = get_draft_preview(state)
        assert len(result) == 3
        platforms = {p["platform"] for p in result}
        assert platforms == {"medium", "wechat", "x"}
        medium = next(p for p in result if p["platform"] == "medium")
        assert medium["title"] == "Medium Title"
        assert "tags" in medium
        wechat = next(p for p in result if p["platform"] == "wechat")
        assert wechat["title"] == "WeChat Title"
        assert "summary" in wechat
        x_tab = next(p for p in result if p["platform"] == "x")
        assert "thread_posts" in x_tab

    def test_get_draft_preview_empty_state(self) -> None:
        assert get_draft_preview({}) == []


# ---------------------------------------------------------------------------
# get_cost_summary
# ---------------------------------------------------------------------------


class TestGetCostSummary:
    """get_cost_summary computes percentage + status from cost state."""

    def test_get_cost_summary_under_cap(self) -> None:
        state: dict[str, object] = {
            "routing_decision": _make_routing(
                cost_so_far=5.0,
                cost_cap=20.0,
            ),
        }
        result = get_cost_summary(state)
        assert result["total_usd"] == 5.0
        assert result["cap_usd"] == 20.0
        assert result["pct"] == pytest.approx(0.25)
        assert result["status"] == "normal"

    def test_get_cost_summary_at_80pct_warn(self) -> None:
        state: dict[str, object] = {
            "routing_decision": _make_routing(
                cost_so_far=16.0,
                cost_cap=20.0,
            ),
        }
        result = get_cost_summary(state)
        assert result["pct"] == pytest.approx(0.80)
        assert result["status"] == "warning"

    def test_get_cost_summary_over_cap(self) -> None:
        """Over-cap must report status='over'.

        Note: RoutingDecision forbids cost_so_far > cost_cap, so this test
        uses a direct dict that bypasses the model validator.
        """
        routing = {
            "next_node": "end",
            "reason": "Budget exceeded.",
            "max_iterations_remaining": 0,
            "cost_so_far_usd": 21.0,
            "cost_cap_usd": 20.0,
        }
        state: dict[str, object] = {"routing_decision": routing}
        result = get_cost_summary(state)
        assert result["pct"] >= 1.0
        assert result["status"] == "over"

    def test_get_cost_summary_zero(self) -> None:
        result = get_cost_summary({})
        assert result["total_usd"] == 0.0
        assert result["pct"] == 0.0
        assert result["status"] == "normal"

    def test_get_cost_summary_with_campaign_budget(self) -> None:
        """When a CampaignBudget snapshot is passed, use it directly."""
        budget = {
            "thread_id": "t1",
            "cap_usd": 20.0,
            "warn_pct": 0.80,
            "total_usd": 10.0,
            "agent_costs": {"writer": 4.0, "researcher": 6.0},
            "call_count": 5,
            "warning_fired": False,
        }
        result = get_cost_summary({}, cost_tracker=budget)
        assert result["total_usd"] == 10.0
        assert result["cap_usd"] == 20.0
        assert result["pct"] == pytest.approx(0.50)
        assert result["status"] == "normal"
        assert result["agent_costs"] == {"writer": 4.0, "researcher": 6.0}


# ---------------------------------------------------------------------------
# get_topic_proposals
# ---------------------------------------------------------------------------


class TestGetTopicProposals:
    """get_topic_proposals extracts the TopicProposal for UI rendering."""

    def test_get_topic_proposals_single(self) -> None:
        """TopicProposal model has a single proposal; return single-item list."""
        state: dict[str, object] = {
            "topic_proposal": _make_topic_dict(),
        }
        result = get_topic_proposals(state)
        assert len(result) == 1
        proposal = result[0]
        assert proposal["title"] == "The Rise of AI Agents"
        assert proposal["virality_score"] == 0.85
        assert proposal["mood_alignment"] == 0.7
        assert proposal["target_platform"] == "medium"

    def test_get_topic_proposals_empty_state(self) -> None:
        assert get_topic_proposals({}) == []

    def test_get_topic_proposals_includes_all_fields(self) -> None:
        state: dict[str, object] = {
            "topic_proposal": _make_topic_dict(),
        }
        result = get_topic_proposals(state)
        assert len(result) == 1
        proposal = result[0]
        for key in (
            "title",
            "angle",
            "virality_score",
            "mood_alignment",
            "target_platform",
            "rationale",
        ):
            assert key in proposal, f"Missing key: {key}"

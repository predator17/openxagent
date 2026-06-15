"""GraphState to UI pure selector functions (Doc #5, sections 3-7).

Every selector accepts ``dict[str, Any]`` (GraphState serialised as a dict)
and returns a UI-ready data structure.  Selectors are **pure functions**:
no Streamlit import, no GraphState writes, no side effects.  They read
attributes from both Pydantic model instances and plain dicts via the
``_get_attr`` helper.

References:
    - Doc #5 sections 3-7 (UI data contracts)
    - HLD §6.1 (GraphState fields)
    - TASK-026 Phase A
"""

from __future__ import annotations

from typing import Any

import structlog

_log = structlog.get_logger(__name__)

# Cycle-guard maxima per iteration key (Doc #5 §6.2 CycleMeter, HLD §8).
_CYCLE_MAXES: dict[str, int] = {
    "editor_critic": 3,
    "researcher": 2,
    "safety": 2,
    "human_editor": 5,
}

# Quality-band thresholds for critic scores (Doc #7 §10).
_BAND_RED_CEIL = 70.0
_BAND_AMBER_CEIL = 85.0


def _get_attr(obj: Any, attr: str, default: Any = None) -> Any:
    """Get *attr* from a Pydantic model instance or a plain dict.

    Args:
        obj: A Pydantic model, TypedDict-as-dict, or mapping.
        attr: Attribute / key name to read.
        default: Value to return if *attr* is absent.

    Returns:
        The attribute value, or *default*.
    """
    if isinstance(obj, dict):
        return obj.get(attr, default)
    return getattr(obj, attr, default)


# ---------------------------------------------------------------------------
# 1. Active agent
# ---------------------------------------------------------------------------


def get_active_agent(state: dict[str, Any]) -> str | None:
    """Return the ``next_node`` from the current routing decision.

    Args:
        state: GraphState dict (may be empty).

    Returns:
        The active agent node name (e.g. ``"writer"``), or ``None`` if no
        routing decision exists.
    """
    routing = state.get("routing_decision")
    if routing is None:
        return None
    next_node = _get_attr(routing, "next_node")
    if next_node is None:
        _log.debug("active_agent_no_next_node")
        return None
    _log.debug("active_agent", node=next_node)
    return str(next_node)


# ---------------------------------------------------------------------------
# 2. Cycle meters
# ---------------------------------------------------------------------------


def get_cycle_meters(state: dict[str, Any]) -> list[dict[str, Any]]:
    """Return four cycle-counter meters for UI rendering.

    Each meter dict has ``label``, ``current``, and ``max``.

    Args:
        state: GraphState dict (may be empty).

    Returns:
        A list of four dicts for ``editor_critic``, ``researcher``,
        ``safety``, and ``human_editor``.
    """
    counters: dict[str, int] = state.get("iteration_count", {}) or {}
    meters: list[dict[str, Any]] = []
    for key, max_val in _CYCLE_MAXES.items():
        current = int(counters.get(key, 0))
        meters.append({"label": key, "current": current, "max": max_val})
    return meters


# ---------------------------------------------------------------------------
# 3. Critic score
# ---------------------------------------------------------------------------


def _band_for_score(score: float) -> str:
    """Map a 0-100 score to a traffic-light band (Doc #7 section 10)."""
    if score < _BAND_RED_CEIL:
        return "red"
    if score < _BAND_AMBER_CEIL:
        return "amber"
    return "green"


def get_critic_score(state: dict[str, Any]) -> dict[str, Any] | None:
    """Return the latest critic score, delta, and quality band.

    Args:
        state: GraphState dict (may be empty).

    Returns:
        ``{"score": float, "delta": float | None, "band": str}`` or
        ``None`` if there is no critic history.
    """
    history: list[Any] = state.get("critic_history", []) or []
    if not history:
        return None
    last = history[-1]
    score = float(_get_attr(last, "overall_score", 0.0))
    band = _band_for_score(score)
    delta: float | None
    if len(history) >= 2:
        prev = history[-2]
        prev_score = float(_get_attr(prev, "overall_score", 0.0))
        delta = round(score - prev_score, 2)
    else:
        delta = None
    _log.debug("critic_score", score=score, delta=delta, band=band)
    return {"score": score, "delta": delta, "band": band}


# ---------------------------------------------------------------------------
# 4. Safety status
# ---------------------------------------------------------------------------

_SAFETY_COLOR: dict[str, str] = {
    "block": "danger",
    "revise": "warning",
    "approve": "success",
}

_SAFETY_EMPTY: dict[str, Any] = {
    "action": None,
    "color": "muted",
    "passed": None,
    "wechat_safe": None,
}


def get_safety_status(state: dict[str, Any]) -> dict[str, Any]:
    """Return a UI-ready safety-status block.

    Args:
        state: GraphState dict (may be empty).

    Returns:
        ``{"action": str | None, "color": str, "passed": bool | None,
        "wechat_safe": bool | None}``.
    """
    report = state.get("safety_report")
    if report is None:
        return dict(_SAFETY_EMPTY)
    action = _get_attr(report, "recommended_action")
    color = _SAFETY_COLOR.get(str(action), "muted")
    passed = _get_attr(report, "passed")
    wechat_safe = _get_attr(report, "wechat_policy_safe")
    _log.debug("safety_status", action=action, color=color)
    return {
        "action": action,
        "color": color,
        "passed": passed,
        "wechat_safe": wechat_safe,
    }


# ---------------------------------------------------------------------------
# 5. Draft preview
# ---------------------------------------------------------------------------


def get_draft_preview(state: dict[str, Any]) -> list[dict[str, Any]]:
    """Return per-platform preview dicts from the current draft.

    Args:
        state: GraphState dict (may be empty).

    Returns:
        A list of three dicts (``medium``, ``wechat``, ``x``), or ``[]``
        if no draft exists.
    """
    draft = state.get("current_draft")
    if draft is None:
        return []
    medium = _get_attr(draft, "medium")
    wechat = _get_attr(draft, "wechat")
    x_thread = _get_attr(draft, "x_thread")
    previews: list[dict[str, Any]] = []
    if medium is not None:
        previews.append(
            {
                "platform": "medium",
                "title": _get_attr(medium, "title", ""),
                "subtitle": _get_attr(medium, "subtitle", ""),
                "tags": _get_attr(medium, "tags", []),
            }
        )
    if wechat is not None:
        previews.append(
            {
                "platform": "wechat",
                "title": _get_attr(wechat, "title", ""),
                "summary": _get_attr(wechat, "summary", ""),
            }
        )
    if x_thread is not None:
        previews.append(
            {
                "platform": "x",
                "thread_posts": _get_attr(x_thread, "thread_posts", []),
            }
        )
    return previews


# ---------------------------------------------------------------------------
# 6. Cost summary
# ---------------------------------------------------------------------------


def _cost_status(pct: float) -> str:
    """Map a cost fraction to a status label."""
    if pct >= 1.0:
        return "over"
    if pct >= 0.80:
        return "warning"
    return "normal"


def get_cost_summary(
    state: dict[str, Any],
    cost_tracker: Any | None = None,
) -> dict[str, Any]:
    """Return a UI-ready cost summary.

    Reads from *cost_tracker* (a ``CampaignBudget`` snapshot) if provided,
    otherwise falls back to ``routing_decision.cost_so_far_usd`` /
    ``cost_cap_usd``.

    Args:
        state: GraphState dict (may be empty).
        cost_tracker: Optional ``CampaignBudget`` snapshot (dict or model).

    Returns:
        ``{"total_usd": float, "cap_usd": float, "pct": float,
        "status": str, "agent_costs": dict}``.
    """
    if cost_tracker is not None:
        total = float(_get_attr(cost_tracker, "total_usd", 0.0))
        cap = float(_get_attr(cost_tracker, "cap_usd", 20.0))
        agent_costs_raw = _get_attr(cost_tracker, "agent_costs", {})
        agent_costs = dict(agent_costs_raw) if isinstance(agent_costs_raw, dict) else {}
    else:
        routing = state.get("routing_decision")
        if routing is not None:
            total = float(_get_attr(routing, "cost_so_far_usd", 0.0))
            cap = float(_get_attr(routing, "cost_cap_usd", 20.0))
        else:
            total = 0.0
            cap = 20.0
        agent_costs = {}

    pct = total / cap if cap > 0 else 0.0
    status = _cost_status(pct)
    _log.debug("cost_summary", total=total, cap=cap, pct=pct, status=status)
    return {
        "total_usd": total,
        "cap_usd": cap,
        "pct": pct,
        "status": status,
        "agent_costs": agent_costs,
    }


# ---------------------------------------------------------------------------
# 7. Topic proposals
# ---------------------------------------------------------------------------


def get_topic_proposals(state: dict[str, Any]) -> list[dict[str, Any]]:
    """Return topic-proposal dicts for UI rendering.

    The ``TopicProposal`` model holds a single proposal, so a single-item
    list is returned.  An empty list is returned when no proposal exists.

    Args:
        state: GraphState dict (may be empty).

    Returns:
        A list with one dict containing ``title``, ``angle``,
        ``virality_score``, ``mood_alignment``, ``target_platform``,
        ``rationale``, or ``[]``.
    """
    proposal = state.get("topic_proposal")
    if proposal is None:
        return []
    return [
        {
            "title": _get_attr(proposal, "title", ""),
            "angle": _get_attr(proposal, "angle", ""),
            "virality_score": _get_attr(proposal, "virality_score", 0.0),
            "mood_alignment": _get_attr(proposal, "mood_alignment", 0.0),
            "target_platform": _get_attr(proposal, "target_platform", ""),
            "rationale": _get_attr(proposal, "rationale", ""),
        }
    ]

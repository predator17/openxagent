"""Supervisor agent — deterministic YAML routing + LLM fallback (X-only).

The sole writer of ``routing_decision`` and ``iteration_count`` (BR-02).

Fixes audit C-02, C-03, C-04, C-05, H-02, H-05, H-12:
- Evaluates rules against post-bump ``iteration_count`` (not stale state).
- Exposes ``human_rejected``, ``safety_agent_enabled`` (default True when wired),
  ``safety_action``, ``visuals_requested``, ``has_visuals``, ``visual_attempted``,
  ``pause_for_topic_selection``, ``topic_confirmed``, ``re_invoke_researcher``,
  ``researcher_iterations``, ``safety_iterations``, ``analytics_complete``.
- Unifies critic quality threshold to ``85``.
- Unifies LLM fallback model to ``google/gemini-4-neon`` and honors configured
  temperature & max_tokens, passing ``response_schema=RoutingDecision``.
- Caps repeated consecutive failures of ANY automated agent node (including
  ``critic``, ``researcher``, ``editor``, ``safety``, ``analyst``, etc.) to
  prevent unbounded livelocks.
- Cost cap enforcement stops further LLM/media spend while still allowing
  post-approval dry-run/publish or clean termination.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

import structlog

from pred17ator.agents._llm_fallback import (
    _LLM_FALLBACK_MODEL,
    build_llm_request,
)
from pred17ator.agents.base import complete_with_schema, parse_llm_json
from pred17ator.graph.cycle_bounds import (
    CYCLE_LIMITS,
    NODE_TO_COUNTER,
    CycleBoundsGuard,
    _clamp_reason,
    compute_critic_delta,
    derive_last_best_draft,
)
from pred17ator.graph.state import DEFAULT_ITERATION_COUNT, GraphState
from pred17ator.models.activity import activity_node, emit_activity
from pred17ator.models.routing import RoutingDecision

if TYPE_CHECKING:
    from collections.abc import Sequence

    from pred17ator.agents._rule_engine import RuleMatch, _RuleEngine
    from pred17ator.config.models import ModelsConfig
    from pred17ator.observability.cost import CostTracker

logger = structlog.get_logger(__name__)

_VALID_NEXT_NODES: frozenset[str] = frozenset(
    {
        "scout",
        "topic",
        "topic_checkpoint",
        "researcher",
        "writer",
        "visual",
        "editor",
        "critic",
        "safety",
        "publisher",
        "analyst",
        "human",
        "end",
    }
)

_AUTOMATED_AGENT_NODES: frozenset[str] = frozenset(
    {
        "scout",
        "topic",
        "researcher",
        "writer",
        "visual",
        "editor",
        "critic",
        "safety",
        "publisher",
        "analyst",
    }
)

_LLM_FALLBACK_MSG = "LLM fallback failed, routing to human"
_INVALID_NODE_MSG = "LLM returned invalid node, routing to human (fail-safe)"
_NO_GATEWAY_MSG = "Ambiguous state, no LLM gateway, using default_node"
_MAX_CONSECUTIVE_SAME_NODE_FAILURES = 2
_MIN_REASON_LEN = 3


class Supervisor:
    """Supervisor agent — deterministic routing with LLM fallback."""

    def __init__(  # noqa: PLR0917
        self,
        rule_engine: _RuleEngine,
        gateway: Any | None = None,  # noqa: ANN401
        default_max_iterations: int = 50,
        cost_cap_usd: float = 5.0,
        critic_quality_min: int = 85,
        llm_fallback_model: str = _LLM_FALLBACK_MODEL,
        cost_tracker: CostTracker | None = None,
        thread_id: str | None = None,
        models_config: ModelsConfig | None = None,
        safety_agent_enabled: bool = False,
    ) -> None:
        """Initialize Supervisor with rule engine and optional gateway."""
        self._rule_engine = rule_engine
        self._gateway = gateway
        self._default_max_iterations = default_max_iterations
        self._cost_cap_usd = cost_cap_usd
        self._cost_so_far_usd: float = 0.0
        self._critic_quality_min = critic_quality_min
        self._cost_tracker = cost_tracker
        self._thread_id = thread_id
        self._safety_agent_enabled = safety_agent_enabled

        if models_config is not None and "supervisor" in models_config.agents:
            entry = models_config.agents["supervisor"]
            self._llm_fallback_model = entry.model
            self._llm_fallback_temperature = entry.temperature
            self._llm_fallback_max_tokens = entry.max_tokens
        else:
            self._llm_fallback_model = llm_fallback_model
            self._llm_fallback_temperature = 0.0
            self._llm_fallback_max_tokens = 2048

    async def __call__(self, state: GraphState) -> dict[str, Any]:
        """Execute the Supervisor decision algorithm."""
        with activity_node("supervisor"):
            iteration_count = self._bump_counters(state)
            state_vars = self._extract_state_vars(state, iteration_count)
            match = self._rule_engine.evaluate(state_vars)

            if match is not None:
                routing = self._build_from_match(match, state)
            else:
                routing = await self._llm_fallback(state)

            # Guard against repeated consecutive failure loops on any automated agent node (H-05).
            routing = self._guard_repeated_node_failure(routing, state, iteration_count)

            critic_history = state.get("critic_history", [])
            routing = self._enforce_cycle_bounds(routing, iteration_count, critic_history)
            routing = self._enforce_cost_cap(routing)
            routing = self._enforce_iteration_limit(routing)

            emit_activity(
                "activity",
                f"Routing to {routing.next_node}",
                detail=routing.reason[:180],
                meta={
                    "next_node": routing.next_node,
                    "rule_id": routing.rule_id,
                    "fallback_to_llm": routing.fallback_to_llm,
                },
            )
            logger.debug(
                "supervisor_decision",
                next_node=routing.next_node,
                rule_id=routing.rule_id,
                fallback_to_llm=routing.fallback_to_llm,
                iteration_count=iteration_count,
            )

            result: dict[str, Any] = {
                "routing_decision": routing,
                "iteration_count": iteration_count,
            }

            last_best = derive_last_best_draft(
                critic_history,
                state.get("draft_history", []),
            )
            if last_best is not None:
                result["last_best_draft"] = last_best

            return result

    # ------------------------------------------------------------------
    # Step 1: Counter bumping
    # ------------------------------------------------------------------

    def _bump_counters(
        self,
        state: GraphState,
    ) -> dict[str, int]:
        """Increment iteration counters based on last routing."""
        prev_rd = state.get("routing_decision")
        prev_ic = state.get("iteration_count", dict(DEFAULT_ITERATION_COUNT))
        ic = dict(prev_ic)

        if prev_rd is None:
            return ic

        last_node = prev_rd.next_node
        counter_key = NODE_TO_COUNTER.get(last_node)
        if counter_key is not None and counter_key in ic:
            ic[counter_key] += 1

        return ic

    # ------------------------------------------------------------------
    # Step 2: State variable extraction (uses POST-BUMP iteration_count!)
    # ------------------------------------------------------------------

    def _extract_state_vars(
        self,
        state: GraphState,
        iteration_count: dict[str, int] | None = None,
    ) -> dict[str, Any]:
        """Extract flat state dict from GraphState for YAML rule evaluation."""
        ic = (
            iteration_count
            if iteration_count is not None
            else state.get("iteration_count", dict(DEFAULT_ITERATION_COUNT))
        )
        critic_history = state.get("critic_history", []) or []
        feedback_history = state.get("feedback_history", []) or []

        prev_rd = state.get("routing_decision")
        last_node = prev_rd.next_node if prev_rd else ""

        delta_raw = compute_critic_delta(critic_history)
        delta_critic_pct = delta_raw if delta_raw is not None else float("inf")
        critic_has_run = len(critic_history) > 0
        latest_critic = critic_history[-1] if critic_has_run else None

        safety_report = state.get("safety_report")
        safety_action = getattr(safety_report, "recommended_action", None)
        safety_approved = safety_report is not None and safety_action == "approve"
        safety_checked = safety_report is not None or state.get("current_draft") is None

        # Respect explicit state flag if set, else Supervisor config default.
        state_safety_flag = state.get("safety_agent_enabled")
        safety_enabled = (
            bool(state_safety_flag) if state_safety_flag is not None else self._safety_agent_enabled
        )

        # Human decision state variables (C-02/C-03 fixed):
        last_sentiment = (
            getattr(feedback_history[-1], "sentiment", None) if feedback_history else None
        )
        revision_flag = state.get("revision_requested")
        last_feedback_revise = revision_flag is True or (
            revision_flag is None and last_sentiment == "revise"
        )
        human_approved = state.get("human_approved") is True or (
            state.get("human_approved") is None
            and not last_feedback_revise
            and last_sentiment == "approve"
        )
        human_rejected = (
            not human_approved
            and not last_feedback_revise
            and (state.get("human_approved") is False or last_sentiment == "reject")
        )
        human_reviewed = bool(feedback_history) or state.get("human_approved") is not None

        # Topic selection & visual flags
        pause_for_topic = bool(state.get("pause_for_topic_selection") is True)
        topic_confirmed = (
            state.get("topic_confirmed") is True or state.get("selected_topic_index") is not None
        )
        visuals_requested = bool(
            state.get("generate_images") is True or state.get("generate_video") is True
        )
        has_visuals = state.get("visual_assets") is not None
        visual_attempted = state.get("visual_attempted") is True or last_node == "visual"

        return {
            "has_draft": state.get("current_draft") is not None,
            "research_complete": state.get("research_brief") is not None,
            "safety_approved": safety_approved,
            "safety_checked": safety_checked,
            "safety_action": safety_action or "",
            "safety_agent_enabled": safety_enabled,
            "human_approved": human_approved,
            "human_rejected": human_rejected,
            "human_reviewed": human_reviewed,
            "last_feedback_revise": last_feedback_revise,
            "published": bool(state.get("published") is True),
            "analytics_complete": state.get("analytics_report") is not None,
            "topic_selected": state.get("topic_proposal") is not None,
            "pause_for_topic_selection": pause_for_topic,
            "topic_confirmed": topic_confirmed,
            "visuals_requested": visuals_requested,
            "has_visuals": has_visuals,
            "visual_attempted": visual_attempted,
            "trends_scanned": any(
                getattr(m, "type", "") == "ai" for m in state.get("messages", []) or []
            ),
            "editor_iterations": ic.get("editor_critic", 0),
            "editor_critic_limit": CYCLE_LIMITS["editor_critic"],
            "researcher_iterations": ic.get("researcher", 0),
            "researcher_limit": CYCLE_LIMITS["researcher"],
            "safety_iterations": ic.get("safety", 0),
            "safety_limit": CYCLE_LIMITS["safety"],
            "human_editor_iterations": ic.get("human_editor", 0),
            "human_editor_limit": CYCLE_LIMITS["human_editor"],
            "critic_score": latest_critic.overall_score if latest_critic is not None else 0,
            "critic_quality_min": self._critic_quality_min,
            "critic_spearman_min": self._critic_quality_min,
            "re_invoke_researcher": bool(getattr(latest_critic, "re_invoke_researcher", False)),
            "last_node": last_node,
            "delta_critic_pct": delta_critic_pct,
            "critic_has_run": critic_has_run,
            "phase3_enabled": bool(state.get("phase3_enabled") is True),
        }

    # ------------------------------------------------------------------
    # Step 2b: Guard against repeated automated-node failure loops (H-05)
    # ------------------------------------------------------------------

    @staticmethod
    def _guard_repeated_node_failure(
        routing: RoutingDecision,
        state: GraphState,
        iteration_count: dict[str, int],
    ) -> RoutingDecision:
        """Stop unbounded retries if any automated agent node fails repeatedly."""
        prev_rd = state.get("routing_decision")
        if prev_rd is None:
            return routing
        if prev_rd.next_node not in _AUTOMATED_AGENT_NODES:
            return routing

        fail_key = f"_fail_{prev_rd.next_node}"
        if routing.next_node != prev_rd.next_node:
            # State progressed to a different node; reset consecutive failure counter.
            iteration_count.pop(fail_key, None)
            return routing

        count = iteration_count.get(fail_key, 0) + 1
        iteration_count[fail_key] = count
        if count >= _MAX_CONSECUTIVE_SAME_NODE_FAILURES:
            target = "end" if routing.next_node == "publisher" else "human"
            logger.warning(
                "supervisor_repeated_node_failure",
                node=routing.next_node,
                attempts=count,
                redirect=target,
            )
            return routing.model_copy(
                update={
                    "next_node": target,
                    "reason": _clamp_reason(
                        f"Node '{routing.next_node}' failed {count} consecutive times; "
                        f"redirecting to '{target}'."
                    ),
                }
            )
        return routing

    # ------------------------------------------------------------------
    # Cost helpers
    # ------------------------------------------------------------------

    def _effective_costs(self) -> tuple[float, float]:
        """Return unclamped (cost_so_far_usd, cost_cap_usd)."""
        if self._cost_tracker is not None and self._thread_id is not None:
            total = self._cost_tracker.total_usd(self._thread_id)
            budget = self._cost_tracker.get_budget(self._thread_id)
            cap = budget.cap_usd if budget is not None else self._cost_cap_usd
            # Also honor global cap if tracker exposes it
            if hasattr(self._cost_tracker, "get_global_spend") and hasattr(
                self._cost_tracker, "get_global_cap"
            ):
                global_spend = float(self._cost_tracker.get_global_spend())
                global_cap = float(self._cost_tracker.get_global_cap())
                if global_spend >= global_cap:
                    return global_spend, global_cap
            return total, cap
        return self._cost_so_far_usd, self._cost_cap_usd

    def _safe_cost_pair(self) -> tuple[float, float]:
        """Return (cost_so_far_usd, cost_cap_usd) clamped for RoutingDecision."""
        cost_so_far, cost_cap = self._effective_costs()
        return min(cost_so_far, cost_cap), cost_cap

    # ------------------------------------------------------------------
    # Step 3: Build RoutingDecision
    # ------------------------------------------------------------------

    def _build_from_match(
        self,
        match: RuleMatch,
        state: GraphState,
    ) -> RoutingDecision:
        """Build RoutingDecision from a rule engine match."""
        prev_rd = state.get("routing_decision")
        if prev_rd is not None:
            remaining = max(prev_rd.max_iterations_remaining - 1, 0)
        else:
            remaining = self._default_max_iterations
        cost_so_far, cost_cap = self._safe_cost_pair()
        return RoutingDecision(
            next_node=match.next_node,
            reason=_clamp_reason(match.description or f"Matched rule {match.rule_id}"),
            max_iterations_remaining=remaining,
            rule_id=match.rule_id,
            fallback_to_llm=False,
            cost_so_far_usd=cost_so_far,
            cost_cap_usd=cost_cap,
        )

    async def _llm_fallback(
        self,
        state: GraphState,
    ) -> RoutingDecision:
        """Attempt LLM fallback for ambiguous state."""
        prev_rd = state.get("routing_decision")
        if prev_rd is not None:
            remaining = max(prev_rd.max_iterations_remaining - 1, 0)
        else:
            remaining = self._default_max_iterations

        if self._gateway is None:
            cost_so_far, cost_cap = self._safe_cost_pair()
            return RoutingDecision(
                next_node=self._rule_engine.default_node,
                reason=_NO_GATEWAY_MSG,
                max_iterations_remaining=remaining,
                fallback_to_llm=False,
                cost_so_far_usd=cost_so_far,
                cost_cap_usd=cost_cap,
            )

        try:
            req = build_llm_request(
                state,
                self._llm_fallback_model,
                temperature=self._llm_fallback_temperature,
                max_tokens=self._llm_fallback_max_tokens,
            )
            resp = await complete_with_schema(
                self._gateway,
                req,
                response_schema=RoutingDecision,
            )
            parsed = parse_llm_json(resp.content)
            next_node = parsed.get("next_node", "human") if isinstance(parsed, dict) else "human"
            raw_reason = (
                str(parsed.get("reason", "LLM fallback decision"))
                if isinstance(parsed, dict)
                else "LLM fallback decision"
            )
            reason = _clamp_reason(
                raw_reason if len(raw_reason.strip()) >= _MIN_REASON_LEN else "LLM fallback"
            )

            if next_node not in _VALID_NEXT_NODES:
                logger.warning("llm_invalid_node", next_node=next_node)
                next_node = "human"
                reason = _INVALID_NODE_MSG
        except Exception:
            logger.exception("llm_fallback_error")
            next_node = "human"
            reason = _LLM_FALLBACK_MSG

        cost_so_far, cost_cap = self._safe_cost_pair()
        return RoutingDecision(
            next_node=next_node,
            reason=reason,
            max_iterations_remaining=remaining,
            fallback_to_llm=True,
            cost_so_far_usd=cost_so_far,
            cost_cap_usd=cost_cap,
        )

    # ------------------------------------------------------------------
    # Steps 4-6: Cycle bounds, cost cap, iteration limit
    # ------------------------------------------------------------------

    def _enforce_cycle_bounds(
        self,
        routing: RoutingDecision,
        iteration_count: dict[str, int],
        critic_history: Sequence[Any] | None = None,
    ) -> RoutingDecision:
        """Delegate cycle-bounds enforcement to CycleBoundsGuard."""
        return CycleBoundsGuard.check(routing, iteration_count, critic_history)

    def _enforce_cost_cap(
        self,
        routing: RoutingDecision,
    ) -> RoutingDecision:
        """Override paid LLM/media nodes when cost cap is reached.

        Allows ``human``, ``end``, and ``publisher`` (zero-LLM X publish)
        to complete cleanly rather than livelocking after approval.
        """
        current_cost, effective_cap = self._effective_costs()

        if current_cost >= effective_cap and routing.next_node not in {
            "human",
            "end",
            "publisher",
        }:
            logger.warning(
                "cost_cap_exceeded",
                cost_so_far=current_cost,
                cost_cap=effective_cap,
            )
            _cost_msg = (
                f"Cost cap exceeded: ${current_cost:.2f} >= "
                f"${effective_cap:.2f}. Auto-pausing for human review."
            )
            return routing.model_copy(
                update={
                    "next_node": "human",
                    "reason": _clamp_reason(_cost_msg),
                }
            )
        return routing

    def _enforce_iteration_limit(
        self,
        routing: RoutingDecision,
    ) -> RoutingDecision:
        """Override routing when max_iterations_remaining is 0."""
        if routing.max_iterations_remaining <= 0 and routing.next_node not in {"human", "end"}:
            logger.info(
                "iteration_limit_exhausted",
                remaining=routing.max_iterations_remaining,
            )
            _iter_msg = (
                f"Max iterations exhausted (remaining=0). "
                f"Routing to human for review. Original: {routing.reason}"
            )
            return routing.model_copy(
                update={
                    "next_node": "human",
                    "reason": _clamp_reason(_iter_msg),
                }
            )
        return routing

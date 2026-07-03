"""Supervisor agent — deterministic YAML routing + LLM fallback.

The sole writer of routing_decision and iteration_count (BR-02).
Follows HLD S7.3 decision algorithm:

1. bump_counters — increment based on last routing_decision.next_node
2. rule_engine.evaluate — match YAML rules against state
3. llm_fallback — if ambiguous (no rule match), use LLM
4. enforce_cycle_bounds — AT-094 exhaustion override
5. enforce_cost_cap — pre-empt to human on budget breach
6. emit RoutingDecision + iteration_count

References:
    - PRD SSupervisor Design
    - HLD S7
    - Doc #3 S6
    - Feature: F-12
    - ATs: AT-094
"""

from __future__ import annotations

import json
from typing import TYPE_CHECKING, Any

import structlog

from pred17ator.agents._llm_fallback import (
    _LLM_FALLBACK_MODEL,
    build_llm_request,
)
from pred17ator.graph.cycle_bounds import (
    CYCLE_LIMITS,
    NODE_TO_COUNTER,
    CycleBoundsGuard,
    compute_critic_delta,
    derive_last_best_draft,
)
from pred17ator.graph.state import DEFAULT_ITERATION_COUNT, GraphState
from pred17ator.models.routing import RoutingDecision

if TYPE_CHECKING:
    from collections.abc import Sequence

    from pred17ator.agents._rule_engine import (
        RuleMatch,
        _RuleEngine,
    )
    from pred17ator.config.models import ModelsConfig
    from pred17ator.observability.cost import CostTracker

logger = structlog.get_logger(__name__)

_VALID_NEXT_NODES: frozenset[str] = frozenset(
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
        "human",
        "end",
    }
)

_LLM_FALLBACK_MSG = "LLM fallback failed, routing to human"
_INVALID_NODE_MSG = "LLM returned invalid node, routing to human (fail-safe)"
_NO_GATEWAY_MSG = "Ambiguous state, no LLM gateway, using default_node"


class Supervisor:
    """Supervisor agent — deterministic routing with LLM fallback.

    The sole writer of routing_decision and iteration_count (BR-02).
    Implements the HLD S7.3 decision algorithm with six sequential
    stages: bump counters, rule evaluate, LLM fallback, cycle bounds,
    cost cap, iteration limit.

    Args:
        rule_engine: Pre-loaded _RuleEngine instance.
        gateway: Optional LLMGateway for fallback.  When ``None``,
            ambiguous states route to default_node.
        default_max_iterations: Starting max_iterations_remaining.
        cost_cap_usd: Hard budget ceiling per campaign (backward compat).
        critic_quality_min: Critic quality score threshold (0-100).
            Defaults to 88 per PRD quality targets.
        llm_fallback_model: Model ID for LLM fallback.  Defaults to
            ``anthropic/claude-opus-4-7`` per ADR-0010.
        cost_tracker: Optional CostTracker for real accumulation.
            When provided, overrides cost_cap_usd for enforcement.
        thread_id: Thread identifier for CostTracker scoping.
        models_config: Optional ModelsConfig for per-agent model routing.
    """

    def __init__(
        self,
        rule_engine: _RuleEngine,
        gateway: Any | None = None,  # noqa: ANN401
        default_max_iterations: int = 50,
        cost_cap_usd: float = 20.0,
        critic_quality_min: int = 88,
        llm_fallback_model: str = _LLM_FALLBACK_MODEL,
        cost_tracker: CostTracker | None = None,
        thread_id: str | None = None,
        models_config: ModelsConfig | None = None,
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

        # TASK-025 (C-9): read model/temperature from ModelsConfig
        if models_config is not None and "supervisor" in models_config.agents:
            entry = models_config.agents["supervisor"]
            self._llm_fallback_model = entry.model
            self._llm_fallback_temperature = entry.temperature
        else:
            self._llm_fallback_model = llm_fallback_model
            self._llm_fallback_temperature = 0.0

    async def __call__(self, state: GraphState) -> dict[str, Any]:
        """Execute the Supervisor decision algorithm.

        Args:
            state: Current GraphState from the LangGraph checkpoint.

        Returns:
            Dict with ``routing_decision`` (RoutingDecision) and
            ``iteration_count`` (dict) -- the two BR-02 fields.
        """
        iteration_count = self._bump_counters(state)
        state_vars = self._extract_state_vars(state)
        match = self._rule_engine.evaluate(state_vars)

        if match is not None:
            routing = self._build_from_match(match, state)
        else:
            routing = await self._llm_fallback(state)

        critic_history = state.get("critic_history", [])
        routing = self._enforce_cycle_bounds(routing, iteration_count, critic_history)
        routing = self._enforce_cost_cap(routing)
        routing = self._enforce_iteration_limit(routing)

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

        # Include last_best_draft when available (EC-04d score oscillation).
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
        """Increment iteration counters based on last routing.

        Only bumps when a previous routing_decision exists (i.e.,
        not on the first Supervisor call).

        Args:
            state: Current GraphState.

        Returns:
            Updated iteration_count dict.
        """
        prev_rd = state.get("routing_decision")
        prev_ic = state.get(
            "iteration_count",
            dict(DEFAULT_ITERATION_COUNT),
        )
        ic = dict(prev_ic)

        if prev_rd is None:
            return ic

        last_node = prev_rd.next_node
        counter_key = NODE_TO_COUNTER.get(last_node)
        if counter_key is not None and counter_key in ic:
            ic[counter_key] += 1

        return ic

    # ------------------------------------------------------------------
    # Step 2: State variable extraction
    # ------------------------------------------------------------------

    def _extract_state_vars(
        self,
        state: GraphState,
    ) -> dict[str, Any]:
        """Extract flat state dict from GraphState for rule evaluation.

        Maps GraphState fields to the boolean/numeric variables used
        by routing-v1.0.yaml conditions.

        Args:
            state: Current GraphState.

        Returns:
            Flat dict with state variables for condition eval.
        """
        ic = state.get(
            "iteration_count",
            dict(DEFAULT_ITERATION_COUNT),
        )
        critic_history = state.get("critic_history", [])
        feedback_history = state.get("feedback_history", [])

        # Derive last_node from the previous routing decision.
        prev_rd = state.get("routing_decision")
        last_node = prev_rd.next_node if prev_rd else ""

        # DeltaCritic: improvement between last two critic scores.
        delta_raw = compute_critic_delta(critic_history)
        delta_critic_pct = delta_raw if delta_raw is not None else float("inf")

        critic_has_run = len(critic_history) > 0

        return {
            "has_draft": state.get("current_draft") is not None,
            "research_complete": (state.get("research_brief") is not None),
            "safety_approved": (
                state.get("safety_report") is not None
                and getattr(
                    state.get("safety_report"),
                    "recommended_action",
                    None,
                )
                == "approve"
            ),
            # No draft => no content to safety-check; skip safety gate
            "safety_checked": (
                state.get("safety_report") is not None or state.get("current_draft") is None
            ),
            "human_approved": (
                state.get("human_approved") is True
                or (
                    state.get("feedback_history") is not None
                    and len(state.get("feedback_history", [])) > 0
                    and getattr(
                        state["feedback_history"][-1],
                        "sentiment",
                        None,
                    )
                    == "approve"
                )
            ),
            # TASK-024: derived from published field in GraphState
            "published": bool(state.get("published") is True),
            "topic_selected": (state.get("topic_proposal") is not None),
            # Audit F-46 (interim): trends are "scanned" only when an AI-
            # authored message exists — a seeded HumanMessage previously
            # satisfied len(messages) > 0 and skipped Scout entirely. The
            # terminal fix (dedicated scout artefact channel) is tracked in
            # the Doc #7 §5 amendment bundle.
            "trends_scanned": any(
                getattr(m, "type", "") == "ai" for m in state.get("messages", []) or []
            ),
            "editor_iterations": ic.get("editor_critic", 0),
            "editor_critic_limit": CYCLE_LIMITS["editor_critic"],
            "critic_score": (critic_history[-1].overall_score if critic_history else 0),
            "critic_spearman_min": self._critic_quality_min,
            "last_node": last_node,
            "delta_critic_pct": delta_critic_pct,
            "critic_has_run": critic_has_run,
            # Feedback-revision path (HLD §5.3): detect a "revise" feedback
            # and route back to the Editor.
            "last_feedback_revise": (
                bool(feedback_history)
                and getattr(feedback_history[-1], "sentiment", None) == "revise"
            ),
            # F-29: a human decision has been recorded (feedback or explicit
            # approve/reject flag) — enables the P50 reject->end terminal rule.
            "human_reviewed": (bool(feedback_history) or state.get("human_approved") is not None),
            # F-28: the safety node is un-wired in Phase 1; keep P6 dormant.
            "safety_agent_enabled": False,
            "human_editor_iterations": ic.get("human_editor", 0),
            "human_editor_limit": CYCLE_LIMITS["human_editor"],
            # P1-6: Phase-3 gate. The analyst node is not wired until Phase 3,
            # so the published -> analyst routing rule (priority 3) must only
            # match when Phase 3 is explicitly enabled; otherwise the higher-
            # priority published -> end rule terminates the run.
            "phase3_enabled": bool(state.get("phase3_enabled") is True),
        }

    # ------------------------------------------------------------------
    # Cost helper
    # ------------------------------------------------------------------

    def _effective_costs(self) -> tuple[float, float]:
        """Return (cost_so_far_usd, cost_cap_usd) from tracker or legacy.

        Returns the *unclamped* cost pair so that ``_enforce_cost_cap``
        can correctly detect over-cap and redirect to human.
        """
        if self._cost_tracker is not None and self._thread_id is not None:
            total = self._cost_tracker.total_usd(self._thread_id)
            budget = self._cost_tracker.get_budget(self._thread_id)
            cap = budget.cap_usd if budget is not None else self._cost_cap_usd
            return total, cap
        return self._cost_so_far_usd, self._cost_cap_usd

    def _safe_cost_pair(self) -> tuple[float, float]:
        """Return (cost_so_far_usd, cost_cap_usd) clamped for RoutingDecision.

        ``RoutingDecision._cost_within_cap`` rejects instances where
        ``cost_so_far_usd > cost_cap_usd``.  This helper clamps the
        reported cost to the cap so that the model can be constructed
        even when the real cost is over-budget.  ``_enforce_cost_cap``
        uses the *unclamped* ``_effective_costs()`` to detect over-cap
        and redirect routing to the human node.
        """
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
            reason=match.description,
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
        """Attempt LLM fallback for ambiguous state.

        When gateway is ``None``, routes to the default_node.
        When gateway is available, calls it with P-03 prompt,
        validates the response, and falls back to human on failure.

        Args:
            state: Current GraphState.

        Returns:
            RoutingDecision from LLM or default_node.
        """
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
            resp = await self._gateway.complete(
                build_llm_request(state, self._llm_fallback_model),
            )
            content = resp.content
            parsed = json.loads(content) if isinstance(content, str) else content
            next_node = parsed.get("next_node", "human")
            reason = parsed.get(
                "reason",
                "LLM fallback decision",
            )

            if next_node not in _VALID_NEXT_NODES:
                logger.warning(
                    "llm_invalid_node",
                    next_node=next_node,
                )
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
    # Step 4: Cycle bounds enforcement
    # ------------------------------------------------------------------

    def _enforce_cycle_bounds(
        self,
        routing: RoutingDecision,
        iteration_count: dict[str, int],
        critic_history: Sequence[Any] | None = None,
    ) -> RoutingDecision:
        """Delegate cycle-bounds enforcement to CycleBoundsGuard.

        Delegates to :class:`CycleBoundsGuard` which implements
        differentiated exhaustion per Doc #7 §12.2 and delta-Critic
        escalation per AT-039.

        Args:
            routing: Current RoutingDecision.
            iteration_count: Current iteration counters.
            critic_history: Chronological CriticOutput list for delta checks.

        Returns:
            Possibly overridden RoutingDecision.
        """
        return CycleBoundsGuard.check(routing, iteration_count, critic_history)

    # ------------------------------------------------------------------
    # Step 5: Cost cap enforcement
    # ------------------------------------------------------------------

    def _enforce_cost_cap(
        self,
        routing: RoutingDecision,
    ) -> RoutingDecision:
        """Override routing when cost exceeds cap.

        Uses ``_effective_costs()`` which reads from CostTracker when
        available, or falls back to legacy ``_cost_so_far_usd``.
        Routes to human with auto-pause when cost >= cap.

        Args:
            routing: Current RoutingDecision.

        Returns:
            Possibly overridden RoutingDecision.
        """
        current_cost, effective_cap = self._effective_costs()

        if current_cost >= effective_cap and routing.next_node not in {
            "human",
            "end",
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
                    "reason": _cost_msg,
                }
            )
        return routing

    # ------------------------------------------------------------------
    # Step 6: Iteration limit enforcement
    # ------------------------------------------------------------------

    def _enforce_iteration_limit(
        self,
        routing: RoutingDecision,
    ) -> RoutingDecision:
        """Override routing when max_iterations_remaining is 0.

        When the global iteration budget is exhausted, route to
        ``human`` for manual review.

        Args:
            routing: Current RoutingDecision.

        Returns:
            Possibly overridden RoutingDecision.
        """
        if routing.max_iterations_remaining <= 0 and routing.next_node not in {"human", "end"}:
            logger.info(
                "iteration_limit_exhausted",
                remaining=routing.max_iterations_remaining,
            )
            _iter_msg = (
                f"Max iterations exhausted (remaining=0). "
                f"Routing to human for review. "
                f"Original: {routing.reason}"
            )
            return routing.model_copy(
                update={
                    "next_node": "human",
                    "reason": _iter_msg,
                }
            )
        return routing

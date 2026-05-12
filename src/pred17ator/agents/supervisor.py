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

from pred17ator.graph.state import DEFAULT_ITERATION_COUNT, GraphState
from pred17ator.models.routing import RoutingDecision

if TYPE_CHECKING:
    from pred17ator.agents._rule_engine import (
        RuleMatch,
        _RuleEngine,
    )
    from pred17ator.llm._gateway_types import LLMRequest

logger = structlog.get_logger(__name__)

_CYCLE_LIMITS: dict[str, int] = {
    "editor_critic": 3,
    "researcher": 2,
    "human_editor": 5,
    "safety": 2,
}

_NODE_TO_COUNTER: dict[str, str] = {
    "editor": "editor_critic",
    "critic": "editor_critic",
    "researcher": "researcher",
    "safety": "safety",
    "human": "human_editor",
}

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
        cost_cap_usd: Hard budget ceiling per campaign.
    """

    def __init__(
        self,
        rule_engine: _RuleEngine,
        gateway: Any | None = None,  # noqa: ANN401
        default_max_iterations: int = 50,
        cost_cap_usd: float = 20.0,
    ) -> None:
        """Initialize Supervisor with rule engine and optional gateway."""
        self._rule_engine = rule_engine
        self._gateway = gateway
        self._default_max_iterations = default_max_iterations
        self._cost_cap_usd = cost_cap_usd
        self._cost_so_far_usd: float = 0.0

    def __call__(self, state: GraphState) -> dict[str, Any]:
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
            routing = self._llm_fallback(state)

        routing = self._enforce_cycle_bounds(routing, iteration_count)
        routing = self._enforce_cost_cap(routing)
        routing = self._enforce_iteration_limit(routing)

        logger.debug(
            "supervisor_decision",
            next_node=routing.next_node,
            rule_id=routing.rule_id,
            fallback_to_llm=routing.fallback_to_llm,
            iteration_count=iteration_count,
        )

        return {
            "routing_decision": routing,
            "iteration_count": iteration_count,
        }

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
        counter_key = _NODE_TO_COUNTER.get(last_node)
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

        return {
            "has_draft": state.get("current_draft") is not None,
            "research_complete": (state.get("research_brief") is not None),
            "safety_approved": (
                state.get("safety_report") is not None
                and getattr(
                    state.get("safety_report"),
                    "action",
                    None,
                )
                == "approve"
            ),
            "safety_checked": (
                state.get("safety_report") is not None or state.get("current_draft") is None
            ),
            "human_approved": (
                state.get("feedback_history") is not None
                and len(state.get("feedback_history", [])) > 0
                and getattr(
                    state["feedback_history"][-1],
                    "approved",
                    False,
                )
            ),
            "published": False,  # MVP: not tracked in GraphState
            "topic_selected": (state.get("topic_proposal") is not None),
            "trends_scanned": (
                state.get("messages") is not None and len(state.get("messages", [])) > 0
            ),
            "editor_iterations": ic.get("editor_critic", 0),
            "editor_critic_limit": _CYCLE_LIMITS["editor_critic"],
            "critic_score": (
                critic_history[-1].score * 100
                if critic_history and hasattr(critic_history[-1], "score")
                else 0
            ),
            "critic_spearman_min": 88,
        }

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
        return RoutingDecision(
            next_node=match.next_node,  # type: ignore[arg-type]
            reason=match.description,
            max_iterations_remaining=remaining,
            rule_id=match.rule_id,
            fallback_to_llm=False,
            cost_so_far_usd=self._cost_so_far_usd,
            cost_cap_usd=self._cost_cap_usd,
        )

    def _llm_fallback(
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
            return RoutingDecision(
                next_node=self._rule_engine.default_node,  # type: ignore[arg-type]
                reason=_NO_GATEWAY_MSG,
                max_iterations_remaining=remaining,
                fallback_to_llm=False,
                cost_so_far_usd=self._cost_so_far_usd,
                cost_cap_usd=self._cost_cap_usd,
            )

        try:
            resp = self._gateway.complete(
                self._build_llm_request(state),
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

        return RoutingDecision(
            next_node=next_node,
            reason=reason,
            max_iterations_remaining=remaining,
            fallback_to_llm=True,
            cost_so_far_usd=self._cost_so_far_usd,
            cost_cap_usd=self._cost_cap_usd,
        )

    def _build_llm_request(self, state: GraphState) -> LLMRequest:
        """Build an LLMRequest for the fallback call."""
        from pred17ator.llm._gateway_types import LLMRequest  # noqa: PLC0415

        prev_rd = state.get("routing_decision")
        current_node = prev_rd.next_node if prev_rd else "start"
        ic = state.get(
            "iteration_count",
            dict(DEFAULT_ITERATION_COUNT),
        )

        return LLMRequest(
            messages=[
                {
                    "role": "system",
                    "content": (
                        "You are the Supervisor agent. "
                        "Determine the next routing "
                        "decision. Return JSON with "
                        "next_node, reason, "
                        "max_iterations_remaining."
                    ),
                },
                {
                    "role": "user",
                    "content": json.dumps(
                        {
                            "current_node": current_node,
                            "iteration_count": ic,
                            "has_draft": (state.get("current_draft") is not None),
                            "research_complete": (state.get("research_brief") is not None),
                        }
                    ),
                },
            ],
            model_id="x-ai/grok-4",
            temperature=0.1,
            max_tokens=512,
        )

    # ------------------------------------------------------------------
    # Step 4: Cycle bounds enforcement
    # ------------------------------------------------------------------

    def _enforce_cycle_bounds(
        self,
        routing: RoutingDecision,
        iteration_count: dict[str, int],
    ) -> RoutingDecision:
        """Override routing when cycle limits are exhausted.

        AT-094: When iteration_count["editor_critic"] >= 3,
        override next_node to "human" regardless of rule match.

        Args:
            routing: Current RoutingDecision.
            iteration_count: Current iteration counters.

        Returns:
            Possibly overridden RoutingDecision.
        """
        for key, limit in _CYCLE_LIMITS.items():
            if iteration_count.get(key, 0) >= limit and routing.next_node not in {"human", "end"}:
                logger.info(
                    "cycle_exhausted",
                    counter=key,
                    value=iteration_count[key],
                    limit=limit,
                )
                _exhausted_msg = (
                    f"Cycle exhausted: {key}="
                    f"{iteration_count[key]} >= {limit}. "
                    f"Escalating to human. "
                    f"Original: {routing.reason}"
                )
                return routing.model_copy(
                    update={
                        "next_node": "human",
                        "reason": _exhausted_msg,
                    }
                )
        return routing

    # ------------------------------------------------------------------
    # Step 5: Cost cap enforcement
    # ------------------------------------------------------------------

    def _enforce_cost_cap(
        self,
        routing: RoutingDecision,
    ) -> RoutingDecision:
        """Override routing when cost exceeds cap.

        Routes to human with auto-pause when cost_so_far_usd >=
        cost_cap_usd.

        Args:
            routing: Current RoutingDecision.

        Returns:
            Possibly overridden RoutingDecision.
        """
        if self._cost_so_far_usd >= self._cost_cap_usd and routing.next_node not in {
            "human",
            "end",
        }:
            logger.warning(
                "cost_cap_exceeded",
                cost_so_far=self._cost_so_far_usd,
                cost_cap=self._cost_cap_usd,
            )
            _cost_msg = (
                f"Cost cap exceeded: "
                f"${self._cost_so_far_usd:.2f} >= "
                f"${self._cost_cap_usd:.2f}. "
                f"Auto-pausing for human review."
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

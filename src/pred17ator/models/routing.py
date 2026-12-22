"""Routing decision contract — RoutingDecision with 13-value next_node Literal.

Encapsulates the Supervisor's routing decision including cycle-bound tracking,
optional re-invocation targets, cost accrual, and rule-engine provenance.

References:
    - Doc #7 §12
    - PRD §Supervisor Design
    - ATs: AT-094..AT-100
"""

from __future__ import annotations

from pydantic import Field, field_validator, model_validator

from pred17ator.models.base import CoercedStrList, NextNode, VersionedModel

_RE_INVOKE_ALLOWED: frozenset[str] = frozenset(
    {"researcher", "writer", "visual", "editor", "critic", "safety"},
)

_COST_EXCEEDED_MSG = "cost_so_far_usd ({}) exceeds cost_cap_usd ({}) — budget exceeded"


class RoutingDecision(VersionedModel):
    """Immutable routing decision emitted by the Supervisor node.

    Fields:
        next_node: Target LangGraph node (13-value Literal).
        reason: Human-readable justification for the routing choice.
        max_iterations_remaining: Cycle-bound counter (decremented per hop).
        re_invoke_nodes: Nodes to re-run before advancing (subset of agents).
        rule_id: Rule-engine match identifier, ``None`` when LLM fallback used.
        fallback_to_llm: Whether the LLM fallback path was taken.
        cost_so_far_usd: Cumulative campaign spend in USD.
        cost_cap_usd: Hard budget ceiling per campaign.
    """

    next_node: NextNode
    reason: str = Field(min_length=3, max_length=400)
    max_iterations_remaining: int = Field(ge=0)
    re_invoke_nodes: CoercedStrList = Field(default_factory=list)
    rule_id: str | None = None
    fallback_to_llm: bool = False
    cost_so_far_usd: float = Field(ge=0.0, default=0.0)
    cost_cap_usd: float = Field(ge=0.0, default=5.0)

    @field_validator("re_invoke_nodes")
    @classmethod
    def _re_invoke_in_node_set(cls, v: list[str]) -> list[str]:
        """Ensure every entry in ``re_invoke_nodes`` is a valid target.

        Only downstream agent nodes are eligible for re-invocation; ``scout``
        and ``topic`` are *not* valid targets (Doc #7 §12).
        """
        invalid = set(v) - _RE_INVOKE_ALLOWED
        if invalid:
            raise ValueError(
                f"re_invoke_nodes contains invalid nodes: {invalid}",
            )
        return v

    @model_validator(mode="after")
    def _cost_within_cap(self) -> RoutingDecision:
        """Ensure cumulative spend does not exceed the budget ceiling."""
        if self.cost_so_far_usd > self.cost_cap_usd:
            msg = _COST_EXCEEDED_MSG.format(self.cost_so_far_usd, self.cost_cap_usd)
            raise ValueError(msg)
        return self

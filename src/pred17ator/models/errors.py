"""Error envelope and exception hierarchy — structured error representation.

References:
    - Doc #7 §22 (ErrorEnvelope, exception hierarchy)
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any

from pydantic import Field

from pred17ator.models.base import Severity, StrictModel, UTCDatetime

if TYPE_CHECKING:
    from pred17ator.models.guardrails import InjectionVerdict


class ErrorEnvelope(StrictModel):
    """Structured error envelope for inter-agent and tool-layer errors.

    Provides a uniform, JSON-serialisable error contract that traverses the
    LangGraph boundary.  ``cause`` enables chained-error provenance while
    ``context`` carries arbitrary non-PII diagnostic metadata.
    """

    code: str
    message: str
    severity: Severity
    retryable: bool
    cause: ErrorEnvelope | None = None
    context: dict[str, Any] = Field(default_factory=dict)
    occurred_at: UTCDatetime


# ---------------------------------------------------------------------------
# Error code registry (Doc #7 §22.1)
# ---------------------------------------------------------------------------

ERROR_CODES: frozenset[str] = frozenset(
    {
        "tool.not_allowed",
        "tool.publisher.medium.rate_limited",
        "tool.publisher.wechat.rate_limited",
        "tool.publisher.x.rate_limited",
        "tool.publisher.wechat.censored",
        "tool.publisher.auth_failed",
        "llm.timeout",
        "llm.context_too_long",
        "llm.rate_limited",
        "llm.fallback_exhausted",
        "llm.validation_failed",
        # Audit F-39: distinct non-retryable codes for permanent failures
        # (auth, bad request) + a transient catch-all — the former
        # catch-all "llm.fallback_exhausted" is reserved for actual
        # chain exhaustion.
        "llm.auth_failed",
        "llm.bad_request",
        "llm.provider_error",
        "safety.prompt_injection",
        "safety.pii_leak",
        "safety.toxicity",
        "safety.wechat_policy",
        "budget.exceeded",
        "cycle.exhausted",
        "human_gate.bypass",
        "human_gate.timeout",
        "human_gate.checkpoint_replay",
        "contract.version_mismatch",
        "contract.field_missing",
        "contract.validation_failed",
        "graph.phase_not_implemented",
    }
)


# ---------------------------------------------------------------------------
# Exception hierarchy (Doc #7 §22)
# ---------------------------------------------------------------------------


class Pred17atorError(Exception):
    """Root exception. Carries an ErrorEnvelope (Doc #7 §22)."""

    def __init__(self, envelope: ErrorEnvelope) -> None:
        """Initialise with an ErrorEnvelope carrying structured error details."""
        super().__init__(envelope.message)
        self.envelope = envelope


class ContractViolation(Pred17atorError):  # noqa: N818 — Doc #7 mandated name
    """A Pydantic contract was violated."""


class ToolError(Pred17atorError):
    """A tool invocation failed."""


class ToolNotAllowedError(ToolError):
    """An attempt was made to call a tool not in the BR-14 whitelist."""


class LLMError(ToolError):
    """An LLM call failed."""


class RateLimitError(LLMError):
    """The LLM provider returned a rate-limit response."""


class SafetyBlockError(Pred17atorError):
    """Content safety gate blocked the operation."""


class CycleExhaustedError(Pred17atorError):
    """The LangGraph cycle exceeded max_iterations_remaining."""


class BudgetExceededError(Pred17atorError):
    """Campaign spend exceeded the cost_cap_usd ceiling."""


class HumanGateBypassError(ContractViolation):
    """Attempt to bypass the human-in-the-loop checkpoint."""


class CheckpointReplayError(Pred17atorError):
    """Replay of a human-checkpoint decision failed."""


class InjectionBlockedError(SafetyBlockError):
    """Prompt-injection guard blocked the input (Doc #12 ss5).

    Carries both an ErrorEnvelope and the InjectionVerdict that
    triggered the block, accessible via the ``verdict`` attribute.
    """

    def __init__(
        self,
        verdict: InjectionVerdict,
    ) -> None:
        """Initialise with an InjectionVerdict; builds ErrorEnvelope."""
        envelope = ErrorEnvelope(
            code="safety.prompt_injection",
            message=f"Injection blocked: {verdict.verdict}",
            severity="high",
            retryable=False,
            occurred_at=datetime.now(UTC),
        )
        super().__init__(envelope)
        self.verdict = verdict


class InjectionGuardUnhealthyError(Pred17atorError):
    """Injection guard failed its health check — circuit-breaker open."""


class PhaseNotImplementedError(Pred17atorError):
    """Routing targeted a node outside the current implementation phase.

    Raised by the Phase-1 graph builder's route function when the
    Supervisor's ``RoutingDecision.next_node`` selects a node that
    belongs to a later phase (visual/safety in Phase 2, analyst in
    Phase 3) and is therefore not registered as a graph node. This
    surfaces the misconfiguration loudly rather than letting the graph
    dead-end or silently route to END.

    References:
        - PRD §Implementation Phases (Phase 1 node set)
        - HLD §5.2 (analyst edges marked Phase 3)
    """

    def __init__(self, node: str) -> None:
        """Initialise with the un-routable node name.

        Builds an :class:`ErrorEnvelope` (per Pred17atorError contract)
        and stores the offending node on ``self.node``.
        """
        from datetime import UTC, datetime  # noqa: PLC0415

        envelope = ErrorEnvelope(
            code="graph.phase_not_implemented",
            message=(
                f"Routing targeted node '{node}' which is not wired in "
                f"this implementation phase (visual/safety are Phase 2, "
                f"analyst is Phase 3)."
            ),
            severity="medium",
            retryable=False,
            occurred_at=datetime.now(UTC),
        )
        super().__init__(envelope)
        self.node = node

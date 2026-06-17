"""User feedback and human-checkpoint contracts — UserFeedback, HumanCheckpointDecision.

References:
    - PRD Human Checkpoint
    - Doc #7 §17
    - ATs: AT-066..AT-071
"""

from __future__ import annotations

from typing import Literal

from pydantic import Field, field_validator, model_validator

from pred17ator.models.base import UTCDatetime, VersionedModel


class UserFeedback(VersionedModel):
    """Structured feedback captured at the Human Checkpoint interrupt.

    Fields:
        free_text: Raw user comment (max 4 000 chars).
        section_targets: Sections the feedback applies to.
        sentiment: Tri-valued user disposition.
        requested_re_invokes: Agent nodes the user wants re-run.
        is_pii_redacted: Whether PII scrubbing has been applied.
        received_at: Timestamp when feedback was received (UTC).
    """

    free_text: str = Field(min_length=1, max_length=4_000)
    section_targets: list[str] = Field(default_factory=list)
    sentiment: Literal["approve", "revise", "reject"]
    requested_re_invokes: list[str] = Field(default_factory=list)
    is_pii_redacted: bool = True
    received_at: UTCDatetime

    @field_validator("requested_re_invokes")
    @classmethod
    def _re_invokes_subset(cls, v: list[str]) -> list[str]:
        """Ensure values are subset of allowed re-invoke targets (Doc #7 §17)."""
        allowed = {"writer", "visual", "editor", "researcher"}
        invalid = set(v) - allowed
        if invalid:
            raise ValueError(f"requested_re_invokes contains invalid nodes: {invalid}")
        return v


class HumanCheckpointDecision(VersionedModel):
    """Decision record emitted by the Human Checkpoint node.

    Fields:
        approved: Whether the gate is passed.
        feedback: Optional structured feedback payload.
        timeout_tier: Escalation tier (0 = no timeout, 3 = auto-pause).
        auto_paused: True when the system paused due to timeout exhaustion.
        channel: Notification channel used for the checkpoint.
    """

    approved: bool
    feedback: UserFeedback | None = None
    timeout_tier: Literal[0, 1, 2, 3] = 0
    auto_paused: bool = False
    channel: Literal["telegram", "discord", "slack", "email", "ui"] = "ui"
    # E-2 (TASK-027): HMAC token signing the resume payload for AC-08.5
    # tamper-resistance. ``None`` (default) fails verification, so legacy
    # callers that omit it are rejected.
    hmac_token: str | None = None

    @model_validator(mode="after")
    def _consistency(self) -> HumanCheckpointDecision:
        """Enforce cross-field invariants for the checkpoint decision."""
        if not self.approved and self.feedback is None:
            raise ValueError("approved=False requires feedback payload")
        if self.auto_paused and self.timeout_tier != 3:
            raise ValueError("auto_paused only valid at timeout_tier == 3")
        if self.approved and self.auto_paused:
            raise ValueError("approved+auto_paused are mutually exclusive")
        return self

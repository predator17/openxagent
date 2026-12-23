"""User feedback, topic selection, and human-checkpoint contracts.

References:
    - PRD Human Checkpoint
    - Doc #7 §17
    - ATs: AT-066..AT-071
"""

from __future__ import annotations

from typing import Literal

from pydantic import Field, field_validator, model_validator

from openxagent.models.base import UTCDatetime, VersionedModel


class TopicSelectionDecision(VersionedModel):
    """Decision record emitted by the Topic Selection checkpoint node.

    Allows the user to choose one of the ranked TopicProposal alternatives
    and optionally refine the title or angle before Researcher executes.
    """

    selected_index: int = Field(ge=0, default=0)
    custom_title: str | None = None
    custom_angle: str | None = None


class UserFeedback(VersionedModel):
    """Structured feedback captured at the Human Checkpoint interrupt."""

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
        edited_posts: Optional inline user-edited X thread posts (<= 280 chars each).
        timeout_tier: Escalation tier (0 = no timeout, 3 = auto-pause).
        auto_paused: True when the system paused due to timeout exhaustion.
        channel: Notification channel used for the checkpoint.
        hmac_token: HMAC-SHA256 token signing the interrupt idempotency key.
    """

    approved: bool
    feedback: UserFeedback | None = None
    edited_posts: list[str] | None = None
    timeout_tier: Literal[0, 1, 2, 3] = 0
    auto_paused: bool = False
    channel: Literal["telegram", "discord", "slack", "email", "ui"] = "ui"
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

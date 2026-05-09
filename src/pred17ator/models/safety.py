"""Safety output contract — SafetyFlag and SafetyOutput with policy gates.

References:
    - PRD §Content Safety, §WeChat Policy
    - Doc #7 §11
    - ATs: AT-107..AT-110
"""

from __future__ import annotations

from typing import Literal

from pydantic import Field, model_validator

from pred17ator.models.base import (
    ModelId,
    SafetyAction,
    Severity,
    StrictModel,
    TraceMetadata,
    VersionedModel,
)

# Type aliases -----------------------------------------------------------------
# SafetyCategory: DRY alias for the 7-category Literal used in SafetyFlag.
# Not separately listed in Doc #7 §11 but compatible with the inline spec.
type SafetyCategory = Literal[
    "toxicity",
    "bias",
    "policy_risk",
    "misinformation",
    "wechat_policy",
    "pii_leak",
    "prompt_injection",
]


# Models -----------------------------------------------------------------------
class SafetyFlag(StrictModel):
    """Individual safety finding emitted by the Content Safety Agent."""

    category: SafetyCategory
    severity: Severity
    description: str = Field(min_length=5, max_length=600)
    source_text_snippet: str = Field(max_length=400)
    rule_id: str | None = None
    confidence: float = Field(ge=0.0, le=1.0, default=1.0)


class SafetyOutput(VersionedModel):
    """Content Safety Agent output — gates publishing (PRD BR-01).

    Invariants enforced by ``_action_consistent``:
      1. Any HIGH-severity flag forces ``recommended_action='block'``.
      2. ``passed=True`` implies ``recommended_action='approve'``.
      3. ``passed=False`` forbids ``recommended_action='approve'``.
      4. ``wechat_policy_safe=False`` forbids ``recommended_action='approve'``.
    """

    passed: bool
    risk_score: float = Field(ge=0.0, le=1.0)
    flags: list[SafetyFlag] = Field(default_factory=list)
    wechat_policy_safe: bool
    recommended_action: SafetyAction
    risk_threshold: float = Field(ge=0.0, le=1.0, default=0.7)
    moderation_models: list[ModelId] = Field(default_factory=list)
    cn_classifier_version: str | None = None
    trace: TraceMetadata = Field(default_factory=TraceMetadata.unset)

    @model_validator(mode="after")
    def _action_consistent(self) -> SafetyOutput:
        # Invariant 1: high severity => block
        if any(f.severity == "high" for f in self.flags):
            if self.recommended_action != "block":
                msg = "HIGH severity flag forces recommended_action='block'"
                raise ValueError(msg)

        # Invariant 2: passed => approve
        if self.passed and self.recommended_action != "approve":
            msg = "passed=True implies recommended_action='approve'"
            raise ValueError(msg)

        # Invariant 3: not passed => not approve
        if not self.passed and self.recommended_action == "approve":
            msg = "passed=False forbids recommended_action='approve'"
            raise ValueError(msg)

        # Invariant 4: wechat unsafe => not approve
        if not self.wechat_policy_safe and self.recommended_action == "approve":
            msg = "wechat_policy_safe=False forbids recommended_action='approve'"
            raise ValueError(msg)

        return self

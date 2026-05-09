"""Publishing contract — PublishRequest, PublishReceipt, PublisherOutput.

References:
    - Doc #7 §15 (PublishRequest, PublishReceipt, PublisherOutput)
    - Doc #9 CT-publisher-001 (safety gate)
    - PRD §Publisher
"""

from __future__ import annotations

from typing import Literal

from pydantic import Field, ValidationInfo, field_validator, model_validator

from pred17ator.models.base import (
    Platform,
    StrictModel,
    TraceMetadata,
    VersionedModel,
)
from pred17ator.models.errors import ErrorEnvelope
from pred17ator.models.safety import SafetyOutput
from pred17ator.models.visual import VisualOutput
from pred17ator.models.writer import WriterOutput


class PublishRequest(StrictModel):
    """Payload sent to the Publisher node — safety gate enforced."""

    platform: Platform
    draft: WriterOutput
    visuals: VisualOutput | None
    safety: SafetyOutput
    idempotency_key: str
    dry_run: bool = False

    @model_validator(mode="after")
    def _safety_gate(self) -> PublishRequest:
        if self.safety.recommended_action != "approve":
            msg = "PublishRequest forbidden when SafetyOutput.recommended_action != 'approve'"
            raise ValueError(msg)
        if self.platform == "wechat" and not self.safety.wechat_policy_safe:
            msg = "WeChat publish requires wechat_policy_safe=True"
            raise ValueError(msg)
        return self


class PublishReceipt(VersionedModel):
    """Outcome of a single platform publish attempt."""

    platform: Platform
    external_id: str
    url: str | None = None
    status: Literal["published", "draft_saved", "scheduled", "failed"]
    error: ErrorEnvelope | None = None
    cost_usd: float = Field(ge=0.0)
    latency_ms: int = Field(ge=0)
    idempotency_key: str
    trace: TraceMetadata


_SUCCESS_STATUSES = frozenset({"published", "draft_saved", "scheduled"})


class PublisherOutput(VersionedModel):
    """Aggregated result of publishing to one or more platforms."""

    receipts: list[PublishReceipt] = Field(min_length=1)
    all_succeeded: bool

    @field_validator("all_succeeded")
    @classmethod
    def _matches_receipts(cls, v: bool, info: ValidationInfo) -> bool:
        """Ensure all_succeeded is consistent with receipt statuses."""
        receipts = info.data.get("receipts", [])
        expected = all(r.status in _SUCCESS_STATUSES for r in receipts)
        if v != expected:
            raise ValueError("all_succeeded inconsistent with receipt statuses")
        return v

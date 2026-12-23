"""Publishing contract — X-only PublishRequest, PublishReceipt, PublisherOutput.

References:
    - Doc #7 §15 (PublishRequest, PublishReceipt, PublisherOutput)
    - Doc #9 CT-publisher-001 (safety gate)
    - PRD §Publisher
"""

from __future__ import annotations

from typing import Literal

from pydantic import Field, ValidationInfo, field_validator, model_validator

from openxagent.models.base import (
    Platform,
    StrictModel,
    TraceMetadata,
    VersionedModel,
)
from openxagent.models.errors import ErrorEnvelope
from openxagent.models.safety import SafetyOutput
from openxagent.models.visual import VisualOutput
from openxagent.models.writer import WriterOutput


class PublishRequest(StrictModel):
    """Payload sent to the X Publisher node — safety gate enforced."""

    platform: Platform = "x"
    draft: WriterOutput
    visuals: VisualOutput | None = None
    safety: SafetyOutput
    idempotency_key: str
    dry_run: bool = True

    @model_validator(mode="after")
    def _safety_gate(self) -> PublishRequest:
        if self.safety.recommended_action != "approve":
            msg = "PublishRequest forbidden when SafetyOutput.recommended_action != 'approve'"
            raise ValueError(msg)
        return self


class PublishReceipt(VersionedModel):
    """Outcome of a single X publish or dry-run attempt."""

    platform: Platform = "x"
    external_id: str
    url: str | None = None
    status: Literal["published", "dry_run_ok", "draft_saved", "scheduled", "failed"]
    error: ErrorEnvelope | None = None
    cost_usd: float = Field(ge=0.0)
    latency_ms: int = Field(ge=0)
    idempotency_key: str
    trace: TraceMetadata


_SUCCESS_STATUSES = frozenset({"published", "dry_run_ok", "draft_saved", "scheduled"})


class PublisherOutput(VersionedModel):
    """Aggregated result of publishing to X."""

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

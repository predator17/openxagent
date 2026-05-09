"""Error envelope — structured error representation.

References:
    - Doc #7 §22 (ErrorEnvelope)
"""

from __future__ import annotations

from typing import Any

from pydantic import Field

from pred17ator.models.base import Severity, StrictModel, UTCDatetime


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

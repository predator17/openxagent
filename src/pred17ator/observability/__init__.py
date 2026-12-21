"""Observability package — logging, tracing, PII redaction, and cost tracking.

Public API:
    - ``configure_logging`` — structlog JSON/console configuration
    - ``bind_context`` — bind context variables (correlation_id, etc.)
    - ``PIIScrubber`` — regex-based PII scrubber for trace payloads
    - ``NullScrubber`` — no-op scrubber fallback
    - ``TraceSampler`` — deterministic 10% trace sampler
    - ``CostTags`` — TypedDict for LiteLLM budget tags
    - ``validate_cost_tags`` — runtime validation of CostTags required keys
    - ``LangfuseExporter`` — Langfuse SDK wrapper with PII scrubbing
    - ``NullExporter`` — no-op exporter fallback
    - ``CampaignBudget`` — immutable campaign cost snapshot (TASK-025)
    - ``CostTracker`` — mutable per-thread cost accumulator (TASK-025)

References:
    - PRD §Observability
    - HLD §14
    - Doc #12 §18 (Observability Privacy)
    - ADR-0019
"""

from __future__ import annotations

from pred17ator.observability.cost import DEFAULT_CAP_USD, CampaignBudget, CostTracker
from pred17ator.observability.langfuse_exporter import (
    CostTags,
    LangfuseExporter,
    NullExporter,
    TraceSampler,
    validate_cost_tags,
)
from pred17ator.observability.logging_config import (
    bind_context,
    configure_logging,
)
from pred17ator.observability.redaction import (
    NullScrubber,
    PIIScrubber,
)

__all__ = [
    "DEFAULT_CAP_USD",
    "CampaignBudget",
    "CostTags",
    "CostTracker",
    "LangfuseExporter",
    "NullExporter",
    "NullScrubber",
    "PIIScrubber",
    "TraceSampler",
    "bind_context",
    "configure_logging",
    "validate_cost_tags",
]

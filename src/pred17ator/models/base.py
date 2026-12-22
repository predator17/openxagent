"""Pydantic v2 base classes — StrictModel, VersionedModel, TraceMetadata.

Defines the validated immutable wrappers required by Doc #7 §3 for all domain models.

References:
    - PRD §Data Models & Schemas
    - Doc #7 §3, §4, §7
    - ADR-0006
"""

from __future__ import annotations

from datetime import UTC, datetime
import re
from typing import Annotated, Any, Literal
from uuid import UUID, uuid4

from pydantic import (
    AfterValidator,
    BaseModel,
    BeforeValidator,
    ConfigDict,
    Field,
    ValidationInfo,
    field_validator,
)

_COST_TOLERANCE = 1e-6
_BULLET_LINE_RE = re.compile(r"^(?:[-*\u2022\u2013\u2014]|\d+[.)])\s+")


class _NaiveDatetimeError(ValueError):
    """Raised when a datetime lacks timezone info."""

    def __init__(self, field_name: str = "") -> None:
        prefix = f"{field_name} " if field_name else ""
        super().__init__(f"{prefix}MUST be timezone-aware (UTC)")


class _CostMismatchError(ValueError):
    """Raised when total_usd doesn't match component sum."""

    def __init__(self, total: float, expected: float) -> None:
        super().__init__(f"total_usd {total} ≠ Σ components {expected}")


def _ensure_utc(v: datetime) -> datetime:
    if v.tzinfo is None or v.utcoffset() is None:
        raise _NaiveDatetimeError()
    return v.astimezone(UTC)


UTCDatetime = Annotated[
    datetime,
    Field(description="Timezone-aware UTC datetime (RFC 3339)"),
    AfterValidator(_ensure_utc),
]


def coerce_str_list(v: Any) -> Any:  # noqa: ANN401
    """Coerce LLM-emitted ``None`` or string values into ``list[str]``.

    Handles:
      * ``None`` -> ``[]``
      * ``str`` -> ``[]`` if blank; splits multi-line bulleted/numbered lists
        into cleaned items; otherwise wraps as ``[stripped]``.
      * ``list`` -> filters out ``None`` entries while preserving string items
        so strict downstream validators still enforce non-empty constraints.
      * Other types (``dict``, ``int``, ``bool``, etc.) -> passed through
        unchanged so Pydantic raises a standard ``ValidationError``.
    """
    if v is None:
        return []
    if isinstance(v, str):
        stripped = v.strip()
        if not stripped:
            return []
        if "\n" in stripped:
            lines = [ln.strip() for ln in stripped.splitlines() if ln.strip()]
            bullet_hits = sum(1 for ln in lines if _BULLET_LINE_RE.match(ln))
            if len(lines) >= 2 and bullet_hits >= 2:
                items = [_BULLET_LINE_RE.sub("", ln).strip() for ln in lines]
                return [item for item in items if item]
        return [stripped]
    if isinstance(v, list):
        return [item for item in v if item is not None]
    return v


CoercedStrList = Annotated[
    list[str],
    BeforeValidator(coerce_str_list),
]

# Type aliases (Doc #7 §4 — X-only unified platform) -----------------------
type ContentId = str
type ThreadId = str
_ITERATION_KEY_VALUES: tuple[str, str, str, str] = (
    "editor_critic",
    "researcher",
    "human_editor",
    "safety",
)

type IterationKey = Literal["editor_critic", "researcher", "human_editor", "safety"]
type Platform = Literal["x"]
type Severity = Literal["low", "medium", "high"]
type SafetyAction = Literal["approve", "revise", "block"]
type NextNode = Literal[
    "scout",
    "topic",
    "topic_checkpoint",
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
]
type ModelId = str
type LangCode = Literal["en", "zh-CN", "zh-TW"]
type QualityBand = Literal["red", "amber", "green"]


class StrictModel(BaseModel):
    """Project-wide immutable Pydantic v2 base.

    Invariants:
      * extra="forbid" — unknown fields raise ValidationError.
      * frozen=True — instances are immutable; updates use evolve().
      * strict=False — permits safe JSON coercion (e.g., ISO strings -> datetime,
        UUID strings -> UUID) for LLM and HTTP payloads while still rejecting
        invalid types and unknown fields.
      * populate_by_name=True — alias-aware deserialisation.
      * validate_assignment=True — catches mutations on unfrozen subclasses.
      * validate_default=True — default values are validated.
    """

    model_config = ConfigDict(
        extra="forbid",
        frozen=True,
        strict=False,
        populate_by_name=True,
        validate_assignment=True,
        ser_json_timedelta="iso8601",
        ser_json_bytes="base64",
        str_strip_whitespace=True,
        validate_default=True,
    )


class VersionedModel(StrictModel):
    """Mixin for agent outputs that cross the LangGraph boundary.

    schema_version enables forward/backward replay (Pipeline Spec §7).
    """

    schema_version: Literal["1.0"] = "1.0"
    created_at: UTCDatetime = Field(
        default_factory=lambda: datetime.now(UTC),
    )
    correlation_id: UUID = Field(
        default_factory=uuid4,
        description=(
            "UUID4 for log correlation; equals the LangGraph run_id when emitted by an agent node."
        ),
    )

    @field_validator("created_at")
    @classmethod
    def _must_be_utc(cls, v: datetime) -> datetime:
        if v.tzinfo is None or v.utcoffset() is None:
            raise _NaiveDatetimeError("created_at")
        return v.astimezone(UTC)


class CostBreakdown(StrictModel):
    """Tracked cost for a single agent or tool invocation."""

    llm_usd: float = Field(ge=0)
    media_usd: float = Field(ge=0, default=0.0)
    tools_usd: float = Field(ge=0, default=0.0)
    total_usd: float = Field(ge=0)
    model_id: ModelId | None = None

    @field_validator("total_usd")
    @classmethod
    def _matches_sum(cls, v: float, info: ValidationInfo) -> float:
        d = info.data
        expected = d.get("llm_usd", 0) + d.get("media_usd", 0) + d.get("tools_usd", 0)
        if abs(v - expected) > _COST_TOLERANCE:
            raise _CostMismatchError(v, expected)
        return v


class TraceMetadata(StrictModel):
    """Embedded into every agent output for observability correlation (HLD §13)."""

    run_id: UUID
    parent_run_id: UUID | None = None
    node_name: str
    iteration: int = Field(ge=0)
    cost: CostBreakdown
    latency_ms: int = Field(ge=0)

    @classmethod
    def unset(cls) -> TraceMetadata:
        """Return a sentinel instance with zeroed/default fields."""
        return cls(
            run_id=UUID(int=0),
            node_name="unset",
            iteration=0,
            cost=CostBreakdown(llm_usd=0.0, total_usd=0.0),
            latency_ms=0,
        )


class Citation(StrictModel):
    """Provenance unit — used by Researcher, Writer, Critic, Analyst."""

    url: str
    title: str
    accessed_at: UTCDatetime = Field(default_factory=lambda: datetime.now(UTC))
    snippet: str = Field(default="", max_length=500)
    source_type: Literal["web", "x", "rss", "internal_memory"] = "x"


def evolve[M: StrictModel](model: M, **kwargs: Any) -> M:  # noqa: ANN401
    """Return a frozen copy of *model* with *kwargs* applied.

    Thin wrapper around BaseModel.model_copy(update=...) per Doc #7 §3.2.
    """
    return model.model_copy(update=kwargs)

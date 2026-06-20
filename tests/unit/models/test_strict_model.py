"""Tests for StrictModel, VersionedModel, TraceMetadata, and related base classes.

TDD Green phase — tests drive the implementation of base classes in models/base.py.

References:
    - Doc #7 §3 (StrictModel, VersionedModel)
    - Doc #7 §4 (type aliases)
    - Doc #7 §8.3 (Citation, CostBreakdown, TraceMetadata)
    - PRD §Data Models & Schemas
    - ADR-0006
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4
from zoneinfo import ZoneInfo

from pydantic import BaseModel, ConfigDict, Field, ValidationError
import pytest

from pred17ator.models.base import (
    Citation,
    CostBreakdown,
    StrictModel,
    TraceMetadata,
    VersionedModel,
    evolve,
)

# ---------------------------------------------------------------------------
# StrictModel tests
# ---------------------------------------------------------------------------


class TestStrictModel:
    """Verify StrictModel invariants per Doc #7 §3."""

    def test_frozen_raises_on_assignment(self) -> None:
        class S(StrictModel):
            x: int

        s = S(x=1)
        with pytest.raises(ValidationError, match="frozen"):
            s.x = 2  # type: ignore[misc]

    def test_extra_fields_rejected(self) -> None:
        class S(StrictModel):
            x: int

        with pytest.raises(ValidationError, match="extra"):
            S(x=1, y=2)  # type: ignore[call-arg]

    def test_strict_coerces_string_as_int(self) -> None:
        """strict=False allows string→int coercion.

        Changed during E2E testing: LLM-generated JSON frequently returns
        numeric values as strings, and strict=False lets Pydantic coerce
        them so model_validate() succeeds on LLM output.
        """

        class S(StrictModel):
            x: int

        obj = S(x="1")  # type: ignore[arg-type]
        assert obj.x == 1

    def test_strict_rejects_bool_as_str(self) -> None:
        class S(StrictModel):
            x: str

        with pytest.raises(ValidationError):
            S(x=True)  # type: ignore[arg-type]

    def test_str_strip_whitespace(self) -> None:
        class S(StrictModel):
            name: str

        s = S(name="  hello  ")
        assert s.name == "hello"

    def test_populate_by_name(self) -> None:
        class S(StrictModel):
            value: int = Field(alias="val")

        s = S(val=42)  # type: ignore[call-arg]
        assert s.value == 42

    def test_validate_default_true(self) -> None:
        class S(StrictModel):
            x: int = Field(default=-1, ge=0)

        with pytest.raises(ValidationError):
            S()

    def test_populate_by_name_uses_field_name(self) -> None:
        class S(StrictModel):
            value: int = Field(alias="val")

        s = S(value=42)
        assert s.value == 42

    def test_ser_json_timedelta_iso8601(self) -> None:
        class S(StrictModel):
            duration: timedelta

        s = S(duration=timedelta(hours=1, minutes=30))
        json_str = s.model_dump_json()
        assert "PT1H30M" in json_str or "1H30M" in json_str

    def test_ser_json_bytes_base64(self) -> None:
        class S(StrictModel):
            data: bytes

        s = S(data=b"hello")
        json_str = s.model_dump_json()
        assert "aGVsbG8" in json_str

    def test_validate_assignment_on_mutable_subclass(self) -> None:
        class MutableS(BaseModel):
            model_config = ConfigDict(
                extra="forbid",
                validate_assignment=True,
                str_strip_whitespace=True,
            )
            x: int

        s = MutableS(x=1)
        with pytest.raises(ValidationError):
            s.x = "bad"  # type: ignore[assignment]


# ---------------------------------------------------------------------------
# VersionedModel tests
# ---------------------------------------------------------------------------


class TestVersionedModel:
    """Verify VersionedModel fields and validators per Doc #7 §3."""

    def test_schema_version_default(self) -> None:
        class V(VersionedModel):
            pass

        v = V()
        assert v.schema_version == "1.0"

    def test_schema_version_rejects_invalid(self) -> None:
        class V(VersionedModel):
            pass

        with pytest.raises(ValidationError):
            V(schema_version="2.0")  # type: ignore[arg-type]

    def test_created_at_defaults_to_utc(self) -> None:
        class V(VersionedModel):
            pass

        v = V()
        assert v.created_at.tzinfo is not None
        assert v.created_at.utcoffset() is not None
        assert v.created_at.utcoffset().total_seconds() == 0  # type: ignore[union-attr]

    def test_created_at_rejects_naive_datetime(self) -> None:
        class V(VersionedModel):
            pass

        with pytest.raises(ValidationError, match="timezone-aware"):
            V(created_at=datetime(2026, 1, 1))  # noqa: DTZ001

    def test_created_at_normalizes_to_utc(self) -> None:
        class V(VersionedModel):
            pass

        est = datetime(2026, 1, 1, 12, 0, tzinfo=ZoneInfo("US/Eastern"))
        v = V(created_at=est)
        assert v.created_at.tzinfo is not None
        assert str(v.created_at.tzinfo) == "UTC"
        assert v.created_at.hour == 17  # EST is UTC-5

    def test_correlation_id_is_uuid4(self) -> None:
        class V(VersionedModel):
            pass

        v = V()
        assert isinstance(v.correlation_id, UUID)
        assert v.correlation_id.version == 4


# ---------------------------------------------------------------------------
# CostBreakdown tests
# ---------------------------------------------------------------------------


class TestCostBreakdown:
    """Verify CostBreakdown sum validator per Doc #7 §8.3."""

    def test_valid_cost(self) -> None:
        cb = CostBreakdown(
            llm_usd=0.01,
            media_usd=0.02,
            tools_usd=0.03,
            total_usd=0.06,
        )
        assert cb.total_usd == pytest.approx(0.06)

    def test_total_mismatch_rejected(self) -> None:
        with pytest.raises(ValidationError, match="total_usd"):
            CostBreakdown(
                llm_usd=0.01,
                media_usd=0.02,
                tools_usd=0.03,
                total_usd=0.99,
            )

    def test_negative_rejected(self) -> None:
        with pytest.raises(ValidationError):
            CostBreakdown(
                llm_usd=-1.0,
                media_usd=0.0,
                tools_usd=0.0,
                total_usd=-1.0,
            )

    def test_media_tools_default_zero(self) -> None:
        cb = CostBreakdown(llm_usd=0.05, total_usd=0.05)
        assert cb.media_usd == 0.0
        assert cb.tools_usd == 0.0

    def test_tolerance_within_1e6_passes(self) -> None:
        cb = CostBreakdown(
            llm_usd=0.0100001,
            media_usd=0.0,
            tools_usd=0.0,
            total_usd=0.01,
        )
        assert cb.total_usd == pytest.approx(0.01)

    def test_tolerance_outside_1e6_fails(self) -> None:
        with pytest.raises(ValidationError, match="total_usd"):
            CostBreakdown(
                llm_usd=0.01,
                media_usd=0.0,
                tools_usd=0.0,
                total_usd=0.02,
            )


# ---------------------------------------------------------------------------
# TraceMetadata tests
# ---------------------------------------------------------------------------


class TestTraceMetadata:
    """Verify TraceMetadata round-trip and unset() per Doc #7 §8.3."""

    def test_roundtrip(self) -> None:
        cost = CostBreakdown(
            llm_usd=0.01,
            media_usd=0.0,
            tools_usd=0.0,
            total_usd=0.01,
        )
        run_id = uuid4()
        parent = uuid4()
        tm = TraceMetadata(
            run_id=run_id,
            parent_run_id=parent,
            node_name="writer",
            iteration=1,
            cost=cost,
            latency_ms=500,
        )
        dumped = tm.model_dump()
        restored = TraceMetadata.model_validate(dumped)
        assert restored == tm

    def test_unset_returns_sentinel(self) -> None:
        sentinel = TraceMetadata.unset()
        assert sentinel.node_name == "unset"
        assert sentinel.run_id == UUID(int=0)
        assert sentinel.parent_run_id is None
        assert sentinel.iteration == 0
        assert sentinel.latency_ms == 0

    def test_unset_cost_is_zero(self) -> None:
        sentinel = TraceMetadata.unset()
        assert sentinel.cost.total_usd == 0.0


# ---------------------------------------------------------------------------
# Citation tests
# ---------------------------------------------------------------------------


class TestCitation:
    """Verify Citation model per Doc #7 §8.3."""

    def test_valid_citation(self) -> None:
        c = Citation(
            url="https://example.com",
            title="Example",
            accessed_at=datetime.now(UTC),
            snippet="text",
            source_type="web",
        )
        assert c.url == "https://example.com"

    def test_snippet_max_length(self) -> None:
        with pytest.raises(ValidationError):
            Citation(
                url="https://example.com",
                title="Example",
                accessed_at=datetime.now(UTC),
                snippet="x" * 501,
                source_type="web",
            )

    def test_invalid_source_type_rejected(self) -> None:
        with pytest.raises(ValidationError):
            Citation(
                url="https://example.com",
                title="Example",
                accessed_at=datetime.now(UTC),
                snippet="text",
                source_type="invalid",  # type: ignore[arg-type]
            )

    def test_accessed_at_rejects_naive_datetime(self) -> None:
        # UTCDatetime must carry a timezone-awareness validator (e.g.
        # AfterValidator) for this to work — Citation inherits StrictModel,
        # not VersionedModel, so _must_be_utc alone is not sufficient.
        with pytest.raises(ValidationError):
            Citation(
                url="https://example.com",
                title="Example",
                accessed_at=datetime(2026, 1, 1),  # noqa: DTZ001
                snippet="text",
                source_type="web",
            )


# ---------------------------------------------------------------------------
# evolve() helper tests
# ---------------------------------------------------------------------------


class TestEvolve:
    """Verify evolve() helper per Doc #7 §3.2."""

    def test_returns_new_instance_with_updates(self) -> None:
        class S(StrictModel):
            x: int
            y: str

        original = S(x=1, y="a")
        updated = evolve(original, x=2)
        assert updated.x == 2
        assert updated.y == "a"

    def test_original_unchanged(self) -> None:
        class S(StrictModel):
            x: int

        original = S(x=1)
        evolve(original, x=2)
        assert original.x == 1

    def test_result_is_frozen(self) -> None:
        class S(StrictModel):
            x: int

        updated = evolve(S(x=1), x=2)
        with pytest.raises(ValidationError, match="frozen"):
            updated.x = 3  # type: ignore[misc]

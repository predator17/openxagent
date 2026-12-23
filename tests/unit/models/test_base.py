"""Tests for base models — CostBreakdown, TraceMetadata, Citation, VersionedModel.

These validators were previously untested directly (E-H1, E-H2).

References:
    - Doc #7 §3 (StrictModel, VersionedModel), §4 (type aliases)
    - Doc #7 §7 (CostBreakdown, TraceMetadata, Citation)
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4
from zoneinfo import ZoneInfo

from pydantic import Field, ValidationError
import pytest

from pred17ator.models.base import (
    Citation,
    CostBreakdown,
    StrictModel,
    TraceMetadata,
    VersionedModel,
    evolve,
)
from pred17ator.models.enums import (
    CampaignStatus,
    PlatformEnum,
    PostMode,
    SafetyActionEnum,
)
from pred17ator.models.writer import (
    WriterOutput,
    XThreadAdaptation,
)


def _make_writer_output(**overrides: object) -> WriterOutput:
    defaults = {
        "draft_markdown": "test",
        "x_thread": XThreadAdaptation(thread_posts=["p"]),
        "confidence_score": 0.5,
        "sources": [],
    }
    defaults.update(overrides)
    return WriterOutput(**defaults)


# ---------------------------------------------------------------------------
# CostBreakdown
# ---------------------------------------------------------------------------


class TestCostBreakdown:
    def test_valid_construction(self) -> None:
        cb = CostBreakdown(llm_usd=0.01, media_usd=0.02, tools_usd=0.03, total_usd=0.06)
        assert cb.llm_usd == 0.01
        assert cb.media_usd == 0.02
        assert cb.tools_usd == 0.03
        assert cb.total_usd == 0.06

    def test_total_must_match_component_sum(self) -> None:
        with pytest.raises(ValidationError, match="total_usd"):
            CostBreakdown(llm_usd=0.01, media_usd=0.02, tools_usd=0.0, total_usd=0.05)

    def test_total_must_match_within_tolerance(self) -> None:
        tol = CostBreakdown(llm_usd=0.0100001, tools_usd=0.0, total_usd=0.01)
        assert abs(tol.total_usd - tol.llm_usd) < 1e-6

    def test_total_mismatch_beyond_tolerance(self) -> None:
        with pytest.raises(ValidationError, match="total_usd"):
            CostBreakdown(llm_usd=0.01, media_usd=0.0, tools_usd=0.0, total_usd=0.02)

    def test_llm_usd_negative_rejected(self) -> None:
        with pytest.raises(ValidationError, match="greater than or equal to 0"):
            CostBreakdown(llm_usd=-0.01, total_usd=-0.01)

    def test_media_usd_negative_rejected(self) -> None:
        with pytest.raises(ValidationError, match="greater than or equal to 0"):
            CostBreakdown(llm_usd=0.0, media_usd=-0.01, total_usd=0.0)

    def test_tools_usd_negative_rejected(self) -> None:
        with pytest.raises(ValidationError, match="greater than or equal to 0"):
            CostBreakdown(llm_usd=0.0, tools_usd=-0.01, total_usd=0.0)

    def test_total_usd_negative_rejected(self) -> None:
        with pytest.raises(ValidationError, match="greater than or equal to 0"):
            CostBreakdown(llm_usd=0.0, total_usd=-0.01)

    def test_defaults_media_and_tools_zero(self) -> None:
        cb = CostBreakdown(llm_usd=0.05, total_usd=0.05)
        assert cb.media_usd == 0.0
        assert cb.tools_usd == 0.0

    def test_model_id_default_none(self) -> None:
        cb = CostBreakdown(llm_usd=0.0, total_usd=0.0)
        assert cb.model_id is None

    def test_model_id_with_value(self) -> None:
        cb = CostBreakdown(llm_usd=0.0, total_usd=0.0, model_id="gpt-4o")
        assert cb.model_id == "gpt-4o"

    def test_all_zero_ok(self) -> None:
        cb = CostBreakdown(llm_usd=0.0, total_usd=0.0)
        assert cb.total_usd == 0.0

    def test_extra_rejected(self) -> None:
        with pytest.raises(ValidationError, match="Extra inputs"):
            CostBreakdown(llm_usd=0.0, total_usd=0.0, extra=True)  # type: ignore[call-arg]


# ---------------------------------------------------------------------------
# TraceMetadata
# ---------------------------------------------------------------------------


class TestTraceMetadata:
    def test_valid_construction(self) -> None:
        tm = TraceMetadata(
            run_id=uuid4(),
            node_name="writer",
            iteration=1,
            cost=CostBreakdown(llm_usd=0.01, total_usd=0.01),
            latency_ms=500,
        )
        assert tm.node_name == "writer"
        assert tm.iteration == 1
        assert tm.latency_ms == 500

    def test_iteration_negative_rejected(self) -> None:
        with pytest.raises(ValidationError, match="greater than or equal to 0"):
            TraceMetadata(
                run_id=uuid4(),
                node_name="writer",
                iteration=-1,
                cost=CostBreakdown(llm_usd=0.0, total_usd=0.0),
                latency_ms=0,
            )

    def test_latency_ms_negative_rejected(self) -> None:
        with pytest.raises(ValidationError, match="greater than or equal to 0"):
            TraceMetadata(
                run_id=uuid4(),
                node_name="writer",
                iteration=0,
                cost=CostBreakdown(llm_usd=0.0, total_usd=0.0),
                latency_ms=-1,
            )

    def test_iteration_zero_ok(self) -> None:
        tm = TraceMetadata(
            run_id=uuid4(),
            node_name="writer",
            iteration=0,
            cost=CostBreakdown(llm_usd=0.0, total_usd=0.0),
            latency_ms=0,
        )
        assert tm.iteration == 0

    def test_latency_ms_zero_ok(self) -> None:
        tm = TraceMetadata(
            run_id=uuid4(),
            node_name="writer",
            iteration=0,
            cost=CostBreakdown(llm_usd=0.0, total_usd=0.0),
            latency_ms=0,
        )
        assert tm.latency_ms == 0

    def test_parent_run_id_default_none(self) -> None:
        tm = TraceMetadata(
            run_id=uuid4(),
            node_name="writer",
            iteration=0,
            cost=CostBreakdown(llm_usd=0.0, total_usd=0.0),
            latency_ms=0,
        )
        assert tm.parent_run_id is None

    def test_unset_sentinel(self) -> None:
        tm = TraceMetadata.unset()
        assert tm.run_id == UUID(int=0)
        assert tm.node_name == "unset"
        assert tm.iteration == 0
        assert tm.latency_ms == 0
        assert tm.cost.total_usd == 0.0

    def test_extra_rejected(self) -> None:
        with pytest.raises(ValidationError, match="Extra inputs"):
            TraceMetadata(
                run_id=uuid4(),
                node_name="writer",
                iteration=0,
                cost=CostBreakdown(llm_usd=0.0, total_usd=0.0),
                latency_ms=0,
                extra=True,  # type: ignore[call-arg]
            )

    def test_json_roundtrip(self) -> None:
        rid = uuid4()
        tm = TraceMetadata(
            run_id=rid,
            node_name="critic",
            iteration=3,
            cost=CostBreakdown(llm_usd=0.02, total_usd=0.02),
            latency_ms=1000,
        )
        json_str = tm.model_dump_json()
        restored = TraceMetadata.model_validate_json(json_str)
        assert restored.run_id == rid
        assert restored.node_name == "critic"
        assert restored.iteration == 3
        assert restored.latency_ms == 1000
        assert restored.cost.llm_usd == 0.02


# ---------------------------------------------------------------------------
# Citation
# ---------------------------------------------------------------------------


class TestCitation:
    def test_valid_construction(self) -> None:
        c = Citation(
            url="https://example.com",
            title="Test Source",
            accessed_at=datetime.now(UTC),
            snippet="A test snippet",
            source_type="web",
        )
        assert c.url == "https://example.com"
        assert c.source_type == "web"

    def test_snippet_max_length_500(self) -> None:
        with pytest.raises(ValidationError, match="at most 500"):
            Citation(
                url="https://example.com",
                title="Test",
                accessed_at=datetime.now(UTC),
                snippet="x" * 501,
                source_type="web",
            )

    def test_snippet_at_max_500_ok(self) -> None:
        c = Citation(
            url="https://example.com",
            title="Test",
            accessed_at=datetime.now(UTC),
            snippet="x" * 500,
            source_type="web",
        )
        assert len(c.snippet) == 500

    _SOURCE_TYPES = ("web", "x", "rss", "internal_memory")

    @pytest.mark.parametrize("source_type", _SOURCE_TYPES)
    def test_source_type_four_values(self, source_type: str) -> None:
        c = Citation(
            url="https://example.com",
            title="Test",
            accessed_at=datetime.now(UTC),
            snippet="snippet",
            source_type=source_type,
        )
        assert c.source_type == source_type

    def test_wechat_source_type_rejected(self) -> None:
        with pytest.raises(ValidationError, match="literal"):
            Citation(
                url="https://example.com",
                title="Test",
                accessed_at=datetime.now(UTC),
                snippet="snippet",
                source_type="wechat",
            )

    def test_source_type_invalid_rejected(self) -> None:
        with pytest.raises(ValidationError, match="literal"):
            Citation(
                url="https://example.com",
                title="Test",
                accessed_at=datetime.now(UTC),
                snippet="snippet",
                source_type="invalid",
            )

    def test_citation_snippet_empty_ok(self) -> None:
        c = Citation(
            url="https://example.com",
            title="Test",
            accessed_at=datetime.now(UTC),
            snippet="",
            source_type="web",
        )
        assert c.snippet == ""

    def test_accessed_at_naive_rejected(self) -> None:
        with pytest.raises(ValidationError, match="timezone"):
            Citation(
                url="https://example.com",
                title="Test",
                accessed_at=datetime(2026, 1, 1, 12, 0, 0),  # noqa: DTZ001
                snippet="snippet",
                source_type="web",
            )

    def test_extra_rejected(self) -> None:
        with pytest.raises(ValidationError, match="Extra inputs"):
            Citation(
                url="https://example.com",
                title="Test",
                accessed_at=datetime.now(UTC),
                snippet="snippet",
                source_type="web",
                extra=True,  # type: ignore[call-arg]
            )

    def test_json_roundtrip(self) -> None:
        c = Citation(
            url="https://example.com/article",
            title="Article Title",
            accessed_at=datetime(2026, 3, 15, 10, 30, 0, tzinfo=UTC),
            snippet="A brief excerpt",
            source_type="web",
        )
        json_str = c.model_dump_json()
        restored = Citation.model_validate_json(json_str)
        assert restored.url == c.url
        assert restored.title == c.title
        assert restored.snippet == c.snippet
        assert restored.source_type == "web"


# ---------------------------------------------------------------------------
# VersionedModel — created_at timezone enforcement
# ---------------------------------------------------------------------------


class TestVersionedModel:
    def test_schema_version_default(self) -> None:
        wo = _make_writer_output()
        assert wo.schema_version == "1.0"

    def test_correlation_id_default_uuid4(self) -> None:
        wo = _make_writer_output()
        assert wo.correlation_id is not None
        assert isinstance(wo.correlation_id, UUID)

    def test_created_at_defaults_to_utc_now(self) -> None:
        wo = _make_writer_output()
        assert wo.created_at.tzinfo is not None
        assert wo.created_at.utcoffset() is not None
        assert wo.created_at.utcoffset().total_seconds() == 0  # type: ignore[union-attr]

    def test_created_at_naive_rejected(self) -> None:
        with pytest.raises(ValidationError, match="timezone"):
            _make_writer_output(
                created_at=datetime(2026, 1, 1, 12, 0, 0),  # noqa: DTZ001
            )

    def test_schema_version_invalid_rejected(self) -> None:
        with pytest.raises(ValidationError, match="literal"):
            _make_writer_output(
                schema_version="2.0",
            )

    def test_created_at_normalizes_non_utc_timezone_to_utc(self) -> None:
        class V(VersionedModel):
            pass

        est = datetime(2026, 1, 1, 12, 0, tzinfo=ZoneInfo("US/Eastern"))
        v = V(created_at=est)
        assert str(v.created_at.tzinfo) == "UTC"
        assert v.created_at.hour == 17


# ---------------------------------------------------------------------------
# StrictModel — frozen / extra-forbid / strict
# ---------------------------------------------------------------------------


class TestStrictModel:
    def test_frozen_rejects_attribute_assignment(self) -> None:
        cb = CostBreakdown(llm_usd=0.0, total_usd=0.0)
        with pytest.raises(ValidationError, match="frozen"):
            cb.llm_usd = 0.01  # type: ignore[misc]

    def test_extra_fields_rejected(self) -> None:
        with pytest.raises(ValidationError, match="Extra inputs"):
            CostBreakdown(
                llm_usd=0.0,
                total_usd=0.0,
                unknown="bad",  # type: ignore[call-arg]
            )

    def test_strict_coerces_string_for_int(self) -> None:
        """strict=False allows string→int coercion (LLM JSON returns strings).

        Changed from strict=True during E2E testing: LLMs return JSON with
        string-typed values (e.g. "iteration": "1") that must coerce to the
        Pydantic field types for model_validate() to succeed.
        """
        obj = TraceMetadata(
            run_id=uuid4(),
            node_name="test",
            iteration="1",
            cost=CostBreakdown(llm_usd=0.0, total_usd=0.0),
            latency_ms=0,
        )
        assert obj.iteration == 1

    def test_strict_coerces_string_for_float(self) -> None:
        """strict=False allows string→float coercion (LLM JSON returns strings)."""
        obj = CostBreakdown(
            llm_usd="0.01",
            total_usd="0.01",
        )
        assert obj.llm_usd == 0.01
        assert obj.total_usd == 0.01

    def test_rejects_bool_as_str(self) -> None:
        class S(StrictModel):
            x: str

        with pytest.raises(ValidationError):
            S(x=True)

    def test_populate_by_name_and_alias(self) -> None:
        class S(StrictModel):
            value: int = Field(alias="val")

        assert S(val=42).value == 42  # type: ignore[call-arg]
        assert S(value=42).value == 42

    def test_ser_json_timedelta_iso8601_and_bytes_base64(self) -> None:
        class S(StrictModel):
            duration: timedelta
            data: bytes

        s = S(duration=timedelta(hours=1, minutes=30), data=b"hello")
        json_str = s.model_dump_json()
        assert "PT1H30M" in json_str or "1H30M" in json_str
        assert "aGVsbG8" in json_str

    def test_validate_default_rejects_invalid_default(self) -> None:
        class S(StrictModel):
            x: int = Field(default=-1, ge=0)

        with pytest.raises(ValidationError):
            S()


# ---------------------------------------------------------------------------
# evolve() helper
# ---------------------------------------------------------------------------


class TestEvolve:
    def test_returns_new_instance_with_updates(self) -> None:
        cb = CostBreakdown(llm_usd=0.01, total_usd=0.01)
        cb2 = evolve(cb, llm_usd=0.02, total_usd=0.02)
        assert cb2.llm_usd == 0.02
        assert cb.llm_usd == 0.01  # original unchanged

    def test_returns_same_type(self) -> None:
        cb = CostBreakdown(llm_usd=0.01, total_usd=0.01)
        cb2 = evolve(cb, llm_usd=0.02, total_usd=0.02)
        assert type(cb2) is CostBreakdown

    def test_evolved_result_remains_frozen(self) -> None:
        cb = CostBreakdown(llm_usd=0.01, total_usd=0.01)
        cb2 = evolve(cb, llm_usd=0.02, total_usd=0.02)
        with pytest.raises(ValidationError, match="frozen"):
            cb2.llm_usd = 0.03  # type: ignore[misc]


# ---------------------------------------------------------------------------
# StrictModel config — str_strip_whitespace, validate_default
# ---------------------------------------------------------------------------


class TestStrictModelConfig:
    def test_str_strip_whitespace(self) -> None:
        """str_strip_whitespace=True strips leading/trailing whitespace."""
        c = Citation(
            url="  https://example.com  ",
            title="  Test Title  ",
            accessed_at=datetime.now(UTC),
            snippet="  snippet  ",
            source_type="web",
        )
        assert c.url == "https://example.com"
        assert c.title == "Test Title"
        assert c.snippet == "snippet"

    def test_validate_default(self) -> None:
        """validate_default=True validates default values at construction."""
        wo = _make_writer_output()
        # created_at has a default_factory producing datetime.now(UTC).
        # With validate_default=True the field validator _must_be_utc runs,
        # guaranteeing tzinfo is present even on default-constructed values.
        assert wo.created_at.tzinfo is not None
        assert wo.created_at.utcoffset() is not None
        assert wo.created_at.utcoffset().total_seconds() == 0  # type: ignore[union-attr]


class TestEnums:
    def test_platform_enum_x_only(self) -> None:
        assert list(PlatformEnum) == [PlatformEnum.X]
        assert PlatformEnum.X.value == "x"

    def test_post_mode_values(self) -> None:
        assert {m.value for m in PostMode} == {"thread", "single"}

    def test_safety_action_enum_values(self) -> None:
        assert {a.value for a in SafetyActionEnum} == {"approve", "revise", "block"}

    def test_campaign_status_values(self) -> None:
        assert CampaignStatus.AWAITING_TOPIC.value == "awaiting_topic"
        assert CampaignStatus.AWAITING_REVIEW.value == "awaiting_review"
        assert CampaignStatus.PUBLISHED.value == "published"

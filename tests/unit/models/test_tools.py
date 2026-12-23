"""Tests for models/tools.py — ToolEnvelope, Tool protocol, I/O models.

Verifies ToolEnvelope invariants, runtime_checkable Tool Protocol conformance,
ToolSpec metadata, idempotency key formatting, and tool I/O models.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from pydantic import ValidationError
import pytest

from pred17ator.models.base import (
    CostBreakdown,
)
from pred17ator.models.errors import ErrorEnvelope
from pred17ator.models.tools import (
    ClipSimilarityInput,
    ClipSimilarityOutput,
    GrokImagineInput,
    ImageGenInput,
    MemoryQueryInput,
    MemoryQueryOutput,
    MemoryUpsertInput,
    PublisherInput,
    SafetyModerationInput,
    Tool,
    ToolEnvelope,
    ToolSpec,
    XSearchHit,
    XSearchInput,
    XSearchOutput,
    make_idempotency_key,
)

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _cost(**overrides: Any) -> CostBreakdown:
    """Return a valid zero-cost CostBreakdown."""
    base: dict[str, Any] = {"llm_usd": 0.0, "total_usd": 0.0}
    base.update(overrides)
    return CostBreakdown(**base)


def _error_envelope() -> ErrorEnvelope:
    """Return a minimal valid ErrorEnvelope."""
    return ErrorEnvelope(
        code="llm.timeout",
        message="test error",
        severity="high",
        retryable=True,
        occurred_at=datetime.now(UTC),
    )


# ---------------------------------------------------------------------------
# ToolEnvelope
# ---------------------------------------------------------------------------


class TestToolEnvelope:
    """ToolEnvelope: ok/error mutual exclusivity, value requirement."""

    def test_ok_with_value(self) -> None:
        """ok=True requires a value, no error."""
        # We need a simple StrictModel subclass as Out_ to test ToolEnvelope.
        # XSearchOutput works as a concrete Out_ type.
        out = XSearchOutput(hits=[], rate_limit_remaining=100)
        env: ToolEnvelope[XSearchOutput] = ToolEnvelope(
            ok=True,
            value=out,
            error=None,
            attempts=1,
            cost=_cost(),
            latency_ms=10,
            idempotency_key="t:s:0",
            tool_name="x.search",
            tool_version="1.0",
        )
        assert env.ok
        assert env.value is not None

    def test_ok_true_without_value_raises(self) -> None:
        """ok=True but value=None must fail validation."""
        with pytest.raises(ValidationError, match="ok=True requires value"):
            ToolEnvelope(
                ok=True,
                value=None,
                error=None,
                attempts=1,
                cost=_cost(),
                latency_ms=10,
                idempotency_key="t:s:0",
                tool_name="x.search",
                tool_version="1.0",
            )

    def test_error_with_no_ok(self) -> None:
        """ok=False with error is valid; value must be None."""
        env: ToolEnvelope[XSearchOutput] = ToolEnvelope(
            ok=False,
            value=None,
            error=_error_envelope(),
            attempts=2,
            cost=_cost(),
            latency_ms=100,
            idempotency_key="t:s:0",
            tool_name="x.search",
            tool_version="1.0",
        )
        assert not env.ok
        assert env.error is not None

    def test_ok_and_error_both_set_raises(self) -> None:
        """ok=True AND error is set must fail (mutually exclusive)."""
        out = XSearchOutput(hits=[], rate_limit_remaining=100)
        with pytest.raises(ValidationError, match="mutually exclusive"):
            ToolEnvelope(
                ok=True,
                value=out,
                error=_error_envelope(),
                attempts=1,
                cost=_cost(),
                latency_ms=10,
                idempotency_key="t:s:0",
                tool_name="x.search",
                tool_version="1.0",
            )

    def test_neither_ok_nor_error_raises(self) -> None:
        """ok=False and error=None must fail (nothing useful conveyed)."""
        with pytest.raises(ValidationError, match="mutually exclusive"):
            ToolEnvelope(
                ok=False,
                value=None,
                error=None,
                attempts=1,
                cost=_cost(),
                latency_ms=10,
                idempotency_key="t:s:0",
                tool_name="x.search",
                tool_version="1.0",
            )

    def test_attempts_at_least_one(self) -> None:
        """attempts must be >= 1."""
        with pytest.raises(ValidationError):
            ToolEnvelope(
                ok=False,
                value=None,
                error=_error_envelope(),
                attempts=0,
                cost=_cost(),
                latency_ms=10,
                idempotency_key="t:s:0",
                tool_name="x.search",
                tool_version="1.0",
            )

    def test_latency_ms_non_negative(self) -> None:
        """latency_ms must be >= 0."""
        with pytest.raises(ValidationError):
            ToolEnvelope(
                ok=False,
                value=None,
                error=_error_envelope(),
                attempts=1,
                cost=_cost(),
                latency_ms=-1,
                idempotency_key="t:s:0",
                tool_name="x.search",
                tool_version="1.0",
            )


# ---------------------------------------------------------------------------
# Tool Protocol — runtime_checkable
# ---------------------------------------------------------------------------


class TestToolProtocol:
    """Tool is a runtime_checkable Protocol."""

    def test_protocol_is_runtime_checkable(self) -> None:
        """Conforming objects satisfy isinstance(obj, Tool) and non-conforming do not."""

        class _ConformingTool:
            name = "demo.tool"
            version = "1.0"
            input_model = XSearchInput
            output_model = XSearchOutput
            is_idempotent = True
            idempotency_key_template = "{thread_id}:demo:{iteration}"

            async def __call__(
                self, payload: XSearchInput, *, idempotency_key: str
            ) -> ToolEnvelope[XSearchOutput]:
                return ToolEnvelope(
                    ok=True,
                    value=XSearchOutput(hits=[], rate_limit_remaining=10),
                    cost=_cost(),
                    latency_ms=1,
                    idempotency_key=idempotency_key,
                    tool_name=self.name,
                    tool_version=self.version,
                )

        class _NotATool:
            pass

        assert isinstance(_ConformingTool(), Tool)
        assert not isinstance(_NotATool(), Tool)


# ---------------------------------------------------------------------------
# ToolSpec
# ---------------------------------------------------------------------------


class TestToolSpec:
    """ToolSpec dataclass holds name, version, allowed_for, is_idempotent."""

    def test_create_tool_spec(self) -> None:
        spec = ToolSpec(
            name="x.search",
            version="1.0",
            allowed_for=["scout", "researcher"],
            is_idempotent=True,
        )
        assert spec.name == "x.search"
        assert spec.version == "1.0"
        assert "scout" in spec.allowed_for

    def test_tool_spec_allowed_for_default_empty(self) -> None:
        spec = ToolSpec(
            name="x.search",
            version="1.0",
            is_idempotent=True,
        )
        assert spec.allowed_for == []


# ---------------------------------------------------------------------------
# make_idempotency_key
# ---------------------------------------------------------------------------


class TestMakeIdempotencyKey:
    """make_idempotency_key follows Doc #7 §21.1 template."""

    def test_format(self) -> None:
        key = make_idempotency_key("thread-1", "writer", 3)
        assert key == "thread-1:writer:3"

    def test_zero_iteration(self) -> None:
        key = make_idempotency_key("abc", "publisher.x", 0)
        assert key == "abc:publisher.x:0"


# ---------------------------------------------------------------------------
# I/O Models — Doc #7 §19
# ---------------------------------------------------------------------------


class TestXSearchModels:
    """XSearchInput, XSearchHit, XSearchOutput per Doc #7 §19.1."""

    def test_x_search_input_defaults(self) -> None:
        inp = XSearchInput(query="test query")
        assert inp.mode == "semantic"
        assert inp.max_results == 25
        assert inp.since is None

    def test_x_search_input_query_required(self) -> None:
        with pytest.raises(ValidationError):
            XSearchInput()  # type: ignore[call-arg]

    def test_x_search_input_query_too_long(self) -> None:
        with pytest.raises(ValidationError):
            XSearchInput(query="x" * 513)

    def test_x_search_input_max_results_bounds(self) -> None:
        with pytest.raises(ValidationError):
            XSearchInput(query="q", max_results=0)
        with pytest.raises(ValidationError):
            XSearchInput(query="q", max_results=101)

    def test_x_search_hit(self) -> None:
        hit = XSearchHit(
            post_id="123",
            author_handle="@user",
            text="Hello",
            likes=10,
            reposts=5,
            captured_at=datetime.now(UTC),
        )
        assert hit.post_id == "123"
        assert hit.likes == 10

    def test_x_search_output(self) -> None:
        out = XSearchOutput(hits=[], rate_limit_remaining=100)
        assert len(out.hits) == 0
        assert out.rate_limit_remaining == 100


class TestImageGenModels:
    """ImageGenInput (and GrokImagineInput alias) supports cold-start + Nano Banana 3."""

    def test_input_allows_empty_reference_images_cold_start(self) -> None:
        inp = ImageGenInput(prompt="test")
        assert inp.reference_image_uris == []
        assert GrokImagineInput is ImageGenInput

    def test_input_max_fourteen_references(self) -> None:
        with pytest.raises(ValidationError):
            ImageGenInput(
                prompt="test",
                reference_image_uris=["a"] * 15,
            )

    def test_input_defaults(self) -> None:
        inp = ImageGenInput(
            prompt="A sunset",
            reference_image_uris=["https://example.com/img.png"],
        )
        assert inp.aspect_ratio == "16:9"
        assert inp.resolution == "1K"
        assert inp.kind == "image"
        assert inp.duration_s is None
        assert inp.style_keywords == []

    def test_input_duration_bounds(self) -> None:
        with pytest.raises(ValidationError):
            ImageGenInput(
                prompt="test",
                reference_image_uris=["a"],
                duration_s=0.5,  # below 1.0
            )


class TestPublisherModels:
    """PublisherInput, PublisherOutputEnvelope per Doc #7 §19.3."""

    def test_publisher_input_requires_request(self) -> None:
        with pytest.raises(ValidationError):
            PublisherInput()  # type: ignore[call-arg]


class TestSafetyModerationModels:
    """SafetyModerationInput, SafetyModerationOutput per Doc #7 §19.4 (X-only)."""

    def test_input_defaults(self) -> None:
        inp = SafetyModerationInput(text="Hello world")
        assert inp.target_platform == "x"
        assert inp.language == "en"
        assert inp.images == []

    def test_legacy_platform_rejected(self) -> None:
        with pytest.raises(ValidationError, match="literal"):
            SafetyModerationInput(text="Hello", target_platform="medium")


class TestClipSimilarityModels:
    """ClipSimilarityInput, ClipSimilarityOutput per Doc #7 §19.5."""

    def test_input_requires_reference_uris(self) -> None:
        with pytest.raises(ValidationError):
            ClipSimilarityInput(
                candidate_uri="https://example.com/a.png",
                reference_uris=[],
            )

    def test_input_max_ten_refs(self) -> None:
        with pytest.raises(ValidationError):
            ClipSimilarityInput(
                candidate_uri="https://example.com/a.png",
                reference_uris=["a"] * 11,
            )

    def test_output_passed_true(self) -> None:
        out = ClipSimilarityOutput(
            cosine_avg=0.9,
            cosine_per_ref=[0.9],
            passed=True,
        )
        assert out.passed

    def test_output_cosine_avg_bounds(self) -> None:
        with pytest.raises(ValidationError):
            ClipSimilarityOutput(cosine_avg=1.5, cosine_per_ref=[], passed=False)
        with pytest.raises(ValidationError):
            ClipSimilarityOutput(cosine_avg=-0.1, cosine_per_ref=[], passed=False)


class TestMemoryModels:
    """MemoryUpsertInput, MemoryQueryInput, MemoryQueryOutput per §19.6."""

    def test_upsert_requires_all_fields(self) -> None:
        inp = MemoryUpsertInput(
            content_id="c1",
            field="draft_text",
            payload={"text": "hello"},
            pii_redacted=False,
        )
        assert inp.content_id == "c1"
        assert not inp.pii_redacted

    def test_upsert_field_literal(self) -> None:
        with pytest.raises(ValidationError):
            MemoryUpsertInput(
                content_id="c1",
                field="invalid_field",
                payload={},
                pii_redacted=False,
            )

    def test_query_defaults(self) -> None:
        q = MemoryQueryInput(field="draft_text", query="test")
        assert q.k == 5

    def test_query_k_bounds(self) -> None:
        with pytest.raises(ValidationError):
            MemoryQueryInput(field="draft_text", query="q", k=0)
        with pytest.raises(ValidationError):
            MemoryQueryInput(field="draft_text", query="q", k=51)

    def test_query_output(self) -> None:
        out = MemoryQueryOutput(
            items=[{"id": "1"}],
            distances=[0.1],
        )
        assert len(out.items) == 1

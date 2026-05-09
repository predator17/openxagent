"""Tests for ErrorEnvelope — minimal error data model.

TDD Red phase — tests define expected behaviour; implementation follows in Step 2.

References:
    - Doc #7 §22 (ErrorEnvelope)
    - Doc #9 CT-error-001 (JSON round-trip)
"""

from __future__ import annotations

from datetime import UTC, datetime

from pydantic import ValidationError
import pytest

from pred17ator.models.errors import ErrorEnvelope


def _utc_now() -> datetime:
    return datetime.now(UTC)


# ---------------------------------------------------------------------------
# ErrorEnvelope — construction and field tests
# ---------------------------------------------------------------------------


class TestErrorEnvelope:
    """Verify ErrorEnvelope contract per Doc #7 §22."""

    @pytest.fixture()
    def valid_envelope(self) -> ErrorEnvelope:
        return ErrorEnvelope(
            code="E001",
            message="Something went wrong",
            severity="medium",
            retryable=True,
            occurred_at=_utc_now(),
        )

    def test_construction_minimal(self, valid_envelope: ErrorEnvelope) -> None:
        assert valid_envelope.code == "E001"
        assert valid_envelope.message == "Something went wrong"
        assert valid_envelope.severity == "medium"
        assert valid_envelope.retryable is True
        assert valid_envelope.cause is None
        assert valid_envelope.context == {}
        assert isinstance(valid_envelope.occurred_at, datetime)

    def test_construction_with_cause(self) -> None:
        inner = ErrorEnvelope(
            code="E002",
            message="Inner error",
            severity="low",
            retryable=False,
            occurred_at=_utc_now(),
        )
        outer = ErrorEnvelope(
            code="E001",
            message="Outer error",
            severity="high",
            retryable=False,
            cause=inner,
            occurred_at=_utc_now(),
        )
        assert outer.cause is not None
        assert outer.cause.code == "E002"
        assert outer.cause.message == "Inner error"
        assert outer.cause.severity == "low"

    def test_extra_fields_rejected(self) -> None:
        with pytest.raises(ValidationError, match="Extra inputs are not permitted"):
            ErrorEnvelope(
                code="E001",
                message="test",
                severity="low",
                retryable=False,
                occurred_at=_utc_now(),
                unknown_field="bad",  # type: ignore[call-arg]
            )

    @pytest.mark.parametrize("severity", ["low", "medium", "high"])
    def test_severity_three_values(self, severity: str) -> None:
        env = ErrorEnvelope(
            code="E001",
            message="test",
            severity=severity,  # type: ignore[arg-type]
            retryable=False,
            occurred_at=_utc_now(),
        )
        assert env.severity == severity

    def test_invalid_severity_rejected(self) -> None:
        with pytest.raises(ValidationError, match="literal"):
            ErrorEnvelope(
                code="E001",
                message="test",
                severity="critical",  # type: ignore[arg-type]
                retryable=False,
                occurred_at=_utc_now(),
            )

    def test_occurred_at_naive_rejected(self) -> None:
        with pytest.raises(ValidationError, match="timezone"):
            ErrorEnvelope(
                code="E001",
                message="test",
                severity="low",
                retryable=False,
                occurred_at=datetime(2026, 1, 1, 12, 0, 0),  # noqa: DTZ001
            )

    def test_context_default_empty_dict(self) -> None:
        env = ErrorEnvelope(
            code="E001",
            message="test",
            severity="low",
            retryable=False,
            occurred_at=_utc_now(),
        )
        assert env.context == {}

    def test_context_with_values(self) -> None:
        env = ErrorEnvelope(
            code="E001",
            message="test",
            severity="low",
            retryable=False,
            occurred_at=_utc_now(),
            context={"key": "value", "count": 42},
        )
        assert env.context == {"key": "value", "count": 42}

    def test_cause_default_none(self) -> None:
        env = ErrorEnvelope(
            code="E001",
            message="test",
            severity="low",
            retryable=False,
            occurred_at=_utc_now(),
        )
        assert env.cause is None

    def test_json_roundtrip_ct_error_001(self) -> None:
        """CT-error-001: ErrorEnvelope round-trips via JSON without information loss."""
        inner = ErrorEnvelope(
            code="E002",
            message="Inner",
            severity="low",
            retryable=False,
            context={"key": "value"},
            occurred_at=datetime(2026, 1, 15, 10, 30, 0, tzinfo=UTC),
        )
        original = ErrorEnvelope(
            code="E001",
            message="Outer",
            severity="high",
            retryable=True,
            cause=inner,
            context={"extra": "data"},
            occurred_at=datetime(2026, 1, 15, 10, 30, 0, tzinfo=UTC),
        )
        json_str = original.model_dump_json()
        restored = ErrorEnvelope.model_validate_json(json_str)
        assert restored.code == original.code
        assert restored.message == original.message
        assert restored.severity == original.severity
        assert restored.retryable == original.retryable
        assert restored.context == original.context
        assert restored.occurred_at == original.occurred_at
        assert restored.cause is not None
        assert restored.cause.code == inner.code
        assert restored.cause.message == inner.message
        assert restored.cause.severity == inner.severity
        assert restored.cause.retryable == inner.retryable
        assert restored.cause.context == inner.context

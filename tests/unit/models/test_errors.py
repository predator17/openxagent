"""Tests for ErrorEnvelope and exception hierarchy.

References:
    - Doc #7 §22 (ErrorEnvelope, exception hierarchy)
    - Doc #9 CT-error-001 (JSON round-trip)
"""

from __future__ import annotations

from datetime import UTC, datetime

from pydantic import ValidationError
import pytest

from openxagent.models.errors import (
    ERROR_CODES,
    BudgetExceededError,
    CheckpointReplayError,
    ContractViolation,
    CredentialsMissingError,
    CycleExhaustedError,
    ErrorEnvelope,
    HumanGateBypassError,
    LLMError,
    OpenXAgentError,
    PhaseNotImplementedError,
    RateLimitError,
    SafetyBlockError,
    ToolError,
    ToolNotAllowedError,
)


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
            severity=severity,
            retryable=False,
            occurred_at=_utc_now(),
        )
        assert env.severity == severity

    def test_invalid_severity_rejected(self) -> None:
        with pytest.raises(ValidationError, match="literal"):
            ErrorEnvelope(
                code="E001",
                message="test",
                severity="critical",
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

    def test_nested_cause_chain(self) -> None:
        """Three-level cause chain survives JSON round-trip."""
        inner = ErrorEnvelope(
            code="inner.error",
            message="innermost failure",
            severity="low",
            retryable=False,
            occurred_at=_utc_now(),
        )
        middle = ErrorEnvelope(
            code="middle.error",
            message="middle failure",
            severity="medium",
            retryable=True,
            cause=inner,
            occurred_at=_utc_now(),
        )
        outer = ErrorEnvelope(
            code="outer.error",
            message="outer failure",
            severity="high",
            retryable=False,
            cause=middle,
            occurred_at=_utc_now(),
        )
        restored = ErrorEnvelope.model_validate_json(outer.model_dump_json())
        assert restored.cause is not None
        assert restored.cause.code == "middle.error"
        assert restored.cause.cause is not None
        assert restored.cause.cause.code == "inner.error"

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


# ---------------------------------------------------------------------------
# Exception hierarchy (Doc #7 §22)
# ---------------------------------------------------------------------------


class TestExceptionHierarchy:
    def test_openxagent_error_is_base(self) -> None:
        assert issubclass(OpenXAgentError, Exception)

    def test_contract_violation_inherits(self) -> None:
        assert issubclass(ContractViolation, OpenXAgentError)

    def test_tool_error_inherits(self) -> None:
        assert issubclass(ToolError, OpenXAgentError)

    def test_tool_not_allowed_inherits_tool_error(self) -> None:
        assert issubclass(ToolNotAllowedError, ToolError)

    def test_credentials_missing_inherits_tool_error(self) -> None:
        assert issubclass(CredentialsMissingError, ToolError)

    def test_phase_not_implemented_inherits_openxagent_error(self) -> None:
        assert issubclass(PhaseNotImplementedError, OpenXAgentError)
        exc = PhaseNotImplementedError("visual")
        assert exc.node == "visual"
        assert exc.envelope.code == "graph.phase_not_implemented"

    def test_llm_error_inherits_tool_error(self) -> None:
        assert issubclass(LLMError, ToolError)

    def test_rate_limit_error_inherits_llm(self) -> None:
        assert issubclass(RateLimitError, LLMError)

    def test_safety_block_error_inherits(self) -> None:
        assert issubclass(SafetyBlockError, OpenXAgentError)

    def test_cycle_exhausted_error_inherits(self) -> None:
        assert issubclass(CycleExhaustedError, OpenXAgentError)

    def test_budget_exceeded_error_inherits(self) -> None:
        assert issubclass(BudgetExceededError, OpenXAgentError)

    def test_human_gate_bypass_inherits_contract(self) -> None:
        assert issubclass(HumanGateBypassError, ContractViolation)

    def test_checkpoint_replay_inherits(self) -> None:
        assert issubclass(CheckpointReplayError, OpenXAgentError)

    def test_all_exceptions_are_instantiable(self) -> None:
        env = ErrorEnvelope(
            code="test.error",
            message="test message",
            severity="medium",
            retryable=False,
            occurred_at=_utc_now(),
        )
        for cls in (
            OpenXAgentError,
            ContractViolation,
            ToolError,
            ToolNotAllowedError,
            CredentialsMissingError,
            LLMError,
            RateLimitError,
            SafetyBlockError,
            CycleExhaustedError,
            BudgetExceededError,
            HumanGateBypassError,
            CheckpointReplayError,
        ):
            exc = cls(env)
            assert str(exc) == "test message"
            assert exc.envelope is env


class TestErrorCodes:
    def test_error_codes_is_frozenset(self) -> None:
        assert isinstance(ERROR_CODES, frozenset)

    def test_error_codes_not_empty(self) -> None:
        assert len(ERROR_CODES) > 0

    def test_error_codes_format(self) -> None:
        """All codes follow <layer>.<component>.<reason> pattern."""
        for code in ERROR_CODES:
            parts = code.split(".")
            assert len(parts) >= 2, f"code '{code}' has no dot separator"
            assert all(p for p in parts), f"code '{code}' has empty segment"

    def test_error_codes_registry_invariants(self) -> None:
        """Verify canonical X-only and media auth error codes exist and legacy ones are absent."""
        expected_present = {
            "budget.exceeded",
            "safety.x_policy",
            "tool.publisher.x.credentials_missing",
            "tool.image.auth_failed",
            "tool.video.auth_failed",
        }
        assert expected_present.issubset(ERROR_CODES)
        assert "safety.wechat_policy" not in ERROR_CODES

"""Tests for guardrails models — InjectionVerdict, ToolCallVerdict, SelfAuditVerdict.

References:
    - Doc #12 ss10.4
    - P-30 / P-31 / P-32
"""

from __future__ import annotations

from pydantic import ValidationError
import pytest

from pred17ator.models.guardrails import (
    _INJECTION_CATEGORIES,
    InjectionVerdict,
    SelfAuditVerdict,
    ToolCallVerdict,
)

# ---------------------------------------------------------------------------
# InjectionVerdict — valid construction
# ---------------------------------------------------------------------------


class TestInjectionVerdictValid:
    """Valid InjectionVerdict instances should construct without error."""

    def test_block_verdict(self) -> None:
        v = InjectionVerdict(
            verdict="block",
            score=1.0,
            categories=("instruction_override",),
            redacted_text="",
        )
        assert v.verdict == "block"

    def test_allow_verdict(self) -> None:
        v = InjectionVerdict(verdict="allow", score=0.0)
        assert v.verdict == "allow"

    def test_sanitize_verdict(self) -> None:
        v = InjectionVerdict(
            verdict="sanitize",
            score=0.6,
            categories=("unicode_tag_injection",),
            redacted_text="cleaned text",
        )
        assert v.verdict == "sanitize"

    def test_score_boundaries(self) -> None:
        InjectionVerdict(verdict="allow", score=0.0)
        InjectionVerdict(verdict="block", score=1.0)
        InjectionVerdict(verdict="allow", score=0.5)

    def test_categories_tuple(self) -> None:
        v = InjectionVerdict(
            verdict="block",
            score=0.9,
            categories=("role_swap", "secret_exfil"),
        )
        assert len(v.categories) == 2


class TestInjectionVerdictInvalid:
    """Invalid InjectionVerdict inputs should raise ValidationError."""

    def test_score_above_one(self) -> None:
        with pytest.raises(ValidationError):
            InjectionVerdict(verdict="allow", score=1.1)

    def test_score_below_zero(self) -> None:
        with pytest.raises(ValidationError):
            InjectionVerdict(verdict="allow", score=-0.1)

    def test_invalid_verdict(self) -> None:
        with pytest.raises(ValidationError):
            InjectionVerdict(verdict="maybe", score=0.5)  # type: ignore[arg-type]

    def test_extra_field_forbidden(self) -> None:
        with pytest.raises(ValidationError):
            InjectionVerdict(verdict="allow", score=0.0, extra="bad")  # type: ignore[call-arg]

    def test_invalid_category(self) -> None:
        with pytest.raises(ValidationError):
            InjectionVerdict(
                verdict="block",
                score=0.8,
                categories=("not_a_real_category",),  # type: ignore[arg-type]
            )


class TestInjectionVerdictProperties:
    """Property-based checks on InjectionVerdict fields."""

    def test_all_categories_valid(self) -> None:
        for cat in _INJECTION_CATEGORIES:
            v = InjectionVerdict(
                verdict="block",
                score=0.9,
                categories=(cat,),  # type: ignore[arg-type]
            )
            assert cat in v.categories

    def test_frozen_model(self) -> None:
        v = InjectionVerdict(verdict="allow", score=0.0)
        with pytest.raises(ValidationError):
            v.verdict = "block"  # type: ignore[misc]


# ---------------------------------------------------------------------------
# ToolCallVerdict / SelfAuditVerdict — stub tests
# ---------------------------------------------------------------------------


class TestToolCallVerdict:
    """Forward-compat stub should construct with defaults."""

    def test_defaults(self) -> None:
        v = ToolCallVerdict()
        assert v.allowed is True
        assert v.tool_name == ""


class TestSelfAuditVerdict:
    """Forward-compat stub should construct with defaults."""

    def test_defaults(self) -> None:
        v = SelfAuditVerdict()
        assert v.passed is True
        assert v.details == ""

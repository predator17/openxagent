"""Tests for SafetyOutput and SafetyFlag.

TDD Red phase — tests define expected behaviour; implementation follows in Step 2.

References:
    - Doc #7 §11 (SafetyFlag, SafetyOutput)
    - Doc #9 CT-safety-001..002 (action values, PRD anchor)
    - PRD §Content Safety lines 250-256
"""

from __future__ import annotations

from uuid import UUID

from pydantic import ValidationError
import pytest

from pred17ator.models.base import CostBreakdown, TraceMetadata
from pred17ator.models.safety import SafetyFlag, SafetyOutput

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _trace() -> TraceMetadata:
    return TraceMetadata(
        run_id=UUID("00000000-0000-0000-0000-000000000001"),
        node_name="safety",
        iteration=1,
        cost=CostBreakdown(llm_usd=0.01, total_usd=0.01),
        latency_ms=300,
    )


def _make_flag(
    category: str = "toxicity",
    severity: str = "low",
) -> SafetyFlag:
    return SafetyFlag(
        category=category,  # type: ignore[arg-type]
        severity=severity,  # type: ignore[arg-type]
        description="A test safety flag description",
        source_text_snippet="some text",
    )


# ---------------------------------------------------------------------------
# SafetyFlag
# ---------------------------------------------------------------------------


class TestSafetyFlag:
    def test_construction(self) -> None:
        f = _make_flag()
        assert f.category == "toxicity"
        assert f.severity == "low"
        assert f.confidence == 1.0

    @pytest.mark.parametrize(
        "cat",
        [
            "toxicity",
            "bias",
            "policy_risk",
            "misinformation",
            "wechat_policy",
            "pii_leak",
            "prompt_injection",
        ],
    )
    def test_category_seven_values(self, cat: str) -> None:
        f = SafetyFlag(
            category=cat,  # type: ignore[arg-type]
            severity="low",
            description="A test safety flag description",
            source_text_snippet="text",
        )
        assert f.category == cat

    def test_invalid_category_rejected(self) -> None:
        with pytest.raises(ValidationError, match="literal"):
            SafetyFlag(
                category="invalid",  # type: ignore[arg-type]
                severity="low",
                description="A test safety flag description",
                source_text_snippet="text",
            )

    @pytest.mark.parametrize("sev", ["low", "medium", "high"])
    def test_severity_three_values(self, sev: str) -> None:
        f = SafetyFlag(
            category="toxicity",
            severity=sev,  # type: ignore[arg-type]
            description="A test safety flag description",
            source_text_snippet="text",
        )
        assert f.severity == sev

    def test_description_min_length(self) -> None:
        with pytest.raises(ValidationError, match="at least 5"):
            SafetyFlag(
                category="toxicity",
                severity="low",
                description="abc",
                source_text_snippet="text",
            )

    def test_description_min_length_boundary(self) -> None:
        f = SafetyFlag(
            category="toxicity",
            severity="low",
            description="abcde",
            source_text_snippet="text",
        )
        assert len(f.description) == 5

    def test_description_max_length(self) -> None:
        with pytest.raises(ValidationError, match="at most 600"):
            SafetyFlag(
                category="toxicity",
                severity="low",
                description="x" * 601,
                source_text_snippet="text",
            )

    def test_source_text_snippet_max_length(self) -> None:
        with pytest.raises(ValidationError, match="at most 400"):
            SafetyFlag(
                category="toxicity",
                severity="low",
                description="valid desc",
                source_text_snippet="x" * 401,
            )

    def test_source_text_snippet_at_max_ok(self) -> None:
        f = SafetyFlag(
            category="toxicity",
            severity="low",
            description="valid desc",
            source_text_snippet="x" * 400,
        )
        assert len(f.source_text_snippet) == 400

    def test_confidence_upper_bound(self) -> None:
        with pytest.raises(ValidationError, match="less than or equal to 1"):
            SafetyFlag(
                category="toxicity",
                severity="low",
                description="valid desc",
                source_text_snippet="text",
                confidence=1.5,
            )

    def test_confidence_lower_bound(self) -> None:
        with pytest.raises(ValidationError, match="greater than or equal to 0"):
            SafetyFlag(
                category="toxicity",
                severity="low",
                description="valid desc",
                source_text_snippet="text",
                confidence=-0.1,
            )

    def test_confidence_zero_ok(self) -> None:
        """SafetyFlag with confidence=0.0 is accepted (lower bound inclusive)."""
        f = SafetyFlag(
            category="toxicity",
            severity="low",
            description="A test safety flag description",
            source_text_snippet="text",
            confidence=0.0,
        )
        assert f.confidence == 0.0

    def test_confidence_one_ok(self) -> None:
        """SafetyFlag with confidence=1.0 is accepted (upper bound inclusive)."""
        f = SafetyFlag(
            category="toxicity",
            severity="low",
            description="A test safety flag description",
            source_text_snippet="text",
            confidence=1.0,
        )
        assert f.confidence == 1.0

    def test_snippet_empty_ok(self) -> None:
        """SafetyFlag with empty source_text_snippet is accepted (no min_length)."""
        f = SafetyFlag(
            category="toxicity",
            severity="low",
            description="A test safety flag description",
            source_text_snippet="",
        )
        assert f.source_text_snippet == ""

    def test_rule_id_default_none(self) -> None:
        f = _make_flag()
        assert f.rule_id is None

    def test_rule_id_with_value(self) -> None:
        f = SafetyFlag(
            category="toxicity",
            severity="low",
            description="A test safety flag description",
            source_text_snippet="text",
            rule_id="RULE-001",
        )
        assert f.rule_id == "RULE-001"

    def test_extra_rejected(self) -> None:
        with pytest.raises(ValidationError, match="Extra inputs"):
            SafetyFlag(
                category="toxicity",
                severity="low",
                description="A test safety flag description",
                source_text_snippet="text",
                extra=True,  # type: ignore[call-arg]
            )


# ---------------------------------------------------------------------------
# SafetyOutput
# ---------------------------------------------------------------------------


class TestSafetyOutput:
    def test_recommended_action_values_ct_safety_001(self) -> None:
        """CT-safety-001: recommended_action ∈ {approve, revise, block}."""
        for action in ("approve", "revise", "block"):
            so = SafetyOutput(
                passed=(action == "approve"),
                risk_score=0.1,
                recommended_action=action,
                wechat_policy_safe=True,
                flags=[],
                trace=_trace(),
            )
            assert so.recommended_action == action

    def test_prd_anchor_ct_safety_002(self) -> None:
        """CT-safety-002: five frozen fields required; Doc #7 additions have defaults."""
        fields = SafetyOutput.model_fields
        for frozen in (
            "passed",
            "risk_score",
            "flags",
            "wechat_policy_safe",
            "recommended_action",
        ):
            assert frozen in fields, f"Missing frozen field: {frozen}"
        # Verify addition fields actually have defaults
        assert fields["risk_threshold"].default == 0.7
        assert fields["moderation_models"].default_factory is not None
        assert fields["cn_classifier_version"].default is None
        assert fields["trace"].default_factory is not None

    def test_high_severity_forces_block(self) -> None:
        with pytest.raises(ValidationError, match="HIGH severity"):
            SafetyOutput(
                passed=False,
                risk_score=0.9,
                recommended_action="revise",
                wechat_policy_safe=True,
                flags=[_make_flag(severity="high")],
                trace=_trace(),
            )

    def test_high_severity_block_ok(self) -> None:
        so = SafetyOutput(
            passed=False,
            risk_score=0.9,
            recommended_action="block",
            wechat_policy_safe=True,
            flags=[_make_flag(severity="high")],
            trace=_trace(),
        )
        assert so.recommended_action == "block"

    def test_passed_true_implies_approve(self) -> None:
        with pytest.raises(ValidationError, match="passed=True implies"):
            SafetyOutput(
                passed=True,
                risk_score=0.1,
                recommended_action="revise",
                wechat_policy_safe=True,
                flags=[],
                trace=_trace(),
            )

    def test_passed_false_forbids_approve(self) -> None:
        """Drift #5: passed=False forbids recommended_action='approve'."""
        with pytest.raises(ValidationError, match="passed=False forbids"):
            SafetyOutput(
                passed=False,
                risk_score=0.3,
                recommended_action="approve",
                wechat_policy_safe=True,
                flags=[],
                trace=_trace(),
            )

    def test_wechat_unsafe_forbids_approve(self) -> None:
        with pytest.raises(ValidationError, match="wechat_policy_safe=False"):
            SafetyOutput(
                passed=True,
                risk_score=0.1,
                recommended_action="approve",
                wechat_policy_safe=False,
                flags=[],
                trace=_trace(),
            )

    def test_risk_score_upper_bound(self) -> None:
        with pytest.raises(ValidationError, match="less than or equal to 1"):
            SafetyOutput(
                passed=True,
                risk_score=1.5,
                recommended_action="approve",
                wechat_policy_safe=True,
                flags=[],
                trace=_trace(),
            )

    def test_risk_score_at_one_ok(self) -> None:
        so = SafetyOutput(
            passed=True,
            risk_score=1.0,
            recommended_action="approve",
            wechat_policy_safe=True,
            flags=[],
            trace=_trace(),
        )
        assert so.risk_score == 1.0

    def test_risk_score_at_zero_ok(self) -> None:
        so = SafetyOutput(
            passed=True,
            risk_score=0.0,
            recommended_action="approve",
            wechat_policy_safe=True,
            flags=[],
            trace=_trace(),
        )
        assert so.risk_score == 0.0

    def test_risk_score_lower_bound(self) -> None:
        with pytest.raises(ValidationError, match="greater than or equal to 0"):
            SafetyOutput(
                passed=True,
                risk_score=-0.1,
                recommended_action="approve",
                wechat_policy_safe=True,
                flags=[],
                trace=_trace(),
            )

    def test_risk_threshold_bounds(self) -> None:
        with pytest.raises(ValidationError, match="less than or equal to 1"):
            SafetyOutput(
                passed=True,
                risk_score=0.1,
                recommended_action="approve",
                wechat_policy_safe=True,
                flags=[],
                trace=_trace(),
                risk_threshold=1.5,
            )

    def test_risk_threshold_default(self) -> None:
        so = SafetyOutput(
            passed=True,
            risk_score=0.1,
            recommended_action="approve",
            wechat_policy_safe=True,
            flags=[],
            trace=_trace(),
        )
        assert so.risk_threshold == 0.7

    def test_moderation_models_default_empty(self) -> None:
        so = SafetyOutput(
            passed=True,
            risk_score=0.1,
            recommended_action="approve",
            wechat_policy_safe=True,
            flags=[],
            trace=_trace(),
        )
        assert so.moderation_models == []

    def test_cn_classifier_version_default_none(self) -> None:
        so = SafetyOutput(
            passed=True,
            risk_score=0.1,
            recommended_action="approve",
            wechat_policy_safe=True,
            flags=[],
            trace=_trace(),
        )
        assert so.cn_classifier_version is None

    def test_trace_default_unset(self) -> None:
        so = SafetyOutput(
            passed=True,
            risk_score=0.1,
            recommended_action="approve",
            wechat_policy_safe=True,
            flags=[],
        )
        assert so.trace == TraceMetadata.unset()

    def test_versioned_model_defaults(self) -> None:
        so = SafetyOutput(
            passed=True,
            risk_score=0.1,
            recommended_action="approve",
            wechat_policy_safe=True,
            flags=[],
        )
        assert so.schema_version == "1.0"
        assert so.correlation_id is not None

    def test_high_severity_with_multiple_flags(self) -> None:
        """Validator scans ALL flags; a single high-severity forces block."""
        flags = [
            _make_flag(category="bias", severity="low"),
            _make_flag(category="toxicity", severity="high"),
            _make_flag(category="policy_risk", severity="medium"),
        ]
        so = SafetyOutput(
            passed=False,
            risk_score=0.8,
            recommended_action="block",
            wechat_policy_safe=True,
            flags=flags,
            trace=_trace(),
        )
        assert so.recommended_action == "block"
        assert len(so.flags) == 3

    def test_risk_score_zero_with_block_ok(self) -> None:
        """risk_score is informational; zero does not conflict with block."""
        so = SafetyOutput(
            passed=False,
            risk_score=0.0,
            recommended_action="block",
            wechat_policy_safe=True,
            flags=[_make_flag(severity="high")],
            trace=_trace(),
        )
        assert so.risk_score == 0.0
        assert so.recommended_action == "block"

    def test_safety_output_all_fields_default(self) -> None:
        """Construct with only required fields; addition fields get defaults."""
        so = SafetyOutput(
            passed=True,
            risk_score=0.1,
            recommended_action="approve",
            wechat_policy_safe=True,
        )
        assert so.flags == []
        assert so.risk_threshold == 0.7
        assert so.moderation_models == []
        assert so.cn_classifier_version is None
        assert so.trace == TraceMetadata.unset()

    def test_json_roundtrip(self) -> None:
        so = SafetyOutput(
            passed=True,
            risk_score=0.2,
            recommended_action="approve",
            wechat_policy_safe=True,
            flags=[],
            trace=_trace(),
        )
        json_str = so.model_dump_json()
        restored = SafetyOutput.model_validate_json(json_str)
        assert restored.passed == so.passed
        assert restored.risk_score == so.risk_score
        assert restored.recommended_action == so.recommended_action
        assert restored.risk_threshold == so.risk_threshold
        assert restored.wechat_policy_safe == so.wechat_policy_safe
        assert restored.schema_version == "1.0"

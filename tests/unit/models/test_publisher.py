"""Tests for PublishRequest, PublishReceipt, and PublisherOutput.

References:
    - Doc #7 §15 (PublishRequest, PublishReceipt, PublisherOutput)
    - Doc #9 CT-publisher-001 (safety gate)
"""

from __future__ import annotations

from datetime import UTC, datetime
from uuid import UUID

from pydantic import ValidationError
import pytest

from pred17ator.models.base import (
    CostBreakdown,
    TraceMetadata,
)
from pred17ator.models.errors import ErrorEnvelope
from pred17ator.models.publisher import (
    PublisherOutput,
    PublishReceipt,
    PublishRequest,
)
from pred17ator.models.safety import SafetyOutput
from pred17ator.models.visual import VisualAsset, VisualOutput
from pred17ator.models.writer import (
    MediumAdaptation,
    WeChatAdaptation,
    WriterOutput,
    XThreadAdaptation,
)

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _utc_now() -> datetime:
    return datetime.now(UTC)


def _trace(node: str = "publisher") -> TraceMetadata:
    return TraceMetadata(
        run_id=UUID("00000000-0000-0000-0000-000000000001"),
        node_name=node,
        iteration=1,
        cost=CostBreakdown(llm_usd=0.01, total_usd=0.01),
        latency_ms=500,
    )


def _make_writer() -> WriterOutput:
    return WriterOutput(
        draft_markdown="# Test article",
        medium=MediumAdaptation(title="T", subtitle="S", tags=["tag"]),
        wechat=WeChatAdaptation(
            title="T",
            summary="S",
            wechat_friendly_hooks=["h"],
            censorship_safe=True,
        ),
        x_thread=XThreadAdaptation(thread_posts=["post"]),
        confidence_score=0.9,
        sources=[],
    )


def _make_safety(**overrides: object) -> SafetyOutput:
    defaults = {
        "passed": True,
        "risk_score": 0.1,
        "recommended_action": "approve",
        "wechat_policy_safe": True,
        "flags": [],
        "trace": _trace("safety"),
    }
    defaults.update(overrides)
    return SafetyOutput(**defaults)  # type: ignore[arg-type]


def _make_receipt(status: str = "published") -> PublishReceipt:
    return PublishReceipt(
        platform="medium",
        external_id="ext-123",
        status=status,  # type: ignore[arg-type]
        cost_usd=0.01,
        latency_ms=200,
        idempotency_key="key-123",
        trace=_trace(),
    )


# ---------------------------------------------------------------------------
# PublishRequest
# ---------------------------------------------------------------------------


class TestPublishRequest:
    def test_safety_gate_requires_approve_ct_publisher_001(self) -> None:
        """CT-publisher-001: PublishRequest requires safety approve."""
        with pytest.raises(
            ValidationError,
            match=r"forbidden when SafetyOutput\.recommended_action",
        ):
            PublishRequest(
                platform="medium",
                draft=_make_writer(),
                visuals=None,
                safety=_make_safety(recommended_action="revise", passed=False),
                idempotency_key="key-1",
            )

    def test_safety_approve_ok(self) -> None:
        pr = PublishRequest(
            platform="medium",
            draft=_make_writer(),
            visuals=None,
            safety=_make_safety(),
            idempotency_key="key-1",
        )
        assert pr.platform == "medium"

    def test_dry_run_default_false(self) -> None:
        pr = PublishRequest(
            platform="medium",
            draft=_make_writer(),
            visuals=None,
            safety=_make_safety(),
            idempotency_key="key-1",
        )
        assert pr.dry_run is False

    def test_wechat_approve_with_policy_safe_ok(self) -> None:
        """WeChat publish succeeds when safety gate approves and policy safe."""
        pr = PublishRequest(
            platform="wechat",
            draft=_make_writer(),
            visuals=None,
            safety=_make_safety(wechat_policy_safe=True),
            idempotency_key="key-1",
        )
        assert pr.platform == "wechat"

    def test_wechat_rejected_when_safety_blocks(self) -> None:
        """WeChat publish rejected when safety output recommends revise (not approve)."""
        with pytest.raises(
            ValidationError,
            match=r"forbidden when SafetyOutput\.recommended_action",
        ):
            PublishRequest(
                platform="wechat",
                draft=_make_writer(),
                visuals=None,
                safety=_make_safety(
                    passed=False,
                    recommended_action="revise",
                    wechat_policy_safe=False,
                ),
                idempotency_key="key-1",
            )

    def test_wechat_rejected_when_policy_unsafe_even_if_action_approve(self) -> None:
        """WeChat gate defense-in-depth: policy_unsafe blocks publish.

        SafetyOutput already forbids approve+wechat_policy_safe=False, so
        we use model_construct to bypass SafetyOutput validators and test
        PublishRequest's own defense-in-depth check independently.
        """
        valid_safety = _make_safety(wechat_policy_safe=True)
        bypassed = SafetyOutput.model_construct(
            passed=True,
            risk_score=0.1,
            recommended_action="approve",
            wechat_policy_safe=False,
            flags=[],
            trace=valid_safety.trace,
        )
        with pytest.raises(ValidationError, match="wechat_policy_safe"):
            PublishRequest(
                platform="wechat",
                draft=_make_writer(),
                visuals=None,
                safety=bypassed,
                idempotency_key="key-1",
            )

    def test_with_visual_output(self) -> None:
        """Cross-module: PublishRequest accepts VisualOutput."""
        asset = VisualAsset(
            asset_id=UUID("00000000-0000-0000-0000-000000000099"),
            kind="image",
            uri="https://cdn.example.com/img.png",
            mime_type="image/png",
            width_px=1024,
            height_px=768,
            prompt="Test",
            clip_similarity=0.92,
            provider="grok-imagine",
            cost_usd=0.02,
        )
        visuals = VisualOutput(
            assets=[asset],
            avg_clip_similarity=0.92,
            style_consistency_passed=True,
            trace=TraceMetadata(
                run_id=UUID("00000000-0000-0000-0000-000000000002"),
                node_name="visual",
                iteration=1,
                cost=CostBreakdown(llm_usd=0.01, total_usd=0.01),
                latency_ms=1000,
            ),
        )
        pr = PublishRequest(
            platform="medium",
            draft=_make_writer(),
            visuals=visuals,
            safety=_make_safety(),
            idempotency_key="key-1",
        )
        assert pr.visuals is not None
        assert pr.visuals.assets[0].uri == "https://cdn.example.com/img.png"
        assert pr.visuals.assets[0].kind == "image"
        assert pr.visuals.avg_clip_similarity == 0.92

    def test_platform_invalid_rejected(self) -> None:
        with pytest.raises(ValidationError, match="literal"):
            PublishRequest(
                platform="instagram",  # type: ignore[arg-type]
                draft=_make_writer(),
                visuals=None,
                safety=_make_safety(),
                idempotency_key="key-1",
            )

    def test_idempotency_key_empty_ok(self) -> None:
        """idempotency_key has no min_length; empty string is accepted."""
        pr = PublishRequest(
            platform="medium",
            draft=_make_writer(),
            visuals=None,
            safety=_make_safety(),
            idempotency_key="",
        )
        assert pr.idempotency_key == ""

    def test_dry_run_true_ok(self) -> None:
        """dry_run=True is accepted when safety gate passes."""
        pr = PublishRequest(
            platform="medium",
            draft=_make_writer(),
            visuals=None,
            safety=_make_safety(),
            idempotency_key="key-1",
            dry_run=True,
        )
        assert pr.dry_run is True

    def test_extra_rejected(self) -> None:
        with pytest.raises(ValidationError, match="Extra inputs"):
            PublishRequest(
                platform="medium",
                draft=_make_writer(),
                visuals=None,
                safety=_make_safety(),
                idempotency_key="key-1",
                extra=True,  # type: ignore[call-arg]
            )


# ---------------------------------------------------------------------------
# PublishReceipt
# ---------------------------------------------------------------------------


class TestPublishReceipt:
    @pytest.mark.parametrize(
        "status",
        ["published", "draft_saved", "scheduled", "failed"],
    )
    def test_status_four_values(self, status: str) -> None:
        r = _make_receipt(status=status)
        assert r.status == status

    def test_invalid_status_rejected(self) -> None:
        with pytest.raises(ValidationError, match="literal"):
            _make_receipt(status="unknown")

    def test_error_can_be_error_envelope(self) -> None:
        err = ErrorEnvelope(
            code="E001",
            message="Failed",
            severity="high",
            retryable=False,
            occurred_at=_utc_now(),
        )
        r = PublishReceipt(
            platform="medium",
            external_id="ext-1",
            status="failed",
            error=err,
            cost_usd=0.01,
            latency_ms=100,
            idempotency_key="key-1",
            trace=_trace(),
        )
        assert r.error is not None
        assert r.error.code == "E001"

    def test_error_default_none(self) -> None:
        r = _make_receipt()
        assert r.error is None

    def test_url_default_none(self) -> None:
        r = _make_receipt()
        assert r.url is None

    def test_receipt_url_set_ok(self) -> None:
        """PublishReceipt accepts an explicit url string."""
        r = PublishReceipt(
            platform="medium",
            external_id="ext-123",
            status="published",
            url="https://medium.com/@user/post-123",
            cost_usd=0.01,
            latency_ms=200,
            idempotency_key="key-123",
            trace=_trace(),
        )
        assert r.url == "https://medium.com/@user/post-123"

    def test_cost_usd_non_negative(self) -> None:
        with pytest.raises(ValidationError, match="greater than or equal to 0"):
            PublishReceipt(
                platform="medium",
                external_id="ext-1",
                status="published",
                cost_usd=-0.01,
                latency_ms=100,
                idempotency_key="key-1",
                trace=_trace(),
            )

    def test_latency_ms_non_negative(self) -> None:
        with pytest.raises(ValidationError, match="greater than or equal to 0"):
            PublishReceipt(
                platform="medium",
                external_id="ext-1",
                status="published",
                cost_usd=0.01,
                latency_ms=-1,
                idempotency_key="key-1",
                trace=_trace(),
            )

    def test_versioned_model_defaults(self) -> None:
        r = _make_receipt()
        assert r.schema_version == "1.0"
        assert r.correlation_id is not None


# ---------------------------------------------------------------------------
# PublisherOutput
# ---------------------------------------------------------------------------


class TestPublisherOutput:
    def test_receipts_min_length_1(self) -> None:
        with pytest.raises(ValidationError, match="at least 1"):
            PublisherOutput(
                receipts=[],
                all_succeeded=True,
            )

    def test_all_succeeded_consistency_validator(self) -> None:
        with pytest.raises(ValidationError, match="inconsistent"):
            PublisherOutput(
                receipts=[_make_receipt(status="failed")],
                all_succeeded=True,
            )

    def test_all_succeeded_true_when_all_pass(self) -> None:
        po = PublisherOutput(
            receipts=[
                _make_receipt(status="published"),
                _make_receipt(status="draft_saved"),
            ],
            all_succeeded=True,
        )
        assert po.all_succeeded is True

    def test_all_succeeded_false_when_any_failed(self) -> None:
        po = PublisherOutput(
            receipts=[
                _make_receipt(status="published"),
                _make_receipt(status="failed"),
            ],
            all_succeeded=False,
        )
        assert po.all_succeeded is False

    def test_mixed_receipt_statuses_draft_saved_failed(self) -> None:
        """draft_saved is success but failed is not; all_succeeded must be False."""
        err = ErrorEnvelope(
            code="tool.publisher.medium.error",
            message="Publish failed",
            severity="high",
            retryable=False,
            occurred_at=_utc_now(),
        )
        po = PublisherOutput(
            receipts=[
                _make_receipt(status="draft_saved"),
                PublishReceipt(
                    platform="wechat",
                    external_id="ext-2",
                    status="failed",
                    error=err,
                    cost_usd=0.02,
                    latency_ms=300,
                    idempotency_key="key-fail",
                    trace=_trace(),
                ),
            ],
            all_succeeded=False,
        )
        assert po.all_succeeded is False
        assert po.receipts[0].status == "draft_saved"
        assert po.receipts[1].status == "failed"
        assert po.receipts[1].error is not None
        assert po.receipts[1].error.code == err.code

    def test_scheduled_counts_as_succeeded(self) -> None:
        po = PublisherOutput(
            receipts=[_make_receipt(status="scheduled")],
            all_succeeded=True,
        )
        assert po.all_succeeded is True

    def test_versioned_model_defaults(self) -> None:
        po = PublisherOutput(
            receipts=[_make_receipt()],
            all_succeeded=True,
        )
        assert po.schema_version == "1.0"
        assert po.correlation_id is not None

    def test_json_roundtrip(self) -> None:
        po = PublisherOutput(
            receipts=[_make_receipt()],
            all_succeeded=True,
        )
        json_str = po.model_dump_json()
        restored = PublisherOutput.model_validate_json(json_str)
        assert restored.all_succeeded is True
        assert len(restored.receipts) == 1
        assert restored.receipts[0].platform == "medium"
        assert restored.receipts[0].status == "published"
        assert restored.schema_version == "1.0"

    def test_json_roundtrip_with_failed_receipt(self) -> None:
        err = ErrorEnvelope(
            code="tool.publisher.medium.rate_limited",
            message="Rate limited",
            severity="high",
            retryable=True,
            occurred_at=_utc_now(),
        )
        po = PublisherOutput(
            receipts=[
                PublishReceipt(
                    platform="medium",
                    external_id="ext-1",
                    status="failed",
                    error=err,
                    cost_usd=0.01,
                    latency_ms=500,
                    idempotency_key="key-fail",
                    trace=_trace(),
                ),
            ],
            all_succeeded=False,
        )
        json_str = po.model_dump_json()
        restored = PublisherOutput.model_validate_json(json_str)
        assert restored.all_succeeded is False
        assert len(restored.receipts) == 1
        assert restored.receipts[0].status == "failed"
        assert restored.receipts[0].error is not None
        assert restored.receipts[0].error.code == err.code
        assert restored.receipts[0].error.retryable is True

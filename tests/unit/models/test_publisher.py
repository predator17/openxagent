"""Tests for X-only PublishRequest, PublishReceipt, and PublisherOutput.

References:
    - Doc #7 §15 (PublishRequest, PublishReceipt, PublisherOutput)
    - Doc #9 CT-publisher-001 (safety gate)
"""

from __future__ import annotations

from datetime import UTC, datetime
from uuid import UUID

from pydantic import ValidationError
import pytest

from openxagent.models.base import CostBreakdown, TraceMetadata
from openxagent.models.errors import ErrorEnvelope
from openxagent.models.publisher import (
    PublisherOutput,
    PublishReceipt,
    PublishRequest,
)
from openxagent.models.safety import SafetyOutput
from openxagent.models.visual import VisualAsset, VisualOutput
from openxagent.models.writer import WriterOutput, XThreadAdaptation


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
        x_thread=XThreadAdaptation(thread_posts=["post"]),
        confidence_score=0.9,
        sources=[],
    )


def _make_safety(**overrides: object) -> SafetyOutput:
    defaults: dict[str, object] = {
        "passed": True,
        "risk_score": 0.1,
        "recommended_action": "approve",
        "flags": [],
        "trace": _trace("safety"),
    }
    defaults.update(overrides)
    return SafetyOutput(**defaults)


def _make_receipt(status: str = "published") -> PublishReceipt:
    return PublishReceipt(
        platform="x",
        external_id="ext-123",
        status=status,
        cost_usd=0.01,
        latency_ms=200,
        idempotency_key="key-123",
        trace=_trace(),
    )


class TestPublishRequest:
    def test_safety_gate_requires_approve_ct_publisher_001(self) -> None:
        with pytest.raises(
            ValidationError,
            match=r"forbidden when SafetyOutput\.recommended_action",
        ):
            PublishRequest(
                platform="x",
                draft=_make_writer(),
                visuals=None,
                safety=_make_safety(recommended_action="revise", passed=False),
                idempotency_key="key-1",
            )

    def test_safety_approve_ok(self) -> None:
        pr = PublishRequest(
            platform="x",
            draft=_make_writer(),
            visuals=None,
            safety=_make_safety(),
            idempotency_key="key-1",
        )
        assert pr.platform == "x"

    def test_platform_defaults_to_x_and_dry_run_defaults_true(self) -> None:
        pr = PublishRequest(
            draft=_make_writer(),
            visuals=None,
            safety=_make_safety(),
            idempotency_key="key-1",
        )
        assert pr.platform == "x"
        assert pr.dry_run is True

    def test_legacy_platforms_rejected(self) -> None:
        for bad_platform in ("medium", "wechat", "instagram"):
            with pytest.raises(ValidationError, match="literal"):
                PublishRequest(
                    platform=bad_platform,
                    draft=_make_writer(),
                    visuals=None,
                    safety=_make_safety(),
                    idempotency_key="key-1",
                )

    def test_with_visual_output(self) -> None:
        asset = VisualAsset(
            asset_id=UUID("00000000-0000-0000-0000-000000000099"),
            kind="image",
            uri="https://cdn.example.com/img.png",
            mime_type="image/png",
            width_px=1024,
            height_px=768,
            prompt="Test",
            clip_similarity=0.92,
            provider="openrouter.image",
            cost_usd=0.02,
        )
        visuals = VisualOutput(
            assets=[asset],
            avg_clip_similarity=0.92,
            style_consistency_passed=True,
            trace=_trace("visual"),
        )
        pr = PublishRequest(
            platform="x",
            draft=_make_writer(),
            visuals=visuals,
            safety=_make_safety(),
            idempotency_key="key-1",
            dry_run=False,
        )
        assert pr.visuals is not None
        assert pr.visuals.assets[0].uri == "https://cdn.example.com/img.png"
        assert pr.dry_run is False

    def test_extra_rejected(self) -> None:
        with pytest.raises(ValidationError, match="Extra inputs"):
            PublishRequest(
                platform="x",
                draft=_make_writer(),
                visuals=None,
                safety=_make_safety(),
                idempotency_key="key-1",
                extra=True,  # type: ignore[call-arg]
            )


class TestPublishReceipt:
    @pytest.mark.parametrize(
        "status",
        ["published", "draft_saved", "dry_run_ok", "scheduled", "failed"],
    )
    def test_status_five_values(self, status: str) -> None:
        r = _make_receipt(status=status)
        assert r.status == status

    def test_invalid_status_rejected(self) -> None:
        with pytest.raises(ValidationError, match="literal"):
            _make_receipt(status="unknown")

    def test_error_can_be_error_envelope(self) -> None:
        err = ErrorEnvelope(
            code="tool.publisher.x.rate_limited",
            message="Failed",
            severity="high",
            retryable=True,
            occurred_at=_utc_now(),
        )
        r = PublishReceipt(
            platform="x",
            external_id="ext-1",
            status="failed",
            error=err,
            cost_usd=0.01,
            latency_ms=100,
            idempotency_key="key-1",
            trace=_trace(),
        )
        assert r.error is not None
        assert r.error.code == "tool.publisher.x.rate_limited"

    def test_receipt_url_set_ok(self) -> None:
        r = PublishReceipt(
            platform="x",
            external_id="1234567890",
            status="published",
            url="https://x.com/i/web/status/1234567890",
            cost_usd=0.0,
            latency_ms=200,
            idempotency_key="key-123",
            trace=_trace(),
        )
        assert r.url == "https://x.com/i/web/status/1234567890"

    def test_cost_and_latency_non_negative(self) -> None:
        with pytest.raises(ValidationError, match="greater than or equal to 0"):
            PublishReceipt(
                platform="x",
                external_id="ext-1",
                status="published",
                cost_usd=-0.01,
                latency_ms=100,
                idempotency_key="key-1",
                trace=_trace(),
            )
        with pytest.raises(ValidationError, match="greater than or equal to 0"):
            PublishReceipt(
                platform="x",
                external_id="ext-1",
                status="published",
                cost_usd=0.0,
                latency_ms=-1,
                idempotency_key="key-1",
                trace=_trace(),
            )


class TestPublisherOutput:
    def test_receipts_min_length_1(self) -> None:
        with pytest.raises(ValidationError, match="at least 1"):
            PublisherOutput(receipts=[], all_succeeded=True)

    def test_all_succeeded_consistency_validator(self) -> None:
        with pytest.raises(ValidationError, match="inconsistent"):
            PublisherOutput(
                receipts=[_make_receipt(status="failed")],
                all_succeeded=True,
            )

    def test_dry_run_ok_counts_as_succeeded(self) -> None:
        po = PublisherOutput(
            receipts=[_make_receipt(status="dry_run_ok")],
            all_succeeded=True,
        )
        assert po.all_succeeded is True

    def test_all_succeeded_true_when_all_pass(self) -> None:
        po = PublisherOutput(
            receipts=[
                _make_receipt(status="published"),
                _make_receipt(status="draft_saved"),
                _make_receipt(status="scheduled"),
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

    def test_json_roundtrip(self) -> None:
        po = PublisherOutput(
            receipts=[_make_receipt()],
            all_succeeded=True,
        )
        restored = PublisherOutput.model_validate_json(po.model_dump_json())
        assert restored.all_succeeded is True
        assert restored.receipts[0].platform == "x"
        assert restored.receipts[0].status == "published"

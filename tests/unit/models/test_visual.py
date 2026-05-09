"""Tests for VisualAsset and VisualOutput.

TDD Red phase — tests define expected behaviour; implementation follows in Step 2.

References:
    - Doc #7 §14 (VisualAsset, VisualOutput)
"""

from __future__ import annotations

from uuid import UUID, uuid4

from pydantic import ValidationError
import pytest

from pred17ator.models.base import CostBreakdown, TraceMetadata
from pred17ator.models.visual import VisualAsset, VisualOutput

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _trace() -> TraceMetadata:
    return TraceMetadata(
        run_id=UUID("00000000-0000-0000-0000-000000000001"),
        node_name="visual",
        iteration=1,
        cost=CostBreakdown(llm_usd=0.03, total_usd=0.03),
        latency_ms=5000,
    )


def _make_image_asset(**overrides: object) -> VisualAsset:
    defaults = {
        "asset_id": uuid4(),
        "kind": "image",
        "uri": "https://cdn.example.com/img.png",
        "mime_type": "image/png",
        "width_px": 1024,
        "height_px": 768,
        "prompt": "A cyberpunk cityscape",
        "clip_similarity": 0.92,
        "provider": "grok-imagine",
        "cost_usd": 0.02,
    }
    defaults.update(overrides)
    return VisualAsset(**defaults)  # type: ignore[arg-type]


# ---------------------------------------------------------------------------
# VisualAsset
# ---------------------------------------------------------------------------


class TestVisualAsset:
    def test_image_requires_dimensions(self) -> None:
        with pytest.raises(
            ValidationError,
            match="image assets MUST set width_px and height_px",
        ):
            VisualAsset(
                asset_id=uuid4(),
                kind="image",
                uri="https://cdn.example.com/img.png",
                mime_type="image/png",
                prompt="Test",
                clip_similarity=0.9,
                provider="grok-imagine",
                cost_usd=0.01,
            )

    def test_image_with_dimensions_ok(self) -> None:
        va = _make_image_asset()
        assert va.kind == "image"
        assert va.width_px == 1024
        assert va.height_px == 768

    def test_video_requires_duration(self) -> None:
        with pytest.raises(ValidationError, match="video assets MUST set duration_s"):
            VisualAsset(
                asset_id=uuid4(),
                kind="video",
                uri="https://cdn.example.com/vid.mp4",
                mime_type="video/mp4",
                prompt="Test video",
                clip_similarity=0.85,
                provider="minimax-video",
                cost_usd=0.05,
            )

    def test_video_with_duration_ok(self) -> None:
        va = _make_image_asset(
            kind="video",
            mime_type="video/mp4",
            duration_s=30.0,
            width_px=None,
            height_px=None,
            provider="minimax-video",
        )
        assert va.kind == "video"
        assert va.duration_s == 30.0

    @pytest.mark.parametrize(
        "mime_type",
        ["image/png", "image/webp", "image/jpeg", "video/mp4"],
    )
    def test_mime_type_four_values(self, mime_type: str) -> None:
        va = _make_image_asset(mime_type=mime_type)
        assert va.mime_type == mime_type

    def test_invalid_mime_type_rejected(self) -> None:
        with pytest.raises(ValidationError, match="literal"):
            _make_image_asset(mime_type="image/gif")

    @pytest.mark.parametrize("provider", ["grok-imagine", "minimax-video"])
    def test_provider_two_values(self, provider: str) -> None:
        va = _make_image_asset(provider=provider)
        assert va.provider == provider

    def test_clip_similarity_upper_bound(self) -> None:
        with pytest.raises(ValidationError, match="less than or equal to 1"):
            _make_image_asset(clip_similarity=1.5)

    def test_clip_similarity_lower_bound(self) -> None:
        with pytest.raises(ValidationError, match="greater than or equal to 0"):
            _make_image_asset(clip_similarity=-0.1)

    def test_reference_image_ids_default_empty(self) -> None:
        va = _make_image_asset()
        assert va.reference_image_ids == []

    def test_style_keywords_default_empty(self) -> None:
        va = _make_image_asset()
        assert va.style_keywords == []

    def test_cost_usd_non_negative(self) -> None:
        with pytest.raises(ValidationError, match="greater than or equal to 0"):
            _make_image_asset(cost_usd=-0.01)

    def test_vlm_secondary_score_optional(self) -> None:
        va = _make_image_asset(vlm_secondary_score=0.88)
        assert va.vlm_secondary_score == 0.88

    def test_vlm_secondary_score_default_none(self) -> None:
        va = _make_image_asset()
        assert va.vlm_secondary_score is None

    def test_vlm_secondary_score_upper_bound(self) -> None:
        with pytest.raises(ValidationError, match="less than or equal to 1"):
            _make_image_asset(vlm_secondary_score=1.5)

    def test_width_px_ge_1(self) -> None:
        with pytest.raises(ValidationError, match="greater than or equal to 1"):
            _make_image_asset(width_px=0)

    def test_duration_s_non_negative(self) -> None:
        with pytest.raises(ValidationError, match="greater than or equal to 0"):
            _make_image_asset(
                kind="video",
                mime_type="video/mp4",
                duration_s=-1.0,
                width_px=None,
                height_px=None,
                provider="minimax-video",
            )

    def test_extra_rejected(self) -> None:
        with pytest.raises(ValidationError, match="Extra inputs"):
            _make_image_asset(extra=True)


# ---------------------------------------------------------------------------
# VisualOutput
# ---------------------------------------------------------------------------


class TestVisualOutput:
    def test_assets_min_length_1(self) -> None:
        with pytest.raises(ValidationError, match="at least 1"):
            VisualOutput(
                assets=[],
                avg_clip_similarity=0.0,
                style_consistency_passed=False,
                trace=_trace(),
            )

    def test_style_consistency_passed_matches_threshold(self) -> None:
        asset = _make_image_asset(clip_similarity=0.90)
        vo = VisualOutput(
            assets=[asset],
            avg_clip_similarity=0.90,
            style_consistency_passed=True,
            trace=_trace(),
        )
        assert vo.style_consistency_passed is True

    def test_style_consistency_at_exact_threshold_0_85(self) -> None:
        asset = _make_image_asset(clip_similarity=0.85)
        vo = VisualOutput(
            assets=[asset],
            avg_clip_similarity=0.85,
            style_consistency_passed=True,
            trace=_trace(),
        )
        assert vo.style_consistency_passed is True

    def test_style_consistency_just_below_threshold(self) -> None:
        asset = _make_image_asset(clip_similarity=0.84)
        vo = VisualOutput(
            assets=[asset],
            avg_clip_similarity=0.84,
            style_consistency_passed=False,
            trace=_trace(),
        )
        assert vo.style_consistency_passed is False

    def test_style_consistency_below_threshold(self) -> None:
        asset = _make_image_asset(clip_similarity=0.80)
        vo = VisualOutput(
            assets=[asset],
            avg_clip_similarity=0.80,
            style_consistency_passed=False,
            trace=_trace(),
        )
        assert vo.style_consistency_passed is False

    def test_style_consistency_mismatch_rejected(self) -> None:
        asset = _make_image_asset(clip_similarity=0.70)
        with pytest.raises(ValidationError, match="style_consistency_passed"):
            VisualOutput(
                assets=[asset],
                avg_clip_similarity=0.70,
                style_consistency_passed=True,
                trace=_trace(),
            )

    def test_fallback_used_default_false(self) -> None:
        asset = _make_image_asset(clip_similarity=0.90)
        vo = VisualOutput(
            assets=[asset],
            avg_clip_similarity=0.90,
            style_consistency_passed=True,
            trace=_trace(),
        )
        assert vo.fallback_used is False

    def test_avg_clip_similarity_upper_bound(self) -> None:
        with pytest.raises(ValidationError, match="less than or equal to 1"):
            VisualOutput(
                assets=[_make_image_asset()],
                avg_clip_similarity=1.5,
                style_consistency_passed=True,
                trace=_trace(),
            )

    def test_avg_clip_similarity_lower_bound(self) -> None:
        with pytest.raises(ValidationError, match="greater than or equal to 0"):
            VisualOutput(
                assets=[_make_image_asset()],
                avg_clip_similarity=-0.1,
                style_consistency_passed=False,
                trace=_trace(),
            )

    def test_versioned_model_defaults(self) -> None:
        asset = _make_image_asset(clip_similarity=0.90)
        vo = VisualOutput(
            assets=[asset],
            avg_clip_similarity=0.90,
            style_consistency_passed=True,
            trace=_trace(),
        )
        assert vo.schema_version == "1.0"
        assert vo.correlation_id is not None

    def test_json_roundtrip(self) -> None:
        asset = _make_image_asset(clip_similarity=0.92)
        vo = VisualOutput(
            assets=[asset],
            avg_clip_similarity=0.92,
            style_consistency_passed=True,
            fallback_used=False,
            trace=_trace(),
        )
        json_str = vo.model_dump_json()
        restored = VisualOutput.model_validate_json(json_str)
        assert restored.avg_clip_similarity == vo.avg_clip_similarity
        assert restored.style_consistency_passed is True
        assert restored.fallback_used is False
        assert len(restored.assets) == 1
        assert restored.assets[0].kind == "image"
        assert restored.schema_version == "1.0"

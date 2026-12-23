"""Tests for VisualAsset and VisualOutput.

References:
    - Doc #7 §14 (VisualAsset, VisualOutput)
"""

from __future__ import annotations

from uuid import UUID, uuid4

from pydantic import ValidationError
import pytest

from openxagent.models.base import CostBreakdown, TraceMetadata
from openxagent.models.visual import VisualAsset, VisualOutput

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


def _make_asset(**overrides: object) -> VisualAsset:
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
    return VisualAsset(**defaults)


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
        va = _make_asset()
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
                provider="openrouter.video",
                cost_usd=0.05,
            )

    def test_video_with_duration_ok(self) -> None:
        va = _make_asset(
            kind="video",
            mime_type="video/mp4",
            duration_s=30.0,
            width_px=None,
            height_px=None,
            provider="openrouter.video",
        )
        assert va.kind == "video"
        assert va.duration_s == 30.0

    _IMAGE_MIMES = ("image/png", "image/webp", "image/jpeg", "image/svg+xml")

    @pytest.mark.parametrize("mime_type", _IMAGE_MIMES)
    def test_image_mime_type_four_values(self, mime_type: str) -> None:
        va = _make_asset(mime_type=mime_type)
        assert va.mime_type == mime_type

    def test_video_mime_type_mp4(self) -> None:
        va = _make_asset(
            kind="video",
            mime_type="video/mp4",
            duration_s=10.0,
            width_px=None,
            height_px=None,
            provider="openrouter.video",
        )
        assert va.mime_type == "video/mp4"

    def test_invalid_mime_type_rejected(self) -> None:
        with pytest.raises(ValidationError, match="literal"):
            _make_asset(mime_type="image/gif")

    def test_image_accepts_any_provider(self) -> None:
        """ADR-0035: image provider is user-selectable (any string accepted)."""
        for provider in ("openrouter.image", "gemini.image", "llm.image_gen"):
            va = _make_asset(kind="image", provider=provider)
            assert va.provider == provider

    def test_provider_openrouter_video(self) -> None:
        va = _make_asset(
            kind="video",
            mime_type="video/mp4",
            duration_s=10.0,
            width_px=None,
            height_px=None,
            provider="openrouter.video",
        )
        assert va.provider == "openrouter.video"

    def test_clip_similarity_upper_bound(self) -> None:
        with pytest.raises(ValidationError, match="less than or equal to 1"):
            _make_asset(clip_similarity=1.5)

    def test_clip_similarity_lower_bound(self) -> None:
        with pytest.raises(ValidationError, match="greater than or equal to 0"):
            _make_asset(clip_similarity=-0.1)

    def test_reference_image_ids_default_empty(self) -> None:
        va = _make_asset()
        assert va.reference_image_ids == []

    def test_style_keywords_default_empty(self) -> None:
        va = _make_asset()
        assert va.style_keywords == []

    def test_cost_usd_non_negative(self) -> None:
        with pytest.raises(ValidationError, match="greater than or equal to 0"):
            _make_asset(cost_usd=-0.01)

    def test_vlm_secondary_score_optional(self) -> None:
        va = _make_asset(vlm_secondary_score=0.88)
        assert va.vlm_secondary_score == 0.88

    def test_vlm_secondary_score_default_none(self) -> None:
        va = _make_asset()
        assert va.vlm_secondary_score is None

    def test_vlm_secondary_score_zero_ok(self) -> None:
        va = _make_asset(vlm_secondary_score=0.0)
        assert va.vlm_secondary_score == 0.0

    def test_vlm_secondary_score_upper_bound(self) -> None:
        with pytest.raises(ValidationError, match="less than or equal to 1"):
            _make_asset(vlm_secondary_score=1.5)

    def test_width_px_ge_1(self) -> None:
        with pytest.raises(ValidationError, match="greater than or equal to 1"):
            _make_asset(width_px=0)

    def test_duration_s_non_negative(self) -> None:
        with pytest.raises(ValidationError, match="greater than or equal to 0"):
            _make_asset(
                kind="video",
                mime_type="video/mp4",
                duration_s=-1.0,
                width_px=None,
                height_px=None,
                provider="openrouter.video",
            )

    def test_extra_rejected(self) -> None:
        with pytest.raises(ValidationError, match="Extra inputs"):
            _make_asset(extra=True)

    def test_image_with_video_mime_rejected(self) -> None:
        with pytest.raises(ValidationError, match="image mime must be image"):
            _make_asset(kind="image", mime_type="video/mp4")

    def test_video_with_image_mime_rejected(self) -> None:
        with pytest.raises(ValidationError, match="video mime must be video"):
            _make_asset(
                kind="video",
                mime_type="image/png",
                duration_s=10.0,
                width_px=None,
                height_px=None,
                provider="openrouter.video",
            )

    def test_video_accepts_any_provider(self) -> None:
        """Video provider is configurable (Gemini Omni 1.2 Flash, Veo fallback, ffmpeg.video)."""
        for provider in (
            "openrouter.video",
            "google/gemini-omni-1.2-flash",
            "gemini.video",
            "ffmpeg.video",
        ):
            va = _make_asset(
                kind="video",
                mime_type="video/mp4",
                duration_s=4.0,
                width_px=None,
                height_px=None,
                provider=provider,
            )
            assert va.provider == provider

    def test_attached_tweet_index_optional(self) -> None:
        va = _make_asset(attached_tweet_index=2)
        assert va.attached_tweet_index == 2
        assert _make_asset().attached_tweet_index is None

    def test_clip_similarity_defaults_to_one(self) -> None:
        va = VisualAsset(
            asset_id=uuid4(),
            kind="image",
            uri="https://cdn.example.com/img.png",
            mime_type="image/png",
            width_px=1024,
            height_px=576,
            prompt="Cold start",
            provider="openrouter.image",
            cost_usd=0.04,
        )
        assert va.clip_similarity == 1.0

    def test_prompt_empty_ok(self) -> None:
        """VisualAsset.prompt has no min_length — empty string is valid."""
        va = _make_asset(prompt="")
        assert va.prompt == ""

    def test_width_height_one_ok(self) -> None:
        """width_px and height_px have ge=1; 1 is the minimum valid boundary."""
        va = _make_asset(width_px=1, height_px=1)
        assert va.width_px == 1
        assert va.height_px == 1

    def test_duration_zero_ok(self) -> None:
        """duration_s has ge=0.0; 0.0 is the minimum valid boundary."""
        va = _make_asset(
            kind="video",
            mime_type="video/mp4",
            duration_s=0.0,
            width_px=None,
            height_px=None,
            provider="openrouter.video",
        )
        assert va.duration_s == 0.0

    def test_image_with_duration_set_ok(self) -> None:
        """Image assets are not prohibited from setting duration_s in the
        model validator — only dimensions/mime_type/provider are checked."""
        va = _make_asset(duration_s=5.0)
        assert va.kind == "image"
        assert va.duration_s == 5.0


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
        ref = [uuid4()]
        asset = _make_asset(clip_similarity=0.90, reference_image_ids=ref)
        vo = VisualOutput(
            assets=[asset],
            avg_clip_similarity=0.90,
            style_consistency_passed=True,
            trace=_trace(),
        )
        assert vo.style_consistency_passed is True
        with pytest.raises(ValidationError, match="style_consistency_passed"):
            VisualOutput(
                assets=[asset],
                avg_clip_similarity=0.90,
                style_consistency_passed=False,
                trace=_trace(),
            )

    def test_style_consistency_at_exact_threshold_0_85(self) -> None:
        ref = [uuid4()]
        asset = _make_asset(clip_similarity=0.85, reference_image_ids=ref)
        vo = VisualOutput(
            assets=[asset],
            avg_clip_similarity=0.85,
            style_consistency_passed=True,
            trace=_trace(),
        )
        assert vo.style_consistency_passed is True
        with pytest.raises(ValidationError, match="style_consistency_passed"):
            VisualOutput(
                assets=[asset],
                avg_clip_similarity=0.85,
                style_consistency_passed=False,
                trace=_trace(),
            )

    def test_style_consistency_just_below_threshold(self) -> None:
        ref = [uuid4()]
        asset = _make_asset(clip_similarity=0.84, reference_image_ids=ref)
        vo = VisualOutput(
            assets=[asset],
            avg_clip_similarity=0.84,
            style_consistency_passed=False,
            trace=_trace(),
        )
        assert vo.style_consistency_passed is False
        with pytest.raises(ValidationError, match="style_consistency_passed"):
            VisualOutput(
                assets=[asset],
                avg_clip_similarity=0.84,
                style_consistency_passed=True,
                trace=_trace(),
            )

    def test_style_consistency_below_threshold(self) -> None:
        ref = [uuid4()]
        asset = _make_asset(clip_similarity=0.80, reference_image_ids=ref)
        vo = VisualOutput(
            assets=[asset],
            avg_clip_similarity=0.80,
            style_consistency_passed=False,
            trace=_trace(),
        )
        assert vo.style_consistency_passed is False
        with pytest.raises(ValidationError, match="style_consistency_passed"):
            VisualOutput(
                assets=[asset],
                avg_clip_similarity=0.80,
                style_consistency_passed=True,
                trace=_trace(),
            )

    def test_style_consistency_mismatch_rejected(self) -> None:
        """When reference images are supplied, style_consistency_passed must match >= 0.85."""
        asset = _make_asset(clip_similarity=0.70, reference_image_ids=[uuid4()])
        with pytest.raises(ValidationError, match="style_consistency_passed"):
            VisualOutput(
                assets=[asset],
                avg_clip_similarity=0.70,
                style_consistency_passed=True,
                trace=_trace(),
            )

    def test_cold_start_without_reference_images_allows_passed(self) -> None:
        """Cold-start assets without reference_image_ids do not fail CLIP check."""
        asset = _make_asset(clip_similarity=0.0, reference_image_ids=[])
        vo = VisualOutput(
            assets=[asset],
            avg_clip_similarity=0.0,
            style_consistency_passed=True,
            trace=_trace(),
        )
        assert vo.style_consistency_passed is True

    def test_fallback_used_default_false(self) -> None:
        asset = _make_asset(clip_similarity=0.90)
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
                assets=[_make_asset()],
                avg_clip_similarity=1.5,
                style_consistency_passed=True,
                trace=_trace(),
            )

    def test_avg_clip_similarity_lower_bound(self) -> None:
        with pytest.raises(ValidationError, match="greater than or equal to 0"):
            VisualOutput(
                assets=[_make_asset()],
                avg_clip_similarity=-0.1,
                style_consistency_passed=False,
                trace=_trace(),
            )

    def test_versioned_model_defaults(self) -> None:
        asset = _make_asset(clip_similarity=0.90)
        vo = VisualOutput(
            assets=[asset],
            avg_clip_similarity=0.90,
            style_consistency_passed=True,
            trace=_trace(),
        )
        assert vo.schema_version == "1.0"
        assert vo.correlation_id is not None

    def test_clip_threshold_float_precision(self) -> None:
        """0.8499999999 < 0.85 with reference_image_ids rejects style_consistency_passed=True."""
        ref = [uuid4()]
        asset = _make_asset(clip_similarity=0.8499999999, reference_image_ids=ref)
        vo = VisualOutput(
            assets=[asset],
            avg_clip_similarity=0.8499999999,
            style_consistency_passed=False,
            trace=_trace(),
        )
        assert vo.style_consistency_passed is False
        with pytest.raises(ValidationError, match="style_consistency_passed"):
            VisualOutput(
                assets=[asset],
                avg_clip_similarity=0.8499999999,
                style_consistency_passed=True,
                trace=_trace(),
            )

    def test_visual_output_multiple_assets(self) -> None:
        """VisualOutput accepts more than one asset; avg_clip_similarity is
        the caller-supplied average."""
        a1 = _make_asset(clip_similarity=0.80)
        a2 = _make_asset(clip_similarity=0.90)
        avg = (a1.clip_similarity + a2.clip_similarity) / 2
        vo = VisualOutput(
            assets=[a1, a2],
            avg_clip_similarity=avg,
            style_consistency_passed=True,
            trace=_trace(),
        )
        assert len(vo.assets) == 2
        assert vo.avg_clip_similarity == pytest.approx(0.85)

    def test_json_roundtrip(self) -> None:
        asset = _make_asset(clip_similarity=0.92)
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

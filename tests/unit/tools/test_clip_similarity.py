"""CLIP style-consistency gate tests (TASK-031).

Covers ACs:
    - CLIP threshold 0.85 separates good/bad classes (AT-036)
    - Anti-self-eval rejected by design (ADR-0004 option-d)
    - Gate blocks downstream when CLIP < 0.85 (BR-08)
    - Threshold loaded from config

References:
    - PRD §Evaluation Strategy (CLIP >= 0.85)
    - ADR-0004 (anti-self-eval rejection)
    - BR-08
"""

from __future__ import annotations

from typing import TYPE_CHECKING

import pytest

from pred17ator.models.tools import ClipSimilarityInput
from pred17ator.tools.images.clip_similarity import (
    ClipSimilarityTool,
    StyleConsistencyGate,
    assert_no_generator_self_eval,
)

if TYPE_CHECKING:
    from collections.abc import Awaitable, Callable

# ---------------------------------------------------------------------------
# Scorer helpers (deterministic, injectable)
# ---------------------------------------------------------------------------


def _fixed_scorer(score: float) -> Callable[[str, list[str]], Awaitable[float]]:
    """Return a scorer that always returns ``score``."""

    async def _score(candidate: str, refs: list[str]) -> float:  # noqa: ARG001
        return score

    return _score


# ---------------------------------------------------------------------------
# AC: threshold separates classes
# ---------------------------------------------------------------------------


class TestClipThresholdSeparation:
    """CLIP threshold 0.85 separates good/bad image pairs."""

    @pytest.mark.asyncio
    async def test_good_pair_passes_threshold(self) -> None:
        """A candidate scoring 0.90 (>= 0.85) passes."""
        tool = ClipSimilarityTool(scorer=_fixed_scorer(0.90))
        envelope = await tool(
            _clip_input("good.png", ["ref1.png"]),
            idempotency_key="test",
        )
        assert envelope.ok
        assert envelope.value is not None
        assert envelope.value.passed is True
        assert envelope.value.cosine_avg >= 0.85

    @pytest.mark.asyncio
    async def test_bad_pair_fails_threshold(self) -> None:
        """A candidate scoring 0.70 (< 0.85) fails."""
        tool = ClipSimilarityTool(scorer=_fixed_scorer(0.70))
        envelope = await tool(
            _clip_input("bad.png", ["ref1.png"]),
            idempotency_key="test",
        )
        assert envelope.ok
        assert envelope.value is not None
        assert envelope.value.passed is False
        assert envelope.value.cosine_avg < 0.85

    @pytest.mark.asyncio
    async def test_boundary_at_threshold(self) -> None:
        """Exactly 0.85 passes (>= is inclusive)."""
        tool = ClipSimilarityTool(scorer=_fixed_scorer(0.85))
        envelope = await tool(
            _clip_input("boundary.png", ["ref1.png"]),
            idempotency_key="test",
        )
        assert envelope.value is not None
        assert envelope.value.passed is True

    @pytest.mark.asyncio
    async def test_custom_threshold(self) -> None:
        """A custom threshold (0.80) lets a 0.82 score pass."""
        tool = ClipSimilarityTool(scorer=_fixed_scorer(0.82), threshold=0.80)
        envelope = await tool(
            _clip_input("img.png", ["ref.png"]),
            idempotency_key="test",
        )
        assert envelope.value is not None
        assert envelope.value.passed is True


# ---------------------------------------------------------------------------
# AC: anti-self-eval rejected by design
# ---------------------------------------------------------------------------


class TestAntiSelfEval:
    """ADR-0004 option-d: generator self-evaluation is prohibited."""

    def test_same_model_raises(self) -> None:
        """Generator model == scorer model raises ValueError."""
        with pytest.raises(ValueError, match="self-evaluation prohibited"):
            assert_no_generator_self_eval("grok-4.3", "grok-4.3")

    def test_different_models_pass(self) -> None:
        """Different generator + scorer models are allowed."""
        assert_no_generator_self_eval("grok-4.3", "llava-1.5")  # no raise
        assert_no_generator_self_eval("grok-4.3", "clip-vit-base")  # no raise

    def test_case_insensitive(self) -> None:
        """Model comparison is case-insensitive."""
        with pytest.raises(ValueError):
            assert_no_generator_self_eval("GROK-4.3", "grok-4.3")


# ---------------------------------------------------------------------------
# AC: gate blocks downstream when CLIP < 0.85
# ---------------------------------------------------------------------------


class TestStyleConsistencyGate:
    """The gate blocks assets below the threshold (BR-08)."""

    @pytest.mark.asyncio
    async def test_gate_passes_good_asset(self) -> None:
        clip = ClipSimilarityTool(scorer=_fixed_scorer(0.92))
        gate = StyleConsistencyGate(clip)
        passed, score, _, _ = await gate.evaluate("img.png", ["ref.png"])
        assert passed is True
        assert score == pytest.approx(0.92)

    @pytest.mark.asyncio
    async def test_gate_blocks_bad_asset(self) -> None:
        clip = ClipSimilarityTool(scorer=_fixed_scorer(0.70))
        gate = StyleConsistencyGate(clip)
        passed, score, _, _ = await gate.evaluate("img.png", ["ref.png"])
        assert passed is False
        assert score < 0.85

    @pytest.mark.asyncio
    async def test_vlm_disagreement_flag(self) -> None:
        """AC-03.2: VLM disagrees > 0.15 with CLIP -> flag for review."""
        clip = ClipSimilarityTool(scorer=_fixed_scorer(0.90))
        gate = StyleConsistencyGate(
            clip,
            vlm_scorer=_fixed_scorer(0.60),  # |0.90 - 0.60| = 0.30 > 0.15
        )
        passed, _clip, vlm_score, disagreement = await gate.evaluate("img.png", ["ref.png"])
        assert passed is True  # CLIP passes
        assert disagreement is True  # VLM disagrees
        assert vlm_score == pytest.approx(0.60)

    @pytest.mark.asyncio
    async def test_vlm_no_disagreement(self) -> None:
        """VLM agrees with CLIP -> no flag."""
        clip = ClipSimilarityTool(scorer=_fixed_scorer(0.90))
        gate = StyleConsistencyGate(
            clip,
            vlm_scorer=_fixed_scorer(0.88),  # |0.90 - 0.88| = 0.02 < 0.15
        )
        _passed, _clip, _vlm, disagreement = await gate.evaluate("img.png", ["ref.png"])
        assert disagreement is False

    @pytest.mark.asyncio
    async def test_no_vlm_scorer_skips_secondary(self) -> None:
        """Without a VLM scorer, the secondary check is skipped."""
        clip = ClipSimilarityTool(scorer=_fixed_scorer(0.90))
        gate = StyleConsistencyGate(clip, vlm_scorer=None)
        _, _, vlm_score, disagreement = await gate.evaluate("img.png", ["ref.png"])
        assert vlm_score is None
        assert disagreement is False


# ---------------------------------------------------------------------------
# AC: threshold loaded from config
# ---------------------------------------------------------------------------


class TestThresholdFromConfig:
    """The threshold is loadable from config/thresholds.yaml (visual.clip_min)."""

    def test_config_threshold_is_085(self) -> None:
        """config/thresholds.yaml has visual.clip_min = 0.85 (ground truth)."""
        from pred17ator.config.loader import get_config

        config = get_config("thresholds")
        assert hasattr(config, "visual")
        assert config.visual.clip_min == pytest.approx(0.85)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _clip_input(candidate: str, refs: list[str]) -> ClipSimilarityInput:
    return ClipSimilarityInput(candidate_uri=candidate, reference_uris=refs)

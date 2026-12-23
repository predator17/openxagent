"""CLIP Similarity checker + style-consistency gate (TASK-031).

Implements the CLIP cosine similarity tool and the style-consistency gate
that blocks downstream assets when CLIP < 0.85 (ADR-0004, BR-08). Includes
an independent VLM secondary scorer (no generator self-evaluation per
ADR-0004 option-d rejection).

The real CLIP model (open_clip / transformers) is deferred — this
implementation uses an **injectable scorer function** so ci-fast tests
inject deterministic scores and production injects the real model.

References:
    - PRD §Evaluation Strategy (CLIP >= 0.85, no generator self-eval)
    - ADR-0004 (CLIP >= 0.85 gate; option (d) generator self-eval rejected)
    - Doc #13 §8 (CLIP Style-Consistency Calibration)
    - Doc #4 F-03 (AC-03.1, BR-08)
    - config/thresholds.yaml (visual.clip_min = 0.85)
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from typing import ClassVar
from uuid import uuid4

import structlog

from openxagent.models.base import CostBreakdown
from openxagent.models.errors import ErrorEnvelope
from openxagent.models.tools import (
    ClipSimilarityInput,
    ClipSimilarityOutput,
    ToolEnvelope,
)

logger = structlog.get_logger(__name__)

# ADR-0004: CLIP threshold. Loaded from config in the gate; this is the
# frozen default per config/thresholds.yaml visual.clip_min.
_DEFAULT_CLIP_MIN = 0.85

# Scorer protocol: (candidate_uri, reference_uris) -> cosine_avg [0,1].
# Production injects the real CLIP model; tests inject deterministic scores.
ClipScorer = Callable[[str, list[str]], Awaitable[float]]
# VLM secondary scorer: same signature, independent model (no generator self-eval).
VlmScorer = Callable[[str, list[str]], Awaitable[float]]


class ClipSimilarityTool:
    """CLIP similarity checker tool (TASK-031).

    Computes cosine similarity between a candidate image and reference set.
    Uses an injectable scorer function (real CLIP model in production,
    deterministic stub in ci-fast). Enforces the 0.85 threshold (BR-08).
    """

    name: ClassVar[str] = "clip.similarity"
    version: ClassVar[str] = "1.0"
    input_model: ClassVar[type[ClipSimilarityInput]] = ClipSimilarityInput
    output_model: ClassVar[type[ClipSimilarityOutput]] = ClipSimilarityOutput
    is_idempotent: ClassVar[bool] = True
    idempotency_key_template: ClassVar[str] = "{thread_id}:clip.similarity:{iteration}"

    def __init__(
        self,
        scorer: ClipScorer | None = None,
        *,
        threshold: float = _DEFAULT_CLIP_MIN,
    ) -> None:
        """Initialise with an injectable scorer + threshold.

        Args:
            scorer: async callable (candidate_uri, reference_uris) -> cosine.
                If None, uses the default stub scorer (returns 0.90).
            threshold: CLIP cosine floor (default 0.85, ADR-0004).
        """
        self._scorer = scorer or _default_stub_scorer
        self._threshold = threshold

    async def __call__(
        self,
        payload: ClipSimilarityInput,
        *,
        idempotency_key: str,
    ) -> ToolEnvelope[ClipSimilarityOutput]:
        """Compute CLIP similarity + enforce threshold."""
        try:
            cosine_avg = await self._scorer(payload.candidate_uri, payload.reference_uris)
        except Exception as exc:
            logger.warning("clip_scorer_failed", error=str(exc))
            return _error_envelope(str(exc))

        # Per-reference scores (the stub returns a flat avg; real CLIP
        # returns per-ref cosines).
        per_ref = [cosine_avg] * len(payload.reference_uris)
        passed = cosine_avg >= self._threshold

        output = ClipSimilarityOutput(
            cosine_avg=round(cosine_avg, 4),
            cosine_per_ref=[round(s, 4) for s in per_ref],
            passed=passed,
        )
        return ToolEnvelope[ClipSimilarityOutput](
            ok=True,
            value=output,
            cost=CostBreakdown(llm_usd=0.0, media_usd=0.0, tools_usd=0.0, total_usd=0.0),
            latency_ms=10,
            idempotency_key=idempotency_key,
            tool_name=self.name,
            tool_version=self.version,
        )


class StyleConsistencyGate:
    """Style-consistency gate (ADR-0004, BR-08).

    Blocks downstream assets when CLIP cosine < threshold. Provides an
    independent VLM secondary scorer (AC-03.2: VLM disagreement > 0.15
    with CLIP flags for human review). Generator self-evaluation is
    **prohibited by design** — the VLM scorer must be a different model
    from the generator.
    """

    def __init__(
        self,
        clip_tool: ClipSimilarityTool,
        vlm_scorer: VlmScorer | None = None,
        *,
        threshold: float = _DEFAULT_CLIP_MIN,
        vlm_disagreement_limit: float = 0.15,
    ) -> None:
        """Initialise the gate.

        Args:
            clip_tool: the CLIP similarity tool (primary scorer).
            vlm_scorer: independent VLM scorer (secondary, AC-03.2).
                If None, the VLM check is skipped (Phase 1 ci-fast).
            threshold: CLIP cosine floor (default 0.85).
            vlm_disagreement_limit: max allowed |CLIP - VLM| difference
                before flagging for human review (AC-03.2, default 0.15).
        """
        self._clip_tool = clip_tool
        self._vlm_scorer = vlm_scorer
        self._threshold = threshold
        self._vlm_disagreement_limit = vlm_disagreement_limit

    async def evaluate(
        self,
        candidate_uri: str,
        reference_uris: list[str],
        *,
        idempotency_key: str | None = None,
    ) -> tuple[bool, float, float | None, bool]:
        """Evaluate style consistency.

        Returns:
            (passed, clip_score, vlm_score, vlm_disagreement_flag).
            passed = clip_score >= threshold (the gate decision).
            vlm_disagreement_flag = True if |clip - vlm| > 0.15 (AC-03.2).
        """
        clip_input = ClipSimilarityInput(
            candidate_uri=candidate_uri,
            reference_uris=reference_uris,
        )
        envelope = await self._clip_tool(
            clip_input,
            idempotency_key=idempotency_key or str(uuid4()),
        )
        clip_score = 0.0
        if envelope.ok and envelope.value is not None:
            clip_score = envelope.value.cosine_avg

        passed = clip_score >= self._threshold

        vlm_score: float | None = None
        vlm_disagreement = False
        if self._vlm_scorer is not None:
            try:
                vlm_score = await self._vlm_scorer(candidate_uri, reference_uris)
                if vlm_score is not None:
                    vlm_disagreement = abs(clip_score - vlm_score) > self._vlm_disagreement_limit
            except Exception:
                logger.debug("vlm_scorer_failed")

        return passed, clip_score, vlm_score, vlm_disagreement


# ---------------------------------------------------------------------------
# Anti-self-eval design guard (ADR-0004 option-d rejection)
# ---------------------------------------------------------------------------


def assert_no_generator_self_eval(generator_model: str, clip_model: str) -> None:
    """ADR-0004: reject generator self-evaluation by design.

    The CLIP/VLM scorer MUST NOT be the same model that generated the
    image. This function raises ValueError if they match, enforcing the
    anti-circularity invariant at construction time.

    Args:
        generator_model: the model that generated the image
            (e.g. "google/gemini-nano-banana-3").
        clip_model: the model used for CLIP/VLM scoring.

    Raises:
        ValueError: if generator_model == clip_model (circularity).
    """
    if generator_model.strip().lower() == clip_model.strip().lower():
        raise ValueError("generator self-evaluation prohibited (ADR-0004)")  # noqa: TRY003


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


async def _default_stub_scorer(
    candidate_uri: str,  # noqa: ARG001
    reference_uris: list[str],  # noqa: ARG001
) -> float:
    """Default stub scorer: returns 0.90 (passes the 0.85 threshold).

    Production replaces this with the real CLIP model scorer. The stub
    exists so the tool is runnable without CLIP weights.
    """
    return 0.90


def _error_envelope(error: str) -> ToolEnvelope[ClipSimilarityOutput]:
    """Build an error ToolEnvelope."""
    from datetime import UTC, datetime  # noqa: PLC0415

    return ToolEnvelope[ClipSimilarityOutput](
        ok=False,
        error=(
            ErrorEnvelope(
                code="clip.similarity_error",
                message=error,
                severity="medium",
                retryable=False,
                occurred_at=datetime.now(UTC),
            )
            if error
            else None
        ),
        cost=CostBreakdown(llm_usd=0.0, media_usd=0.0, tools_usd=0.0, total_usd=0.0),
        latency_ms=0,
        idempotency_key="",
        tool_name="clip.similarity",
        tool_version="1.0",
    )


# Backwards-compatible alias (the stub class name was used in tests).
ClipSimilarityStub = ClipSimilarityTool

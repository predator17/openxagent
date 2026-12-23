"""Pydantic schemas for the Critic calibration golden dataset.

Implements ``GoldenQualityItem`` + ``RubricHuman`` per Doc #13 Appendix B,
with the **PRD/implemented rubric dimension names** (directive #1: PRD is
ground truth). Doc #13 App. B's older names (accuracy/depth/originality/
style_fit) are superseded by the ADR-0017 frozen dimensions — see the
dimension-mapping note below.

References:
    - PRD §Quality Critic Rubric (ground truth — the 7 frozen dimensions)
    - HLD §13.1 (same table)
    - ADR-0017 (frozen weights 25/20/20/15/10/5/5)
    - Doc #13 §5.1 GS-Q, Appendix B (schema shape, superseded names)
    - `src/pred17ator/models/critic.py` `_FROZEN_WEIGHTS` (implemented names)
"""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field

# ---------------------------------------------------------------------------
# Dimension-name reconciliation (DRIFT-1, TASK-029)
# ---------------------------------------------------------------------------
# Doc #13 Appendix B RubricHuman used: {accuracy, depth, clarity, engagement,
# originality, style_fit, visual_synergy}. These predate the ADR-0017 rubric
# freeze and do NOT match the implemented CriticOutput dimensions. Per
# directive #1 (PRD = ground truth), this schema uses the PRD/implemented
# names. Mapping (Doc #13 old → PRD/implemented):
#
#   accuracy          → factual_accuracy
#   depth             → emotional_resonance     (closest semantic match)
#   clarity           → clarity_readability
#   engagement        → engagement_potential
#   originality       → trend_mood_alignment     (closest semantic match)
#   style_fit         → platform_optimization
#   visual_synergy    → visual_synergy           (unchanged)
#
# Real human-labelled data (when it arrives) must use the PRD names.


class RubricHuman(BaseModel):
    """Human rubric scores for a single golden item (0-100 per dimension).

    Uses the PRD/implemented 7 dimensions (ADR-0017 frozen set).
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    engagement_potential: float = Field(ge=0.0, le=100.0)
    clarity_readability: float = Field(ge=0.0, le=100.0)
    emotional_resonance: float = Field(ge=0.0, le=100.0)
    trend_mood_alignment: float = Field(ge=0.0, le=100.0)
    factual_accuracy: float = Field(ge=0.0, le=100.0)
    platform_optimization: float = Field(ge=0.0, le=100.0)
    visual_synergy: float = Field(ge=0.0, le=100.0)
    overall: float = Field(ge=0.0, le=100.0)


class GoldenQualityItem(BaseModel):
    """One human-labelled piece in the Critic calibration golden dataset.

    The Critic sees ONLY ``raw_text_redacted`` — never ``rubric_human``
    (TASK-029 anti-leakage requirement; Doc #13 §5.5).
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    id: str
    locale: str
    platform: str
    topic: str
    raw_text_redacted: str
    rubric_human: RubricHuman
    raters: list[str]
    krippendorff_alpha: float
    notes: str | None = None


class GoldenDataset(BaseModel):
    """The full golden dataset file wrapper (Doc #13 §5.2 semver versioning)."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    schema_version: str = Field(
        description="SemVer: MAJOR=label-schema change, MINOR=add/remove, PATCH=label fix."
    )
    items: list[GoldenQualityItem]

"""Pydantic config models for YAML validation (R-CFG-02).

All models inherit ``extra="forbid"`` and ``frozen=True`` from
:class:`pred17ator.models.base.StrictModel`.

References:
    - PRD Configuration Versioning
    - Doc #6 sections 16, 18
    - BR-05, BR-18, BR-19
"""

from __future__ import annotations

from typing import Literal

from pydantic import Field

from pred17ator.models.base import StrictModel

# ---------------------------------------------------------------------------
# default.yaml models
# ---------------------------------------------------------------------------


class CycleBoundsConfig(StrictModel):
    """Cycle-bound limits per Doc #7 §12.2 (authoritative frozen keys)."""

    editor_critic: int
    researcher: int
    human_editor: int
    safety: int


class ThresholdsConfig(StrictModel):
    """Quality thresholds for CLIP, Spearman, Safety precision/recall."""

    clip_min: float
    critic_spearman_min: float
    safety_precision_min: float
    safety_recall_min: float


class CostConfig(StrictModel):
    """Cost control thresholds."""

    per_run_cap_usd: float
    warn_pct: float
    expected_per_run_min_usd: float
    expected_per_run_max_usd: float


class HumanCheckpointConfig(StrictModel):
    """Human checkpoint escalation configuration."""

    escalation_minutes: list[int]
    channels: list[str]
    notification_sla_seconds: int = 30


class DefaultConfig(StrictModel):
    """Aggregated default runtime configuration (``config/default.yaml``)."""

    cycle_bounds: CycleBoundsConfig
    thresholds: ThresholdsConfig
    cost: CostConfig
    human_checkpoint: HumanCheckpointConfig
    llm_fallback_chain: list[str]


# ---------------------------------------------------------------------------
# routing-v*.yaml models
# ---------------------------------------------------------------------------


class RoutingRule(StrictModel):
    """A single deterministic routing rule for the Supervisor."""

    condition: str
    next_node: str
    priority: int
    description: str


class RoutingConfig(StrictModel):
    """Supervisor routing rules configuration."""

    rules: list[RoutingRule]
    default_node: str


# ---------------------------------------------------------------------------
# thresholds.yaml models
# ---------------------------------------------------------------------------


class VisualThresholdsConfig(StrictModel):
    """Image-visual quality thresholds."""

    clip_min: float
    aesthetic_score_min: float
    max_generation_attempts: int


class CriticThresholdsConfig(StrictModel):
    """Critic evaluation thresholds."""

    spearman_min: float
    min_coherence_score: float
    min_factual_accuracy: float


class SafetyThresholdsConfig(StrictModel):
    """Safety evaluation thresholds."""

    precision_min: float
    recall_min: float
    injection_confidence: float
    pii_detection_threshold: float


class WriterThresholdsConfig(StrictModel):
    """Writer quality thresholds."""

    min_readability_score: float
    max_repetition_ratio: float
    min_word_count: int
    max_word_count: int


class TopicSelectorThresholdsConfig(StrictModel):
    """Topic Selector ranking weights."""

    weight_virality: float
    weight_mood_alignment: float
    weight_novelty: float
    default_novelty: float
    num_proposals: int


class FullThresholdsConfig(StrictModel):
    """Quality thresholds for all evaluation stages (``config/thresholds.yaml``)."""

    visual: VisualThresholdsConfig
    critic: CriticThresholdsConfig
    safety: SafetyThresholdsConfig
    writer: WriterThresholdsConfig
    topic_selector: TopicSelectorThresholdsConfig


# ---------------------------------------------------------------------------
# models.yaml models
# ---------------------------------------------------------------------------


class ModelRoutingEntry(StrictModel):
    """Per-agent model routing entry."""

    model: str
    temperature: float
    max_tokens: int
    timeout_seconds: int
    fallback_chain: list[str] = Field(default_factory=list)


class ModelsConfig(StrictModel):
    """Per-agent model routing configuration (``config/models.yaml``)."""

    defaults: ModelRoutingEntry
    agents: dict[str, ModelRoutingEntry]


# ---------------------------------------------------------------------------
# visual-providers.yaml models
# ---------------------------------------------------------------------------


class VisualProviderEntry(StrictModel):
    """A single image/video generation provider entry."""

    id: str
    label: str
    model: str
    kind: Literal["image", "video"]
    api_type: str
    default: bool = False


class VisualProvidersConfig(StrictModel):
    """Configured visual/video providers (``config/visual-providers.yaml``)."""

    version: str
    providers: list[VisualProviderEntry]


# ---------------------------------------------------------------------------
# checkpointer configuration (ADR-0008)
# ---------------------------------------------------------------------------


class CheckpointerConfig(StrictModel):
    """Persistent checkpoint backend selection."""

    backend: Literal["sqlite", "postgres"] = "sqlite"
    sqlite_path: str = "checkpoints.sqlite"
    postgres_dsn: str | None = None


# ---------------------------------------------------------------------------
# Type alias for any config model
# ---------------------------------------------------------------------------

AnyConfigModel = (
    DefaultConfig | RoutingConfig | FullThresholdsConfig | ModelsConfig | VisualProvidersConfig
)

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

from pred17ator.models.base import StrictModel

# ---------------------------------------------------------------------------
# default.yaml models
# ---------------------------------------------------------------------------


class CycleBoundsConfig(StrictModel):
    """Cycle-bound limits per Doc #7 §12.2 (authoritative frozen keys).

    Keys mirror the runtime ``IterationKey`` Literal (``editor_critic,
    researcher, human_editor, safety``) and the limits in
    ``config/cycle-policy-v1.0.yaml``.

    References:
        - Doc #7 §12.2 (authoritative — overrides Doc #6 §18.1)
        - PRD §Cycle Bounds
    """

    editor_critic: int
    researcher: int
    human_editor: int
    safety: int


class ThresholdsConfig(StrictModel):
    """Quality thresholds for CLIP, Spearman, Safety precision/recall.

    References:
        - Doc #6 section 18.1
        - PRD NFRs
    """

    clip_min: float
    critic_spearman_min: float
    safety_precision_min: float
    safety_recall_min: float


class CostConfig(StrictModel):
    """Cost control thresholds.

    References:
        - Doc #6 section 18.1
        - BR-18 ($20 cap)
    """

    per_run_cap_usd: float
    warn_pct: float
    expected_per_run_min_usd: float
    expected_per_run_max_usd: float


class HumanCheckpointConfig(StrictModel):
    """Human checkpoint escalation configuration.

    References:
        - Doc #6 section 18.1
        - PRD High-Level Architecture
        - Doc #4 F-08 (BR-01, BR-13)
    """

    escalation_minutes: list[int]
    channels: list[str]
    wechat_always_requires_approval: bool = True
    notification_sla_seconds: int = 30


class DefaultConfig(StrictModel):
    """Aggregated default runtime configuration.

    Validates the full structure of ``config/default.yaml``.

    References:
        - Doc #6 section 18.1
    """

    cycle_bounds: CycleBoundsConfig
    thresholds: ThresholdsConfig
    cost: CostConfig
    human_checkpoint: HumanCheckpointConfig
    llm_fallback_chain: list[str]


# ---------------------------------------------------------------------------
# routing-v*.yaml models
# ---------------------------------------------------------------------------


class RoutingRule(StrictModel):
    """A single deterministic routing rule for the Supervisor.

    References:
        - Doc #4 FR-12.1
    """

    condition: str
    next_node: str
    priority: int
    description: str


class RoutingConfig(StrictModel):
    """Supervisor routing rules configuration.

    References:
        - Doc #4 FR-12.1
        - PRD Supervisor Design
    """

    rules: list[RoutingRule]
    default_node: str


# ---------------------------------------------------------------------------
# thresholds.yaml models
# ---------------------------------------------------------------------------


class VisualThresholdsConfig(StrictModel):
    """Image-visual quality thresholds.

    References:
        - PRD Evaluation
        - PRD NFRs
    """

    clip_min: float
    aesthetic_score_min: float
    max_generation_attempts: int


class CriticThresholdsConfig(StrictModel):
    """Critic evaluation thresholds.

    References:
        - PRD Evaluation
    """

    spearman_min: float
    min_coherence_score: float
    min_factual_accuracy: float


class SafetyThresholdsConfig(StrictModel):
    """Safety evaluation thresholds.

    References:
        - PRD NFRs
    """

    precision_min: float
    recall_min: float
    injection_confidence: float
    pii_detection_threshold: float


class WriterThresholdsConfig(StrictModel):
    """Writer quality thresholds.

    References:
        - PRD NFRs
    """

    min_readability_score: float
    max_repetition_ratio: float
    min_word_count: int
    max_word_count: int


class TopicSelectorThresholdsConfig(StrictModel):
    """Topic Selector ranking weights.

    References:
        - Doc #4 FR-01.4
        - PRD US-01
    """

    weight_virality: float
    weight_mood_alignment: float
    weight_novelty: float
    default_novelty: float
    num_proposals: int


class FullThresholdsConfig(StrictModel):
    """Quality thresholds for all evaluation stages.

    Validates the full structure of ``config/thresholds.yaml``.

    References:
        - Doc #6 section 18.1
        - PRD NFRs
    """

    visual: VisualThresholdsConfig
    critic: CriticThresholdsConfig
    safety: SafetyThresholdsConfig
    writer: WriterThresholdsConfig
    topic_selector: TopicSelectorThresholdsConfig


# ---------------------------------------------------------------------------
# models.yaml models
# ---------------------------------------------------------------------------


class ModelRoutingEntry(StrictModel):
    """Per-agent model routing entry.

    References:
        - Doc #8 section 15
        - ADR-0009 (fallback chain)
    """

    model: str
    temperature: float
    max_tokens: int
    timeout_seconds: int
    fallback_chain: list[str] = []  # noqa: RUF012


class ModelsConfig(StrictModel):
    """Per-agent model routing configuration.

    Validates the full structure of ``config/models.yaml``.

    References:
        - Doc #8 section 15
        - PRD Tech Stack
    """

    defaults: ModelRoutingEntry
    agents: dict[str, ModelRoutingEntry]


# ---------------------------------------------------------------------------
# safety-cn-v*.yaml models
# ---------------------------------------------------------------------------


class SafetyCnKeywordConfig(StrictModel):
    """Keyword detection thresholds for China/WeChat safety.

    References:
        - Doc #4 AC-09.4
    """

    match_threshold: float
    max_false_positive_rate: float


class SafetyCnSentimentConfig(StrictModel):
    """Sentiment guardrails for China/WeChat safety.

    References:
        - Doc #4 AC-09.4
    """

    max_negative_score: float
    require_neutral_or_positive: bool


class SafetyCnComplianceConfig(StrictModel):
    """Regulatory compliance for China/WeChat safety.

    References:
        - PRD AC-09.4
    """

    require_real_name_attribution: bool
    max_content_length_chars: int
    require_source_citation: bool


class SafetyCnConfig(StrictModel):
    """WeChat/China-specific safety thresholds.

    Validates the full structure of
    ``config/safety-cn-v1.0.yaml``.

    References:
        - Doc #4 AC-09.4
    """

    blocked_categories: list[str]
    keyword_detection: SafetyCnKeywordConfig
    sentiment: SafetyCnSentimentConfig
    compliance: SafetyCnComplianceConfig


# ---------------------------------------------------------------------------
# checkpointer configuration (TASK-027, ADR-0008)
# ---------------------------------------------------------------------------


class CheckpointerConfig(StrictModel):
    """Persistent checkpoint backend selection.

    MVP uses the sqlite backend (``SqliteSaver``); production migrates to
    Postgres (``AsyncPostgresSaver``, TASK-044). Both implement
    ``BaseCheckpointSaver``, so the switch is config-only (ADR-0008).

    References:
        - ADR-0008 (SqliteSaver MVP -> Postgres prod)
        - ADR-0029 / ADR-0034 (langgraph + langgraph-checkpoint-sqlite pins)
        - HLD §16.2 (SqliteSaver checkpoints for resume tests)
    """

    backend: Literal["sqlite", "postgres"] = "sqlite"
    sqlite_path: str = "checkpoints.sqlite"
    # Postgres connection string; used only when backend == "postgres"
    # (Phase 2 / TASK-044). Optional in Phase 1.
    postgres_dsn: str | None = None


# ---------------------------------------------------------------------------
# Type alias for any config model
# ---------------------------------------------------------------------------

AnyConfigModel = (
    DefaultConfig | RoutingConfig | FullThresholdsConfig | ModelsConfig | SafetyCnConfig
)

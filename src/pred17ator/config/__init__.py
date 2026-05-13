"""Config loader -- reads versioned YAML files into typed Pydantic models.

Implements the semver-based config resolution algorithm and CHANGELOG
validation gate (BR-19).  All config models use ``extra="forbid"``
(R-CFG-02) and ``frozen=True`` (immutability after load).

References:
    - PRD Configuration Versioning
    - Doc #6 sections 16, 18
    - BR-05, BR-19
    - ADR-0016
"""

from pred17ator.config.exceptions import (
    ConfigNotFoundError,
    ConfigValidationError,
    InvalidSemverError,
)
from pred17ator.config.loader import (
    ConfigLoader,
    get_config,
    validate_changelog,
)
from pred17ator.config.models import (
    AnyConfigModel,
    CostConfig,
    CriticThresholdsConfig,
    CycleBoundsConfig,
    DefaultConfig,
    FullThresholdsConfig,
    HumanCheckpointConfig,
    ModelRoutingEntry,
    ModelsConfig,
    RoutingConfig,
    RoutingRule,
    SafetyCnComplianceConfig,
    SafetyCnConfig,
    SafetyCnKeywordConfig,
    SafetyCnSentimentConfig,
    SafetyThresholdsConfig,
    ThresholdsConfig,
    TopicSelectorThresholdsConfig,
    VisualThresholdsConfig,
    WriterThresholdsConfig,
)

__all__ = [
    # Config models
    "AnyConfigModel",
    # Loader class
    "ConfigLoader",
    # Exceptions
    "ConfigNotFoundError",
    "ConfigValidationError",
    "CostConfig",
    "CriticThresholdsConfig",
    "CycleBoundsConfig",
    "DefaultConfig",
    "FullThresholdsConfig",
    "HumanCheckpointConfig",
    "InvalidSemverError",
    "ModelRoutingEntry",
    "ModelsConfig",
    "RoutingConfig",
    "RoutingRule",
    "SafetyCnComplianceConfig",
    "SafetyCnConfig",
    "SafetyCnKeywordConfig",
    "SafetyCnSentimentConfig",
    "SafetyThresholdsConfig",
    "ThresholdsConfig",
    "TopicSelectorThresholdsConfig",
    "VisualThresholdsConfig",
    "WriterThresholdsConfig",
    # Convenience functions
    "get_config",
    "validate_changelog",
]

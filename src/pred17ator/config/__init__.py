"""Config loader -- reads versioned YAML files into typed Pydantic models.

Implements the semver-based config resolution algorithm and CHANGELOG
validation gate (BR-19).  All config models use ``extra="forbid"``
(R-CFG-02) and ``frozen=True`` (immutability after load).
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
    CheckpointerConfig,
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
    SafetyThresholdsConfig,
    ThresholdsConfig,
    TopicSelectorThresholdsConfig,
    VisualProviderEntry,
    VisualProvidersConfig,
    VisualThresholdsConfig,
    WriterThresholdsConfig,
)

__all__ = [
    "AnyConfigModel",
    "CheckpointerConfig",
    "ConfigLoader",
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
    "SafetyThresholdsConfig",
    "ThresholdsConfig",
    "TopicSelectorThresholdsConfig",
    "VisualProviderEntry",
    "VisualProvidersConfig",
    "VisualThresholdsConfig",
    "WriterThresholdsConfig",
    "get_config",
    "validate_changelog",
]

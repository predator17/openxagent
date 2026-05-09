"""Custom exceptions for config loading and validation.

Defines the exception hierarchy used by the config loader for
structured error handling.

References:
    - PRD Configuration Versioning
    - Doc #6 sections 16, 18
    - BR-05, BR-19
"""


class ConfigNotFoundError(Exception):
    """No config file matches the requested name (and version).

    References:
        - PRD Configuration Versioning
        - Doc #6 section 18
    """


class ConfigValidationError(Exception):
    """YAML content fails Pydantic schema validation.

    References:
        - R-CFG-02 (extra="forbid")
        - Doc #6 section 18
    """


class InvalidSemverError(Exception):
    """Filename contains an invalid semver component.

    Only ``v<major>.<minor>`` format is accepted (ADR-0016).
    """

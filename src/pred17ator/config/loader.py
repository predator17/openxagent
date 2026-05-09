"""Config loader -- reads versioned YAML files into typed models.

Implements the semver-based config resolution algorithm and CHANGELOG
validation gate (BR-19).  All config models use ``extra="forbid"``
(R-CFG-02) and ``frozen=True`` (immutability after load).

References:
    - PRD Configuration Versioning
    - Doc #6 sections 16, 18
    - BR-05, BR-19
    - ADR-0016
"""

from __future__ import annotations

from pathlib import Path
import re

from pydantic import ValidationError
import yaml

from pred17ator.config.exceptions import (
    ConfigNotFoundError,
    ConfigValidationError,
    InvalidSemverError,
)
from pred17ator.config.models import (
    AnyConfigModel,
    DefaultConfig,
    FullThresholdsConfig,
    ModelsConfig,
    RoutingConfig,
    SafetyCnConfig,
)

# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

_CONFIG_DIR: Path = Path(__file__).resolve().parent.parent.parent.parent / "config"

_SEMVER_PATTERN: re.Pattern[str] = re.compile(
    r"^-v(\d+)\.(\d+)$",
)

_SEMVER_FILENAME_PATTERN: re.Pattern[str] = re.compile(
    r"^(.+)-v(\d+)\.(\d+)\.yaml$",
)

# Pattern to detect files that *look* like versioned configs
# but have invalid semver (e.g. routing-vX.Y.yaml).
_INVALID_SEMVER_FILENAME_PATTERN: re.Pattern[str] = re.compile(
    r"^(.+)-v(.+)\.yaml$",
)

_INVALID_SEMVER_MSG = (
    "Invalid semver suffix '{suffix}'. "
    "Expected format: -v<major>.<minor> (e.g. -v1.0). "
    "Pre-release tags and build metadata are not supported."
)

_CONFIG_NOT_FOUND_MSG = "No config file found for '{name}' in {config_dir}"

_CONFIG_VERSION_NOT_FOUND_MSG = (
    "No config file found for '{name}' version '{version}' in {config_dir}"
)

_UNKNOWN_DOMAIN_MSG = (
    "Unknown config domain '{name}'. "
    "Expected one of: 'default', 'routing', 'thresholds', "
    "'models', 'safety-cn'."
)

_YAML_PARSE_ERROR_MSG = "Failed to parse YAML in {path}: {exc}"

_YAML_NOT_MAPPING_MSG = "{path} is not a YAML mapping (got {type_name})."

_VALIDATION_FAILED_MSG = "Validation failed for config '{name}': {exc}"


# ---------------------------------------------------------------------------
# Semver helpers
# ---------------------------------------------------------------------------


def _parse_semver_suffix(suffix: str) -> tuple[int, int]:
    """Parse ``-v<major>.<minor>`` suffix from a filename stem.

    Args:
        suffix: The suffix portion (e.g. ``-v1.0``).

    Returns:
        Tuple of ``(major, minor)`` as integers.

    Raises:
        InvalidSemverError: If the suffix does not match
            ``-v<major>.<minor>``.
    """
    match = _SEMVER_PATTERN.match(suffix)
    if not match:
        raise InvalidSemverError(
            _INVALID_SEMVER_MSG.format(suffix=suffix),
        )
    return int(match.group(1)), int(match.group(2))


def _resolve_highest_version(
    files: list[Path],
    name: str,
) -> Path | None:
    """Find the highest semver version for *name* among *files*.

    Args:
        files: All YAML files in the config directory.
        name: Config domain name (e.g. ``"routing"``).

    Returns:
        Path to the file with the highest semver, or ``None``.
    """
    candidates: list[tuple[int, int, Path]] = []
    for f in files:
        match = _SEMVER_FILENAME_PATTERN.match(f.name)
        if match and match.group(1) == name:
            major = int(match.group(2))
            minor = int(match.group(3))
            candidates.append((major, minor, f))

    if not candidates:
        return None

    # Sort by (major, minor) descending, return highest
    candidates.sort(key=lambda t: (t[0], t[1]), reverse=True)
    return candidates[0][2]


# ---------------------------------------------------------------------------
# CHANGELOG validation (BR-19)
# ---------------------------------------------------------------------------

_CHANGELOG_ENTRY_PATTERN: re.Pattern[str] = re.compile(
    r"^\s*##\s*\[([^\]]+)\]",
    re.MULTILINE,
)


def _get_config_file_identifiers(
    config_dir: Path,
) -> list[str]:
    """Extract unique identifiers from all YAML files in config_dir.

    Returns:
        List of identifiers like ``"routing-v1.0"`` or ``"default"``.
    """
    identifiers: list[str] = []
    for f in sorted(config_dir.glob("*.yaml")):
        match = _SEMVER_FILENAME_PATTERN.match(f.name)
        if match:
            ident = f"{match.group(1)}-v{match.group(2)}.{match.group(3)}"
            identifiers.append(ident)
        else:
            identifiers.append(f.stem)
    return identifiers


def _get_changelog_entries(changelog_path: Path) -> set[str]:
    """Parse CHANGELOG-config.md for version entry names.

    Returns:
        Set of entry names found in ``## [name]`` headings.
    """
    if not changelog_path.is_file():
        return set()
    content = changelog_path.read_text(encoding="utf-8")
    return set(_CHANGELOG_ENTRY_PATTERN.findall(content))


# ---------------------------------------------------------------------------
# ConfigLoader
# ---------------------------------------------------------------------------


class ConfigLoader:
    """Loads typed config from a directory of YAML files.

    Supports both versioned configs
    (``<name>-v<major>.<minor>.yaml``) resolved by semver and
    non-versioned configs (``<name>.yaml``) loaded directly.
    All loaded models are frozen Pydantic StrictModel instances
    with ``extra="forbid"`` (R-CFG-02).

    Args:
        config_dir: Path to the directory with YAML config files.

    References:
        - PRD Configuration Versioning
        - Doc #6 sections 16, 18
        - BR-05, BR-19
    """

    def __init__(self, config_dir: Path) -> None:
        """Initialise the loader with the given config directory."""
        self._config_dir = config_dir

    # -- Public API ----------------------------------------------------------

    def get_config(
        self,
        name: str,
        version: str | None = None,
    ) -> AnyConfigModel:
        """Load a config by name, optionally at a specific version.

        Args:
            name: Config domain (e.g. ``"routing"``, ``"default"``).
            version: Semver string (e.g. ``"1.0"``).  ``None`` =
                highest available.

        Returns:
            Frozen Pydantic model validated against the config
            schema.

        Raises:
            ConfigNotFoundError: No config file matches.
            ConfigValidationError: YAML content fails validation.
            InvalidSemverError: Filename has invalid semver.
        """
        path = self._resolve_path(name, version)
        data = self._load_yaml(path)
        return self._validate(name, data)

    def validate_changelog(self) -> list[str]:
        """Verify every config file has a CHANGELOG entry (BR-19).

        Returns:
            List of missing entries.  Empty list means valid.
        """
        changelog_path = self._config_dir / "CHANGELOG-config.md"
        entries = _get_changelog_entries(changelog_path)
        identifiers = _get_config_file_identifiers(
            self._config_dir,
        )
        return [i for i in identifiers if i not in entries]

    # -- Private helpers -----------------------------------------------------

    def _resolve_path(
        self,
        name: str,
        version: str | None,
    ) -> Path:
        """Resolve the YAML file path for the given name/version.

        Resolution algorithm:
            1. If *version* given, look for
               ``<name>-v<version>.yaml``.
            2. If no version, scan for ``<name>-v*.yaml``, pick
               highest.
            3. Fall back to ``<name>.yaml`` (non-versioned).
            4. Raise ``ConfigNotFoundError`` if nothing matches.

        Raises:
            InvalidSemverError: If a versioned-looking filename
                has an invalid semver component.
        """
        yaml_files = list(self._config_dir.glob("*.yaml"))

        # Validate no versioned-looking filenames have invalid semver
        self._check_invalid_semver_files(yaml_files, name)

        if version is not None:
            target = self._config_dir / f"{name}-v{version}.yaml"
            if target.is_file():
                return target
            # Fallback to non-versioned if exact version not found
            fallback = self._config_dir / f"{name}.yaml"
            if fallback.is_file():
                return fallback
            raise ConfigNotFoundError(
                _CONFIG_VERSION_NOT_FOUND_MSG.format(
                    name=name,
                    version=version,
                    config_dir=self._config_dir,
                ),
            )

        # No version specified -- try highest semver first
        highest = _resolve_highest_version(yaml_files, name)
        if highest is not None:
            return highest

        # Fall back to non-versioned
        plain = self._config_dir / f"{name}.yaml"
        if plain.is_file():
            return plain

        raise ConfigNotFoundError(
            _CONFIG_NOT_FOUND_MSG.format(
                name=name,
                config_dir=self._config_dir,
            ),
        )

    @staticmethod
    def _check_invalid_semver_files(
        files: list[Path],
        name: str,
    ) -> None:
        """Scan for versioned-looking filenames with invalid semver.

        Args:
            files: All YAML files in the config directory.
            name: Config domain name to filter by.

        Raises:
            InvalidSemverError: If any file has invalid semver.
        """
        for f in files:
            invalid_match = _INVALID_SEMVER_FILENAME_PATTERN.match(
                f.name,
            )
            if invalid_match and invalid_match.group(1) == name:
                suffix = f"-v{invalid_match.group(2)}"
                # Will raise InvalidSemverError if not valid
                _parse_semver_suffix(suffix)

    def _load_yaml(self, path: Path) -> dict[str, object]:
        """Load and parse a YAML file.

        Args:
            path: Path to the YAML file.

        Returns:
            Parsed YAML data as a dict.

        Raises:
            ConfigValidationError: If the file cannot be parsed.
        """
        try:
            with path.open(encoding="utf-8") as fh:
                data = yaml.safe_load(fh)
        except yaml.YAMLError as exc:
            raise ConfigValidationError(
                _YAML_PARSE_ERROR_MSG.format(
                    path=path,
                    exc=exc,
                ),
            ) from exc

        if not isinstance(data, dict):
            raise ConfigValidationError(
                _YAML_NOT_MAPPING_MSG.format(
                    path=path,
                    type_name=type(data).__name__,
                ),
            )
        return data

    def _validate(
        self,
        name: str,
        data: dict[str, object],
    ) -> AnyConfigModel:
        """Validate raw YAML data against the Pydantic model.

        Args:
            name: Config domain name used to select the model.
            data: Raw parsed YAML data.

        Returns:
            Validated, frozen Pydantic model instance.

        Raises:
            ConfigValidationError: If validation fails.
        """
        model_class = self._get_model_class(name)
        try:
            return model_class.model_validate(data)
        except ValidationError as exc:
            raise ConfigValidationError(
                _VALIDATION_FAILED_MSG.format(
                    name=name,
                    exc=exc,
                ),
            ) from exc

    @staticmethod
    def _get_model_class(name: str) -> type[AnyConfigModel]:
        """Map config domain name to its Pydantic model class."""
        if name == "default":
            return DefaultConfig
        if name == "routing":
            return RoutingConfig
        if name == "thresholds":
            return FullThresholdsConfig
        if name == "models":
            return ModelsConfig
        if name == "safety-cn":
            return SafetyCnConfig
        raise ConfigNotFoundError(
            _UNKNOWN_DOMAIN_MSG.format(name=name),
        )


# ---------------------------------------------------------------------------
# Module-level convenience functions
# ---------------------------------------------------------------------------


def get_config(
    name: str,
    version: str | None = None,
) -> AnyConfigModel:
    """Load a config by name from the project ``config/`` directory.

    Convenience wrapper around :class:`ConfigLoader` using the
    default project config directory.

    Args:
        name: Config domain (e.g. ``"routing"``, ``"default"``).
        version: Semver string (e.g. ``"1.0"``).  ``None`` =
            highest.

    Returns:
        Frozen Pydantic model validated against the config schema.

    Raises:
        ConfigNotFoundError: No config file matches.
        ConfigValidationError: YAML content fails validation.
        InvalidSemverError: Filename has invalid semver.
    """
    loader = ConfigLoader(config_dir=_CONFIG_DIR)
    return loader.get_config(name, version)


def validate_changelog() -> list[str]:
    """Validate CHANGELOG-config.md has entries for all configs.

    Convenience wrapper using the default project config directory.

    Returns:
        List of missing CHANGELOG entries.  Empty = valid.
    """
    loader = ConfigLoader(config_dir=_CONFIG_DIR)
    return loader.validate_changelog()

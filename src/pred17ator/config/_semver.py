"""Semver resolution helpers and CHANGELOG validation for config loading.

Extracted from ``loader.py`` to keep file sizes under the 300-line
Doc #6 limit.

Implements the semver-based config resolution algorithm and CHANGELOG
validation gate (BR-19).

References:
    - PRD Configuration Versioning
    - Doc #6 sections 16, 18
    - BR-05, BR-19
    - ADR-0016
"""

from __future__ import annotations

from pathlib import Path  # noqa: TC003
import re

from pred17ator.config.exceptions import InvalidSemverError

# ---------------------------------------------------------------------------
# Patterns
# ---------------------------------------------------------------------------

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

_CHANGELOG_ENTRY_PATTERN: re.Pattern[str] = re.compile(
    r"^\s*##\s*\[([^\]]+)\]",
    re.MULTILINE,
)

# ---------------------------------------------------------------------------
# Message templates
# ---------------------------------------------------------------------------

_INVALID_SEMVER_MSG = (
    "Invalid semver suffix '{suffix}'. "
    "Expected format: -v<major>.<minor> (e.g. -v1.0). "
    "Pre-release tags and build metadata are not supported."
)

# ---------------------------------------------------------------------------
# Semver helpers
# ---------------------------------------------------------------------------


def parse_semver_suffix(suffix: str) -> tuple[int, int]:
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


def resolve_highest_version(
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


def check_invalid_semver_files(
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
            parse_semver_suffix(suffix)


# ---------------------------------------------------------------------------
# CHANGELOG validation (BR-19)
# ---------------------------------------------------------------------------


def get_config_file_identifiers(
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


def get_changelog_entries(changelog_path: Path) -> set[str]:
    """Parse CHANGELOG-config.md for version entry names.

    Returns:
        Set of entry names found in ``## [name]`` headings.
    """
    if not changelog_path.is_file():
        return set()
    content = changelog_path.read_text(encoding="utf-8")
    return set(_CHANGELOG_ENTRY_PATTERN.findall(content))

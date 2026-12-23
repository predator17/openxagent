"""Package-safe resolution of ``config/`` and ``prompts/`` directories.

Prefers the repository root checkout during editable development and falls back
to wheel-bundled resources under ``openxagent/_bundled/`` when installed as a
wheel outside a git checkout.
"""

from __future__ import annotations

from importlib import resources
from pathlib import Path

_PACKAGE_DIR = Path(__file__).resolve().parent
_REPO_ROOT = _PACKAGE_DIR.parent.parent


def _bundled_path(*parts: str) -> Path:
    """Return the filesystem path of a bundled resource directory inside the package."""
    traversable = resources.files("openxagent").joinpath("_bundled", *parts)
    return Path(str(traversable))


def resolve_config_dir() -> Path:
    """Return the active ``config`` directory (repo checkout or wheel bundle)."""
    repo_cfg = _REPO_ROOT / "config"
    if repo_cfg.is_dir():
        return repo_cfg
    bundled = _bundled_path("config")
    if bundled.is_dir():
        return bundled
    return repo_cfg


def resolve_prompts_dir(version: str = "v1.0") -> Path:
    """Return the active ``prompts/<version>`` directory (repo checkout or wheel bundle)."""
    repo_prompts = _REPO_ROOT / "prompts" / version
    if repo_prompts.is_dir():
        return repo_prompts
    bundled = _bundled_path("prompts", version)
    if bundled.is_dir():
        return bundled
    return repo_prompts

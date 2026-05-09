"""Unit tests for config loader and versioned YAML governance.

Tests cover:
  (a) Loading versioned configs (routing-v1.0.yaml) by name.
  (b) Rejecting non-semver filenames.
  (c) CHANGELOG-config.md validation -- missing entry raises error.
  (d) Selecting highest semver when no version requested.
  (e) Loading non-versioned configs (default.yaml, thresholds.yaml).
  (f) Config immutability after load.
  (g) Extra-key rejection (extra="forbid").
  (h) Missing required keys trigger validation error.

References:
    - PRD Configuration Versioning
    - Doc #6 sections 16, 18
    - BR-05, BR-19
    - ADR-0016
"""

from __future__ import annotations

from pathlib import Path  # noqa: TC003 -- used at runtime in fixtures
import textwrap
from typing import Any

from pydantic import ValidationError as PydanticValidationError
import pytest
import yaml

from pred17ator.config import (
    ConfigLoader,
    ConfigNotFoundError,
    ConfigValidationError,
    DefaultConfig,
    InvalidSemverError,
    RoutingConfig,
    get_config,
    validate_changelog,
)

# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------


@pytest.fixture()
def config_dir(tmp_path: Path) -> Path:
    """Create a temporary config directory with test YAML files."""
    cfg = tmp_path / "config"
    cfg.mkdir()
    return cfg


@pytest.fixture()
def default_yaml(config_dir: Path) -> Path:
    """Write a valid default.yaml to the temp config directory."""
    data: dict[str, Any] = {
        "cycle_bounds": {
            "editor_critic": 3,
            "visual_artist": 2,
            "researcher": 5,
            "writer_safety": 2,
        },
        "thresholds": {
            "clip_min": 0.85,
            "critic_spearman_min": 0.70,
            "safety_precision_min": 0.95,
            "safety_recall_min": 0.95,
        },
        "cost": {
            "per_run_cap_usd": 20.0,
            "warn_pct": 0.80,
            "expected_per_run_min_usd": 6.0,
            "expected_per_run_max_usd": 12.0,
        },
        "human_checkpoint": {
            "escalation_minutes": [30, 60, 120],
            "channels": ["telegram", "discord", "slack", "email"],
        },
        "llm_fallback_chain": [
            "grok-4",
            "claude-opus",
            "zhipu-glm",
            "minimax",
            "deepseek",
        ],
    }
    p = config_dir / "default.yaml"
    p.write_text(yaml.dump(data, default_flow_style=False), encoding="utf-8")
    return p


@pytest.fixture()
def routing_v1_yaml(config_dir: Path) -> Path:
    """Write a valid routing-v1.0.yaml to the temp config directory."""
    data = {
        "rules": [
            {
                "condition": ("has_draft == false and research_complete == true"),
                "next_node": "writer",
                "priority": 10,
                "description": ("Research done, no draft yet -> write"),
            },
        ],
        "default_node": "scout",
    }
    p = config_dir / "routing-v1.0.yaml"
    p.write_text(yaml.dump(data, default_flow_style=False), encoding="utf-8")
    return p


@pytest.fixture()
def routing_v2_yaml(config_dir: Path) -> Path:
    """Write a routing-v2.0.yaml (higher version) to the temp dir."""
    data = {
        "rules": [
            {
                "condition": "has_draft == false",
                "next_node": "writer",
                "priority": 20,
                "description": "Simplified draft check v2",
            },
        ],
        "default_node": "scout",
    }
    p = config_dir / "routing-v2.0.yaml"
    p.write_text(yaml.dump(data, default_flow_style=False), encoding="utf-8")
    return p


@pytest.fixture()
def changelog_file(config_dir: Path) -> Path:
    """Write a minimal CHANGELOG-config.md to the temp config directory."""
    content = textwrap.dedent(
        """\
        # Changelog

        ## [routing-v1.0] - 2026-01-01

        ### Added
        - Initial routing rules.

        ## [default] - 2026-01-01

        ### Added
        - Initial default config.
    """
    )
    p = config_dir / "CHANGELOG-config.md"
    p.write_text(content, encoding="utf-8")
    return p


@pytest.fixture()
def loader(config_dir: Path) -> ConfigLoader:
    """Return a ConfigLoader pointed at the temp config directory."""
    return ConfigLoader(config_dir=config_dir)


# ---------------------------------------------------------------------------
# A) Loading versioned configs by name
# ---------------------------------------------------------------------------


class TestLoadVersionedConfig:
    """Test loading versioned config files by name."""

    def test_load_routing_v1_by_name(
        self,
        loader: ConfigLoader,
        routing_v1_yaml: Path,  # noqa: ARG002 -- fixture triggers file creation
    ) -> None:
        """Loading 'routing' returns the versioned file routing-v1.0.yaml."""
        config = loader.get_config("routing")
        assert isinstance(config, RoutingConfig)
        assert len(config.rules) == 1
        assert config.rules[0].next_node == "writer"

    def test_load_routing_exact_version(
        self,
        loader: ConfigLoader,
        routing_v1_yaml: Path,  # noqa: ARG002 -- fixture triggers file creation
        routing_v2_yaml: Path,  # noqa: ARG002 -- fixture triggers file creation
    ) -> None:
        """Requesting version='1.0' returns routing-v1.0.yaml specifically."""
        config = loader.get_config("routing", version="1.0")
        assert isinstance(config, RoutingConfig)
        assert config.rules[0].priority == 10

    def test_load_routing_v2_explicit(
        self,
        loader: ConfigLoader,
        routing_v1_yaml: Path,  # noqa: ARG002 -- fixture triggers file creation
        routing_v2_yaml: Path,  # noqa: ARG002 -- fixture triggers file creation
    ) -> None:
        """Requesting version='2.0' returns routing-v2.0.yaml."""
        config = loader.get_config("routing", version="2.0")
        assert isinstance(config, RoutingConfig)
        assert config.rules[0].priority == 20


# ---------------------------------------------------------------------------
# B) Rejecting non-semver filenames
# ---------------------------------------------------------------------------


class TestRejectNonSemver:
    """Test that files with non-semver version patterns are rejected."""

    def test_invalid_version_in_filename(
        self,
        config_dir: Path,
    ) -> None:
        """A file named routing-vX.Y (invalid semver) is rejected."""
        bad_file = config_dir / "routing-vX.Y.yaml"
        bad_file.write_text(
            yaml.dump({"rules": [], "default_node": "scout"}),
            encoding="utf-8",
        )
        loader = ConfigLoader(config_dir=config_dir)
        with pytest.raises(InvalidSemverError):
            loader.get_config("routing")

    def test_version_with_pre_release_tag(
        self,
        config_dir: Path,
    ) -> None:
        """A file named routing-v1.0-alpha.yaml is rejected (no extras)."""
        bad_file = config_dir / "routing-v1.0-alpha.yaml"
        bad_file.write_text(
            yaml.dump({"rules": [], "default_node": "scout"}),
            encoding="utf-8",
        )
        loader = ConfigLoader(config_dir=config_dir)
        with pytest.raises(InvalidSemverError):
            loader.get_config("routing")

    def test_version_with_build_metadata(
        self,
        config_dir: Path,
    ) -> None:
        """A file named routing-v1.0+build.yaml is rejected."""
        bad_file = config_dir / "routing-v1.0+build.yaml"
        bad_file.write_text(
            yaml.dump({"rules": [], "default_node": "scout"}),
            encoding="utf-8",
        )
        loader = ConfigLoader(config_dir=config_dir)
        with pytest.raises(InvalidSemverError):
            loader.get_config("routing")


# ---------------------------------------------------------------------------
# C) CHANGELOG-config.md validation
# ---------------------------------------------------------------------------


class TestChangelogValidation:
    """Test CHANGELOG-config.md validation (BR-19)."""

    def test_valid_changelog(
        self,
        config_dir: Path,
        default_yaml: Path,  # noqa: ARG002 -- fixture triggers file creation
        routing_v1_yaml: Path,  # noqa: ARG002 -- fixture triggers file creation
        changelog_file: Path,  # noqa: ARG002 -- fixture triggers file creation
    ) -> None:
        """All config files have CHANGELOG entries -- returns empty list."""
        loader = ConfigLoader(config_dir=config_dir)
        missing = loader.validate_changelog()
        assert missing == []

    def test_missing_changelog_entry(
        self,
        config_dir: Path,
        default_yaml: Path,  # noqa: ARG002 -- fixture triggers file creation
    ) -> None:
        """A config without CHANGELOG entry is reported as missing."""
        # No CHANGELOG-config.md created
        loader = ConfigLoader(config_dir=config_dir)
        missing = loader.validate_changelog()
        assert len(missing) > 0
        assert any("default" in m for m in missing)

    def test_changelog_missing_versioned_entry(
        self,
        config_dir: Path,
        routing_v1_yaml: Path,  # noqa: ARG002 -- fixture triggers file creation
    ) -> None:
        """Versioned config without CHANGELOG entry is reported."""
        loader = ConfigLoader(config_dir=config_dir)
        missing = loader.validate_changelog()
        assert len(missing) > 0
        assert any("routing-v1.0" in m for m in missing)


# ---------------------------------------------------------------------------
# D) Selecting highest semver when none requested
# ---------------------------------------------------------------------------


class TestHighestSemverSelection:
    """Test that highest semver is selected when no version is specified."""

    def test_selects_highest_version(
        self,
        loader: ConfigLoader,
        routing_v1_yaml: Path,  # noqa: ARG002 -- fixture triggers file creation
        routing_v2_yaml: Path,  # noqa: ARG002 -- fixture triggers file creation
    ) -> None:
        """When multiple versions exist, the highest is selected."""
        config = loader.get_config("routing")
        assert isinstance(config, RoutingConfig)
        # v2.0 has priority 20
        assert config.rules[0].priority == 20

    def test_single_version_selected(
        self,
        loader: ConfigLoader,
        routing_v1_yaml: Path,  # noqa: ARG002 -- fixture triggers file creation
    ) -> None:
        """When only one version exists, it is selected."""
        config = loader.get_config("routing")
        assert isinstance(config, RoutingConfig)
        assert config.rules[0].priority == 10

    def test_minor_version_ordering(
        self,
        config_dir: Path,
    ) -> None:
        """v1.5 is selected over v1.0."""
        for ver in ("1.0", "1.5"):
            data = {
                "rules": [
                    {
                        "condition": "test",
                        "next_node": "scout",
                        "priority": int(float(ver) * 10),
                        "description": f"Rule v{ver}",
                    },
                ],
                "default_node": "scout",
            }
            p = config_dir / f"routing-v{ver}.yaml"
            p.write_text(yaml.dump(data), encoding="utf-8")
        loader = ConfigLoader(config_dir=config_dir)
        config = loader.get_config("routing")
        assert isinstance(config, RoutingConfig)
        assert config.rules[0].priority == 15  # v1.5 wins


# ---------------------------------------------------------------------------
# E) Loading non-versioned configs
# ---------------------------------------------------------------------------


class TestLoadNonVersionedConfig:
    """Test loading non-versioned config files."""

    def test_load_default_yaml(
        self,
        loader: ConfigLoader,
        default_yaml: Path,  # noqa: ARG002 -- fixture triggers file creation
    ) -> None:
        """Loading 'default' returns DefaultConfig from default.yaml."""
        config = loader.get_config("default")
        assert isinstance(config, DefaultConfig)
        assert config.cycle_bounds.editor_critic == 3
        assert config.cost.per_run_cap_usd == 20.0

    def test_load_default_thresholds(
        self,
        loader: ConfigLoader,
        default_yaml: Path,  # noqa: ARG002 -- fixture triggers file creation
    ) -> None:
        """DefaultConfig thresholds are validated with correct values."""
        config = loader.get_config("default")
        assert isinstance(config, DefaultConfig)
        assert config.thresholds.clip_min == 0.85
        assert config.thresholds.critic_spearman_min == 0.70
        assert config.thresholds.safety_precision_min == 0.95
        assert config.thresholds.safety_recall_min == 0.95

    def test_load_default_fallback_chain(
        self,
        loader: ConfigLoader,
        default_yaml: Path,  # noqa: ARG002 -- fixture triggers file creation
    ) -> None:
        """DefaultConfig llm_fallback_chain has 5 entries."""
        config = loader.get_config("default")
        assert isinstance(config, DefaultConfig)
        assert len(config.llm_fallback_chain) == 5
        assert config.llm_fallback_chain[0] == "grok-4"

    def test_load_default_human_checkpoint(
        self,
        loader: ConfigLoader,
        default_yaml: Path,  # noqa: ARG002 -- fixture triggers file creation
    ) -> None:
        """DefaultConfig human_checkpoint has correct escalation + channels."""
        config = loader.get_config("default")
        assert isinstance(config, DefaultConfig)
        assert config.human_checkpoint.escalation_minutes == [30, 60, 120]
        assert "telegram" in config.human_checkpoint.channels

    def test_nonexistent_config_raises_not_found(
        self,
        loader: ConfigLoader,
    ) -> None:
        """Requesting a non-existent config raises ConfigNotFoundError."""
        with pytest.raises(ConfigNotFoundError):
            loader.get_config("nonexistent")

    def test_versioned_requested_but_only_nonversioned_exists(
        self,
        loader: ConfigLoader,
        default_yaml: Path,  # noqa: ARG002 -- fixture triggers file creation
    ) -> None:
        """Requesting version for a non-versioned config falls back."""
        config = loader.get_config("default", version="1.0")
        assert isinstance(config, DefaultConfig)


# ---------------------------------------------------------------------------
# F) Config immutability after load
# ---------------------------------------------------------------------------


class TestConfigImmutability:
    """Test that loaded config models are frozen (immutable)."""

    def test_default_config_frozen(
        self,
        loader: ConfigLoader,
        default_yaml: Path,  # noqa: ARG002 -- fixture triggers file creation
    ) -> None:
        """DefaultConfig fields cannot be modified after load."""
        config = loader.get_config("default")
        assert isinstance(config, DefaultConfig)
        with pytest.raises(PydanticValidationError):
            config.cycle_bounds.editor_critic = 99  # type: ignore[misc]

    def test_routing_config_frozen(
        self,
        loader: ConfigLoader,
        routing_v1_yaml: Path,  # noqa: ARG002 -- fixture triggers file creation
    ) -> None:
        """RoutingConfig fields cannot be modified after load."""
        config = loader.get_config("routing")
        assert isinstance(config, RoutingConfig)
        with pytest.raises(PydanticValidationError):
            config.default_node = "writer"  # type: ignore[misc]

    def test_routing_rule_frozen(
        self,
        loader: ConfigLoader,
        routing_v1_yaml: Path,  # noqa: ARG002 -- fixture triggers file creation
    ) -> None:
        """Individual routing rules cannot be modified after load."""
        config = loader.get_config("routing")
        assert isinstance(config, RoutingConfig)
        with pytest.raises(PydanticValidationError):
            config.rules[0].priority = 999  # type: ignore[misc]


# ---------------------------------------------------------------------------
# G) Extra-key rejection (extra="forbid")
# ---------------------------------------------------------------------------


class TestExtraKeyRejection:
    """Test that extra/unknown keys in YAML cause validation failure."""

    def test_extra_key_in_default_yaml(
        self,
        config_dir: Path,
    ) -> None:
        """An extra top-level key in default.yaml raises validation error."""
        data: dict[str, Any] = {
            "cycle_bounds": {
                "editor_critic": 3,
                "visual_artist": 2,
                "researcher": 5,
                "writer_safety": 2,
            },
            "thresholds": {
                "clip_min": 0.85,
                "critic_spearman_min": 0.70,
                "safety_precision_min": 0.95,
                "safety_recall_min": 0.95,
            },
            "cost": {
                "per_run_cap_usd": 20.0,
                "warn_pct": 0.80,
                "expected_per_run_min_usd": 6.0,
                "expected_per_run_max_usd": 12.0,
            },
            "human_checkpoint": {
                "escalation_minutes": [30, 60, 120],
                "channels": ["telegram"],
            },
            "llm_fallback_chain": ["grok-4"],
            "unknown_section": {"foo": "bar"},
        }
        p = config_dir / "default.yaml"
        p.write_text(yaml.dump(data), encoding="utf-8")
        loader = ConfigLoader(config_dir=config_dir)
        with pytest.raises(ConfigValidationError):
            loader.get_config("default")

    def test_extra_key_in_routing_yaml(
        self,
        config_dir: Path,
    ) -> None:
        """An extra key in routing config raises validation error."""
        data = {
            "rules": [],
            "default_node": "scout",
            "unexpected_field": True,
        }
        p = config_dir / "routing-v1.0.yaml"
        p.write_text(yaml.dump(data), encoding="utf-8")
        loader = ConfigLoader(config_dir=config_dir)
        with pytest.raises(ConfigValidationError):
            loader.get_config("routing")

    def test_extra_key_in_routing_rule(
        self,
        config_dir: Path,
    ) -> None:
        """An extra key in a routing rule raises validation error."""
        data = {
            "rules": [
                {
                    "condition": "test",
                    "next_node": "scout",
                    "priority": 1,
                    "description": "test rule",
                    "extra_field": "bad",
                },
            ],
            "default_node": "scout",
        }
        p = config_dir / "routing-v1.0.yaml"
        p.write_text(yaml.dump(data), encoding="utf-8")
        loader = ConfigLoader(config_dir=config_dir)
        with pytest.raises(ConfigValidationError):
            loader.get_config("routing")


# ---------------------------------------------------------------------------
# H) Missing required keys trigger validation error
# ---------------------------------------------------------------------------


class TestMissingRequiredKeys:
    """Test that missing required keys in YAML cause validation failure."""

    def test_missing_cycle_bounds(
        self,
        config_dir: Path,
    ) -> None:
        """Missing cycle_bounds in default.yaml raises validation error."""
        data = {
            "thresholds": {
                "clip_min": 0.85,
                "critic_spearman_min": 0.70,
                "safety_precision_min": 0.95,
                "safety_recall_min": 0.95,
            },
            "cost": {
                "per_run_cap_usd": 20.0,
                "warn_pct": 0.80,
                "expected_per_run_min_usd": 6.0,
                "expected_per_run_max_usd": 12.0,
            },
            "human_checkpoint": {
                "escalation_minutes": [30],
                "channels": ["email"],
            },
            "llm_fallback_chain": ["grok-4"],
        }
        p = config_dir / "default.yaml"
        p.write_text(yaml.dump(data), encoding="utf-8")
        loader = ConfigLoader(config_dir=config_dir)
        with pytest.raises(ConfigValidationError):
            loader.get_config("default")

    def test_missing_rules_in_routing(
        self,
        config_dir: Path,
    ) -> None:
        """Missing 'rules' in routing config raises validation error."""
        data = {"default_node": "scout"}
        p = config_dir / "routing-v1.0.yaml"
        p.write_text(yaml.dump(data), encoding="utf-8")
        loader = ConfigLoader(config_dir=config_dir)
        with pytest.raises(ConfigValidationError):
            loader.get_config("routing")

    def test_missing_default_node_in_routing(
        self,
        config_dir: Path,
    ) -> None:
        """Missing 'default_node' in routing config raises validation error."""
        data: dict[str, list[object]] = {"rules": []}
        p = config_dir / "routing-v1.0.yaml"
        p.write_text(yaml.dump(data), encoding="utf-8")
        loader = ConfigLoader(config_dir=config_dir)
        with pytest.raises(ConfigValidationError):
            loader.get_config("routing")

    def test_missing_priority_in_rule(
        self,
        config_dir: Path,
    ) -> None:
        """Missing 'priority' in a routing rule raises validation error."""
        data = {
            "rules": [
                {
                    "condition": "test",
                    "next_node": "scout",
                    "description": "test",
                },
            ],
            "default_node": "scout",
        }
        p = config_dir / "routing-v1.0.yaml"
        p.write_text(yaml.dump(data), encoding="utf-8")
        loader = ConfigLoader(config_dir=config_dir)
        with pytest.raises(ConfigValidationError):
            loader.get_config("routing")


# ---------------------------------------------------------------------------
# Module-level get_config() function
# ---------------------------------------------------------------------------


class TestGetConfigModuleFunction:
    """Test the module-level get_config() convenience function."""

    def test_module_get_config_default(
        self,
        default_yaml: Path,  # noqa: ARG002 -- fixture triggers file creation
        config_dir: Path,  # noqa: ARG002 -- fixture triggers file creation
    ) -> None:
        """Module-level get_config() loads from project config/ dir."""
        # The module function uses the project root config/ directory
        config = get_config("default")
        assert isinstance(config, DefaultConfig)
        assert config.cycle_bounds.editor_critic == 3


# ---------------------------------------------------------------------------
# Module-level validate_changelog() function
# ---------------------------------------------------------------------------


class TestValidateChangelogModuleFunction:
    """Test the module-level validate_changelog() convenience function."""

    def test_module_validate_changelog(self) -> None:
        """Module-level validate_changelog() returns empty for valid setup."""
        missing = validate_changelog()
        # Project config/ should have valid CHANGELOG entries
        assert missing == []


# ---------------------------------------------------------------------------
# Edge cases
# ---------------------------------------------------------------------------


class TestEdgeCases:
    """Test edge cases and boundary conditions."""

    def test_empty_config_dir(
        self,
        config_dir: Path,
    ) -> None:
        """Loading from empty config dir raises ConfigNotFoundError."""
        loader = ConfigLoader(config_dir=config_dir)
        with pytest.raises(ConfigNotFoundError):
            loader.get_config("anything")

    def test_malformed_yaml(
        self,
        config_dir: Path,
    ) -> None:
        """Malformed YAML content raises ConfigValidationError."""
        p = config_dir / "default.yaml"
        p.write_text("{{invalid: yaml: content", encoding="utf-8")
        loader = ConfigLoader(config_dir=config_dir)
        with pytest.raises(ConfigValidationError):
            loader.get_config("default")

    def test_empty_yaml_file(
        self,
        config_dir: Path,
    ) -> None:
        """Empty YAML file raises ConfigValidationError."""
        p = config_dir / "default.yaml"
        p.write_text("", encoding="utf-8")
        loader = ConfigLoader(config_dir=config_dir)
        with pytest.raises(ConfigValidationError):
            loader.get_config("default")

    def test_nonexistent_version_raises_not_found(
        self,
        config_dir: Path,
        routing_v1_yaml: Path,  # noqa: ARG002 -- fixture triggers file creation
    ) -> None:
        """Requesting a non-existent version raises ConfigNotFoundError."""
        loader = ConfigLoader(config_dir=config_dir)
        with pytest.raises(ConfigNotFoundError):
            loader.get_config("routing", version="99.0")

    def test_versioned_fallback_to_nonversioned(
        self,
        config_dir: Path,
        default_yaml: Path,  # noqa: ARG002 -- fixture triggers file creation
    ) -> None:
        """When no versioned files exist, loader falls back to plain name."""
        loader = ConfigLoader(config_dir=config_dir)
        config = loader.get_config("default")
        assert isinstance(config, DefaultConfig)

    def test_config_loader_uses_provided_dir(
        self,
        config_dir: Path,
        default_yaml: Path,  # noqa: ARG002 -- fixture triggers file creation
    ) -> None:
        """ConfigLoader respects the provided config_dir argument."""
        loader = ConfigLoader(config_dir=config_dir)
        config = loader.get_config("default")
        assert isinstance(config, DefaultConfig)

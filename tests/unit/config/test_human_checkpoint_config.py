"""Config integration tests — HumanCheckpointConfig loads from production YAML.

References:
    - PRD Configuration Versioning
    - Doc #6 §18
    - BR-05, BR-19
"""

from __future__ import annotations

from pathlib import Path

from pred17ator.config.loader import ConfigLoader

# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------

REPO_ROOT = Path(__file__).resolve()
for _ in range(20):
    if (REPO_ROOT / ".git").exists():
        break
    REPO_ROOT = REPO_ROOT.parent
else:
    msg = "Could not find repo root"
    raise RuntimeError(msg)

CONFIG_DIR = REPO_ROOT / "config"


# ===================================================================
# Test 35-37: Config loading
# ===================================================================


class TestHumanCheckpointConfig:
    """Tests for HumanCheckpointConfig loading from default.yaml."""

    def test_production_yaml_loads_cleanly(self) -> None:
        """Test 35: config/default.yaml human_checkpoint section loads."""
        from pred17ator.config.models import DefaultConfig, HumanCheckpointConfig

        loader = ConfigLoader(config_dir=CONFIG_DIR)
        config = loader.get_config("default")
        assert isinstance(config, DefaultConfig)

        hc = config.human_checkpoint
        assert isinstance(hc, HumanCheckpointConfig)
        assert hc.escalation_minutes == [30, 60, 120]
        assert len(hc.channels) >= 1
        assert not hasattr(hc, "wechat_always_requires_approval")
        assert hc.notification_sla_seconds == 30

    def test_config_channel_order_matches_priority(self) -> None:
        """Test 36: Channels listed in YAML match registry behavior."""
        from pred17ator.config.models import DefaultConfig

        loader = ConfigLoader(config_dir=CONFIG_DIR)
        config = loader.get_config("default")
        assert isinstance(config, DefaultConfig)

        channels = config.human_checkpoint.channels
        # Telegram should be first (highest priority)
        assert channels[0] == "telegram"
        # Email should be last (fallback)
        assert channels[-1] == "email"
        # All expected channels present
        assert "telegram" in channels
        assert "discord" in channels
        assert "slack" in channels
        assert "email" in channels

    def test_config_escalation_intervals_valid(self) -> None:
        """Test 37: Escalation intervals are positive ascending numbers."""
        from pred17ator.config.models import DefaultConfig

        loader = ConfigLoader(config_dir=CONFIG_DIR)
        config = loader.get_config("default")
        assert isinstance(config, DefaultConfig)

        intervals = config.human_checkpoint.escalation_minutes
        assert len(intervals) >= 3

        # All positive
        for interval in intervals:
            assert interval > 0

        # Ascending order
        for i in range(1, len(intervals)):
            assert intervals[i] > intervals[i - 1], (
                f"escalation_minutes[{i}]={intervals[i]} "
                f"not greater than [{i - 1}]={intervals[i - 1]}"
            )

        # Expected values
        assert intervals == [30, 60, 120]

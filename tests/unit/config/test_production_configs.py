"""Integration tests that load each production YAML file (X-only, unified OpenRouter).

Verifies that every config file in ``config/`` can be parsed by
the module-level :func:`get_config` and validates against its
Pydantic model, and that legacy CN/WeChat configs are completely absent.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from openxagent.config import (
    ConfigNotFoundError,
    DefaultConfig,
    FullThresholdsConfig,
    ModelsConfig,
    RoutingConfig,
    VisualProvidersConfig,
    get_config,
)

REPO_ROOT = Path(__file__).resolve().parents[3]


class TestProductionDefaultConfig:
    """Load config/default.yaml via get_config("default")."""

    def test_loads_default_config(self) -> None:
        config = get_config("default")
        assert isinstance(config, DefaultConfig)

    def test_default_cycle_bounds(self) -> None:
        config = get_config("default")
        assert isinstance(config, DefaultConfig)
        assert config.cycle_bounds.editor_critic == 3
        assert config.cycle_bounds.researcher == 2
        assert config.cycle_bounds.human_editor == 5
        assert config.cycle_bounds.safety == 2

    def test_default_thresholds(self) -> None:
        config = get_config("default")
        assert isinstance(config, DefaultConfig)
        assert config.thresholds.clip_min == 0.85
        assert config.thresholds.critic_spearman_min == 0.70
        assert config.thresholds.safety_precision_min == 0.95
        assert config.thresholds.safety_recall_min == 0.95

    def test_default_cost_capped_at_5_usd(self) -> None:
        config = get_config("default")
        assert isinstance(config, DefaultConfig)
        assert config.cost.per_run_cap_usd == 5.0
        assert config.cost.warn_pct == 0.80
        assert config.cost.expected_per_run_min_usd == 0.10
        assert config.cost.expected_per_run_max_usd == 2.00

    def test_default_human_checkpoint(self) -> None:
        from openxagent.config.models import HumanCheckpointConfig

        config = get_config("default")
        assert isinstance(config, DefaultConfig)
        hc = config.human_checkpoint
        assert isinstance(hc, HumanCheckpointConfig)
        assert not hasattr(hc, "wechat_always_requires_approval")
        assert hc.notification_sla_seconds == 30

        channels = hc.channels
        assert channels[0] == "telegram"
        assert channels[-1] == "email"
        assert {"telegram", "discord", "slack", "email"}.issubset(set(channels))

        intervals = hc.escalation_minutes
        assert intervals == [30, 60, 120]
        assert all(i > 0 for i in intervals)
        assert intervals == sorted(intervals)

    def test_default_llm_fallback_chain_unified_gemini_neon(self) -> None:
        config = get_config("default")
        assert isinstance(config, DefaultConfig)
        assert config.llm_fallback_chain == ["google/gemini-4-neon"]


class TestProductionRoutingConfig:
    """Load config/routing-v1.0.yaml via get_config("routing")."""

    def test_loads_routing_config(self) -> None:
        config = get_config("routing")
        assert isinstance(config, RoutingConfig)

    def test_routing_has_21_non_inverted_rules(self) -> None:
        config = get_config("routing")
        assert isinstance(config, RoutingConfig)
        assert len(config.rules) == 21
        priorities = [r.priority for r in config.rules]
        assert priorities == sorted(priorities, reverse=True)
        assert priorities[0] == 100
        assert config.rules[0].next_node == "analyst"

    def test_routing_default_node(self) -> None:
        config = get_config("routing")
        assert isinstance(config, RoutingConfig)
        assert config.default_node == "scout"

    def test_routing_rules_have_description(self) -> None:
        config = get_config("routing")
        assert isinstance(config, RoutingConfig)
        for rule in config.rules:
            assert isinstance(rule.description, str)
            assert len(rule.description) > 0

    def test_routing_exact_version(self) -> None:
        config = get_config("routing", version="1.0")
        assert isinstance(config, RoutingConfig)
        assert len(config.rules) == 21


class TestProductionThresholdsConfig:
    """Load config/thresholds.yaml via get_config("thresholds")."""

    def test_loads_thresholds_config(self) -> None:
        config = get_config("thresholds")
        assert isinstance(config, FullThresholdsConfig)

    def test_visual_thresholds(self) -> None:
        config = get_config("thresholds")
        assert isinstance(config, FullThresholdsConfig)
        assert config.visual.clip_min == 0.85
        assert config.visual.aesthetic_score_min == 0.70
        assert config.visual.max_generation_attempts == 3

    def test_critic_thresholds(self) -> None:
        config = get_config("thresholds")
        assert isinstance(config, FullThresholdsConfig)
        assert config.critic.spearman_min == 0.70
        assert config.critic.min_coherence_score == 0.75
        assert config.critic.min_factual_accuracy == 0.90

    def test_safety_thresholds(self) -> None:
        config = get_config("thresholds")
        assert isinstance(config, FullThresholdsConfig)
        assert config.safety.precision_min == 0.95
        assert config.safety.recall_min == 0.95
        assert config.safety.injection_confidence == 0.90
        assert config.safety.pii_detection_threshold == 0.95

    def test_writer_thresholds(self) -> None:
        config = get_config("thresholds")
        assert isinstance(config, FullThresholdsConfig)
        assert config.writer.min_readability_score == 60.0
        assert config.writer.max_repetition_ratio == 0.15
        assert not hasattr(config.writer, "min_word_count")
        assert not hasattr(config.writer, "max_word_count")


class TestProductionModelsConfig:
    """Load config/models.yaml via get_config("models")."""

    def test_loads_models_config(self) -> None:
        config = get_config("models")
        assert isinstance(config, ModelsConfig)

    def test_all_agents_unified_to_gemini_neon(self) -> None:
        config = get_config("models")
        assert isinstance(config, ModelsConfig)
        assert config.defaults.model == "google/gemini-4-neon"
        assert config.defaults.fallback_chain == ["google/gemini-4-neon"]
        expected_agents = [
            "supervisor",
            "scout",
            "topic_selector",
            "researcher",
            "writer",
            "visual_artist",
            "editor",
            "critic",
            "safety",
            "publisher",
            "analyst",
            "memory_pii",
        ]
        for agent in expected_agents:
            assert agent in config.agents, f"Missing agent: {agent}"
            assert config.agents[agent].model == "google/gemini-4-neon"
            assert config.agents[agent].fallback_chain == ["google/gemini-4-neon"]


class TestProductionVisualProvidersConfig:
    """Load config/visual-providers.yaml via get_config("visual-providers")."""

    def test_loads_visual_providers(self) -> None:
        config = get_config("visual-providers")
        assert isinstance(config, VisualProvidersConfig)
        by_id = {p.id: p for p in config.providers}
        assert by_id["openrouter.image"].model == "google/gemini-nano-banana-3"
        assert by_id["openrouter.image"].default is True
        assert by_id["openrouter.video"].model == "google/gemini-omni-1.2-flash"
        assert by_id["openrouter.video"].default is True
        assert by_id["gemini.image"].model == "gemini-nano-banana-3"
        assert by_id["gemini.video"].model == "gemini-omni-1.2-flash"
        assert "llm.image_gen" in by_id
        assert "ffmpeg.video" in by_id


class TestLegacyRemovedAndSchemaIntegrity:
    """Verify retired configs are absent, 9 active YAMLs exist, and schema integrity holds."""

    def test_active_config_yaml_inventory(self) -> None:
        config_dir = REPO_ROOT / "config"
        found = sorted(p.name for p in config_dir.glob("*.yaml"))
        assert found == [
            "cycle-policy-v1.0.yaml",
            "default.yaml",
            "models.yaml",
            "pii-rules-v1.0.yaml",
            "prompts.lock.yaml",
            "resilience-v1.0.yaml",
            "routing-v1.0.yaml",
            "thresholds.yaml",
            "visual-providers.yaml",
        ]

    def test_safety_cn_config_removed(self) -> None:
        assert not (REPO_ROOT / "config" / "safety-cn-v1.0.yaml").exists()
        with pytest.raises(ConfigNotFoundError):
            get_config("safety-cn")

    def test_memory_export_schema_allows_null_embedding(self) -> None:
        schema_path = REPO_ROOT / "src" / "openxagent" / "memory" / "memory_export.schema.json"
        data = json.loads(schema_path.read_text(encoding="utf-8"))
        doc_props = data["$defs"]["document"]["properties"]
        assert doc_props["embedding"]["type"] == ["array", "null"]

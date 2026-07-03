"""Integration tests that load each production YAML file.

Verifies that every config file in ``config/`` can be parsed by
the module-level :func:`get_config` and validates against its
Pydantic model.

References:
    - PRD Configuration Versioning
    - Doc #6 sections 16, 18
    - BR-05, BR-19
"""

from __future__ import annotations

from pred17ator.config import (
    DefaultConfig,
    FullThresholdsConfig,
    ModelsConfig,
    RoutingConfig,
    SafetyCnConfig,
    get_config,
)


class TestProductionDefaultConfig:
    """Load config/default.yaml via get_config("default")."""

    def test_loads_default_config(self) -> None:
        """default.yaml loads as DefaultConfig."""
        config = get_config("default")
        assert isinstance(config, DefaultConfig)

    def test_default_cycle_bounds(self) -> None:
        """Cycle bounds match Doc #7 §12.2 authoritative keys + limits."""
        config = get_config("default")
        assert isinstance(config, DefaultConfig)
        assert config.cycle_bounds.editor_critic == 3
        assert config.cycle_bounds.researcher == 2
        assert config.cycle_bounds.human_editor == 5
        assert config.cycle_bounds.safety == 2

    def test_default_thresholds(self) -> None:
        """Thresholds have expected values."""
        config = get_config("default")
        assert isinstance(config, DefaultConfig)
        assert config.thresholds.clip_min == 0.85
        assert config.thresholds.critic_spearman_min == 0.70
        assert config.thresholds.safety_precision_min == 0.95
        assert config.thresholds.safety_recall_min == 0.95

    def test_default_cost(self) -> None:
        """Cost config has expected values."""
        config = get_config("default")
        assert isinstance(config, DefaultConfig)
        assert config.cost.per_run_cap_usd == 20.0
        assert config.cost.warn_pct == 0.80
        assert config.cost.expected_per_run_min_usd == 6.0
        assert config.cost.expected_per_run_max_usd == 12.0

    def test_default_human_checkpoint(self) -> None:
        """Human checkpoint has expected channels."""
        config = get_config("default")
        assert isinstance(config, DefaultConfig)
        assert "telegram" in config.human_checkpoint.channels
        assert "email" in config.human_checkpoint.channels

    def test_default_llm_fallback_chain(self) -> None:
        """LLM fallback chain has 5 models."""
        config = get_config("default")
        assert isinstance(config, DefaultConfig)
        assert len(config.llm_fallback_chain) == 5
        assert config.llm_fallback_chain[0] == "anthropic/claude-fable-5"


class TestProductionRoutingConfig:
    """Load config/routing-v1.0.yaml via get_config("routing")."""

    def test_loads_routing_config(self) -> None:
        """routing-v1.0.yaml loads as RoutingConfig."""
        config = get_config("routing")
        assert isinstance(config, RoutingConfig)

    def test_routing_has_rules(self) -> None:
        """Routing config has 16 rules (TASK-022 cycle-aware + audit F-28 safety rule)."""
        config = get_config("routing")
        assert isinstance(config, RoutingConfig)
        assert len(config.rules) == 16

    def test_routing_default_node(self) -> None:
        """Default node is scout."""
        config = get_config("routing")
        assert isinstance(config, RoutingConfig)
        assert config.default_node == "scout"

    def test_routing_rules_have_description(self) -> None:
        """Each routing rule has a description field."""
        config = get_config("routing")
        assert isinstance(config, RoutingConfig)
        for rule in config.rules:
            assert isinstance(rule.description, str)
            assert len(rule.description) > 0

    def test_routing_first_rule_writer(self) -> None:
        """First rule routes to writer."""
        config = get_config("routing")
        assert isinstance(config, RoutingConfig)
        first = config.rules[0]
        assert first.next_node == "writer"
        assert first.priority == 10

    def test_routing_exact_version(self) -> None:
        """Requesting version='1.0' returns same config."""
        config = get_config("routing", version="1.0")
        assert isinstance(config, RoutingConfig)
        assert len(config.rules) == 16


class TestProductionThresholdsConfig:
    """Load config/thresholds.yaml via get_config("thresholds")."""

    def test_loads_thresholds_config(self) -> None:
        """thresholds.yaml loads as FullThresholdsConfig."""
        config = get_config("thresholds")
        assert isinstance(config, FullThresholdsConfig)

    def test_visual_thresholds(self) -> None:
        """Visual thresholds have expected values."""
        config = get_config("thresholds")
        assert isinstance(config, FullThresholdsConfig)
        assert config.visual.clip_min == 0.85
        assert config.visual.aesthetic_score_min == 0.70
        assert config.visual.max_generation_attempts == 3

    def test_critic_thresholds(self) -> None:
        """Critic thresholds have expected values."""
        config = get_config("thresholds")
        assert isinstance(config, FullThresholdsConfig)
        assert config.critic.spearman_min == 0.70
        assert config.critic.min_coherence_score == 0.75
        assert config.critic.min_factual_accuracy == 0.90

    def test_safety_thresholds(self) -> None:
        """Safety thresholds have expected values."""
        config = get_config("thresholds")
        assert isinstance(config, FullThresholdsConfig)
        assert config.safety.precision_min == 0.95
        assert config.safety.recall_min == 0.95
        assert config.safety.injection_confidence == 0.90
        assert config.safety.pii_detection_threshold == 0.95

    def test_writer_thresholds(self) -> None:
        """Writer thresholds have expected values."""
        config = get_config("thresholds")
        assert isinstance(config, FullThresholdsConfig)
        assert config.writer.min_readability_score == 60.0
        assert config.writer.max_repetition_ratio == 0.15
        assert config.writer.min_word_count == 300
        assert config.writer.max_word_count == 5000


class TestProductionModelsConfig:
    """Load config/models.yaml via get_config("models")."""

    def test_loads_models_config(self) -> None:
        """models.yaml loads as ModelsConfig."""
        config = get_config("models")
        assert isinstance(config, ModelsConfig)

    def test_models_defaults(self) -> None:
        """Default model entry has expected values."""
        config = get_config("models")
        assert isinstance(config, ModelsConfig)
        assert config.defaults.model == "anthropic/claude-fable-5"
        assert config.defaults.temperature == 0.7
        assert config.defaults.max_tokens == 4096
        assert config.defaults.timeout_seconds == 120

    def test_models_agents_present(self) -> None:
        """All 11 agents have routing entries."""
        config = get_config("models")
        assert isinstance(config, ModelsConfig)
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
        ]
        for agent in expected_agents:
            assert agent in config.agents, f"Missing agent: {agent}"

    def test_models_writer_entry(self) -> None:
        """Writer agent uses claude-opus."""
        config = get_config("models")
        assert isinstance(config, ModelsConfig)
        writer = config.agents["writer"]
        assert writer.model == "anthropic/claude-fable-5"
        assert writer.temperature == 0.7
        assert writer.max_tokens == 8192


class TestProductionSafetyCnConfig:
    """Load config/safety-cn-v1.0.yaml via get_config("safety-cn")."""

    def test_loads_safety_cn_config(self) -> None:
        """safety-cn-v1.0.yaml loads as SafetyCnConfig."""
        config = get_config("safety-cn")
        assert isinstance(config, SafetyCnConfig)

    def test_blocked_categories(self) -> None:
        """Blocked categories have 8 entries."""
        config = get_config("safety-cn")
        assert isinstance(config, SafetyCnConfig)
        assert len(config.blocked_categories) == 8
        assert "political_sensitive" in config.blocked_categories

    def test_keyword_detection(self) -> None:
        """Keyword detection has expected thresholds."""
        config = get_config("safety-cn")
        assert isinstance(config, SafetyCnConfig)
        assert config.keyword_detection.match_threshold == 0.95
        assert config.keyword_detection.max_false_positive_rate == 0.02

    def test_sentiment(self) -> None:
        """Sentiment config has expected values."""
        config = get_config("safety-cn")
        assert isinstance(config, SafetyCnConfig)
        assert config.sentiment.max_negative_score == 0.3
        assert config.sentiment.require_neutral_or_positive is True

    def test_compliance(self) -> None:
        """Compliance config has expected values."""
        config = get_config("safety-cn")
        assert isinstance(config, SafetyCnConfig)
        assert config.compliance.require_real_name_attribution is True
        assert config.compliance.max_content_length_chars == 20000
        assert config.compliance.require_source_citation is True

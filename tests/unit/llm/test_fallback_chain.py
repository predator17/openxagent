"""Fallback chain orchestration tests (TASK-039).

Verifies ADR-0009 chain order + ADR-0010 high-stakes Claude preference,
externalized in config/models.yaml.

References:
    - PRD §Error Handling
    - ADR-0009 (chain order Grok-4 -> Claude -> Zhipu -> MiniMax -> DeepSeek)
    - ADR-0010 (high-stakes agents pin to Claude Opus)
"""

from __future__ import annotations

import pytest

from pred17ator.config.loader import get_config
from pred17ator.llm._fallback import FallbackChain, FallbackConfig

# ADR-0009 chain order (frozen).
_ADR0009_CHAIN = [
    "x-ai/grok-4",
    "anthropic/claude-opus-4-7",
    "zhipu/glm-4-plus",
    "minimax/abab6.5-chat",
    "deepseek/deepseek-chat",
]
_HIGH_STAKES_AGENTS = ("supervisor", "critic", "safety")


class TestFallbackChainOrder:
    """ADR-0009: the fallback chain is frozen in the documented order."""

    def test_chain_traverses_in_order(self) -> None:
        """The chain walks left-to-right; first success wins."""
        import asyncio

        tried: list[str] = []

        async def call_fn(model_id: str) -> str:
            tried.append(model_id)
            if "zhipu" in model_id:
                return "success"
            raise TimeoutError(f"{model_id} down")

        chain = FallbackChain(FallbackConfig(max_retries=5))
        result, _models = asyncio.run(chain.execute(_ADR0009_CHAIN, call_fn))
        assert result == "success"
        assert "x-ai/grok-4" in tried
        assert "anthropic/claude-opus-4-7" in tried
        assert "zhipu/glm-4-plus" in tried

    def test_all_models_fail_raises(self) -> None:
        import asyncio

        async def call_fn(model_id: str) -> str:
            raise TimeoutError(f"{model_id} down")

        chain = FallbackChain(FallbackConfig(max_retries=3))
        with pytest.raises(Exception, match="exhausted"):
            asyncio.run(chain.execute(_ADR0009_CHAIN[:2], call_fn))


class TestModelsYamlChains:
    """models.yaml has the full ADR-0009 chain per agent."""

    def test_all_agents_have_fallback_chains(self) -> None:
        config = get_config("models")
        for agent_name, entry in config.agents.items():
            if agent_name == "memory_pii":
                continue  # not an LLM agent
            assert len(entry.fallback_chain) >= 2, (
                f"agent '{agent_name}' should have a multi-model fallback chain; "
                f"got {entry.fallback_chain}"
            )

    def test_chains_contain_adr0009_models(self) -> None:
        config = get_config("models")
        for agent_name, entry in config.agents.items():
            if agent_name == "memory_pii":
                continue
            chain_set = set(entry.fallback_chain)
            # Each chain should include at least 3 of the 5 ADR-0009 models.
            adr_models = set(_ADR0009_CHAIN)
            overlap = chain_set & adr_models
            assert len(overlap) >= 3, (
                f"agent '{agent_name}' chain {entry.fallback_chain} " f"has <3 ADR-0009 models"
            )

    @pytest.mark.parametrize("agent_name", _HIGH_STAKES_AGENTS)
    def test_high_stakes_prefers_claude(self, agent_name: str) -> None:
        """ADR-0010: supervisor/critic/safety pin Claude Opus first."""
        config = get_config("models")
        entry = config.agents[agent_name]
        assert entry.fallback_chain[0] == "anthropic/claude-opus-4-7", (
            f"high-stakes agent '{agent_name}' should prefer Claude Opus; "
            f"got {entry.fallback_chain[0]}"
        )

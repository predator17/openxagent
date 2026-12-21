"""Fallback chain orchestration tests (Gemini 4 Neon unified routing + multi-model fallback)."""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime

import pytest

from pred17ator.config.loader import get_config
from pred17ator.llm._fallback import FallbackChain, FallbackConfig
from pred17ator.models.errors import BudgetExceededError, ErrorEnvelope

_MULTI_MODEL_CHAIN = [
    "google/gemini-4-neon",
    "anthropic/claude-sonnet-4",
    "deepseek/deepseek-v4-pro",
    "z-ai/glm-5.2",
]


class TestFallbackChainOrder:
    """FallbackChain walks left-to-right and never retries BudgetExceededError."""

    def test_chain_traverses_in_order(self) -> None:
        tried: list[str] = []

        async def call_fn(model_id: str) -> str:
            tried.append(model_id)
            if model_id == "deepseek/deepseek-v4-pro":
                return "success"
            raise TimeoutError(f"{model_id} down")

        chain = FallbackChain(FallbackConfig(max_retries=5))
        result, models = asyncio.run(chain.execute(_MULTI_MODEL_CHAIN, call_fn))
        assert result == "success"
        assert tried == [
            "google/gemini-4-neon",
            "anthropic/claude-sonnet-4",
            "deepseek/deepseek-v4-pro",
        ]
        assert models == ["google/gemini-4-neon", "anthropic/claude-sonnet-4"]

    def test_all_models_fail_raises(self) -> None:
        async def call_fn(model_id: str) -> str:
            raise TimeoutError(f"{model_id} down")

        chain = FallbackChain(FallbackConfig(max_retries=3))
        with pytest.raises(Exception, match="exhausted"):
            asyncio.run(chain.execute(_MULTI_MODEL_CHAIN[:2], call_fn))

    def test_budget_exceeded_propagates_without_fallback(self) -> None:
        tried: list[str] = []

        async def call_fn(model_id: str) -> str:
            tried.append(model_id)
            raise BudgetExceededError(
                ErrorEnvelope(
                    code="budget.exceeded",
                    message="$5 cap hit",
                    severity="high",
                    retryable=False,
                    occurred_at=datetime.now(UTC),
                )
            )

        chain = FallbackChain()
        with pytest.raises(BudgetExceededError):
            asyncio.run(chain.execute(_MULTI_MODEL_CHAIN, call_fn))
        assert tried == ["google/gemini-4-neon"]


class TestModelsYamlUnifiedRouting:
    """models.yaml pins all reasoning agents to google/gemini-4-neon via OpenRouter."""

    def test_all_agents_use_gemini_4_neon(self) -> None:
        from pred17ator.config.models import ModelsConfig

        config = get_config("models")
        assert isinstance(config, ModelsConfig)
        assert config.defaults.model == "google/gemini-4-neon"
        assert config.defaults.fallback_chain == ["google/gemini-4-neon"]
        for agent_name, entry in config.agents.items():
            msg = f"agent '{agent_name}' should use google/gemini-4-neon; got {entry.model}"
            assert entry.model == "google/gemini-4-neon", msg
            assert entry.fallback_chain[0] == "google/gemini-4-neon"

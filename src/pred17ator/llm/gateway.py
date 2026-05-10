"""LLM Gateway — OpenRouter primary + LiteLLM fallback chain.

Provides the single entry point for all LLM calls in pred17ator.
Uses LiteLLM for provider-agnostic completion with OpenRouter slugs,
cost tracking, and structured-output validation.

Delegates fallback traversal to :class:`FallbackChain` (ADR-0009).

References:
    - PRD Tech Stack, HLD section 10
    - ADR-0009 (fallback chain order frozen)
    - ADR-0010 (high-stakes model preference)
    - Doc #7 section 20, Doc #9 section 6
"""

from __future__ import annotations

from datetime import UTC, datetime
import json
from pathlib import Path
from typing import Any, cast

import litellm

from pred17ator.config.loader import ConfigLoader
from pred17ator.config.models import ModelsConfig
from pred17ator.llm._fallback import (
    FallbackChain,
    FallbackConfig,
    classify_litellm_error,
)
from pred17ator.llm._gateway_types import (
    LLMRequest,
    LLMResponse,
    map_finish_reason,
)
from pred17ator.models.base import CostBreakdown, ModelId, StrictModel
from pred17ator.models.errors import ErrorEnvelope, LLMError

# Re-export request/response models for backward compatibility.
__all__ = ["LLMGateway", "LLMRequest", "LLMResponse"]

_CONFIG_DIR_HINT = "config"


class LLMGateway:
    """Single entry point for all LLM completions.

    Manages model routing, fallback chain traversal (via FallbackChain),
    structured-output validation, and cost tracking via LiteLLM.

    Args:
        config: ConfigLoader.  When ``None``, a default loader is created
            pointing at the project ``config/`` directory.
    """

    def __init__(self, config: ConfigLoader | None = None) -> None:
        """Initialise the gateway with a config loader."""
        if config is not None:
            self._config = config
        else:
            repo_root = Path(__file__).resolve().parents[3]
            self._config = ConfigLoader(config_dir=repo_root / _CONFIG_DIR_HINT)
        self._models_cache: ModelsConfig | None = None
        self._fallback_chain = FallbackChain()

    def complete(
        self,
        request: LLMRequest,
        response_schema: type[StrictModel] | None = None,
    ) -> LLMResponse:
        """Execute an LLM completion with fallback chain.

        Delegates fallback traversal to :class:`FallbackChain`.
        On structured-output validation failure, retries once on the
        same model per Doc #7 section 20.2 before escalating.

        Args:
            request: Typed request envelope.
            response_schema: Optional Pydantic model for structured output.

        Returns:
            Typed response envelope with cost and fallback metadata.

        Raises:
            LLMError: When all models in the chain fail or structured
                output validation fails after retries.
        """
        config_chain = self._resolve_fallback_chain(prompt_chain=None)
        fallback_models = [m for m in config_chain if m != request.model_id]
        chain = [request.model_id, *fallback_models]

        cfg = FallbackConfig(
            structured_output_retries=(1 if response_schema is not None else 0),
        )

        def call_fn(model_id: ModelId) -> LLMResponse:
            """Closure: single-model call with structured-output retry."""
            return self._call_with_structured_retry(
                model=model_id,
                request=request,
                response_schema=response_schema,
                max_validation_retries=cfg.structured_output_retries,
            )

        result, tried = self._fallback_chain.execute(
            chain=chain,
            call_fn=call_fn,
        )
        resp = cast("LLMResponse", result)
        # Patch fallback_chain_used with actual models tried.
        return LLMResponse(
            content=resp.content,
            model_used=resp.model_used,
            cost=resp.cost,
            finish_reason=resp.finish_reason,
            fallback_chain_used=tried,
        )

    def _resolve_fallback_chain(
        self,
        prompt_chain: list[str] | None = None,
    ) -> list[ModelId]:
        """Resolve the fallback chain for a model.

        Priority: 1) prompt_chain, 2) global default from models.yaml.
        """
        if prompt_chain is not None:
            return list(prompt_chain)
        return list(self._get_models_config().defaults.fallback_chain)

    def _call_with_structured_retry(
        self,
        model: ModelId,
        request: LLMRequest,
        response_schema: type[StrictModel] | None,
        max_validation_retries: int,
    ) -> LLMResponse:
        """Call a single model, retrying on validation failure.

        Per Doc #7 section 20.2: on validation failure, trigger one
        corrective re-prompt on the same model before escalating.
        """
        attempts = 0

        while attempts <= max_validation_retries:
            try:
                return self._call_and_build_response(
                    model=model,
                    request=request,
                    response_schema=response_schema,
                )
            except LLMError as exc:
                is_validation = hasattr(exc, "envelope") and (
                    exc.envelope.code == "llm.validation_failed"
                )
                if is_validation and attempts < max_validation_retries:
                    attempts += 1
                    continue
                raise

        raise AssertionError("unreachable")  # pragma: no cover

    # -- LiteLLM call --------------------------------------------------------

    def _call_litellm(
        self,
        model: ModelId,
        messages: list[dict[str, str]],
        temperature: float,
        max_tokens: int,
        timeout_s: float,
        tags: list[str],
        response_schema_name: str | None = None,
        seed: int | None = None,
    ) -> tuple[Any, float]:
        """Call litellm.completion() and return (response, cost_usd)."""
        kwargs: dict[str, Any] = {
            "model": model,
            "messages": messages,
            "temperature": temperature,
            "max_tokens": max_tokens,
            "timeout": int(timeout_s),
        }
        if tags:
            kwargs["metadata"] = {"tags": tags}
        if response_schema_name is not None:
            kwargs["response_format"] = {"type": "json_object"}
        if seed is not None:
            kwargs["seed"] = seed

        try:
            response = litellm.completion(**kwargs)
        except Exception as exc:
            code = classify_litellm_error(exc)
            retryable = code != "llm.context_too_long"
            raise LLMError(
                ErrorEnvelope(
                    code=code,
                    message=f"LiteLLM completion failed: {exc}",
                    severity="high",
                    retryable=retryable,
                    occurred_at=datetime.now(UTC),
                )
            ) from exc

        cost_usd = litellm.completion_cost(response)
        return response, cost_usd

    # -- Structured output validation ----------------------------------------

    @staticmethod
    def _validate_structured_output(
        content: str,
        schema: type[StrictModel],
    ) -> dict[str, Any]:
        """Validate parsed JSON against a Pydantic model.

        Raises:
            LLMError: On JSON parse or schema validation failure.
        """
        try:
            parsed = json.loads(content)
        except json.JSONDecodeError as exc:
            raise LLMError(
                ErrorEnvelope(
                    code="llm.validation_failed",
                    message=f"Invalid JSON in structured output: {exc}",
                    severity="high",
                    retryable=True,
                    occurred_at=datetime.now(UTC),
                )
            ) from exc

        try:
            instance = schema.model_validate(parsed)
        except Exception as exc:
            raise LLMError(
                ErrorEnvelope(
                    code="llm.validation_failed",
                    message=f"Schema validation failed: {exc}",
                    severity="high",
                    retryable=True,
                    occurred_at=datetime.now(UTC),
                )
            ) from exc

        return instance.model_dump()

    # -- Private helpers -----------------------------------------------------

    def _get_models_config(self) -> ModelsConfig:
        """Load and cache the models config."""
        if self._models_cache is None:
            cfg = self._config.get_config("models")
            if not isinstance(cfg, ModelsConfig):
                msg = "Expected ModelsConfig from config loader"
                raise TypeError(msg)
            self._models_cache = cfg
        return self._models_cache

    def _call_and_build_response(
        self,
        model: ModelId,
        request: LLMRequest,
        response_schema: type[StrictModel] | None,
    ) -> LLMResponse:
        """Execute a single LiteLLM call and build the response."""
        response, cost_usd = self._call_litellm(
            model=model,
            messages=request.messages,
            temperature=request.temperature,
            max_tokens=request.max_tokens,
            timeout_s=request.timeout_s,
            tags=request.tags,
            response_schema_name=request.response_schema_name,
            seed=request.seed,
        )

        raw_content: str = response.choices[0].message.content or ""
        finish_reason_raw: str = response.choices[0].finish_reason or ""
        finish_reason = map_finish_reason(finish_reason_raw)

        if response_schema is not None:
            validated = self._validate_structured_output(
                raw_content,
                response_schema,
            )
            content: str | dict[str, Any] = validated
        else:
            content = raw_content

        cost = CostBreakdown(
            llm_usd=cost_usd,
            total_usd=cost_usd,
            model_id=model,
        )

        return LLMResponse(
            content=content,
            model_used=model,
            cost=cost,
            finish_reason=finish_reason,
            fallback_chain_used=[],
        )

"""LLM Gateway -- OpenRouter primary + LiteLLM fallback chain.

Single entry point for all LLM calls. Uses LiteLLM for
provider-agnostic completion with OpenRouter slugs, cost tracking,
and structured-output validation. Delegates fallback traversal
to :class:`FallbackChain` (ADR-0009).

References: PRD Tech Stack, HLD section 10, ADR-0009, ADR-0010,
Doc #7 section 20, Doc #9 section 6.
"""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path
from typing import Any, cast

import litellm
import structlog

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
    validate_structured_output,
)
from pred17ator.models.base import CostBreakdown, ModelId, StrictModel
from pred17ator.models.errors import ErrorEnvelope, LLMError

# Re-export request/response models for backward compatibility.
__all__ = ["LLMGateway", "LLMRequest", "LLMResponse"]

logger = structlog.get_logger(__name__)

_CONFIG_DIR_HINT = "config"


class LLMGateway:
    """Single entry point for all LLM completions.

    Manages model routing, fallback chain traversal, structured-output
    validation, and cost tracking via LiteLLM.

    Args:
        config: ConfigLoader or None (creates default pointing at
            ``config/``).
    """

    def __init__(self, config: ConfigLoader | None = None) -> None:
        """Initialise the gateway with a config loader."""
        if config is not None:
            self._config = config
        else:
            repo_root = Path(__file__).resolve().parents[3]
            self._config = ConfigLoader(
                config_dir=repo_root / _CONFIG_DIR_HINT,
            )
        self._models_cache: ModelsConfig | None = None
        self._fallback_chain = FallbackChain()
        # Audit F-53: cost sink — when set, every completion's cost is
        # recorded so CostTracker/check_budget see real spend.
        self.cost_tracker: Any | None = None
        self.thread_id: str | None = None

    async def complete(
        self,
        request: LLMRequest,
        response_schema: type[StrictModel] | None = None,
        fallback_chain: list[str] | None = None,
    ) -> LLMResponse:
        """Execute an LLM completion with fallback chain.

        Delegates fallback traversal to :class:`FallbackChain`.
        On structured-output validation failure, retries once on the
        same model per Doc #7 section 20.2 before escalating.

        Args:
            request: Typed request envelope.
            response_schema: Optional Pydantic model for structured
                output.
            fallback_chain: Optional per-prompt chain (Doc #8 §4,
                ``PromptFile.fallback_chain``).  Overrides the global
                default from models.yaml; order is frozen (ADR-0009).

        Returns:
            Typed response envelope with cost and fallback metadata.

        Raises:
            LLMError: When all models in the chain fail or structured
                output validation fails after retries.
        """
        config_chain = self._resolve_fallback_chain(
            prompt_chain=fallback_chain,
        )
        fallback_models = [m for m in config_chain if m != request.model_id]
        chain = [request.model_id, *fallback_models]

        cfg = FallbackConfig(
            structured_output_retries=(1 if response_schema is not None else 0),
        )

        async def call_fn(model_id: ModelId) -> LLMResponse:
            """Closure: single-model call with structured retry."""
            return await self._call_with_structured_retry(
                model=model_id,
                request=request,
                response_schema=response_schema,
                max_validation_retries=cfg.structured_output_retries,
            )

        result, tried = await self._fallback_chain.execute(
            chain=chain,
            call_fn=call_fn,
        )
        resp = cast("LLMResponse", result)
        # Audit F-53: feed the tracker (previously record_call had ZERO
        # callers — the $20 cap and 80% warning were dead code).
        if self.cost_tracker is not None and self.thread_id is not None:
            agent_tag = request.tags[0] if request.tags else "unknown"
            self.cost_tracker.record_call(
                thread_id=self.thread_id,
                agent=agent_tag,
                cost_usd=resp.cost.total_usd,
            )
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

    async def _call_with_structured_retry(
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
        wasted_cost_usd = 0.0
        current = request

        while attempts <= max_validation_retries:
            try:
                resp = await self._call_and_build_response(
                    model=model,
                    request=current,
                    response_schema=response_schema,
                )
                if wasted_cost_usd > 0.0:
                    # AT-101..103 (audit F-11): failed validation attempts
                    # still cost money — fold them into the reported
                    # breakdown.
                    resp = LLMResponse(
                        content=resp.content,
                        model_used=resp.model_used,
                        cost=CostBreakdown(
                            llm_usd=resp.cost.llm_usd + wasted_cost_usd,
                            total_usd=resp.cost.total_usd + wasted_cost_usd,
                            model_id=resp.cost.model_id,
                        ),
                        finish_reason=resp.finish_reason,
                        fallback_chain_used=resp.fallback_chain_used,
                    )
                return resp
            except LLMError as exc:
                is_validation = hasattr(exc, "envelope") and (
                    exc.envelope.code == "llm.validation_failed"
                )
                if is_validation and attempts < max_validation_retries:
                    attempts += 1
                    wasted_cost_usd += getattr(exc, "cost_usd", 0.0) or 0.0
                    # Doc #7 §20.2 (audit F-33): the retry must be a
                    # CORRECTIVE re-prompt, not a byte-identical resend
                    # (which at low temperature deterministically
                    # reproduces the same invalid output — paid twice).
                    corrective = {
                        "role": "user",
                        "content": (
                            "Your previous reply failed schema validation: "
                            f"{exc.envelope.message[:300]}. "
                            "Reply again with ONLY valid JSON matching the "
                            "requested schema — no prose, no code fences."
                        ),
                    }
                    current = current.model_copy(
                        update={"messages": [*current.messages, corrective]},
                    )
                    continue
                raise

        raise AssertionError("unreachable")  # pragma: no cover

    # -- LiteLLM call --------------------------------------------------------

    async def _call_litellm(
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
        """Call litellm.acompletion() and return (response, cost_usd)."""
        # Prepend "openrouter/" so LiteLLM routes through OpenRouter (ADR-0001).
        openrouter_model = f"openrouter/{model}"
        kwargs: dict[str, Any] = {
            "model": openrouter_model,
            "messages": messages,
            "temperature": temperature,
            "max_tokens": max_tokens,
            "timeout": int(timeout_s),
        }
        if tags:
            kwargs["metadata"] = {"tags": tags}
        # NOTE (audit F-12): response_format / JSON mode intentionally NOT
        # sent — not all OpenRouter models support it; validation happens
        # post-hoc via validate_structured_output (Doc #7 §20.2).
        if seed is not None:
            kwargs["seed"] = seed

        try:
            response = await litellm.acompletion(**kwargs)
        except Exception as exc:
            code = classify_litellm_error(exc)
            # Audit F-39: permanent failures must fail fast — auth and
            # bad-request errors can never succeed on another model behind
            # the same key, so walking the chain just burns time/money.
            retryable = code not in {
                "llm.context_too_long",
                "llm.auth_failed",
                "llm.bad_request",
            }
            raise LLMError(
                ErrorEnvelope(
                    code=code,
                    message=f"LiteLLM completion failed: {exc}",
                    severity="high",
                    retryable=retryable,
                    occurred_at=datetime.now(UTC),
                )
            ) from exc

        try:
            cost_usd = litellm.completion_cost(response)
        except Exception:
            # Audit F-34: unknown pricing must NOT silently count as
            # free — the Supervisor's cost-cap guard depends on this
            # accumulator. Surface it loudly for ops reconciliation.
            cost_usd = 0.0
            logger.warning(
                "llm_cost_unknown",
                model=model,
                hint="pricing missing in litellm map; spend under-reported",
            )
        return response, cost_usd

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

    async def _call_and_build_response(
        self,
        model: ModelId,
        request: LLMRequest,
        response_schema: type[StrictModel] | None,
    ) -> LLMResponse:
        """Execute a single LiteLLM call and build the response."""
        response, cost_usd = await self._call_litellm(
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
            validated = validate_structured_output(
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

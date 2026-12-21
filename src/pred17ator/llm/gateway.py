"""LLM Gateway -- OpenRouter primary + LiteLLM fallback chain.

Single entry point for all LLM calls. Uses LiteLLM for provider-agnostic
completion with OpenRouter slugs (default ``google/gemini-4-neon``),
iron-clad pre-flight budget checks, authoritative cost extraction (OpenRouter
``usage.cost`` -> LiteLLM price map -> verified local table -> fail-safe),
JSON repair, and structured-output validation.

References: PRD Tech Stack, HLD section 10, ADR-0009, ADR-0010,
Doc #7 section 20, Doc #9 section 6.
"""

from __future__ import annotations

from datetime import UTC, datetime
import math
from pathlib import Path
import re
import time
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
from pred17ator.models.errors import BudgetExceededError, ErrorEnvelope, LLMError

# Re-export request/response models for backward compatibility.
__all__ = ["MODEL_PRICING_PER_1M", "LLMGateway", "LLMRequest", "LLMResponse"]

logger = structlog.get_logger(__name__)

_CONFIG_DIR_HINT = "config"

# Verified OpenRouter USD pricing per 1,000,000 tokens: (prompt_usd, completion_usd).
# Used when OpenRouter omits usage.cost and litellm.completion_cost() lacks the slug.
MODEL_PRICING_PER_1M: dict[str, tuple[float, float]] = {
    "google/gemini-4-neon": (3.00, 15.00),
    "google/gemini-nano-banana-3": (1.50, 7.50),
    "google/gemini-2.5-flash": (0.30, 2.50),
    "google/gemini-2.5-pro": (1.25, 10.00),
    "anthropic/claude-sonnet-4": (3.00, 15.00),
}

_FALLBACK_RATE_PER_1M: tuple[float, float] = (3.00, 15.00)
_UNKNOWN_USAGE_FLOOR_USD: float = 0.001
_CORRECTIVE_ERROR_MAX_CHARS: int = 1000

_PYDANTIC_URL_RE = re.compile(r"\s*For further information visit https?://\S+", re.IGNORECASE)
_PYDANTIC_INPUT_RE = re.compile(r",?\s*input_value=.*?(?=,\s*input_type=|\])", re.DOTALL)


def _clean_validation_error(message: str, *, max_chars: int = _CORRECTIVE_ERROR_MAX_CHARS) -> str:
    """Strip noisy Pydantic ``input_value`` dumps and help URLs from error text."""
    cleaned = _PYDANTIC_URL_RE.sub("", message)
    cleaned = _PYDANTIC_INPUT_RE.sub("", cleaned)
    cleaned = " ".join(cleaned.split())
    if len(cleaned) > max_chars:
        return cleaned[: max_chars - 3].rstrip() + "..."
    return cleaned


def _build_corrective_retry_content(
    error_message: str,
    response_schema: type[StrictModel] | None,
) -> str:
    """Build an actionable corrective retry prompt with allowed schema keys."""
    cleaned = _clean_validation_error(error_message)
    schema_hint = ""
    if response_schema is not None:
        allowed_keys = sorted(response_schema.model_fields.keys())
        required_keys = sorted(
            name for name, field in response_schema.model_fields.items() if field.is_required()
        )
        schema_hint = (
            f" Allowed top-level JSON keys: {allowed_keys}. Required keys: {required_keys}."
        )
    return (
        f"Your previous reply failed schema validation: {cleaned}."
        f"{schema_hint} "
        "Reply again with ONLY valid JSON matching the requested schema — "
        "no prose, no code fences."
    )


def _as_real_number(value: Any) -> float | None:  # noqa: ANN401
    """Return *value* as a finite non-negative float, ignoring mocks/booleans."""
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        fval = float(value)
        if math.isfinite(fval) and fval >= 0.0:
            return fval
    return None


def _extract_usage_tokens(response: Any) -> tuple[int, int, int]:  # noqa: ANN401
    """Extract (prompt_tokens, completion_tokens, reasoning_tokens) safely."""
    usage = getattr(response, "usage", None)
    if usage is None:
        return 0, 0, 0

    def _get(obj: Any, key: str) -> Any:  # noqa: ANN401
        if isinstance(obj, dict):
            return obj.get(key)
        return getattr(obj, key, None)

    p_raw = _as_real_number(_get(usage, "prompt_tokens"))
    c_raw = _as_real_number(_get(usage, "completion_tokens"))
    prompt_tokens = int(p_raw) if p_raw is not None else 0
    completion_tokens = int(c_raw) if c_raw is not None else 0

    reasoning_tokens = 0
    details = _get(usage, "completion_tokens_details")
    if details is not None:
        r_raw = _as_real_number(_get(details, "reasoning_tokens"))
        if r_raw is not None:
            reasoning_tokens = int(r_raw)

    return prompt_tokens, completion_tokens, reasoning_tokens


def _extract_openrouter_cost(response: Any) -> float | None:  # noqa: ANN401
    """Read authoritative USD cost returned by OpenRouter ``usage.cost``."""
    usage = getattr(response, "usage", None)
    if usage is not None:
        raw = usage.get("cost") if isinstance(usage, dict) else getattr(usage, "cost", None)
        cost = _as_real_number(raw)
        if cost is not None:
            return cost

    hidden = getattr(response, "_hidden_params", None)
    if isinstance(hidden, dict):
        cost = _as_real_number(hidden.get("response_cost"))
        if cost is not None and cost > 0.0:
            return cost

    return None


def _estimate_cost_from_tokens(
    model: str,
    prompt_tokens: int,
    completion_tokens: int,
) -> float:
    """Estimate USD cost from token counts using our local verified table."""
    canonical = model.removeprefix("openrouter/")
    in_rate, out_rate = MODEL_PRICING_PER_1M.get(canonical, _FALLBACK_RATE_PER_1M)
    return (prompt_tokens * in_rate + completion_tokens * out_rate) / 1_000_000.0


class LLMGateway:
    """Single entry point for all LLM completions.

    Manages model routing, fallback chain traversal, structured-output
    validation, pre-flight budget enforcement, and exact cost tracking.

    Args:
        config: ConfigLoader or None (creates default pointing at
            ``config/``).
        cost_tracker: Optional CostTracker for pre-flight and per-call
            budget enforcement.
        thread_id: Optional campaign thread identifier for budget tracking.
    """

    def __init__(
        self,
        config: ConfigLoader | None = None,
        *,
        cost_tracker: Any | None = None,  # noqa: ANN401
        thread_id: str | None = None,
    ) -> None:
        """Initialise the gateway with a config loader and optional tracker."""
        if config is not None:
            self._config = config
        else:
            repo_root = Path(__file__).resolve().parents[3]
            self._config = ConfigLoader(
                config_dir=repo_root / _CONFIG_DIR_HINT,
            )
        self._models_cache: ModelsConfig | None = None
        self._fallback_chain = FallbackChain()
        self.cost_tracker: Any | None = cost_tracker
        self.thread_id: str | None = thread_id

    async def complete(
        self,
        request: LLMRequest,
        response_schema: type[StrictModel] | None = None,
        fallback_chain: list[str] | None = None,
    ) -> LLMResponse:
        """Execute an LLM completion with fallback chain and budget guard.

        Pre-flight checks ``cost_tracker.check_budget(thread_id)`` before every
        network call and records every paid call (including failed retries and
        exhausted fallbacks) immediately upon return.

        Args:
            request: Typed request envelope.
            response_schema: Optional Pydantic model for structured output.
            fallback_chain: Optional per-prompt chain overriding models.yaml.

        Returns:
            Typed response envelope with cost and fallback metadata.

        Raises:
            BudgetExceededError: Immediately if budget cap is reached.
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

    def _preflight_budget_check(self) -> None:
        """Block any paid LLM call before dispatch when budget is exhausted."""
        if self.cost_tracker is not None and self.thread_id is not None:
            self.cost_tracker.check_budget(self.thread_id)

    def _record_cost(
        self,
        *,
        agent: str,
        model: str,
        cost_usd: float,
        prompt_tokens: int,
        completion_tokens: int,
        latency_ms: int,
        status: str,
    ) -> None:
        """Record a paid LLM call into ``cost_tracker`` (if configured)."""
        if self.cost_tracker is None or self.thread_id is None:
            return
        try:
            self.cost_tracker.record_call(
                thread_id=self.thread_id,
                agent=agent,
                cost_usd=cost_usd,
                model=model,
                modality="text",
                prompt_tokens=prompt_tokens,
                completion_tokens=completion_tokens,
                latency_ms=latency_ms,
                status=status,
            )
        except TypeError:
            # Backward compatibility for minimal mock cost trackers in tests.
            self.cost_tracker.record_call(
                thread_id=self.thread_id,
                agent=agent,
                cost_usd=cost_usd,
            )

    async def _call_with_structured_retry(
        self,
        model: ModelId,
        request: LLMRequest,
        response_schema: type[StrictModel] | None,
        max_validation_retries: int,
    ) -> LLMResponse:
        """Call a single model, retrying on validation failure.

        Per Doc #7 section 20.2: on validation failure, trigger one corrective
        re-prompt on the same model before escalating. Wasted spend from failed
        attempts is already recorded in ``cost_tracker`` and folded into the
        returned ``CostBreakdown``.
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
            except BudgetExceededError:
                raise
            except LLMError as exc:
                is_validation = hasattr(exc, "envelope") and (
                    exc.envelope.code == "llm.validation_failed"
                )
                if is_validation and attempts < max_validation_retries:
                    attempts += 1
                    wasted_cost_usd += getattr(exc, "cost_usd", 0.0) or 0.0
                    corrective = {
                        "role": "user",
                        "content": _build_corrective_retry_content(
                            exc.envelope.message,
                            response_schema,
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
        *,
        model: ModelId,
        messages: list[dict[str, str]],
        temperature: float,
        max_tokens: int,
        timeout_s: float,
        tags: list[str],
        response_schema_name: str | None = None,
        seed: int | None = None,
        json_mode: bool = False,
        reasoning_effort: str | None = "low",
    ) -> tuple[Any, float, int, int, int]:
        """Call ``litellm.acompletion()`` with pre-flight budget guard.

        Returns:
            Tuple of ``(response, cost_usd, prompt_tokens, completion_tokens, latency_ms)``.
        """
        # Iron-clad pre-flight budget check before every API call.
        self._preflight_budget_check()

        openrouter_model = model if model.startswith("openrouter/") else f"openrouter/{model}"
        kwargs: dict[str, Any] = {
            "model": openrouter_model,
            "messages": messages,
            "temperature": temperature,
            "max_tokens": max_tokens,
            "timeout": int(timeout_s),
            "extra_body": {"usage": {"include": True}},
        }
        if tags:
            kwargs["metadata"] = {"tags": tags}
        if json_mode:
            kwargs["response_format"] = {"type": "json_object"}
        if reasoning_effort is not None:
            kwargs["reasoning_effort"] = reasoning_effort
        if seed is not None:
            kwargs["seed"] = seed

        t0 = time.monotonic()
        try:
            response = await litellm.acompletion(**kwargs)
        except Exception as exc:
            code = classify_litellm_error(exc)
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

        latency_ms = int((time.monotonic() - t0) * 1000)
        prompt_tokens, completion_tokens, _reasoning_tokens = _extract_usage_tokens(response)
        cost_usd = self._extract_cost_usd(
            response=response,
            model=model,
            prompt_tokens=prompt_tokens,
            completion_tokens=completion_tokens,
        )
        return response, cost_usd, prompt_tokens, completion_tokens, latency_ms

    @staticmethod
    def _extract_cost_usd(
        *,
        response: Any,  # noqa: ANN401
        model: str,
        prompt_tokens: int,
        completion_tokens: int,
    ) -> float:
        """Compute authoritative USD cost, never silently falling back to $0 on real spend."""
        # 1. Authoritative OpenRouter usage.cost (requested via extra_body).
        openrouter_cost = _extract_openrouter_cost(response)
        if openrouter_cost is not None:
            return openrouter_cost

        # 2. LiteLLM built-in price map (also respects mocked completion_cost in tests).
        litellm_failed = False
        try:
            litellm_cost = _as_real_number(litellm.completion_cost(response))
            if litellm_cost is not None and litellm_cost > 0.0:
                return litellm_cost
            if litellm_cost is not None and prompt_tokens == 0 and completion_tokens == 0:
                return litellm_cost
        except Exception:
            litellm_failed = True

        # 3. Verified local token pricing table (handles google/gemini-4-neon etc.).
        if prompt_tokens > 0 or completion_tokens > 0:
            est = _estimate_cost_from_tokens(model, prompt_tokens, completion_tokens)
            logger.debug(
                "llm_cost_estimated_from_table",
                model=model,
                prompt_tokens=prompt_tokens,
                completion_tokens=completion_tokens,
                cost_usd=round(est, 6),
            )
            return est

        # 4. Conservative floor if litellm failed and usage tokens were absent.
        if litellm_failed:
            logger.warning(
                "llm_cost_fallback_floor",
                model=model,
                floor_usd=_UNKNOWN_USAGE_FLOOR_USD,
            )
            return _UNKNOWN_USAGE_FLOOR_USD

        return 0.0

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
        """Execute a single LiteLLM call, record spend immediately, and validate."""
        response, cost_usd, prompt_tokens, completion_tokens, latency_ms = await self._call_litellm(
            model=model,
            messages=request.messages,
            temperature=request.temperature,
            max_tokens=request.max_tokens,
            timeout_s=request.timeout_s,
            tags=request.tags,
            response_schema_name=request.response_schema_name,
            seed=request.seed,
            json_mode=response_schema is not None,
            reasoning_effort=request.reasoning_effort,
        )

        agent_tag = request.tags[0] if request.tags else "unknown"
        raw_content: str = response.choices[0].message.content or ""
        finish_reason_raw: str = response.choices[0].finish_reason or ""
        finish_reason = map_finish_reason(finish_reason_raw)

        if response_schema is not None:
            try:
                validated = validate_structured_output(
                    raw_content,
                    response_schema,
                    cost_usd=cost_usd,
                )
            except LLMError:
                # Always record paid call even when structured validation fails.
                self._record_cost(
                    agent=agent_tag,
                    model=model,
                    cost_usd=cost_usd,
                    prompt_tokens=prompt_tokens,
                    completion_tokens=completion_tokens,
                    latency_ms=latency_ms,
                    status="validation_failed",
                )
                raise
            content: str | dict[str, Any] = validated
        else:
            content = raw_content

        self._record_cost(
            agent=agent_tag,
            model=model,
            cost_usd=cost_usd,
            prompt_tokens=prompt_tokens,
            completion_tokens=completion_tokens,
            latency_ms=latency_ms,
            status="ok",
        )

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

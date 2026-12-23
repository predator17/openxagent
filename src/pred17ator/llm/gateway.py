"""LLM Gateway -- Dual Provider (OpenRouter + Direct Google Gemini API) via LiteLLM.

Single entry point for all LLM calls. Supports both OpenRouter slugs
(default ``google/gemini-4-neon``) and Direct Google Gemini API
(``gemini/gemini-4-neon``), maximum-by-default thinking depth (``"max"`` ->
``"xhigh"`` on Gemini 4 Neon / Hydrogen, ``"high"`` on Gemini 4 Carbon /
Gemini 3*, and native ``"max"`` via ``extra_body.reasoning.effort`` on
OpenRouter models declaring ``"max"``), automatic ``max_tokens`` & timeout
floor bumping so thinking tokens never starve JSON output, iron-clad
pre-flight budget checks, authoritative cost extraction, server-side
``<thinking>`` tag stripping, and structured-output validation.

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
    LLMProvider,
    LLMRequest,
    LLMResponse,
    ReasoningEffort,
    StreamDeltaBuffer,
    build_streamed_response,
    extract_thinking_delta,
    extract_usage_cost_from_chunk,
    is_async_stream,
    is_streaming_unsupported_error,
    map_finish_reason,
    strip_thinking_tags,
    validate_structured_output,
)
from pred17ator.llm.catalog import (
    resolve_effective_thinking_level,
    strip_model_prefixes,
)
from pred17ator.models.activity import (
    current_activity_node,
    emit_activity,
    has_activity_listener,
)
from pred17ator.models.base import CostBreakdown, ModelId, StrictModel
from pred17ator.models.errors import BudgetExceededError, ErrorEnvelope, LLMError
from pred17ator.settings import resolve_gemini_api_key, resolve_openrouter_api_key

# Re-export request/response models for backward compatibility.
__all__ = [
    "MODEL_PRICING_PER_1M",
    "LLMGateway",
    "LLMProvider",
    "LLMRequest",
    "LLMResponse",
    "ReasoningEffort",
    "resolve_effective_thinking_level",
]

logger = structlog.get_logger(__name__)

_CONFIG_DIR_HINT = "config"
_DEFAULT_NEON_SLUGS: frozenset[str] = frozenset(
    {"google/gemini-4-neon", "gemini-4-neon", "gemini/gemini-4-neon"}
)

# Verified USD pricing per 1,000,000 tokens: (prompt_usd, completion_usd).
# Indexed by bare canonical slug AND openrouter slug for direct + gateway lookups.
MODEL_PRICING_PER_1M: dict[str, tuple[float, float]] = {
    "google/gemini-4-neon": (3.00, 15.00),
    "gemini-4-neon": (3.00, 15.00),
    "google/gemini-4-hydrogen": (1.50, 7.50),
    "gemini-4-hydrogen": (1.50, 7.50),
    "google/gemini-helium": (1.50, 7.50),
    "gemini-4-helium": (1.50, 7.50),
    "gemini-helium": (1.50, 7.50),
    "google/gemini-4-carbon": (4.00, 20.00),
    "gemini-4-carbon": (4.00, 20.00),
    "google/gemini-4-argon": (4.00, 20.00),
    "gemini-4-argon": (4.00, 20.00),
    "google/gemini-3.8-flash": (0.825, 4.125),
    "gemini-3.8-flash": (0.825, 4.125),
    "google/gemini-3.1-pro-preview": (2.00, 12.00),
    "gemini-3.1-pro-preview": (2.00, 12.00),
    "google/gemini-nano-banana-3": (1.50, 7.50),
    "gemini-nano-banana-3": (1.50, 7.50),
    "google/gemini-omni-1.2-flash": (1.50, 9.00),
    "gemini-omni-1.2-flash": (1.50, 9.00),
    "google/gemini-2.5-flash": (0.30, 2.50),
    "gemini-2.5-flash": (0.30, 2.50),
    "google/gemini-2.5-pro": (1.25, 10.00),
    "gemini-2.5-pro": (1.25, 10.00),
    "anthropic/claude-sonnet-4": (3.00, 15.00),
    "anthropic/claude-opus-5.6": (15.00, 75.00),
    "anthropic/claude-sonnet-5.6": (3.00, 15.00),
}

_FALLBACK_RATE_PER_1M: tuple[float, float] = (3.00, 15.00)
_UNKNOWN_USAGE_FLOOR_USD: float = 0.001
_CORRECTIVE_ERROR_MAX_CHARS: int = 1000

# Thinking tokens share max_tokens / maxOutputTokens on Gemini 4 & frontier models.
_XHIGH_MIN_MAX_TOKENS = 32_768
_XHIGH_MIN_TIMEOUT_S = 240.0
_HIGH_MIN_MAX_TOKENS = 16_384
_HIGH_MIN_TIMEOUT_S = 120.0
_DIRECT_GEMINI_MAX_OUTPUT_CAP = 65_536
_TRUNCATION_MAX_TOKENS_CAP = 65_536
_TRUNCATION_REASONING_RATIO = 0.80
_TRUNCATION_MAX_STRUCTURED_RETRIES = 2

_EFFORT_STEP_DOWN: dict[str, ReasoningEffort] = {
    "max": "high",
    "xhigh": "high",
    "high": "medium",
    "medium": "low",
    "low": "low",
}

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


def _build_truncation_retry_content(
    error_message: str,
    response_schema: type[StrictModel] | None,
) -> str:
    """Build a concise-JSON retry nudge after reasoning exhausted output tokens."""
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
        f"Your previous response was truncated ({cleaned}) because reasoning exhausted the "
        f"output token budget.{schema_hint} Keep your internal reasoning brief and reply "
        "immediately with ONLY a concise, complete, valid JSON object — no prose, no code fences."
    )


def _compute_effective_limits(
    *,
    active_provider: LLMProvider,
    effective_effort: str | None,
    max_tokens: int,
    timeout_s: float,
) -> tuple[int, float]:
    """Compute effective ``(max_tokens, timeout_s)`` honoring thinking floors and caps."""
    effective_max_tokens = max_tokens
    effective_timeout_s = timeout_s
    if effective_effort in {"xhigh", "max"}:
        effective_max_tokens = max(max_tokens, _XHIGH_MIN_MAX_TOKENS)
        effective_timeout_s = max(timeout_s, _XHIGH_MIN_TIMEOUT_S)
    elif effective_effort == "high":
        effective_max_tokens = max(max_tokens, _HIGH_MIN_MAX_TOKENS)
        effective_timeout_s = max(timeout_s, _HIGH_MIN_TIMEOUT_S)
    if active_provider == "gemini":
        effective_max_tokens = min(effective_max_tokens, _DIRECT_GEMINI_MAX_OUTPUT_CAP)
    return effective_max_tokens, effective_timeout_s


def _step_down_reasoning_effort(effort: str | None) -> ReasoningEffort:
    """Step reasoning effort down one notch so thinking cannot starve JSON again."""
    if effort is None:
        return "high"
    return _EFFORT_STEP_DOWN.get(effort, "medium")


def _is_truncation_validation_error(exc: LLMError) -> bool:
    """Return ``True`` when a structured validation failure was caused by token truncation."""
    if getattr(exc, "finish_reason", None) == "length":
        return True
    empty_content = bool(getattr(exc, "empty_content", False))
    reasoning_tokens = int(getattr(exc, "reasoning_tokens", 0) or 0)
    max_tokens = int(getattr(exc, "max_tokens", 0) or 0)
    return (
        empty_content
        and max_tokens > 0
        and reasoning_tokens >= _TRUNCATION_REASONING_RATIO * max_tokens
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
    if reasoning_tokens == 0:
        t_raw = _as_real_number(_get(usage, "thoughts_token_count"))
        if t_raw is not None:
            reasoning_tokens = int(t_raw)

    # Ensure billable output tokens never undercount reasoning tokens.
    billable_completion = max(completion_tokens, reasoning_tokens)
    return prompt_tokens, billable_completion, reasoning_tokens


def _extract_openrouter_cost(response: Any) -> float | None:  # noqa: ANN401
    """Read authoritative USD cost returned by OpenRouter ``usage.cost``."""
    usage = getattr(response, "usage", None)
    if usage is not None:
        raw = usage.get("cost") if isinstance(usage, dict) else getattr(usage, "cost", None)
        if raw is None and not isinstance(usage, dict):
            extra = getattr(usage, "model_extra", None)
            if isinstance(extra, dict):
                raw = extra.get("cost")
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
    canonical = model.removeprefix("openrouter/").removeprefix("gemini/")
    bare = strip_model_prefixes(model)
    rates = (
        MODEL_PRICING_PER_1M.get(canonical)
        or MODEL_PRICING_PER_1M.get(bare)
        or _FALLBACK_RATE_PER_1M
    )
    in_rate, out_rate = rates
    return (prompt_tokens * in_rate + completion_tokens * out_rate) / 1_000_000.0


def _normalize_litellm_model(model: str, provider: LLMProvider) -> str:
    """Build the provider-prefixed LiteLLM model string."""
    cleaned = model.strip()
    if provider == "gemini":
        bare = strip_model_prefixes(cleaned)
        return f"gemini/{bare}"
    if cleaned.startswith("openrouter/"):
        return cleaned
    if cleaned.startswith("gemini/"):
        cleaned = f"google/{cleaned.removeprefix('gemini/')}"
    elif "/" not in cleaned and cleaned.startswith("gemini-"):
        cleaned = f"google/{cleaned}"
    return f"openrouter/{cleaned}"


def _resolve_provider_api_key(provider: LLMProvider, explicit: str | None) -> str | None:
    """Resolve explicit or environment API key for *provider* without logging secrets."""
    if provider == "gemini":
        return resolve_gemini_api_key(explicit=explicit)
    return resolve_openrouter_api_key(explicit=explicit)


class LLMGateway:
    """Single entry point for all LLM completions (OpenRouter + Direct Gemini API).

    Manages provider routing, maximum-first thinking levels, model override,
    fallback chain traversal, structured-output validation, pre-flight budget
    enforcement, and exact cost tracking.

    Args:
        config: ConfigLoader or None (creates default pointing at ``config/``).
        cost_tracker: Optional CostTracker for pre-flight and per-call
            budget enforcement.
        thread_id: Optional campaign thread identifier for budget tracking.
        provider: Active LLM provider (``"openrouter"`` | ``"gemini"``).
        model_override: Optional reasoning model override applied when agents
            request the default Neon model.
        thinking_level: Default thinking level (defaults to ``"max"``).
        api_key: Optional explicit API key override for the active provider.
    """

    def __init__(
        self,
        config: ConfigLoader | None = None,
        *,
        cost_tracker: Any | None = None,  # noqa: ANN401
        thread_id: str | None = None,
        provider: LLMProvider = "openrouter",
        model_override: str | None = None,
        thinking_level: ReasoningEffort = "max",
        api_key: str | None = None,
    ) -> None:
        """Initialise the gateway with config, provider, and thinking-level defaults."""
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
        self.provider: LLMProvider = provider
        self.model_override: str | None = model_override
        self.thinking_level: ReasoningEffort = thinking_level
        self.api_key: str | None = api_key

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
        """
        primary_model = request.model_id
        if self.model_override and request.model_id in _DEFAULT_NEON_SLUGS:
            primary_model = self.model_override

        config_chain = self._resolve_fallback_chain(
            prompt_chain=fallback_chain,
        )
        fallback_models = [m for m in config_chain if m != primary_model]
        chain = [primary_model, *fallback_models]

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
        """Call a single model, retrying on validation failure or token truncation."""
        attempts = 0
        wasted_cost_usd = 0.0
        current = request
        effective_max_retries = max_validation_retries
        truncation_bonus_granted = False

        while attempts <= effective_max_retries:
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
                is_truncated = is_validation and _is_truncation_validation_error(exc)
                if is_truncated and max_validation_retries > 0 and not truncation_bonus_granted:
                    truncation_bonus_granted = True
                    effective_max_retries = max(
                        effective_max_retries, _TRUNCATION_MAX_STRUCTURED_RETRIES
                    )
                if is_validation and attempts < effective_max_retries:
                    attempts += 1
                    wasted_cost_usd += getattr(exc, "cost_usd", 0.0) or 0.0
                    agent_tag = current.tags[0] if current.tags else "unknown"
                    resolved_node = current_activity_node() or (
                        agent_tag if agent_tag != "unknown" else None
                    )
                    if is_truncated:
                        prior_max_tokens = max(
                            current.max_tokens,
                            int(getattr(exc, "max_tokens", 0) or 0),
                        )
                        next_max_tokens = min(
                            max(prior_max_tokens, _XHIGH_MIN_MAX_TOKENS) * 2,
                            _TRUNCATION_MAX_TOKENS_CAP,
                        )
                        prior_effort = (
                            getattr(exc, "effective_effort", None)
                            or current.reasoning_effort
                            or self.thinking_level
                        )
                        next_effort = _step_down_reasoning_effort(prior_effort)
                        emit_activity(
                            "retry_notice",
                            (
                                "Token budget exhausted during reasoning — retrying with "
                                "expanded max_tokens and stepped-down thinking"
                            ),
                            node=resolved_node,
                            detail=(
                                f"max_tokens {prior_max_tokens}->{next_max_tokens} · "
                                f"thinking {prior_effort}->{next_effort}"
                            ),
                            meta={
                                "model": model,
                                "attempt": attempts,
                                "max_retries": effective_max_retries,
                                "reason": "token_truncation",
                                "finish_reason": getattr(exc, "finish_reason", None),
                                "reasoning_tokens": int(getattr(exc, "reasoning_tokens", 0) or 0),
                                "previous_max_tokens": prior_max_tokens,
                                "next_max_tokens": next_max_tokens,
                                "previous_effort": prior_effort,
                                "next_effort": next_effort,
                                "agent": agent_tag,
                            },
                        )
                        corrective = {
                            "role": "user",
                            "content": _build_truncation_retry_content(
                                exc.envelope.message,
                                response_schema,
                            ),
                        }
                        current = current.model_copy(
                            update={
                                "max_tokens": next_max_tokens,
                                "reasoning_effort": next_effort,
                                "messages": [*current.messages, corrective],
                            },
                        )
                    else:
                        emit_activity(
                            "retry_notice",
                            f"Retrying structured output ({attempts}/{effective_max_retries})",
                            node=resolved_node,
                            detail=_clean_validation_error(exc.envelope.message, max_chars=240),
                            meta={
                                "model": model,
                                "attempt": attempts,
                                "max_retries": effective_max_retries,
                                "reason": "validation_failed",
                                "agent": agent_tag,
                            },
                        )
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

    def _build_litellm_kwargs(
        self,
        *,
        model: ModelId,
        active_provider: LLMProvider,
        litellm_model: str,
        effective_effort: str | None,
        messages: list[dict[str, str]],
        temperature: float,
        max_tokens: int,
        timeout_s: float,
        tags: list[str],
        seed: int | None,
        json_mode: bool,
    ) -> dict[str, Any]:
        """Build provider-aware LiteLLM completion kwargs with thinking token/timeout floors."""
        effective_max_tokens, effective_timeout_s = _compute_effective_limits(
            active_provider=active_provider,
            effective_effort=effective_effort,
            max_tokens=max_tokens,
            timeout_s=timeout_s,
        )

        kwargs: dict[str, Any] = {
            "model": litellm_model,
            "messages": messages,
            "max_tokens": effective_max_tokens,
            "timeout": int(effective_timeout_s),
        }

        if active_provider == "openrouter":
            kwargs["temperature"] = temperature
            extra_body: dict[str, Any] = {"usage": {"include": True}}
            if effective_effort == "max":
                # Bypass LiteLLM 1.114.2's OpenrouterConfig downgrade ("max" -> "xhigh").
                extra_body["reasoning"] = {"effort": "max"}
            elif effective_effort is not None:
                kwargs["reasoning_effort"] = effective_effort
            kwargs["extra_body"] = extra_body
        else:
            # Direct Google Gemini API via LiteLLM gemini/<id>:
            # Omit OpenRouter-only extra_body.usage and deprecated temperature on Gemini 3+/4.
            bare = strip_model_prefixes(model)
            if not bare.startswith(("gemini-3", "gemini-4")):
                kwargs["temperature"] = temperature
            if effective_effort is not None:
                kwargs["reasoning_effort"] = effective_effort

        api_key = _resolve_provider_api_key(active_provider, self.api_key)
        if api_key is not None:
            kwargs["api_key"] = api_key

        if tags:
            kwargs["metadata"] = {"tags": tags}
        if json_mode:
            kwargs["response_format"] = {"type": "json_object"}
        if seed is not None:
            kwargs["seed"] = seed
        return kwargs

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
        reasoning_effort: str | None = None,
        provider: LLMProvider | None = None,
    ) -> tuple[Any, float, int, int, int]:
        """Call ``litellm.acompletion()`` with pre-flight budget guard.

        Returns:
            Tuple of ``(response, cost_usd, prompt_tokens, completion_tokens, latency_ms)``.
        """
        # Iron-clad pre-flight budget check before every API call.
        self._preflight_budget_check()

        active_provider: LLMProvider = provider or self.provider
        litellm_model = _normalize_litellm_model(model, active_provider)
        requested_effort = reasoning_effort if reasoning_effort is not None else self.thinking_level
        effective_effort = resolve_effective_thinking_level(
            model,
            requested_effort,
            provider=active_provider,
        )
        kwargs = self._build_litellm_kwargs(
            model=model,
            active_provider=active_provider,
            litellm_model=litellm_model,
            effective_effort=effective_effort,
            messages=messages,
            temperature=temperature,
            max_tokens=max_tokens,
            timeout_s=timeout_s,
            tags=tags,
            seed=seed,
            json_mode=json_mode,
        )

        agent_tag = tags[0] if tags else "unknown"
        resolved_node = current_activity_node() or (agent_tag if agent_tag != "unknown" else None)
        want_stream = has_activity_listener()

        emit_activity(
            "llm_start",
            f"Calling {model}",
            node=resolved_node,
            detail=f"{active_provider} · thinking={effective_effort or 'none'}",
            meta={
                "model": model,
                "provider": active_provider,
                "thinking_level": effective_effort or "none",
                "agent": agent_tag,
            },
        )

        t0 = time.monotonic()
        did_stream = False
        try:
            raw_response = await self._dispatch_litellm(
                kwargs=kwargs,
                want_stream=want_stream,
                model=model,
                provider=active_provider,
            )
            if is_async_stream(raw_response):
                did_stream = True
                response = await self._consume_stream(
                    raw_response,
                    model=model,
                    litellm_model=litellm_model,
                    provider=active_provider,
                    agent=agent_tag,
                    node=resolved_node,
                )
            else:
                response = raw_response
                if want_stream:
                    self._emit_non_stream_thinking(
                        response,
                        model=model,
                        provider=active_provider,
                        agent=agent_tag,
                        node=resolved_node,
                    )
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
        prompt_tokens, completion_tokens, reasoning_tokens = _extract_usage_tokens(response)
        cost_usd = self._extract_cost_usd(
            response=response,
            model=model,
            prompt_tokens=prompt_tokens,
            completion_tokens=completion_tokens,
        )
        emit_activity(
            "llm_done",
            f"Completed {model}",
            node=resolved_node,
            detail=f"{prompt_tokens + completion_tokens:,} tok · {latency_ms}ms · ${cost_usd:.4f}",
            meta={
                "model": model,
                "provider": active_provider,
                "agent": agent_tag,
                "prompt_tokens": prompt_tokens,
                "completion_tokens": completion_tokens,
                "reasoning_tokens": reasoning_tokens,
                "latency_ms": latency_ms,
                "cost_usd": cost_usd,
                "streamed": did_stream,
            },
        )
        return response, cost_usd, prompt_tokens, completion_tokens, latency_ms

    @staticmethod
    async def _dispatch_litellm(
        *,
        kwargs: dict[str, Any],
        want_stream: bool,
        model: ModelId,
        provider: LLMProvider,
    ) -> Any:  # noqa: ANN401
        """Invoke ``litellm.acompletion``, falling back to non-streaming if unsupported."""
        if not want_stream:
            return await litellm.acompletion(**kwargs)
        stream_kwargs = {
            **kwargs,
            "stream": True,
            "stream_options": {"include_usage": True},
        }
        try:
            return await litellm.acompletion(**stream_kwargs)
        except Exception as stream_exc:
            if is_streaming_unsupported_error(stream_exc):
                logger.debug(
                    "llm_streaming_unsupported_fallback",
                    model=model,
                    provider=provider,
                    error=str(stream_exc)[:200],
                )
                return await litellm.acompletion(**kwargs)
            raise

    @staticmethod
    def _emit_non_stream_thinking(
        response: Any,  # noqa: ANN401
        *,
        model: str,
        provider: LLMProvider,
        agent: str,
        node: str | None,
    ) -> None:
        """Emit a single ``thinking_delta`` if a non-streamed response carries reasoning text."""
        choices = getattr(response, "choices", None)
        if not isinstance(choices, list) or not choices:
            return
        msg = getattr(choices[0], "message", None)
        thinking = extract_thinking_delta(msg)
        if thinking:
            emit_activity(
                "thinking_delta",
                f"{agent} thinking",
                node=node,
                delta=thinking,
                meta={"model": model, "provider": provider, "agent": agent},
            )

    @staticmethod
    async def _consume_stream(
        stream: Any,  # noqa: ANN401
        *,
        model: str,
        litellm_model: str,
        provider: LLMProvider,
        agent: str,
        node: str | None,
    ) -> Any:  # noqa: ANN401
        """Consume a LiteLLM async stream, emitting throttled thinking & token deltas."""
        meta = {"model": model, "provider": provider, "agent": agent}
        thinking_buf = StreamDeltaBuffer(
            kind="thinking_delta",
            title=f"{agent} thinking",
            node=node,
            meta=meta,
        )
        token_buf = StreamDeltaBuffer(
            kind="token_delta",
            title=f"{agent} generating",
            node=node,
            meta=meta,
        )

        content_parts: list[str] = []
        thinking_parts: list[str] = []
        finish_reason = ""
        final_usage: Any = None
        final_model = litellm_model
        hidden_params: dict[str, Any] = {}

        try:
            async for chunk in stream:
                chunk_model = (
                    chunk.get("model") if isinstance(chunk, dict) else getattr(chunk, "model", None)
                )
                if isinstance(chunk_model, str) and chunk_model:
                    final_model = chunk_model

                chunk_usage = (
                    chunk.get("usage") if isinstance(chunk, dict) else getattr(chunk, "usage", None)
                )
                if chunk_usage is not None:
                    final_usage = chunk_usage

                chunk_cost = extract_usage_cost_from_chunk(chunk)
                if chunk_cost is not None:
                    hidden_params["response_cost"] = chunk_cost

                choices = (
                    chunk.get("choices")
                    if isinstance(chunk, dict)
                    else getattr(chunk, "choices", None)
                )
                if not isinstance(choices, list) or not choices:
                    continue

                choice = choices[0]
                fr = (
                    choice.get("finish_reason")
                    if isinstance(choice, dict)
                    else getattr(choice, "finish_reason", None)
                )
                if isinstance(fr, str) and fr:
                    finish_reason = fr

                delta = (
                    choice.get("delta")
                    if isinstance(choice, dict)
                    else getattr(choice, "delta", None)
                )
                if delta is None:
                    continue

                thought = extract_thinking_delta(delta)
                if thought:
                    thinking_parts.append(thought)
                    thinking_buf.push(thought)

                text = (
                    delta.get("content")
                    if isinstance(delta, dict)
                    else getattr(delta, "content", None)
                )
                if isinstance(text, str) and text:
                    # Flush any remaining reasoning text cleanly before content begins.
                    thinking_buf.flush()
                    content_parts.append(text)
                    token_buf.push(text)
        finally:
            thinking_buf.flush()
            token_buf.flush()

        return build_streamed_response(
            content="".join(content_parts),
            reasoning_content="".join(thinking_parts),
            finish_reason=finish_reason or "stop",
            model=final_model,
            usage=final_usage,
            hidden_params=hidden_params,
        )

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

        # 3. Verified local token pricing table (handles Gemini 4 Neon / Hydrogen / Carbon / etc.).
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
            provider=request.provider,
        )

        agent_tag = request.tags[0] if request.tags else "unknown"
        choices = getattr(response, "choices", None)
        if not isinstance(choices, list) or not choices:
            raise LLMError(
                ErrorEnvelope(
                    code="llm.provider_error",
                    message=f"LLM provider returned empty choices for model '{model}'",
                    severity="high",
                    retryable=True,
                    occurred_at=datetime.now(UTC),
                )
            )
        first_choice = choices[0]
        choice_msg = getattr(first_choice, "message", None)
        choice_content = getattr(choice_msg, "content", None) if choice_msg is not None else None
        raw_content: str = strip_thinking_tags(choice_content or "").strip()
        finish_reason_raw: str = getattr(first_choice, "finish_reason", None) or ""
        finish_reason = map_finish_reason(finish_reason_raw)

        if response_schema is not None:
            active_provider: LLMProvider = request.provider or self.provider
            requested_effort = (
                request.reasoning_effort
                if request.reasoning_effort is not None
                else self.thinking_level
            )
            effective_effort = resolve_effective_thinking_level(
                model,
                requested_effort,
                provider=active_provider,
            )
            effective_max_tokens, _ = _compute_effective_limits(
                active_provider=active_provider,
                effective_effort=effective_effort,
                max_tokens=request.max_tokens,
                timeout_s=request.timeout_s,
            )
            _, _, reasoning_tokens = _extract_usage_tokens(response)
            try:
                validated = validate_structured_output(
                    raw_content,
                    response_schema,
                    cost_usd=cost_usd,
                    finish_reason=finish_reason,
                    reasoning_tokens=reasoning_tokens,
                    max_tokens=effective_max_tokens,
                )
            except LLMError as exc:
                exc.finish_reason = finish_reason  # type: ignore[attr-defined]
                exc.reasoning_tokens = reasoning_tokens  # type: ignore[attr-defined]
                exc.max_tokens = effective_max_tokens  # type: ignore[attr-defined]
                exc.empty_content = not raw_content  # type: ignore[attr-defined]
                exc.effective_effort = effective_effort  # type: ignore[attr-defined]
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

"""LLM-based PII moderation pass (P-28 prompt).

Extracted from ``memory/pii.py`` to keep file sizes under the
300-line Doc #6 limit.

Catches residual ambiguities missed by regex and NER passes using
an LLM call with the P-28 prompt.

References:
    - Doc #12 ss13.2
    - Doc #8 ss13.12 (P-28 prompt)
"""

from __future__ import annotations

import json
from typing import TYPE_CHECKING, Any

import structlog

if TYPE_CHECKING:
    from openxagent.config.models import ModelsConfig

logger = structlog.get_logger()


class LLMModerationPass:
    """LLM-based PII moderation via P-28 prompt.

    Catches residual ambiguities missed by regex and NER.
    """

    _PROMPT_ID = "P-28.memory.pii_redact"

    def __init__(
        self,
        gateway: Any | None = None,  # noqa: ANN401
        prompt_loader: Any | None = None,  # noqa: ANN401
        models_config: ModelsConfig | None = None,
    ) -> None:
        """Initialise with gateway, prompt loader, and optional config.

        Args:
            gateway: LLMGateway for structured output generation.
            prompt_loader: PromptLoader for P-28 prompt.
            models_config: Optional ModelsConfig; when provided with
                a ``memory_pii`` entry, its model/temperature/max_tokens
                take precedence over prompt metadata fallback_chain.
        """
        self._gateway = gateway
        self._prompt_loader = prompt_loader
        self._models_config = models_config

    async def redact(
        self,
        text: str,
        context: dict[str, Any] | None = None,
    ) -> str:
        """Return *text* with LLM-detected PII redacted."""
        if not text or self._gateway is None:
            return text
        language = "en"
        if context and "language" in context:
            language = context["language"]
        try:
            return await self._call_llm(text, language)
        except Exception:
            logger.warning("LLM moderation pass failed, skipping")
            return text

    def _resolve_model_id(self) -> str:
        """Resolve model from ModelsConfig or prompt metadata fallback."""
        if self._models_config is not None and "memory_pii" in self._models_config.agents:
            return self._models_config.agents["memory_pii"].model
        if self._prompt_loader is not None:
            try:
                pf = self._prompt_loader.load(self._PROMPT_ID)
                if pf.fallback_chain:
                    return str(pf.fallback_chain[0])
            except Exception:  # nosec B110
                logger.debug("Failed to resolve model from prompt metadata")
        return "google/gemini-4-neon"

    async def _call_llm(self, text: str, language: str) -> str:
        """Execute LLM call for PII moderation."""
        if self._prompt_loader is None:
            return text
        rendered = self._prompt_loader.render(
            self._PROMPT_ID,
            text=text,
            language=language,
        )
        messages = [{"role": m.role, "content": m.content} for m in rendered.messages]

        from openxagent.llm._gateway_types import LLMRequest, parse_llm_json  # noqa: PLC0415

        model_id = self._resolve_model_id()
        temperature = 0.0
        max_tokens = 800
        if self._models_config is not None and "memory_pii" in self._models_config.agents:
            entry = self._models_config.agents["memory_pii"]
            temperature = entry.temperature
            max_tokens = entry.max_tokens

        request = LLMRequest(
            messages=messages,
            model_id=model_id,
            temperature=temperature,
            max_tokens=max_tokens,
        )
        response = await self._gateway.complete(request)  # type: ignore[union-attr]

        content = response.content
        if isinstance(content, str):
            try:
                parsed = parse_llm_json(content)
            except json.JSONDecodeError:
                return text
            if isinstance(parsed, dict):
                return str(parsed.get("text", text))
            return text
        if isinstance(content, dict):
            return str(content.get("text", text))
        return text

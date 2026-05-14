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
from typing import Any

import structlog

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
    ) -> None:
        """Initialise with gateway and prompt loader."""
        self._gateway = gateway
        self._prompt_loader = prompt_loader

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
        """Resolve model from prompt metadata fallback chain."""
        if self._prompt_loader is not None:
            try:
                pf = self._prompt_loader.load(self._PROMPT_ID)
                if pf.fallback_chain:
                    return str(pf.fallback_chain[0])
            except Exception:  # nosec B110
                logger.debug("Failed to resolve model from prompt metadata")
        # TODO(TASK-025): Read default model from ModelsConfig.defaults.model
        # once config wiring is complete. Fallback to x-ai/grok-4 matches
        # config/models.yaml defaults.
        return "x-ai/grok-4"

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

        from pred17ator.llm._gateway_types import LLMRequest  # noqa: PLC0415

        model_id = self._resolve_model_id()
        request = LLMRequest(
            messages=messages,
            model_id=model_id,
            temperature=0.0,
            max_tokens=800,
        )
        response = await self._gateway.complete(request)  # type: ignore[union-attr]

        content = response.content
        if isinstance(content, str):
            try:
                parsed: dict[str, Any] = json.loads(content)
                return str(parsed.get("text", text))
            except json.JSONDecodeError:
                return text
        if isinstance(content, dict):
            return str(content.get("text", text))
        return text

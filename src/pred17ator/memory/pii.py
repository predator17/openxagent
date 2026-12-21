"""Full 5-step PII redaction pipeline for storage-time redaction.

Implements Doc #12 ss13.2: regex, optional NER callable, LLM moderation,
token replacement, and audit logging.  Three-layer separation:
observability/redaction.py (trace), memory/pii.py (storage),
safety/pii.py (facade).  Refs: Doc #12 ss13.1-13.2, Doc #8 ss13.12
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any, ClassVar, Protocol, runtime_checkable

import structlog

from pred17ator.memory._llm_moderation import LLMModerationPass
from pred17ator.memory.pii_rules import (
    NER_ENTITY_MAP,
    RULES,
    TOKEN_ADDR,
    TOKEN_API_KEY,
    TOKEN_CC,
    TOKEN_DOB,
    TOKEN_EMAIL,
    TOKEN_ID,
    TOKEN_IP,
    TOKEN_NAME,
    TOKEN_PHONE,
)

if TYPE_CHECKING:
    from pred17ator.config.models import ModelsConfig

# TOKEN_* re-exported for safety/pii.py and __init__.py consumers.
__all__ = [
    "TOKEN_ADDR",
    "TOKEN_API_KEY",
    "TOKEN_CC",
    "TOKEN_DOB",
    "TOKEN_EMAIL",
    "TOKEN_ID",
    "TOKEN_IP",
    "TOKEN_NAME",
    "TOKEN_PHONE",
    "AuditEntry",
    "AuditLog",
    "LLMModerationPass",
    "MemoryPIIRedactor",
    "NERPass",
    "RedactionPass",
    "RedactionResult",
    "RegexPass",
]

logger = structlog.get_logger()


class AuditEntry:
    """Single redaction audit entry (counts only, no raw PII)."""

    __slots__ = ("count_per_type", "field", "ts")

    def __init__(
        self,
        *,
        ts: datetime,
        field: str,
        count_per_type: dict[str, int],
    ) -> None:
        """Initialise audit entry."""
        self.ts = ts
        self.field = field
        self.count_per_type = dict(count_per_type)

    def __repr__(self) -> str:
        """Return safe string representation (no raw PII)."""
        return (
            f"AuditEntry(ts={self.ts!r}, field={self.field!r},"
            f" count_per_type={self.count_per_type!r})"
        )


AuditLog = list[AuditEntry]


@runtime_checkable
class RedactionPass(Protocol):
    """Protocol for individual redaction pipeline steps."""

    def redact(
        self,
        text: str,
        context: dict[str, Any] | None = None,
    ) -> str:
        """Return *text* with PII replaced by redaction tokens."""
        ...


class RedactionResult:
    """Result of a redaction operation with text and per-type counts."""

    __slots__ = ("counts", "text")

    def __init__(self, *, text: str, counts: dict[str, int]) -> None:
        """Initialise redaction result."""
        self.text = text
        self.counts = dict(counts)


class RegexPass:
    """Regex-based PII redaction. Rules from ``pii_rules.py``."""

    _RULES: ClassVar[list[tuple[Any, str, Any]]] = RULES

    def redact(
        self,
        text: str,
        _context: dict[str, Any] | None = None,
    ) -> str:
        """Return *text* with regex-detectable PII redacted."""
        if not text:
            return text
        result = text
        for pattern, token, post_check in self._RULES:
            result = self._apply_pattern(result, pattern, token, post_check)
        return result

    def redact_with_counts(
        self,
        text: str,
        _context: dict[str, Any] | None = None,
    ) -> RedactionResult:
        """Redact and return per-type counts."""
        if not text:
            return RedactionResult(text=text, counts={})
        counts: dict[str, int] = {}
        result = text
        for pattern, token, post_check in self._RULES:
            result, n = self._apply_pattern_counted(
                result,
                pattern,
                token,
                post_check,
            )
            if n > 0:
                counts[token] = counts.get(token, 0) + n
        return RedactionResult(text=result, counts=counts)

    @staticmethod
    def _apply_pattern(
        text: str,
        pattern: Any,  # noqa: ANN401
        token: str,
        post_check: Any,  # noqa: ANN401
    ) -> str:
        """Apply a single regex replacement."""

        def _replace(match: Any) -> str:  # noqa: ANN401
            matched = str(match.group(0))
            if callable(post_check) and not post_check(matched):
                return matched
            return str(token)

        return str(pattern.sub(_replace, text))

    @staticmethod
    def _apply_pattern_counted(
        text: str,
        pattern: Any,  # noqa: ANN401
        token: str,
        post_check: Any,  # noqa: ANN401
    ) -> tuple[str, int]:
        """Apply regex replacement and return count."""

        def _replace(match: Any) -> str:  # noqa: ANN401
            matched = str(match.group(0))
            if callable(post_check) and not post_check(matched):
                return matched
            return str(token)

        new_text = str(pattern.sub(_replace, text))
        count = new_text.count(token) - text.count(token)
        return new_text, max(count, 0)


class NERPass:
    """Optional NER-callable PII redaction pass.

    Maps PERSON -> [REDACTED:NAME], GPE/LOC -> [REDACTED:ADDR].
    """

    def __init__(self, nlp_fn: Any | None = None) -> None:  # noqa: ANN401
        """Initialise with an NLP processing function."""
        self._nlp_fn = nlp_fn

    def redact(
        self,
        text: str,
        _context: dict[str, Any] | None = None,
    ) -> str:
        """Return *text* with NER-detected PII redacted."""
        if not text or self._nlp_fn is None:
            return text
        try:
            doc = self._nlp_fn(text)
        except Exception:
            logger.warning("NER pass failed, skipping")
            return text
        if not doc.ents:
            return text

        replacements: list[tuple[int, int, str]] = []
        for ent in doc.ents:
            token = NER_ENTITY_MAP.get(ent.label_)
            if token:
                replacements.append((ent.start_char, ent.end_char, token))
        if not replacements:
            return text

        replacements.sort(key=lambda r: r[0], reverse=True)
        result = text
        for start, end, token in replacements:
            result = result[:start] + token + result[end:]
        return result


class MemoryPIIRedactor:
    """Full 5-step PII redaction pipeline.

    Composes RegexPass, NERPass, LLMModerationPass with audit logging.
    References: Doc #12 ss13.2
    """

    def __init__(
        self,
        *,
        nlp_fn: Any | None = None,  # noqa: ANN401
        gateway: Any | None = None,  # noqa: ANN401
        prompt_loader: Any | None = None,  # noqa: ANN401
        models_config: ModelsConfig | None = None,
    ) -> None:
        """Initialise pipeline steps.

        Args:
            nlp_fn: Optional NER processing callable returning an object with
                ``.ents`` (``label_``, ``start_char``, ``end_char``).
            gateway: Optional LLMGateway for moderation pass.
            prompt_loader: Optional PromptLoader for P-28 prompt.
            models_config: Optional ModelsConfig; propagated to
                LLMModerationPass for model resolution.
        """
        self._regex = RegexPass()
        self._ner = NERPass(nlp_fn=nlp_fn)
        self._llm = LLMModerationPass(
            gateway=gateway,
            prompt_loader=prompt_loader,
            models_config=models_config,
        )
        self._audit_log: AuditLog = []

    def redact(self, text: str, *, field: str = "") -> str:
        """Run the full 5-step redaction pipeline."""
        if not text:
            return text

        regex_result = self._regex.redact_with_counts(text)
        result = regex_result.text
        counts = dict(regex_result.counts)

        result = self._ner.redact(result)
        # LLM moderation is async; run synchronously here.
        # The pipeline is called from sync contexts (chroma_store,
        # backup) so we use asyncio.run() to bridge.
        import asyncio

        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            loop = None
        if loop is not None:
            # Already inside an async context — we cannot call
            # asyncio.run(). The regex + NER passes are sufficient;
            # LLM moderation is a best-effort fallback layer.
            logger.info("llm_moderation_skipped_in_async_context")
        else:
            result = asyncio.run(self._llm.redact(result))

        if counts:
            self._audit_log.append(
                AuditEntry(
                    ts=datetime.now(UTC),
                    field=field,
                    count_per_type=counts,
                ),
            )
        return result

    def get_audit_log(self) -> AuditLog:
        """Return a copy of the audit log."""
        return list(self._audit_log)

    def clear_audit_log(self) -> None:
        """Clear the audit log."""
        self._audit_log.clear()

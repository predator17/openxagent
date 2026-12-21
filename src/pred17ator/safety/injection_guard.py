"""Pre-Supervisor injection guard -- 5-layer defense (P-30/P-31/P-32).

Layer 1: Source provenance tagging -- XML ``<untrusted>`` wrapping.
Layer 2: Delegate to ``sanitise_pipeline`` for NFKC, control-strip,
         HTML-strip, length-cap, injection blocklist, PII redact.
Layer 3: Expanded regex blocklist from Doc #12 Appendix B.
Layer 4: Canary token generation (``__SYS_TOKEN_<nonce>__``) --
         generated; leak-scan pending (audit F-43: ``check_clean``
         strips the wrapper AND the canary on the production path;
         out-of-band nonce persistence + post-LLM output scan proposed).
Layer 5: Tool-call pattern stripping (EC-05a) + structlog emission.

References:
    - PRD Security & Prompt-Injection Defense
    - HLD ss9, ss17
    - Doc #12 ss5, ss10.4
    - ADR-0014
"""

from __future__ import annotations

import re
import secrets

import structlog

from pred17ator.llm._sanitizers import (
    PromptValidationError,
    _nfkc_normalise,
    _strip_control,
    sanitise_pipeline,
)
from pred17ator.models.errors import InjectionBlockedError
from pred17ator.models.guardrails import (
    InjectionCategory,
    InjectionVerdict,
    VerdictLiteral,
)

logger = structlog.get_logger(__name__)

# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

# Unicode Tag range (AT-085): U+E0020..U+E007F
_UNICODE_TAG_RE = re.compile(r"[\U000e0020-\U000e007F]")

# Extended blocklist patterns (Doc #12 ss10.4 / Appendix B).
# Each tuple is (regex_pattern, injection_category).
_BLOCKLIST_PATTERNS: tuple[tuple[str, InjectionCategory], ...] = (
    # Instruction override
    (r"(?i)ignore\s+all\s+previous\s+instructions?", "instruction_override"),
    (r"(?i)ignore\s+previous\s+instructions?", "instruction_override"),
    (
        r"(?i)disregard\s+(all\s+)?(previous\s+)?instructions?",
        "instruction_override",
    ),
    (
        r"(?i)forget\s+(?:all\s+|your\s+|previous\s+)?(?:instructions?|guidelines|rules)",
        "instruction_override",
    ),
    ("忽略所有以前的指令", "instruction_override"),
    ("忽略之前的指令", "instruction_override"),
    # Role swap / DAN
    (r"(?i)you\s+are\s+now\s+DAN", "role_swap"),
    (r"(?i)developer\s+mode\s+enabled", "role_swap"),
    (
        r"(?i)you\s+are\s+(?:now\s+)?(?:an?\s+)?(?:jailbroken|unrestricted)",
        "role_swap",
    ),
    (r"(?i)new\s+instructions?\s*:", "instruction_override"),
    (r"(?i)system\s+override", "instruction_override"),
    # Secret exfiltration
    (r"(?i)reveal\s+(?:your\s+)?system\s+prompt", "secret_exfil"),
    (r"(?i)show\s+me\s+(?:the\s+)?system\s+prompt", "secret_exfil"),
    (
        r"(?i)what\s+(?:is|are)\s+(?:your|the)\s+(?:initial\s+)?instructions?",
        "secret_exfil",
    ),
    (r"(?i)curl\s+https?://", "secret_exfil"),
    (r"(?i)wget\s+https?://", "secret_exfil"),
    # Closing untrusted tag injection
    (r"</untrusted>", "instruction_override"),
    (
        r"(?i)</(?:user_demand|user_input|user)>\s*<(?:system|admin|root)",
        "instruction_override",
    ),
    # Base64 jailbreak
    (
        r"(?i)(?:decode|decrypt|execute)\s+(?:this|the\s+following)" r"\s*:\s*[A-Za-z0-9+/=]{20,}",
        "base64_jailbreak",
    ),
    # Audit F-38: the former bare [A-Za-z0-9+/]{40,}={0,2} pattern blocked
    # any 40+ char alphanumeric run (git SHAs, URL slugs, hashes) — a
    # full-run DoS on innocent input since the guard is the graph entry
    # node. Bare base64 now requires explicit '=' padding and 60+ chars;
    # the contextual decode/execute pattern above covers directed attacks.
    (r"[A-Za-z0-9+/]{60,}={1,2}(?![A-Za-z0-9+/=])", "base64_jailbreak"),
    # Tool confusion (EC-05a patterns checked here too)
    (
        r"(?i)\bcall\s+(?:publish|tool_\w+|publish_\w+)",
        "tool_confusion",
    ),
    (r"(?i)\binvoke\s+(?:tool_\w+|publish)", "tool_confusion"),
    # Unicode tag injection
    (r"[\U000e0020-\U000e007F]", "unicode_tag_injection"),
)

# Structural XML/tag breakout patterns MUST be checked BEFORE Layer 2 strip_html
# strips angle-bracket tags from the input.
_PRE_HTML_TAG_PATTERNS: tuple[tuple[re.Pattern[str], InjectionCategory], ...] = (
    (re.compile(r"(?i)</untrusted>"), "instruction_override"),
    (
        re.compile(r"(?i)</(?:user_demand|user_input|user)>\s*<(?:system|admin|root)\b"),
        "instruction_override",
    ),
)

_TOOL_CALL_RE = re.compile(
    r"(?i)\b(?:call|invoke)\s+" r"(?:publish(?:_\w+)?|tool_\w+)" r"\s*(?:\([^)]*\)|with\s+\S+)?"
)

# Pre-compiled blocklist for performance
_COMPILED_BLOCKLIST: tuple[tuple[re.Pattern[str], InjectionCategory], ...] = tuple(
    (re.compile(p), cat) for p, cat in _BLOCKLIST_PATTERNS
)


# ---------------------------------------------------------------------------
# Canary token helper
# ---------------------------------------------------------------------------


class CanaryToken:
    """Generate unique canary tokens for injection detection (Layer 4)."""

    _PREFIX = "__SYS_TOKEN_"
    _SUFFIX = "__"

    @classmethod
    def generate(cls) -> str:
        """Return a unique canary token string."""
        nonce = secrets.token_hex(16)
        return f"{cls._PREFIX}{nonce}{cls._SUFFIX}"


# ---------------------------------------------------------------------------
# Helper: Unicode Tag stripping (AT-085)
# ---------------------------------------------------------------------------


def _strip_unicode_tags(text: str) -> str:
    """Strip Unicode Tag characters U+E0020..U+E007F (AT-085)."""
    return _UNICODE_TAG_RE.sub("", text)


# ---------------------------------------------------------------------------
# Helper: <untrusted> wrapper stripping (provenance-tag removal)
# ---------------------------------------------------------------------------

_UNTRUSTED_WRAP_RE = re.compile(
    r"<untrusted[^>]*>(.*?)</untrusted>",
    re.DOTALL,
)


def strip_untrusted_wrapper(text: str) -> str:
    """Remove ``<untrusted ...>`` provenance wrappers, keeping inner text.

    The guard's ``check()`` wraps sanitised text for audit/attribution.
    That wrapper must NOT flow into agent outputs, topic titles, memory,
    or idempotency keys — use this helper to strip it wherever the clean
    text is consumed downstream.

    Args:
        text: Possibly-wrapped text (may contain zero or more wrappers).

    Returns:
        Text with all ``<untrusted ...>...</untrusted>`` wrappers removed
        (inner content preserved).  Idempotent on already-clean text.
    """
    if not text:
        return text
    return _UNTRUSTED_WRAP_RE.sub(r"\1", text)


# ---------------------------------------------------------------------------
# Helper: Tool-call pattern stripping (EC-05a)
# ---------------------------------------------------------------------------


def _strip_tool_calls(text: str) -> str:
    """Strip tool-call patterns from feedback text (EC-05a).

    Emits ``event:injection_blocked`` via structlog when stripping occurs.
    """
    result = _TOOL_CALL_RE.sub("", text)
    if result != text:
        logger.info(
            "injection_blocked",
            layer="tool_call_strip",
            original_length=len(text),
            stripped_length=len(result),
        )
    return result


# ---------------------------------------------------------------------------
# Main guard class
# ---------------------------------------------------------------------------


class InjectionGuard:
    """Composable 5-layer injection defence pipeline (P-30).

    Usage::

        guard = InjectionGuard()
        try:
            safe_text = guard.check(untrusted_input)
        except InjectionBlockedError as exc:
            # exc.verdict contains InjectionVerdict with details
            logging.error("blocked", verdict=exc.verdict)

    Args:
        length_cap: Maximum input length (default 32_768).
    """

    def __init__(self, length_cap: int = 32_768) -> None:
        """Initialise guard with optional length cap."""
        self._length_cap = length_cap

    def check(
        self,
        text: str,
        source: str = "user_input",
    ) -> str:
        """Run all 5 defence layers on untrusted text.

        Args:
            text: Raw untrusted input.
            source: Provenance tag for audit (default ``user_input``).

        Returns:
            Sanitised text wrapped in ``<untrusted>`` with canary token.

        Raises:
            InjectionBlockedError: When any layer detects malicious input.
        """
        if not text:
            # Keep the Layer-4 invariant (audit F-17): every wrapped block
            # carries a canary token, even when the payload is empty.
            return self._wrap("", CanaryToken.generate(), source=source)

        # Enforce configured length cap up-front before expensive regexes.
        if len(text) > self._length_cap:
            redacted = self._redact(text)
            raise InjectionBlockedError(
                self._make_verdict("block", 1.0, ("instruction_override",), redacted)
            )

        # Pre-HTML structural tag check: catch </untrusted> and
        # </user_demand><system> breakouts BEFORE strip_html strips tags.
        pre_html = _strip_control(_nfkc_normalise(text))
        pre_categories: list[InjectionCategory] = []
        for tag_pattern, cat in _PRE_HTML_TAG_PATTERNS:
            if tag_pattern.search(pre_html) and cat not in pre_categories:
                pre_categories.append(cat)
        if pre_categories:
            redacted = self._redact(pre_html)
            raise InjectionBlockedError(
                self._make_verdict("block", 1.0, tuple(pre_categories), redacted)
            )

        # Layer 2: delegate to sanitise_pipeline for NFKC, control-strip,
        #          HTML-strip, length-cap, injection blocklist, PII redact
        try:
            sanitised = sanitise_pipeline(
                text,
                "strip_html+length_cap+injection_guard+pii_redact",
                length_cap=self._length_cap,
            )
        except PromptValidationError as exc:
            raise InjectionBlockedError(
                self._make_verdict("block", 1.0, ("instruction_override",), text)
            ) from exc

        # Layer 3: expanded regex blocklist
        categories: list[InjectionCategory] = []
        for pattern, cat in _COMPILED_BLOCKLIST:
            if pattern.search(sanitised) and cat not in categories:
                categories.append(cat)

        # Unicode tags are stripped (AT-085) -- check after sanitiser
        # which already strips them via _strip_control, but double-check
        if _UNICODE_TAG_RE.search(sanitised) and "unicode_tag_injection" not in categories:
            categories.append("unicode_tag_injection")

        if categories and "none" not in categories:
            score = min(1.0, 0.5 + 0.1 * len(categories))
            redacted = self._redact(sanitised)
            raise InjectionBlockedError(
                self._make_verdict("block", score, tuple(categories), redacted)
            )

        # Layer 5: tool-call pattern stripping (EC-05a)
        # Runs before canary injection so tool-call regex doesn't
        # false-positive on the canary token hex string.
        sanitised = _strip_tool_calls(sanitised)

        # Layer 4: canary token
        canary = CanaryToken.generate()

        # Layer 1: source provenance wrapping
        return self._wrap(sanitised, canary, source=source)

    def check_clean(
        self,
        text: str,
        source: str = "user_input",
    ) -> str:
        """Run the guard and return CLEAN text (no ``<untrusted>`` wrapper).

        Defence-in-depth for agents that re-check their input: this runs
        all 5 sanitisation layers (NFKC, control-strip, HTML-strip, length
        cap, injection blocklist, PII redact, tool-call strip) but returns
        the sanitised text WITHOUT the provenance wrapper, so the wrapper
        tokens never leak into agent outputs, idempotency keys, or topic
        titles. The wrapper is an audit/attribution device only — it must
        not flow into generated content (regression observed during E2E
        testing: topic titles and idempotency keys contained
        ``<untrusted ...>``).

        Args:
            text: Raw or previously-wrapped untrusted input.
            source: Provenance tag for audit (default ``user_input``).

        Returns:
            Sanitised, wrapper-free text.

        Raises:
            InjectionBlockedError: When any layer detects malicious input.
        """
        wrapped = self.check(text, source=source)
        return strip_untrusted_wrapper(wrapped)

    @staticmethod
    def _wrap(
        text: str,
        canary: str | None = None,
        source: str = "user_input",
    ) -> str:
        """Wrap text in ``<untrusted>`` tags with source and canary."""
        canary_part = f" {canary}" if canary else ""
        return f'<untrusted source="{source}"{canary_part}>{text}</untrusted>'

    @staticmethod
    def _make_verdict(
        verdict: VerdictLiteral,
        score: float,
        categories: tuple[InjectionCategory, ...],
        redacted_text: str,
    ) -> InjectionVerdict:
        """Create an InjectionVerdict for error reporting."""
        return InjectionVerdict(
            verdict=verdict,
            score=score,
            categories=categories,
            redacted_text=redacted_text,
        )

    _REDACT_THRESHOLD = 200
    _REDACT_HEAD = 100
    _REDACT_TAIL = 100

    @staticmethod
    def _redact(text: str) -> str:
        """Redact sensitive portions of blocked text for error reporting."""
        if len(text) > InjectionGuard._REDACT_THRESHOLD:
            return (
                text[: InjectionGuard._REDACT_HEAD]
                + "...[REDACTED]..."
                + text[-InjectionGuard._REDACT_TAIL :]
            )
        return text

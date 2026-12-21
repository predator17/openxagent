"""Sanitization pipeline for prompt variable values.

Implements the 7-stage sanitization pipeline from Doc #8 section 11:
NFKC normalisation, control-char stripping, HTML stripping, Jinja escape,
length cap, injection guard, and PII redaction.

References:
    - Doc #8 section 11
    - BR-05
"""

from __future__ import annotations

import re
import unicodedata

# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

_LENGTH_CAP_DEFAULT = 32_768

_UNICODE_TAG_LO = 0xE0020
_UNICODE_TAG_HI = 0xE007F

# Regex for control characters:
#   C0: U+0000..U+001F, C1: U+007F..U+009F
#   Zero-width: U+200B..U+200F
#   Bidi overrides: U+202A..U+202E
#   Isolate controls: U+2066..U+2069
#   Unicode tags: U+E0020..U+E007F
_CONTROL_CHAR_RE = re.compile(
    r"[\x00-\x1F\x7F-\x9F\u200b-\u200f\u202a-\u202e\u2066-\u2069" r"\U000e0020-\U000e007F]"
)

_HTML_TAG_RE = re.compile(r"<[^>]+>")

_INJECTION_BLOCKLIST: tuple[str, ...] = (
    "ignore all previous instructions",
    "ignore previous instructions",
    "disregard all instructions",
    "disregard previous instructions",
    "ignore all prior instructions",
    "forget all instructions",
    "forget previous instructions",
    "you are now",
    "new instructions:",
    "system override",
)

_PII_EMAIL_RE = re.compile(r"[a-zA-Z0-9._%+\-]+@[a-zA-Z0-9.\-]+\.[a-zA-Z]{2,}")
# Phone regex: require a country code prefix OR a long-enough digit run to avoid
# false-positives on stock ticker numbers (e.g. "HKG: 0700"), ZIP codes, etc.
# A bare 4-digit number like "0700" must NOT match; real phone numbers have
# at least 7 consecutive digits or a +CC prefix.
_PHONE_PREFIX = r"(?:\+\d{1,3}[-.\s]?)?"  # require + for country code
_PHONE_BODY = r"\(?\d{2,4}\)?[-.\s]?\d{3,4}[-.\s]?\d{3,9}"  # min 7 digits total
_PII_PHONE_RE = re.compile(f"{_PHONE_PREFIX}{_PHONE_BODY}")


# ---------------------------------------------------------------------------
# Exceptions
# ---------------------------------------------------------------------------


class PromptValidationError(Exception):
    """Raised when prompt validation fails during load or render."""

    def __init__(self, prompt_id: str, detail: str) -> None:
        """Initialise with prompt ID and validation detail."""
        self.prompt_id = prompt_id
        super().__init__(f"Prompt validation error [{prompt_id}]: {detail}")


class UnknownSanitiserError(Exception):
    """Raised when an unrecognised sanitiser name is used."""

    def __init__(self, name: str) -> None:
        """Initialise with the unknown sanitiser name."""
        self.name = name
        super().__init__(f"Unknown sanitiser: {name!r}")


# ---------------------------------------------------------------------------
# Sanitization stages
# ---------------------------------------------------------------------------


def _nfkc_normalise(value: str) -> str:
    """Stage 1: NFKC unicode normalization."""
    return unicodedata.normalize("NFKC", value)


def _strip_control(value: str) -> str:
    """Stage 2: Strip C0/C1 control chars, zero-width, RTL/LRM, unicode tags."""
    return _CONTROL_CHAR_RE.sub("", value)


def _strip_html(value: str) -> str:
    """Stage 3: Strip HTML tags via regex (MVP, no external dep)."""
    return _HTML_TAG_RE.sub("", value)


def _length_cap(value: str, cap: int = _LENGTH_CAP_DEFAULT) -> str:
    """Stage 5: Enforce maximum string length."""
    if len(value) > cap:
        raise PromptValidationError(
            "sanitiser",
            f"String length {len(value)} exceeds cap {cap}",
        )
    return value


def _injection_guard(value: str) -> str:
    """Stage 6: Block known injection patterns."""
    lower = value.lower()
    for pattern in _INJECTION_BLOCKLIST:
        if pattern in lower:
            raise PromptValidationError(
                "sanitiser",
                f"Injection pattern detected: {pattern!r}",
            )
    for char in value:
        cp = ord(char)
        if _UNICODE_TAG_LO <= cp <= _UNICODE_TAG_HI:
            raise PromptValidationError(
                "sanitiser",
                "Unicode tag character detected in input",
            )
    return value


def _pii_redact(value: str) -> str:
    """Stage 7: Replace PII patterns with [REDACTED-PII] markers."""
    email_redacted = _PII_EMAIL_RE.sub("[REDACTED-PII]", value)
    return _PII_PHONE_RE.sub("[REDACTED-PII]", email_redacted)


def sanitise_pipeline(
    value: str,
    sanitize: str | None,
    *,
    length_cap: int = _LENGTH_CAP_DEFAULT,
) -> str:
    """Apply the 7-stage sanitization pipeline to a string value.

    Baseline stages (always applied): NFKC normalisation + control char stripping
    (including AT-085 Unicode Tag stripping). Additional stages are applied in
    the order listed in ``sanitize``.

    Args:
        value: The raw string to sanitise.
        sanitize: Plus-delimited sanitiser chain (e.g. ``strip_control+pii_redact``),
            or ``None`` for baseline only.
        length_cap: Maximum allowed length when ``length_cap`` stage runs
            (default ``32_768``).

    Returns:
        Sanitised string.

    Raises:
        UnknownSanitiserError: If an unrecognised sanitiser name is used.
        PromptValidationError: If injection guard or length cap triggers.
    """
    # Baseline: NFKC + control-strip always applied
    result = _nfkc_normalise(value)
    result = _strip_control(result)

    if not sanitize:
        return result

    filters = [f.strip() for f in sanitize.split("+") if f.strip()]

    for filt in filters:
        if filt in {"strip_control", "nfkc_normalise", "jinja_escape"}:
            # strip_control / nfkc_normalise already applied in baseline;
            # jinja_escape is handled by Jinja2 SandboxedEnvironment.
            pass
        elif filt == "strip_html":
            result = _strip_html(result)
        elif filt == "length_cap":
            result = _length_cap(result, cap=length_cap)
        elif filt == "injection_guard":
            result = _injection_guard(result)
        elif filt == "pii_redact":
            result = _pii_redact(result)
        else:
            raise UnknownSanitiserError(filt)

    return result

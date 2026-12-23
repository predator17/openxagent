"""PII redaction — regex-based scrubber for trace payloads.

Provides ``PIIScrubber`` for regex-based PII detection and redaction
using the exact taxonomy and redaction tokens from Doc #12 §13.1.
Also provides ``NullScrubber`` as a no-op fallback when langfuse is
not installed.

Scope note (Doc #12 §18.1): TASK-010 implements a trace-level regex
scrubber only. The full NER + LLM pipeline lands in TASK-012
(``memory/pii.py``).

References:
    - Doc #12 §13.1 (PII taxonomy — exact regex patterns and tokens)
    - Doc #12 §18.1 (Observability Privacy — pre-export redaction)
    - Doc #9 §8 (AT-093: PII redaction before trace export)
"""

from __future__ import annotations

import ipaddress
import re
from typing import Protocol

# ---------------------------------------------------------------------------
# Redaction token constants — Doc #12 §13.1
# These are redaction markers, not passwords:
# ruff: noqa: S105
# ---------------------------------------------------------------------------

_TOKEN_EMAIL = "[REDACTED:EMAIL]"  # nosec B105
_TOKEN_PHONE = "[REDACTED:PHONE]"  # nosec B105
_TOKEN_API_KEY = "[REDACTED:API_KEY]"  # nosec B105
_TOKEN_IP = "[REDACTED:IP]"  # nosec B105
_TOKEN_CC = "[REDACTED:CC]"  # nosec B105

# Luhn algorithm constants
_LUHN_MIN_DIGITS = 2
_LUHN_DOUBLE_THRESHOLD = 9
_PHONE_MIN_DIGITS = 7
_PHONE_MAX_DIGITS = 15

# Custom error for scrubber
_SCRUBBER_TYPE_MSG = "PIIScrubber.scrub() requires a str, got None"


# ---------------------------------------------------------------------------
# Post-check validators (Luhn, phone, IP classification)
# ---------------------------------------------------------------------------


def _luhn_check(number: str) -> bool:
    """Return True if *number* passes the Luhn checksum.

    This is a standard validation algorithm, not a security-sensitive
    operation, so we use straightforward arithmetic.
    """
    digits = [int(d) for d in number if d.isdigit()]
    if len(digits) < _LUHN_MIN_DIGITS:
        return False
    total = 0
    reverse_digits = digits[::-1]
    for idx, raw_digit in enumerate(reverse_digits):
        val = raw_digit
        if idx % 2 == 1:
            val *= 2
            if val > _LUHN_DOUBLE_THRESHOLD:
                val -= _LUHN_DOUBLE_THRESHOLD
        total += val
    return total % 10 == 0


def _is_valid_phone(candidate: str) -> bool:
    """Reject ISO dates and non-phone numeric groupings that slip past regex."""
    digits = [ch for ch in candidate if ch.isdigit()]
    if not (_PHONE_MIN_DIGITS <= len(digits) <= _PHONE_MAX_DIGITS):
        return False
    # Reject YYYY-MM-DD style prefixes (e.g. 2026-12-23 ...)
    return not re.match(r"^(?:19|20)\d{2}[-/]\d{2}[-/]\d{2}", candidate.strip())


def _is_redactable_ipv4(candidate: str, *, exempt_private_ips: bool = False) -> bool:
    """Return True iff *candidate* is a valid IPv4 address that should be redacted.

    Always validates real 0-255 octets and exempts loopback/unspecified addresses
    (``127.0.0.0/8``, ``0.0.0.0``). When *exempt_private_ips* is True, also
    exempts RFC1918/private ranges (``10.0.0.0/8``, ``172.16.0.0/12``,
    ``192.168.0.0/16``) so technical posts mentioning local network addresses
    are not falsely blocked.
    """
    try:
        addr = ipaddress.IPv4Address(candidate)
    except ValueError:
        return False
    if addr.is_loopback or addr.is_unspecified:
        return False
    return not (exempt_private_ips and addr.is_private)


def _is_redactable_ipv6(candidate: str, *, exempt_private_ips: bool = False) -> bool:
    """Return True iff *candidate* is a valid IPv6 address that should be redacted."""
    try:
        addr = ipaddress.IPv6Address(candidate)
    except ValueError:
        return False
    return not (exempt_private_ips and (addr.is_loopback or addr.is_private or addr.is_unspecified))


# ---------------------------------------------------------------------------
# Compiled regex patterns — Doc #12 §13.1 taxonomy
# ---------------------------------------------------------------------------

_RE_EMAIL = re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+")

# Tightened phone regex (aligned with llm/_sanitizers.py):
# Matches explicit international +CC phone numbers, (AAA) NNN-NNNN, and
# NNN-NNN-NNNN / NNN.NNN.NNNN while never false-matching ISO timestamps
# ("2026-12-23 14") or space-grouped numbers ("10 000 000").
_RE_PHONE = re.compile(
    r"(?<![\d\-/])(?:"
    r"\+\d{1,3}[-.\s]?(?:\(?\d{1,4}\)?[-.\s]?){2,4}\d{2,4}"
    r"|\(\d{3}\)[-.\s]?\d{3}[-.\s]\d{4}"
    r"|\d{3}[-.]\d{3}[-.]\d{4}"
    r")(?![\d\-])"
)

_RE_API_KEY = re.compile(
    r"(?:"
    r"Bearer\s+[A-Za-z0-9._~+/=-]{20,}"  # HTTP Bearer tokens
    r"|AIzaSy[A-Za-z0-9_-]{20,}"  # Google / Gemini API keys
    r"|AAAAAAAA[A-Za-z0-9%_-]{20,}"  # X (Twitter) bearer tokens
    r"|(?:ghp|gho|github_pat)_[A-Za-z0-9_]{20,}"  # GitHub personal/OAuth tokens
    r"|AKIA[0-9A-Z]{16}"  # AWS access key IDs
    r"|(?:sk|pk)-lf-[A-Za-z0-9-]{16,}"  # Langfuse secret & public keys
    r"|sk-[a-zA-Z0-9_-]{6,}"  # OpenAI / OpenRouter / Anthropic style keys
    r"|key-[a-zA-Z0-9_-]{6,}"  # generic key- prefix
    r"|api-key-[a-zA-Z0-9_-]{4,}"  # api-key- prefix
    r")"
)

# IPv4 — avoid matching version numbers like "Python 3.13"
_RE_IPV4 = re.compile(r"(?<!\d)(?:\d{1,3}\.){3}\d{1,3}(?!\d)")

# MAC address — six hex octets separated by colons
_RE_MAC = re.compile(r"[0-9A-Fa-f]{2}(:[0-9A-Fa-f]{2}){5}")

# IPv6 — compressed and full forms (boundary-guarded; never matches C++/Python :: tokens)
_RE_IPV6 = re.compile(
    r"(?<![0-9a-zA-Z_:])(?:"
    r"(?:[0-9a-fA-F]{1,4}:){7}[0-9a-fA-F]{1,4}"
    r"|(?:[0-9a-fA-F]{1,4}:){2,6}:[0-9a-fA-F]{1,4}(?::[0-9a-fA-F]{1,4}){0,4}"
    r"|(?:[0-9a-fA-F]{1,4}:){2,7}:"
    r"|::(?:[0-9a-fA-F]{1,4}:){0,5}[0-9a-fA-F]{1,4}"
    r"|(?:[0-9a-fA-F]{1,4}:){1,5}:(?:[0-9a-fA-F]{1,4}:){1,5}[0-9a-fA-F]{1,4}"
    r"|(?:[0-9a-fA-F]{0,3}[0-9][0-9a-fA-F]{0,3})::(?:[0-9a-fA-F]{1,4}:){0,5}[0-9a-fA-F]{1,4}"
    r")(?![0-9a-zA-Z_:])"
)

# Credit card — 13-19 digit sequences
_RE_CC = re.compile(r"\b(\d[\d\s-]{11,17}\d)\b")


# ---------------------------------------------------------------------------
# Scrubber protocol — structural typing for DI
# ---------------------------------------------------------------------------


class ScrubberProtocol(Protocol):
    """Protocol for PII scrubbers (structural typing)."""

    def scrub(self, text: str) -> str:
        """Return *text* with PII replaced by redaction tokens."""
        ...


# ---------------------------------------------------------------------------
# PIIScrubber
# ---------------------------------------------------------------------------


def _build_replacement_rules(
    *,
    exempt_private_ips: bool,
) -> list[tuple[re.Pattern[str], str, object]]:
    """Build ordered ``(pattern, token, post_check)`` rules for :class:`PIIScrubber`."""
    return [
        (_RE_API_KEY, _TOKEN_API_KEY, None),
        (_RE_EMAIL, _TOKEN_EMAIL, None),
        (_RE_CC, _TOKEN_CC, _luhn_check),
        (
            _RE_IPV4,
            _TOKEN_IP,
            lambda s: _is_redactable_ipv4(s, exempt_private_ips=exempt_private_ips),
        ),
        (_RE_MAC, _TOKEN_IP, None),
        (
            _RE_IPV6,
            _TOKEN_IP,
            lambda s: _is_redactable_ipv6(s, exempt_private_ips=exempt_private_ips),
        ),
        (_RE_PHONE, _TOKEN_PHONE, _is_valid_phone),
    ]


_REPLACEMENT_RULES: list[tuple[re.Pattern[str], str, object]] = _build_replacement_rules(
    exempt_private_ips=False
)
_CONTENT_REPLACEMENT_RULES: list[tuple[re.Pattern[str], str, object]] = _build_replacement_rules(
    exempt_private_ips=True
)


class PIIScrubber:
    """Regex-based PII scrubber for trace payloads and pre-publish content checks.

    Applies the PII taxonomy from Doc #12 §13.1 using compiled regex
    patterns. Each match is replaced with the corresponding redaction
    token (e.g. ``[REDACTED:EMAIL]``).

    Args:
        exempt_private_ips: When ``True``, exempts RFC1918/loopback/unspecified
            IPs (``127.0.0.1``, ``10.x.x.x``, ``172.16-31.x.x``, ``192.168.x.x``,
            ``0.0.0.0``, ``::1``) in addition to default loopback exemption,
            preventing false positives on technical content.

    Raises:
        TypeError: If *text* is None (scrubber failure must be loud).
    """

    def __init__(self, *, exempt_private_ips: bool = False) -> None:
        """Initialise PIIScrubber with optional private/RFC1918 IP exemption."""
        self._rules = _CONTENT_REPLACEMENT_RULES if exempt_private_ips else _REPLACEMENT_RULES

    def scrub(self, text: str) -> str:
        """Return *text* with all PII replaced by redaction tokens.

        Args:
            text: Input string to scrub.

        Returns:
            String with PII replaced.

        Raises:
            TypeError: If *text* is None.
        """
        if text is None:
            raise TypeError(_SCRUBBER_TYPE_MSG)
        result = text
        for pattern, token, post_check in self._rules:
            result = self._apply_pattern(result, pattern, token, post_check)
        return result

    @staticmethod
    def _apply_pattern(
        text: str,
        pattern: re.Pattern[str],
        token: str,
        post_check: object,
    ) -> str:
        """Apply a single regex replacement with optional post-check.

        Args:
            text: Input text.
            pattern: Compiled regex pattern.
            token: Redaction token to insert.
            post_check: Optional callable for additional validation
                (e.g. Luhn check for credit cards).

        Returns:
            Text with matches replaced.
        """

        def _replace(match: re.Match[str]) -> str:
            matched_str = match.group(0)
            if callable(post_check) and not post_check(matched_str):
                return matched_str
            return token

        return pattern.sub(_replace, text)


# ---------------------------------------------------------------------------
# NullScrubber
# ---------------------------------------------------------------------------


class NullScrubber:
    """No-op scrubber — returns text unchanged.

    Used as a fallback when full redaction is not required or when
    langfuse SDK is not installed.
    """

    def scrub(self, text: str) -> str:
        """Return *text* unchanged.

        Args:
            text: Input string.

        Returns:
            The same string, unmodified.
        """
        return text

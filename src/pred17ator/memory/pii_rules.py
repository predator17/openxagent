"""PII redaction rules -- regex patterns, tokens, and NER mapping.

Loads rule definitions from ``config/pii-rules-v1.0.yaml`` at module
initialisation. The YAML is the single source of truth; the hardcoded
fallback rules are used only when the config file is unavailable.

References:
    - Doc #12 ss13.1 (PII taxonomy)
    - config/pii-rules-v1.0.yaml
"""

from __future__ import annotations

import re
from typing import Any

import yaml

from pred17ator._paths import resolve_config_dir
from pred17ator.observability.redaction import _luhn_check

# ---------------------------------------------------------------------------
# Redaction token constants -- Doc #12 ss13.1
# These are redaction markers, not passwords:
# ruff: noqa: S105
# ---------------------------------------------------------------------------

TOKEN_EMAIL = "[REDACTED:EMAIL]"  # nosec B105
TOKEN_PHONE = "[REDACTED:PHONE]"  # nosec B105
TOKEN_NAME = "[REDACTED:NAME]"  # nosec B105
TOKEN_ADDR = "[REDACTED:ADDR]"  # nosec B105
TOKEN_IP = "[REDACTED:IP]"  # nosec B105
TOKEN_CC = "[REDACTED:CC]"  # nosec B105
TOKEN_ID = "[REDACTED:ID]"  # nosec B105
TOKEN_DOB = "[REDACTED:DOB]"  # nosec B105
TOKEN_API_KEY = "[REDACTED:API_KEY]"  # nosec B105

# Token name -> token string mapping
_TOKEN_MAP: dict[str, str] = {
    "email": TOKEN_EMAIL,
    "phone": TOKEN_PHONE,
    "name": TOKEN_NAME,
    "address": TOKEN_ADDR,
    "ip": TOKEN_IP,
    "credit_card": TOKEN_CC,
    "government_id": TOKEN_ID,
    "date_of_birth": TOKEN_DOB,
    "api_key": TOKEN_API_KEY,
}

# ---------------------------------------------------------------------------
# NER entity mapping
# ---------------------------------------------------------------------------

NER_ENTITY_MAP: dict[str, str] = {
    "PERSON": TOKEN_NAME,
    "GPE": TOKEN_ADDR,
    "LOC": TOKEN_ADDR,
}

# ---------------------------------------------------------------------------
# YAML config path
# ---------------------------------------------------------------------------

_CONFIG_PATH = resolve_config_dir() / "pii-rules-v1.0.yaml"


# ---------------------------------------------------------------------------
# Rule loading from YAML config
# ---------------------------------------------------------------------------


# Application priority: lower number = applied first.
# More specific patterns must run before greedy ones (e.g. phone last).
_RULE_PRIORITY: dict[str, int] = {
    "api_key": 0,
    "email": 1,
    "credit_card": 2,
    "government_id": 3,
    "date_of_birth": 4,
    "ipv4": 5,
    "mac": 6,
    "ipv6": 7,
    "phone": 8,
}


def _load_rules_from_config() -> list[tuple[re.Pattern[str], str, Any]]:
    """Load regex rules from the YAML config file.

    Rules are sorted by application priority so that specific
    patterns (API keys, email) run before greedy ones (phone).

    Returns:
        List of (compiled_regex, redaction_token, post_check) tuples
        ordered for correct redaction precedence.

    Raises:
        FileNotFoundError: If the config file does not exist.
        ValueError: If a rule references an unknown token or
            post_check name.
    """
    with _CONFIG_PATH.open("r") as f:
        data = yaml.safe_load(f)

    if not isinstance(data, dict):
        msg = "PII rules config root must be a mapping"
        raise TypeError(msg)

    rules_raw: list[dict[str, Any]] = data.get("regex_rules", [])
    parsed: list[tuple[int, re.Pattern[str], str, Any]] = []

    for rule in rules_raw:
        rule_id: str = rule.get("id", "")
        token_key = rule.get("token", "")
        token = _TOKEN_MAP.get(token_key)
        if token is None:
            msg = f"Unknown token key '{token_key}' in rule {rule_id}"
            raise ValueError(msg)

        pattern_str: str = rule.get("pattern", "")
        flags = 0
        # MEDIUM-5: DOB regex needs case-insensitive matching
        if rule_id == "date_of_birth":
            flags = re.IGNORECASE
        compiled = re.compile(pattern_str, flags)

        post_check_name = rule.get("post_check")
        post_check: Any = None
        if post_check_name == "luhn":
            post_check = _luhn_check
        elif post_check_name is not None:
            msg = f"Unknown post_check '{post_check_name}' in rule {rule_id}"
            raise ValueError(msg)

        priority = _RULE_PRIORITY.get(rule_id, 99)
        parsed.append((priority, compiled, token, post_check))

    # Sort by priority to ensure correct application order
    parsed.sort(key=lambda x: x[0])
    return [(pat, tok, chk) for _, pat, tok, chk in parsed]


# ---------------------------------------------------------------------------
# Fallback rules (used when YAML config is unavailable)
# ---------------------------------------------------------------------------

_FALLBACK_PATTERNS: list[tuple[re.Pattern[str], str, Any]] = [
    (
        re.compile(
            r"(?:Bearer\s+[A-Za-z0-9._~+/=-]{20,}"
            r"|AIzaSy[A-Za-z0-9_-]{20,}"
            r"|AAAAAAAA[A-Za-z0-9%_-]{20,}"
            r"|(?:ghp|gho|github_pat)_[A-Za-z0-9_]{20,}"
            r"|AKIA[0-9A-Z]{16}"
            r"|(?:sk|pk)-lf-[A-Za-z0-9-]{16,}"
            r"|sk-[a-zA-Z0-9_-]{6,}"
            r"|key-[a-zA-Z0-9_-]{6,}"
            r"|api-key-[a-zA-Z0-9_-]{4,})"
        ),
        TOKEN_API_KEY,
        None,
    ),
    (
        re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+"),
        TOKEN_EMAIL,
        None,
    ),
    (
        re.compile(r"\b\d{4}[\s-]\d{4}[\s-]\d{4}[\s-]\d{4}\b"),
        TOKEN_CC,
        _luhn_check,
    ),
    (
        re.compile(
            r"\b\d{3}-\d{2}-\d{4}\b"
            r"|\b[1-9]\d{5}(?:19|20)\d{2}"
            r"(?:0[1-9]|1[0-2])"
            r"(?:0[1-9]|[12]\d|3[01])"
            r"\d{3}[\dXx]\b"
            r"|\b[A-Z]{1,2}\d{6,9}\b"
            r"|\b\d{2}-\d{7}\b"
        ),
        TOKEN_ID,
        None,
    ),
    (
        re.compile(
            r"\b(?:DOB|Date of Birth|Born on|Birthday)[:\s]*"
            r"(\d{4}[-/]\d{2}[-/]\d{2})"
            r"|\b(?:DOB|Date of Birth|Born on|Birthday)[:\s]*"
            r"(?:January|February|March|April|May|June|July"
            r"|August|September|October|November|December)"
            r"\s+\d{1,2},?\s+\d{4}\b"
            r"|\b(\d{1,2}/\d{1,2}/\d{4})\b",
            re.IGNORECASE,
        ),
        TOKEN_DOB,
        None,
    ),
    (
        re.compile(r"(?<!\d)(?:\d{1,3}\.){3}\d{1,3}(?!\d)"),
        TOKEN_IP,
        None,
    ),
    (
        re.compile(r"[0-9A-Fa-f]{2}(:[0-9A-Fa-f]{2}){5}"),
        TOKEN_IP,
        None,
    ),
    (
        re.compile(
            r"(?<![0-9a-zA-Z_:])(?:"
            r"(?:[0-9a-fA-F]{1,4}:){7}[0-9a-fA-F]{1,4}"
            r"|(?:[0-9a-fA-F]{1,4}:){2,6}:[0-9a-fA-F]{1,4}(?::[0-9a-fA-F]{1,4}){0,4}"
            r"|(?:[0-9a-fA-F]{1,4}:){2,7}:"
            r"|::(?:[0-9a-fA-F]{1,4}:){0,5}[0-9a-fA-F]{1,4}"
            r"|(?:[0-9a-fA-F]{1,4}:){1,5}:(?:[0-9a-fA-F]{1,4}:){1,5}[0-9a-fA-F]{1,4}"
            r"|(?:[0-9a-fA-F]{0,3}[0-9][0-9a-fA-F]{0,3})::(?:[0-9a-fA-F]{1,4}:){0,5}[0-9a-fA-F]{1,4}"
            r")(?![0-9a-zA-Z_:])"
        ),
        TOKEN_IP,
        None,
    ),
    (
        re.compile(r"\+?\d{1,3}[-.\s]" r"[\d\-.\s]{6,18}\d"),
        TOKEN_PHONE,
        None,
    ),
]


# ---------------------------------------------------------------------------
# Public API: the active rules list
# ---------------------------------------------------------------------------


def get_rules() -> list[tuple[re.Pattern[str], str, Any]]:
    """Return the active regex rules list.

    Loads from YAML config if available, otherwise falls back to
    hardcoded patterns.

    Returns:
        List of (compiled_regex, redaction_token, post_check) tuples.
    """
    try:
        return _load_rules_from_config()
    except FileNotFoundError, ValueError, yaml.YAMLError:
        return list(_FALLBACK_PATTERNS)


# Module-level rules loaded at import time
RULES: list[tuple[re.Pattern[str], str, Any]] = get_rules()

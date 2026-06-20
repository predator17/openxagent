"""Utility: sanitise a natural-language string into a valid X API search query.

The X API v2 search treats several characters as query operators:
parentheses ``()``, colons ``:``, quotes ``""``, ``#``, ``@``, and
keywords like ``is:``, ``from:``, ``to:``, ``AND``, ``OR``, ``NOT``.
Passing raw user text or LLM-generated topic titles causes HTTP 400.

This module provides ``sanitise_x_query()`` which strips operators,
removes stock-exchange notation (``HKG: 0700``, ``(0700.HK)``), and
truncates to a keyword-rich prefix suitable for X search.

References:
    - X API v2 query operators: https://docs.x.com/x-api/posts-search/api-reference
"""

from __future__ import annotations

import re

_MAX_QUERY_LEN = 120  # X allows 512; keep it short for keyword relevance


def sanitise_x_query(raw: str) -> str:
    """Convert a natural-language string into a valid X search query.

    Strips:
    - Stock-exchange notation: ``(HKG: 0700)``, ``(0700.HK)``, ``NYSE: AAPL``
    - X query operators: ``()``, ``:``, ``""``, ``#``, ``@``
    - Reserved keywords: ``is:``, ``from:``, ``to:``, ``AND``, ``OR``, ``NOT``
    - Special punctuation: em-dashes, curly quotes, etc.
    - ``Trending:`` prefix (TopicSelector adds this)

    Collapses whitespace and truncates to ``_MAX_QUERY_LEN`` characters.

    Args:
        raw: A natural-language string (user demand, topic title+angle, etc.)

    Returns:
        A clean keyword query suitable for ``XSearchInput.query``.
    """
    text = raw.replace("\n", " ")

    # Remove "Trending:" prefix.
    text = re.sub(r"(?i)\bTrending\s*:?\s*", "", text)

    # Remove stock-exchange notation in parentheses.
    text = re.sub(
        r"\(HKG\s*:?\s*\d+\)|\(HKEX\s*:?\s*\d+\)|\(\d+\.HK\)"
        r"|\(NYSE\s*:?\s*\w+\)|\(NASDAQ\s*:?\s*\w+\)",
        " ",
        text,
    )
    # Remove standalone exchange:ticker patterns.
    text = re.sub(r"(?i)\b(HKG|HKEX|NYSE|NASDAQ)\s*:\s*\w+", " ", text)

    # Strip X query operators.
    text = re.sub(r'[():"#@]', " ", text)
    text = re.sub(r"(?i)\b(is|from|to|AND|OR|NOT)\s*:", " ", text)

    # Normalise dashes and quotes.
    text = text.replace("\u2014", " ").replace("\u2013", " ")  # em-dash, en-dash
    text = text.replace("'", " ")
    text = text.replace("\u201c", " ").replace("\u201d", " ")

    # Keep only word chars + spaces (strip remaining special punctuation).
    text = re.sub(r"[^\w\s]", " ", text)

    # Collapse whitespace.
    text = re.sub(r"\s+", " ", text).strip()

    # Truncate to keyword-rich prefix.
    if len(text) > _MAX_QUERY_LEN:
        text = text[:_MAX_QUERY_LEN].rsplit(" ", 1)[0]

    return text or "trending topic"

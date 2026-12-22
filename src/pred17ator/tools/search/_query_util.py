"""Utility: sanitise a natural-language string into a valid X API search query.

The X API v2 search treats several characters as query operators:
parentheses ``()``, colons ``:``, quotes ``""``, ``#``, ``@``, and
keywords like ``is:``, ``from:``, ``to:``, ``AND``, ``OR``, ``NOT``.
Passing raw user text or LLM-generated topic titles causes HTTP 400.

References:
    - X API v2 query operators: https://docs.x.com/x-api/posts-search/api-reference
"""

from __future__ import annotations

import re

_MAX_QUERY_LEN = 120  # X allows 512; keep it short for keyword relevance
_DEFAULT_COMPACT_MAX_WORDS = 6

_STOP_WORDS: frozenset[str] = frozenset(
    {
        "a",
        "about",
        "after",
        "against",
        "all",
        "also",
        "among",
        "an",
        "and",
        "another",
        "any",
        "are",
        "around",
        "as",
        "at",
        "be",
        "because",
        "been",
        "before",
        "being",
        "between",
        "both",
        "but",
        "by",
        "can",
        "could",
        "did",
        "do",
        "does",
        "down",
        "during",
        "each",
        "every",
        "few",
        "for",
        "from",
        "had",
        "has",
        "have",
        "here",
        "how",
        "i",
        "if",
        "in",
        "into",
        "is",
        "it",
        "its",
        "just",
        "like",
        "many",
        "may",
        "might",
        "more",
        "most",
        "much",
        "must",
        "my",
        "no",
        "nor",
        "not",
        "now",
        "of",
        "off",
        "on",
        "only",
        "onto",
        "or",
        "other",
        "our",
        "out",
        "over",
        "own",
        "per",
        "same",
        "shall",
        "should",
        "so",
        "some",
        "such",
        "than",
        "that",
        "the",
        "their",
        "them",
        "then",
        "there",
        "these",
        "they",
        "this",
        "those",
        "through",
        "to",
        "too",
        "under",
        "until",
        "up",
        "upon",
        "versus",
        "very",
        "via",
        "vs",
        "was",
        "we",
        "were",
        "what",
        "when",
        "where",
        "which",
        "while",
        "who",
        "why",
        "will",
        "with",
        "without",
        "would",
        "you",
        "your",
    }
)


def sanitise_x_query(raw: str) -> str:
    """Convert a natural-language string into a valid X search query.

    Strips:
    - Stock-exchange notation: ``(HKG: 0700)``, ``(0700.HK)``, ``NYSE: AAPL``
    - Operator prefixes: ``is:``, ``from:``, ``to:``, ``lang:``, ``has:``
    - Boolean operators: standalone uppercase ``AND``, ``OR``, ``NOT``
    - X punctuation operators: ``()``, ``:``, ``""``, ``#``, ``@``
    - Special punctuation: em-dashes, curly quotes, etc.
    - ``Trending:`` prefix (TopicSelector adds this)

    Collapses whitespace and truncates to ``_MAX_QUERY_LEN`` characters.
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

    # Strip colon-qualified X operators BEFORE stripping colons themselves.
    text = re.sub(r"(?i)\b(is|from|to|lang|has|url|retweets_of)\s*:\s*\S*", " ", text)
    # Strip standalone uppercase X boolean operators.
    text = re.sub(r"\b(AND|OR|NOT)\b", " ", text)
    # Strip remaining X punctuation operators.
    text = re.sub(r'[():"#@]', " ", text)

    # Normalise dashes and quotes.
    text = text.replace("\u2014", " ").replace("\u2013", " ")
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


def compact_x_query(raw: str, max_words: int = _DEFAULT_COMPACT_MAX_WORDS) -> str:
    """Distil natural-language input into a compact keyword query for X API v2.

    Runs :func:`sanitise_x_query`, drops English filler/stop words and
    case-insensitive duplicates, and keeps at most ``max_words`` high-signal
    keywords so agents never send full sentences to ``api.x.com``.
    """
    cleaned = sanitise_x_query(raw)
    limit = max(1, max_words)
    tokens = cleaned.split()
    if not tokens:
        return "trending topic"

    keywords: list[str] = []
    seen: set[str] = set()
    for token in tokens:
        lower = token.lower()
        if lower in _STOP_WORDS or lower in seen:
            continue
        seen.add(lower)
        keywords.append(token)
        if len(keywords) >= limit:
            break

    if not keywords:
        keywords = tokens[:limit]

    compact = " ".join(keywords)
    if len(compact) > _MAX_QUERY_LEN:
        compact = compact[:_MAX_QUERY_LEN].rsplit(" ", 1)[0]
    return compact or "trending topic"

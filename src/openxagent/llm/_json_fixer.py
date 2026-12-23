"""Resilient JSON extraction and repair for LLM structured outputs.

LLMs (including Gemini, Claude, and fallback models) occasionally emit
``<thinking>...</thinking>`` or ``<thought>...</thought>`` blocks, wrap JSON
payloads in Markdown code fences, prepend brief prose, or leave trailing commas.
This helper strips reasoning tags and normalises the JSON payload before strict
Pydantic validation runs.
"""

from __future__ import annotations

import json
import re
from typing import Any

_FENCE_RE = re.compile(r"```(?:json)?\s*([\s\S]*?)```", re.IGNORECASE)
_THINKING_TAG_RE = re.compile(
    r"<(?:thinking|thought|reasoning)\b[^>]*>[\s\S]*?</(?:thinking|thought|reasoning)>",
    re.IGNORECASE,
)


def strip_thinking_tags(text: str) -> str:
    """Remove ``<thinking>...</thinking>`` / ``<thought>...</thought>`` blocks."""
    return _THINKING_TAG_RE.sub("", text)


def _extract_balanced_block(text: str) -> str | None:
    """Return the first balanced ``{...}`` or ``[...]`` substring, respecting strings."""
    start_idx = -1
    open_ch = ""
    close_ch = ""
    for i, ch in enumerate(text):
        if ch == "{":
            start_idx, open_ch, close_ch = i, "{", "}"
            break
        if ch == "[":
            start_idx, open_ch, close_ch = i, "[", "]"
            break
    if start_idx == -1:
        return None

    depth = 0
    in_string = False
    escaped = False
    for j in range(start_idx, len(text)):
        ch = text[j]
        if in_string:
            if escaped:
                escaped = False
            elif ch == "\\":
                escaped = True
            elif ch == '"':
                in_string = False
            continue
        if ch == '"':
            in_string = True
        elif ch == open_ch:
            depth += 1
        elif ch == close_ch:
            depth -= 1
            if depth == 0:
                return text[start_idx : j + 1]
    return None


def _strip_trailing_commas(text: str) -> str:
    """Remove trailing commas before ``}`` or ``]`` outside JSON string literals."""
    out: list[str] = []
    in_string = False
    escaped = False
    n = len(text)
    i = 0
    while i < n:
        ch = text[i]
        if in_string:
            out.append(ch)
            if escaped:
                escaped = False
            elif ch == "\\":
                escaped = True
            elif ch == '"':
                in_string = False
            i += 1
            continue
        if ch == '"':
            in_string = True
            out.append(ch)
            i += 1
            continue
        if ch == ",":
            k = i + 1
            while k < n and text[k] in " \t\r\n":
                k += 1
            if k < n and text[k] in "}]":
                i += 1
                continue
        out.append(ch)
        i += 1
    return "".join(out)


def extract_and_fix_json(raw: str) -> str:
    """Extract and clean a JSON string from raw LLM output.

    Steps:
        1. Strip BOM, ``<thinking>...</thinking>`` blocks, and surrounding whitespace.
        2. Unwrap Markdown code fences (preferring blocks that contain JSON).
        3. Extract the first balanced ``{...}`` or ``[...]`` block if wrapped
           in surrounding prose.
        4. Strip trailing commas before ``}`` / ``]``.
    """
    cleaned = strip_thinking_tags(raw.lstrip("\ufeff")).strip()
    if not cleaned:
        return cleaned

    fences = _FENCE_RE.findall(cleaned)
    if fences:
        for block in fences:
            candidate = block.strip()
            if candidate.startswith(("{", "[")):
                cleaned = candidate
                break
        else:
            cleaned = fences[0].strip()

    if not cleaned.startswith(("{", "[")):
        extracted = _extract_balanced_block(cleaned)
        if extracted is not None:
            cleaned = extracted
    else:
        # Handle trailing prose after a valid root object/array.
        extracted = _extract_balanced_block(cleaned)
        if extracted is not None:
            cleaned = extracted

    return _strip_trailing_commas(cleaned)


def parse_llm_json(raw: str) -> Any:  # noqa: ANN401
    """Parse JSON from raw LLM output, applying tag/fence/prose/comma repair if needed.

    Raises:
        json.JSONDecodeError: When the content cannot be parsed even after repair.
    """
    try:
        return json.loads(raw)
    except json.JSONDecodeError:
        fixed = extract_and_fix_json(raw)
        return json.loads(fixed)

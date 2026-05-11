"""Text chunking — RecursiveCharacterTextSplitter wrapper.

Provides ``chunk_text()`` which wraps LangChain's
RecursiveCharacterTextSplitter with the project's default parameters
(512-token chunks, 50-token overlap) per PRD §Memory Layer.

References:
    - PRD §Memory Layer (chunking spec: 512 tokens)
    - HLD §8.1 (RecursiveCharacterTextSplitter, max 512 tokens)
    - Doc #4 §15.1 (FR-11.2: max 512 tokens per semantic paragraph)
"""

from __future__ import annotations

from langchain_text_splitters import RecursiveCharacterTextSplitter

# ---------------------------------------------------------------------------
# Constants — PRD §Memory Layer, HLD §8.1
# ---------------------------------------------------------------------------

DEFAULT_CHUNK_SIZE: int = 512
"""Maximum chunk size in tokens (approximated as 4 chars/token)."""

DEFAULT_CHUNK_OVERLAP: int = 50
"""Overlap between consecutive chunks in tokens (approx 4 chars/token)."""

_CHARS_PER_TOKEN: int = 4
"""Approximate characters per token for character-based splitting."""

_DEFAULT_SEPARATORS: list[str] = ["\n\n", "\n", ". ", " ", ""]


def chunk_text(
    text: str,
    *,
    chunk_size: int = DEFAULT_CHUNK_SIZE,
    chunk_overlap: int = DEFAULT_CHUNK_OVERLAP,
) -> list[str]:
    """Split *text* into chunks of at most *chunk_size* tokens.

    Uses LangChain ``RecursiveCharacterTextSplitter`` with separators
    tuned for paragraph-first splitting.  Character limits are derived
    from the token limits using a 4-char-per-token approximation.

    Args:
        text: Input document to chunk.
        chunk_size: Maximum tokens per chunk (default 512 per PRD).
        chunk_overlap: Overlap tokens between chunks (default 50).

    Returns:
        List of text chunks, each stripped of leading/trailing
        whitespace.  Empty or whitespace-only chunks are discarded.

    Examples:
        >>> chunk_text("Short text.")
        ['Short text.']
        >>> chunk_text("", chunk_size=100)
        []
    """
    if not text or not text.strip():
        return []

    char_chunk_size = chunk_size * _CHARS_PER_TOKEN
    char_overlap = chunk_overlap * _CHARS_PER_TOKEN

    splitter = RecursiveCharacterTextSplitter(
        chunk_size=char_chunk_size,
        chunk_overlap=char_overlap,
        separators=_DEFAULT_SEPARATORS,
        strip_whitespace=True,
    )

    raw_chunks = splitter.split_text(text)

    # Filter out any empty or whitespace-only chunks
    return [c for c in raw_chunks if c.strip()]

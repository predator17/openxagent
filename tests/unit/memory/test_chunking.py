"""Unit tests for memory chunking — RecursiveCharacterTextSplitter wrapper.

Tests verify AT-implicit: chunking of a known doc yields expected chunk
count; 512-token limit enforced; empty input; single-chunk doc;
multi-paragraph doc; chunk_overlap; custom chunk_size; whitespace
handling.

References:
    - PRD §Memory Layer
    - HLD §8.1 (chunking spec: 512 tokens, RecursiveCharacterTextSplitter)
    - Doc #4 §15.1 (FR-11.2: max 512 tokens)
"""

from __future__ import annotations

from openxagent.memory.chunking import (
    DEFAULT_CHUNK_OVERLAP,
    DEFAULT_CHUNK_SIZE,
    chunk_text,
)


class TestChunkTextBasic:
    """Basic chunking — known doc yields expected chunk count."""

    def test_multi_paragraph_doc_yields_multiple_chunks(self) -> None:
        """A long multi-paragraph document should be split into chunks."""
        paragraphs = [f"Paragraph {i}: " + "word " * 120 for i in range(5)]
        doc = "\n\n".join(paragraphs)
        chunks = chunk_text(doc)
        assert len(chunks) >= 2
        # All text should be covered (concatenated chunks contain all words)
        for para in paragraphs:
            assert para[:30] in "".join(chunks)

    def test_single_chunk_doc_returns_one_chunk(self) -> None:
        """A short document that fits within chunk_size returns one chunk."""
        doc = "This is a short document."
        chunks = chunk_text(doc)
        assert len(chunks) == 1
        assert chunks[0] == doc


class TestChunkTextTokenLimit:
    """512-token limit enforced per chunk."""

    def test_chunk_size_constant_is_512(self) -> None:
        """DEFAULT_CHUNK_SIZE must be 512 per PRD §Memory Layer."""
        assert DEFAULT_CHUNK_SIZE == 512

    def test_chunk_overlap_constant_is_50(self) -> None:
        """DEFAULT_CHUNK_OVERLAP must be 50 per plan."""
        assert DEFAULT_CHUNK_OVERLAP == 50

    def test_no_chunk_exceeds_token_limit(self) -> None:
        """No chunk should exceed approximately the token limit.

        RecursiveCharacterTextSplitter uses character-level splitting,
        so we approximate: 1 token ~= 4 characters. We allow 20% margin
        since character-based splitting isn't exact token counting.
        """
        char_limit = DEFAULT_CHUNK_SIZE * 4
        doc = "word " * 5000  # ~5000 tokens
        chunks = chunk_text(doc)
        for chunk in chunks:
            # Allow 20% margin for character-based approximation
            limit = char_limit * 1.2
            msg = f"Chunk length {len(chunk)} exceeds {limit}"
            assert len(chunk) <= limit, msg


class TestChunkTextEmptyInput:
    """Empty or whitespace-only input."""

    def test_empty_string_returns_empty_list(self) -> None:
        """Empty string should return empty list."""
        chunks = chunk_text("")
        assert chunks == []

    def test_whitespace_only_returns_empty_list(self) -> None:
        """Whitespace-only string should return empty list."""
        chunks = chunk_text("   \n\t  \n  ")
        assert chunks == []


class TestChunkTextCustomSize:
    """Custom chunk_size and chunk_overlap."""

    def test_custom_chunk_size(self) -> None:
        """Custom chunk_size produces proportionally more chunks (F-44)."""
        doc = "word " * 500
        chunks = chunk_text(doc, chunk_size=100)
        # 500 words (~2500 chars) @ size 100 tokens (= 400 chars at the
        # 4-chars-per-token approximation) must yield a count in the
        # right order of magnitude, not merely ">= 5" (which tolerated
        # 5x under-chunking).
        assert 5 <= len(chunks) <= 30
        # Size bound: chunk_size is in tokens at 4 chars/token.
        assert all(len(c) <= 100 * 4 for c in chunks)
        # No loss: with zero overlap the chunks reconstruct the exact
        # word count (the default overlap duplicates words across
        # chunks, so the exact-count check must disable it).
        no_overlap = chunk_text(doc, chunk_size=100, chunk_overlap=0)
        assert "".join(c.strip() + " " for c in no_overlap).count("word") == 500

    def test_custom_chunk_overlap(self) -> None:
        """Custom chunk_overlap is respected."""
        doc = "word " * 500
        chunks_default = chunk_text(doc, chunk_size=200, chunk_overlap=20)
        chunks_overlap = chunk_text(doc, chunk_size=200, chunk_overlap=100)
        # Higher overlap means more chunks (more redundant text)
        assert len(chunks_overlap) >= len(chunks_default)


class TestChunkTextWhitespace:
    """Whitespace handling in chunks."""

    def test_chunks_are_stripped(self) -> None:
        """Each chunk should not have leading/trailing whitespace."""
        doc = "  Some text here.  \n\n  More text follows.  "
        chunks = chunk_text(doc)
        for chunk in chunks:
            assert chunk == chunk.strip()

    def test_no_empty_chunks(self) -> None:
        """No chunk should be empty or whitespace-only."""
        doc = "word " * 1000
        chunks = chunk_text(doc)
        for chunk in chunks:
            assert chunk.strip() != ""

"""Tests for Tool protocol conformance across active X-only tools and stubs."""

from __future__ import annotations

import asyncio

import pytest

from pred17ator.models.tools import (
    ClipSimilarityInput,
    SafetyModerationInput,
    Tool,
    XSearchInput,
)
from pred17ator.tools.images import (
    ClipSimilarityStub,
    LLMImageAdapter,
    OpenRouterImageAdapter,
)
from pred17ator.tools.publishing import XPublisher
from pred17ator.tools.safety import SafetyModerationStub
from pred17ator.tools.search.x_search import XSearchStub
from pred17ator.tools.videos import FFmpegVideoAdapter, OpenRouterVideoAdapter


def _assert_is_tool(instance: object) -> None:
    """Verify instance satisfies the Tool protocol."""
    assert isinstance(instance, Tool), f"{type(instance).__name__} is not a Tool"


class TestXSearchStub:
    def test_is_tool(self) -> None:
        stub = XSearchStub()
        _assert_is_tool(stub)
        assert stub.name == "x.search"
        assert stub.version == "1.0"
        assert stub.is_idempotent is True

    def test_call_raises_not_implemented(self) -> None:
        stub = XSearchStub()
        with pytest.raises(NotImplementedError, match=r"not yet implemented"):
            asyncio.run(stub(XSearchInput(query="test"), idempotency_key="t:s:0"))


class TestOpenRouterMediaAdaptersProtocol:
    def test_openrouter_image_is_tool(self) -> None:
        adapter = OpenRouterImageAdapter(api_key="test-key")
        _assert_is_tool(adapter)
        assert adapter.name == "openrouter.image"
        assert adapter.version == "1.0"
        assert adapter.is_idempotent is True

    def test_openrouter_video_is_tool(self) -> None:
        adapter = OpenRouterVideoAdapter(api_key="test-key")
        _assert_is_tool(adapter)
        assert adapter.name == "openrouter.video"
        assert adapter.version == "1.0"
        assert adapter.is_idempotent is True

    def test_fallback_media_adapters_protocol(self) -> None:
        assert LLMImageAdapter.name == "llm.image_gen"
        assert FFmpegVideoAdapter.name == "ffmpeg.video"


class TestXPublisherProtocol:
    def test_is_tool(self) -> None:
        pub = XPublisher()
        _assert_is_tool(pub)
        assert pub.name == "publisher.x"
        assert pub.version == "1.0"
        assert pub.is_idempotent is True


class TestSafetyModerationStub:
    def test_is_tool(self) -> None:
        stub = SafetyModerationStub()
        _assert_is_tool(stub)
        assert stub.name == "safety.moderate"
        assert stub.version == "1.0"
        assert stub.is_idempotent is True

    def test_call_raises_not_implemented(self) -> None:
        stub = SafetyModerationStub()
        with pytest.raises(NotImplementedError, match=r"not yet implemented"):
            asyncio.run(
                stub(
                    SafetyModerationInput(text="test", target_platform="x"),
                    idempotency_key="t:s:0",
                )
            )


class TestClipSimilarityStub:
    def test_is_tool(self) -> None:
        stub = ClipSimilarityStub()
        _assert_is_tool(stub)
        assert stub.name == "clip.similarity"
        assert stub.version == "1.0"
        assert stub.is_idempotent is True

    def test_call_returns_envelope(self) -> None:
        stub = ClipSimilarityStub()
        result = asyncio.run(
            stub(
                ClipSimilarityInput(
                    candidate_uri="https://example.com/a.png",
                    reference_uris=["https://example.com/b.png"],
                ),
                idempotency_key="t:s:0",
            )
        )
        assert result.ok is True
        assert result.value is not None

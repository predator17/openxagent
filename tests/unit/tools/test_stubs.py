"""Tests for tool stub adapters — all 7 stubs.

TDD RED phase: these tests import from stub modules that don't yet exist.
Each stub MUST:
1. Implement the Tool protocol (name, version, input_model, output_model,
   is_idempotent, idempotency_key_template).
2. Raise NotImplementedError from async __call__.

References:
    - Doc #7 §18 (Tool Protocol)
    - Doc #7 §19 (Tool Signature Catalog)
    - TASK-009 acceptance criterion (f)
"""

from __future__ import annotations

import asyncio

import pytest

from pred17ator.models.tools import (
    ClipSimilarityInput,
    GrokImagineInput,
    PublisherInput,
    SafetyModerationInput,
    Tool,
    XSearchInput,
)
from pred17ator.tools.images.clip_similarity import ClipSimilarityStub
from pred17ator.tools.images.grok_imagine import GrokImagineStub
from pred17ator.tools.publishing.stub import MediumPublisherStub
from pred17ator.tools.publishing.wechat import WeChatPublisherStub
from pred17ator.tools.publishing.x import XPublisherStub
from pred17ator.tools.safety import SafetyModerationStub
from pred17ator.tools.search.x_search import XSearchStub

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _assert_is_tool(instance: object) -> None:
    """Verify instance satisfies the Tool protocol."""
    assert isinstance(instance, Tool), f"{type(instance).__name__} is not a Tool"


# ---------------------------------------------------------------------------
# X Search Stub
# ---------------------------------------------------------------------------


class TestXSearchStub:
    def test_is_tool(self) -> None:
        stub = XSearchStub()
        _assert_is_tool(stub)

    def test_name_and_version(self) -> None:
        stub = XSearchStub()
        assert stub.name == "x.search"
        assert stub.version == "1.0"

    def test_idempotent(self) -> None:
        stub = XSearchStub()
        assert stub.is_idempotent is True

    def test_call_raises_not_implemented(self) -> None:
        stub = XSearchStub()

        with pytest.raises(NotImplementedError, match=r"not yet implemented"):
            asyncio.run(
                stub(
                    XSearchInput(query="test"),
                    idempotency_key="t:s:0",
                )
            )


# ---------------------------------------------------------------------------
# Grok Imagine Stub
# ---------------------------------------------------------------------------


class TestGrokImagineStub:
    def test_is_tool(self) -> None:
        stub = GrokImagineStub()
        _assert_is_tool(stub)

    def test_name_and_version(self) -> None:
        stub = GrokImagineStub()
        assert stub.name == "grok.imagine"
        assert stub.version == "1.0"

    def test_idempotent(self) -> None:
        stub = GrokImagineStub()
        assert stub.is_idempotent is True

    def test_call_raises_not_implemented(self) -> None:
        stub = GrokImagineStub()

        with pytest.raises(NotImplementedError, match=r"not yet implemented"):
            asyncio.run(
                stub(
                    GrokImagineInput(
                        prompt="test",
                        reference_image_uris=["https://example.com/img.png"],
                    ),
                    idempotency_key="t:s:0",
                )
            )


# ---------------------------------------------------------------------------
# Medium Publisher Stub
# ---------------------------------------------------------------------------


class TestMediumPublisherStub:
    def test_is_tool(self) -> None:
        stub = MediumPublisherStub()
        _assert_is_tool(stub)

    def test_name_and_version(self) -> None:
        stub = MediumPublisherStub()
        assert stub.name == "publisher.medium"
        assert stub.version == "1.0"

    def test_idempotent(self) -> None:
        stub = MediumPublisherStub()
        assert stub.is_idempotent is True

    def test_call_raises_not_implemented(self) -> None:
        stub = MediumPublisherStub()

        with pytest.raises(NotImplementedError, match=r"not yet implemented"):
            asyncio.run(
                stub(
                    PublisherInput.model_construct({}),  # type: ignore[arg-type,call-arg]
                    idempotency_key="t:s:0",
                )
            )


# ---------------------------------------------------------------------------
# WeChat Publisher Stub
# ---------------------------------------------------------------------------


class TestWeChatPublisherStub:
    def test_is_tool(self) -> None:
        stub = WeChatPublisherStub()
        _assert_is_tool(stub)

    def test_name_and_version(self) -> None:
        stub = WeChatPublisherStub()
        assert stub.name == "publisher.wechat"
        assert stub.version == "1.0"

    def test_idempotent(self) -> None:
        stub = WeChatPublisherStub()
        assert stub.is_idempotent is True

    def test_call_raises_not_implemented(self) -> None:
        stub = WeChatPublisherStub()

        with pytest.raises(NotImplementedError, match=r"not yet implemented"):
            asyncio.run(
                stub(
                    PublisherInput.model_construct({}),  # type: ignore[arg-type,call-arg]
                    idempotency_key="t:s:0",
                )
            )


# ---------------------------------------------------------------------------
# X Publisher Stub
# ---------------------------------------------------------------------------


class TestXPublisherStub:
    def test_is_tool(self) -> None:
        stub = XPublisherStub()
        _assert_is_tool(stub)

    def test_name_and_version(self) -> None:
        stub = XPublisherStub()
        assert stub.name == "publisher.x"
        assert stub.version == "1.0"

    def test_idempotent(self) -> None:
        stub = XPublisherStub()
        assert stub.is_idempotent is True

    def test_call_raises_not_implemented(self) -> None:
        stub = XPublisherStub()

        with pytest.raises(NotImplementedError, match=r"not yet implemented"):
            asyncio.run(
                stub(
                    PublisherInput.model_construct({}),  # type: ignore[arg-type,call-arg]
                    idempotency_key="t:s:0",
                )
            )


# ---------------------------------------------------------------------------
# Safety Moderation Stub
# ---------------------------------------------------------------------------


class TestSafetyModerationStub:
    def test_is_tool(self) -> None:
        stub = SafetyModerationStub()
        _assert_is_tool(stub)

    def test_name_and_version(self) -> None:
        stub = SafetyModerationStub()
        assert stub.name == "safety.moderate"
        assert stub.version == "1.0"

    def test_idempotent(self) -> None:
        stub = SafetyModerationStub()
        assert stub.is_idempotent is True

    def test_call_raises_not_implemented(self) -> None:
        stub = SafetyModerationStub()

        with pytest.raises(NotImplementedError, match=r"not yet implemented"):
            asyncio.run(
                stub(
                    SafetyModerationInput(
                        text="test",
                        target_platform="medium",
                    ),
                    idempotency_key="t:s:0",
                )
            )


# ---------------------------------------------------------------------------
# CLIP Similarity Stub
# ---------------------------------------------------------------------------


class TestClipSimilarityStub:
    def test_is_tool(self) -> None:
        stub = ClipSimilarityStub()
        _assert_is_tool(stub)

    def test_name_and_version(self) -> None:
        stub = ClipSimilarityStub()
        assert stub.name == "clip.similarity"
        assert stub.version == "1.0"

    def test_idempotent(self) -> None:
        stub = ClipSimilarityStub()
        assert stub.is_idempotent is True

    def test_call_returns_envelope(self) -> None:
        """TASK-031: ClipSimilarityStub (now ClipSimilarityTool) returns a
        ToolEnvelope instead of raising (the tool has a real impl with an
        injectable scorer)."""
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

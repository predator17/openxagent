"""Unit tests for XSearchTool -- X (Twitter) search adapter.

Validates the real (non-stub) XSearchTool implementation:
- Input/output contract validation
- ToolEnvelope wrapping (ok/error mutual exclusivity)
- Idempotency key propagation
- Error handling (returns error envelope, never raises)
- Field validation for XSearchInput and XSearchOutput

References:
    - Doc #7 section 18 (Tool Protocol)
    - Doc #7 section 19.1 (X Search I/O)
    - TASK-016 acceptance criteria
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch

import httpx
from pydantic import ValidationError
import pytest

from pred17ator.models.base import CostBreakdown
from pred17ator.models.errors import ErrorEnvelope
from pred17ator.models.tools import (
    Tool,
    XSearchHit,
    XSearchInput,
    XSearchOutput,
    make_idempotency_key,
)
from pred17ator.tools.search.x_search import XSearchTool

# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------


@pytest.fixture()
def xsearch_tool() -> Any:
    """Provide an XSearchTool with proper cleanup after each test."""
    tool = XSearchTool()
    yield tool
    # Close the httpx AsyncClient to prevent ResourceWarning.
    # No event loop is running at fixture teardown.
    import asyncio

    asyncio.run(tool.aclose())


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

_SAMPLE_HITS_DATA: list[dict[str, Any]] = [
    {
        "post_id": "x_001",
        "author_handle": "user1",
        "text": "Trending topic about AI",
        "likes": 150,
        "reposts": 30,
        "captured_at": datetime(2026, 5, 12, 10, 0, tzinfo=UTC),
    },
    {
        "post_id": "x_002",
        "author_handle": "user2",
        "text": "Another AI insight",
        "likes": 80,
        "reposts": 12,
        "captured_at": datetime(2026, 5, 12, 9, 30, tzinfo=UTC),
    },
]


def _make_mock_response(
    status_code: int = 200,
    json_data: dict[str, Any] | None = None,
) -> MagicMock:
    """Create a mock httpx.Response."""
    resp = MagicMock(spec=httpx.Response)
    resp.status_code = status_code
    if json_data is None:
        json_data = {
            "hits": _SAMPLE_HITS_DATA,
            "rate_limit_remaining": 100,
        }
    resp.json.return_value = json_data
    resp.raise_for_status = MagicMock()
    if status_code >= 400:
        resp.raise_for_status.side_effect = httpx.HTTPStatusError(
            message=f"HTTP {status_code}",
            request=MagicMock(),
            response=resp,
        )
    return resp


def _make_input(**overrides: Any) -> XSearchInput:
    """Build a valid XSearchInput with defaults."""
    defaults: dict[str, Any] = {
        "query": "artificial intelligence",
        "mode": "semantic",
        "max_results": 25,
    }
    defaults.update(overrides)
    return XSearchInput(**defaults)


# ---------------------------------------------------------------------------
# Tests: XSearchTool satisfies Tool Protocol
# ---------------------------------------------------------------------------


class TestXSearchToolProtocol:
    """Verify XSearchTool implements the Tool protocol correctly."""

    def test_is_tool_instance(self, xsearch_tool: XSearchTool) -> None:
        """XSearchTool must satisfy the Tool protocol."""
        assert isinstance(xsearch_tool, Tool)

    def test_class_attributes(self) -> None:
        """Verify name, version, input_model, output_model."""
        assert XSearchTool.name == "x.search"
        assert XSearchTool.version == "1.0"
        assert XSearchTool.input_model is XSearchInput
        assert XSearchTool.output_model is XSearchOutput

    def test_is_idempotent(self) -> None:
        """XSearchTool is idempotent (GET-based search)."""
        assert XSearchTool.is_idempotent is True


# ---------------------------------------------------------------------------
# Tests: Input/Output contracts
# ---------------------------------------------------------------------------


class TestXSearchInputOutput:
    """Verify XSearchInput and XSearchOutput field validation."""

    def test_input_requires_query(self) -> None:
        """XSearchInput must have a non-empty query."""
        with pytest.raises(ValidationError):
            XSearchInput(query="")

    def test_input_query_max_length(self) -> None:
        """Query longer than 512 chars is rejected."""
        with pytest.raises(ValidationError):
            XSearchInput(query="x" * 513)

    def test_input_max_results_bounds(self) -> None:
        """max_results must be 1..100."""
        with pytest.raises(ValidationError):
            XSearchInput(query="test", max_results=0)
        with pytest.raises(ValidationError):
            XSearchInput(query="test", max_results=101)

    def test_output_requires_hits_and_rate_limit(self) -> None:
        """XSearchOutput must have hits list and rate_limit_remaining."""
        hit = XSearchHit(
            post_id="p1",
            author_handle="u1",
            text="hello",
            likes=5,
            reposts=1,
            captured_at=datetime(2026, 5, 12, 10, 0, tzinfo=UTC),
        )
        output = XSearchOutput(hits=[hit], rate_limit_remaining=50)
        assert len(output.hits) == 1
        assert output.rate_limit_remaining == 50


# ---------------------------------------------------------------------------
# Tests: Successful tool call
# ---------------------------------------------------------------------------


class TestXSearchToolSuccess:
    """Verify successful tool execution returns ok envelope."""

    @pytest.mark.asyncio
    async def test_successful_call_returns_ok_envelope(
        self,
        xsearch_tool: XSearchTool,
    ) -> None:
        """Successful call produces ToolEnvelope with ok=True."""
        inp = _make_input()
        key = make_idempotency_key("t1", "x_search", 0)

        mock_resp = _make_mock_response()

        with patch.object(
            xsearch_tool,
            "_client",
        ) as mock_client:
            mock_client.get = AsyncMock(return_value=mock_resp)
            envelope = await xsearch_tool(inp, idempotency_key=key)

        assert envelope.ok is True
        assert envelope.error is None
        assert isinstance(envelope.value, XSearchOutput)

    @pytest.mark.asyncio
    async def test_envelope_carries_idempotency_key(
        self,
        xsearch_tool: XSearchTool,
    ) -> None:
        """The returned envelope preserves the idempotency_key."""
        inp = _make_input()
        key = make_idempotency_key("t1", "x_search", 0)

        mock_resp = _make_mock_response()

        with patch.object(
            xsearch_tool,
            "_client",
        ) as mock_client:
            mock_client.get = AsyncMock(return_value=mock_resp)
            envelope = await xsearch_tool(inp, idempotency_key=key)

        assert envelope.idempotency_key == key

    @pytest.mark.asyncio
    async def test_successful_output_has_hits(
        self,
        xsearch_tool: XSearchTool,
    ) -> None:
        """Output contains parsed XSearchHit objects."""
        inp = _make_input()
        key = make_idempotency_key("t1", "x_search", 0)

        mock_resp = _make_mock_response()

        with patch.object(
            xsearch_tool,
            "_client",
        ) as mock_client:
            mock_client.get = AsyncMock(return_value=mock_resp)
            envelope = await xsearch_tool(inp, idempotency_key=key)

        assert envelope.ok
        assert envelope.value is not None
        assert len(envelope.value.hits) == 2
        assert envelope.value.hits[0].post_id == "x_001"
        assert envelope.value.rate_limit_remaining == 100

    @pytest.mark.asyncio
    async def test_envelope_has_cost_and_latency(
        self,
        xsearch_tool: XSearchTool,
    ) -> None:
        """Envelope must have a valid CostBreakdown and latency_ms."""
        inp = _make_input()
        key = make_idempotency_key("t1", "x_search", 0)

        mock_resp = _make_mock_response()

        with patch.object(
            xsearch_tool,
            "_client",
        ) as mock_client:
            mock_client.get = AsyncMock(return_value=mock_resp)
            envelope = await xsearch_tool(inp, idempotency_key=key)

        assert envelope.latency_ms >= 0
        assert isinstance(envelope.cost, CostBreakdown)
        assert envelope.cost.total_usd >= 0.0

    @pytest.mark.asyncio
    async def test_envelope_tool_name_and_version(
        self,
        xsearch_tool: XSearchTool,
    ) -> None:
        """Envelope carries the tool name and version."""
        inp = _make_input()
        key = make_idempotency_key("t1", "x_search", 0)

        mock_resp = _make_mock_response()

        with patch.object(
            xsearch_tool,
            "_client",
        ) as mock_client:
            mock_client.get = AsyncMock(return_value=mock_resp)
            envelope = await xsearch_tool(inp, idempotency_key=key)

        assert envelope.tool_name == "x.search"
        assert envelope.tool_version == "1.0"


# ---------------------------------------------------------------------------
# Tests: Error handling
# ---------------------------------------------------------------------------


class TestXSearchToolErrors:
    """Verify error handling returns error envelopes, never raises."""

    @pytest.mark.asyncio
    async def test_http_error_returns_error_envelope(
        self,
        xsearch_tool: XSearchTool,
    ) -> None:
        """HTTP 429/500 returns ToolEnvelope with ok=False, error set."""
        inp = _make_input()
        key = make_idempotency_key("t1", "x_search", 0)

        mock_resp = _make_mock_response(status_code=429)

        with patch.object(
            xsearch_tool,
            "_client",
        ) as mock_client:
            mock_client.get = AsyncMock(return_value=mock_resp)
            envelope = await xsearch_tool(inp, idempotency_key=key)

        assert envelope.ok is False
        assert envelope.error is not None
        assert isinstance(envelope.error, ErrorEnvelope)
        assert envelope.value is None

    @pytest.mark.asyncio
    async def test_network_error_returns_error_envelope(
        self,
        xsearch_tool: XSearchTool,
    ) -> None:
        """Connection error returns ToolEnvelope with ok=False."""
        inp = _make_input()
        key = make_idempotency_key("t1", "x_search", 0)

        with patch.object(
            xsearch_tool,
            "_client",
        ) as mock_client:
            mock_client.get = AsyncMock(
                side_effect=httpx.ConnectError("Connection refused"),
            )
            envelope = await xsearch_tool(inp, idempotency_key=key)

        assert envelope.ok is False
        assert envelope.error is not None

    @pytest.mark.asyncio
    async def test_invalid_json_returns_error_envelope(
        self,
        xsearch_tool: XSearchTool,
    ) -> None:
        """Malformed API response returns error envelope."""
        inp = _make_input()
        key = make_idempotency_key("t1", "x_search", 0)

        mock_resp = MagicMock(spec=httpx.Response)
        mock_resp.status_code = 200
        mock_resp.raise_for_status = MagicMock()
        mock_resp.json.side_effect = ValueError("Invalid JSON")

        with patch.object(
            xsearch_tool,
            "_client",
        ) as mock_client:
            mock_client.get = AsyncMock(return_value=mock_resp)
            envelope = await xsearch_tool(inp, idempotency_key=key)

        assert envelope.ok is False
        assert envelope.error is not None

    @pytest.mark.asyncio
    async def test_error_envelope_is_not_retryable_on_4xx(
        self,
        xsearch_tool: XSearchTool,
    ) -> None:
        """Client errors (4xx) are marked as non-retryable."""
        inp = _make_input()
        key = make_idempotency_key("t1", "x_search", 0)

        mock_resp = _make_mock_response(status_code=400)

        with patch.object(
            xsearch_tool,
            "_client",
        ) as mock_client:
            mock_client.get = AsyncMock(return_value=mock_resp)
            envelope = await xsearch_tool(inp, idempotency_key=key)

        assert envelope.ok is False
        assert envelope.error is not None
        assert envelope.error.retryable is False

    @pytest.mark.asyncio
    async def test_error_envelope_is_retryable_on_5xx(
        self,
        xsearch_tool: XSearchTool,
    ) -> None:
        """Server errors (5xx) are marked as retryable."""
        inp = _make_input()
        key = make_idempotency_key("t1", "x_search", 0)

        mock_resp = _make_mock_response(status_code=500)

        with patch.object(
            xsearch_tool,
            "_client",
        ) as mock_client:
            mock_client.get = AsyncMock(return_value=mock_resp)
            envelope = await xsearch_tool(inp, idempotency_key=key)

        assert envelope.ok is False
        assert envelope.error is not None
        assert envelope.error.retryable is True

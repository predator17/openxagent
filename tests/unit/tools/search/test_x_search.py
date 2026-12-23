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

from openxagent.models.base import CostBreakdown
from openxagent.models.errors import ErrorEnvelope
from openxagent.models.tools import (
    Tool,
    XSearchHit,
    XSearchInput,
    XSearchOutput,
    make_idempotency_key,
)
from openxagent.tools.search.x_search import XSearchTool

# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------


@pytest.fixture()
def xsearch_tool() -> Any:
    """Provide an XSearchTool with a mock client (no real sockets)."""
    tool = XSearchTool.__new__(XSearchTool)
    tool._base_url = "https://api.x.com/2"
    tool._timeout_s = 30.0
    tool._bearer_token = ""
    tool._client = MagicMock()
    yield tool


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


class TestXSearchV2APIContractAndQuerySanitizer:
    """Verify X API v2 params, expansions, rate-limit header, UTC, and query sanitizer."""

    @pytest.mark.asyncio
    async def test_v2_params_expansions_headers_and_timezone_conversion(
        self,
        xsearch_tool: XSearchTool,
    ) -> None:
        from datetime import timedelta

        mock_resp = MagicMock(spec=httpx.Response)
        mock_resp.status_code = 200
        mock_resp.headers = httpx.Headers({"x-rate-limit-remaining": "177"})
        mock_resp.raise_for_status = MagicMock()
        mock_resp.json.return_value = {
            "data": [
                {
                    "id": "999111",
                    "author_id": "u42",
                    "text": "Gemini Neon benchmarks",
                    "created_at": "2026-12-22T10:00:00+08:00",
                    "public_metrics": {"like_count": 42, "retweet_count": 9},
                }
            ],
            "includes": {"users": [{"id": "u42", "username": "ai_builder"}]},
        }

        with patch.object(xsearch_tool, "_client") as mock_client:
            mock_client.get = AsyncMock(return_value=mock_resp)
            env = await xsearch_tool(
                XSearchInput(query="Gemini Neon"),
                idempotency_key="t1:x.search:0",
            )

        assert env.ok is True
        assert env.value is not None
        assert env.value.rate_limit_remaining == 177
        hit = env.value.hits[0]
        assert hit.author_handle == "ai_builder"
        assert hit.likes == 42
        assert hit.reposts == 9
        # 10:00+08:00 MUST convert to 02:00 UTC (not 10:00 UTC!).
        assert hit.captured_at == datetime(2026, 12, 22, 2, 0, tzinfo=UTC)
        assert hit.captured_at.utcoffset() == timedelta(0)

        sent_params = mock_client.get.call_args.kwargs["params"]
        assert "public_metrics" in sent_params["tweet.fields"]
        assert sent_params["expansions"] == "author_id"
        assert sent_params["user.fields"] == "username"

    def test_sanitise_x_query_strips_operators_before_colons(self) -> None:
        from openxagent.tools.search._query_util import sanitise_x_query

        cleaned = sanitise_x_query("from:elonmusk is:retweet AI AND ML OR LLM NOT spam")
        assert "from" not in cleaned
        assert "elonmusk" not in cleaned
        assert "retweet" not in cleaned
        assert " AND " not in f" {cleaned} "
        assert " OR " not in f" {cleaned} "
        assert " NOT " not in f" {cleaned} "
        assert "AI" in cleaned
        assert "ML" in cleaned

    def test_compact_x_query_distils_long_sentence_to_keywords(self) -> None:
        from openxagent.tools.search._query_util import compact_x_query

        long_sentence = (
            "Trending: How Autonomous AI Agents Are Quietly Reshaping the Future "
            "of Modern Software Engineering Workflows in 2026 (NYSE: NVDA) — "
            "from:someone AND a deep technical breakdown of orchestration"
        )
        compact = compact_x_query(long_sentence, max_words=6)
        words = compact.split()
        assert 1 <= len(words) <= 6
        assert "the" not in [w.lower() for w in words]
        assert "of" not in [w.lower() for w in words]
        assert "from" not in [w.lower() for w in words]
        assert "Autonomous" in words
        assert "AI" in words
        assert "Agents" in words

    @pytest.mark.asyncio
    async def test_401_trips_per_token_circuit_and_emits_degraded_activity(self) -> None:
        from openxagent.models.activity import ActivityEvent, activity_scope
        from openxagent.tools.search.x_search import reset_x_auth_circuit

        def _tool_for(token: str) -> XSearchTool:
            t = XSearchTool.__new__(XSearchTool)
            t._base_url, t._timeout_s, t._bearer_token, t._client = (
                "https://api.x.com/2",
                30.0,
                token,
                MagicMock(),
            )
            return t

        reset_x_auth_circuit()
        try:
            tool = _tool_for("bad-token-401")  # pragma: allowlist secret
            events: list[ActivityEvent] = []
            with (
                activity_scope(events.append, node="researcher"),
                patch.object(tool, "_client") as mock_client,
            ):
                mock_client.get = AsyncMock(return_value=_make_mock_response(status_code=401))
                env1 = await tool(
                    XSearchInput(
                        query=(
                            "This is a twenty word natural language sentence about how "
                            "autonomous multi agent systems transform production workflows daily"
                        )
                    ),
                    idempotency_key="t1:x.search:0",
                )
                assert not env1.ok and env1.error and env1.error.code == "tool.x_search.auth_failed"
                assert mock_client.get.call_count == 1
                assert len(mock_client.get.call_args.kwargs["params"]["query"].split()) <= 6

                # Second call with same token MUST short-circuit without hitting HTTP!
                env2 = await tool(
                    XSearchInput(query="another topic query"),
                    idempotency_key="t1:x.search:1",
                )
                assert not env2.ok and env2.error and env2.error.code == "tool.x_search.auth_failed"
                assert "short-circuited" in env2.error.message.lower()
                assert mock_client.get.call_count == 1

            tool_results = [e for e in events if e.kind == "tool_result"]
            assert len(tool_results) == 2
            assert tool_results[0].meta["x_search_degraded"] is True
            assert tool_results[0].meta["status_code"] == 401
            assert tool_results[0].meta["short_circuited"] is False
            assert tool_results[1].meta["x_search_degraded"] is True
            assert tool_results[1].meta["short_circuited"] is True

            # A different token must NOT be blocked by the first token's circuit.
            other_tool = _tool_for("good-token-200")  # pragma: allowlist secret
            ok_events: list[ActivityEvent] = []
            with (
                activity_scope(ok_events.append, node="scout"),
                patch.object(other_tool, "_client") as other_client,
            ):
                other_client.get = AsyncMock(return_value=_make_mock_response(status_code=200))
                env3 = await other_tool(
                    XSearchInput(query="AI agents"),
                    idempotency_key="t2:x.search:0",
                )
            assert env3.ok is True
            result_ev = next(e for e in ok_events if e.kind == "tool_result")
            assert result_ev.meta["tweet_count"] == 2
        finally:
            reset_x_auth_circuit()

    @pytest.mark.asyncio
    async def test_x_search_tool_resolves_openxagent_x_bearer_token(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Wave 2B: XSearchTool prefers OPENXAGENT_X_BEARER_TOKEN over X_BEARER_TOKEN."""
        monkeypatch.setenv("X_BEARER_TOKEN", "legacy-bearer")
        monkeypatch.setenv("OPENXAGENT_X_BEARER_TOKEN", "openxagent-primary-bearer")
        monkeypatch.setenv("OPENXAGENT_X_SEARCH_BACKEND", "x_api")

        captured_auth: list[str] = []

        def _handler(request: httpx.Request) -> httpx.Response:
            captured_auth.append(request.headers.get("Authorization", ""))
            return httpx.Response(200, json={"data": []})

        tool = XSearchTool(backend="x_api")
        await tool.aclose()
        tool._client = httpx.AsyncClient(
            base_url="https://api.x.com/2",
            transport=httpx.MockTransport(_handler),
            headers={"Authorization": f"Bearer {tool._bearer_token}"},
        )
        try:
            assert tool._bearer_token == "openxagent-primary-bearer"  # noqa: S105
            env = await tool(XSearchInput(query="AI agents"), idempotency_key="t:x:bearer")
            assert env.ok is True
            assert captured_auth == ["Bearer openxagent-primary-bearer"]
        finally:
            await tool.aclose()

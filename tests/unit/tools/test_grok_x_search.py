"""Unit tests for Grok 4.7 live X Search, XSearchTool routing, and D12 query sanitization."""

from __future__ import annotations

from datetime import UTC, datetime
import json
from typing import Any
from unittest.mock import AsyncMock, MagicMock

import httpx
import pytest

from openxagent.models.activity import ActivityEvent, activity_scope
from openxagent.models.errors import BudgetExceededError
from openxagent.models.tools import XSearchInput
from openxagent.observability.cost import CostTracker
from openxagent.tools.search._query_util import compact_x_query, sanitise_x_query
from openxagent.tools.search.grok_x_search import (
    DEFAULT_GROK_X_SEARCH_MODEL,
    GrokXSearchClient,
)
from openxagent.tools.search.x_search import XSearchTool, reset_x_auth_circuit


def _sample_responses_payload(
    *,
    posts: list[dict[str, Any]] | None = None,
    raw_text: str | None = None,
    annotations: list[dict[str, Any]] | None = None,
    cost: float = 0.03812,
) -> dict[str, Any]:
    text = raw_text if raw_text is not None else json.dumps({"posts": posts or []})
    return {
        "id": "resp_test_1",
        "model": DEFAULT_GROK_X_SEARCH_MODEL,
        "output": [
            {"type": "reasoning", "id": "r1", "summary": []},
            {
                "type": "web_search_call",
                "id": "ws1",
                "status": "completed",
                "action": {"type": "search", "query": "AAA games 2028"},
            },
            {
                "type": "message",
                "role": "assistant",
                "content": [
                    {
                        "type": "output_text",
                        "text": text,
                        "annotations": annotations or [],
                    }
                ],
            },
        ],
        "usage": {
            "input_tokens": 8100,
            "output_tokens": 520,
            "output_tokens_details": {"reasoning_tokens": 145},
            "total_tokens": 8620,
            "cost": cost,
        },
    }


class TestD12ContractionAndPossessiveQuerySanitizer:
    """Verify D12 fixes contractions, curly apostrophes, possessives, and stray 1-char tokens."""

    def test_reproduced_contraction_and_possessive_cases(self) -> None:
        assert compact_x_query("Isn't NVIDIA's new GPU delayed?") == "NVIDIA new GPU delayed"
        assert (
            compact_x_query("Isn\u2019t GTA 6's release what gamers don't expect?")
            == "GTA 6 release gamers expect"
        )
        assert (
            compact_x_query("Why can't AAA games ship bug-free in 2028?")
            == "AAA games ship bug free 2028"
        )
        assert (
            compact_x_query("It's Sony's PS6 vs Xbox's next console")
            == "Sony PS6 Xbox next console"
        )
        assert (
            compact_x_query("We're seeing AI's impact \u2014 won't it change everything?")
            == "seeing AI impact change everything"
        )

    def test_plural_possessive_and_single_char_fragment_handling(self) -> None:
        assert compact_x_query("gamers' expectations on X platform a b c") == (
            "gamers expectations X platform"
        )
        cleaned = sanitise_x_query("Isn\u2019t NVIDIA\u2019s GPU delayed?")
        assert " t " not in f" {cleaned} "
        assert " s " not in f" {cleaned} "


class TestGrokXSearchClient:
    """Verify Grok 4.7 wire format, parsing, cost ledger recording, and budget checks."""

    @pytest.mark.asyncio
    async def test_payload_parsing_cost_recording_and_activities(self) -> None:
        captured: dict[str, Any] = {}

        def handler(request: httpx.Request) -> httpx.Response:
            captured["url"] = str(request.url)
            captured["auth"] = request.headers.get("Authorization")
            captured["body"] = json.loads(request.content.decode("utf-8"))
            return httpx.Response(
                200,
                json=_sample_responses_payload(
                    posts=[
                        {
                            "post_id": "2134736828053750170",
                            "author_handle": "@GameGPU_com",
                            "text": "Next-gen AAA lineup for 2028 looks massive.",
                            "url": "https://x.com/GameGPU_com/status/2134736828053750170",
                            "created_at": "2026-12-20T14:30:00Z",
                            "likes": 354,
                            "reposts": 43,
                            "replies": 12,
                        },
                        {
                            "author_handle": "GoatArmageddon",
                            "text": "Waiting for 2028 releases without crunch.",
                            # Missing post_id & url -> hydrated from url_citation annotation!
                            "created_at": "2026-12-19T09:15:00+00:00",
                            "likes": 21,
                            "reposts": 5,
                        },
                    ],
                    annotations=[
                        {
                            "type": "url_citation",
                            "url": "https://x.com/i/status/2133644627374968992",
                            "title": "X post",
                            "start_index": 0,
                            "end_index": 0,
                        }
                    ],
                    cost=0.04125,
                ),
            )

        tracker = CostTracker(global_cap_usd=5.0)
        events: list[ActivityEvent] = []
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http_client:
            client = GrokXSearchClient(
                api_key="or-test-key",  # pragma: allowlist secret
                cost_tracker=tracker,
                thread_id="thread-grok-1",
                client=http_client,
            )
            with activity_scope(events.append, node="scout"):
                result = await client.search(
                    "AAA games 2028",
                    max_results=5,
                    from_date="2026-12-01",
                    to_date="2026-12-22",
                    allowed_x_handles=["@GameGPU_com"],
                    agent="scout",
                )

        assert captured["url"] == "https://openrouter.ai/api/v1/responses"
        assert captured["auth"] == "Bearer or-test-key"
        body = captured["body"]
        assert body["model"] == DEFAULT_GROK_X_SEARCH_MODEL
        assert body["reasoning"] == {"effort": "low"}
        assert body["max_output_tokens"] == 2000
        assert body["max_tool_calls"] == 2
        tool_spec = body["tools"][0]
        assert tool_spec["type"] == "openrouter:web_search"
        assert tool_spec["parameters"]["engine"] == "native"
        assert tool_spec["parameters"]["x_search"] == {
            "from_date": "2026-12-01",
            "to_date": "2026-12-22",
            "allowed_x_handles": ["GameGPU_com"],
        }

        assert len(result.hits) == 2
        assert result.hits[0].post_id == "2134736828053750170"
        assert result.hits[0].author_handle == "GameGPU_com"
        assert result.hits[0].likes == 354
        assert result.hits[0].reposts == 43
        assert result.hits[0].captured_at == datetime(2026, 12, 20, 14, 30, tzinfo=UTC)
        assert result.hits[1].post_id == "2133644627374968992"
        assert result.cost_usd == pytest.approx(0.04125)
        assert result.prompt_tokens == 8100
        assert result.completion_tokens == 520
        assert result.reasoning_tokens == 145

        # Authoritative usage.cost recorded in CostTracker.
        assert tracker.get_global_spend() == pytest.approx(0.04125)
        calls = tracker.list_calls("thread-grok-1")
        assert len(calls) == 1
        assert calls[0]["model"] == DEFAULT_GROK_X_SEARCH_MODEL
        assert calls[0]["modality"] == "text"
        assert calls[0]["agent"] == "scout"

        # Crisp activities emitted.
        call_ev = next(e for e in events if e.kind == "tool_call")
        res_ev = next(e for e in events if e.kind == "tool_result")
        assert call_ev.title == "Searching live X via Grok 4.7"
        assert res_ev.title == "Grok 4.7 returned 2 live X posts"
        assert res_ev.meta["backend"] == "grok"
        assert res_ev.meta["x_search_degraded"] is False
        assert res_ev.meta["tweet_count"] == 2
        assert res_ev.meta["cost_usd"] == pytest.approx(0.04125)

    @pytest.mark.asyncio
    async def test_annotation_fallback_when_output_text_not_json(self) -> None:
        def handler(_request: httpx.Request) -> httpx.Response:
            return httpx.Response(
                200,
                json=_sample_responses_payload(
                    raw_text="Here are two trending posts about AI chips.",
                    annotations=[
                        {
                            "type": "url_citation",
                            "url": "https://x.com/chip_analyst/status/999000111",
                            "title": "AI chip supply update",
                        }
                    ],
                    cost=0.031,
                ),
            )

        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http_client:
            client = GrokXSearchClient(
                api_key="or-key",  # pragma: allowlist secret
                client=http_client,
            )
            result = await client.search("AI chips", max_results=3)

        assert len(result.hits) == 1
        assert result.hits[0].post_id == "999000111"
        assert result.hits[0].author_handle == "chip_analyst"
        assert result.hits[0].text == "AI chip supply update"

    @pytest.mark.asyncio
    async def test_preflight_budget_blocks_before_network_call(self) -> None:
        called = False

        def handler(_request: httpx.Request) -> httpx.Response:
            nonlocal called
            called = True
            return httpx.Response(200, json={})

        tracker = CostTracker(global_cap_usd=1.0)
        with pytest.raises(BudgetExceededError):
            tracker.record_call("t-over", "writer", 1.05)

        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http_client:
            client = GrokXSearchClient(
                api_key="or-key",  # pragma: allowlist secret
                cost_tracker=tracker,
                thread_id="t-over",
                client=http_client,
            )
            with pytest.raises(BudgetExceededError):
                await client.search("AI news")

        assert called is False

    @pytest.mark.asyncio
    async def test_mutually_exclusive_handle_filters_raise_value_error(self) -> None:
        async with httpx.AsyncClient(
            transport=httpx.MockTransport(lambda _r: httpx.Response(200, json={}))
        ) as http_client:
            client = GrokXSearchClient(
                api_key="or-key",  # pragma: allowlist secret
                client=http_client,
            )
            with pytest.raises(ValueError, match="mutually exclusive"):
                await client.search(
                    "AI",
                    allowed_x_handles=["a"],
                    excluded_x_handles=["b"],
                )


class TestXSearchToolBackendRouting:
    """Verify XSearchTool backend resolution, Grok primary routing, and 401 failover."""

    def test_active_backend_resolution(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.delenv("OPENXAGENT_X_SEARCH_BACKEND", raising=False)
        monkeypatch.delenv("OPENXAGENT_OPENROUTER_API_KEY", raising=False)
        monkeypatch.delenv("OPENROUTER_API_KEY", raising=False)
        monkeypatch.delenv("X_BEARER_TOKEN", raising=False)

        # Auto with OpenRouter key + env X_BEARER_TOKEN -> prefers Grok!
        monkeypatch.setenv("X_BEARER_TOKEN", "dead-env-token")
        t_grok = XSearchTool(openrouter_api_key="or-key")  # pragma: allowlist secret
        assert t_grok.active_backend == "grok"

        # Auto with explicit bearer_token -> starts on x_api (for test/caller compatibility).
        t_xapi = XSearchTool(
            bearer_token="explicit-token",  # noqa: S106  # pragma: allowlist secret
            openrouter_api_key="or-key",  # pragma: allowlist secret
        )
        assert t_xapi.active_backend == "x_api"

        # Explicit grok backend without key -> none.
        t_none = XSearchTool(backend="grok")
        assert t_none.active_backend == "none"

    @pytest.mark.asyncio
    async def test_auto_mode_uses_grok_primary_with_zero_x_api_calls(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setenv("X_BEARER_TOKEN", "dead-token")
        tracker = CostTracker(global_cap_usd=5.0)
        grok_http = httpx.AsyncClient(
            transport=httpx.MockTransport(
                lambda _r: httpx.Response(
                    200,
                    json=_sample_responses_payload(
                        posts=[
                            {
                                "post_id": "555111",
                                "author_handle": "real_dev",
                                "text": "Grok 4.7 live X search works!",
                                "created_at": "2026-12-21T12:00:00Z",
                                "likes": 120,
                                "reposts": 18,
                            }
                        ],
                        cost=0.033,
                    ),
                )
            )
        )
        tool = XSearchTool(
            cost_tracker=tracker,
            thread_id="t-auto",
            backend="auto",
            openrouter_api_key="or-key",  # pragma: allowlist secret
        )
        tool._grok_client = GrokXSearchClient(
            api_key="or-key",  # pragma: allowlist secret
            cost_tracker=tracker,
            thread_id="t-auto",
            client=grok_http,
        )
        tool._client = MagicMock()
        tool._client.get = AsyncMock(side_effect=AssertionError("x_api must not be called"))

        try:
            env = await tool(
                XSearchInput(query="Isn't Grok 4.7 live X search fast?"),
                idempotency_key="scout:test",
            )
            assert env.ok is True
            assert env.value is not None
            assert len(env.value.hits) == 1
            assert env.value.hits[0].post_id == "555111"
            assert env.cost.tools_usd == pytest.approx(0.033)
            assert tracker.get_global_spend() == pytest.approx(0.033)
        finally:
            await grok_http.aclose()

    @pytest.mark.asyncio
    async def test_x_api_401_falls_back_to_grok_in_auto_mode(self) -> None:
        reset_x_auth_circuit()
        grok_http = httpx.AsyncClient(
            transport=httpx.MockTransport(
                lambda _r: httpx.Response(
                    200,
                    json=_sample_responses_payload(
                        posts=[
                            {
                                "post_id": "777888",
                                "author_handle": "fallback_user",
                                "text": "Recovered via Grok 4.7 after 401",
                                "created_at": "2026-12-21T10:00:00Z",
                                "likes": 55,
                                "reposts": 7,
                            }
                        ],
                        cost=0.029,
                    ),
                )
            )
        )
        try:
            tool = XSearchTool(
                bearer_token="dead-explicit-401",  # noqa: S106  # pragma: allowlist secret
                backend="auto",
                openrouter_api_key="or-key",  # pragma: allowlist secret
            )
            assert tool.active_backend == "x_api"
            tool._grok_client = GrokXSearchClient(
                api_key="or-key",  # pragma: allowlist secret
                client=grok_http,
            )

            resp_401 = MagicMock(spec=httpx.Response)
            resp_401.status_code = 401
            resp_401.raise_for_status.side_effect = httpx.HTTPStatusError(
                "HTTP 401", request=MagicMock(), response=resp_401
            )
            tool._client = MagicMock()
            tool._client.get = AsyncMock(return_value=resp_401)

            env = await tool(XSearchInput(query="AI agents"), idempotency_key="researcher:1")
            assert env.ok is True
            assert env.value is not None
            assert env.value.hits[0].post_id == "777888"
        finally:
            await grok_http.aclose()
            reset_x_auth_circuit()

    @pytest.mark.asyncio
    async def test_budget_exceeded_propagates_from_x_search_tool(self) -> None:
        tracker = CostTracker(global_cap_usd=0.50)
        with pytest.raises(BudgetExceededError):
            tracker.record_call("t-cap", "writer", 0.60)

        tool = XSearchTool(
            cost_tracker=tracker,
            thread_id="t-cap",
            backend="grok",
            openrouter_api_key="or-key",  # pragma: allowlist secret
        )
        with pytest.raises(BudgetExceededError):
            await tool(XSearchInput(query="AI trends"), idempotency_key="scout:cap")
        await tool.aclose()

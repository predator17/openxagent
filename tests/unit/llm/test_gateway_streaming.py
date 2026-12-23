"""Unit tests for LLMGateway real streaming of thinking & token deltas."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace
from typing import TYPE_CHECKING, Any
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from openxagent.config.loader import ConfigLoader
from openxagent.llm.gateway import LLMGateway, LLMRequest
from openxagent.models.activity import ActivityEvent, activity_node, activity_scope
from openxagent.models.base import StrictModel
from openxagent.observability.cost import CostTracker

if TYPE_CHECKING:
    from collections.abc import AsyncIterator

REPO_ROOT = Path(__file__).resolve().parents[3]
_PATCH_ACOMPLETION = "openxagent.llm.gateway.litellm.acompletion"
_PATCH_COST = "openxagent.llm.gateway.litellm.completion_cost"


class _StructuredOut(StrictModel):
    answer: str
    score: int


def _chunk(
    *,
    content: str | None = None,
    reasoning_content: str | None = None,
    reasoning: str | None = None,
    reasoning_details: list[dict[str, Any]] | None = None,
    finish_reason: str | None = None,
    usage: dict[str, Any] | None = None,
    response_cost: float | None = None,
) -> SimpleNamespace:
    delta = SimpleNamespace(
        content=content,
        reasoning_content=reasoning_content,
        reasoning=reasoning,
        reasoning_details=reasoning_details,
    )
    choice = SimpleNamespace(delta=delta, finish_reason=finish_reason)
    hidden = {"response_cost": response_cost} if response_cost is not None else {}
    return SimpleNamespace(
        model="openrouter/google/gemini-4-neon",
        choices=[choice],
        usage=usage,
        _hidden_params=hidden,
    )


async def _stream_of(chunks: list[Any]) -> AsyncIterator[Any]:
    for item in chunks:
        yield item


def _non_stream_mock(
    content: str,
    *,
    reasoning_content: str | None = None,
) -> MagicMock:
    resp = MagicMock()
    resp.choices = [MagicMock()]
    resp.choices[0].message.content = content
    resp.choices[0].message.reasoning_content = reasoning_content
    resp.choices[0].message.reasoning = None
    resp.choices[0].message.reasoning_details = None
    resp.choices[0].message.provider_specific_fields = None
    resp.choices[0].finish_reason = "stop"
    resp.usage = {"prompt_tokens": 100, "completion_tokens": 50, "cost": 0.0025}
    resp._hidden_params = {}
    return resp


class TestLLMGatewayStreaming:
    """Verify real streaming of thinking/tokens, cost billing, fallback, and events."""

    @patch(_PATCH_ACOMPLETION, new_callable=AsyncMock)
    async def test_no_activity_listener_keeps_non_streaming_kwargs(
        self,
        mock_acompletion: AsyncMock,
    ) -> None:
        mock_acompletion.return_value = _non_stream_mock("plain response")
        gw = LLMGateway(config=ConfigLoader(config_dir=REPO_ROOT / "config"))
        resp = await gw.complete(
            LLMRequest(
                messages=[{"role": "user", "content": "Hello"}],
                model_id="google/gemini-4-neon",
                tags=["writer"],
            )
        )
        assert resp.content == "plain response"
        kw = mock_acompletion.call_args.kwargs
        assert "stream" not in kw
        assert "stream_options" not in kw

    @patch(_PATCH_ACOMPLETION, new_callable=AsyncMock)
    async def test_streaming_emits_thinking_tokens_and_exact_cost(
        self,
        mock_acompletion: AsyncMock,
        tmp_path: Path,
    ) -> None:
        chunks = [
            _chunk(reasoning_content="First I will check the key facts and verify sources. "),
            _chunk(reasoning="Second I will structure the JSON cleanly without prose. "),
            _chunk(
                reasoning_details=[{"type": "reasoning.summary", "summary": "Final check passed."}]
            ),
            _chunk(content='{"answer": '),
            _chunk(content='"streamed ok", '),
            _chunk(content='"score": 98}', finish_reason="stop"),
            SimpleNamespace(
                model="openrouter/google/gemini-4-neon",
                choices=[],
                usage={
                    "prompt_tokens": 1200,
                    "completion_tokens": 800,
                    "cost": 0.015678,
                    "completion_tokens_details": {"reasoning_tokens": 500},
                },
                _hidden_params={},
            ),
        ]
        mock_acompletion.return_value = _stream_of(chunks)
        tracker = CostTracker(db_path=tmp_path / "stream_cost.sqlite", global_cap_usd=5.0)
        gw = LLMGateway(
            config=ConfigLoader(config_dir=REPO_ROOT / "config"),
            cost_tracker=tracker,
            thread_id="t-stream",
        )

        events: list[ActivityEvent] = []
        with activity_scope(events.append), activity_node("writer"):
            resp = await gw.complete(
                LLMRequest(
                    messages=[{"role": "user", "content": "Respond in JSON"}],
                    model_id="google/gemini-4-neon",
                    tags=["writer"],
                ),
                response_schema=_StructuredOut,
            )

        kw = mock_acompletion.call_args.kwargs
        assert kw["stream"] is True
        assert kw["stream_options"] == {"include_usage": True}

        assert resp.content == {"answer": "streamed ok", "score": 98}
        assert resp.cost.total_usd == pytest.approx(0.015678)
        assert tracker.get_global_spend() == pytest.approx(0.015678)

        kinds = [e.kind for e in events]
        assert kinds[0] == "llm_start"
        assert "thinking_delta" in kinds
        assert "token_delta" in kinds
        assert kinds[-1] == "llm_done"

        thinking_text = "".join(e.delta for e in events if e.kind == "thinking_delta")
        assert "First I will check" in thinking_text
        assert "Second I will structure" in thinking_text
        assert "Final check passed." in thinking_text

        streamed_content = "".join(e.delta for e in events if e.kind == "token_delta")
        assert streamed_content == '{"answer": "streamed ok", "score": 98}'

        done = events[-1]
        assert done.node == "writer"
        assert done.meta["streamed"] is True
        assert done.meta["prompt_tokens"] == 1200
        assert done.meta["completion_tokens"] == 800
        assert done.meta["reasoning_tokens"] == 500
        assert done.meta["cost_usd"] == pytest.approx(0.015678)

    @patch(_PATCH_ACOMPLETION, new_callable=AsyncMock)
    async def test_streaming_captures_hidden_params_response_cost(
        self,
        mock_acompletion: AsyncMock,
    ) -> None:
        chunks = [
            _chunk(content="hello ", reasoning_content="thinking..."),
            _chunk(content="world", finish_reason="stop", response_cost=0.004321),
        ]
        mock_acompletion.return_value = _stream_of(chunks)
        gw = LLMGateway(config=ConfigLoader(config_dir=REPO_ROOT / "config"))

        events: list[ActivityEvent] = []
        with activity_scope(events.append):
            resp = await gw.complete(
                LLMRequest(
                    messages=[{"role": "user", "content": "Say hi"}],
                    model_id="google/gemini-4-neon",
                    tags=["scout"],
                )
            )
        assert resp.content == "hello world"
        assert resp.cost.total_usd == pytest.approx(0.004321)

    @patch(_PATCH_ACOMPLETION, new_callable=AsyncMock)
    async def test_streaming_unsupported_falls_back_cleanly_to_non_streaming(
        self,
        mock_acompletion: AsyncMock,
    ) -> None:
        mock_acompletion.side_effect = [
            ValueError("BadRequest: stream_options is not supported for this model"),
            _non_stream_mock("fallback content", reasoning_content="non-stream thought"),
        ]
        gw = LLMGateway(config=ConfigLoader(config_dir=REPO_ROOT / "config"))

        events: list[ActivityEvent] = []
        with activity_scope(events.append), activity_node("critic"):
            resp = await gw.complete(
                LLMRequest(
                    messages=[{"role": "user", "content": "Evaluate"}],
                    model_id="google/gemini-4-neon",
                    tags=["critic"],
                )
            )

        assert resp.content == "fallback content"
        assert mock_acompletion.call_count == 2
        assert mock_acompletion.call_args_list[0].kwargs.get("stream") is True
        assert "stream" not in mock_acompletion.call_args_list[1].kwargs
        thinking = [e.delta for e in events if e.kind == "thinking_delta"]
        assert thinking == ["non-stream thought"]
        assert events[-1].kind == "llm_done"
        assert events[-1].meta["streamed"] is False

    @patch(_PATCH_ACOMPLETION, new_callable=AsyncMock)
    async def test_mocked_model_response_in_activity_scope_works_identically(
        self,
        mock_acompletion: AsyncMock,
    ) -> None:
        mock_acompletion.return_value = _non_stream_mock("mocked ok")
        gw = LLMGateway(config=ConfigLoader(config_dir=REPO_ROOT / "config"))
        events: list[ActivityEvent] = []
        with activity_scope(events.append):
            resp = await gw.complete(
                LLMRequest(
                    messages=[{"role": "user", "content": "Hi"}],
                    model_id="google/gemini-4-neon",
                    tags=["editor"],
                )
            )
        assert resp.content == "mocked ok"
        assert events[0].kind == "llm_start"
        assert events[-1].kind == "llm_done"
        assert events[-1].meta["streamed"] is False

    @patch(_PATCH_ACOMPLETION, new_callable=AsyncMock)
    async def test_structured_validation_retry_emits_retry_notice(
        self,
        mock_acompletion: AsyncMock,
    ) -> None:
        mock_acompletion.side_effect = [
            _non_stream_mock('{"answer": "missing score"}'),
            _non_stream_mock('{"answer": "fixed", "score": 91}'),
        ]
        gw = LLMGateway(config=ConfigLoader(config_dir=REPO_ROOT / "config"))
        events: list[ActivityEvent] = []
        with activity_scope(events.append), activity_node("researcher"):
            resp = await gw.complete(
                LLMRequest(
                    messages=[{"role": "user", "content": "Return JSON"}],
                    model_id="google/gemini-4-neon",
                    tags=["researcher"],
                ),
                response_schema=_StructuredOut,
            )

        assert resp.content == {"answer": "fixed", "score": 91}
        retries = [e for e in events if e.kind == "retry_notice"]
        assert len(retries) == 1
        assert retries[0].node == "researcher"
        assert retries[0].meta["attempt"] == 1
        assert retries[0].meta["reason"] == "validation_failed"

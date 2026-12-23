"""Unit tests for D8 structured-output token starvation fixes in LLMGateway."""

from __future__ import annotations

from pathlib import Path
from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from openxagent.config.loader import ConfigLoader
from openxagent.llm._gateway_types import map_finish_reason
from openxagent.llm.gateway import LLMGateway, LLMRequest
from openxagent.models.activity import ActivityEvent, activity_scope
from openxagent.models.base import StrictModel
from openxagent.models.errors import LLMError
from openxagent.observability.cost import CostTracker

REPO_ROOT = Path(__file__).resolve().parents[3]
_PATCH_ACOMPLETION = "openxagent.llm.gateway.litellm.acompletion"
_PATCH_COST = "openxagent.llm.gateway.litellm.completion_cost"


class _BriefStub(StrictModel):
    summary: str
    score: int


def _mock_resp(
    *,
    content: str,
    finish_reason: str = "stop",
    prompt_tokens: int = 1000,
    completion_tokens: int = 1000,
    reasoning_tokens: int = 200,
    cost: float | None = None,
) -> MagicMock:
    resp = MagicMock()
    resp.choices = [MagicMock()]
    resp.choices[0].message.content = content
    resp.choices[0].finish_reason = finish_reason
    usage: dict[str, Any] = {
        "prompt_tokens": prompt_tokens,
        "completion_tokens": completion_tokens,
        "completion_tokens_details": {"reasoning_tokens": reasoning_tokens},
    }
    if cost is not None:
        usage["cost"] = cost
    resp.usage = usage
    resp._hidden_params = {}
    return resp


class TestFinishReasonMappingD8:
    """Verify max_tokens / MAX_TOKENS normalize to 'length'."""

    def test_max_tokens_maps_to_length_case_insensitively(self) -> None:
        assert map_finish_reason("max_tokens") == "length"
        assert map_finish_reason("MAX_TOKENS") == "length"
        assert map_finish_reason("Max_Tokens") == "length"


class TestTokenFloorsAndTruncationRecoveryD8:
    """Verify raised token/timeout floors and truncation-aware structured retry."""

    @patch(_PATCH_COST, return_value=0.01)
    @patch(_PATCH_ACOMPLETION, new_callable=AsyncMock)
    async def test_xhigh_and_high_floors_raised(
        self,
        mock_acompletion: AsyncMock,
        _mock_cost: MagicMock,
    ) -> None:
        mock_acompletion.return_value = _mock_resp(content='{"summary": "ok", "score": 90}')
        gw = LLMGateway(
            config=ConfigLoader(config_dir=REPO_ROOT / "config"),
            provider="openrouter",
            thinking_level="max",
        )
        await gw.complete(
            LLMRequest(
                messages=[{"role": "user", "content": "Analyze"}],
                model_id="google/gemini-4-neon",
                max_tokens=4096,
                timeout_s=60.0,
            ),
            response_schema=_BriefStub,
        )
        neon_kw = mock_acompletion.call_args.kwargs
        assert neon_kw["max_tokens"] == 32_768
        assert neon_kw["timeout"] == 240

        await gw.complete(
            LLMRequest(
                messages=[{"role": "user", "content": "Analyze"}],
                model_id="google/gemini-4-carbon",
                max_tokens=4096,
                timeout_s=60.0,
            ),
            response_schema=_BriefStub,
        )
        carbon_kw = mock_acompletion.call_args.kwargs
        assert carbon_kw["max_tokens"] == 16_384
        assert carbon_kw["timeout"] == 120

    @patch(_PATCH_COST, return_value=0.02)
    @patch(_PATCH_ACOMPLETION, new_callable=AsyncMock)
    async def test_truncation_finish_reason_bumps_max_tokens_and_steps_down_effort(
        self,
        mock_acompletion: AsyncMock,
        _mock_cost: MagicMock,
        tmp_path: Path,
    ) -> None:
        """Truncated JSON (MAX_TOKENS -> length) bumps max_tokens to 65536 and steps xhigh->high."""
        mock_acompletion.side_effect = [
            _mock_resp(
                content='{"summary": "cut off mid-way',
                finish_reason="MAX_TOKENS",
                completion_tokens=32_768,
                reasoning_tokens=30_000,
                cost=0.05,
            ),
            _mock_resp(
                content='{"summary": "complete", "score": 95}',
                finish_reason="stop",
                completion_tokens=1200,
                reasoning_tokens=400,
                cost=0.02,
            ),
        ]
        tracker = CostTracker(db_path=tmp_path / "cost.sqlite", global_cap_usd=5.0)
        gw = LLMGateway(
            config=ConfigLoader(config_dir=REPO_ROOT / "config"),
            cost_tracker=tracker,
            thread_id="t-trunc",
            provider="openrouter",
            thinking_level="max",
        )
        events: list[ActivityEvent] = []
        with activity_scope(events.append, node="researcher"):
            resp = await gw.complete(
                LLMRequest(
                    messages=[{"role": "user", "content": "Research brief"}],
                    model_id="google/gemini-4-neon",
                    max_tokens=4096,
                    tags=["researcher"],
                ),
                response_schema=_BriefStub,
                fallback_chain=["google/gemini-4-neon"],
            )

        assert resp.content == {"summary": "complete", "score": 95}
        assert resp.cost.total_usd == pytest.approx(0.07)
        assert mock_acompletion.call_count == 2

        first_kw = mock_acompletion.call_args_list[0].kwargs
        second_kw = mock_acompletion.call_args_list[1].kwargs
        assert first_kw["max_tokens"] == 32_768
        assert first_kw["reasoning_effort"] == "xhigh"
        assert second_kw["max_tokens"] == 65_536
        assert second_kw["reasoning_effort"] == "high"
        assert "truncated" in second_kw["messages"][-1]["content"].lower()

        notices = [e for e in events if e.kind == "retry_notice"]
        assert len(notices) == 1
        expected_title = (
            "Token budget exhausted during reasoning — retrying with "
            "expanded max_tokens and stepped-down thinking"
        )
        assert notices[0].title == expected_title
        assert notices[0].meta["reason"] == "token_truncation"
        assert notices[0].meta["previous_effort"] == "xhigh"
        assert notices[0].meta["next_effort"] == "high"
        assert notices[0].meta["next_max_tokens"] == 65_536

    @patch(_PATCH_COST, return_value=0.01)
    @patch(_PATCH_ACOMPLETION, new_callable=AsyncMock)
    async def test_empty_json_with_high_reasoning_ratio_triggers_truncation_and_two_retries(
        self,
        mock_acompletion: AsyncMock,
        _mock_cost: MagicMock,
    ) -> None:
        """Empty JSON + >=80% reasoning tokens triggers truncation recovery & allows 2 retries."""
        mock_acompletion.side_effect = [
            # Attempt 0: empty content, reasoning ate 90% of 32_768 despite finish_reason="stop".
            _mock_resp(
                content="",
                finish_reason="stop",
                completion_tokens=30_000,
                reasoning_tokens=29_500,
            ),
            # Retry 1 (at high, 65_536): still truncated -> triggers retry 2 (at medium, 65_536).
            _mock_resp(
                content='{"summary": "still cut',
                finish_reason="length",
                completion_tokens=65_536,
                reasoning_tokens=64_000,
            ),
            # Retry 2 (at medium, 65_536): succeeds cleanly!
            _mock_resp(
                content='{"summary": "recovered on retry 2", "score": 88}',
                finish_reason="stop",
                completion_tokens=800,
                reasoning_tokens=200,
            ),
        ]
        gw = LLMGateway(
            config=ConfigLoader(config_dir=REPO_ROOT / "config"),
            provider="openrouter",
            thinking_level="max",
        )
        resp = await gw.complete(
            LLMRequest(
                messages=[{"role": "user", "content": "Deep analysis"}],
                model_id="google/gemini-4-neon",
                max_tokens=4096,
            ),
            response_schema=_BriefStub,
            fallback_chain=["google/gemini-4-neon"],
        )

        assert resp.content == {"summary": "recovered on retry 2", "score": 88}
        assert mock_acompletion.call_count == 3
        assert mock_acompletion.call_args_list[0].kwargs["reasoning_effort"] == "xhigh"
        assert mock_acompletion.call_args_list[1].kwargs["reasoning_effort"] == "high"
        assert mock_acompletion.call_args_list[2].kwargs["reasoning_effort"] == "medium"
        assert mock_acompletion.call_args_list[2].kwargs["max_tokens"] == 65_536

    @patch(_PATCH_COST, return_value=0.01)
    @patch(_PATCH_ACOMPLETION, new_callable=AsyncMock)
    async def test_normal_validation_error_keeps_single_retry_and_original_effort(
        self,
        mock_acompletion: AsyncMock,
        _mock_cost: MagicMock,
    ) -> None:
        """Non-truncated schema mismatch stays at 1 retry without stepping down thinking."""
        mock_acompletion.return_value = _mock_resp(
            content='{"wrong": "schema"}',
            finish_reason="stop",
            completion_tokens=300,
            reasoning_tokens=100,
        )
        gw = LLMGateway(
            config=ConfigLoader(config_dir=REPO_ROOT / "config"),
            provider="openrouter",
            thinking_level="max",
        )
        with pytest.raises(LLMError) as exc_info:
            await gw.complete(
                LLMRequest(
                    messages=[{"role": "user", "content": "Brief"}],
                    model_id="google/gemini-4-neon",
                ),
                response_schema=_BriefStub,
                fallback_chain=["google/gemini-4-neon"],
            )
        assert exc_info.value.envelope.code == "llm.validation_failed"
        assert mock_acompletion.call_count == 2
        assert mock_acompletion.call_args_list[0].kwargs["reasoning_effort"] == "xhigh"
        assert mock_acompletion.call_args_list[1].kwargs["reasoning_effort"] == "xhigh"

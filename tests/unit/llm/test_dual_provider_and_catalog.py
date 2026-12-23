"""Unit tests for Dual Provider LLMGateway, Max Thinking Level, JSON tag stripping, & Catalog."""

from __future__ import annotations

from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

import httpx
import pytest

from openxagent.config.loader import ConfigLoader
from openxagent.llm._json_fixer import parse_llm_json, strip_thinking_tags
from openxagent.llm.catalog import (
    DEFAULT_GEMINI_IMAGE,
    DEFAULT_GEMINI_REASONING,
    DEFAULT_GEMINI_VIDEO,
    DEFAULT_OPENROUTER_IMAGE,
    DEFAULT_OPENROUTER_REASONING,
    DEFAULT_OPENROUTER_VIDEO,
    ModelCatalogService,
    resolve_effective_thinking_level,
)
from openxagent.llm.gateway import LLMGateway, LLMRequest
from openxagent.models.base import StrictModel
from openxagent.observability.cost import CostTracker

REPO_ROOT = Path(__file__).resolve().parents[3]
_PATCH_ACOMPLETION = "openxagent.llm.gateway.litellm.acompletion"
_PATCH_COST = "openxagent.llm.gateway.litellm.completion_cost"


class _SampleOut(StrictModel):
    title: str
    score: int


def _mock_resp(
    content: str = '{"title": "ok", "score": 95}',
    prompt_tokens: int = 1000,
    completion_tokens: int = 2000,
    reasoning_tokens: int = 1200,
) -> MagicMock:
    resp = MagicMock()
    resp.choices = [MagicMock()]
    resp.choices[0].message.content = content
    resp.choices[0].finish_reason = "stop"
    resp.usage = {
        "prompt_tokens": prompt_tokens,
        "completion_tokens": completion_tokens,
        "completion_tokens_details": {"reasoning_tokens": reasoning_tokens},
    }
    resp._hidden_params = {}
    return resp


class TestThinkingLevelResolution:
    """Verify exact max/clamping rules across OpenRouter and Direct Gemini API."""

    def test_neon_and_hydrogen_max_resolves_to_xhigh_on_both_providers(self) -> None:
        assert resolve_effective_thinking_level("google/gemini-4-neon", "max") == "xhigh"
        assert (
            resolve_effective_thinking_level("gemini-4-neon", "max", provider="gemini") == "xhigh"
        )
        assert (
            resolve_effective_thinking_level("gemini-4-hydrogen", "max", provider="gemini")
            == "xhigh"
        )

    def test_carbon_and_gemini3_clamp_max_and_xhigh_to_high(self) -> None:
        assert (
            resolve_effective_thinking_level("gemini-4-carbon", "max", provider="gemini") == "high"
        )
        assert (
            resolve_effective_thinking_level("gemini-4-carbon", "xhigh", provider="gemini")
            == "high"
        )
        assert (
            resolve_effective_thinking_level(
                "google/gemini-3.8-flash", "max", provider="openrouter"
            )
            == "high"
        )
        assert (
            resolve_effective_thinking_level("gemini-4-helium", "xhigh", provider="gemini")
            == "high"
        )

    def test_openrouter_claude_opus_preserves_native_max(self) -> None:
        assert (
            resolve_effective_thinking_level(
                "anthropic/claude-opus-5.6", "max", provider="openrouter"
            )
            == "max"
        )

    def test_mandatory_reasoning_clamps_minimal_up_to_low(self) -> None:
        assert resolve_effective_thinking_level("google/gemini-4-neon", "minimal") == "low"
        assert resolve_effective_thinking_level("google/gemini-4-neon", None) is None


class TestThinkingTagStripping:
    """Verify server-side <thinking>/<thought> removal before JSON parsing."""

    def test_strips_thinking_and_thought_tags_before_json_parse(self) -> None:
        raw = (
            "<thinking>Let me double-check the schema keys carefully.</thinking>\n"
            '{"title": "clean", "score": 92}'
        )
        assert "<thinking>" not in strip_thinking_tags(raw)
        assert parse_llm_json(raw) == {"title": "clean", "score": 92}

    def test_strips_multiline_thought_tags_with_code_fences(self) -> None:
        raw = '<thought>\nstep 1\nstep 2\n</thought>\n```json\n{"title": "ok", "score": 88,}\n```'
        assert parse_llm_json(raw) == {"title": "ok", "score": 88}


class TestDualProviderGateway:
    """Verify Direct Gemini API routing, OpenRouter max bypass, and token/timeout floors."""

    @patch(_PATCH_COST, side_effect=Exception("force table"))
    @patch(_PATCH_ACOMPLETION, new_callable=AsyncMock)
    async def test_direct_gemini_neon_xhigh_payload_and_cost(
        self,
        mock_acompletion: AsyncMock,
        _mock_cost: MagicMock,
        tmp_path: Path,
    ) -> None:
        mock_acompletion.return_value = _mock_resp(
            content='<thinking>deep thought</thinking>{"title": "Neon", "score": 99}',
            prompt_tokens=1000,
            completion_tokens=2000,
            reasoning_tokens=1500,
        )
        tracker = CostTracker(db_path=tmp_path / "cost.sqlite", global_cap_usd=5.0)
        gw = LLMGateway(
            config=ConfigLoader(config_dir=REPO_ROOT / "config"),
            cost_tracker=tracker,
            thread_id="t-gem",
            provider="gemini",
            thinking_level="max",
            api_key="test-gemini-key",  # pragma: allowlist secret
        )
        resp = await gw.complete(
            LLMRequest(
                messages=[{"role": "user", "content": "Draft thread"}],
                model_id="google/gemini-4-neon",
                max_tokens=2048,
                timeout_s=30.0,
                tags=["writer"],
            ),
            response_schema=_SampleOut,
        )

        assert resp.content == {"title": "Neon", "score": 99}
        kw = mock_acompletion.call_args.kwargs
        assert kw["model"] == "gemini/gemini-4-neon"
        assert kw["api_key"] == "test-gemini-key"  # pragma: allowlist secret
        assert kw["reasoning_effort"] == "xhigh"
        assert kw["max_tokens"] >= 16_384
        assert kw["timeout"] >= 180
        assert "extra_body" not in kw
        assert "temperature" not in kw
        # 1000 * $3/1M + 2000 * $15/1M = $0.033
        assert resp.cost.total_usd == pytest.approx(0.033)
        assert tracker.get_global_spend() == pytest.approx(0.033)

    @patch(_PATCH_COST, return_value=0.01)
    @patch(_PATCH_ACOMPLETION, new_callable=AsyncMock)
    async def test_openrouter_max_effort_uses_extra_body_and_model_override(
        self,
        mock_acompletion: AsyncMock,
        _mock_cost: MagicMock,
    ) -> None:
        mock_acompletion.return_value = _mock_resp(content="Hello world")
        gw = LLMGateway(
            config=ConfigLoader(config_dir=REPO_ROOT / "config"),
            provider="openrouter",
            model_override="anthropic/claude-opus-5.6",
            thinking_level="max",
        )
        resp = await gw.complete(
            LLMRequest(
                messages=[{"role": "user", "content": "Hello"}],
                model_id="google/gemini-4-neon",
            )
        )
        assert resp.model_used == "anthropic/claude-opus-5.6"
        kw = mock_acompletion.call_args.kwargs
        assert kw["model"] == "openrouter/anthropic/claude-opus-5.6"
        assert "reasoning_effort" not in kw
        assert kw["extra_body"] == {
            "usage": {"include": True},
            "reasoning": {"effort": "max"},
        }
        assert kw["max_tokens"] >= 16_384
        assert kw["timeout"] >= 180


class TestModelCatalogService:
    """Verify live fetch, TTL caching, refresh bypass, and offline fallback."""

    @pytest.mark.asyncio
    async def test_openrouter_live_fetch_and_cache(self) -> None:
        calls = 0

        def handler(request: httpx.Request) -> httpx.Response:
            nonlocal calls
            calls += 1
            path = request.url.path
            if path.endswith("/api/v1/models"):
                return httpx.Response(
                    200,
                    json={
                        "data": [
                            {
                                "id": "google/gemini-4-neon",
                                "name": "Google: Gemini 4 Neon",
                                "created": 1795006977,
                                "context_length": 1048576,
                                "pricing": {"prompt": "0.000003", "completion": "0.000015"},
                                "architecture": {"output_modalities": ["text"]},
                                "reasoning": {"supported_efforts": ["xhigh", "high", "low"]},
                                "supported_parameters": ["reasoning"],
                                "top_provider": {"max_completion_tokens": 65536},
                            },
                            {
                                "id": "google/gemini-4-neon:batch",
                                "name": "Batch should be skipped",
                                "architecture": {"output_modalities": ["text"]},
                            },
                        ]
                    },
                )
            if path.endswith("/api/v1/images/models"):
                return httpx.Response(
                    200,
                    json={
                        "data": [
                            {
                                "id": "google/gemini-nano-banana-3",
                                "name": "Google: Nano Banana 3",
                                "supported_parameters": {
                                    "resolution": {"values": ["1K", "2K", "4K", "8K"]},
                                    "aspect_ratio": {"values": ["16:9", "1:1", "21:9"]},
                                    "background": {"values": ["auto", "opaque", "transparent"]},
                                },
                            },
                            {
                                "id": "black-forest-labs/flux.2-pro",
                                "name": "FLUX.2 Pro",
                                "supported_parameters": {
                                    "aspect_ratio": {"values": ["16:9", "1:1"]},
                                    "output_format": {"values": ["png", "jpeg", "webp"]},
                                    "seed": True,
                                },
                            },
                        ]
                    },
                )
            if path.endswith("/api/v1/videos/models"):
                return httpx.Response(
                    200,
                    json={
                        "data": [
                            {
                                "id": "google/gemini-omni-1.2-flash",
                                "name": "Google: Gemini Omni 1.2 Flash",
                                "supported_resolutions": ["360p", "720p", "1080p", "4K"],
                                "supported_aspect_ratios": ["16:9", "9:16"],
                                "supported_durations": [3, 4, 5, 15],
                                "generate_audio": True,
                                "pricing_skus": {"duration_seconds_with_audio_720p": "0.069504"},
                            },
                            {
                                "id": "google/veo-3.1-lite",
                                "name": "Google: Veo 3.1 Lite",
                                "supported_resolutions": ["720p", "1080p"],
                                "supported_aspect_ratios": ["16:9", "9:16"],
                                "supported_durations": [4, 6, 8],
                                "generate_audio": True,
                                "output_modalities": [
                                    {"supported_parameters": ["generate_audio", "seed"]}
                                ],
                                "allowed_passthrough_parameters": [
                                    "negativePrompt",
                                    "personGeneration",
                                ],
                                "pricing_skus": {"duration_seconds_without_audio_720p": "0.03"},
                            },
                        ]
                    },
                )
            return httpx.Response(404)

        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            svc = ModelCatalogService(ttl_seconds=300.0, client=client)
            first = await svc.get_catalog("openrouter")
            assert first.live is True
            assert first.from_cache is False
            assert first.defaults.reasoning == DEFAULT_OPENROUTER_REASONING
            assert first.defaults.image == DEFAULT_OPENROUTER_IMAGE
            assert first.defaults.video == DEFAULT_OPENROUTER_VIDEO
            assert first.defaults.thinking_level == "max"
            assert [m.id for m in first.reasoning] == ["google/gemini-4-neon"]
            assert first.reasoning[0].max_effort == "xhigh"
            nb3 = next(m for m in first.image if m.id == "google/gemini-nano-banana-3")
            flux = next(m for m in first.image if m.id == "black-forest-labs/flux.2-pro")
            assert nb3.supported_backgrounds == ["auto", "opaque", "transparent"]
            assert nb3.supports_seed is False
            assert flux.supported_backgrounds == []
            assert flux.supports_seed is True
            assert flux.supported_output_formats == ["png", "jpeg", "webp"]
            omni = next(m for m in first.video if m.id == "google/gemini-omni-1.2-flash")
            veo = next(m for m in first.video if m.id == "google/veo-3.1-lite")
            assert omni.has_native_audio is True
            assert omni.supports_audio_toggle is False
            assert omni.supports_seed is True
            assert omni.supported_fps == [24]
            assert veo.supports_audio_toggle is True
            assert veo.supports_seed is True
            assert veo.supports_negative_prompt is True
            assert calls == 3

            cached = await svc.get_catalog("openrouter")
            assert cached.from_cache is True
            assert calls == 3

            refreshed = await svc.get_catalog("openrouter", refresh=True)
            assert refreshed.from_cache is False
            assert calls == 6

    @pytest.mark.asyncio
    async def test_gemini_live_fetch_uses_header_and_categorizes_models(self) -> None:
        def handler(request: httpx.Request) -> httpx.Response:
            assert request.headers.get("x-goog-api-key") == "gem-test-key"
            assert "key=" not in str(request.url)
            return httpx.Response(
                200,
                json={
                    "models": [
                        {
                            "name": "models/gemini-4-neon",
                            "displayName": "Gemini 4 Neon",
                            "inputTokenLimit": 1048576,
                            "outputTokenLimit": 65536,
                            "thinking": True,
                            "supportedGenerationMethods": ["generateContent"],
                        },
                        {
                            "name": "models/gemini-nano-banana-3",
                            "displayName": "Nano Banana 3",
                            "inputTokenLimit": 131072,
                            "outputTokenLimit": 65536,
                            "thinking": True,
                            "supportedGenerationMethods": ["generateContent"],
                        },
                        {
                            "name": "models/gemini-omni-1.2-flash",
                            "displayName": "Gemini Omni 1.2 Flash",
                            "inputTokenLimit": 131072,
                            "outputTokenLimit": 65536,
                            "thinking": True,
                            "supportedGenerationMethods": ["generateContent"],
                        },
                    ]
                },
            )

        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            svc = ModelCatalogService(
                client=client,
                gemini_api_key="gem-test-key",  # pragma: allowlist secret
            )
            cat = await svc.get_catalog("gemini")
            assert cat.live is True
            assert cat.defaults.reasoning == DEFAULT_GEMINI_REASONING
            assert cat.defaults.image == DEFAULT_GEMINI_IMAGE
            assert cat.defaults.video == DEFAULT_GEMINI_VIDEO
            assert cat.reasoning[0].id == "gemini-4-neon"
            assert cat.reasoning[0].max_effort == "xhigh"
            assert cat.image[0].id == "gemini-nano-banana-3"
            assert len(cat.image[0].supported_aspect_ratios) == 14
            assert cat.image[0].supported_backgrounds == ["auto", "opaque", "transparent"]
            assert cat.video[0].id == "gemini-omni-1.2-flash"
            assert cat.video[0].has_native_audio is True
            assert cat.video[0].supports_audio_toggle is False
            assert cat.video[0].supported_fps == [24]

    @pytest.mark.asyncio
    async def test_offline_fallback_on_network_error(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.delenv("OPENXAGENT_GEMINI_API_KEY", raising=False)
        monkeypatch.delenv("GEMINI_API_KEY", raising=False)
        monkeypatch.delenv("GOOGLE_API_KEY", raising=False)

        def fail_handler(_request: httpx.Request) -> httpx.Response:
            raise httpx.ConnectError("offline")

        async with httpx.AsyncClient(transport=httpx.MockTransport(fail_handler)) as client:
            svc = ModelCatalogService(client=client)
            or_cat = await svc.get_catalog("openrouter")
            gem_cat = await svc.get_catalog("gemini")

        assert or_cat.live is False
        assert any(m.id == "google/gemini-4-neon" for m in or_cat.reasoning)
        assert any(m.id == "google/gemini-omni-1.2-flash" for m in or_cat.video)
        assert gem_cat.live is False
        assert any(m.id == "gemini-4-neon" for m in gem_cat.reasoning)
        assert any(m.id == "gemini-omni-1.2-flash" for m in gem_cat.video)

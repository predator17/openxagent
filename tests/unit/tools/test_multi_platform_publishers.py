"""X Publisher adapter tests (100% X-only).

Covers:
    - Honest dry-run validation (status="dry_run_ok", zero external calls, does not
      poison live SideEffectLedger)
    - Live publish via injected post_fn + SideEffectLedger idempotent replay
    - Live publish via mocked Tweepy v2 Client + v1.1 media upload (chained thread)
    - Fail-closed CredentialsMissingError when live publish has no credentials
    - Failure path returns error envelope without recording in ledger (retryable)
"""

from __future__ import annotations

import json
import re
from typing import TYPE_CHECKING, Any
from unittest.mock import AsyncMock
from uuid import uuid4

import httpx
import pytest

if TYPE_CHECKING:
    from pathlib import Path

from pred17ator.models.base import CostBreakdown, TraceMetadata
from pred17ator.models.errors import CredentialsMissingError
from pred17ator.models.publisher import PublishRequest
from pred17ator.models.safety import SafetyOutput
from pred17ator.models.tools import PublisherInput
from pred17ator.models.visual import VisualAsset, VisualOutput
from pred17ator.models.writer import WriterOutput, XThreadAdaptation
from pred17ator.tools.publishing import XPublisher
from pred17ator.tools.publishing.x import (
    X_MEDIA_INIT_URL,
    X_MEDIA_UPLOAD_URL,
    X_TWEETS_URL,
    build_media_append_url,
    build_media_finalize_url,
)
from pred17ator.tools.publishing.x_oauth import build_oauth1_header


def _writer_output(posts: list[str] | None = None) -> WriterOutput:
    return WriterOutput(
        draft_markdown="# X Thread Draft",
        x_thread=XThreadAdaptation(thread_posts=posts or ["First tweet", "Second tweet"]),
        confidence_score=0.9,
        sources=["https://example.com"],
    )


def _safety(passed: bool = True) -> SafetyOutput:
    return SafetyOutput(
        passed=passed,
        risk_score=0.05 if passed else 0.9,
        recommended_action="approve" if passed else "block",
    )


def _make_input(
    *,
    dry_run: bool = True,
    posts: list[str] | None = None,
    visuals: VisualOutput | None = None,
    idempotency_key: str = "x:test:0",
) -> PublisherInput:
    req = PublishRequest(
        platform="x",
        draft=_writer_output(posts),
        visuals=visuals,
        safety=_safety(True),
        idempotency_key=idempotency_key,
        dry_run=dry_run,
    )
    return PublisherInput(request=req)


def _build_chunked_video_rest_handler(
    auth_mode: str,
    seen_steps: list[str],
    tweet_calls: list[dict[str, Any]],
) -> Any:
    """Build mock X API v2 transport verifying REST chunked video + auth headers."""
    append_url = build_media_append_url("vid_501")
    finalize_url = build_media_finalize_url("vid_501")

    def _handler(request: httpx.Request) -> httpx.Response:
        auth_h = request.headers.get("Authorization", "")
        if auth_mode == "oauth2":
            assert auth_h == "Bearer oa2-tok-501"
        else:
            assert auth_h.startswith("OAuth ")
            nonce_m = re.search(r'oauth_nonce="([^"]+)"', auth_h)
            ts_m = re.search(r'oauth_timestamp="([^"]+)"', auth_h)
            assert nonce_m is not None and ts_m is not None
            expected_h = build_oauth1_header(
                request.method,
                str(request.url),
                "k",
                "s",
                "t",
                "ts",
                nonce=nonce_m.group(1),
                timestamp=ts_m.group(1),
            )
            assert auth_h == expected_h

        url_str = str(request.url)
        if request.method == "POST" and url_str == X_MEDIA_INIT_URL:
            assert "application/json" in request.headers.get("content-type", "")
            body = json.loads(request.content.decode("utf-8"))
            assert body == {
                "total_bytes": 16,
                "media_type": "video/mp4",
                "media_category": "tweet_video",
            }
            assert type(body["total_bytes"]) is int
            seen_steps.append("INIT")
            return httpx.Response(200, json={"data": {"id": "vid_501"}})

        if request.method == "POST" and url_str == append_url:
            assert "multipart/form-data" in request.headers.get("content-type", "")
            assert b'name="segment_index"' in request.content
            assert b'name="media"' in request.content
            assert b'name="command"' not in request.content
            seen_steps.append("APPEND")
            return httpx.Response(200, json={"data": {"expires_at": 1900000000}})

        if request.method == "POST" and url_str == finalize_url:
            assert request.content == b""
            seen_steps.append("FINALIZE")
            return httpx.Response(
                200,
                json={
                    "data": {
                        "id": "vid_501",
                        "processing_info": {"state": "pending", "check_after_secs": 1},
                    }
                },
            )

        if request.method == "GET" and url_str.startswith(f"{X_MEDIA_UPLOAD_URL}?"):
            assert request.url.params.get("command") == "STATUS"
            assert request.url.params.get("media_id") == "vid_501"
            seen_steps.append("STATUS")
            return httpx.Response(
                200,
                json={
                    "data": {
                        "id": "vid_501",
                        "processing_info": {"state": "succeeded", "progress_percent": 100},
                    }
                },
            )

        if request.method == "POST" and url_str == X_MEDIA_UPLOAD_URL:
            assert b"tweet_image" in request.content
            seen_steps.append("IMAGE")
            return httpx.Response(200, json={"data": {"id": "img_502"}})

        if request.method == "POST" and url_str == X_TWEETS_URL:
            payload = json.loads(request.content.decode("utf-8"))
            tweet_calls.append(payload)
            return httpx.Response(201, json={"data": {"id": f"200{len(tweet_calls)}"}})

        raise AssertionError(f"Unexpected request: {request.method} {url_str}")

    return _handler


@pytest.fixture(autouse=True)
def _reset_side_effect_ledger() -> Any:
    """Isolate the global SideEffectLedger between tests."""
    from pred17ator.tools.idempotency import reset_ledger

    reset_ledger()
    yield
    reset_ledger()


class TestXPublisherDryRun:
    """Honest dry-run validation mode."""

    @pytest.mark.asyncio
    async def test_dry_run_returns_dry_run_ok_without_credentials(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        for var in (
            "PRED17_X_API_KEY",
            "PRED17_X_API_SECRET",
            "PRED17_X_ACCESS_TOKEN",
            "PRED17_X_ACCESS_TOKEN_SECRET",
        ):
            monkeypatch.delenv(var, raising=False)

        pub = XPublisher()
        result = await pub(_make_input(dry_run=True), idempotency_key="x:dry:0")

        assert result.ok is True
        assert result.value is not None
        assert result.value.receipt.platform == "x"
        assert result.value.receipt.status == "dry_run_ok"
        assert result.value.receipt.external_id == "dry-run:x:dry:0"
        assert result.value.receipt.url is None

    @pytest.mark.asyncio
    async def test_dry_run_does_not_poison_subsequent_live_publish(self) -> None:
        post_fn = AsyncMock(
            return_value={"tweet_id": "190001", "url": "https://x.com/i/web/status/190001"}
        )
        pub = XPublisher(post_fn=post_fn)

        dry = await pub(_make_input(dry_run=True), idempotency_key="x:same:0")
        assert dry.ok is True
        assert dry.value is not None
        assert dry.value.receipt.status == "dry_run_ok"
        post_fn.assert_not_awaited()

        live = await pub(_make_input(dry_run=False), idempotency_key="x:same:0")
        assert live.ok is True
        assert live.value is not None
        assert live.value.receipt.status == "published"
        assert live.value.receipt.external_id == "190001"
        post_fn.assert_awaited_once()


class TestXPublisherLive:
    """Live publish mode: fail-closed credentials, Tweepy v2, and ledger replay."""

    @pytest.mark.asyncio
    async def test_live_without_credentials_raises_credentials_missing(
        self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
    ) -> None:
        monkeypatch.setenv("PRED17_X_TOKEN_STORE_PATH", str(tmp_path / "empty_x_tokens.sqlite"))
        for var in (
            "PRED17_X_OAUTH2_ACCESS_TOKEN",
            "X_OAUTH2_ACCESS_TOKEN",
            "PRED17_X_OAUTH2_REFRESH_TOKEN",
            "X_OAUTH2_REFRESH_TOKEN",
            "PRED17_X_API_KEY",
            "PRED17_X_API_SECRET",
            "PRED17_X_ACCESS_TOKEN",
            "PRED17_X_ACCESS_TOKEN_SECRET",
        ):
            monkeypatch.delenv(var, raising=False)

        pub = XPublisher()
        with pytest.raises(CredentialsMissingError) as exc_info:
            await pub(_make_input(dry_run=False), idempotency_key="x:nocreds:0")
        assert exc_info.value.envelope.code == "tool.publisher.x.credentials_missing"

    @pytest.mark.asyncio
    async def test_post_fn_injection_and_idempotent_replay(self) -> None:
        post_fn = AsyncMock(
            return_value={"tweet_id": "real-001", "url": "https://x.com/i/web/status/real-001"}
        )
        pub = XPublisher(post_fn=post_fn)

        first = await pub(_make_input(dry_run=False), idempotency_key="x:replay:0")
        second = await pub(_make_input(dry_run=False), idempotency_key="x:replay:0")

        assert first.ok is True
        assert first.value is not None
        assert first.value.receipt.external_id == "real-001"
        assert second.ok is True
        assert second.value is not None
        assert second.value.receipt.external_id == "real-001"
        # SideEffectLedger suppressed duplicate live call.
        post_fn.assert_awaited_once()

    @pytest.mark.asyncio
    async def test_transient_failure_returns_error_and_stays_retryable(self) -> None:
        post_fn = AsyncMock(
            side_effect=[
                ConnectionError("X API temporarily unreachable"),
                {"tweet_id": "recovered-002", "url": "https://x.com/i/web/status/recovered-002"},
            ]
        )
        pub = XPublisher(post_fn=post_fn)

        failed = await pub(_make_input(dry_run=False), idempotency_key="x:retry:0")
        assert failed.ok is False
        assert failed.error is not None
        assert failed.error.retryable is True

        recovered = await pub(_make_input(dry_run=False), idempotency_key="x:retry:0")
        assert recovered.ok is True
        assert recovered.value is not None
        assert recovered.value.receipt.external_id == "recovered-002"

    @pytest.mark.asyncio
    async def test_x_api_v2_thread_and_media_upload(self, tmp_path: Path) -> None:
        img_file = tmp_path / "hero.png"
        img_file.write_bytes(b"\x89PNG\r\n\x1a\n" + b"\x00" * 32)

        asset = VisualAsset(
            asset_id=uuid4(),
            kind="image",
            uri=f"file://{img_file}",
            mime_type="image/png",
            width_px=1024,
            height_px=576,
            prompt="Editorial hero",
            provider="openrouter/google/gemini-nano-banana-3",
            cost_usd=0.025,
            attached_tweet_index=0,
        )
        visuals = VisualOutput(
            assets=[asset],
            avg_clip_similarity=1.0,
            style_consistency_passed=True,
            trace=TraceMetadata(
                run_id=uuid4(),
                node_name="visual_artist",
                iteration=0,
                cost=CostBreakdown(llm_usd=0.0, media_usd=0.025, total_usd=0.025),
                latency_ms=10,
            ),
        )

        media_uploads = 0
        tweet_calls: list[dict[str, Any]] = []

        def _handler(request: httpx.Request) -> httpx.Response:
            nonlocal media_uploads
            assert request.headers.get("Authorization", "").startswith("OAuth ")
            if str(request.url).endswith("/2/media/upload"):
                media_uploads += 1
                return httpx.Response(200, json={"data": {"id": "media_999"}})
            if str(request.url).endswith("/2/tweets"):
                payload = json.loads(request.content.decode("utf-8"))
                tweet_calls.append(payload)
                return httpx.Response(201, json={"data": {"id": f"100{len(tweet_calls)}"}})
            raise AssertionError(f"Unexpected URL: {request.url}")

        async with httpx.AsyncClient(transport=httpx.MockTransport(_handler)) as client:
            pub = XPublisher(
                api_key="k",
                api_secret="s",  # noqa: S106
                access_token="t",  # noqa: S106
                access_token_secret="ts",  # noqa: S106  # pragma: allowlist secret
                http_client=client,
            )
            env = await pub(
                _make_input(
                    dry_run=False,
                    posts=["Hook tweet 1/2", "Detail tweet 2/2"],
                    visuals=visuals,
                ),
                idempotency_key="x:v2:0",
            )

        assert env.ok is True
        assert env.value is not None
        assert env.value.receipt.status == "published"
        assert env.value.receipt.external_id == "1001"
        assert env.value.receipt.url == "https://x.com/i/web/status/1001"
        assert pub.last_tweet_urls == [
            "https://x.com/i/web/status/1001",
            "https://x.com/i/web/status/1002",
        ]
        assert media_uploads == 1
        assert len(tweet_calls) == 2
        assert tweet_calls[0]["media"] == {"media_ids": ["media_999"]}
        assert tweet_calls[1]["reply"] == {"in_reply_to_tweet_id": "1001"}

    @pytest.mark.asyncio
    @pytest.mark.parametrize("auth_mode", ["oauth2", "oauth1"])
    async def test_x_api_v2_chunked_video_rest_endpoints_oauth2_and_oauth1(
        self,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
        auth_mode: str,
    ) -> None:
        monkeypatch.setattr("pred17ator.tools.publishing.x._VIDEO_CHUNK_BYTES", 10)
        monkeypatch.setattr("pred17ator.tools.publishing.x.asyncio.sleep", AsyncMock())

        vid_file = tmp_path / "teaser.mp4"
        vid_file.write_bytes(b"0123456789abcdef")  # 16 bytes -> 2 chunks
        img_file = tmp_path / "still.png"
        img_file.write_bytes(b"\x89PNG\r\n\x1a\n" + b"\x00" * 16)

        visuals = VisualOutput(
            assets=[
                VisualAsset(
                    asset_id=uuid4(),
                    kind="video",
                    uri=f"file://{vid_file}",
                    mime_type="video/mp4",
                    duration_s=4.0,
                    prompt="Teaser clip",
                    provider="openrouter/google/gemini-omni-1.2-flash",
                    cost_usd=0.28,
                    attached_tweet_index=0,
                ),
                VisualAsset(
                    asset_id=uuid4(),
                    kind="image",
                    uri=f"file://{img_file}",
                    mime_type="image/png",
                    width_px=1024,
                    height_px=576,
                    prompt="Follow-up visual",
                    provider="openrouter/google/gemini-nano-banana-3",
                    cost_usd=0.025,
                    attached_tweet_index=1,
                ),
            ],
            avg_clip_similarity=1.0,
            style_consistency_passed=True,
            trace=TraceMetadata(
                run_id=uuid4(),
                node_name="visual_artist",
                iteration=0,
                cost=CostBreakdown(llm_usd=0.0, media_usd=0.305, total_usd=0.305),
                latency_ms=10,
            ),
        )

        seen_steps: list[str] = []
        tweet_calls: list[dict[str, Any]] = []
        handler = _build_chunked_video_rest_handler(auth_mode, seen_steps, tweet_calls)

        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            if auth_mode == "oauth2":
                pub = XPublisher(
                    oauth2_access_token="oa2-tok-501",  # noqa: S106
                    http_client=client,
                )
            else:
                pub = XPublisher(
                    api_key="k",
                    api_secret="s",  # noqa: S106
                    access_token="t",  # noqa: S106
                    access_token_secret="ts",  # noqa: S106  # pragma: allowlist secret
                    http_client=client,
                )
            env = await pub(
                _make_input(
                    dry_run=False,
                    posts=["Video launch tweet 1/2", "Image follow-up 2/2"],
                    visuals=visuals,
                    idempotency_key=f"x:v2vid:{auth_mode}",
                ),
                idempotency_key=f"x:v2vid:{auth_mode}",
            )

        assert env.ok is True and env.value is not None
        assert env.value.receipt.status == "published"
        assert seen_steps == ["INIT", "APPEND", "APPEND", "FINALIZE", "STATUS", "IMAGE"]
        assert tweet_calls[0]["media"] == {"media_ids": ["vid_501"]}
        assert tweet_calls[1]["media"] == {"media_ids": ["img_502"]}
        assert tweet_calls[1]["reply"] == {"in_reply_to_tweet_id": "2001"}

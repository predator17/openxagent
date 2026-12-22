"""Unit tests for native async X API v2 XPublisher (images, chunked video, smart media, OAuth)."""

from __future__ import annotations

import json
import re
from typing import TYPE_CHECKING, Any
from unittest.mock import AsyncMock
from uuid import uuid4

import httpx
import pytest

from pred17ator.models.activity import ActivityEvent, activity_scope
from pred17ator.models.base import CostBreakdown, TraceMetadata
from pred17ator.models.errors import CredentialsMissingError
from pred17ator.models.publisher import PublishRequest
from pred17ator.models.safety import SafetyOutput
from pred17ator.models.tools import PublisherInput
from pred17ator.models.visual import VisualAsset, VisualOutput
from pred17ator.models.writer import WriterOutput, XThreadAdaptation
from pred17ator.tools.publishing.x import (
    X_MEDIA_INIT_URL,
    X_MEDIA_UPLOAD_URL,
    X_TWEETS_URL,
    XPublisher,
    _assign_media_to_tweets,
    build_media_append_url,
    build_media_finalize_url,
)
from pred17ator.tools.publishing.x_oauth import XTokenStore, build_oauth1_header

if TYPE_CHECKING:
    from pathlib import Path

_ALL_X_ENV = (
    "PRED17_X_BEARER_TOKEN",
    "X_BEARER_TOKEN",
    "PRED17_X_API_KEY",
    "X_API_KEY",
    "PRED17_X_API_SECRET",
    "X_API_SECRET",
    "PRED17_X_ACCESS_TOKEN",
    "X_ACCESS_TOKEN",
    "PRED17_X_ACCESS_TOKEN_SECRET",
    "PRED17_X_ACCESS_SECRET",
    "X_ACCESS_TOKEN_SECRET",
    "X_ACCESS_SECRET",
    "PRED17_X_OAUTH2_ACCESS_TOKEN",
    "X_OAUTH2_ACCESS_TOKEN",
    "PRED17_X_OAUTH2_REFRESH_TOKEN",
    "X_OAUTH2_REFRESH_TOKEN",
    "PRED17_X_OAUTH2_CLIENT_ID",
)


@pytest.fixture(autouse=True)
def _isolate_env_and_ledger(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Any:
    """Clear X env vars, isolate token store path, and reset SideEffectLedger."""
    from pred17ator.tools.idempotency import reset_ledger

    for var in _ALL_X_ENV:
        monkeypatch.delenv(var, raising=False)
    monkeypatch.setenv("PRED17_X_TOKEN_STORE_PATH", str(tmp_path / "isolated_x_tokens.sqlite"))
    reset_ledger()
    yield
    reset_ledger()


def _img_asset(
    uri: str,
    *,
    idx: int | None = 0,
    mime: str = "image/png",
) -> VisualAsset:
    return VisualAsset.model_validate(
        {
            "asset_id": uuid4(),
            "kind": "image",
            "uri": uri,
            "mime_type": mime,
            "width_px": 1024,
            "height_px": 576,
            "prompt": "Studio visual",
            "provider": "openrouter/google/gemini-nano-banana-3",
            "cost_usd": 0.025,
            "attached_tweet_index": idx,
        }
    )


def _vid_asset(uri: str, *, idx: int | None = 0) -> VisualAsset:
    return VisualAsset(
        asset_id=uuid4(),
        kind="video",
        uri=uri,
        mime_type="video/mp4",
        duration_s=4.0,
        prompt="Studio motion clip",
        provider="openrouter/google/gemini-omni-1.2-flash",
        cost_usd=0.28,
        attached_tweet_index=idx,
    )


def _make_payload(
    *,
    posts: list[str],
    visuals: VisualOutput | None = None,
    dry_run: bool = False,
    key: str = "x:unit:0",
) -> PublisherInput:
    req = PublishRequest(
        platform="x",
        draft=WriterOutput(
            draft_markdown="\n\n".join(posts),
            x_thread=XThreadAdaptation(thread_posts=posts),
            confidence_score=0.95,
        ),
        visuals=visuals,
        safety=SafetyOutput(passed=True, risk_score=0.02, recommended_action="approve"),
        idempotency_key=key,
        dry_run=dry_run,
    )
    return PublisherInput(request=req)


def _make_visuals(assets: list[VisualAsset]) -> VisualOutput:
    return VisualOutput(
        assets=assets,
        avg_clip_similarity=1.0,
        style_consistency_passed=True,
        trace=TraceMetadata(
            run_id=uuid4(),
            node_name="visual_artist",
            iteration=0,
            cost=CostBreakdown(llm_usd=0.0, media_usd=0.05, total_usd=0.05),
            latency_ms=10,
        ),
    )


class TestSmartTweetMediaAssignment:
    """Enforce X's strict media rule: 1 video OR 1-4 images per tweet, never both."""

    def test_video_and_images_on_same_tweet_moves_images_to_next_tweet(self) -> None:
        v0 = _vid_asset("clip.mp4", idx=0)
        i1 = _img_asset("a.png", idx=0)
        i2 = _img_asset("b.png", idx=0)

        assigned = _assign_media_to_tweets([i1, v0, i2], num_tweets=3)
        assert assigned[0] == [v0]
        assert assigned[1] == [i1, i2]
        assert 2 not in assigned

    def test_single_tweet_prefers_video_and_drops_conflicting_images(self) -> None:
        v0 = _vid_asset("clip.mp4", idx=0)
        i1 = _img_asset("a.png", idx=0)

        assigned = _assign_media_to_tweets([i1, v0], num_tweets=1)
        assert assigned == {0: [v0]}

    def test_respects_non_conflicting_indices_and_skips_svg(self) -> None:
        v0 = _vid_asset("clip.mp4", idx=0)
        i1 = _img_asset("a.png", idx=1)
        i2 = _img_asset("b.jpeg", idx=2, mime="image/jpeg")
        svg = _img_asset("c.svg", idx=1, mime="image/svg+xml")

        assigned = _assign_media_to_tweets([v0, i1, i2, svg], num_tweets=3)
        assert assigned[0] == [v0]
        assert assigned[1] == [i1]
        assert assigned[2] == [i2]

    def test_more_than_four_images_spills_to_next_tweet(self) -> None:
        imgs = [_img_asset(f"img{i}.png", idx=0) for i in range(5)]
        assigned = _assign_media_to_tweets(imgs, num_tweets=2)
        assert len(assigned[0]) == 4
        assert len(assigned[1]) == 1

    def test_tweet_zero_video_and_image_plus_images_on_tweets_one_and_two(self) -> None:
        v0 = _vid_asset("hook.mp4", idx=0)
        i0 = _img_asset("hero.png", idx=0)
        i1 = _img_asset("slide1.png", idx=1)
        i2 = _img_asset("slide2.png", idx=2)

        for ordered_assets in ([v0, i0, i1, i2], [i0, v0, i1, i2]):
            for num_tweets in (3, 4):
                assigned = _assign_media_to_tweets(ordered_assets, num_tweets=num_tweets)
                assert sum(len(group) for group in assigned.values()) == 4
                assert assigned == {0: [v0], 1: [i0, i1], 2: [i2]}
                assert all(len({asset.kind for asset in group}) == 1 for group in assigned.values())

    def test_media_upload_rest_url_helpers(self) -> None:
        assert X_MEDIA_INIT_URL == "https://api.x.com/2/media/upload/initialize"
        assert (
            build_media_append_url("vid-777") == "https://api.x.com/2/media/upload/vid-777/append"
        )
        assert (
            build_media_finalize_url("vid-777")
            == "https://api.x.com/2/media/upload/vid-777/finalize"
        )


def _assert_valid_oauth1_header(
    request: httpx.Request,
    *,
    api_key: str,
    api_secret: str,
    access_token: str,
    access_token_secret: str,
) -> None:
    """Verify RFC 5849 OAuth 1.0a signature excludes JSON/multipart bodies."""
    auth_header = request.headers.get("Authorization", "")
    assert auth_header.startswith("OAuth ")
    nonce_match = re.search(r'oauth_nonce="([^"]+)"', auth_header)
    ts_match = re.search(r'oauth_timestamp="([^"]+)"', auth_header)
    assert nonce_match is not None and ts_match is not None
    expected = build_oauth1_header(
        request.method,
        str(request.url),
        api_key,
        api_secret,
        access_token,
        access_token_secret,
        nonce=nonce_match.group(1),
        timestamp=ts_match.group(1),
    )
    assert auth_header == expected


def _build_video_and_image_mock_handler(
    media_ops: list[str],
    tweet_bodies: list[dict[str, Any]],
) -> Any:
    """Build an httpx.MockTransport handler simulating v2 REST chunked video, image, and tweets."""
    status_polls = 0
    append_segments: list[int] = []
    append_url = build_media_append_url("vid-777")
    finalize_url = build_media_finalize_url("vid-777")

    def _handler(request: httpx.Request) -> httpx.Response:
        nonlocal status_polls
        assert request.headers.get("Authorization") == "Bearer oa2-user-tok"

        url_str = str(request.url)
        if url_str == X_MEDIA_INIT_URL and request.method == "POST":
            assert "application/json" in request.headers.get("content-type", "")
            init_body = json.loads(request.content.decode("utf-8"))
            assert init_body == {
                "total_bytes": 25,
                "media_type": "video/mp4",
                "media_category": "tweet_video",
            }
            assert type(init_body["total_bytes"]) is int
            media_ops.append("INIT")
            return httpx.Response(200, json={"data": {"id": "vid-777"}})

        if url_str == append_url and request.method == "POST":
            assert "multipart/form-data" in request.headers.get("content-type", "")
            body_bytes = request.content
            assert b'name="segment_index"' in body_bytes
            assert b'name="media"' in body_bytes
            assert b'name="command"' not in body_bytes
            assert b'name="media_id"' not in body_bytes
            seg_idx = len(append_segments)
            assert f'name="segment_index"\r\n\r\n{seg_idx}'.encode() in body_bytes
            append_segments.append(seg_idx)
            media_ops.append("APPEND")
            return (
                httpx.Response(200, json={"data": {"expires_at": 1900000000}})
                if seg_idx == 0
                else httpx.Response(204)
            )

        if url_str == finalize_url and request.method == "POST":
            assert request.content == b""
            media_ops.append("FINALIZE")
            return httpx.Response(
                200,
                json={
                    "data": {
                        "id": "vid-777",
                        "processing_info": {"state": "pending", "check_after_secs": 1},
                    }
                },
            )

        if request.method == "GET" and url_str.startswith(f"{X_MEDIA_UPLOAD_URL}?"):
            assert request.url.params.get("command") == "STATUS"
            assert request.url.params.get("media_id") == "vid-777"
            status_polls += 1
            media_ops.append(f"STATUS:{status_polls}")
            state = "in_progress" if status_polls == 1 else "succeeded"
            return httpx.Response(
                200,
                json={
                    "data": {
                        "id": "vid-777",
                        "processing_info": {
                            "state": state,
                            "check_after_secs": 1,
                            "progress_percent": 50 if state == "in_progress" else 100,
                        },
                    }
                },
            )

        if request.method == "POST" and url_str == X_MEDIA_UPLOAD_URL:
            body_bytes = request.content
            assert b"tweet_image" in body_bytes
            assert b'name="media"' in body_bytes
            media_ops.append("IMAGE")
            return httpx.Response(200, json={"data": {"id": "img-888", "media_key": "3_888"}})

        if url_str == X_TWEETS_URL:
            payload = json.loads(request.content.decode("utf-8"))
            tweet_bodies.append(payload)
            tid = f"900{len(tweet_bodies)}"
            return httpx.Response(201, json={"data": {"id": tid, "text": payload["text"]}})

        raise AssertionError(f"Unexpected request: {request.method} {url_str}")

    return _handler


def _build_oauth1_four_asset_handler(
    media_ops: list[str],
    tweet_bodies: list[dict[str, Any]],
) -> Any:
    """Build an OAuth 1.0a verifying handler for chunked video + 3 images + 3 tweets."""
    img_counter = 0
    append_url = build_media_append_url("vid-oa1")
    finalize_url = build_media_finalize_url("vid-oa1")

    def _handler(request: httpx.Request) -> httpx.Response:
        nonlocal img_counter
        _assert_valid_oauth1_header(
            request,
            api_key="k",
            api_secret="s",  # noqa: S106
            access_token="t",  # noqa: S106
            access_token_secret="ts",  # noqa: S106  # pragma: allowlist secret
        )
        url_str = str(request.url)
        if request.method == "POST" and url_str == X_MEDIA_INIT_URL:
            assert "application/json" in request.headers.get("content-type", "")
            payload = json.loads(request.content.decode("utf-8"))
            assert payload == {
                "total_bytes": 18,
                "media_type": "video/mp4",
                "media_category": "tweet_video",
            }
            assert type(payload["total_bytes"]) is int
            media_ops.append("INIT")
            return httpx.Response(200, json={"data": {"id": "vid-oa1"}})

        if request.method == "POST" and url_str == append_url:
            assert "multipart/form-data" in request.headers.get("content-type", "")
            assert b'name="segment_index"' in request.content
            assert b'name="media"' in request.content
            assert b'name="command"' not in request.content
            media_ops.append("APPEND")
            return httpx.Response(200, json={"data": {"expires_at": 1900000000}})

        if request.method == "POST" and url_str == finalize_url:
            assert request.content == b""
            media_ops.append("FINALIZE")
            return httpx.Response(
                200,
                json={
                    "data": {
                        "id": "vid-oa1",
                        "processing_info": {"state": "pending", "check_after_secs": 1},
                    }
                },
            )

        if request.method == "GET" and url_str.startswith(f"{X_MEDIA_UPLOAD_URL}?"):
            assert request.url.params.get("command") == "STATUS"
            assert request.url.params.get("media_id") == "vid-oa1"
            media_ops.append("STATUS")
            return httpx.Response(
                200,
                json={
                    "data": {
                        "id": "vid-oa1",
                        "processing_info": {"state": "succeeded", "progress_percent": 100},
                    }
                },
            )

        if request.method == "POST" and url_str == X_MEDIA_UPLOAD_URL:
            img_counter += 1
            media_ops.append(f"IMAGE:{img_counter}")
            return httpx.Response(200, json={"data": {"id": f"img-{img_counter}"}})

        if request.method == "POST" and url_str == X_TWEETS_URL:
            body = json.loads(request.content.decode("utf-8"))
            tweet_bodies.append(body)
            return httpx.Response(201, json={"data": {"id": f"700{len(tweet_bodies)}"}})

        raise AssertionError(f"Unexpected request: {request.method} {url_str}")

    return _handler


class TestXPublisherV2Live:
    """Native async httpx X API v2 posting: images, chunked video, OAuth 2.0 & 1.0a, errors."""

    @pytest.mark.asyncio
    async def test_oauth2_thread_with_video_and_image_conflict_resolution_and_activity(
        self,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        monkeypatch.setattr("pred17ator.tools.publishing.x._VIDEO_CHUNK_BYTES", 10)
        monkeypatch.setattr("pred17ator.tools.publishing.x.asyncio.sleep", AsyncMock())

        vid_file = tmp_path / "promo.mp4"
        vid_file.write_bytes(b"0123456789abcdefghij12345")  # 25 bytes -> 3 chunks
        img_file = tmp_path / "card.png"
        img_file.write_bytes(b"\x89PNG\r\n\x1a\n" + b"\x00" * 16)

        store = XTokenStore(tmp_path / "tokens.sqlite")
        store.save(access_token="oa2-user-tok", username="studio_acct", user_id="100")  # noqa: S106
        visuals = _make_visuals(
            [
                _vid_asset(f"file://{vid_file}", idx=0),
                _img_asset(f"file://{img_file}", idx=0),
            ]
        )

        media_ops: list[str] = []
        tweet_bodies: list[dict[str, Any]] = []
        handler = _build_video_and_image_mock_handler(media_ops, tweet_bodies)

        events: list[ActivityEvent] = []
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            pub = XPublisher(token_store=store, http_client=client)
            with activity_scope(events.append, node="publisher"):
                env = await pub(
                    _make_payload(
                        posts=["Tweet 1 with video", "Tweet 2 gets reassigned image"],
                        visuals=visuals,
                        dry_run=False,
                        key="x:video:0",
                    ),
                    idempotency_key="x:video:0",
                )

        assert env.ok is True and env.value is not None
        assert env.value.receipt.status == "published"
        assert env.value.receipt.external_id == "9001"
        assert env.value.receipt.url == "https://x.com/studio_acct/status/9001"
        assert pub.last_tweet_urls == [
            "https://x.com/studio_acct/status/9001",
            "https://x.com/studio_acct/status/9002",
        ]
        assert media_ops == [
            "INIT",
            "APPEND",
            "APPEND",
            "APPEND",
            "FINALIZE",
            "STATUS:1",
            "STATUS:2",
            "IMAGE",
        ]
        assert tweet_bodies[0] == {
            "text": "Tweet 1 with video",
            "media": {"media_ids": ["vid-777"]},
        }
        assert tweet_bodies[1] == {
            "text": "Tweet 2 gets reassigned image",
            "reply": {"in_reply_to_tweet_id": "9001"},
            "media": {"media_ids": ["img-888"]},
        }
        titles = [e.title for e in events]
        assert any("X processing video... (in_progress)" in t for t in titles)
        assert any("Posting tweet 1/2 to X..." in t for t in titles)
        assert any("Posting tweet 2/2 to X..." in t for t in titles)

    @pytest.mark.asyncio
    async def test_oauth1_header_used_and_app_only_bearer_rejected(
        self,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        # App-only bearer alone MUST fail closed
        monkeypatch.setenv("PRED17_X_BEARER_TOKEN", "app-only-bearer")
        pub_no_user = XPublisher()
        with pytest.raises(CredentialsMissingError):
            await pub_no_user(
                _make_payload(posts=["Hello X"], dry_run=False, key="x:bearer-fail:0"),
                idempotency_key="x:bearer-fail:0",
            )

        # OAuth 1.0a 4 keys sign POST /2/tweets with OAuth header
        seen_auth: list[str] = []

        def _handler(request: httpx.Request) -> httpx.Response:
            seen_auth.append(request.headers.get("Authorization", ""))
            return httpx.Response(201, json={"data": {"id": "5551"}})

        async with httpx.AsyncClient(transport=httpx.MockTransport(_handler)) as client:
            pub = XPublisher(
                api_key="k",
                api_secret="s",  # noqa: S106
                access_token="t",  # noqa: S106
                access_token_secret="ts",  # noqa: S106  # pragma: allowlist secret
                http_client=client,
            )
            env = await pub(
                _make_payload(posts=["Single OAuth1 post"], dry_run=False, key="x:oa1:0"),
                idempotency_key="x:oa1:0",
            )
        assert env.ok is True
        assert env.value is not None
        assert env.value.receipt.url == "https://x.com/i/web/status/5551"
        assert seen_auth and seen_auth[0].startswith("OAuth ")
        assert 'oauth_consumer_key="k"' in seen_auth[0]
        assert 'oauth_token="t"' in seen_auth[0]

    @pytest.mark.asyncio
    @pytest.mark.parametrize(
        ("status_code", "expected_substr", "expected_retryable", "expected_code"),
        [
            (401, "HTTP 401", False, "tool.publisher.x.auth_failed"),
            (402, "Pay-Per-Use credits", False, "tool.publisher.x.credits_required"),
            (403, "tweet.write", False, "tool.publisher.x.auth_failed"),
            (429, "rate limit", True, "tool.publisher.x.rate_limited"),
        ],
    )
    async def test_actionable_http_errors(
        self,
        status_code: int,
        expected_substr: str,
        expected_retryable: bool,
        expected_code: str,
    ) -> None:
        def _err_handler(_req: httpx.Request) -> httpx.Response:
            return httpx.Response(status_code, json={"detail": "upstream rejected"})

        async with httpx.AsyncClient(transport=httpx.MockTransport(_err_handler)) as client:
            pub = XPublisher(oauth2_access_token="tok", http_client=client)  # noqa: S106
            env = await pub(
                _make_payload(posts=["Test error"], dry_run=False, key=f"x:err:{status_code}"),
                idempotency_key=f"x:err:{status_code}",
            )
        assert env.ok is False
        assert env.error is not None
        assert expected_substr in env.error.message
        assert env.error.retryable is expected_retryable
        assert env.error.code == expected_code

    @pytest.mark.asyncio
    async def test_video_status_failed_returns_error_envelope(
        self,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        monkeypatch.setattr("pred17ator.tools.publishing.x.asyncio.sleep", AsyncMock())
        vid = tmp_path / "broken.mp4"
        vid.write_bytes(b"mp4bytes")

        def _handler(request: httpx.Request) -> httpx.Response:
            url_str = str(request.url)
            if request.method == "GET" and url_str.startswith(f"{X_MEDIA_UPLOAD_URL}?"):
                assert request.url.params.get("command") == "STATUS"
                assert request.url.params.get("media_id") == "v1"
                return httpx.Response(
                    200,
                    json={
                        "data": {
                            "id": "v1",
                            "processing_info": {
                                "state": "failed",
                                "error": {"name": "InvalidMedia", "message": "Unsupported codec"},
                            },
                        }
                    },
                )
            if request.method == "POST" and url_str == X_MEDIA_INIT_URL:
                init_body = json.loads(request.content.decode("utf-8"))
                assert init_body["total_bytes"] == 8
                assert init_body["media_category"] == "tweet_video"
                return httpx.Response(200, json={"data": {"id": "v1"}})
            if request.method == "POST" and url_str == build_media_append_url("v1"):
                assert b'name="segment_index"\r\n\r\n0' in request.content
                return httpx.Response(200, json={"data": {"expires_at": 1900000000}})
            if request.method == "POST" and url_str == build_media_finalize_url("v1"):
                return httpx.Response(
                    200,
                    json={
                        "data": {
                            "id": "v1",
                            "processing_info": {"state": "pending", "check_after_secs": 1},
                        }
                    },
                )
            raise AssertionError(f"Unexpected request: {request.method} {url_str}")

        async with httpx.AsyncClient(transport=httpx.MockTransport(_handler)) as client:
            pub = XPublisher(oauth2_access_token="tok", http_client=client)  # noqa: S106
            env = await pub(
                _make_payload(
                    posts=["Video tweet"],
                    visuals=_make_visuals([_vid_asset(f"file://{vid}", idx=0)]),
                    dry_run=False,
                    key="x:vidfail:0",
                ),
                idempotency_key="x:vidfail:0",
            )
        assert env.ok is False
        assert env.error is not None
        assert "Unsupported codec" in env.error.message

    @pytest.mark.asyncio
    async def test_oauth1_chunked_video_and_four_asset_thread_rfc5849_signing(
        self,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        monkeypatch.setattr("pred17ator.tools.publishing.x._VIDEO_CHUNK_BYTES", 8)
        monkeypatch.setattr("pred17ator.tools.publishing.x.asyncio.sleep", AsyncMock())

        vid_file = tmp_path / "launch.mp4"
        vid_file.write_bytes(b"abcdefgh12345678xy")  # 18 bytes -> 3 chunks
        img0 = tmp_path / "hero0.png"
        img1 = tmp_path / "card1.png"
        img2 = tmp_path / "card2.png"
        for img in (img0, img1, img2):
            img.write_bytes(b"\x89PNG\r\n\x1a\n" + b"\x00" * 16)

        visuals = _make_visuals(
            [
                _vid_asset(f"file://{vid_file}", idx=0),
                _img_asset(f"file://{img0}", idx=0),
                _img_asset(f"file://{img1}", idx=1),
                _img_asset(f"file://{img2}", idx=2),
            ]
        )

        media_ops: list[str] = []
        tweet_bodies: list[dict[str, Any]] = []
        handler = _build_oauth1_four_asset_handler(media_ops, tweet_bodies)

        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            pub = XPublisher(
                api_key="k",
                api_secret="s",  # noqa: S106
                access_token="t",  # noqa: S106
                access_token_secret="ts",  # noqa: S106  # pragma: allowlist secret
                http_client=client,
            )
            env = await pub(
                _make_payload(
                    posts=["Tweet 1/3", "Tweet 2/3", "Tweet 3/3"],
                    visuals=visuals,
                    dry_run=False,
                    key="x:oa1:vid4",
                ),
                idempotency_key="x:oa1:vid4",
            )

        assert env.ok is True and env.value is not None
        assert env.value.receipt.status == "published"
        assert media_ops == [
            "INIT",
            "APPEND",
            "APPEND",
            "APPEND",
            "FINALIZE",
            "STATUS",
            "IMAGE:1",
            "IMAGE:2",
            "IMAGE:3",
        ]
        assert len(tweet_bodies) == 3
        assert tweet_bodies[0]["media"] == {"media_ids": ["vid-oa1"]}
        assert tweet_bodies[1]["media"] == {"media_ids": ["img-1", "img-2"]}
        assert tweet_bodies[2]["media"] == {"media_ids": ["img-3"]}

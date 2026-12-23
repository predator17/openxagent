"""Unit tests for native async X API v2 XPublisher (images, chunked video, smart media, OAuth)."""

from __future__ import annotations

import json
import re
from typing import TYPE_CHECKING, Any
from unittest.mock import AsyncMock
from uuid import uuid4

import httpx
import pytest

from openxagent.models.activity import ActivityEvent, activity_scope
from openxagent.models.base import CostBreakdown, TraceMetadata
from openxagent.models.errors import CredentialsMissingError
from openxagent.models.publisher import PublishRequest
from openxagent.models.safety import SafetyOutput
from openxagent.models.tools import PublisherInput
from openxagent.models.visual import VisualAsset, VisualOutput
from openxagent.models.writer import WriterOutput, XThreadAdaptation
from openxagent.tools.publishing.x import (
    X_MEDIA_INIT_URL,
    X_MEDIA_UPLOAD_URL,
    X_TWEETS_URL,
    XPublisher,
    _assign_media_to_tweets,
    build_media_append_url,
    build_media_finalize_url,
)
from openxagent.tools.publishing.x_oauth import XTokenStore, build_oauth1_header

if TYPE_CHECKING:
    from pathlib import Path

_ALL_X_ENV = (
    "OPENXAGENT_X_BEARER_TOKEN",
    "X_BEARER_TOKEN",
    "OPENXAGENT_X_API_KEY",
    "X_API_KEY",
    "OPENXAGENT_X_API_SECRET",
    "X_API_SECRET",
    "OPENXAGENT_X_ACCESS_TOKEN",
    "X_ACCESS_TOKEN",
    "OPENXAGENT_X_ACCESS_TOKEN_SECRET",
    "OPENXAGENT_X_ACCESS_SECRET",
    "X_ACCESS_TOKEN_SECRET",
    "X_ACCESS_SECRET",
    "OPENXAGENT_X_OAUTH2_ACCESS_TOKEN",
    "X_OAUTH2_ACCESS_TOKEN",
    "OPENXAGENT_X_OAUTH2_REFRESH_TOKEN",
    "X_OAUTH2_REFRESH_TOKEN",
    "OPENXAGENT_X_OAUTH2_CLIENT_ID",
)


@pytest.fixture(autouse=True)
def _isolate_env_and_ledger(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Any:
    """Clear X env vars, isolate token store path, and reset SideEffectLedger."""
    from openxagent.tools.idempotency import reset_ledger

    for var in _ALL_X_ENV:
        monkeypatch.delenv(var, raising=False)
    monkeypatch.setenv("OPENXAGENT_X_TOKEN_STORE_PATH", str(tmp_path / "isolated_x_tokens.sqlite"))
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
        monkeypatch.setattr("openxagent.tools.publishing.x._VIDEO_CHUNK_BYTES", 10)
        monkeypatch.setattr("openxagent.tools.publishing.x.asyncio.sleep", AsyncMock())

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
        monkeypatch.setenv("OPENXAGENT_X_BEARER_TOKEN", "app-only-bearer")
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
        monkeypatch.setattr("openxagent.tools.publishing.x.asyncio.sleep", AsyncMock())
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
        monkeypatch.setattr("openxagent.tools.publishing.x._VIDEO_CHUNK_BYTES", 8)
        monkeypatch.setattr("openxagent.tools.publishing.x.asyncio.sleep", AsyncMock())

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


class TestXPublisherDryRunAndReplay:
    """Honest dry-run validation, post_fn injection, ledger replay, and retryability."""

    @pytest.mark.asyncio
    async def test_dry_run_returns_dry_run_ok_without_credentials(self) -> None:
        pub = XPublisher()
        result = await pub(
            _make_payload(posts=["First tweet", "Second tweet"], dry_run=True, key="x:dry:0"),
            idempotency_key="x:dry:0",
        )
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

        dry = await pub(
            _make_payload(posts=["First tweet"], dry_run=True, key="x:same:0"),
            idempotency_key="x:same:0",
        )
        assert dry.ok is True and dry.value is not None
        assert dry.value.receipt.status == "dry_run_ok"
        post_fn.assert_not_awaited()

        live = await pub(
            _make_payload(posts=["First tweet"], dry_run=False, key="x:same:0"),
            idempotency_key="x:same:0",
        )
        assert live.ok is True and live.value is not None
        assert live.value.receipt.status == "published"
        assert live.value.receipt.external_id == "190001"
        post_fn.assert_awaited_once()

    @pytest.mark.asyncio
    async def test_post_fn_injection_and_idempotent_replay(self) -> None:
        post_fn = AsyncMock(
            return_value={"tweet_id": "real-001", "url": "https://x.com/i/web/status/real-001"}
        )
        pub = XPublisher(post_fn=post_fn)

        first = await pub(
            _make_payload(posts=["Hello X"], dry_run=False, key="x:replay:0"),
            idempotency_key="x:replay:0",
        )
        second = await pub(
            _make_payload(posts=["Hello X"], dry_run=False, key="x:replay:0"),
            idempotency_key="x:replay:0",
        )
        assert first.ok is True and first.value is not None
        assert first.value.receipt.external_id == "real-001"
        assert second.ok is True and second.value is not None
        assert second.value.receipt.external_id == "real-001"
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

        failed = await pub(
            _make_payload(posts=["Retry me"], dry_run=False, key="x:retry:0"),
            idempotency_key="x:retry:0",
        )
        assert failed.ok is False and failed.error is not None
        assert failed.error.retryable is True

        recovered = await pub(
            _make_payload(posts=["Retry me"], dry_run=False, key="x:retry:0"),
            idempotency_key="x:retry:0",
        )
        assert recovered.ok is True and recovered.value is not None
        assert recovered.value.receipt.external_id == "recovered-002"


class TestXPublisherWave2BResumeAndEdgeCases:
    """Wave 2B: mid-thread partial resume, legacy drafts/ fallback, chunked upload edge cases."""

    @pytest.mark.asyncio
    async def test_partial_thread_failure_resumes_from_failed_tweet_without_duplicates(
        self, tmp_path: Path
    ) -> None:
        """Tweet 1/3 succeeds, tweet 2/3 hits 500; retry skips tweet 1 + its media and finishes."""
        img0 = tmp_path / "t0.png"
        img0.write_bytes(b"\x89PNG\r\n\x1a\n" + b"\x00" * 16)
        visuals = _make_visuals([_img_asset(f"file://{img0}", idx=0)])

        image_uploads = 0
        posted_bodies: list[dict[str, Any]] = []
        fail_second_once = True

        def _handler(request: httpx.Request) -> httpx.Response:
            nonlocal image_uploads, fail_second_once
            url_str = str(request.url)
            if request.method == "POST" and url_str == X_MEDIA_UPLOAD_URL:
                image_uploads += 1
                return httpx.Response(200, json={"data": {"id": f"m-{image_uploads}"}})
            if request.method == "POST" and url_str == X_TWEETS_URL:
                body = json.loads(request.content.decode("utf-8"))
                posted_bodies.append(body)
                if body["text"] == "Tweet 2/3" and fail_second_once:
                    fail_second_once = False
                    return httpx.Response(500, json={"detail": "transient x outage"})
                return httpx.Response(201, json={"data": {"id": f"tw-{len(posted_bodies)}"}})
            raise AssertionError(f"Unexpected request: {request.method} {url_str}")

        payload = _make_payload(
            posts=["Tweet 1/3", "Tweet 2/3", "Tweet 3/3"],
            visuals=visuals,
            dry_run=False,
            key="x:partial:resume",
        )
        async with httpx.AsyncClient(transport=httpx.MockTransport(_handler)) as client:
            pub = XPublisher(oauth2_access_token="oa2-tok", http_client=client)  # noqa: S106
            attempt1 = await pub(payload, idempotency_key="x:partial:resume")
            assert attempt1.ok is False and attempt1.error is not None
            assert attempt1.error.retryable is True
            # Attempt 1 uploaded tweet 0's image, posted tweet 1, and failed on tweet 2.
            assert image_uploads == 1
            assert [b["text"] for b in posted_bodies] == ["Tweet 1/3", "Tweet 2/3"]

            # Attempt 2 resumes from tweet 2 replying to tw-1 WITHOUT re-posting or re-uploading!
            attempt2 = await pub(payload, idempotency_key="x:partial:resume")

        assert attempt2.ok is True and attempt2.value is not None
        assert attempt2.value.receipt.external_id == "tw-1"
        assert image_uploads == 1
        assert [b["text"] for b in posted_bodies] == [
            "Tweet 1/3",
            "Tweet 2/3",
            "Tweet 2/3",
            "Tweet 3/3",
        ]
        # Resumed tweet 2 replies to tw-1, and tweet 3 replies to resumed tw-3.
        assert posted_bodies[2]["reply"] == {"in_reply_to_tweet_id": "tw-1"}
        assert posted_bodies[3]["reply"] == {"in_reply_to_tweet_id": "tw-3"}
        assert pub.last_tweet_urls == [
            "https://x.com/i/web/status/tw-1",
            "https://x.com/i/web/status/tw-3",
            "https://x.com/i/web/status/tw-4",
        ]

    @pytest.mark.asyncio
    async def test_chunked_video_edge_cases_zero_byte_missing_id_and_status_timeout(
        self,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        """0-byte video rejected, missing INIT media_id errors, STATUS timeout returns error."""
        monkeypatch.setattr("openxagent.tools.publishing.x.asyncio.sleep", AsyncMock())

        # 1. 0-byte video file
        empty_vid = tmp_path / "empty.mp4"
        empty_vid.write_bytes(b"")
        async with httpx.AsyncClient(
            transport=httpx.MockTransport(lambda _r: httpx.Response(200))
        ) as client:
            pub = XPublisher(oauth2_access_token="tok", http_client=client)  # noqa: S106
            env_zero = await pub(
                _make_payload(
                    posts=["Zero byte video"],
                    visuals=_make_visuals([_vid_asset(f"file://{empty_vid}", idx=0)]),
                    dry_run=False,
                    key="x:zero:0",
                ),
                idempotency_key="x:zero:0",
            )
        assert env_zero.ok is False and env_zero.error is not None
        assert "is empty" in env_zero.error.message

        # 2. Missing media_id on INIT
        real_vid = tmp_path / "real.mp4"
        real_vid.write_bytes(b"0123456789abcdef")

        def _no_id_handler(_r: httpx.Request) -> httpx.Response:
            return httpx.Response(200, json={"data": {}})

        async with httpx.AsyncClient(transport=httpx.MockTransport(_no_id_handler)) as client:
            pub = XPublisher(oauth2_access_token="tok", http_client=client)  # noqa: S106
            env_noid = await pub(
                _make_payload(
                    posts=["Missing media_id"],
                    visuals=_make_visuals([_vid_asset(f"file://{real_vid}", idx=0)]),
                    dry_run=False,
                    key="x:noid:0",
                ),
                idempotency_key="x:noid:0",
            )
        assert env_noid.ok is False and env_noid.error is not None
        assert "no media_id" in env_noid.error.message

        # 3. STATUS polling timeout
        monkeypatch.setattr("openxagent.tools.publishing.x._VIDEO_POLL_TIMEOUT_S", 0.0)

        def _timeout_handler(request: httpx.Request) -> httpx.Response:
            url_str = str(request.url)
            if request.method == "POST" and url_str == X_MEDIA_INIT_URL:
                return httpx.Response(200, json={"data": {"id": "v-slow"}})
            if request.method == "POST" and url_str == build_media_append_url("v-slow"):
                return httpx.Response(200, json={"data": {"expires_at": 1900000000}})
            if request.method == "POST" and url_str == build_media_finalize_url("v-slow"):
                return httpx.Response(
                    200,
                    json={
                        "data": {
                            "id": "v-slow",
                            "processing_info": {"state": "in_progress", "check_after_secs": 1},
                        }
                    },
                )
            raise AssertionError(f"Unexpected request: {request.method} {url_str}")

        async with httpx.AsyncClient(transport=httpx.MockTransport(_timeout_handler)) as client:
            pub = XPublisher(oauth2_access_token="tok", http_client=client)  # noqa: S106
            env_to = await pub(
                _make_payload(
                    posts=["Slow video"],
                    visuals=_make_visuals([_vid_asset(f"file://{real_vid}", idx=0)]),
                    dry_run=False,
                    key="x:timeout:0",
                ),
                idempotency_key="x:timeout:0",
            )
        assert env_to.ok is False and env_to.error is not None
        assert "timed out" in env_to.error.message.lower()

    def test_multi_video_and_unsupported_mime_assignment_rules(self) -> None:
        """Multi-video threads spread videos across distinct tweets and drop unsupported MIMEs."""
        v1 = _vid_asset("file:///tmp/v1.mp4", idx=0)
        v2 = _vid_asset("file:///tmp/v2.mp4", idx=0)
        v3 = _vid_asset("file:///tmp/v3.mp4", idx=0)
        svg = _img_asset("file:///tmp/icon.svg", idx=0, mime="image/svg+xml")

        # 2 tweets: v1 -> tweet 0, v2 -> tweet 1, v3 dropped, svg skipped.
        assigned = _assign_media_to_tweets([v1, v2, v3, svg], num_tweets=2)
        assert assigned[0] == [v1]
        assert assigned[1] == [v2]
        assert len(assigned) == 2

    def test_legacy_drafts_relative_uri_falls_back_to_data_drafts(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Wave 2B: relative 'drafts/...' checkpoint URIs resolve under 'data/drafts/...'."""
        from openxagent.tools.publishing.x import _file_uri_to_path

        monkeypatch.chdir(tmp_path)
        migrated = tmp_path / "data" / "drafts" / "images" / "legacy.png"
        migrated.parent.mkdir(parents=True)
        migrated.write_bytes(b"\x89PNG\r\n\x1a\n")

        resolved = _file_uri_to_path("drafts/images/legacy.png")
        assert resolved == migrated.relative_to(tmp_path)
        assert resolved.is_file()

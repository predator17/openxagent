"""Unit tests for X OAuth 2.0 PKCE web routes, /api/health x_configured, and live publish."""

from __future__ import annotations

import json
from typing import TYPE_CHECKING, Any
from urllib.parse import parse_qs, urlparse

from fastapi.testclient import TestClient
import httpx
import pytest

from pred17ator.config.models import CostConfig
from pred17ator.observability.cost import CostTracker
from pred17ator.tools.publishing.x import X_TWEETS_URL
from pred17ator.tools.publishing.x_oauth import X_TOKEN_URL, X_USERS_ME_URL, XTokenStore
from pred17ator.web.app import create_app
from pred17ator.web.manager import CampaignManager
from pred17ator.web.schemas import (
    CampaignDetail,
    SafetyDetail,
    XThreadDetail,
    utc_now_iso,
)

if TYPE_CHECKING:
    from pathlib import Path

_X_ENV_VARS = (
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
    "PRED17_X_OAUTH2_CLIENT_ID",
    "X_OAUTH2_CLIENT_ID",
    "PRED17_X_OAUTH2_CLIENT_SECRET",
    "X_OAUTH2_CLIENT_SECRET",
    "PRED17_X_OAUTH2_ACCESS_TOKEN",
    "X_OAUTH2_ACCESS_TOKEN",
    "PRED17_X_OAUTH2_REFRESH_TOKEN",
    "X_OAUTH2_REFRESH_TOKEN",
    "PRED17_X_OAUTH2_REDIRECT_URI",
    "X_OAUTH2_REDIRECT_URI",
    "PRED17_X_TOKEN_STORE_PATH",
    "PRED17_BASE_URL",
)


@pytest.fixture(autouse=True)
def _clean_env_and_ledger(monkeypatch: pytest.MonkeyPatch) -> Any:
    """Clear X env vars and reset SideEffectLedger for every test."""
    from pred17ator.tools.idempotency import reset_ledger

    for var in _X_ENV_VARS:
        monkeypatch.delenv(var, raising=False)
    reset_ledger()
    yield
    reset_ledger()


def _make_manager(
    tmp_path: Path,
    *,
    x_http_client: httpx.AsyncClient | None = None,
    x_token_store: XTokenStore | None = None,
) -> CampaignManager:
    cost_cfg = CostConfig(
        per_run_cap_usd=5.0,
        warn_pct=0.80,
        expected_per_run_min_usd=0.05,
        expected_per_run_max_usd=5.0,
    )
    tracker = CostTracker(
        config=cost_cfg,
        db_path=tmp_path / "cost_ledger.sqlite",
        global_cap_usd=5.0,
    )
    return CampaignManager(
        campaigns_db_path=tmp_path / "campaigns.sqlite",
        checkpoints_db_path=tmp_path / "checkpoints.sqlite",
        cost_ledger_db_path=tmp_path / "cost_ledger.sqlite",
        drafts_dir=tmp_path / "drafts",
        cost_tracker=tracker,
        x_token_store=x_token_store,
        x_http_client=x_http_client,
    )


def _mock_oauth2_x_handler(request: httpx.Request) -> httpx.Response:
    url = str(request.url)
    if url == X_TOKEN_URL:
        return httpx.Response(
            200,
            json={
                "token_type": "bearer",
                "expires_in": 7200,
                "access_token": "live-user-token-abc",
                "refresh_token": "live-refresh-xyz",
                "scope": "tweet.read tweet.write users.read media.write offline.access",
            },
        )
    if url == X_USERS_ME_URL:
        assert request.headers.get("Authorization") == "Bearer live-user-token-abc"
        return httpx.Response(
            200,
            json={
                "data": {
                    "id": "424242",
                    "username": "pred17_studio",
                    "name": "Pred17 Studio",
                }
            },
        )
    raise AssertionError(f"Unexpected X URL: {url}")


class TestXOAuthWebEndpoints:
    """Full lifecycle tests for /api/x/{status,verify,oauth/start,oauth/callback,disconnect}."""

    def test_status_unconfigured_and_oauth_start_returns_400(
        self,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        # App-only bearer token must NEVER make x_configured=True or connected=True
        monkeypatch.setenv("PRED17_X_BEARER_TOKEN", "app-only-search-token")
        mgr = _make_manager(tmp_path)
        app = create_app(manager=mgr)

        with TestClient(app) as client:
            health = client.get("/api/health").json()
            assert health["x_configured"] is False

            status = client.get("/api/x/status")
            assert status.status_code == 200
            body = status.json()
            assert body["connected"] is False
            assert body["auth_mode"] == "none"
            assert body["username"] is None
            assert body["oauth2_client_configured"] is False
            assert body["oauth1_configured"] is False
            assert body["callback_url"].endswith("/api/x/oauth/callback")
            assert "PRED17_X_OAUTH2_CLIENT_ID" in body["missing_env_vars"]
            assert "PRED17_X_API_KEY" in body["missing_env_vars"]

            start = client.get("/api/x/oauth/start")
            assert start.status_code == 400
            assert "PRED17_X_OAUTH2_CLIENT_ID" in start.json()["detail"]

            verify = client.post("/api/x/verify")
            assert verify.status_code == 200
            vbody = verify.json()
            assert vbody["ok"] is False
            assert vbody["auth_mode"] == "none"
            assert vbody["error"] is not None

    def test_full_oauth2_pkce_flow_verify_health_and_disconnect(
        self,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        monkeypatch.setenv("PRED17_X_OAUTH2_CLIENT_ID", "studio-cid-123")
        monkeypatch.setenv("PRED17_X_OAUTH2_CLIENT_SECRET", "studio-csec-456")

        x_client = httpx.AsyncClient(transport=httpx.MockTransport(_mock_oauth2_x_handler))
        mgr = _make_manager(tmp_path, x_http_client=x_client)
        app = create_app(manager=mgr)

        with TestClient(app) as client:
            start_resp = client.get("/api/x/oauth/start")
            assert start_resp.status_code == 200
            start_data = start_resp.json()
            state = start_data["state"]
            parsed_auth = urlparse(start_data["authorize_url"])
            qs = parse_qs(parsed_auth.query)
            assert parsed_auth.netloc == "x.com"
            assert qs["client_id"] == ["studio-cid-123"]
            assert qs["code_challenge_method"] == ["S256"]
            assert qs["state"] == [state]

            cb = client.get(
                f"/api/x/oauth/callback?code=authcode-99&state={state}",
                follow_redirects=False,
            )
            assert cb.status_code == 302
            assert cb.headers["location"] == "/?x_connected=1"

            status = client.get("/api/x/status").json()
            assert status["connected"] is True
            assert status["auth_mode"] == "oauth2"
            assert status["username"] == "pred17_studio"
            assert status["user_id"] == "424242"
            assert status["oauth2_client_configured"] is True
            assert client.get("/api/health").json()["x_configured"] is True

            assert client.post("/api/x/verify").json() == {
                "ok": True,
                "auth_mode": "oauth2",
                "username": "pred17_studio",
                "name": "Pred17 Studio",
                "user_id": "424242",
                "error": None,
            }

            # Replayed state, provider error, and missing params redirect cleanly to /?x_error=...
            for bad_qs in (
                f"?code=authcode-99&state={state}",
                "?error=access_denied&error_description=User+denied",
                "",
            ):
                bad_cb = client.get(f"/api/x/oauth/callback{bad_qs}", follow_redirects=False)
                assert bad_cb.status_code == 302
                assert bad_cb.headers["location"].startswith("/?x_error=")

            disc = client.post("/api/x/disconnect")
            assert disc.status_code == 200
            assert disc.json() == {"disconnected": True}
            assert client.get("/api/x/status").json()["connected"] is False
            assert client.get("/api/health").json()["x_configured"] is False

    def test_oauth1_status_and_verify_updates_profile(
        self,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        monkeypatch.setenv("PRED17_X_API_KEY", "ak")
        monkeypatch.setenv("PRED17_X_API_SECRET", "as")
        monkeypatch.setenv("PRED17_X_ACCESS_TOKEN", "at")
        monkeypatch.setenv("PRED17_X_ACCESS_TOKEN_SECRET", "ats")

        def _handler(request: httpx.Request) -> httpx.Response:
            assert request.headers.get("Authorization", "").startswith("OAuth ")
            return httpx.Response(
                200,
                json={"data": {"id": "7", "username": "oa1_handle", "name": "OA1 User"}},
            )

        x_client = httpx.AsyncClient(transport=httpx.MockTransport(_handler))
        mgr = _make_manager(tmp_path, x_http_client=x_client)
        app = create_app(manager=mgr)

        with TestClient(app) as client:
            assert client.get("/api/health").json()["x_configured"] is True
            pre = client.get("/api/x/status").json()
            assert pre["connected"] is True
            assert pre["auth_mode"] == "oauth1"
            assert pre["oauth1_configured"] is True
            assert "PRED17_X_API_KEY" not in pre["missing_env_vars"]

            verified = client.post("/api/x/verify").json()
            assert verified["ok"] is True
            assert verified["auth_mode"] == "oauth1"
            assert verified["username"] == "oa1_handle"

            post = client.get("/api/x/status").json()
            assert post["username"] == "oa1_handle"

    @pytest.mark.asyncio
    async def test_live_publish_returns_all_tweet_urls_and_streams_activity(
        self,
        tmp_path: Path,
    ) -> None:
        store = XTokenStore(tmp_path / "x_tokens.sqlite")
        store.save(access_token="live-oa2-tok", username="launch_acct", user_id="55")  # noqa: S106

        posted: list[dict[str, Any]] = []

        def _handler(request: httpx.Request) -> httpx.Response:
            assert str(request.url) == X_TWEETS_URL
            body = json.loads(request.content.decode("utf-8"))
            posted.append(body)
            return httpx.Response(201, json={"data": {"id": f"800{len(posted)}"}})

        async with httpx.AsyncClient(transport=httpx.MockTransport(_handler)) as x_client:
            mgr = _make_manager(tmp_path, x_http_client=x_client, x_token_store=store)
            await mgr.startup()
            try:
                now = utc_now_iso()
                camp = CampaignDetail(
                    thread_id="camp_live_urls",
                    demand="Test live publish multi-tweet URLs",
                    mode="thread",
                    status="approved",
                    human_approved=True,
                    created_at=now,
                    updated_at=now,
                    x_thread=XThreadDetail(posts=["Post 1 of thread", "Post 2 of thread"]),
                    draft_markdown="Post 1\n\nPost 2",
                    safety=SafetyDetail(passed=True, risk_score=0.01, recommended_action="approve"),
                )
                await mgr._persist_campaign(camp)

                from pred17ator.web.schemas import PublishCampaignRequest

                result = await mgr.publish_campaign(
                    "camp_live_urls",
                    PublishCampaignRequest(dry_run=False),
                )
                assert result.status == "published"
                assert result.publish_receipt is not None
                assert result.publish_receipt.url == "https://x.com/launch_acct/status/8001"
                assert result.publish_receipt.tweet_urls == [
                    "https://x.com/launch_acct/status/8001",
                    "https://x.com/launch_acct/status/8002",
                ]
                titles = [item.title for item in result.activity_log]
                assert any("Posting tweet 1/2 to X..." in t for t in titles)
                assert any("Published 2 tweet(s) to X" in t for t in titles)
            finally:
                await mgr.shutdown()

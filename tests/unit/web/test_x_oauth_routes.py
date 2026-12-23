"""Unit tests for X OAuth 2.0 PKCE web routes, /api/health x_configured, and live publish."""

from __future__ import annotations

import json
from typing import TYPE_CHECKING, Any
from urllib.parse import parse_qs, urlparse

from fastapi.testclient import TestClient
import httpx
import pytest

from openxagent.config.models import CostConfig
from openxagent.observability.cost import CostTracker
from openxagent.tools.publishing.x import X_TWEETS_URL
from openxagent.tools.publishing.x_oauth import (
    DEFAULT_X_OAUTH2_SCOPES,
    DEFAULT_X_OAUTH2_SCOPES_NO_MEDIA,
    X_TOKEN_URL,
    X_USERS_ME_URL,
    XTokenStore,
)
from openxagent.web.app import _DEFAULT_CORS_ORIGINS, create_app
from openxagent.web.manager import CampaignManager
from openxagent.web.schemas import (
    CampaignDetail,
    SafetyDetail,
    XSaveCredentialsRequest,
    XThreadDetail,
    utc_now_iso,
)

if TYPE_CHECKING:
    from pathlib import Path

_X_ENV_VARS = (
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
    "OPENXAGENT_X_OAUTH2_CLIENT_ID",
    "X_OAUTH2_CLIENT_ID",
    "OPENXAGENT_X_OAUTH2_CLIENT_SECRET",
    "X_OAUTH2_CLIENT_SECRET",
    "OPENXAGENT_X_OAUTH2_ACCESS_TOKEN",
    "X_OAUTH2_ACCESS_TOKEN",
    "OPENXAGENT_X_OAUTH2_REFRESH_TOKEN",
    "X_OAUTH2_REFRESH_TOKEN",
    "OPENXAGENT_X_OAUTH2_REDIRECT_URI",
    "X_OAUTH2_REDIRECT_URI",
    "OPENXAGENT_X_TOKEN_STORE_PATH",
    "OPENXAGENT_BASE_URL",
    "HTTPS_PROXY",
    "HTTP_PROXY",
    "https_proxy",
    "http_proxy",
    "ALL_PROXY",
    "all_proxy",
    "NO_PROXY",
    "no_proxy",
)


@pytest.fixture(autouse=True)
def _clean_env_and_ledger(monkeypatch: pytest.MonkeyPatch) -> Any:
    """Clear X env vars and reset SideEffectLedger for every test."""
    from openxagent.tools.idempotency import reset_ledger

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
                    "username": "openxagent_studio",
                    "name": "OpenXAgent Studio",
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
        monkeypatch.setenv("OPENXAGENT_X_BEARER_TOKEN", "app-only-search-token")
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
            assert "OPENXAGENT_X_OAUTH2_CLIENT_ID" in body["missing_env_vars"]
            assert "OPENXAGENT_X_API_KEY" in body["missing_env_vars"]

            start = client.get("/api/x/oauth/start")
            assert start.status_code == 400
            assert "OPENXAGENT_X_OAUTH2_CLIENT_ID" in start.json()["detail"]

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
        monkeypatch.setenv("OPENXAGENT_X_OAUTH2_CLIENT_ID", "studio-cid-123")
        monkeypatch.setenv("OPENXAGENT_X_OAUTH2_CLIENT_SECRET", "studio-csec-456")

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
            assert status["stored_in_db"] is True
            assert status["username"] == "openxagent_studio"
            assert status["user_id"] == "424242"
            assert status["oauth2_client_configured"] is True
            assert client.get("/api/health").json()["x_configured"] is True

            assert client.post("/api/x/verify").json() == {
                "ok": True,
                "auth_mode": "oauth2",
                "username": "openxagent_studio",
                "name": "OpenXAgent Studio",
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
        monkeypatch.setenv("OPENXAGENT_X_API_KEY", "ak")
        monkeypatch.setenv("OPENXAGENT_X_API_SECRET", "as")
        monkeypatch.setenv("OPENXAGENT_X_ACCESS_TOKEN", "at")
        monkeypatch.setenv("OPENXAGENT_X_ACCESS_TOKEN_SECRET", "ats")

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
            assert pre["stored_in_db"] is False
            assert "OPENXAGENT_X_API_KEY" not in pre["missing_env_vars"]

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

                from openxagent.web.schemas import PublishCampaignRequest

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

    def test_status_proxy_active_and_deduplicated_callback_presets(
        self,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        mgr = _make_manager(tmp_path)
        app = create_app(manager=mgr)

        with TestClient(app) as client:
            status_no_proxy = client.get("/api/x/status").json()
            assert status_no_proxy["proxy_active"] is False
            assert status_no_proxy["stored_in_db"] is False
            presets = status_no_proxy["callback_presets"]
            assert presets[0] == status_no_proxy["callback_url"]
            assert len(presets) == len(set(presets))
            for expected in (
                "http://127.0.0.1:8000/api/x/oauth/callback",
                "http://localhost:8000/api/x/oauth/callback",
            ):
                assert expected in presets
            assert all("lvh.me" not in p and "localtest.me" not in p for p in presets)

            monkeypatch.setenv("HTTPS_PROXY", "http://127.0.0.1:7890")
            monkeypatch.setenv(
                "OPENXAGENT_X_OAUTH2_REDIRECT_URI",
                "https://studio.example.com/api/x/oauth/callback",
            )
            status_proxy = client.get("/api/x/status").json()
            assert status_proxy["proxy_active"] is True
            assert status_proxy["callback_presets"] == [
                "https://studio.example.com/api/x/oauth/callback",
                "http://127.0.0.1:8000/api/x/oauth/callback",
                "http://localhost:8000/api/x/oauth/callback",
            ]

    def test_oauth_start_flexible_params_and_open_redirect_blocked(
        self,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        monkeypatch.setenv("OPENXAGENT_X_OAUTH2_CLIENT_ID", "studio-cid-flex")
        mgr = _make_manager(tmp_path)
        app = create_app(manager=mgr)

        with TestClient(app) as client:
            # Default start populates redirect_uri and full scopes including media.write
            default_resp = client.get("/api/x/oauth/start")
            assert default_resp.status_code == 200
            default_data = default_resp.json()
            assert default_data["redirect_uri"].endswith("/api/x/oauth/callback")
            assert default_data["scopes"] == DEFAULT_X_OAUTH2_SCOPES
            assert urlparse(default_data["authorize_url"]).netloc == "x.com"

            # Custom loopback redirect_uri, include_media_scope=false, auth_host=twitter.com
            custom_resp = client.get(
                "/api/x/oauth/start",
                params={
                    "redirect_uri": "http://localhost:8000/api/x/oauth/callback",
                    "include_media_scope": "false",
                    "auth_host": "twitter.com",
                },
            )
            assert custom_resp.status_code == 200
            custom_data = custom_resp.json()
            assert custom_data["redirect_uri"] == "http://localhost:8000/api/x/oauth/callback"
            assert custom_data["scopes"] == DEFAULT_X_OAUTH2_SCOPES_NO_MEDIA
            parsed = urlparse(custom_data["authorize_url"])
            assert parsed.netloc == "twitter.com"
            qs = parse_qs(parsed.query)
            assert qs["redirect_uri"] == ["http://localhost:8000/api/x/oauth/callback"]
            assert qs["scope"] == [DEFAULT_X_OAUTH2_SCOPES_NO_MEDIA]

            # Open redirects AND third-party wildcard DNS domains MUST be rejected with 400
            for rejected_uri in (
                "http://lvh.me:8000/api/x/oauth/callback",
                "http://localtest.me:8000/api/x/oauth/callback",
                "https://evil.example.com/api/x/oauth/callback",
            ):
                evil_resp = client.get(
                    "/api/x/oauth/start",
                    params={"redirect_uri": rejected_uri},
                )
                assert evil_resp.status_code == 400

            # Unknown auth_host rejected with 422
            bad_host = client.get("/api/x/oauth/start", params={"auth_host": "evil.com"})
            assert bad_host.status_code == 422

    def test_manual_oauth_complete_via_callback_url_and_direct_code_state(
        self,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        monkeypatch.setenv("OPENXAGENT_X_OAUTH2_CLIENT_ID", "studio-cid-manual")
        monkeypatch.setenv("OPENXAGENT_X_OAUTH2_CLIENT_SECRET", "studio-csec-manual")

        seen_token_bodies: list[str] = []

        def _handler(request: httpx.Request) -> httpx.Response:
            if str(request.url) == X_TOKEN_URL:
                seen_token_bodies.append(request.content.decode("utf-8"))
            return _mock_oauth2_x_handler(request)

        x_client = httpx.AsyncClient(transport=httpx.MockTransport(_handler))
        mgr = _make_manager(tmp_path, x_http_client=x_client)
        app = create_app(manager=mgr)

        with TestClient(app) as client:
            # 1. Start with localhost override, complete via pasted callback_url
            start1 = client.get(
                "/api/x/oauth/start",
                params={"redirect_uri": "http://localhost:8000/api/x/oauth/callback"},
            ).json()
            state1 = start1["state"]
            cb_url = (
                f"http://localhost:8000/api/x/oauth/callback?state={state1}&code=manual-auth-code-1"
            )
            done1 = client.post("/api/x/oauth/complete", json={"callback_url": cb_url})
            assert done1.status_code == 200
            body1 = done1.json()
            assert body1["connected"] is True
            assert body1["auth_mode"] == "oauth2"
            assert body1["stored_in_db"] is True
            assert body1["username"] == "openxagent_studio"
            assert body1["user_id"] == "424242"
            assert "localhost" in seen_token_bodies[0]
            assert "code=manual-auth-code-1" in seen_token_bodies[0]

            # 2. Direct code + state payload also works
            start2 = client.get("/api/x/oauth/start").json()
            done2 = client.post(
                "/api/x/oauth/complete",
                json={"code": "direct-code-2", "state": start2["state"]},
            )
            assert done2.status_code == 200
            assert done2.json()["connected"] is True

            # 3. Error query param in pasted callback_url -> 400
            err_cb = client.post(
                "/api/x/oauth/complete",
                json={
                    "callback_url": (
                        "http://localhost:8000/api/x/oauth/callback"
                        "?error=access_denied&error_description=User+cancelled"
                    )
                },
            )
            assert err_cb.status_code == 400
            assert "User cancelled" in err_cb.json()["detail"]

            # 4. Missing code/state -> 400
            missing = client.post(
                "/api/x/oauth/complete",
                json={"callback_url": "http://localhost:8000/api/x/oauth/callback"},
            )
            assert missing.status_code == 400

            # 5. Replayed / unknown state -> 400
            replayed = client.post(
                "/api/x/oauth/complete",
                json={"code": "manual-auth-code-1", "state": state1},
            )
            assert replayed.status_code == 400

    def test_manual_oauth_complete_upstream_token_error_returns_502(
        self,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        monkeypatch.setenv("OPENXAGENT_X_OAUTH2_CLIENT_ID", "studio-cid-err")

        def _err_handler(_req: httpx.Request) -> httpx.Response:
            return httpx.Response(400, json={"error_description": "Invalid authorization code"})

        x_client = httpx.AsyncClient(transport=httpx.MockTransport(_err_handler))
        mgr = _make_manager(tmp_path, x_http_client=x_client)
        app = create_app(manager=mgr)

        with TestClient(app) as client:
            state = client.get("/api/x/oauth/start").json()["state"]
            resp = client.post(
                "/api/x/oauth/complete",
                json={"code": "bad-code", "state": state},
            )
            assert resp.status_code == 502
            assert "Invalid authorization code" in resp.json()["detail"]

    def test_create_app_loads_dotenv_and_allows_loopback_cors_origins(
        self,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        assert "http://localhost:8000" in _DEFAULT_CORS_ORIGINS
        assert "http://127.0.0.1:8000" in _DEFAULT_CORS_ORIGINS
        assert all("lvh.me" not in o and "localtest.me" not in o for o in _DEFAULT_CORS_ORIGINS)

        dotenv_calls: list[dict[str, Any]] = []

        def _fake_load_dotenv(*, override: bool = False) -> bool:
            dotenv_calls.append({"override": override})
            return True

        monkeypatch.setattr("openxagent.web.app.load_dotenv", _fake_load_dotenv)
        monkeypatch.setenv("OPENXAGENT_DATA_DIR", str(tmp_path / "default_app"))
        monkeypatch.setenv(
            "OPENXAGENT_CAMPAIGNS_DB_PATH", str(tmp_path / "default_app" / "campaigns.sqlite")
        )
        monkeypatch.setenv(
            "OPENXAGENT_CHECKPOINTER__SQLITE_PATH",
            str(tmp_path / "default_app" / "checkpoints.sqlite"),
        )
        monkeypatch.setenv(
            "OPENXAGENT_COST_LEDGER_PATH", str(tmp_path / "default_app" / "cost_ledger.sqlite")
        )
        monkeypatch.setenv("OPENXAGENT_DRAFTS_DIR", str(tmp_path / "default_app" / "drafts"))
        monkeypatch.setenv("OPENXAGENT_CHROMA_PATH", str(tmp_path / "default_app" / "chroma"))
        monkeypatch.setenv(
            "OPENXAGENT_X_TOKEN_STORE_PATH", str(tmp_path / "default_app" / "x_tokens.sqlite")
        )
        from openxagent.settings import get_settings

        get_settings.cache_clear()
        try:
            default_app = create_app()
            assert default_app.state.campaign_manager is not None
            assert dotenv_calls == [{"override": False}]
        finally:
            get_settings.cache_clear()

        isolated_app = create_app(manager=_make_manager(tmp_path))
        with TestClient(isolated_app) as client:
            for origin in ("http://localhost:8000", "http://127.0.0.1:8000"):
                preflight = client.options(
                    "/api/x/status",
                    headers={
                        "Origin": origin,
                        "Access-Control-Request-Method": "GET",
                    },
                )
                assert preflight.status_code == 200
                assert preflight.headers.get("access-control-allow-origin") == origin

            for blocked_origin in ("http://lvh.me:8000", "http://localtest.me:8000"):
                preflight = client.options(
                    "/api/x/status",
                    headers={
                        "Origin": blocked_origin,
                        "Access-Control-Request-Method": "GET",
                    },
                )
                assert preflight.headers.get("access-control-allow-origin") is None

    def test_structured_oauth_logs_redact_secrets(
        self,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        import structlog.testing

        monkeypatch.setenv("OPENXAGENT_X_OAUTH2_CLIENT_ID", "secret-client-id-xyz")
        monkeypatch.setenv("OPENXAGENT_X_OAUTH2_CLIENT_SECRET", "secret-client-sec-xyz")
        x_client = httpx.AsyncClient(transport=httpx.MockTransport(_mock_oauth2_x_handler))
        mgr = _make_manager(tmp_path, x_http_client=x_client)
        app = create_app(manager=mgr)

        with structlog.testing.capture_logs() as logs, TestClient(app) as client:
            start_data = client.get(
                "/api/x/oauth/start",
                params={"redirect_uri": "http://localhost:8000/api/x/oauth/callback"},
            ).json()
            state = start_data["state"]
            verifier = mgr._x_pending_oauth[state][0]
            done = client.post(
                "/api/x/oauth/complete",
                json={"code": "super-secret-auth-code", "state": state},
            )
            assert done.status_code == 200

        events = [entry.get("event") for entry in logs]
        assert "x_oauth_start" in events
        assert "x_oauth_callback_received" in events
        assert "x_oauth_connected" in events
        rendered_logs = json.dumps(logs)
        for forbidden in (
            "secret-client-id-xyz",
            "secret-client-sec-xyz",
            verifier,
            "super-secret-auth-code",
            "live-user-token-abc",
            "live-refresh-xyz",
        ):
            assert forbidden not in rendered_logs

    def test_direct_credentials_oauth1_verify_save_status_health_and_disconnect(
        self,
        tmp_path: Path,
    ) -> None:
        import structlog.testing

        req_model = XSaveCredentialsRequest(
            mode="oauth1",
            api_key="my-api-key",  # pragma: allowlist secret
            api_secret="my-api-secret",  # noqa: S106  # pragma: allowlist secret
            access_token="my-acc-token",  # noqa: S106
            access_token_secret="my-acc-secret",  # noqa: S106  # pragma: allowlist secret
        )
        req_repr = repr(req_model)
        for sec in ("my-api-key", "my-api-secret", "my-acc-token", "my-acc-secret"):
            assert sec not in req_repr

        def _oa1_handler(request: httpx.Request) -> httpx.Response:
            assert str(request.url) == X_USERS_ME_URL
            auth_h = request.headers.get("Authorization", "")
            assert auth_h.startswith("OAuth ")
            assert 'oauth_consumer_key="my-api-key"' in auth_h
            assert 'oauth_token="my-acc-token"' in auth_h
            return httpx.Response(
                200,
                json={
                    "data": {
                        "id": "9090",
                        "username": "direct_oa1_handle",
                        "name": "Direct OA1 User",
                    }
                },
            )

        x_client = httpx.AsyncClient(transport=httpx.MockTransport(_oa1_handler))
        mgr = _make_manager(tmp_path, x_http_client=x_client)
        app = create_app(manager=mgr)

        with structlog.testing.capture_logs() as logs, TestClient(app) as client:
            resp = client.post(
                "/api/x/credentials",
                json={
                    "mode": "oauth1",
                    "api_key": "my-api-key",  # pragma: allowlist secret
                    "api_secret": "my-api-secret",  # pragma: allowlist secret
                    "access_token": "my-acc-token",
                    "access_token_secret": "my-acc-secret",  # pragma: allowlist secret
                    "verify": True,
                },
            )
            assert resp.status_code == 200
            body = resp.json()
            assert body["connected"] is True
            assert body["auth_mode"] == "oauth1"
            assert body["oauth1_configured"] is True
            assert body["stored_in_db"] is True
            assert body["username"] == "direct_oa1_handle"
            assert body["name"] == "Direct OA1 User"
            assert body["user_id"] == "9090"
            assert "OPENXAGENT_X_API_KEY" not in body["missing_env_vars"]

            # Secrets MUST NEVER appear in HTTP response or structured logs
            rendered_body = json.dumps(body)
            rendered_logs = json.dumps(logs)
            for sec in ("my-api-key", "my-api-secret", "my-acc-token", "my-acc-secret"):
                assert sec not in rendered_body
                assert sec not in rendered_logs

            # Health flips to x_configured=True immediately with zero restart
            assert client.get("/api/health").json()["x_configured"] is True

            # Disconnect wipes stored OAuth 1.0a keys cleanly
            disc = client.post("/api/x/disconnect")
            assert disc.status_code == 200
            assert disc.json() == {"disconnected": True}

            after = client.get("/api/x/status").json()
            assert after["connected"] is False
            assert after["auth_mode"] == "none"
            assert after["oauth1_configured"] is False
            assert after["stored_in_db"] is False
            assert after["username"] is None
            assert client.get("/api/health").json()["x_configured"] is False

        events = [entry.get("event") for entry in logs]
        assert "x_credentials_saved" in events
        assert "x_credentials_disconnected" in events

    def test_direct_credentials_verify_failure_and_validation_errors_do_not_save(
        self,
        tmp_path: Path,
    ) -> None:
        def _fail_handler(_request: httpx.Request) -> httpx.Response:
            return httpx.Response(401, json={"detail": "Could not authenticate you."})

        x_client = httpx.AsyncClient(transport=httpx.MockTransport(_fail_handler))
        mgr = _make_manager(tmp_path, x_http_client=x_client)
        app = create_app(manager=mgr)

        with TestClient(app) as client:
            # Missing required OAuth 1.0a field -> 400, nothing saved
            missing_oa1 = client.post(
                "/api/x/credentials",
                json={
                    "mode": "oauth1",
                    "api_key": "k1",  # pragma: allowlist secret
                    "api_secret": "s1",  # pragma: allowlist secret
                    "access_token": "t1",
                    "access_token_secret": "   ",
                },
            )
            assert missing_oa1.status_code == 400
            assert "access_token_secret" in missing_oa1.json()["detail"]

            # Missing required OAuth 2.0 field -> 400, nothing saved
            missing_oa2 = client.post(
                "/api/x/credentials",
                json={"mode": "oauth2_token", "oauth2_access_token": ""},
            )
            assert missing_oa2.status_code == 400
            assert "oauth2_access_token" in missing_oa2.json()["detail"]

            # Invalid OAuth 1.0a credentials rejected live -> 400 with exact X error, NOT saved!
            failed_verify = client.post(
                "/api/x/credentials",
                json={
                    "mode": "oauth1",
                    "api_key": "bad-k",  # pragma: allowlist secret
                    "api_secret": "bad-s",  # pragma: allowlist secret
                    "access_token": "bad-t",
                    "access_token_secret": "bad-ts",  # pragma: allowlist secret
                    "verify": True,
                },
            )
            assert failed_verify.status_code == 400
            assert "HTTP 401" in failed_verify.json()["detail"]
            assert "Could not authenticate you." in failed_verify.json()["detail"]

            # Confirm nothing was saved into SQLite
            assert mgr._x_token_store.load_oauth1() is None
            assert mgr._x_token_store.load() is None
            assert client.get("/api/x/status").json()["connected"] is False
            assert client.get("/api/health").json()["x_configured"] is False

    def test_direct_credentials_oauth2_token_and_switching_to_oauth1_and_proxy_builder(
        self,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        builder_calls: list[float] = []

        def _handler(request: httpx.Request) -> httpx.Response:
            assert str(request.url) == X_USERS_ME_URL
            auth_h = request.headers.get("Authorization", "")
            if auth_h == "Bearer direct-oa2-tok":
                return httpx.Response(
                    200,
                    json={"data": {"id": "101", "username": "oa2_direct", "name": "OA2 Direct"}},
                )
            if auth_h.startswith("OAuth "):
                return httpx.Response(
                    200,
                    json={
                        "data": {"id": "202", "username": "oa1_switched", "name": "OA1 Switched"}
                    },
                )
            return httpx.Response(401, json={"detail": "Unexpected auth"})

        def _fake_builder(timeout: float = 30.0) -> httpx.AsyncClient:
            builder_calls.append(timeout)
            return httpx.AsyncClient(transport=httpx.MockTransport(_handler), timeout=timeout)

        monkeypatch.setattr(
            "openxagent.tools.publishing.x_oauth.build_x_http_client",
            _fake_builder,
        )
        # Do NOT inject x_http_client -> forces build_x_http_client() path (proxy-aware!)
        mgr = _make_manager(tmp_path)
        app = create_app(manager=mgr)

        with TestClient(app) as client:
            r1 = client.post(
                "/api/x/credentials",
                json={
                    "mode": "oauth2_token",
                    "oauth2_access_token": "direct-oa2-tok",
                    "oauth2_refresh_token": "direct-oa2-ref",
                    "verify": True,
                },
            )
            assert r1.status_code == 200
            d1 = r1.json()
            assert d1["connected"] is True
            assert d1["auth_mode"] == "oauth2"
            assert d1["stored_in_db"] is True
            assert d1["username"] == "oa2_direct"
            assert "direct-oa2-tok" not in json.dumps(d1)

            # Switch to OAuth 1.0a -> clears stale OAuth 2.0 so OAuth 1.0a is active immediately
            r2 = client.post(
                "/api/x/credentials",
                json={
                    "mode": "oauth1",
                    "api_key": "sw-k",  # pragma: allowlist secret
                    "api_secret": "sw-s",  # pragma: allowlist secret
                    "access_token": "sw-t",
                    "access_token_secret": "sw-ts",  # pragma: allowlist secret
                    "verify": True,
                },
            )
            assert r2.status_code == 200
            d2 = r2.json()
            assert d2["connected"] is True
            assert d2["auth_mode"] == "oauth1"
            assert d2["oauth1_configured"] is True
            assert d2["stored_in_db"] is True
            assert d2["username"] == "oa1_switched"
            assert mgr._x_token_store.load() is None
            assert mgr._x_token_store.load_oauth1() is not None
            assert len(builder_calls) == 2

    @pytest.mark.asyncio
    async def test_live_publish_works_with_stored_oauth1_credentials(
        self,
        tmp_path: Path,
    ) -> None:
        seen_auth: list[str] = []

        def _handler(request: httpx.Request) -> httpx.Response:
            seen_auth.append(request.headers.get("Authorization", ""))
            if str(request.url) == X_USERS_ME_URL:
                return httpx.Response(
                    200,
                    json={"data": {"id": "77", "username": "oa1_publisher", "name": "OA1 Pub"}},
                )
            if str(request.url) == X_TWEETS_URL:
                return httpx.Response(201, json={"data": {"id": "9901"}})
            raise AssertionError(f"Unexpected URL: {request.url}")

        async with httpx.AsyncClient(transport=httpx.MockTransport(_handler)) as x_client:
            mgr = _make_manager(tmp_path, x_http_client=x_client)
            await mgr.startup()
            try:
                status = await mgr.save_x_credentials(
                    XSaveCredentialsRequest(
                        mode="oauth1",
                        api_key="pub-k",  # pragma: allowlist secret
                        api_secret="pub-s",  # noqa: S106  # pragma: allowlist secret
                        access_token="pub-t",  # noqa: S106
                        access_token_secret="pub-ts",  # noqa: S106  # pragma: allowlist secret
                        verify=True,
                    )
                )
                assert status.connected is True
                assert status.auth_mode == "oauth1"
                assert status.stored_in_db is True

                now = utc_now_iso()
                camp = CampaignDetail(
                    thread_id="camp_oa1_live",
                    demand="Live publish using stored OAuth 1.0a keys",
                    mode="single",
                    status="approved",
                    human_approved=True,
                    created_at=now,
                    updated_at=now,
                    x_thread=XThreadDetail(posts=["Hello from direct OAuth 1.0a!"]),
                    draft_markdown="Hello from direct OAuth 1.0a!",
                    safety=SafetyDetail(passed=True, risk_score=0.01, recommended_action="approve"),
                )
                await mgr._persist_campaign(camp)

                from openxagent.web.schemas import PublishCampaignRequest

                result = await mgr.publish_campaign(
                    "camp_oa1_live",
                    PublishCampaignRequest(dry_run=False),
                )
                assert result.status == "published"
                assert result.publish_receipt is not None
                assert result.publish_receipt.url == "https://x.com/oa1_publisher/status/9901"
                assert len(seen_auth) == 2
                assert all(h.startswith("OAuth ") for h in seen_auth)
            finally:
                await mgr.shutdown()

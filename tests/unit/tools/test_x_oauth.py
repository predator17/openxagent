"""Unit tests for X OAuth 2.0 PKCE, RFC 5849 OAuth 1.0a signer, XTokenStore, and Settings."""

from __future__ import annotations

import base64
import hashlib
import json
import time
from typing import TYPE_CHECKING
from urllib.parse import parse_qs, urlparse

import httpx
import pytest

from pred17ator.settings import Settings
from pred17ator.tools.publishing.x_oauth import (
    DEFAULT_X_OAUTH2_SCOPES,
    DEFAULT_X_OAUTH2_SCOPES_NO_MEDIA,
    X_AUTHORIZE_URL,
    X_TOKEN_URL,
    X_TWITTER_AUTHORIZE_URL,
    X_USERS_ME_URL,
    XOAuth2TokenRecord,
    XOAuthConfigurationError,
    XOAuthError,
    XOAuthRefreshError,
    XTokenStore,
    _resolve_http_proxy,
    build_authorize_url,
    build_oauth1_header,
    build_x_http_client,
    exchange_code_for_tokens,
    format_x_http_error,
    generate_pkce_pair,
    has_x_write_credentials,
    refresh_oauth2_tokens,
    resolve_x_oauth2_redirect_uri,
    resolve_x_write_auth,
    validate_loopback_redirect_uri,
    verify_x_credentials,
)

if TYPE_CHECKING:
    from pathlib import Path

_ALL_X_ENV_VARS = (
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
def _clean_x_env(monkeypatch: pytest.MonkeyPatch) -> None:
    """Clear all X-related environment variables before every test."""
    for var in _ALL_X_ENV_VARS:
        monkeypatch.delenv(var, raising=False)


class TestXSettingsFields:
    """Verify typed X settings fields, repr redaction, and dynamic callback URI."""

    def test_x_secrets_excluded_from_repr_and_redirect_uri_derived(self) -> None:
        settings = Settings(
            _env_file=None,
            base_url="http://127.0.0.1:8000/",
            x_api_key="x-api-key-secret",  # pragma: allowlist secret
            x_api_secret="x-api-secret-val",  # noqa: S106  # pragma: allowlist secret
            x_access_token="x-acc-token-val",  # noqa: S106  # pragma: allowlist secret
            x_access_token_secret="x-acc-secret-val",  # noqa: S106  # pragma: allowlist secret
            x_oauth2_client_id="x-client-id-val",
            x_oauth2_client_secret="x-client-sec-val",  # noqa: S106  # pragma: allowlist secret
            x_oauth2_access_token="x-oa2-acc-val",  # noqa: S106  # pragma: allowlist secret
            x_oauth2_refresh_token="x-oa2-ref-val",  # noqa: S106  # pragma: allowlist secret
        )
        rendered = repr(settings)
        for secret in (
            "x-api-key-secret",
            "x-api-secret-val",
            "x-acc-token-val",
            "x-acc-secret-val",
            "x-client-id-val",
            "x-client-sec-val",
            "x-oa2-acc-val",
            "x-oa2-ref-val",
        ):
            assert secret not in rendered

        assert settings.x_oauth2_redirect_uri == ""
        assert (
            settings.resolved_x_oauth2_redirect_uri == "http://127.0.0.1:8000/api/x/oauth/callback"
        )
        assert settings.x_token_store_path == "x_tokens.sqlite"  # noqa: S105

        explicit = Settings(
            _env_file=None,
            x_oauth2_redirect_uri="https://studio.example.com/api/x/oauth/callback",
        )
        assert (
            explicit.resolved_x_oauth2_redirect_uri
            == "https://studio.example.com/api/x/oauth/callback"
        )
        assert (
            resolve_x_oauth2_redirect_uri(explicit)
            == "https://studio.example.com/api/x/oauth/callback"
        )


class TestOAuth1Signer:
    """RFC 5849 OAuth 1.0a HMAC-SHA1 Authorization header tests."""

    def test_rfc5849_canonical_twitter_test_vector(self) -> None:
        """Matches the official X/Twitter OAuth 1.0a HMAC-SHA1 signature specification."""
        header = build_oauth1_header(
            "POST",
            "https://api.twitter.com/1.1/statuses/update.json?include_entities=true",
            "xvz1evFS4wEEPTGEFPHBog",
            "kAcSOqF21Fu85e7zjz7ZN2U4ZRhfV3WpwPAoE3Z7kBw",  # pragma: allowlist secret
            "370773112-GmHxMAgYyLbNEtIKZeRNFsMKPR9EyMZeS9weJAEb",  # pragma: allowlist secret
            "LswwdoUaIvS8ltyTt5jkRh4J50vUPVVHtR2YPi5kE",  # pragma: allowlist secret
            body_params={"status": "Hello Ladies + Gentlemen, a signed OAuth request!"},
            nonce="kYjzVBB8Y0ZFabxSWbWovY3uYSQ2pTgmZeNu2VS4cg",  # pragma: allowlist secret
            timestamp="1318622958",
        )
        assert header.startswith("OAuth ")
        # Expected signature from Twitter OAuth 1.0a reference doc:
        # hCtSmYh+iHYCEqBWrE7C7hYmtUk= -> percent-encoded: hCtSmYh%2BiHYCEqBWrE7C7hYmtUk%3D
        assert 'oauth_signature="hCtSmYh%2BiHYCEqBWrE7C7hYmtUk%3D"' in header
        assert 'oauth_consumer_key="xvz1evFS4wEEPTGEFPHBog"' in header
        assert 'oauth_signature_method="HMAC-SHA1"' in header
        assert 'oauth_version="1.0"' in header

    def test_query_params_and_multipart_exclusion(self) -> None:
        """Query params affect signature; omitting body_params excludes multipart/JSON bodies."""
        h_url_query = build_oauth1_header(
            "GET",
            "https://api.x.com:443/2/media/upload?command=STATUS&media_id=123",
            "ck",
            "cs",
            "at",
            "ats",
            nonce="fixed-nonce",
            timestamp="1700000000",
        )
        h_explicit_query = build_oauth1_header(
            "GET",
            "https://API.X.COM/2/media/upload",
            "ck",
            "cs",
            "at",
            "ats",
            query_params={"media_id": "123", "command": "STATUS"},
            nonce="fixed-nonce",
            timestamp="1700000000",
        )
        # Default port 443 and uppercase host normalize identically to plain https://api.x.com
        assert h_url_query == h_explicit_query

        # Non-default port changes signature
        h_custom_port = build_oauth1_header(
            "GET",
            "https://api.x.com:8443/2/media/upload",
            "ck",
            "cs",
            "at",
            "ats",
            query_params={"media_id": "123", "command": "STATUS"},
            nonce="fixed-nonce",
            timestamp="1700000000",
        )
        assert h_custom_port != h_url_query


class TestXTokenStore:
    """Durable SQLite OAuth 2.0 token store."""

    def test_lazy_load_does_not_create_file_and_roundtrip_persists(self, tmp_path: Path) -> None:
        db_file = tmp_path / "nested" / "x_tokens.sqlite"
        store = XTokenStore(db_file)

        assert store.load() is None
        assert not db_file.exists()
        assert store.clear() is False

        saved = store.save(
            XOAuth2TokenRecord(
                access_token="tok-abc-123",  # noqa: S106
                refresh_token="ref-xyz-999",  # noqa: S106
                expires_at=1_900_000_000.0,
                scope=DEFAULT_X_OAUTH2_SCOPES,
                user_id="42",
                username="pred17_bot",
                name="Pred17 Studio",
            )
        )
        assert db_file.is_file()
        assert "tok-abc-123" not in repr(saved)
        assert "ref-xyz-999" not in repr(saved)

        loaded = store.load()
        assert loaded is not None
        assert loaded.access_token == "tok-abc-123"  # noqa: S105
        assert loaded.refresh_token == "ref-xyz-999"  # noqa: S105
        assert loaded.user_id == "42"
        assert loaded.username == "pred17_bot"
        assert loaded.name == "Pred17 Studio"

        # Single-row upsert overwrites cleanly
        store.save(access_token="tok-new-456", refresh_token="ref-new", user_id="99")  # noqa: S106
        reloaded = store.load()
        assert reloaded is not None
        assert reloaded.access_token == "tok-new-456"  # noqa: S105
        assert reloaded.user_id == "99"

        assert store.clear() is True
        assert store.load() is None
        assert store.clear() is False

    def test_memory_store_and_blank_token_validation(self) -> None:
        store = XTokenStore(":memory:")
        try:
            assert store.load() is None
            with pytest.raises(ValueError, match="non-empty"):
                store.save(access_token="   ")  # noqa: S106
            store.save(access_token="mem-tok", username="alice")  # noqa: S106
            rec = store.load()
            assert rec is not None
            assert rec.username == "alice"
            assert store.clear() is True
            assert store.load() is None
        finally:
            store.close()


class TestPKCEAndTokenExchange:
    """OAuth 2.0 PKCE S256 generation, authorize URL, code exchange, and refresh."""

    def test_pkce_pair_and_authorize_url(self) -> None:
        verifier, challenge = generate_pkce_pair()
        assert 43 <= len(verifier) <= 128
        expected = (
            base64.urlsafe_b64encode(hashlib.sha256(verifier.encode("ascii")).digest())
            .rstrip(b"=")
            .decode("ascii")
        )
        assert challenge == expected
        assert "=" not in challenge

        url = build_authorize_url(
            client_id="cid-123",
            redirect_uri="http://localhost:8000/api/x/oauth/callback",
            state="st-abc",
            code_challenge=challenge,
        )
        assert url.startswith(f"{X_AUTHORIZE_URL}?")
        qs = parse_qs(urlparse(url).query)
        assert qs["response_type"] == ["code"]
        assert qs["client_id"] == ["cid-123"]
        assert qs["redirect_uri"] == ["http://localhost:8000/api/x/oauth/callback"]
        assert qs["state"] == ["st-abc"]
        assert qs["code_challenge"] == [challenge]
        assert qs["code_challenge_method"] == ["S256"]
        assert qs["scope"] == [DEFAULT_X_OAUTH2_SCOPES]

    @pytest.mark.asyncio
    async def test_exchange_public_and_confidential_and_refresh(self) -> None:
        seen: list[tuple[str, dict[str, str], str]] = []

        def _handler(request: httpx.Request) -> httpx.Response:
            assert str(request.url) == X_TOKEN_URL
            body = request.content.decode("utf-8")
            seen.append((request.method, dict(request.headers), body))
            if "grant_type=authorization_code" in body:
                return httpx.Response(
                    200,
                    json={
                        "token_type": "bearer",
                        "expires_in": 7200,
                        "access_token": "acc-1",
                        "refresh_token": "ref-1",
                        "scope": DEFAULT_X_OAUTH2_SCOPES,
                    },
                )
            if "grant_type=refresh_token" in body:
                return httpx.Response(
                    200,
                    json={
                        "token_type": "bearer",
                        "expires_in": 7200,
                        "access_token": "acc-2",
                        "scope": DEFAULT_X_OAUTH2_SCOPES,
                    },
                )
            return httpx.Response(400, json={"error_description": "bad grant"})

        async with httpx.AsyncClient(transport=httpx.MockTransport(_handler)) as client:
            # Public PKCE client (no secret -> client_id in form, no Basic header)
            rec = await exchange_code_for_tokens(
                code="code-1",
                code_verifier="ver-1",
                redirect_uri="http://localhost:8000/api/x/oauth/callback",
                client_id="pub-client",
                http_client=client,
            )
            assert rec.access_token == "acc-1"  # noqa: S105
            assert rec.refresh_token == "ref-1"  # noqa: S105
            assert rec.expires_at > time.time()
            assert "authorization" not in {k.lower() for k in seen[0][1]}
            assert "client_id=pub-client" in seen[0][2]

            # Confidential PKCE client sends Basic auth; refresh keeps fallback refresh_token
            refreshed = await refresh_oauth2_tokens(
                refresh_token="ref-1",  # noqa: S106
                client_id="conf-id",
                client_secret="conf-sec",  # noqa: S106  # pragma: allowlist secret
                http_client=client,
            )
            assert refreshed.access_token == "acc-2"  # noqa: S105
            assert refreshed.refresh_token == "ref-1"  # noqa: S105
            auth_hdr = seen[1][1].get("authorization") or seen[1][1].get("Authorization", "")
            expected_basic = base64.b64encode(b"conf-id:conf-sec").decode("ascii")
            assert auth_hdr == f"Basic {expected_basic}"

    @pytest.mark.asyncio
    async def test_exchange_error_handling(self) -> None:
        def _err_handler(_req: httpx.Request) -> httpx.Response:
            return httpx.Response(401, json={"error_description": "Invalid code verifier"})

        async with httpx.AsyncClient(transport=httpx.MockTransport(_err_handler)) as client:
            with pytest.raises(XOAuthError, match="HTTP 401"):
                await exchange_code_for_tokens(
                    code="bad",
                    code_verifier="v",
                    redirect_uri="http://localhost:8000/api/x/oauth/callback",
                    client_id="cid",
                    http_client=client,
                )


class TestCredentialResolutionAndVerify:
    """Priority order, auto-refresh within 120s, never-bearer rule, and /2/users/me verify."""

    @pytest.mark.asyncio
    async def test_never_falls_back_to_app_only_bearer_token(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setenv("PRED17_X_BEARER_TOKEN", "app-only-bearer-xyz")
        assert has_x_write_credentials() is False
        auth = await resolve_x_write_auth()
        assert auth is None

    @pytest.mark.asyncio
    async def test_oauth2_store_priority_and_auto_refresh_within_120s(
        self,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        # Configure both OAuth 1.0a and OAuth 2.0 client -> OAuth 2.0 store MUST win!
        monkeypatch.setenv("PRED17_X_API_KEY", "ak")
        monkeypatch.setenv("PRED17_X_API_SECRET", "as")
        monkeypatch.setenv("PRED17_X_ACCESS_TOKEN", "at")
        monkeypatch.setenv("PRED17_X_ACCESS_TOKEN_SECRET", "ats")
        monkeypatch.setenv("PRED17_X_OAUTH2_CLIENT_ID", "cid-refresh")

        store = XTokenStore(tmp_path / "x_tokens.sqlite")
        now = time.time()
        store.save(
            XOAuth2TokenRecord(
                access_token="expiring-tok",  # noqa: S106
                refresh_token="ref-old",  # noqa: S106
                expires_at=now + 60.0,  # Within 120s window -> triggers refresh!
                user_id="77",
                username="builder_x",
                name="Builder X",
            )
        )

        def _handler(request: httpx.Request) -> httpx.Response:
            assert str(request.url) == X_TOKEN_URL
            return httpx.Response(
                200,
                json={
                    "access_token": "fresh-tok-999",
                    "refresh_token": "ref-rotated",
                    "expires_in": 7200,
                    "scope": DEFAULT_X_OAUTH2_SCOPES,
                },
            )

        async with httpx.AsyncClient(transport=httpx.MockTransport(_handler)) as client:
            auth = await resolve_x_write_auth(token_store=store, http_client=client, now=now)

        assert auth is not None
        assert auth.mode == "oauth2"
        assert auth.oauth2_access_token == "fresh-tok-999"  # noqa: S105
        assert auth.username == "builder_x"
        # Persisted back to SQLite!
        reloaded = store.load()
        assert reloaded is not None
        assert reloaded.access_token == "fresh-tok-999"  # noqa: S105
        assert reloaded.refresh_token == "ref-rotated"  # noqa: S105
        assert reloaded.username == "builder_x"

    @pytest.mark.asyncio
    async def test_expired_token_refresh_failure_raises_refresh_error(
        self,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        monkeypatch.setenv("PRED17_X_OAUTH2_CLIENT_ID", "cid-fail")
        store = XTokenStore(tmp_path / "x_tokens.sqlite")
        now = time.time()
        store.save(
            XOAuth2TokenRecord(
                access_token="dead-tok",  # noqa: S106
                refresh_token="revoked-ref",  # noqa: S106
                expires_at=now - 10.0,  # Strictly expired
            )
        )

        def _fail_handler(_req: httpx.Request) -> httpx.Response:
            return httpx.Response(401, json={"error_description": "refresh revoked"})

        async with httpx.AsyncClient(transport=httpx.MockTransport(_fail_handler)) as client:
            with pytest.raises(XOAuthRefreshError, match="expired and refresh failed"):
                await resolve_x_write_auth(token_store=store, http_client=client, now=now)

    @pytest.mark.asyncio
    async def test_unprefixed_oauth1_fallback(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setenv("X_API_KEY", "uk")
        monkeypatch.setenv("X_API_SECRET", "us")
        monkeypatch.setenv("X_ACCESS_TOKEN", "ut")
        monkeypatch.setenv("X_ACCESS_TOKEN_SECRET", "uts")

        auth = await resolve_x_write_auth()
        assert auth is not None
        assert auth.mode == "oauth1"
        assert auth.api_key == "uk"  # pragma: allowlist secret
        assert has_x_write_credentials() is True

    @pytest.mark.asyncio
    async def test_verify_x_credentials_oauth2_and_oauth1_and_errors(
        self,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        # 1. No credentials -> ok=False, mode="none"
        none_res = await verify_x_credentials()
        ok, mode, uid, uname, name, err = none_res
        assert ok is False
        assert mode == "none"
        assert uid is None and uname is None and name is None
        assert err is not None and "OAuth 2.0" in err

        # 2. OAuth 2.0 store -> GET /2/users/me enriches stored record
        store = XTokenStore(tmp_path / "verify_tokens.sqlite")
        store.save(access_token="live-oa2-tok")  # noqa: S106

        def _ok_handler(request: httpx.Request) -> httpx.Response:
            assert str(request.url) == X_USERS_ME_URL
            auth_h = request.headers.get("Authorization", "")
            assert auth_h == "Bearer live-oa2-tok" or auth_h.startswith("OAuth ")
            return httpx.Response(
                200,
                json={"data": {"id": "12345", "username": "studio_user", "name": "Studio User"}},
            )

        async with httpx.AsyncClient(transport=httpx.MockTransport(_ok_handler)) as client:
            res = await verify_x_credentials(token_store=store, http_client=client)
        assert res == (True, "oauth2", "12345", "studio_user", "Studio User", None)
        stored = store.load()
        assert stored is not None and stored.username == "studio_user"

        # 3. OAuth 1.0a -> sends OAuth header
        store.clear()
        monkeypatch.setenv("PRED17_X_API_KEY", "ak")
        monkeypatch.setenv("PRED17_X_API_SECRET", "as")
        monkeypatch.setenv("PRED17_X_ACCESS_TOKEN", "at")
        monkeypatch.setenv("PRED17_X_ACCESS_TOKEN_SECRET", "ats")
        async with httpx.AsyncClient(transport=httpx.MockTransport(_ok_handler)) as client:
            res1 = await verify_x_credentials(token_store=store, http_client=client)
        assert res1 == (True, "oauth1", "12345", "studio_user", "Studio User", None)

        # 4. HTTP 402 Pay-Per-Use credits error
        def _credits_handler(_req: httpx.Request) -> httpx.Response:
            return httpx.Response(
                402,
                content=json.dumps({"detail": "Credits depleted"}).encode("utf-8"),
            )

        async with httpx.AsyncClient(transport=httpx.MockTransport(_credits_handler)) as client:
            res402 = await verify_x_credentials(token_store=store, http_client=client)
        assert res402.ok is False
        assert res402.auth_mode == "oauth1"
        assert res402.error is not None and "Pay-Per-Use credits" in res402.error

    def test_format_x_http_error_messages(self) -> None:
        assert "401" in format_x_http_error(401, '{"title": "Unauthorized"}')
        assert "Pay-Per-Use" in format_x_http_error(402, '{"detail": "No credits"}')
        assert "tweet.write" in format_x_http_error(403, '{"detail": "Forbidden"}')
        assert "rate limit" in format_x_http_error(429, '{"detail": "Too Many Requests"}')


class TestProxyWiringAndLoopbackValidation:
    """Proxy resolution, httpx client builder, auth_host toggle, and loopback URI guard."""

    @pytest.mark.asyncio
    async def test_resolve_http_proxy_priority_and_client_wiring(
        self,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        assert _resolve_http_proxy() is None
        client_no_proxy = build_x_http_client(timeout=12.0)
        try:
            assert client_no_proxy._mounts == {}
        finally:
            await client_no_proxy.aclose()

        # Verify precedence across proxy env vars with whitespace trimming.
        monkeypatch.setenv("http_proxy", "  http://127.0.0.1:1080  ")
        assert _resolve_http_proxy() == "http://127.0.0.1:1080"
        monkeypatch.setenv("https_proxy", "http://127.0.0.1:2080")
        assert _resolve_http_proxy() == "http://127.0.0.1:2080"
        monkeypatch.setenv("HTTP_PROXY", "http://127.0.0.1:3080")
        assert _resolve_http_proxy() == "http://127.0.0.1:3080"
        monkeypatch.setenv("HTTPS_PROXY", "  http://127.0.0.1:7890  ")
        assert _resolve_http_proxy() == "http://127.0.0.1:7890"

        client_with_proxy = build_x_http_client(timeout=15.0)
        try:
            assert len(client_with_proxy._mounts) == 1
            transport = next(iter(client_with_proxy._mounts.values()))
            proxy_url = getattr(getattr(transport, "_pool", None), "_proxy_url", None)
            assert proxy_url is not None
            assert bytes(proxy_url.host) == b"127.0.0.1"
            assert proxy_url.port == 7890
        finally:
            await client_with_proxy.aclose()

        # Whitespace-only higher-priority var falls through cleanly
        monkeypatch.setenv("HTTPS_PROXY", "   ")
        assert _resolve_http_proxy() == "http://127.0.0.1:3080"

    @pytest.mark.asyncio
    async def test_token_exchange_and_verify_use_build_x_http_client_when_uninjected(
        self,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        calls: list[float] = []

        def _handler(request: httpx.Request) -> httpx.Response:
            if str(request.url) == X_TOKEN_URL:
                return httpx.Response(
                    200,
                    json={"access_token": "proxied-tok", "expires_in": 3600},
                )
            if str(request.url) == X_USERS_ME_URL:
                return httpx.Response(
                    200,
                    json={"data": {"id": "9", "username": "proxied_user", "name": "Proxied"}},
                )
            raise AssertionError(f"Unexpected URL: {request.url}")

        def _fake_builder(timeout: float = 30.0) -> httpx.AsyncClient:
            calls.append(timeout)
            return httpx.AsyncClient(transport=httpx.MockTransport(_handler), timeout=timeout)

        monkeypatch.setattr(
            "pred17ator.tools.publishing.x_oauth.build_x_http_client", _fake_builder
        )

        rec = await exchange_code_for_tokens(
            code="c1",
            code_verifier="v1",
            redirect_uri="http://lvh.me:8000/api/x/oauth/callback",
            client_id="cid-1",
        )
        assert rec.access_token == "proxied-tok"  # noqa: S105

        res = await verify_x_credentials(oauth2_access_token="proxied-tok")  # noqa: S106
        assert res.ok is True
        assert res.username == "proxied_user"
        assert len(calls) == 2

    @pytest.mark.asyncio
    async def test_x_publisher_uses_build_x_http_client_when_uninjected(
        self,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        from pred17ator.models.publisher import PublishRequest
        from pred17ator.models.safety import SafetyOutput
        from pred17ator.models.tools import PublisherInput
        from pred17ator.models.writer import WriterOutput, XThreadAdaptation
        from pred17ator.tools.idempotency import reset_ledger
        from pred17ator.tools.publishing.x import X_TWEETS_URL, XPublisher

        reset_ledger()
        calls: list[float] = []

        def _tweet_handler(request: httpx.Request) -> httpx.Response:
            assert str(request.url) == X_TWEETS_URL
            return httpx.Response(201, json={"data": {"id": "7771"}})

        def _fake_builder(timeout: float = 60.0) -> httpx.AsyncClient:
            calls.append(timeout)
            return httpx.AsyncClient(transport=httpx.MockTransport(_tweet_handler), timeout=timeout)

        monkeypatch.setattr("pred17ator.tools.publishing.x.build_x_http_client", _fake_builder)
        try:
            pub = XPublisher(oauth2_access_token="proxied-pub-tok")  # noqa: S106
            req = PublishRequest(
                platform="x",
                draft=WriterOutput(
                    draft_markdown="Proxied publish test",
                    x_thread=XThreadAdaptation(thread_posts=["Proxied publish test"]),
                    confidence_score=0.95,
                ),
                safety=SafetyOutput(passed=True, risk_score=0.01, recommended_action="approve"),
                idempotency_key="x:proxy:0",
                dry_run=False,
            )
            env = await pub(PublisherInput(request=req), idempotency_key="x:proxy:0")
            assert env.ok is True
            assert env.value is not None
            assert env.value.receipt.external_id == "7771"
            assert calls == [60.0]
        finally:
            reset_ledger()

    def test_build_authorize_url_supports_twitter_host_and_no_media_scope(self) -> None:
        assert "media.write" not in DEFAULT_X_OAUTH2_SCOPES_NO_MEDIA
        assert DEFAULT_X_OAUTH2_SCOPES_NO_MEDIA == (
            "tweet.read tweet.write users.read offline.access"
        )

        url = build_authorize_url(
            client_id="cid-123",
            redirect_uri="http://lvh.me:8000/api/x/oauth/callback",
            state="st-1",
            code_challenge="ch-1",
            scopes=DEFAULT_X_OAUTH2_SCOPES_NO_MEDIA,
            auth_host="twitter.com",
        )
        assert url.startswith(f"{X_TWITTER_AUTHORIZE_URL}?")
        qs = parse_qs(urlparse(url).query)
        assert qs["scope"] == [DEFAULT_X_OAUTH2_SCOPES_NO_MEDIA]
        assert qs["redirect_uri"] == ["http://lvh.me:8000/api/x/oauth/callback"]

        with pytest.raises(XOAuthConfigurationError, match="auth_host"):
            build_authorize_url(
                client_id="cid-123",
                redirect_uri="http://lvh.me:8000/api/x/oauth/callback",
                state="st-1",
                code_challenge="ch-1",
                auth_host="evil.com",  # type: ignore[arg-type]
            )

    def test_validate_loopback_redirect_uri_allows_safe_and_blocks_open_redirect(self) -> None:
        for valid in (
            "http://localhost:8000/api/x/oauth/callback",
            "http://127.0.0.1:8000/api/x/oauth/callback",
            "http://lvh.me:8000/api/x/oauth/callback",
            "http://localtest.me:8000/api/x/oauth/callback",
            "  http://lvh.me:5173/api/x/oauth/callback  ",
        ):
            assert validate_loopback_redirect_uri(valid) == valid.strip()

        # Exact match with configured URI is allowed even over https custom domain
        custom = "https://studio.example.com/api/x/oauth/callback"
        assert validate_loopback_redirect_uri(custom, allowed_configured=custom) == custom

        # Reject all open-redirect, scheme, path, userinfo, query, and malformed URIs
        for invalid in (
            "",
            "   ",
            "https://studio.example.com/api/x/oauth/callback",
            "https://localhost:8000/api/x/oauth/callback",
            "http://evil.com/api/x/oauth/callback",
            "http://localhost.evil.com/api/x/oauth/callback",
            "http://lvh.me:8000/api/x/oauth/callback/",
            "http://lvh.me:8000/other/path",
            "http://lvh.me:8000/api/x/oauth/callback?next=https://evil.com",
            "http://lvh.me:8000/api/x/oauth/callback#frag",
            "http://user@localhost:8000/api/x/oauth/callback",
            "http://localhost:notaport/api/x/oauth/callback",
            r"http://localhost:8000\@evil.com/api/x/oauth/callback",
            "javascript:alert(1)",
        ):
            with pytest.raises(XOAuthConfigurationError):
                validate_loopback_redirect_uri(
                    invalid,
                    allowed_configured="http://localhost:8000/api/x/oauth/callback",
                )

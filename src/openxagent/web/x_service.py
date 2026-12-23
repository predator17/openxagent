"""X (Twitter) account OAuth 2.0 PKCE & OAuth 1.0a connection service for Studio."""

from __future__ import annotations

import os
import secrets
import time
from typing import TYPE_CHECKING

import structlog

from openxagent.tools.publishing.x_oauth import (
    DEFAULT_X_OAUTH2_SCOPES,
    DEFAULT_X_OAUTH2_SCOPES_NO_MEDIA,
    XOAuth2TokenRecord,
    XOAuthConfigurationError,
    XTokenStore,
    _resolve_http_proxy,
    build_authorize_url,
    exchange_code_for_tokens,
    generate_pkce_pair,
    get_oauth2_client_credentials,
    missing_oauth1_env_vars,
    resolve_x_oauth2_redirect_uri,
    validate_loopback_redirect_uri,
    verify_x_credentials,
)
from openxagent.web.schemas import (
    XAuthHost,
    XAuthMode,
    XConnectionStatusResponse,
    XOAuthDisconnectResponse,
    XOAuthStartResponse,
    XSaveCredentialsRequest,
    XVerifyResponse,
)

if TYPE_CHECKING:
    import httpx

logger = structlog.get_logger(__name__)

_X_OAUTH_STATE_TTL_S = 600.0
_X_OAUTH_MAX_PENDING = 64
_DEFAULT_X_CALLBACK_PRESETS: tuple[str, ...] = (
    "http://127.0.0.1:8000/api/x/oauth/callback",
    "http://localhost:8000/api/x/oauth/callback",
)


def _build_x_callback_presets(configured_callback_url: str) -> list[str]:
    """Return deduplicated OAuth callback presets starting with *configured_callback_url*."""
    presets: list[str] = []
    for candidate in (configured_callback_url, *_DEFAULT_X_CALLBACK_PRESETS):
        cleaned = candidate.strip()
        if cleaned and cleaned not in presets:
            presets.append(cleaned)
    return presets


class XAccountService:
    """Manages X OAuth 2.0 PKCE state, OAuth 1.0a credential persistence, and verification."""

    def __init__(
        self,
        *,
        token_store: XTokenStore,
        http_client: httpx.AsyncClient | None = None,
    ) -> None:
        """Initialise the X account service with an ``XTokenStore`` and optional HTTP client."""
        self.token_store = token_store
        self.http_client = http_client
        self.pending_oauth: dict[str, tuple[str, str, float]] = {}
        self.verified_profile: tuple[XAuthMode, str | None, str | None, str | None] | None = None

    def close(self) -> None:
        """Clear pending OAuth states and close the token store."""
        self.pending_oauth.clear()
        self.token_store.close()

    def _prune_pending(self) -> None:
        """Drop expired OAuth 2.0 PKCE pending states."""
        now = time.monotonic()
        expired = [
            st
            for st, (_v, _r, created) in self.pending_oauth.items()
            if (now - created) > _X_OAUTH_STATE_TTL_S
        ]
        for st in expired:
            self.pending_oauth.pop(st, None)

    def get_status(self) -> XConnectionStatusResponse:
        """Return current X User-Context publishing readiness and OAuth setup metadata."""
        client_id, _ = get_oauth2_client_credentials()
        oauth2_client_configured = bool(client_id)
        missing_oauth1 = missing_oauth1_env_vars()
        env_oauth1_configured = not missing_oauth1
        callback_url = resolve_x_oauth2_redirect_uri()

        stored_oauth2 = self.token_store.load()
        stored_oauth1 = self.token_store.load_oauth1()
        has_stored_oauth2 = stored_oauth2 is not None and bool(stored_oauth2.access_token.strip())
        has_stored_oauth1 = stored_oauth1 is not None and stored_oauth1.is_complete
        oauth1_configured = has_stored_oauth1 or env_oauth1_configured
        stored_in_db = has_stored_oauth2 or has_stored_oauth1

        env_oauth2 = (
            os.getenv("OPENXAGENT_X_OAUTH2_ACCESS_TOKEN")
            or os.getenv("PRED17_X_OAUTH2_ACCESS_TOKEN")
            or os.getenv("X_OAUTH2_ACCESS_TOKEN")
            or ""
        ).strip()

        connected = False
        auth_mode: XAuthMode = "none"
        username: str | None = None
        name: str | None = None
        user_id: str | None = None

        if has_stored_oauth2 and stored_oauth2 is not None:
            connected = True
            auth_mode = "oauth2"
            username = stored_oauth2.username
            name = stored_oauth2.name
            user_id = stored_oauth2.user_id
        elif env_oauth2:
            connected = True
            auth_mode = "oauth2"
            if self.verified_profile and self.verified_profile[0] == "oauth2":
                _, user_id, username, name = self.verified_profile
        elif has_stored_oauth1 and stored_oauth1 is not None:
            connected = True
            auth_mode = "oauth1"
            username = stored_oauth1.username
            name = stored_oauth1.name
            user_id = stored_oauth1.user_id
            if not username and self.verified_profile and self.verified_profile[0] == "oauth1":
                _, user_id, username, name = self.verified_profile
        elif env_oauth1_configured:
            connected = True
            auth_mode = "oauth1"
            if self.verified_profile and self.verified_profile[0] == "oauth1":
                _, user_id, username, name = self.verified_profile

        missing_vars: list[str] = []
        if not oauth2_client_configured:
            missing_vars.append("OPENXAGENT_X_OAUTH2_CLIENT_ID")
        if not has_stored_oauth1:
            missing_vars.extend(missing_oauth1)

        return XConnectionStatusResponse(
            connected=connected,
            auth_mode=auth_mode,
            username=username,
            name=name,
            user_id=user_id,
            oauth2_client_configured=oauth2_client_configured,
            oauth1_configured=oauth1_configured,
            stored_in_db=stored_in_db,
            callback_url=callback_url,
            missing_env_vars=missing_vars,
            proxy_active=_resolve_http_proxy() is not None,
            callback_presets=_build_x_callback_presets(callback_url),
        )

    async def save_credentials(self, req: XSaveCredentialsRequest) -> XConnectionStatusResponse:
        """Validate, optionally live-verify, and persist X credentials in ``x_tokens.sqlite``."""
        if req.mode == "oauth1":
            await self._save_oauth1(req)
        else:
            await self._save_oauth2_token(req)
        return self.get_status()

    async def _save_oauth1(self, req: XSaveCredentialsRequest) -> None:
        """Validate, live-verify, and store OAuth 1.0a 4-key User-Context credentials."""
        api_key = req.api_key.strip()
        api_secret = req.api_secret.strip()
        access_token = req.access_token.strip()
        access_token_secret = req.access_token_secret.strip()
        missing_fields = [
            field_name
            for field_name, val in (
                ("api_key", api_key),
                ("api_secret", api_secret),
                ("access_token", access_token),
                ("access_token_secret", access_token_secret),
            )
            if not val
        ]
        if missing_fields:
            msg = f"Missing required OAuth 1.0a credential field(s): {', '.join(missing_fields)}."
            raise XOAuthConfigurationError(msg)

        user_id: str | None = None
        username: str | None = None
        name: str | None = None
        if req.verify:
            verified = await verify_x_credentials(
                api_key=api_key,
                api_secret=api_secret,
                access_token=access_token,
                access_token_secret=access_token_secret,
                http_client=self.http_client,
            )
            if not verified.ok:
                err_msg = verified.error or "X OAuth 1.0a credential verification failed."
                logger.warning("x_credentials_verify_failed", mode="oauth1", error=err_msg)
                raise XOAuthConfigurationError(err_msg)
            user_id, username, name = verified.user_id, verified.username, verified.name

        self.token_store.clear_oauth2()
        saved = self.token_store.save_oauth1(
            api_key=api_key,
            api_secret=api_secret,
            access_token=access_token,
            access_token_secret=access_token_secret,
            user_id=user_id,
            username=username,
            name=name,
        )
        self.verified_profile = (
            ("oauth1", saved.user_id, saved.username, saved.name) if req.verify else None
        )
        logger.info(
            "x_credentials_saved",
            mode="oauth1",
            username=saved.username,
            verified=req.verify,
        )

    async def _save_oauth2_token(self, req: XSaveCredentialsRequest) -> None:
        """Validate, live-verify, and store a direct OAuth 2.0 User-Context access token."""
        oauth2_access = req.oauth2_access_token.strip()
        oauth2_refresh = req.oauth2_refresh_token.strip()
        if not oauth2_access:
            msg = "Missing required OAuth 2.0 credential field: oauth2_access_token."
            raise XOAuthConfigurationError(msg)

        user_id: str | None = None
        username: str | None = None
        name: str | None = None
        if req.verify:
            verified = await verify_x_credentials(
                oauth2_access_token=oauth2_access,
                http_client=self.http_client,
            )
            if not verified.ok:
                err_msg = verified.error or "X OAuth 2.0 token verification failed."
                logger.warning("x_credentials_verify_failed", mode="oauth2_token", error=err_msg)
                raise XOAuthConfigurationError(err_msg)
            user_id, username, name = verified.user_id, verified.username, verified.name

        self.token_store.clear_oauth1()
        saved = self.token_store.save(
            access_token=oauth2_access,
            refresh_token=oauth2_refresh,
            user_id=user_id,
            username=username,
            name=name,
        )
        self.verified_profile = (
            ("oauth2", saved.user_id, saved.username, saved.name) if req.verify else None
        )
        logger.info(
            "x_credentials_saved",
            mode="oauth2_token",
            username=saved.username,
            verified=req.verify,
        )

    async def verify_connection(self) -> XVerifyResponse:
        """Verify live X User-Context credentials against ``GET /2/users/me``."""
        res = await verify_x_credentials(
            token_store=self.token_store,
            http_client=self.http_client,
        )
        if res.ok:
            self.verified_profile = (res.auth_mode, res.user_id, res.username, res.name)
        return XVerifyResponse(
            ok=res.ok,
            auth_mode=res.auth_mode,
            username=res.username,
            name=res.name,
            user_id=res.user_id,
            error=res.error,
        )

    def start_oauth(
        self,
        *,
        redirect_uri: str | None = None,
        include_media_scope: bool = True,
        auth_host: XAuthHost = "x.com",
    ) -> XOAuthStartResponse:
        """Start an X OAuth 2.0 PKCE browser authorization flow."""
        client_id, _ = get_oauth2_client_credentials()
        if not client_id:
            msg = (
                "X OAuth 2.0 is not configured: set OPENXAGENT_X_OAUTH2_CLIENT_ID in .env "
                "and register the callback URL in the X Developer Portal."
            )
            raise XOAuthConfigurationError(msg)

        configured_redirect = resolve_x_oauth2_redirect_uri()
        resolved_redirect = (
            validate_loopback_redirect_uri(redirect_uri, allowed_configured=configured_redirect)
            if redirect_uri is not None and redirect_uri.strip()
            else configured_redirect
        )
        scopes = (
            DEFAULT_X_OAUTH2_SCOPES if include_media_scope else DEFAULT_X_OAUTH2_SCOPES_NO_MEDIA
        )

        self._prune_pending()
        if len(self.pending_oauth) >= _X_OAUTH_MAX_PENDING:
            oldest = next(iter(self.pending_oauth))
            self.pending_oauth.pop(oldest, None)

        code_verifier, code_challenge = generate_pkce_pair()
        state = secrets.token_urlsafe(24)
        self.pending_oauth[state] = (code_verifier, resolved_redirect, time.monotonic())
        authorize_url = build_authorize_url(
            client_id=client_id,
            redirect_uri=resolved_redirect,
            state=state,
            code_challenge=code_challenge,
            scopes=scopes,
            auth_host=auth_host,
        )
        logger.info(
            "x_oauth_start",
            redirect_uri=resolved_redirect,
            include_media_scope=include_media_scope,
            auth_host=auth_host,
            proxy_active=_resolve_http_proxy() is not None,
        )
        return XOAuthStartResponse(
            authorize_url=authorize_url,
            state=state,
            redirect_uri=resolved_redirect,
            scopes=scopes,
        )

    async def complete_oauth_callback(self, *, code: str, state: str) -> XOAuth2TokenRecord:
        """Exchange PKCE code, fetch ``@username``, and persist OAuth 2.0 tokens."""
        self._prune_pending()
        pending = self.pending_oauth.pop(state, None)
        if pending is None:
            msg = "Invalid or expired OAuth state parameter. Please click 'Connect with X' again."
            logger.warning("x_oauth_callback_failed", error=msg)
            raise XOAuthConfigurationError(msg)

        code_verifier, redirect_uri, _ = pending
        client_id, client_secret = get_oauth2_client_credentials()
        if not client_id:
            msg = "OPENXAGENT_X_OAUTH2_CLIENT_ID is not configured."
            logger.warning("x_oauth_callback_failed", error=msg)
            raise XOAuthConfigurationError(msg)

        try:
            record = await exchange_code_for_tokens(
                code=code,
                code_verifier=code_verifier,
                redirect_uri=redirect_uri,
                client_id=client_id,
                client_secret=client_secret,
                http_client=self.http_client,
            )
        except Exception as exc:
            logger.warning("x_oauth_callback_failed", error=str(exc))
            raise

        verified = await verify_x_credentials(
            oauth2_access_token=record.access_token,
            http_client=self.http_client,
        )
        enriched = XOAuth2TokenRecord(
            access_token=record.access_token,
            refresh_token=record.refresh_token,
            expires_at=record.expires_at,
            scope=record.scope,
            user_id=verified.user_id if verified.ok else None,
            username=verified.username if verified.ok else None,
            name=verified.name if verified.ok else None,
            updated_at=record.updated_at,
        )
        saved = self.token_store.save(enriched)
        if verified.ok:
            self.verified_profile = ("oauth2", saved.user_id, saved.username, saved.name)
        logger.info("x_oauth_connected", username=saved.username, scope=saved.scope)
        return saved

    def disconnect(self) -> XOAuthDisconnectResponse:
        """Clear stored X OAuth 2.0 and OAuth 1.0a User-Context credentials."""
        self.token_store.clear()
        self.verified_profile = None
        logger.info("x_credentials_disconnected")
        return XOAuthDisconnectResponse(disconnected=True)

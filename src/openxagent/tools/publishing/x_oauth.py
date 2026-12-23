"""X (Twitter) OAuth 2.0 PKCE, RFC 5849 OAuth 1.0a HMAC-SHA1 signer, and SQLite token store.

Pure-stdlib + ``httpx`` implementation (zero extra runtime dependencies; automatically
honors ``HTTPS_PROXY`` / ``HTTP_PROXY`` via ``httpx.AsyncClient``).

Credential resolution priority for live X write operations:
    1. Valid or auto-refreshable OAuth 2.0 User-Context token from ``XTokenStore``
       or ``OPENXAGENT_X_OAUTH2_ACCESS_TOKEN`` (legacy ``PRED17_X_OAUTH2_ACCESS_TOKEN``;
       auto-refreshes within 120s of expiry when ``refresh_token`` +
       ``OPENXAGENT_X_OAUTH2_CLIENT_ID`` are available).
    2. Stored OAuth 1.0a 4-key User-Context credentials from ``XTokenStore``
       (``x_oauth1_credentials`` table in ``x_tokens.sqlite``, chmod 0600).
    3. Env OAuth 1.0a 4-key User Context (``OPENXAGENT_X_API_KEY``,
       ``OPENXAGENT_X_API_SECRET``, ``OPENXAGENT_X_ACCESS_TOKEN``,
       ``OPENXAGENT_X_ACCESS_TOKEN_SECRET`` with legacy ``PRED17_X_*`` and
       unprefixed ``X_*`` fallbacks).

NEVER falls back to App-Only ``OPENXAGENT_X_BEARER_TOKEN`` for write operations.
"""

from __future__ import annotations

import asyncio
import base64
from contextlib import suppress
from dataclasses import dataclass
from datetime import UTC, datetime
import hashlib
import hmac
import json
import os
from pathlib import Path
import secrets
import sqlite3
import time
from typing import TYPE_CHECKING, Any, Literal, NamedTuple
from urllib.parse import parse_qsl, quote, urlencode, urlparse

import httpx
import structlog

from openxagent.settings import Settings, get_settings, resolve_data_path

if TYPE_CHECKING:
    from collections.abc import Mapping

logger = structlog.get_logger(__name__)

X_API_BASE_URL = "https://api.x.com"
X_AUTHORIZE_URL = "https://x.com/i/oauth2/authorize"
X_TWITTER_AUTHORIZE_URL = "https://twitter.com/i/oauth2/authorize"
X_TOKEN_URL = f"{X_API_BASE_URL}/2/oauth2/token"
X_USERS_ME_URL = f"{X_API_BASE_URL}/2/users/me"
DEFAULT_X_OAUTH2_SCOPES = "tweet.read tweet.write users.read media.write offline.access"
DEFAULT_X_OAUTH2_SCOPES_NO_MEDIA = "tweet.read tweet.write users.read offline.access"

_REFRESH_SKEW_SECONDS = 120.0
_DEFAULT_HTTP_TIMEOUT_S = 30.0
_DEFAULT_HTTP_PORT = 80
_DEFAULT_HTTPS_PORT = 443
_TOKEN_FILE_MODE = 0o600
_HTTP_OK_MIN = 200
_HTTP_OK_MAX = 299
_HTTP_UNAUTHORIZED = 401
_HTTP_PAYMENT_REQUIRED = 402
_HTTP_FORBIDDEN = 403
_HTTP_TOO_MANY_REQUESTS = 429

XAuthMode = Literal["oauth2", "oauth1", "none"]
XAuthHost = Literal["x.com", "twitter.com"]

_AUTHORIZE_URLS_BY_HOST: dict[str, str] = {
    "x.com": X_AUTHORIZE_URL,
    "twitter.com": X_TWITTER_AUTHORIZE_URL,
}
_ALLOWED_LOOPBACK_HOSTS: frozenset[str] = frozenset({"localhost", "127.0.0.1"})
_OAUTH_CALLBACK_PATH = "/api/x/oauth/callback"

_CREATE_TOKENS_TABLE_SQL = """
CREATE TABLE IF NOT EXISTS x_oauth2_tokens (
    id INTEGER PRIMARY KEY CHECK (id = 1),
    access_token TEXT NOT NULL,
    refresh_token TEXT NOT NULL DEFAULT '',
    expires_at REAL NOT NULL DEFAULT 0.0,
    scope TEXT NOT NULL DEFAULT '',
    user_id TEXT,
    username TEXT,
    name TEXT,
    updated_at TEXT NOT NULL
);
"""
_SELECT_TOKENS_SQL = (
    "SELECT access_token, refresh_token, expires_at, scope, "
    "user_id, username, name, updated_at "
    "FROM x_oauth2_tokens WHERE id = 1"
)
_UPSERT_TOKENS_SQL = (
    "INSERT OR REPLACE INTO x_oauth2_tokens "
    "(id, access_token, refresh_token, expires_at, scope, user_id, username, name, updated_at) "
    "VALUES (1, ?, ?, ?, ?, ?, ?, ?, ?)"
)
_CREATE_OAUTH1_TABLE_SQL = """
CREATE TABLE IF NOT EXISTS x_oauth1_credentials (
    id INTEGER PRIMARY KEY CHECK (id = 1),
    api_key TEXT NOT NULL,
    api_secret TEXT NOT NULL,
    access_token TEXT NOT NULL,
    access_token_secret TEXT NOT NULL,
    user_id TEXT,
    username TEXT,
    name TEXT,
    updated_at TEXT NOT NULL
);
"""
_SELECT_OAUTH1_SQL = (
    "SELECT api_key, api_secret, access_token, access_token_secret, "
    "user_id, username, name, updated_at "
    "FROM x_oauth1_credentials WHERE id = 1"
)
_UPSERT_OAUTH1_SQL = (
    "INSERT OR REPLACE INTO x_oauth1_credentials "
    "(id, api_key, api_secret, access_token, access_token_secret, "
    "user_id, username, name, updated_at) "
    "VALUES (1, ?, ?, ?, ?, ?, ?, ?, ?)"
)


class XOAuthError(RuntimeError):
    """Base error raised on X OAuth 2.0 token exchange or refresh failures."""


class XOAuthConfigurationError(XOAuthError):
    """Raised when X OAuth 2.0 PKCE is unconfigured or receives invalid redirect/state."""


class XOAuthRefreshError(XOAuthError):
    """Raised when an expired X OAuth 2.0 token cannot be refreshed."""


def _resolve_http_proxy() -> str | None:
    """Resolve an explicit HTTP/HTTPS egress proxy URL from standard proxy env vars."""
    proxy = _first_env("HTTPS_PROXY", "HTTP_PROXY", "https_proxy", "http_proxy")
    return proxy or None


def build_x_http_client(timeout: float = _DEFAULT_HTTP_TIMEOUT_S) -> httpx.AsyncClient:
    """Create an ``httpx.AsyncClient`` wired with the explicit egress proxy when configured."""
    proxy = _resolve_http_proxy()
    if proxy is not None:
        return httpx.AsyncClient(timeout=timeout, proxy=proxy)
    return httpx.AsyncClient(timeout=timeout)


def validate_loopback_redirect_uri(
    uri: str,
    allowed_configured: str | None = None,
) -> str:
    """Validate an OAuth 2.0 redirect URI against configured URI or strict loopback whitelist.

    Allows exact match against *allowed_configured*, OR ``http`` URIs whose hostname is
    strictly in ``{"localhost", "127.0.0.1"}`` and whose path is strictly
    ``/api/x/oauth/callback`` (without userinfo, query, or fragment).

    Raises:
        XOAuthConfigurationError: If *uri* is empty, malformed, or points outside the
            allowed loopback hosts/path (prevents open-redirect abuse).
    """
    cleaned = uri.strip()
    if not cleaned:
        msg = "OAuth redirect_uri must not be empty."
        raise XOAuthConfigurationError(msg)

    allowed_clean = (allowed_configured or "").strip()
    if allowed_clean and cleaned == allowed_clean:
        return cleaned

    if "\\" in cleaned:
        msg = f"Invalid OAuth redirect_uri: {cleaned!r}"
        raise XOAuthConfigurationError(msg)

    parsed = urlparse(cleaned)
    try:
        _ = parsed.port
    except ValueError as exc:
        msg = f"Invalid port in OAuth redirect_uri: {cleaned!r}"
        raise XOAuthConfigurationError(msg) from exc

    host = (parsed.hostname or "").lower()
    is_valid_loopback = (
        parsed.scheme == "http"
        and host in _ALLOWED_LOOPBACK_HOSTS
        and parsed.path == _OAUTH_CALLBACK_PATH
        and parsed.username is None
        and parsed.password is None
        and not parsed.params
        and not parsed.query
        and not parsed.fragment
    )
    if not is_valid_loopback:
        msg = (
            f"Unsupported OAuth redirect_uri {cleaned!r}: must match the configured callback "
            "URI or use http://<localhost|127.0.0.1>[:port]/api/x/oauth/callback."
        )
        raise XOAuthConfigurationError(msg)
    return cleaned


def _utc_now_iso() -> str:
    """Return the current UTC timestamp as an ISO-8601 string."""
    return datetime.now(UTC).isoformat()


def _pct_encode(value: str) -> str:
    """Percent-encode a string strictly per RFC 5849 §3.6 (unreserved: ``-._~``)."""
    return quote(str(value), safe="-._~")


def _normalize_oauth1_base_uri(url: str) -> str:
    """Normalize a URL into its RFC 5849 §3.4.1.2 Base String URI."""
    parsed = urlparse(url)
    scheme = parsed.scheme.lower()
    hostname = (parsed.hostname or "").lower()
    port = parsed.port
    include_port = port is not None and not (
        (scheme == "http" and port == _DEFAULT_HTTP_PORT)
        or (scheme == "https" and port == _DEFAULT_HTTPS_PORT)
    )
    netloc = f"{hostname}:{port}" if include_port else hostname
    path = parsed.path or "/"
    return f"{scheme}://{netloc}{path}"


def build_oauth1_header(  # noqa: PLR0917
    method: str,
    url: str,
    api_key: str,
    api_secret: str,
    access_token: str,
    access_token_secret: str,
    query_params: Mapping[str, str] | None = None,
    *,
    body_params: Mapping[str, str] | None = None,
    nonce: str | None = None,
    timestamp: str | None = None,
) -> str:
    """Build an RFC 5849 OAuth 1.0a ``HMAC-SHA1`` ``Authorization`` header.

    Handles RFC 5849 §3.6 percent-encoding, query string parameters (embedded in
    *url* and/or passed via *query_params*), and optional form-urlencoded
    *body_params*. Multipart/form-data and JSON request bodies MUST NOT be passed
    in *body_params* (excluded per RFC 5849 §3.4.1.3.1).

    Args:
        method: HTTP verb (e.g. ``"GET"``, ``"POST"``).
        url: Request URL (may include query string).
        api_key: OAuth 1.0a consumer key.
        api_secret: OAuth 1.0a consumer secret.
        access_token: OAuth 1.0a user access token.
        access_token_secret: OAuth 1.0a user access token secret.
        query_params: Optional additional URL query parameters.
        body_params: Optional ``application/x-www-form-urlencoded`` body params.
            Omit for ``multipart/form-data`` and ``application/json`` requests.
        nonce: Optional explicit nonce (deterministic unit tests).
        timestamp: Optional explicit Unix timestamp string (deterministic tests).

    Returns:
        Formatted ``OAuth ...`` Authorization header value.
    """
    oauth_params: dict[str, str] = {
        "oauth_consumer_key": api_key,
        "oauth_nonce": nonce if nonce is not None else secrets.token_hex(16),
        "oauth_signature_method": "HMAC-SHA1",
        "oauth_timestamp": timestamp if timestamp is not None else str(int(time.time())),
        "oauth_token": access_token,
        "oauth_version": "1.0",
    }

    parsed = urlparse(url)
    sig_pairs: list[tuple[str, str]] = list(parse_qsl(parsed.query, keep_blank_values=True))
    if query_params:
        sig_pairs.extend((str(k), str(v)) for k, v in query_params.items())
    if body_params:
        sig_pairs.extend((str(k), str(v)) for k, v in body_params.items())
    sig_pairs.extend(oauth_params.items())

    encoded_pairs = sorted((_pct_encode(k), _pct_encode(v)) for k, v in sig_pairs)
    normalized_params = "&".join(f"{k}={v}" for k, v in encoded_pairs)
    base_uri = _normalize_oauth1_base_uri(url)
    base_string = f"{method.upper()}&{_pct_encode(base_uri)}&{_pct_encode(normalized_params)}"

    signing_key = f"{_pct_encode(api_secret)}&{_pct_encode(access_token_secret)}"
    digest = hmac.new(
        signing_key.encode("utf-8"),
        base_string.encode("utf-8"),
        hashlib.sha1,
    ).digest()
    signature = base64.b64encode(digest).decode("ascii")

    header_params = {**oauth_params, "oauth_signature": signature}
    encoded_header = ", ".join(
        f'{_pct_encode(k)}="{_pct_encode(v)}"' for k, v in sorted(header_params.items())
    )
    return f"OAuth {encoded_header}"


@dataclass(frozen=True)
class XOAuth2TokenRecord:
    """Single active X OAuth 2.0 User-Context token record persisted in SQLite."""

    access_token: str = ""
    refresh_token: str = ""
    expires_at: float = 0.0
    scope: str = ""
    user_id: str | None = None
    username: str | None = None
    name: str | None = None
    updated_at: str = ""

    def __repr__(self) -> str:
        """Redact secret token material from repr output."""
        return (
            f"XOAuth2TokenRecord(user_id={self.user_id!r}, username={self.username!r}, "
            f"expires_at={self.expires_at!r}, has_refresh={bool(self.refresh_token)!r})"
        )

    def is_expiring_soon(
        self,
        *,
        skew_seconds: float = _REFRESH_SKEW_SECONDS,
        now: float | None = None,
    ) -> bool:
        """Return True when ``expires_at`` is set and within *skew_seconds* of now."""
        if self.expires_at <= 0.0:
            return False
        current = time.time() if now is None else now
        return current >= (self.expires_at - skew_seconds)

    def is_expired(self, *, now: float | None = None) -> bool:
        """Return True when ``expires_at`` is set and already in the past."""
        if self.expires_at <= 0.0:
            return False
        current = time.time() if now is None else now
        return current >= self.expires_at


@dataclass(frozen=True)
class XOAuth1CredentialRecord:
    """Single active X OAuth 1.0a User-Context credential record persisted in SQLite."""

    api_key: str = ""
    api_secret: str = ""
    access_token: str = ""
    access_token_secret: str = ""
    user_id: str | None = None
    username: str | None = None
    name: str | None = None
    updated_at: str = ""

    @property
    def is_complete(self) -> bool:
        """Return True when all four OAuth 1.0a keys are non-empty."""
        return bool(
            self.api_key.strip()
            and self.api_secret.strip()
            and self.access_token.strip()
            and self.access_token_secret.strip()
        )

    def __repr__(self) -> str:
        """Redact secret credential material from repr output."""
        return (
            f"XOAuth1CredentialRecord(user_id={self.user_id!r}, "
            f"username={self.username!r}, has_keys={self.is_complete!r})"
        )


class XTokenStore:
    """Durable SQLite store for active X OAuth 2.0 and OAuth 1.0a User-Context credentials."""

    def __init__(self, db_path: Path | str = "data/x_tokens.sqlite") -> None:
        """Initialise store pointing at *db_path* (lazily created on save)."""
        self._raw_path = str(db_path)
        self._is_memory = self._raw_path == ":memory:"
        self._path = Path(self._raw_path)
        self._mem_conn: sqlite3.Connection | None = None
        self._refresh_lock = asyncio.Lock()

    @property
    def db_path(self) -> str:
        """Return the configured SQLite database path string."""
        return self._raw_path

    @property
    def refresh_lock(self) -> asyncio.Lock:
        """Return the per-store ``asyncio.Lock`` serialising single-use OAuth 2.0 refreshes."""
        return self._refresh_lock

    def _connect(self, *, create: bool) -> sqlite3.Connection | None:
        """Return an open SQLite connection, or ``None`` if absent and ``create=False``."""
        if self._is_memory:
            if self._mem_conn is None:
                if not create:
                    return None
                self._mem_conn = sqlite3.connect(":memory:", check_same_thread=False)
                self._mem_conn.execute(_CREATE_TOKENS_TABLE_SQL)
                self._mem_conn.execute(_CREATE_OAUTH1_TABLE_SQL)
                self._mem_conn.commit()
            return self._mem_conn

        if not create and not self._path.is_file():
            return None
        if create:
            self._path.parent.mkdir(parents=True, exist_ok=True)
            # Create the file atomically with 0600 permissions before SQLite writes secrets,
            # eliminating the 0644 -> 0600 TOCTOU exposure window.
            fd = os.open(str(self._path), os.O_CREAT | os.O_RDWR, _TOKEN_FILE_MODE)
            os.close(fd)
            with suppress(OSError):
                self._path.chmod(_TOKEN_FILE_MODE)
        conn = sqlite3.connect(str(self._path))
        conn.execute("PRAGMA journal_mode=MEMORY;")
        conn.execute("PRAGMA busy_timeout=5000;")
        if create:
            conn.execute(_CREATE_TOKENS_TABLE_SQL)
            conn.execute(_CREATE_OAUTH1_TABLE_SQL)
            conn.commit()
        return conn

    def save(
        self,
        record: XOAuth2TokenRecord | None = None,
        *,
        access_token: str | None = None,
        refresh_token: str = "",
        expires_at: float = 0.0,
        scope: str = "",
        user_id: str | None = None,
        username: str | None = None,
        name: str | None = None,
        updated_at: str | None = None,
    ) -> XOAuth2TokenRecord:
        """Persist the active OAuth 2.0 token record atomically to SQLite."""
        if record is None:
            if not access_token or not access_token.strip():
                msg = "access_token must be non-empty when saving to XTokenStore"
                raise ValueError(msg)
            rec = XOAuth2TokenRecord(
                access_token=access_token.strip(),
                refresh_token=refresh_token.strip(),
                expires_at=float(expires_at),
                scope=scope.strip(),
                user_id=user_id,
                username=username,
                name=name,
                updated_at=updated_at or _utc_now_iso(),
            )
        else:
            rec = XOAuth2TokenRecord(
                access_token=record.access_token.strip(),
                refresh_token=record.refresh_token.strip(),
                expires_at=float(record.expires_at),
                scope=record.scope.strip(),
                user_id=record.user_id,
                username=record.username,
                name=record.name,
                updated_at=record.updated_at or _utc_now_iso(),
            )

        conn = self._connect(create=True)
        assert conn is not None  # noqa: S101 — create=True always opens a connection
        try:
            conn.execute(
                _UPSERT_TOKENS_SQL,
                (
                    rec.access_token,
                    rec.refresh_token,
                    rec.expires_at,
                    rec.scope,
                    rec.user_id,
                    rec.username,
                    rec.name,
                    rec.updated_at,
                ),
            )
            conn.commit()
        finally:
            if not self._is_memory:
                conn.close()
        if not self._is_memory:
            with suppress(OSError):
                self._path.chmod(_TOKEN_FILE_MODE)
        return rec

    def load(self) -> XOAuth2TokenRecord | None:
        """Load the stored OAuth 2.0 token record, or return ``None`` if absent."""
        conn = self._connect(create=False)
        if conn is None:
            return None
        try:
            row = conn.execute(_SELECT_TOKENS_SQL).fetchone()
        except sqlite3.OperationalError:
            return None
        finally:
            if not self._is_memory:
                conn.close()

        if row is None:
            return None
        return XOAuth2TokenRecord(
            access_token=str(row[0]),
            refresh_token=str(row[1] or ""),
            expires_at=float(row[2] or 0.0),
            scope=str(row[3] or ""),
            user_id=str(row[4]) if row[4] is not None else None,
            username=str(row[5]) if row[5] is not None else None,
            name=str(row[6]) if row[6] is not None else None,
            updated_at=str(row[7] or ""),
        )

    def save_oauth1(
        self,
        record: XOAuth1CredentialRecord | None = None,
        *,
        api_key: str | None = None,
        api_secret: str | None = None,
        access_token: str | None = None,
        access_token_secret: str | None = None,
        user_id: str | None = None,
        username: str | None = None,
        name: str | None = None,
        updated_at: str | None = None,
    ) -> XOAuth1CredentialRecord:
        """Persist the active OAuth 1.0a credential record atomically to SQLite."""
        if record is None:
            raw_key = (api_key or "").strip()
            raw_secret = (api_secret or "").strip()
            raw_token = (access_token or "").strip()
            raw_token_secret = (access_token_secret or "").strip()
            rec_uid, rec_uname, rec_name = user_id, username, name
            rec_updated = updated_at or _utc_now_iso()
        else:
            raw_key = record.api_key.strip()
            raw_secret = record.api_secret.strip()
            raw_token = record.access_token.strip()
            raw_token_secret = record.access_token_secret.strip()
            rec_uid, rec_uname, rec_name = record.user_id, record.username, record.name
            rec_updated = record.updated_at or _utc_now_iso()

        if not (raw_key and raw_secret and raw_token and raw_token_secret):
            msg = (
                "api_key, api_secret, access_token, and access_token_secret "
                "must all be non-empty when saving OAuth 1.0a credentials to XTokenStore"
            )
            raise ValueError(msg)

        rec = XOAuth1CredentialRecord(
            api_key=raw_key,
            api_secret=raw_secret,
            access_token=raw_token,
            access_token_secret=raw_token_secret,
            user_id=rec_uid,
            username=rec_uname,
            name=rec_name,
            updated_at=rec_updated,
        )

        conn = self._connect(create=True)
        assert conn is not None  # noqa: S101 — create=True always opens a connection
        try:
            conn.execute(
                _UPSERT_OAUTH1_SQL,
                (
                    rec.api_key,
                    rec.api_secret,
                    rec.access_token,
                    rec.access_token_secret,
                    rec.user_id,
                    rec.username,
                    rec.name,
                    rec.updated_at,
                ),
            )
            conn.commit()
        finally:
            if not self._is_memory:
                conn.close()
        if not self._is_memory:
            with suppress(OSError):
                self._path.chmod(_TOKEN_FILE_MODE)
        return rec

    def load_oauth1(self) -> XOAuth1CredentialRecord | None:
        """Load the stored OAuth 1.0a credential record, or return ``None`` if absent."""
        conn = self._connect(create=False)
        if conn is None:
            return None
        try:
            row = conn.execute(_SELECT_OAUTH1_SQL).fetchone()
        except sqlite3.OperationalError:
            return None
        finally:
            if not self._is_memory:
                conn.close()

        if row is None:
            return None
        return XOAuth1CredentialRecord(
            api_key=str(row[0]),
            api_secret=str(row[1]),
            access_token=str(row[2]),
            access_token_secret=str(row[3]),
            user_id=str(row[4]) if row[4] is not None else None,
            username=str(row[5]) if row[5] is not None else None,
            name=str(row[6]) if row[6] is not None else None,
            updated_at=str(row[7] or ""),
        )

    def clear_oauth2(self) -> bool:
        """Delete the stored OAuth 2.0 token record if present."""
        conn = self._connect(create=False)
        if conn is None:
            return False
        try:
            cur = conn.execute("DELETE FROM x_oauth2_tokens WHERE id = 1")
            conn.commit()
        except sqlite3.OperationalError:
            return False
        else:
            return cur.rowcount > 0
        finally:
            if not self._is_memory:
                conn.close()

    def clear_oauth1(self) -> bool:
        """Delete the stored OAuth 1.0a credential record if present."""
        conn = self._connect(create=False)
        if conn is None:
            return False
        try:
            cur = conn.execute("DELETE FROM x_oauth1_credentials WHERE id = 1")
            conn.commit()
        except sqlite3.OperationalError:
            return False
        else:
            return cur.rowcount > 0
        finally:
            if not self._is_memory:
                conn.close()

    def clear(self) -> bool:
        """Delete both stored OAuth 2.0 and OAuth 1.0a credential records if present."""
        conn = self._connect(create=False)
        if conn is None:
            return False
        deleted = 0
        try:
            for stmt in (
                "DELETE FROM x_oauth2_tokens WHERE id = 1",
                "DELETE FROM x_oauth1_credentials WHERE id = 1",
            ):
                with suppress(sqlite3.OperationalError):
                    cur = conn.execute(stmt)
                    deleted += max(0, cur.rowcount)
            conn.commit()
        finally:
            if not self._is_memory:
                conn.close()
        return deleted > 0

    def close(self) -> None:
        """Close any persistent in-memory SQLite connection."""
        if self._mem_conn is not None:
            with suppress(Exception):
                self._mem_conn.close()
            self._mem_conn = None


@dataclass(frozen=True)
class XWriteAuth:
    """Resolved User-Context X API v2 write credentials (OAuth 2.0 or OAuth 1.0a)."""

    mode: Literal["oauth2", "oauth1"]
    oauth2_access_token: str = ""
    api_key: str = ""
    api_secret: str = ""
    access_token: str = ""
    access_token_secret: str = ""
    user_id: str | None = None
    username: str | None = None
    name: str | None = None

    def __repr__(self) -> str:
        """Redact credential secrets from repr output."""
        return (
            f"XWriteAuth(mode={self.mode!r}, user_id={self.user_id!r}, username={self.username!r})"
        )

    def auth_headers(
        self,
        method: str,
        url: str,
        *,
        query_params: Mapping[str, str] | None = None,
        body_params: Mapping[str, str] | None = None,
    ) -> dict[str, str]:
        """Return the HTTP ``Authorization`` header dict for an X API v2 request."""
        if self.mode == "oauth2":
            return {"Authorization": f"Bearer {self.oauth2_access_token}"}
        header = build_oauth1_header(
            method,
            url,
            self.api_key,
            self.api_secret,
            self.access_token,
            self.access_token_secret,
            query_params=query_params,
            body_params=body_params,
        )
        return {"Authorization": header}


class XVerifyResult(NamedTuple):
    """Structured 6-tuple returned by :func:`verify_x_credentials`."""

    ok: bool
    auth_mode: XAuthMode
    user_id: str | None
    username: str | None
    name: str | None
    error: str | None


def generate_pkce_pair() -> tuple[str, str]:
    """Generate a cryptographic RFC 7636 PKCE ``(verifier, challenge)`` pair (``S256``)."""
    code_verifier = secrets.token_urlsafe(64)
    digest = hashlib.sha256(code_verifier.encode("ascii")).digest()
    code_challenge = base64.urlsafe_b64encode(digest).rstrip(b"=").decode("ascii")
    return code_verifier, code_challenge


def build_authorize_url(  # noqa: PLR0917
    client_id: str,
    redirect_uri: str,
    state: str,
    code_challenge: str,
    scopes: str = DEFAULT_X_OAUTH2_SCOPES,
    auth_host: XAuthHost = "x.com",
) -> str:
    """Construct the X OAuth 2.0 PKCE browser authorization URL."""
    base_url = _AUTHORIZE_URLS_BY_HOST.get(auth_host)
    if base_url is None:
        msg = f"Unsupported X OAuth auth_host {auth_host!r}; expected 'x.com' or 'twitter.com'."
        raise XOAuthConfigurationError(msg)
    params = {
        "response_type": "code",
        "client_id": client_id,
        "redirect_uri": redirect_uri,
        "scope": scopes,
        "state": state,
        "code_challenge": code_challenge,
        "code_challenge_method": "S256",
    }
    return f"{base_url}?{urlencode(params, quote_via=quote)}"


def _extract_x_error_detail(body_text: str) -> str:
    """Parse human-readable detail from an X API v2 JSON or plain-text error body."""
    stripped = body_text.strip()
    if not stripped:
        return ""
    try:
        payload = json.loads(stripped)
    except ValueError:
        return stripped[:300]
    if not isinstance(payload, dict):
        return stripped[:300]
    for key in ("error_description", "detail", "message", "title", "error"):
        val = payload.get(key)
        if isinstance(val, str) and val.strip():
            return val.strip()
    errors = payload.get("errors")
    if isinstance(errors, list) and errors:
        first = errors[0]
        if isinstance(first, dict):
            for key in ("message", "detail", "title"):
                val = first.get(key)
                if isinstance(val, str) and val.strip():
                    return val.strip()
    return stripped[:300]


def format_x_http_error(
    status_code: int,
    body_text: str,
    *,
    context: str = "X API request",
) -> str:
    """Build an actionable human-readable error message for X API v2 HTTP errors."""
    detail = _extract_x_error_detail(body_text)
    suffix = f" ({detail})" if detail else ""
    if status_code == _HTTP_UNAUTHORIZED:
        return (
            f"{context} failed (HTTP 401): X credentials are invalid or expired. "
            f"Reconnect your X account or verify your API keys.{suffix}"
        )
    if status_code == _HTTP_PAYMENT_REQUIRED:
        return (
            f"{context} failed (HTTP 402): X Developer Pay-Per-Use credits required. "
            f"Add credits at developer.x.com or use 'Open in X' to post manually.{suffix}"
        )
    if status_code == _HTTP_FORBIDDEN:
        return (
            f"{context} failed (HTTP 403): Missing X write permissions — verify your app has "
            f"Read+Write access and scopes tweet.write + media.write.{suffix}"
        )
    if status_code == _HTTP_TOO_MANY_REQUESTS:
        return (
            f"{context} failed (HTTP 429): X API rate limit reached. "
            f"Wait a few minutes before retrying.{suffix}"
        )
    return f"{context} failed (HTTP {status_code}){suffix}"


def _build_oauth2_token_headers_and_form(
    form_data: dict[str, str],
    *,
    client_id: str,
    client_secret: str,
) -> tuple[dict[str, str], dict[str, str]]:
    """Prepare OAuth 2.0 token endpoint headers + form payload for public or confidential apps."""
    headers = {"Content-Type": "application/x-www-form-urlencoded"}
    payload = dict(form_data)
    clean_secret = client_secret.strip()
    if clean_secret:
        basic = base64.b64encode(f"{client_id}:{clean_secret}".encode()).decode("ascii")
        headers["Authorization"] = f"Basic {basic}"
    else:
        payload["client_id"] = client_id
    return headers, payload


async def _post_oauth2_token_endpoint(
    form_data: dict[str, str],
    *,
    client_id: str,
    client_secret: str,
    http_client: httpx.AsyncClient | None,
    token_url: str,
    context: str,
) -> dict[str, Any]:
    """Send a form-encoded token exchange/refresh request to X OAuth 2.0 token endpoint."""
    headers, payload = _build_oauth2_token_headers_and_form(
        form_data,
        client_id=client_id,
        client_secret=client_secret,
    )
    owns_client = http_client is None
    client = (
        http_client
        if http_client is not None
        else build_x_http_client(timeout=_DEFAULT_HTTP_TIMEOUT_S)
    )
    try:
        resp = await client.post(token_url, data=payload, headers=headers)
    except httpx.HTTPError as exc:
        msg = f"{context} network error contacting X: {exc}"
        raise XOAuthError(msg) from exc
    finally:
        if owns_client:
            await client.aclose()

    if not (_HTTP_OK_MIN <= resp.status_code <= _HTTP_OK_MAX):
        raise XOAuthError(format_x_http_error(resp.status_code, resp.text, context=context))

    try:
        parsed = resp.json()
    except ValueError as exc:
        msg = f"{context} returned non-JSON payload"
        raise XOAuthError(msg) from exc
    if not isinstance(parsed, dict) or not str(parsed.get("access_token") or "").strip():
        msg = f"{context} response missing access_token"
        raise XOAuthError(msg)
    return parsed


def _token_record_from_response(
    data: Mapping[str, Any],
    *,
    fallback_refresh_token: str = "",
    fallback_scope: str = "",
) -> XOAuth2TokenRecord:
    """Convert X OAuth 2.0 token JSON response into an :class:`XOAuth2TokenRecord`."""
    access_token = str(data.get("access_token") or "").strip()
    refresh_token = str(data.get("refresh_token") or "").strip() or fallback_refresh_token
    scope = str(data.get("scope") or "").strip() or fallback_scope
    raw_expires = data.get("expires_in")
    expires_at = 0.0
    if isinstance(raw_expires, int | float) and float(raw_expires) > 0:
        expires_at = time.time() + float(raw_expires)
    elif isinstance(raw_expires, str):
        with suppress(ValueError):
            secs = float(raw_expires)
            if secs > 0:
                expires_at = time.time() + secs
    return XOAuth2TokenRecord(
        access_token=access_token,
        refresh_token=refresh_token,
        expires_at=expires_at,
        scope=scope,
        updated_at=_utc_now_iso(),
    )


async def exchange_code_for_tokens(
    *,
    code: str,
    code_verifier: str,
    redirect_uri: str,
    client_id: str,
    client_secret: str = "",
    http_client: httpx.AsyncClient | None = None,
    token_url: str = X_TOKEN_URL,
) -> XOAuth2TokenRecord:
    """Exchange an X OAuth 2.0 PKCE authorization *code* for access & refresh tokens."""
    data = await _post_oauth2_token_endpoint(
        {
            "grant_type": "authorization_code",
            "code": code,
            "redirect_uri": redirect_uri,
            "code_verifier": code_verifier,
        },
        client_id=client_id,
        client_secret=client_secret,
        http_client=http_client,
        token_url=token_url,
        context="X OAuth 2.0 token exchange",
    )
    return _token_record_from_response(data)


async def refresh_oauth2_tokens(
    *,
    refresh_token: str,
    client_id: str,
    client_secret: str = "",
    http_client: httpx.AsyncClient | None = None,
    token_url: str = X_TOKEN_URL,
) -> XOAuth2TokenRecord:
    """Refresh an X OAuth 2.0 access token using a ``refresh_token``."""
    data = await _post_oauth2_token_endpoint(
        {
            "grant_type": "refresh_token",
            "refresh_token": refresh_token,
        },
        client_id=client_id,
        client_secret=client_secret,
        http_client=http_client,
        token_url=token_url,
        context="X OAuth 2.0 token refresh",
    )
    return _token_record_from_response(data, fallback_refresh_token=refresh_token)


def _first_env(*names: str) -> str:
    """Return the first non-empty stripped environment variable value from *names*."""
    for name in names:
        val = (os.getenv(name) or "").strip()
        if val:
            return val
    return ""


def get_oauth2_client_credentials() -> tuple[str, str]:
    """Return ``(client_id, client_secret)`` from env vars (prefixed or unprefixed)."""
    client_id = _first_env(
        "OPENXAGENT_X_OAUTH2_CLIENT_ID",
        "PRED17_X_OAUTH2_CLIENT_ID",
        "X_OAUTH2_CLIENT_ID",
    )
    client_secret = _first_env(
        "OPENXAGENT_X_OAUTH2_CLIENT_SECRET",
        "PRED17_X_OAUTH2_CLIENT_SECRET",
        "X_OAUTH2_CLIENT_SECRET",
    )
    return client_id, client_secret


def get_oauth1_credentials(
    *,
    api_key: str | None = None,
    api_secret: str | None = None,
    access_token: str | None = None,
    access_token_secret: str | None = None,
) -> tuple[str, str, str, str]:
    """Resolve the 4 OAuth 1.0a User-Context keys from explicit args or env vars."""
    key = (api_key or "").strip() or _first_env(
        "OPENXAGENT_X_API_KEY",
        "PRED17_X_API_KEY",
        "X_API_KEY",
    )
    secret = (api_secret or "").strip() or _first_env(
        "OPENXAGENT_X_API_SECRET",
        "PRED17_X_API_SECRET",
        "X_API_SECRET",
    )
    token = (access_token or "").strip() or _first_env(
        "OPENXAGENT_X_ACCESS_TOKEN",
        "PRED17_X_ACCESS_TOKEN",
        "X_ACCESS_TOKEN",
    )
    token_secret = (access_token_secret or "").strip() or _first_env(
        "OPENXAGENT_X_ACCESS_TOKEN_SECRET",
        "OPENXAGENT_X_ACCESS_SECRET",
        "PRED17_X_ACCESS_TOKEN_SECRET",
        "PRED17_X_ACCESS_SECRET",
        "X_ACCESS_TOKEN_SECRET",
        "X_ACCESS_SECRET",
    )
    return key, secret, token, token_secret


def missing_oauth1_env_vars(
    *,
    api_key: str | None = None,
    api_secret: str | None = None,
    access_token: str | None = None,
    access_token_secret: str | None = None,
) -> list[str]:
    """Return the list of missing canonical OAuth 1.0a env var names."""
    key, secret, token, token_secret = get_oauth1_credentials(
        api_key=api_key,
        api_secret=api_secret,
        access_token=access_token,
        access_token_secret=access_token_secret,
    )
    return [
        name
        for name, val in (
            ("OPENXAGENT_X_API_KEY", key),
            ("OPENXAGENT_X_API_SECRET", secret),
            ("OPENXAGENT_X_ACCESS_TOKEN", token),
            ("OPENXAGENT_X_ACCESS_TOKEN_SECRET", token_secret),
        )
        if not val
    ]


def resolve_x_oauth2_redirect_uri(settings: Settings | None = None) -> str:
    """Resolve the OAuth 2.0 redirect URI from env, Settings, or ``base_url`` fallback."""
    env_redirect = _first_env(
        "OPENXAGENT_X_OAUTH2_REDIRECT_URI",
        "PRED17_X_OAUTH2_REDIRECT_URI",
        "X_OAUTH2_REDIRECT_URI",
    )
    if env_redirect:
        return env_redirect
    cfg = settings if settings is not None else get_settings()
    if cfg.x_oauth2_redirect_uri.strip():
        return cfg.x_oauth2_redirect_uri.strip()
    env_base = _first_env("OPENXAGENT_BASE_URL", "PRED17_BASE_URL")
    base = env_base or cfg.base_url
    return f"{base.rstrip('/')}/api/x/oauth/callback"


def resolve_x_token_store_path(settings: Settings | None = None) -> Path:
    """Resolve the SQLite path for persisted X OAuth 2.0 tokens."""
    env_path = _first_env("OPENXAGENT_X_TOKEN_STORE_PATH", "PRED17_X_TOKEN_STORE_PATH")
    if env_path:
        return Path(env_path)
    cfg = settings if settings is not None else get_settings()
    return resolve_data_path(
        cfg.x_token_store_path.strip() or "data/x_tokens.sqlite",
        "x_tokens.sqlite",
    )


def has_x_write_credentials(token_store: XTokenStore | None = None) -> bool:
    """Fast synchronous check for whether live X User-Context write auth is configured."""
    if token_store is not None:
        stored = token_store.load()
        if stored is not None and stored.access_token.strip():
            return True
        stored_oauth1 = token_store.load_oauth1()
        if stored_oauth1 is not None and stored_oauth1.is_complete:
            return True
    if _first_env(
        "OPENXAGENT_X_OAUTH2_ACCESS_TOKEN",
        "PRED17_X_OAUTH2_ACCESS_TOKEN",
        "X_OAUTH2_ACCESS_TOKEN",
    ):
        return True
    return not missing_oauth1_env_vars()


async def _resolve_stored_oauth2_auth(
    token_store: XTokenStore,
    *,
    http_client: httpx.AsyncClient | None,
    auto_refresh: bool,
    now: float | None,
) -> XWriteAuth | None:
    """Load OAuth 2.0 auth from *token_store*, auto-refreshing within 120s of expiry.

    Serialises refresh attempts with ``token_store.refresh_lock`` using
    double-checked locking so concurrent callers never race X's single-use
    rotated refresh tokens. When a token is already expired and cannot be
    refreshed (missing ``refresh_token`` or ``OPENXAGENT_X_OAUTH2_CLIENT_ID``),
    fails fast with :class:`XOAuthRefreshError` instead of silently returning
    a dead token.
    """
    record = token_store.load()
    if record is None or not record.access_token.strip():
        return None

    if auto_refresh and record.is_expiring_soon(now=now):
        async with token_store.refresh_lock:
            record = token_store.load()
            if record is None or not record.access_token.strip():
                return None
            if record.is_expiring_soon(now=now):
                client_id, client_secret = get_oauth2_client_credentials()
                if record.refresh_token.strip() and client_id:
                    try:
                        refreshed = await refresh_oauth2_tokens(
                            refresh_token=record.refresh_token,
                            client_id=client_id,
                            client_secret=client_secret,
                            http_client=http_client,
                        )
                    except Exception as exc:
                        if record.is_expired(now=now):
                            msg = f"X OAuth 2.0 access token expired and refresh failed: {exc}"
                            raise XOAuthRefreshError(msg) from exc
                        logger.warning("x_oauth2_preemptive_refresh_failed", error=str(exc))
                    else:
                        updated = XOAuth2TokenRecord(
                            access_token=refreshed.access_token,
                            refresh_token=refreshed.refresh_token or record.refresh_token,
                            expires_at=refreshed.expires_at,
                            scope=refreshed.scope or record.scope,
                            user_id=record.user_id,
                            username=record.username,
                            name=record.name,
                            updated_at=refreshed.updated_at,
                        )
                        token_store.save(updated)
                        return XWriteAuth(
                            mode="oauth2",
                            oauth2_access_token=updated.access_token,
                            user_id=updated.user_id,
                            username=updated.username,
                            name=updated.name,
                        )
                elif record.is_expired(now=now):
                    msg = (
                        "X OAuth 2.0 access token is expired and cannot be refreshed "
                        "(missing refresh_token or OPENXAGENT_X_OAUTH2_CLIENT_ID). "
                        "Reconnect your X account."
                    )
                    raise XOAuthRefreshError(msg)

    return XWriteAuth(
        mode="oauth2",
        oauth2_access_token=record.access_token.strip(),
        user_id=record.user_id,
        username=record.username,
        name=record.name,
    )


async def _resolve_oauth2_write_auth(
    *,
    token_store: XTokenStore | None,
    http_client: httpx.AsyncClient | None,
    auto_refresh: bool,
    now: float | None,
) -> XWriteAuth | None:
    """Resolve OAuth 2.0 User-Context write auth from store or environment."""
    if token_store is not None:
        stored_auth = await _resolve_stored_oauth2_auth(
            token_store,
            http_client=http_client,
            auto_refresh=auto_refresh,
            now=now,
        )
        if stored_auth is not None:
            return stored_auth

    env_oauth2 = _first_env(
        "OPENXAGENT_X_OAUTH2_ACCESS_TOKEN",
        "PRED17_X_OAUTH2_ACCESS_TOKEN",
        "X_OAUTH2_ACCESS_TOKEN",
    )
    if env_oauth2:
        return XWriteAuth(mode="oauth2", oauth2_access_token=env_oauth2)

    if auto_refresh:
        env_refresh = _first_env(
            "OPENXAGENT_X_OAUTH2_REFRESH_TOKEN",
            "PRED17_X_OAUTH2_REFRESH_TOKEN",
            "X_OAUTH2_REFRESH_TOKEN",
        )
        client_id, client_secret = get_oauth2_client_credentials()
        if env_refresh and client_id:
            refreshed = await refresh_oauth2_tokens(
                refresh_token=env_refresh,
                client_id=client_id,
                client_secret=client_secret,
                http_client=http_client,
            )
            if token_store is not None:
                token_store.save(refreshed)
            return XWriteAuth(mode="oauth2", oauth2_access_token=refreshed.access_token)
    return None


def _resolve_oauth1_write_auth(
    *,
    token_store: XTokenStore | None,
    api_key: str | None,
    api_secret: str | None,
    access_token: str | None,
    access_token_secret: str | None,
) -> XWriteAuth | None:
    """Resolve OAuth 1.0a User-Context write auth from SQLite store first, then args/env."""
    if token_store is not None:
        stored_oauth1 = token_store.load_oauth1()
        if stored_oauth1 is not None and stored_oauth1.is_complete:
            return XWriteAuth(
                mode="oauth1",
                api_key=stored_oauth1.api_key.strip(),
                api_secret=stored_oauth1.api_secret.strip(),
                access_token=stored_oauth1.access_token.strip(),
                access_token_secret=stored_oauth1.access_token_secret.strip(),
                user_id=stored_oauth1.user_id,
                username=stored_oauth1.username,
                name=stored_oauth1.name,
            )

    key, secret, token, token_secret = get_oauth1_credentials(
        api_key=api_key,
        api_secret=api_secret,
        access_token=access_token,
        access_token_secret=access_token_secret,
    )
    if key and secret and token and token_secret:
        return XWriteAuth(
            mode="oauth1",
            api_key=key,
            api_secret=secret,
            access_token=token,
            access_token_secret=token_secret,
        )
    return None


async def resolve_x_write_auth(
    *,
    token_store: XTokenStore | None = None,
    oauth2_access_token: str | None = None,
    api_key: str | None = None,
    api_secret: str | None = None,
    access_token: str | None = None,
    access_token_secret: str | None = None,
    http_client: httpx.AsyncClient | None = None,
    auto_refresh: bool = True,
    now: float | None = None,
) -> XWriteAuth | None:
    """Resolve live X User-Context write auth.

    Resolution priority:
        1. Explicit ``oauth2_access_token``, or explicit 4-key OAuth 1.0a args when
           ``token_store`` is omitted (used for direct pre-save verification).
        2. Valid or refreshable OAuth 2.0 token (from ``token_store.load()`` or env).
        3. Stored OAuth 1.0a credentials from ``token_store.load_oauth1()``.
        4. Env OAuth 1.0a credentials (``OPENXAGENT_X_API_KEY`` / ``SECRET`` / ``ACCESS_TOKEN``
           / ``ACCESS_TOKEN_SECRET`` with legacy ``PRED17_X_*`` and unprefixed ``X_*`` fallbacks).

    NEVER falls back to App-Only ``OPENXAGENT_X_BEARER_TOKEN``.
    """
    if oauth2_access_token and oauth2_access_token.strip():
        return XWriteAuth(mode="oauth2", oauth2_access_token=oauth2_access_token.strip())

    explicit_oauth1 = (
        (api_key or "").strip(),
        (api_secret or "").strip(),
        (access_token or "").strip(),
        (access_token_secret or "").strip(),
    )
    if token_store is None and all(explicit_oauth1):
        return XWriteAuth(
            mode="oauth1",
            api_key=explicit_oauth1[0],
            api_secret=explicit_oauth1[1],
            access_token=explicit_oauth1[2],
            access_token_secret=explicit_oauth1[3],
        )

    oauth2_auth = await _resolve_oauth2_write_auth(
        token_store=token_store,
        http_client=http_client,
        auto_refresh=auto_refresh,
        now=now,
    )
    if oauth2_auth is not None:
        return oauth2_auth

    return _resolve_oauth1_write_auth(
        token_store=token_store,
        api_key=api_key,
        api_secret=api_secret,
        access_token=access_token,
        access_token_secret=access_token_secret,
    )


def _parse_users_me_response(resp: httpx.Response, auth_mode: XAuthMode) -> XVerifyResult:
    """Parse an HTTP response from ``GET /2/users/me`` into an :class:`XVerifyResult`."""
    if not (_HTTP_OK_MIN <= resp.status_code <= _HTTP_OK_MAX):
        return XVerifyResult(
            False,
            auth_mode,
            None,
            None,
            None,
            format_x_http_error(resp.status_code, resp.text, context="X account verification"),
        )
    try:
        payload = resp.json()
    except ValueError:
        return XVerifyResult(
            False,
            auth_mode,
            None,
            None,
            None,
            "X /2/users/me returned invalid JSON response.",
        )

    data = payload.get("data") if isinstance(payload, dict) else None
    if not isinstance(data, dict) or not data.get("id"):
        return XVerifyResult(
            False,
            auth_mode,
            None,
            None,
            None,
            "X /2/users/me response did not include authenticated user profile.",
        )

    user_id = str(data["id"])
    username = str(data["username"]) if data.get("username") else None
    name = str(data["name"]) if data.get("name") else None
    return XVerifyResult(True, auth_mode, user_id, username, name, None)


async def verify_x_credentials(
    *,
    token_store: XTokenStore | None = None,
    oauth2_access_token: str | None = None,
    api_key: str | None = None,
    api_secret: str | None = None,
    access_token: str | None = None,
    access_token_secret: str | None = None,
    http_client: httpx.AsyncClient | None = None,
    users_me_url: str = X_USERS_ME_URL,
) -> XVerifyResult:
    """Verify resolved X User-Context credentials against ``GET https://api.x.com/2/users/me``.

    Returns:
        6-tuple ``(ok, auth_mode, user_id, username, name, error)`` (also accessible
        by field names via :class:`XVerifyResult`).
    """
    try:
        auth = await resolve_x_write_auth(
            token_store=token_store,
            oauth2_access_token=oauth2_access_token,
            api_key=api_key,
            api_secret=api_secret,
            access_token=access_token,
            access_token_secret=access_token_secret,
            http_client=http_client,
        )
    except XOAuthError as exc:
        return XVerifyResult(False, "oauth2", None, None, None, str(exc))

    if auth is None:
        return XVerifyResult(
            False,
            "none",
            None,
            None,
            None,
            (
                "No X User-Context credentials configured. Connect your X account via "
                "OAuth 2.0 or set OPENXAGENT_X_API_KEY, OPENXAGENT_X_API_SECRET, "
                "OPENXAGENT_X_ACCESS_TOKEN, and OPENXAGENT_X_ACCESS_TOKEN_SECRET."
            ),
        )

    headers = auth.auth_headers("GET", users_me_url)
    owns_client = http_client is None
    client = (
        http_client
        if http_client is not None
        else build_x_http_client(timeout=_DEFAULT_HTTP_TIMEOUT_S)
    )
    try:
        resp = await client.get(users_me_url, headers=headers)
    except httpx.HTTPError as exc:
        err_msg = f"Network error contacting X: {exc}"
        return XVerifyResult(False, auth.mode, None, None, None, err_msg)
    finally:
        if owns_client:
            await client.aclose()

    result = _parse_users_me_response(resp, auth.mode)
    if result.ok and token_store is not None:
        if auth.mode == "oauth2":
            existing = token_store.load()
            if existing is not None:
                token_store.save(
                    XOAuth2TokenRecord(
                        access_token=existing.access_token,
                        refresh_token=existing.refresh_token,
                        expires_at=existing.expires_at,
                        scope=existing.scope,
                        user_id=result.user_id,
                        username=result.username,
                        name=result.name,
                        updated_at=_utc_now_iso(),
                    )
                )
        elif auth.mode == "oauth1":
            existing_oauth1 = token_store.load_oauth1()
            if existing_oauth1 is not None:
                token_store.save_oauth1(
                    XOAuth1CredentialRecord(
                        api_key=existing_oauth1.api_key,
                        api_secret=existing_oauth1.api_secret,
                        access_token=existing_oauth1.access_token,
                        access_token_secret=existing_oauth1.access_token_secret,
                        user_id=result.user_id,
                        username=result.username,
                        name=result.name,
                        updated_at=_utc_now_iso(),
                    )
                )
    return result


__all__ = [
    "DEFAULT_X_OAUTH2_SCOPES",
    "DEFAULT_X_OAUTH2_SCOPES_NO_MEDIA",
    "X_API_BASE_URL",
    "X_AUTHORIZE_URL",
    "X_TOKEN_URL",
    "X_TWITTER_AUTHORIZE_URL",
    "X_USERS_ME_URL",
    "XAuthHost",
    "XAuthMode",
    "XOAuth1CredentialRecord",
    "XOAuth2TokenRecord",
    "XOAuthConfigurationError",
    "XOAuthError",
    "XOAuthRefreshError",
    "XTokenStore",
    "XVerifyResult",
    "XWriteAuth",
    "build_authorize_url",
    "build_oauth1_header",
    "build_x_http_client",
    "exchange_code_for_tokens",
    "format_x_http_error",
    "generate_pkce_pair",
    "get_oauth1_credentials",
    "get_oauth2_client_credentials",
    "has_x_write_credentials",
    "missing_oauth1_env_vars",
    "refresh_oauth2_tokens",
    "resolve_x_oauth2_redirect_uri",
    "resolve_x_token_store_path",
    "resolve_x_write_auth",
    "validate_loopback_redirect_uri",
    "verify_x_credentials",
]

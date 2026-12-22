"""X (Twitter) Search tool adapter -- httpx-based implementation.

Implements Tool protocol for X v2 search API with proper ``tweet.fields`` /
``expansions`` / ``user.fields``, ``x-rate-limit-remaining`` response header
parsing, and timezone-preserving UTC conversion. Never raises on errors --
returns error ToolEnvelope instead.

References:
    - Doc #7 section 18 (Tool Protocol)
    - Doc #7 section 19.1 (X Search I/O)
"""

from __future__ import annotations

from datetime import UTC, datetime
import hashlib
import os
import time
from typing import TYPE_CHECKING, Any, ClassVar, Literal

import httpx
import structlog

from pred17ator.models.activity import emit_activity
from pred17ator.models.base import CostBreakdown
from pred17ator.models.errors import BudgetExceededError, ErrorEnvelope
from pred17ator.models.tools import (
    ToolEnvelope,
    XSearchHit,
    XSearchInput,
    XSearchOutput,
)
from pred17ator.tools.search._query_util import compact_x_query
from pred17ator.tools.search.grok_x_search import (
    DEFAULT_GROK_X_SEARCH_MODEL,
    GrokXSearchClient,
    resolve_grok_model,
    resolve_openrouter_api_key,
)

if TYPE_CHECKING:
    from collections.abc import Mapping

XSearchBackend = Literal["auto", "grok", "x_api"]
ActiveXSearchBackend = Literal["grok", "x_api", "none"]

logger = structlog.get_logger(__name__)

_DEFAULT_BASE_URL = "https://api.x.com/2"
_DEFAULT_TIMEOUT_S = 30.0
_HTTP_UNAUTHORIZED = 401
_HTTP_FORBIDDEN = 403
_HTTP_AUTH_FAILURE_CODES: frozenset[int] = frozenset({_HTTP_UNAUTHORIZED, _HTTP_FORBIDDEN})
_HTTP_RATE_LIMITED = 429
_HTTP_SERVER_ERROR = 500
_HTTP_CLIENT_ERROR = 400
_ZERO_COST = CostBreakdown(llm_usd=0.0, tools_usd=0.0, total_usd=0.0)

# Per-token auth-failure circuit breaker (fingerprint -> HTTP 401/403 status).
# Prevents repeated 1.2s failing round-trips to api.x.com after an auth error.
_AUTH_FAILED_TOKENS: dict[str, int] = {}


def _token_fingerprint(token: str) -> str:
    """Return a non-reversible fingerprint for a bearer token (never logs raw secrets)."""
    cleaned = token.strip()
    if not cleaned:
        return "<empty>"
    return hashlib.sha256(cleaned.encode("utf-8")).hexdigest()[:16]


def reset_x_auth_circuit() -> None:
    """Clear the per-token X auth-failure circuit breaker (primarily for tests)."""
    _AUTH_FAILED_TOKENS.clear()


def _resolve_backend(explicit: XSearchBackend | None) -> XSearchBackend:
    """Resolve X search backend from explicit arg, ``PRED17_X_SEARCH_BACKEND``, or ``auto``."""
    if explicit is not None:
        return explicit
    raw = os.environ.get("PRED17_X_SEARCH_BACKEND", "auto").strip().lower()
    if raw == "grok":
        return "grok"
    if raw == "x_api":
        return "x_api"
    return "auto"


def _agent_from_idempotency_key(idempotency_key: str) -> str:
    """Extract a readable agent label from a tool idempotency key."""
    prefix = idempotency_key.split(":", 1)[0].strip()
    return prefix or "x_search"


class XSearchTool:
    """X (Twitter) search tool supporting Grok 4.7 live X Search and X API v2.

    Args:
        base_url: X API base URL (default ``https://api.x.com/2``).
        timeout_s: HTTP request timeout in seconds.
        bearer_token: Explicit bearer token for X API v2 auth.
        proxy: Optional egress proxy URL.
        cost_tracker: Optional CostTracker for Grok X-search budget tracking.
        thread_id: Optional campaign thread ID for cost attribution.
        backend: Search backend preference (``"auto"``, ``"grok"``, ``"x_api"``).
        grok_model: Optional OpenRouter Grok model slug override.
        openrouter_api_key: Optional OpenRouter API key override for Grok search.
    """

    name: ClassVar[str] = "x.search"
    version: ClassVar[str] = "1.0"
    input_model: ClassVar[type[XSearchInput]] = XSearchInput
    output_model: ClassVar[type[XSearchOutput]] = XSearchOutput
    is_idempotent: ClassVar[bool] = True
    idempotency_key_template: ClassVar[str] = "{thread_id}:x.search:{iteration}"

    # Safe class defaults so tests using XSearchTool.__new__(XSearchTool) stay on x_api.
    _cost_tracker: Any | None = None
    _thread_id: str | None = None
    _backend: XSearchBackend = "x_api"
    _grok_model: str = DEFAULT_GROK_X_SEARCH_MODEL
    _openrouter_api_key: str | None = None
    _explicit_bearer_token: bool = True
    _proxy: str | None = None
    _grok_client: GrokXSearchClient | None = None

    def __init__(
        self,
        base_url: str = _DEFAULT_BASE_URL,
        timeout_s: float = _DEFAULT_TIMEOUT_S,
        bearer_token: str | None = None,
        proxy: str | None = None,
        *,
        cost_tracker: Any | None = None,  # noqa: ANN401
        thread_id: str | None = None,
        backend: XSearchBackend | None = None,
        grok_model: str | None = None,
        openrouter_api_key: str | None = None,
    ) -> None:
        """Initialise XSearchTool with httpx client and optional Grok 4.7 backend."""
        self._base_url = base_url
        self._timeout_s = timeout_s
        self._explicit_bearer_token = bearer_token is not None
        self._bearer_token = (
            bearer_token if bearer_token is not None else os.environ.get("X_BEARER_TOKEN", "")
        )
        self._cost_tracker = cost_tracker
        self._thread_id = thread_id
        self._backend = _resolve_backend(backend)
        self._grok_model = resolve_grok_model(grok_model)
        self._openrouter_api_key = resolve_openrouter_api_key(openrouter_api_key)
        self._grok_client = None

        resolved_proxy = proxy or os.environ.get("HTTPS_PROXY") or os.environ.get("HTTP_PROXY")
        self._proxy = resolved_proxy
        client_kwargs: dict[str, Any] = {
            "base_url": self._base_url,
            "timeout": httpx.Timeout(self._timeout_s),
            "headers": self._build_headers(),
        }
        if resolved_proxy:
            client_kwargs["proxy"] = resolved_proxy
        self._client = httpx.AsyncClient(**client_kwargs)

    @property
    def active_backend(self) -> ActiveXSearchBackend:
        """Return the active search backend: ``"grok"``, ``"x_api"``, or ``"none"``."""
        has_grok = self._grok_client is not None or bool(self._openrouter_api_key)
        has_x_api = self._explicit_bearer_token or bool(self._bearer_token)
        if self._backend == "grok":
            return "grok" if has_grok else "none"
        if self._backend == "x_api":
            return "x_api" if has_x_api else "none"
        # "auto": prefer Grok unless a caller explicitly injected a bearer token;
        # even then, 401/403 on X API automatically falls back to Grok when configured.
        if not self._explicit_bearer_token and has_grok:
            return "grok"
        if has_x_api:
            return "x_api"
        if has_grok:
            return "grok"
        return "none"

    def bind_context(
        self,
        *,
        cost_tracker: Any | None = None,  # noqa: ANN401
        thread_id: str | None = None,
    ) -> None:
        """Fill missing cost_tracker / thread_id without overwriting explicit config."""
        if self._cost_tracker is None and cost_tracker is not None:
            self._cost_tracker = cost_tracker
        if self._thread_id is None and thread_id is not None:
            self._thread_id = thread_id
        if self._grok_client is not None:
            self._grok_client.bind_context(
                cost_tracker=self._cost_tracker,
                thread_id=self._thread_id,
            )

    def _get_grok_client(self) -> GrokXSearchClient:
        """Lazily create and return the Grok 4.7 X Search client."""
        if self._grok_client is None:
            self._grok_client = GrokXSearchClient(
                api_key=self._openrouter_api_key,
                model=self._grok_model,
                timeout_s=max(self._timeout_s, 60.0),
                proxy=self._proxy,
                cost_tracker=self._cost_tracker,
                thread_id=self._thread_id,
            )
        else:
            self._grok_client.bind_context(
                cost_tracker=self._cost_tracker,
                thread_id=self._thread_id,
            )
        return self._grok_client

    async def aclose(self) -> None:
        """Close the underlying httpx clients."""
        await self._client.aclose()
        if self._grok_client is not None:
            await self._grok_client.aclose()

    def _build_headers(self) -> dict[str, str]:
        """Build HTTP headers for X API requests."""
        headers: dict[str, str] = {
            "Content-Type": "application/json",
            "Accept": "application/json",
        }
        if self._bearer_token:
            headers["Authorization"] = f"Bearer {self._bearer_token}"
        return headers

    def _can_fallback_to_grok(self) -> bool:
        """Return ``True`` when auto-mode can fail over from X API auth failure to Grok."""
        return self._backend == "auto" and (
            self._grok_client is not None or bool(self._openrouter_api_key)
        )

    async def _search_via_grok(
        self,
        payload: XSearchInput,
        *,
        compact_query: str,
        idempotency_key: str,
        start: float,
    ) -> ToolEnvelope[XSearchOutput]:
        """Execute search through Grok 4.7 Responses API and wrap in ToolEnvelope."""
        client = self._get_grok_client()
        agent = _agent_from_idempotency_key(idempotency_key)
        try:
            result = await client.search(
                compact_query,
                max_results=payload.max_results,
                since=payload.since,
                thread_id=self._thread_id,
                agent=agent,
            )
            latency_ms = max(result.latency_ms, int((time.monotonic() - start) * 1000))
            cost = CostBreakdown(
                llm_usd=0.0,
                tools_usd=result.cost_usd,
                total_usd=result.cost_usd,
                model_id=result.model,
            )
            return ToolEnvelope[XSearchOutput](
                ok=True,
                value=XSearchOutput(hits=result.hits, rate_limit_remaining=100),
                attempts=1,
                cost=cost,
                latency_ms=latency_ms,
                idempotency_key=idempotency_key,
                tool_name=self.name,
                tool_version=self.version,
            )
        except BudgetExceededError:
            raise
        except Exception as exc:
            latency_ms = int((time.monotonic() - start) * 1000)
            status_code = (
                exc.response.status_code if isinstance(exc, httpx.HTTPStatusError) else None
            )
            emit_activity(
                "tool_result",
                "Grok 4.7 X search unavailable",
                detail=str(exc)[:180],
                meta={
                    "tool": self.name,
                    "backend": "grok",
                    "model": self._grok_model,
                    "query": compact_query,
                    "status_code": status_code,
                    "x_search_degraded": True,
                    "ok": False,
                    "latency_ms": latency_ms,
                },
            )
            logger.warning(
                "grok_x_search_error",
                error=str(exc),
                model=self._grok_model,
                status_code=status_code,
                latency_ms=latency_ms,
                idempotency_key=idempotency_key,
            )
            return self._make_error_envelope(exc, 1, latency_ms, idempotency_key)

    async def __call__(  # noqa: PLR0911
        self,
        payload: XSearchInput,
        *,
        idempotency_key: str,
    ) -> ToolEnvelope[XSearchOutput]:
        """Execute X search; re-raises BudgetExceededError, wraps all other errors."""
        start = time.monotonic()
        compact_query = compact_x_query(payload.query)
        active = self.active_backend

        if active == "grok":
            return await self._search_via_grok(
                payload,
                compact_query=compact_query,
                idempotency_key=idempotency_key,
                start=start,
            )

        if active == "none":
            latency_ms = int((time.monotonic() - start) * 1000)
            error_env = ErrorEnvelope(
                code="tool.x_search.not_configured",
                message="X search is not configured (missing OpenRouter API key and X bearer).",
                severity="medium",
                retryable=False,
                occurred_at=datetime.now(UTC),
            )
            return ToolEnvelope[XSearchOutput](
                ok=False,
                error=error_env,
                attempts=1,
                cost=_ZERO_COST,
                latency_ms=latency_ms,
                idempotency_key=idempotency_key,
                tool_name=self.name,
                tool_version=self.version,
            )

        token_key = _token_fingerprint(self._bearer_token)

        # Short-circuit immediately (<1ms) if this token already failed 401/403.
        cached_auth_status = _AUTH_FAILED_TOKENS.get(token_key)
        if cached_auth_status is not None:
            if self._can_fallback_to_grok():
                return await self._search_via_grok(
                    payload,
                    compact_query=compact_query,
                    idempotency_key=idempotency_key,
                    start=start,
                )
            latency_ms = int((time.monotonic() - start) * 1000)
            emit_activity(
                "tool_call",
                f"Searching X: {compact_query}",
                detail="Checking X search circuit",
                meta={
                    "tool": self.name,
                    "backend": "x_api",
                    "query": compact_query,
                    "short_circuited": True,
                },
            )
            emit_activity(
                "tool_result",
                f"X live search offline (HTTP {cached_auth_status})",
                detail="Short-circuited after prior auth failure; using model-estimated signals",
                meta={
                    "tool": self.name,
                    "backend": "x_api",
                    "query": compact_query,
                    "x_search_degraded": True,
                    "status_code": cached_auth_status,
                    "short_circuited": True,
                    "latency_ms": latency_ms,
                },
            )
            logger.debug(
                "x_search_auth_short_circuit",
                status_code=cached_auth_status,
                idempotency_key=idempotency_key,
            )
            return self._make_auth_short_circuit_envelope(
                cached_auth_status,
                latency_ms,
                idempotency_key,
            )

        emit_activity(
            "tool_call",
            f"Searching X: {compact_query}",
            detail="X API v2 recent search",
            meta={
                "tool": self.name,
                "backend": "x_api",
                "query": compact_query,
                "max_results": payload.max_results,
            },
        )

        attempts = 0
        try:
            attempts += 1
            output = await self._do_search(payload, compact_query=compact_query)
            latency_ms = int((time.monotonic() - start) * 1000)
            emit_activity(
                "tool_result",
                f"X search returned {len(output.hits)} posts",
                detail=f"{compact_query} · {latency_ms}ms",
                meta={
                    "tool": self.name,
                    "backend": "x_api",
                    "query": compact_query,
                    "tweet_count": len(output.hits),
                    "rate_limit_remaining": output.rate_limit_remaining,
                    "latency_ms": latency_ms,
                },
            )
            return ToolEnvelope[XSearchOutput](
                ok=True,
                value=output,
                attempts=attempts,
                cost=_ZERO_COST,
                latency_ms=latency_ms,
                idempotency_key=idempotency_key,
                tool_name=self.name,
                tool_version=self.version,
            )
        except BudgetExceededError:
            raise
        except Exception as exc:
            latency_ms = int((time.monotonic() - start) * 1000)
            status_code = (
                exc.response.status_code if isinstance(exc, httpx.HTTPStatusError) else None
            )
            if status_code in _HTTP_AUTH_FAILURE_CODES:
                _AUTH_FAILED_TOKENS[token_key] = status_code
                if self._can_fallback_to_grok():
                    logger.info(
                        "x_search_auth_fallback_to_grok",
                        status_code=status_code,
                        model=self._grok_model,
                        idempotency_key=idempotency_key,
                    )
                    return await self._search_via_grok(
                        payload,
                        compact_query=compact_query,
                        idempotency_key=idempotency_key,
                        start=start,
                    )
                emit_activity(
                    "tool_result",
                    f"X live search offline (HTTP {status_code})",
                    detail="Auth failed — falling back to model-estimated signals",
                    meta={
                        "tool": self.name,
                        "backend": "x_api",
                        "query": compact_query,
                        "x_search_degraded": True,
                        "status_code": status_code,
                        "short_circuited": False,
                        "latency_ms": latency_ms,
                    },
                )
            else:
                emit_activity(
                    "tool_result",
                    "X search unavailable",
                    detail=str(exc)[:180],
                    meta={
                        "tool": self.name,
                        "backend": "x_api",
                        "query": compact_query,
                        "status_code": status_code,
                        "ok": False,
                        "latency_ms": latency_ms,
                    },
                )
            logger.warning(
                "x_search_error",
                error=str(exc),
                status_code=status_code,
                latency_ms=latency_ms,
                idempotency_key=idempotency_key,
            )
            return self._make_error_envelope(
                exc,
                attempts,
                latency_ms,
                idempotency_key,
            )

    async def _do_search(
        self,
        payload: XSearchInput,
        *,
        compact_query: str | None = None,
    ) -> XSearchOutput:
        """Execute the HTTP request and parse the response."""
        params = self._build_params(payload, compact_query=compact_query)
        response = await self._client.get(
            "/tweets/search/recent",
            params=params,
        )
        response.raise_for_status()
        raw_headers = getattr(response, "headers", None)
        return self._parse_response(response.json(), headers=raw_headers)

    def _build_params(
        self,
        payload: XSearchInput,
        *,
        compact_query: str | None = None,
    ) -> dict[str, Any]:
        """Build X API v2 query parameters from XSearchInput."""
        query = compact_query if compact_query is not None else compact_x_query(payload.query)
        params: dict[str, Any] = {
            "query": query,
            "max_results": payload.max_results,
            "tweet.fields": "public_metrics,created_at,author_id",
            "expansions": "author_id",
            "user.fields": "username",
        }
        if payload.since is not None:
            params["start_time"] = payload.since.astimezone(UTC).isoformat()
        return params

    def _parse_response(
        self,
        data: dict[str, Any],
        headers: Mapping[str, Any] | None = None,
    ) -> XSearchOutput:
        """Parse X API v2 response (and HTTP headers) into XSearchOutput."""
        # Map author_id -> @username from X API v2 includes.users expansion.
        users_by_id: dict[str, str] = {}
        includes = data.get("includes")
        if isinstance(includes, dict):
            raw_users = includes.get("users")
            if isinstance(raw_users, list):
                for user in raw_users:
                    if isinstance(user, dict) and "id" in user and "username" in user:
                        users_by_id[str(user["id"])] = str(user["username"])

        raw_hits = data.get("hits", data.get("data", []))
        hits: list[XSearchHit] = []
        for raw in raw_hits:
            metrics = raw.get("public_metrics", {}) or {}
            author_id = str(raw.get("author_id", ""))
            author_handle = str(raw.get("author_handle") or users_by_id.get(author_id, author_id))
            hit = XSearchHit(
                post_id=str(raw.get("post_id", raw.get("id", ""))),
                author_handle=author_handle,
                text=str(raw.get("text", "")),
                likes=int(raw.get("likes", metrics.get("like_count", 0))),
                reposts=int(raw.get("reposts", metrics.get("retweet_count", 0))),
                captured_at=self._parse_datetime(
                    raw.get("captured_at", raw.get("created_at", "")),
                ),
            )
            hits.append(hit)

        rate_limit_remaining = self._parse_rate_limit(data, headers)
        return XSearchOutput(
            hits=hits,
            rate_limit_remaining=rate_limit_remaining,
        )

    @staticmethod
    def _parse_rate_limit(
        data: dict[str, Any],
        headers: Mapping[str, Any] | None,
    ) -> int:
        """Read ``x-rate-limit-remaining`` from HTTP headers, else JSON body."""
        if headers is not None and hasattr(headers, "get"):
            header_val = headers.get("x-rate-limit-remaining")
            if isinstance(header_val, int) and not isinstance(header_val, bool):
                return header_val
            if isinstance(header_val, str) and header_val.strip().isdigit():
                return int(header_val.strip())
        return int(data.get("rate_limit_remaining", 0))

    @staticmethod
    def _parse_datetime(value: Any) -> datetime:  # noqa: ANN401
        """Parse a datetime into UTC, converting offsets instead of overwriting."""
        if isinstance(value, datetime):
            if value.tzinfo is not None:
                return value.astimezone(UTC)
            return value.replace(tzinfo=UTC)
        if isinstance(value, str) and value:
            dt = datetime.fromisoformat(value)
            if dt.tzinfo is not None:
                return dt.astimezone(UTC)
            return dt.replace(tzinfo=UTC)
        return datetime.now(UTC)

    def _make_auth_short_circuit_envelope(
        self,
        status_code: int,
        latency_ms: int,
        idempotency_key: str,
    ) -> ToolEnvelope[XSearchOutput]:
        """Build a fast non-retryable auth error envelope without hitting the network."""
        error_env = ErrorEnvelope(
            code="tool.x_search.auth_failed",
            message=(
                f"X search short-circuited after HTTP {status_code} auth failure for this token."
            ),
            severity="medium",
            retryable=False,
            occurred_at=datetime.now(UTC),
        )
        return ToolEnvelope[XSearchOutput](
            ok=False,
            error=error_env,
            attempts=1,
            cost=_ZERO_COST,
            latency_ms=latency_ms,
            idempotency_key=idempotency_key,
            tool_name=self.name,
            tool_version=self.version,
        )

    def _make_error_envelope(
        self,
        exc: Exception,
        attempts: int,
        latency_ms: int,
        idempotency_key: str,
    ) -> ToolEnvelope[XSearchOutput]:
        """Build an error ToolEnvelope from an exception."""
        code = "tool.x_search.unknown_error"
        retryable = False
        if isinstance(exc, httpx.HTTPStatusError):
            status = exc.response.status_code
            if status in _HTTP_AUTH_FAILURE_CODES:
                code = "tool.x_search.auth_failed"
            elif status == _HTTP_RATE_LIMITED:
                code, retryable = "tool.x_search.rate_limited", True
            elif status >= _HTTP_SERVER_ERROR:
                code, retryable = "tool.x_search.server_error", True
            elif status >= _HTTP_CLIENT_ERROR:
                code = "tool.x_search.client_error"
        elif isinstance(exc, httpx.ConnectError):
            code, retryable = "tool.x_search.connection_error", True
        elif isinstance(exc, httpx.TimeoutException):
            code, retryable = "tool.x_search.timeout", True
        error_env = ErrorEnvelope(
            code=code,
            message=str(exc)[:500],
            severity="high" if not retryable else "medium",
            retryable=retryable,
            occurred_at=datetime.now(UTC),
        )
        return ToolEnvelope[XSearchOutput](
            ok=False,
            error=error_env,
            attempts=attempts,
            cost=_ZERO_COST,
            latency_ms=latency_ms,
            idempotency_key=idempotency_key,
            tool_name=self.name,
            tool_version=self.version,
        )


# ---------------------------------------------------------------------------
# Backward-compatible stub (used by test_stubs.py)
# ---------------------------------------------------------------------------


class XSearchStub:
    """Stub adapter -- raises NotImplementedError."""

    name: ClassVar[str] = "x.search"
    version: ClassVar[str] = "1.0"
    input_model: ClassVar[type[XSearchInput]] = XSearchInput
    output_model: ClassVar[type[XSearchOutput]] = XSearchOutput
    is_idempotent: ClassVar[bool] = True
    idempotency_key_template: ClassVar[str] = "{thread_id}:x.search:{iteration}"

    async def __call__(
        self,
        payload: XSearchInput,
        *,
        idempotency_key: str,
    ) -> ToolEnvelope[XSearchOutput]:
        """Stub -- raises NotImplementedError."""
        raise NotImplementedError("not yet implemented")

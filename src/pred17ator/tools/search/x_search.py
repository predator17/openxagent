"""X (Twitter) Search tool adapter -- httpx-based implementation.

Implements Tool protocol for X v2 search API. Never raises on
errors -- returns error ToolEnvelope instead. Exports XSearchStub
for backward compatibility with existing stub tests.

References:
    - Doc #7 section 18 (Tool Protocol)
    - Doc #7 section 19.1 (X Search I/O)
"""

from __future__ import annotations

from datetime import UTC, datetime
import os
import time
from typing import Any, ClassVar

import httpx
import structlog

from pred17ator.models.base import CostBreakdown
from pred17ator.models.errors import ErrorEnvelope
from pred17ator.models.tools import (
    ToolEnvelope,
    XSearchHit,
    XSearchInput,
    XSearchOutput,
)

logger = structlog.get_logger(__name__)

_DEFAULT_BASE_URL = "https://api.x.com/2"
_DEFAULT_TIMEOUT_S = 30.0
_HTTP_RATE_LIMITED = 429
_HTTP_SERVER_ERROR = 500
_HTTP_CLIENT_ERROR = 400
_ZERO_COST = CostBreakdown(llm_usd=0.0, tools_usd=0.0, total_usd=0.0)


class XSearchTool:
    """X (Twitter) search tool using httpx async client.

    Args:
        base_url: X API base URL (default ``https://api.x.com/2``).
        timeout_s: HTTP request timeout in seconds.
        bearer_token: Bearer token for API auth.
    """

    name: ClassVar[str] = "x.search"
    version: ClassVar[str] = "1.0"
    input_model: ClassVar[type[XSearchInput]] = XSearchInput
    output_model: ClassVar[type[XSearchOutput]] = XSearchOutput
    is_idempotent: ClassVar[bool] = True
    idempotency_key_template: ClassVar[str] = "{thread_id}:x.search:{iteration}"

    def __init__(
        self,
        base_url: str = _DEFAULT_BASE_URL,
        timeout_s: float = _DEFAULT_TIMEOUT_S,
        bearer_token: str | None = None,
        proxy: str | None = None,
    ) -> None:
        """Initialise XSearchTool with httpx client.

        Args:
            base_url: X API base URL (default ``https://api.x.com/2``).
            timeout_s: HTTP request timeout in seconds.
            bearer_token: Bearer token for API auth.
            proxy: Optional proxy URL (e.g. ``http://127.0.0.1:8118``).
                When ``None``, falls back to the ``HTTPS_PROXY`` / ``HTTP_PROXY``
                env vars so the tool works behind an egress proxy without code
                changes. When neither is set, connects directly.
        """
        self._base_url = base_url
        self._timeout_s = timeout_s
        self._bearer_token = bearer_token if bearer_token is not None else ""
        # Resolve proxy: explicit arg > HTTPS_PROXY env > HTTP_PROXY env > none.
        resolved_proxy = proxy or os.environ.get("HTTPS_PROXY") or os.environ.get("HTTP_PROXY")
        client_kwargs: dict[str, Any] = {
            "base_url": self._base_url,
            "timeout": httpx.Timeout(self._timeout_s),
            "headers": self._build_headers(),
        }
        if resolved_proxy:
            client_kwargs["proxy"] = resolved_proxy
        self._client = httpx.AsyncClient(**client_kwargs)

    async def aclose(self) -> None:
        """Close the underlying httpx client."""
        await self._client.aclose()

    def _build_headers(self) -> dict[str, str]:
        """Build HTTP headers for X API requests."""
        headers: dict[str, str] = {
            "Content-Type": "application/json",
            "Accept": "application/json",
        }
        if self._bearer_token:
            headers["Authorization"] = f"Bearer {self._bearer_token}"
        return headers

    async def __call__(
        self,
        payload: XSearchInput,
        *,
        idempotency_key: str,
    ) -> ToolEnvelope[XSearchOutput]:
        """Execute X search; never raises, returns error envelope."""
        start = time.monotonic()
        attempts = 0
        try:
            attempts += 1
            output = await self._do_search(payload)
            latency_ms = int((time.monotonic() - start) * 1000)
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
        except Exception as exc:
            latency_ms = int((time.monotonic() - start) * 1000)
            logger.warning(
                "x_search_error",
                error=str(exc),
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
    ) -> XSearchOutput:
        """Execute the HTTP request and parse the response."""
        params = self._build_params(payload)
        response = await self._client.get(
            "/tweets/search/recent",
            params=params,
        )
        response.raise_for_status()
        return self._parse_response(response.json())

    def _build_params(
        self,
        payload: XSearchInput,
    ) -> dict[str, Any]:
        """Build query parameters from XSearchInput."""
        params: dict[str, Any] = {
            "query": payload.query,
            "max_results": payload.max_results,
        }
        if payload.since is not None:
            params["start_time"] = payload.since.isoformat()
        return params

    def _parse_response(
        self,
        data: dict[str, Any],
    ) -> XSearchOutput:
        """Parse X API response into XSearchOutput."""
        raw_hits = data.get("hits", data.get("data", []))
        hits: list[XSearchHit] = []
        for raw in raw_hits:
            metrics = raw.get("public_metrics", {})
            hit = XSearchHit(
                post_id=str(
                    raw.get("post_id", raw.get("id", "")),
                ),
                author_handle=str(
                    raw.get(
                        "author_handle",
                        raw.get("author_id", ""),
                    ),
                ),
                text=str(raw.get("text", "")),
                likes=int(
                    raw.get(
                        "likes",
                        metrics.get("like_count", 0),
                    ),
                ),
                reposts=int(
                    raw.get(
                        "reposts",
                        metrics.get("retweet_count", 0),
                    ),
                ),
                captured_at=self._parse_datetime(
                    raw.get(
                        "captured_at",
                        raw.get("created_at", ""),
                    ),
                ),
            )
            hits.append(hit)
        return XSearchOutput(
            hits=hits,
            rate_limit_remaining=int(
                data.get("rate_limit_remaining", 0),
            ),
        )

    @staticmethod
    def _parse_datetime(value: Any) -> datetime:  # noqa: ANN401
        """Parse a datetime from various formats."""
        if isinstance(value, datetime):
            return value
        if isinstance(value, str) and value:
            return datetime.fromisoformat(value).replace(
                tzinfo=UTC,
            )
        return datetime.now(UTC)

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
            if status == _HTTP_RATE_LIMITED:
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

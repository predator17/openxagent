"""Grok 4.7 native live X Search client via OpenRouter Responses API.

Calls ``POST https://openrouter.ai/api/v1/responses`` with the native
``openrouter:web_search`` server tool (``engine: "native"``, ``x_search``)
on ``x-ai/grok-4.7``, parses structured X posts and ``url_citation``
annotations into validated :class:`~openxagent.models.tools.XSearchHit`
records, enforces pre-flight budget checks, and records authoritative
``usage.cost`` directly into ``CostTracker``.

References:
    - OpenRouter Responses API + native ``openrouter:web_search`` ``x_search``
    - Doc #7 section 19.1 (X Search I/O)
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
import hashlib
import json
import math
import os
import re
import time
from typing import Any

import httpx
import structlog

from openxagent.models.activity import emit_activity
from openxagent.models.tools import XSearchHit
from openxagent.settings import resolve_openrouter_api_key as _settings_resolve_openrouter_api_key
from openxagent.tools.search._query_util import compact_x_query

logger = structlog.get_logger(__name__)

DEFAULT_GROK_X_SEARCH_MODEL = "x-ai/grok-4.7"
OPENROUTER_RESPONSES_URL = "https://openrouter.ai/api/v1/responses"

_DEFAULT_TIMEOUT_S = 60.0
_DEFAULT_MAX_OUTPUT_TOKENS = 2000
_DEFAULT_MAX_TOOL_CALLS = 2
_DEFAULT_LOOKBACK_DAYS = 14
_MAX_PROMPT_POSTS = 10
_MAX_X_HANDLES = 20
_FALLBACK_IN_USD_PER_1M = 2.00
_FALLBACK_OUT_USD_PER_1M = 6.00
_FALLBACK_SEARCH_CALL_USD = 0.005

_STATUS_URL_RE = re.compile(
    r"https?://(?:x\.com|twitter\.com)/(?P<handle>[^/\s?#]+)/status/(?P<id>\d+)",
    re.IGNORECASE,
)
_THINKING_BLOCK_RE = re.compile(
    r"<(?:thinking|thought)>.*?</(?:thinking|thought)>",
    re.IGNORECASE | re.DOTALL,
)
_CODE_FENCE_RE = re.compile(r"```(?:json)?\s*(.*?)\s*```", re.IGNORECASE | re.DOTALL)

# Alias for callers referencing XTweet semantically.
XTweet = XSearchHit


@dataclass(frozen=True)
class GrokXSearchResult:
    """Structured result returned by :class:`GrokXSearchClient`.

    Attributes:
        hits: Parsed live X posts as validated :class:`XSearchHit` models.
        model: OpenRouter model slug used for the search call.
        cost_usd: Authoritative USD cost reported by OpenRouter ``usage.cost``.
        prompt_tokens: Input tokens billed for the request.
        completion_tokens: Output tokens billed (including reasoning).
        reasoning_tokens: Reasoning tokens reported in output token details.
        latency_ms: End-to-end HTTP call latency in milliseconds.
        citations: Deduplicated X post URLs extracted from posts and citations.
        raw_text: Raw assistant output text from the Responses API message.
    """

    hits: list[XSearchHit]
    model: str
    cost_usd: float
    prompt_tokens: int = 0
    completion_tokens: int = 0
    reasoning_tokens: int = 0
    latency_ms: int = 0
    citations: list[str] = field(default_factory=list)
    raw_text: str = ""

    @property
    def tweets(self) -> list[XSearchHit]:
        """Alias for ``hits``."""
        return self.hits


def resolve_openrouter_api_key(explicit: str | None = None) -> str | None:
    """Resolve explicit or environment OpenRouter API key without logging secrets."""
    return _settings_resolve_openrouter_api_key(explicit=explicit)


def resolve_grok_model(explicit: str | None = None) -> str:
    """Resolve the Grok X-search model slug from explicit arg, env, or default."""
    if explicit and explicit.strip():
        return explicit.strip()
    env_model = (
        os.environ.get("OPENXAGENT_GROK_X_SEARCH_MODEL", "").strip()  # noqa: TID251
        or os.environ.get("PRED17_GROK_X_SEARCH_MODEL", "").strip()  # noqa: TID251
    )
    return env_model or DEFAULT_GROK_X_SEARCH_MODEL


def _as_non_negative_float(value: Any) -> float | None:  # noqa: ANN401
    """Coerce *value* to a finite non-negative float, rejecting booleans/NaN."""
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        fval = float(value)
        if math.isfinite(fval) and fval >= 0.0:
            return fval
    if isinstance(value, str):
        try:
            fval = float(value.strip())
        except ValueError:
            return None
        if math.isfinite(fval) and fval >= 0.0:
            return fval
    return None


def _safe_non_negative_int(value: Any) -> int:  # noqa: ANN401
    """Coerce *value* to a non-negative integer, returning ``0`` on invalid input."""
    fval = _as_non_negative_float(value)
    return int(fval) if fval is not None else 0


def _parse_datetime(value: Any) -> datetime:  # noqa: ANN401
    """Parse an ISO-8601 timestamp string or datetime into timezone-aware UTC."""
    if isinstance(value, datetime):
        return value.astimezone(UTC) if value.tzinfo is not None else value.replace(tzinfo=UTC)
    if isinstance(value, str) and value.strip():
        raw = value.strip()
        if raw.endswith("Z"):
            raw = raw[:-1] + "+00:00"
        try:
            dt = datetime.fromisoformat(raw)
        except ValueError:
            return datetime.now(UTC)
        return dt.astimezone(UTC) if dt.tzinfo is not None else dt.replace(tzinfo=UTC)
    return datetime.now(UTC)


def _extract_status_from_url(url: str) -> tuple[str, str]:
    """Return ``(handle, status_id)`` from an X/Twitter status URL, or empty strings."""
    match = _STATUS_URL_RE.search(url)
    if not match:
        return "", ""
    handle = match.group("handle").lstrip("@").strip()
    if handle.lower() == "i":
        handle = ""
    return handle, match.group("id")


def _extract_json_payload(raw_text: str) -> Any:  # noqa: ANN401
    """Extract and parse a JSON object or list from assistant output text."""
    cleaned = _THINKING_BLOCK_RE.sub("", raw_text).strip()
    if not cleaned:
        return None
    fence_match = _CODE_FENCE_RE.search(cleaned)
    if fence_match:
        cleaned = fence_match.group(1).strip()
    for candidate in _json_candidates(cleaned):
        try:
            return json.loads(candidate)
        except json.JSONDecodeError:
            continue
    return None


def _json_candidates(text: str) -> list[str]:
    """Generate ordered JSON substring candidates from raw model output."""
    candidates = [text]
    first_obj = text.find("{")
    last_obj = text.rfind("}")
    if first_obj != -1 and last_obj > first_obj:
        candidates.append(text[first_obj : last_obj + 1])
    first_arr = text.find("[")
    last_arr = text.rfind("]")
    if first_arr != -1 and last_arr > first_arr:
        candidates.append(text[first_arr : last_arr + 1])
    return candidates


def _extract_output_text_and_annotations(
    data: dict[str, Any],
) -> tuple[str, list[tuple[str, str]]]:
    """Read assistant output text and ``(url, title)`` citations from Responses JSON."""
    text_parts: list[str] = []
    annotations: list[tuple[str, str]] = []
    output_items = data.get("output")
    if not isinstance(output_items, list):
        return "", []

    for item in output_items:
        if not isinstance(item, dict) or item.get("type") != "message":
            continue
        content = item.get("content")
        if not isinstance(content, list):
            continue
        for part in content:
            if not isinstance(part, dict):
                continue
            part_text = part.get("text")
            if isinstance(part_text, str) and part_text:
                text_parts.append(part_text)
            _collect_part_annotations(part.get("annotations"), annotations)

    return "\n".join(text_parts).strip(), annotations


def _collect_part_annotations(
    raw_annotations: Any,  # noqa: ANN401
    sink: list[tuple[str, str]],
) -> None:
    """Append ``(url, title)`` entries from ``url_citation`` annotations into *sink*."""
    if not isinstance(raw_annotations, list):
        return
    for ann in raw_annotations:
        if not isinstance(ann, dict) or ann.get("type") != "url_citation":
            continue
        nested = ann.get("url_citation")
        source = nested if isinstance(nested, dict) else ann
        url = str(source.get("url", "")).strip()
        title = str(source.get("title", "")).strip()
        if url:
            sink.append((url, title))


def _raw_posts_from_parsed(parsed: Any) -> list[dict[str, Any]]:  # noqa: ANN401
    """Extract a list of post dicts from parsed JSON."""
    if isinstance(parsed, list):
        return [item for item in parsed if isinstance(item, dict)]
    if isinstance(parsed, dict):
        for key in ("posts", "tweets", "hits", "data"):
            val = parsed.get(key)
            if isinstance(val, list):
                return [item for item in val if isinstance(item, dict)]
    return []


def _normalize_post_dict(
    raw: dict[str, Any],
    *,
    citation_by_id: dict[str, str],
    fallback_citations: list[tuple[str, str]],
) -> tuple[XSearchHit | None, str]:
    """Convert one parsed post dict into ``(XSearchHit | None, citation_url)``."""
    text = str(raw.get("text") or raw.get("content") or raw.get("body") or "").strip()
    if not text:
        return None, ""

    url = str(raw.get("url") or raw.get("post_url") or raw.get("link") or "").strip()
    url_handle, url_id = _extract_status_from_url(url)

    raw_id = str(raw.get("post_id") or raw.get("id") or raw.get("tweet_id") or "").strip()
    post_id = raw_id if raw_id.isdigit() else (url_id or raw_id)
    if not post_id and fallback_citations:
        fb_url, _ = fallback_citations.pop(0)
        fb_handle, fb_id = _extract_status_from_url(fb_url)
        if fb_id:
            post_id = fb_id
            url = url or fb_url
            url_handle = url_handle or fb_handle

    if not url and post_id and post_id in citation_by_id:
        url = citation_by_id[post_id]
        if not url_handle:
            url_handle, _ = _extract_status_from_url(url)

    raw_handle = str(
        raw.get("author_handle")
        or raw.get("handle")
        or raw.get("username")
        or raw.get("author")
        or ""
    )
    author_handle = raw_handle.lstrip("@").strip() or url_handle or "x_user"

    if not post_id:
        digest = hashlib.sha256(f"{author_handle}:{text}".encode()).hexdigest()[:12]
        post_id = f"grok_{digest}"

    hit = XSearchHit(
        post_id=post_id,
        author_handle=author_handle,
        text=text,
        likes=_safe_non_negative_int(raw.get("likes", raw.get("like_count", 0))),
        reposts=_safe_non_negative_int(
            raw.get("reposts", raw.get("retweet_count", raw.get("retweets", 0)))
        ),
        captured_at=_parse_datetime(
            raw.get("created_at") or raw.get("captured_at") or raw.get("timestamp")
        ),
    )
    canonical_url = url or (
        f"https://x.com/{author_handle}/status/{post_id}" if post_id.isdigit() else ""
    )
    return hit, canonical_url


def _parse_responses_output(
    data: dict[str, Any],
    *,
    limit: int,
) -> tuple[list[XSearchHit], list[str], str]:
    """Parse ``output`` JSON and ``url_citation`` annotations into ``(hits, citations, raw)``."""
    raw_text, annotations = _extract_output_text_and_annotations(data)
    citation_by_id: dict[str, str] = {}
    status_annotations: list[tuple[str, str]] = []
    citations: list[str] = []
    seen_urls: set[str] = set()

    for url, title in annotations:
        if url not in seen_urls:
            seen_urls.add(url)
            citations.append(url)
        _, status_id = _extract_status_from_url(url)
        if status_id:
            citation_by_id.setdefault(status_id, url)
            status_annotations.append((url, title))

    parsed = _extract_json_payload(raw_text)
    raw_posts = _raw_posts_from_parsed(parsed)
    fallback_pool = list(status_annotations)

    hits: list[XSearchHit] = []
    seen_ids: set[str] = set()
    for raw_post in raw_posts:
        if len(hits) >= limit:
            break
        hit, post_url = _normalize_post_dict(
            raw_post,
            citation_by_id=citation_by_id,
            fallback_citations=fallback_pool,
        )
        if hit is None or hit.post_id in seen_ids:
            continue
        seen_ids.add(hit.post_id)
        hits.append(hit)
        if post_url and post_url not in seen_urls:
            seen_urls.add(post_url)
            citations.append(post_url)

    # Fallback: synthesise minimal hits from verified status annotations if JSON yielded none.
    if not hits and status_annotations:
        for url, title in status_annotations:
            if len(hits) >= limit:
                break
            handle, status_id = _extract_status_from_url(url)
            if not status_id or status_id in seen_ids:
                continue
            seen_ids.add(status_id)
            hits.append(
                XSearchHit(
                    post_id=status_id,
                    author_handle=handle or "x_user",
                    text=title or url,
                    likes=0,
                    reposts=0,
                    captured_at=datetime.now(UTC),
                )
            )

    return hits, citations, raw_text


def _extract_usage_and_cost(data: dict[str, Any]) -> tuple[int, int, int, float]:
    """Read ``(prompt_tokens, completion_tokens, reasoning_tokens, cost_usd)``."""
    usage = data.get("usage")
    if not isinstance(usage, dict):
        return 0, 0, 0, 0.0

    prompt_tokens = _safe_non_negative_int(usage.get("input_tokens", usage.get("prompt_tokens", 0)))
    completion_tokens = _safe_non_negative_int(
        usage.get("output_tokens", usage.get("completion_tokens", 0))
    )
    out_details = usage.get("output_tokens_details") or usage.get("completion_tokens_details") or {}
    reasoning_tokens = (
        _safe_non_negative_int(out_details.get("reasoning_tokens", 0))
        if isinstance(out_details, dict)
        else 0
    )

    cost_usd = _as_non_negative_float(usage.get("cost"))
    if cost_usd is None:
        details = usage.get("cost_details")
        if isinstance(details, dict):
            cost_usd = _as_non_negative_float(details.get("upstream_inference_cost"))
    if cost_usd is None:
        token_cost = (
            prompt_tokens * _FALLBACK_IN_USD_PER_1M + completion_tokens * _FALLBACK_OUT_USD_PER_1M
        ) / 1_000_000.0
        cost_usd = token_cost + _FALLBACK_SEARCH_CALL_USD

    return prompt_tokens, completion_tokens, reasoning_tokens, cost_usd


def _build_search_prompt(query: str, limit: int) -> str:
    """Build a concise structured prompt for Grok 4.7 native X Search."""
    return (
        f"Search X (Twitter) for up to {limit} recent real posts matching: {query}\n"
        "Return ONLY a strict JSON object with no prose and no markdown fences:\n"
        '{"posts": [{"post_id": "<numeric status id>", '
        '"author_handle": "<handle without @>", '
        '"text": "<post text excerpt, <=280 chars>", '
        '"url": "https://x.com/<handle>/status/<id>", '
        '"created_at": "<ISO-8601 UTC timestamp>", '
        '"likes": <int>, "reposts": <int>, "replies": <int>}]}\n'
        "Only include real posts returned by your X search tool. "
        'Never fabricate IDs, handles, or URLs. If no posts match, return {"posts": []}.'
    )


def _clean_handles(handles: list[str]) -> list[str]:
    """Normalise and cap handle filters to OpenRouter's 20-handle limit."""
    cleaned: list[str] = []
    for raw in handles:
        h = raw.lstrip("@").strip()
        if h:
            cleaned.append(h)
        if len(cleaned) >= _MAX_X_HANDLES:
            break
    return cleaned


class GrokXSearchClient:
    """Async OpenRouter Responses API client for Grok 4.7 native X Search.

    Args:
        api_key: OpenRouter API key (falls back to ``OPENXAGENT_OPENROUTER_API_KEY``,
            ``PRED17_OPENROUTER_API_KEY``, or ``OPENROUTER_API_KEY``). Never logged.
        model: OpenRouter model slug (defaults to ``OPENXAGENT_GROK_X_SEARCH_MODEL``
            or ``"x-ai/grok-4.7"``).
        base_url: Responses API endpoint URL.
        timeout_s: Request timeout in seconds.
        max_output_tokens: Output token budget for Grok responses.
        max_tool_calls: Maximum server-side X search tool calls per request.
        proxy: Optional egress HTTP/HTTPS proxy URL.
        cost_tracker: Optional CostTracker for pre-flight budget guard & ledger.
        thread_id: Optional campaign thread ID for cost attribution.
        client: Optional injected ``httpx.AsyncClient`` (primarily for tests).
    """

    def __init__(
        self,
        *,
        api_key: str | None = None,
        model: str | None = None,
        base_url: str = OPENROUTER_RESPONSES_URL,
        timeout_s: float = _DEFAULT_TIMEOUT_S,
        max_output_tokens: int = _DEFAULT_MAX_OUTPUT_TOKENS,
        max_tool_calls: int = _DEFAULT_MAX_TOOL_CALLS,
        proxy: str | None = None,
        cost_tracker: Any | None = None,  # noqa: ANN401
        thread_id: str | None = None,
        client: httpx.AsyncClient | None = None,
    ) -> None:
        """Initialise the Grok 4.7 X Search client."""
        self._api_key = resolve_openrouter_api_key(api_key)
        self._model = resolve_grok_model(model)
        self._base_url = base_url
        self._timeout_s = timeout_s
        self._max_output_tokens = max_output_tokens
        self._max_tool_calls = max_tool_calls
        self._cost_tracker = cost_tracker
        self._thread_id = thread_id
        self._owns_client = client is None

        if client is not None:
            self._client = client
        else:
            resolved_proxy = (
                proxy
                or os.environ.get("HTTPS_PROXY")  # noqa: TID251
                or os.environ.get("HTTP_PROXY")  # noqa: TID251
            )
            client_kwargs: dict[str, Any] = {"timeout": httpx.Timeout(self._timeout_s)}
            if resolved_proxy:
                client_kwargs["proxy"] = resolved_proxy
            self._client = httpx.AsyncClient(**client_kwargs)

    @property
    def model(self) -> str:
        """Return the configured OpenRouter Grok model slug."""
        return self._model

    @property
    def is_configured(self) -> bool:
        """Return ``True`` when an OpenRouter API key is available."""
        return bool(self._api_key)

    def bind_context(
        self,
        *,
        cost_tracker: Any | None = None,  # noqa: ANN401
        thread_id: str | None = None,
    ) -> None:
        """Attach missing cost-tracker or thread context without overwriting explicit values."""
        if self._cost_tracker is None and cost_tracker is not None:
            self._cost_tracker = cost_tracker
        if self._thread_id is None and thread_id is not None:
            self._thread_id = thread_id

    async def aclose(self) -> None:
        """Close the underlying ``httpx.AsyncClient`` if owned by this instance."""
        if self._owns_client:
            await self._client.aclose()

    async def __aenter__(self) -> GrokXSearchClient:
        """Enter async context manager returning *self*."""
        return self

    async def __aexit__(self, *_exc: object) -> None:
        """Close owned HTTP client on context exit."""
        await self.aclose()

    def _build_headers(self) -> dict[str, str]:
        """Build OpenRouter request headers (never logs API keys)."""
        return {
            "Authorization": f"Bearer {self._api_key or ''}",
            "Content-Type": "application/json",
            "Accept": "application/json",
            "HTTP-Referer": "https://openxagent.local",
            "X-Title": "openxagent",
        }

    def _build_payload(
        self,
        *,
        query: str,
        limit: int,
        from_date: str | None,
        to_date: str | None,
        since: datetime | None,
        allowed_x_handles: list[str] | None,
        excluded_x_handles: list[str] | None,
    ) -> dict[str, Any]:
        """Construct the verified OpenRouter ``/api/v1/responses`` payload."""
        if allowed_x_handles and excluded_x_handles:
            msg = "allowed_x_handles and excluded_x_handles are mutually exclusive"
            raise ValueError(msg)

        resolved_from = from_date
        if resolved_from is None:
            base_dt = (
                since.astimezone(UTC)
                if since is not None
                else (datetime.now(UTC) - timedelta(days=_DEFAULT_LOOKBACK_DAYS))
            )
            resolved_from = base_dt.strftime("%Y-%m-%d")

        x_search_params: dict[str, Any] = {"from_date": resolved_from}
        if to_date is not None:
            x_search_params["to_date"] = to_date
        if allowed_x_handles:
            cleaned_allowed = _clean_handles(allowed_x_handles)
            if cleaned_allowed:
                x_search_params["allowed_x_handles"] = cleaned_allowed
        elif excluded_x_handles:
            cleaned_excluded = _clean_handles(excluded_x_handles)
            if cleaned_excluded:
                x_search_params["excluded_x_handles"] = cleaned_excluded

        return {
            "model": self._model,
            "input": _build_search_prompt(query, limit),
            "reasoning": {"effort": "low"},
            "max_output_tokens": self._max_output_tokens,
            "max_tool_calls": self._max_tool_calls,
            "tools": [
                {
                    "type": "openrouter:web_search",
                    "parameters": {
                        "engine": "native",
                        "x_search": x_search_params,
                    },
                }
            ],
        }

    def _preflight_budget_check(self, thread_id: str | None) -> None:
        """Enforce pre-flight budget check before issuing any paid OpenRouter request."""
        if self._cost_tracker is not None and thread_id is not None:
            self._cost_tracker.check_budget(thread_id)

    def _record_cost(
        self,
        *,
        thread_id: str | None,
        agent: str,
        cost_usd: float,
        prompt_tokens: int,
        completion_tokens: int,
        latency_ms: int,
    ) -> None:
        """Record authoritative OpenRouter cost into ``cost_tracker`` (if configured)."""
        if self._cost_tracker is None or thread_id is None:
            return
        try:
            self._cost_tracker.record_call(
                thread_id=thread_id,
                agent=agent,
                model=self._model,
                modality="text",
                prompt_tokens=prompt_tokens,
                completion_tokens=completion_tokens,
                cost_usd=cost_usd,
                latency_ms=latency_ms,
            )
        except TypeError:
            self._cost_tracker.record_call(
                thread_id=thread_id,
                agent=agent,
                cost_usd=cost_usd,
            )

    async def search(
        self,
        query: str,
        *,
        max_results: int = _MAX_PROMPT_POSTS,
        from_date: str | None = None,
        to_date: str | None = None,
        since: datetime | None = None,
        allowed_x_handles: list[str] | None = None,
        excluded_x_handles: list[str] | None = None,
        thread_id: str | None = None,
        agent: str = "x_search",
    ) -> GrokXSearchResult:
        """Execute a live X search via Grok 4.7 and return parsed posts with cost metadata.

        Raises:
            RuntimeError: If no OpenRouter API key is configured.
            BudgetExceededError: If pre-flight or post-call budget cap is exceeded.
            httpx.HTTPError: On HTTP/network transport failures.
        """
        if not self._api_key:
            msg = "OpenRouter API key is required for Grok 4.7 X Search"
            raise RuntimeError(msg)

        effective_thread_id = thread_id or self._thread_id
        self._preflight_budget_check(effective_thread_id)

        compact_query = compact_x_query(query)
        limit = max(1, min(int(max_results), _MAX_PROMPT_POSTS))
        payload = self._build_payload(
            query=compact_query,
            limit=limit,
            from_date=from_date,
            to_date=to_date,
            since=since,
            allowed_x_handles=allowed_x_handles,
            excluded_x_handles=excluded_x_handles,
        )

        emit_activity(
            "tool_call",
            "Searching live X via Grok 4.7",
            detail=compact_query,
            meta={
                "tool": "x.search",
                "backend": "grok",
                "model": self._model,
                "query": compact_query,
                "max_results": limit,
            },
        )

        start = time.monotonic()
        response = await self._client.post(
            self._base_url,
            headers=self._build_headers(),
            json=payload,
        )
        response.raise_for_status()
        data = response.json()
        latency_ms = int((time.monotonic() - start) * 1000)

        hits, citations, raw_text = _parse_responses_output(
            data if isinstance(data, dict) else {},
            limit=limit,
        )
        prompt_tokens, completion_tokens, reasoning_tokens, cost_usd = _extract_usage_and_cost(
            data if isinstance(data, dict) else {}
        )

        self._record_cost(
            thread_id=effective_thread_id,
            agent=agent,
            cost_usd=cost_usd,
            prompt_tokens=prompt_tokens,
            completion_tokens=completion_tokens,
            latency_ms=latency_ms,
        )

        emit_activity(
            "tool_result",
            f"Grok 4.7 returned {len(hits)} live X posts",
            detail=f"{compact_query} · {latency_ms}ms · ${cost_usd:.4f}",
            meta={
                "tool": "x.search",
                "backend": "grok",
                "model": self._model,
                "query": compact_query,
                "tweet_count": len(hits),
                "cost_usd": cost_usd,
                "latency_ms": latency_ms,
                "x_search_degraded": False,
            },
        )

        logger.debug(
            "grok_x_search_complete",
            model=self._model,
            query=compact_query,
            tweet_count=len(hits),
            cost_usd=round(cost_usd, 6),
            latency_ms=latency_ms,
        )

        return GrokXSearchResult(
            hits=hits,
            model=self._model,
            cost_usd=cost_usd,
            prompt_tokens=prompt_tokens,
            completion_tokens=completion_tokens,
            reasoning_tokens=reasoning_tokens,
            latency_ms=latency_ms,
            citations=citations,
            raw_text=raw_text,
        )

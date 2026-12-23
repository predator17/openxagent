"""X (Twitter) Publisher adapter — native async X API v2 + honest dry-run + fail-closed.

Supports two explicit modes on ``PublishRequest.dry_run``:
- ``dry_run=True``: validates the X thread (post count, 280-char limits,
  safety approval) without calling X API or mutating the side-effect ledger,
  and returns an honest ``PublishReceipt(status="dry_run_ok")``.
- ``dry_run=False``: enforces durable ``SideEffectLedger`` idempotency
  (BR-11/AT-105), posts the thread via injected ``post_fn`` or native async
  ``httpx.AsyncClient`` against X API v2 (``POST /2/media/upload`` for images,
  chunked REST ``/2/media/upload/initialize``, ``/{media_id}/append``,
  ``/{media_id}/finalize``, and ``GET /2/media/upload?command=STATUS`` for
  videos, plus ``POST /2/tweets`` for thread chaining), and raises
  ``CredentialsMissingError`` if User-Context write credentials are absent
  (NEVER fabricates ``"published"`` and NEVER falls back to App-Only bearer).

References:
    - PRD §Tech Stack (X)
    - Doc #4 F-10
    - Doc #7 §19.3 (Publisher adapters)
"""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime
from pathlib import Path
import time
from typing import TYPE_CHECKING, Any, ClassVar
from urllib.parse import quote, unquote, urlparse
from uuid import uuid4

import structlog

from openxagent.models.activity import emit_activity
from openxagent.models.base import CostBreakdown, TraceMetadata
from openxagent.models.errors import CredentialsMissingError, ErrorEnvelope
from openxagent.models.publisher import PublishReceipt
from openxagent.models.tools import (
    PublisherInput,
    PublisherOutputEnvelope,
    ToolEnvelope,
)
from openxagent.tools.publishing.x_oauth import (
    X_API_BASE_URL,
    XOAuthError,
    XTokenStore,
    XWriteAuth,
    build_x_http_client,
    format_x_http_error,
    missing_oauth1_env_vars,
    resolve_x_token_store_path,
    resolve_x_write_auth,
)

if TYPE_CHECKING:
    from collections.abc import Awaitable, Callable, Sequence

    import httpx

    from openxagent.models.publisher import PublishRequest
    from openxagent.models.visual import VisualAsset

logger = structlog.get_logger(__name__)

X_MEDIA_UPLOAD_URL = f"{X_API_BASE_URL}/2/media/upload"
X_MEDIA_INIT_URL = f"{X_MEDIA_UPLOAD_URL}/initialize"
X_TWEETS_URL = f"{X_API_BASE_URL}/2/tweets"

_X_MAX_CHARS = 280
_MAX_MEDIA_PER_TWEET = 4
_VIDEO_CHUNK_BYTES = 2 * 1024 * 1024  # Strictly < 4 MB per X chunked APPEND limit
_VIDEO_POLL_MAX_INTERVAL_S = 5.0
_VIDEO_POLL_TIMEOUT_S = 180.0
_DEFAULT_HTTP_TIMEOUT_S = 60.0
_HTTP_OK_MIN = 200
_HTTP_OK_MAX = 299
_HTTP_UNAUTHORIZED = 401
_HTTP_PAYMENT_REQUIRED = 402
_HTTP_FORBIDDEN = 403
_HTTP_TOO_MANY_REQUESTS = 429
_HTTP_SERVER_ERROR_MIN = 500

_SUPPORTED_IMAGE_MIMES: frozenset[str] = frozenset(
    {"image/png", "image/jpeg", "image/webp", "image/gif"}
)
_SUPPORTED_VIDEO_MIMES: frozenset[str] = frozenset({"video/mp4"})


class _XApiHttpError(RuntimeError):
    """Structured X API v2 HTTP error carrying status code, error code, and retryability."""

    def __init__(
        self,
        message: str,
        *,
        status_code: int,
        error_code: str = "tool.publisher.x.failed",
        retryable: bool = False,
    ) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.error_code = error_code
        self.retryable = retryable


def _trace(latency_ms: int = 1) -> TraceMetadata:
    """Build a minimal TraceMetadata for publish receipts."""
    return TraceMetadata(
        run_id=uuid4(),
        node_name="publisher",
        iteration=0,
        cost=CostBreakdown(llm_usd=0.0, total_usd=0.0),
        latency_ms=max(0, latency_ms),
    )


def _file_uri_to_path(uri: str) -> Path | None:
    """Convert a ``file://`` URI or local path string to a ``Path``, else ``None``.

    Supports legacy checkpoint URIs pointing to relative ``drafts/...`` by
    falling back to ``data/drafts/...`` when the root ``drafts/...`` file does
    not exist on disk.
    """
    path: Path | None = None
    if uri.startswith("file://"):
        parsed = urlparse(uri)
        path = Path(unquote(parsed.path))
    elif "://" not in uri and uri.strip():
        path = Path(uri)
    if path is None:
        return None
    if not path.is_file() and not path.is_absolute() and path.parts and path.parts[0] == "drafts":
        migrated = Path("data") / path
        if migrated.is_file():
            return migrated
    return path


def _read_file_bytes(path: Path) -> bytes:
    """Read raw file bytes synchronously (called via ``asyncio.to_thread``)."""
    return path.read_bytes()


def _read_file_chunks(path: Path, chunk_bytes: int) -> tuple[list[bytes], int]:
    """Read a binary file into bounded chunks (called via ``asyncio.to_thread``)."""
    chunks: list[bytes] = []
    total = 0
    with path.open("rb") as handle:
        while True:
            chunk = handle.read(chunk_bytes)
            if not chunk:
                break
            chunks.append(chunk)
            total += len(chunk)
    return chunks, total


def _filter_existing_assets(
    assets: Sequence[VisualAsset],
) -> tuple[list[VisualAsset], dict[str, Path]]:
    """Keep only visual assets backed by existing local files (via ``asyncio.to_thread``)."""
    existing: list[VisualAsset] = []
    paths_by_id: dict[str, Path] = {}
    for asset in assets:
        path = _file_uri_to_path(asset.uri)
        if path is not None and path.is_file():
            existing.append(asset)
            paths_by_id[str(asset.asset_id)] = path
    return existing, paths_by_id


def _split_supported_assets(
    assets: Sequence[VisualAsset],
    num_tweets: int,
) -> tuple[list[tuple[int, VisualAsset]], list[tuple[int, VisualAsset]]]:
    """Partition *assets* into ``(videos, images)`` clamped to ``[0, num_tweets - 1]``."""
    videos: list[tuple[int, VisualAsset]] = []
    images: list[tuple[int, VisualAsset]] = []
    for asset in assets:
        raw_idx = asset.attached_tweet_index if asset.attached_tweet_index is not None else 0
        idx = max(0, min(raw_idx, num_tweets - 1))
        supported = _SUPPORTED_VIDEO_MIMES if asset.kind == "video" else _SUPPORTED_IMAGE_MIMES
        if asset.mime_type not in supported:
            logger.warning(
                "x_media_unsupported_mime",
                kind=asset.kind,
                mime_type=asset.mime_type,
            )
            continue
        if asset.kind == "video":
            videos.append((idx, asset))
        else:
            images.append((idx, asset))
    return videos, images


def _find_compatible_slot(
    preferred_idx: int,
    num_tweets: int,
    *,
    video_tweets: set[int],
    assigned: dict[int, list[VisualAsset]],
    is_video: bool,
) -> int | None:
    """Find the preferred or next compatible tweet index for an image or video."""
    candidates = [preferred_idx, *range(preferred_idx + 1, num_tweets), *range(0, preferred_idx)]
    for slot in candidates:
        if slot in video_tweets:
            continue
        if is_video or len(assigned.get(slot, [])) < _MAX_MEDIA_PER_TWEET:
            return slot
    return None


def _assign_media_to_tweets(
    assets: Sequence[VisualAsset],
    num_tweets: int,
) -> dict[int, list[VisualAsset]]:
    """Assign visual assets to tweet indices enforcing X's strict media attachment rules.

    X API v2 enforces that each tweet may attach **EITHER** 1 video **OR** 1-4 images,
    NEVER both. Rules applied:
      1. Videos are placed first (at most 1 video per tweet).
      2. Images respect ``asset.attached_tweet_index`` when that tweet has no video and
         fewer than 4 images.
      3. If an image targets a tweet that already has a video (or already has 4 images),
         the image is moved to the next available tweet index without a video.
      4. If no compatible tweet slot exists (e.g. single-tweet post with both video and
         images), the video is kept and conflicting images are dropped with a warning -
         NEVER crashing with HTTP 400.
      5. Unsupported MIME types (e.g. ``image/svg+xml``) are skipped with a warning.
    """
    if num_tweets <= 0 or not assets:
        return {}

    videos, images = _split_supported_assets(assets, num_tweets)
    assigned: dict[int, list[VisualAsset]] = {}
    video_tweets: set[int] = set()

    for idx, video in videos:
        slot = _find_compatible_slot(
            idx,
            num_tweets,
            video_tweets=video_tweets,
            assigned=assigned,
            is_video=True,
        )
        if slot is None:
            logger.warning("x_video_dropped_no_slot", tweet_index=idx)
            continue
        if slot != idx:
            logger.warning("x_video_reassigned", from_tweet=idx, to_tweet=slot)
        assigned[slot] = [video]
        video_tweets.add(slot)

    for idx, image in images:
        slot = _find_compatible_slot(
            idx,
            num_tweets,
            video_tweets=video_tweets,
            assigned=assigned,
            is_video=False,
        )
        if slot is None:
            logger.warning(
                "x_media_dropped_conflict",
                tweet_index=idx,
                reason="single_tweet_prefers_video" if num_tweets == 1 else "no_available_slot",
            )
            continue
        if slot != idx:
            logger.warning(
                "x_media_reassigned",
                from_tweet=idx,
                to_tweet=slot,
                reason="video_conflict" if idx in video_tweets else "max_images_per_tweet",
            )
        assigned.setdefault(slot, []).append(image)

    return {k: assigned[k] for k in sorted(assigned) if assigned[k]}


def _extract_media_id(payload: dict[str, Any]) -> str:
    """Extract media ID from an X API v2 (or legacy-shaped) media upload response."""
    data = payload.get("data")
    if isinstance(data, dict):
        data_id = data.get("id")
        if data_id is not None and str(data_id).strip():
            return str(data_id).strip()
    for key in ("media_id_string", "media_id", "id"):
        val = payload.get(key)
        if val is not None and str(val).strip():
            return str(val).strip()
    return ""


def _extract_processing_info(payload: dict[str, Any]) -> dict[str, Any] | None:
    """Extract ``processing_info`` dict from X media FINALIZE / STATUS payload."""
    data = payload.get("data")
    if isinstance(data, dict) and isinstance(data.get("processing_info"), dict):
        info: dict[str, Any] = data["processing_info"]
        return info
    top = payload.get("processing_info")
    if isinstance(top, dict):
        return top
    return None


def _raise_for_x_status(resp: httpx.Response, *, context: str) -> None:
    """Raise a structured :class:`_XApiHttpError` on non-2xx X API v2 responses."""
    status = resp.status_code
    if _HTTP_OK_MIN <= status <= _HTTP_OK_MAX:
        return
    message = format_x_http_error(status, resp.text, context=context)
    if status in {_HTTP_UNAUTHORIZED, _HTTP_FORBIDDEN}:
        error_code = "tool.publisher.x.auth_failed"
        retryable = False
    elif status == _HTTP_PAYMENT_REQUIRED:
        error_code = "tool.publisher.x.credits_required"
        retryable = False
    elif status == _HTTP_TOO_MANY_REQUESTS:
        error_code = "tool.publisher.x.rate_limited"
        retryable = True
    else:
        error_code = "tool.publisher.x.failed"
        retryable = status >= _HTTP_SERVER_ERROR_MIN
    raise _XApiHttpError(
        message,
        status_code=status,
        error_code=error_code,
        retryable=retryable,
    )


def build_media_append_url(media_id: str) -> str:
    """Build the X API v2 chunked media APPEND URL for *media_id*."""
    encoded_id = quote(media_id.strip(), safe="")
    return f"{X_MEDIA_UPLOAD_URL}/{encoded_id}/append"


def build_media_finalize_url(media_id: str) -> str:
    """Build the X API v2 chunked media FINALIZE URL for *media_id*."""
    encoded_id = quote(media_id.strip(), safe="")
    return f"{X_MEDIA_UPLOAD_URL}/{encoded_id}/finalize"


def _build_tweet_url(tweet_id: str, username: str | None) -> str:
    """Build canonical tweet URL using ``username`` when known."""
    if username and username.strip():
        clean = username.strip().lstrip("@")
        return f"https://x.com/{clean}/status/{tweet_id}"
    return f"https://x.com/i/web/status/{tweet_id}"


class XPublisher:
    """X (Twitter) publisher adapter — honest dry-run + native async X API v2."""

    name: ClassVar[str] = "publisher.x"
    version: ClassVar[str] = "1.0"
    input_model: ClassVar[type[PublisherInput]] = PublisherInput
    output_model: ClassVar[type[PublisherOutputEnvelope]] = PublisherOutputEnvelope
    is_idempotent: ClassVar[bool] = True
    idempotency_key_template: ClassVar[str] = "{thread_id}:publisher.x:{iteration}"

    _assign_media_to_tweets = staticmethod(_assign_media_to_tweets)

    def __init__(
        self,
        post_fn: Callable[[PublishRequest], Awaitable[dict[str, Any]]] | None = None,
        *,
        api_key: str | None = None,
        api_secret: str | None = None,
        access_token: str | None = None,
        access_token_secret: str | None = None,
        bearer_token: str | None = None,
        oauth2_access_token: str | None = None,
        token_store: XTokenStore | None = None,
        http_client: httpx.AsyncClient | None = None,
    ) -> None:
        """Initialise XPublisher with optional injectable ``post_fn`` or X credentials.

        Args:
            post_fn: Optional async callable ``(request) -> dict`` for tests/DI.
            api_key: X OAuth 1.0a consumer key (fallback ``OPENXAGENT_X_API_KEY``).
            api_secret: X OAuth 1.0a consumer secret (fallback ``OPENXAGENT_X_API_SECRET``).
            access_token: X OAuth 1.0a access token (fallback ``OPENXAGENT_X_ACCESS_TOKEN``).
            access_token_secret: X OAuth 1.0a access token secret
                (fallback ``OPENXAGENT_X_ACCESS_TOKEN_SECRET``).
            bearer_token: Retained for backwards constructor compatibility; NEVER used
                for live write calls (App-Only bearer tokens cannot post tweets).
            oauth2_access_token: Optional OAuth 2.0 User-Context access token.
            token_store: Optional :class:`XTokenStore` for OAuth 2.0 auto-refresh tokens.
            http_client: Optional injected :class:`httpx.AsyncClient` for tests/DI.
        """
        self._post_fn = post_fn
        self._api_key = api_key
        self._api_secret = api_secret
        self._access_token = access_token
        self._access_token_secret = access_token_secret
        self._bearer_token = bearer_token
        self._oauth2_access_token = oauth2_access_token
        self._token_store = token_store
        self._http_client = http_client
        self.last_tweet_urls: list[str] = []
        self.last_result: dict[str, Any] | None = None

    def _effective_token_store(self) -> XTokenStore | None:
        """Return explicit token store or default store unless explicit OAuth 1.0a was passed."""
        if self._token_store is not None:
            return self._token_store
        if any((self._api_key, self._api_secret, self._access_token, self._access_token_secret)):
            return None
        return XTokenStore(resolve_x_token_store_path())

    async def _resolve_write_auth(self, http_client: httpx.AsyncClient) -> XWriteAuth:
        """Resolve User-Context X write auth or raise ``CredentialsMissingError``."""
        auth = await resolve_x_write_auth(
            token_store=self._effective_token_store(),
            oauth2_access_token=self._oauth2_access_token,
            api_key=self._api_key,
            api_secret=self._api_secret,
            access_token=self._access_token,
            access_token_secret=self._access_token_secret,
            http_client=http_client,
        )
        if auth is None:
            missing = missing_oauth1_env_vars(
                api_key=self._api_key,
                api_secret=self._api_secret,
                access_token=self._access_token,
                access_token_secret=self._access_token_secret,
            )
            raise CredentialsMissingError(
                ErrorEnvelope(
                    code="tool.publisher.x.credentials_missing",
                    message=(
                        "Live X publish requires OAuth 2.0 User-Context login or OAuth 1.0a "
                        f"credentials; missing OAuth 1.0a keys: {', '.join(missing)}. "
                        "Connect your X account in Studio or set dry_run=True to validate."
                    ),
                    severity="high",
                    retryable=False,
                    occurred_at=datetime.now(UTC),
                )
            )
        return auth

    @staticmethod
    def _validate_request(request: PublishRequest) -> list[str]:
        """Validate X thread posts before dry-run or live publish."""
        if request.safety.recommended_action != "approve":
            msg = "PublishRequest blocked: safety recommended_action is not 'approve'"
            raise ValueError(msg)

        posts = list(request.draft.x_thread.thread_posts)
        if not posts:
            msg = "X thread must contain at least one post"
            raise ValueError(msg)

        for idx, post in enumerate(posts):
            if not post.strip():
                msg = f"Tweet #{idx + 1} is empty"
                raise ValueError(msg)
            if len(post) > _X_MAX_CHARS:
                msg = f"Tweet #{idx + 1} exceeds {_X_MAX_CHARS} chars ({len(post)})"
                raise ValueError(msg)
        return posts

    def _run_dry_run(
        self,
        request: PublishRequest,
        idempotency_key: str,
        started_at: float,
    ) -> ToolEnvelope[PublisherOutputEnvelope]:
        """Validate thread locally without external calls or ledger mutation."""
        try:
            posts = self._validate_request(request)
        except Exception as exc:
            logger.warning("x_dry_run_validation_failed", error=str(exc))
            return self._error_envelope(str(exc), idempotency_key, retryable=False)

        latency_ms = int((time.monotonic() - started_at) * 1000)
        receipt = PublishReceipt(
            platform="x",
            external_id=f"dry-run:{idempotency_key}",
            url=None,
            status="dry_run_ok",
            cost_usd=0.0,
            latency_ms=latency_ms,
            idempotency_key=idempotency_key,
            trace=_trace(latency_ms),
        )
        logger.info("x_dry_run_ok", idempotency_key=idempotency_key, tweet_count=len(posts))
        return ToolEnvelope[PublisherOutputEnvelope](
            ok=True,
            value=PublisherOutputEnvelope(receipt=receipt),
            cost=CostBreakdown(llm_usd=0.0, tools_usd=0.0, total_usd=0.0),
            latency_ms=latency_ms,
            idempotency_key=idempotency_key,
            tool_name=self.name,
            tool_version=self.version,
        )

    async def __call__(
        self,
        payload: PublisherInput,
        *,
        idempotency_key: str,
    ) -> ToolEnvelope[PublisherOutputEnvelope]:
        """Validate (dry-run) or publish (live) an X thread."""
        t0 = time.monotonic()
        request: PublishRequest = payload.request
        self.last_tweet_urls = []
        self.last_result = None

        if request.dry_run:
            return self._run_dry_run(request, idempotency_key, t0)

        # Live publish: durable SideEffectLedger is the idempotency authority
        # (BR-11 / AT-105 crash-replay protection).
        from openxagent.tools.idempotency import get_ledger

        ledger = get_ledger()
        if ledger.has(idempotency_key):
            logger.info("x_replay_suppressed", idempotency_key=idempotency_key)
            replayed = self._replayed_envelope(idempotency_key, ledger.get(idempotency_key))
            if replayed.value is not None and replayed.value.receipt.url:
                self.last_tweet_urls = [replayed.value.receipt.url]
            return replayed

        try:
            self._validate_request(request)
            if self._post_fn is not None:
                result = await self._post_fn(request)
            else:
                result = await self._post_via_x_api_v2(
                    request,
                    idempotency_key=idempotency_key,
                )
        except CredentialsMissingError:
            raise
        except _XApiHttpError as exc:
            logger.warning("x_publish_http_failed", status=exc.status_code, error=str(exc))
            return self._error_envelope(
                str(exc),
                idempotency_key,
                code=exc.error_code,
                retryable=exc.retryable,
            )
        except XOAuthError as exc:
            logger.warning("x_publish_oauth_failed", error=str(exc))
            return self._error_envelope(
                str(exc),
                idempotency_key,
                code="tool.publisher.x.auth_failed",
                retryable=False,
            )
        except Exception as exc:
            logger.warning("x_publish_failed", error=str(exc))
            return self._error_envelope(str(exc), idempotency_key, retryable=True)

        latency_ms = int(result.get("latency_ms", int((time.monotonic() - t0) * 1000)))
        tweet_id = str(result.get("tweet_id", ""))
        raw_urls = result.get("tweet_urls")
        tweet_urls = (
            [str(u) for u in raw_urls if isinstance(u, str) and u.strip()]
            if isinstance(raw_urls, list)
            else []
        )
        url = (
            result.get("url")
            or (tweet_urls[0] if tweet_urls else None)
            or (f"https://x.com/i/web/status/{tweet_id}" if tweet_id else None)
        )
        if not tweet_urls and url:
            tweet_urls = [str(url)]
        self.last_tweet_urls = tweet_urls
        self.last_result = dict(result)

        receipt = PublishReceipt(
            platform="x",
            external_id=tweet_id or idempotency_key,
            url=str(url) if url else None,
            status="published",
            cost_usd=0.0,
            latency_ms=max(0, latency_ms),
            idempotency_key=idempotency_key,
            trace=_trace(latency_ms),
        )
        envelope = ToolEnvelope[PublisherOutputEnvelope](
            ok=True,
            value=PublisherOutputEnvelope(receipt=receipt),
            cost=CostBreakdown(llm_usd=0.0, tools_usd=0.0, total_usd=0.0),
            latency_ms=receipt.latency_ms,
            idempotency_key=idempotency_key,
            tool_name=self.name,
            tool_version=self.version,
        )
        # Record durably ONLY after live publish succeeds (failures remain retryable).
        ledger.record(idempotency_key, "publisher.x", envelope.model_dump(mode="json"))
        return envelope

    async def _upload_image_v2(
        self,
        client: httpx.AsyncClient,
        auth: XWriteAuth,
        path: Path,
        mime_type: str,
    ) -> str:
        """Upload a single image to ``POST https://api.x.com/2/media/upload``."""
        emit_activity(
            "tool_call",
            f"Uploading image {path.name} to X",
            detail=mime_type,
            meta={"tool": self.name, "media_kind": "image", "filename": path.name},
        )
        raw_bytes = await asyncio.to_thread(_read_file_bytes, path)
        headers = auth.auth_headers("POST", X_MEDIA_UPLOAD_URL)
        resp = await client.post(
            X_MEDIA_UPLOAD_URL,
            data={"media_category": "tweet_image", "media_type": mime_type},
            files={"media": (path.name, raw_bytes, mime_type)},
            headers=headers,
        )
        _raise_for_x_status(resp, context=f"X image upload ({path.name})")
        payload = resp.json()
        media_id = _extract_media_id(payload if isinstance(payload, dict) else {})
        if not media_id:
            msg = f"X API media upload returned no media_id for image '{path.name}'"
            raise RuntimeError(msg)
        emit_activity(
            "tool_result",
            f"Uploaded image {path.name} to X",
            detail=f"media_id={media_id}",
            meta={"tool": self.name, "media_id": media_id},
        )
        return media_id

    async def _poll_video_status(
        self,
        client: httpx.AsyncClient,
        auth: XWriteAuth,
        media_id: str,
        path: Path,
        initial_info: dict[str, Any] | None,
        *,
        poll_timeout_s: float | None = None,
    ) -> None:
        """Poll ``GET /2/media/upload?command=STATUS`` until video processing finishes."""
        timeout_s = poll_timeout_s if poll_timeout_s is not None else _VIDEO_POLL_TIMEOUT_S
        processing_info = initial_info
        poll_started = time.monotonic()
        while processing_info is not None:
            state = str(processing_info.get("state") or "").lower()
            if state == "succeeded":
                break
            if state == "failed":
                err_obj = processing_info.get("error")
                err_detail = (
                    str(err_obj.get("message") or err_obj.get("name") or "unknown error")
                    if isinstance(err_obj, dict)
                    else str(err_obj or "unknown error")
                )
                msg = f"X video processing failed for '{path.name}': {err_detail}"
                raise RuntimeError(msg)

            if (time.monotonic() - poll_started) >= timeout_s:
                msg = f"X video processing timed out after {int(timeout_s)}s for '{path.name}'"
                raise TimeoutError(msg)

            raw_wait = processing_info.get("check_after_secs", 2)
            wait_s = max(0.0, min(float(raw_wait), _VIDEO_POLL_MAX_INTERVAL_S))
            pct = processing_info.get("progress_percent")
            emit_activity(
                "tool_progress",
                f"X processing video... ({state or 'in_progress'})",
                detail=f"{pct}%" if pct is not None else path.name,
                meta={"media_id": media_id, "state": state or "in_progress"},
            )
            await asyncio.sleep(wait_s)

            status_params = {"command": "STATUS", "media_id": media_id}
            status_headers = auth.auth_headers(
                "GET",
                X_MEDIA_UPLOAD_URL,
                query_params=status_params,
            )
            status_resp = await client.get(
                X_MEDIA_UPLOAD_URL,
                params=status_params,
                headers=status_headers,
            )
            _raise_for_x_status(status_resp, context=f"X video STATUS ({path.name})")
            status_json = status_resp.json() if status_resp.content else {}
            processing_info = _extract_processing_info(
                status_json if isinstance(status_json, dict) else {}
            )

    async def _upload_video_v2(
        self,
        client: httpx.AsyncClient,
        auth: XWriteAuth,
        path: Path,
        mime_type: str,
        *,
        chunk_bytes: int | None = None,
        poll_timeout_s: float | None = None,
    ) -> str:
        """Upload a video via X API v2 chunked REST initialize/append/finalize + STATUS."""
        effective_chunk = chunk_bytes if chunk_bytes is not None else _VIDEO_CHUNK_BYTES
        chunks, total_bytes = await asyncio.to_thread(_read_file_chunks, path, effective_chunk)
        if total_bytes <= 0:
            msg = f"Video file '{path.name}' is empty"
            raise ValueError(msg)

        emit_activity(
            "tool_call",
            f"Uploading video {path.name} to X",
            detail=f"{total_bytes} bytes ({len(chunks)} chunk(s))",
            meta={
                "tool": self.name,
                "media_kind": "video",
                "filename": path.name,
                "total_bytes": total_bytes,
            },
        )

        # 1. INITIALIZE (JSON body excluded from OAuth 1.0a signature per RFC 5849 §3.4.1.3.1)
        init_payload: dict[str, Any] = {
            "total_bytes": total_bytes,
            "media_type": mime_type,
            "media_category": "tweet_video",
        }
        init_headers = {
            **auth.auth_headers("POST", X_MEDIA_INIT_URL),
            "Content-Type": "application/json",
        }
        init_resp = await client.post(X_MEDIA_INIT_URL, json=init_payload, headers=init_headers)
        _raise_for_x_status(init_resp, context=f"X video INIT ({path.name})")
        init_json = init_resp.json() if init_resp.content else {}
        media_id = _extract_media_id(init_json if isinstance(init_json, dict) else {})
        if not media_id:
            msg = f"X API video INIT returned no media_id for '{path.name}'"
            raise RuntimeError(msg)

        # 2. APPEND (< 4 MB binary chunks; multipart body excluded from OAuth 1.0a signature)
        append_url = build_media_append_url(media_id)
        for seg_idx, chunk in enumerate(chunks):
            emit_activity(
                "tool_progress",
                f"Uploading video chunk {seg_idx + 1}/{len(chunks)} to X...",
                detail=path.name,
                meta={"media_id": media_id, "segment_index": seg_idx, "total_chunks": len(chunks)},
            )
            append_headers = auth.auth_headers("POST", append_url)
            append_resp = await client.post(
                append_url,
                data={"segment_index": str(seg_idx)},
                files={"media": (path.name, chunk, mime_type)},
                headers=append_headers,
            )
            _raise_for_x_status(
                append_resp,
                context=f"X video APPEND segment {seg_idx} ({path.name})",
            )

        # 3. FINALIZE (auth headers only; no request body needed)
        finalize_url = build_media_finalize_url(media_id)
        fin_headers = auth.auth_headers("POST", finalize_url)
        fin_resp = await client.post(finalize_url, headers=fin_headers)
        _raise_for_x_status(fin_resp, context=f"X video FINALIZE ({path.name})")
        fin_json = fin_resp.json() if fin_resp.content else {}
        processing_info = _extract_processing_info(fin_json if isinstance(fin_json, dict) else {})

        # 4. STATUS polling (when X transcodes asynchronously)
        await self._poll_video_status(
            client,
            auth,
            media_id,
            path,
            processing_info,
            poll_timeout_s=poll_timeout_s,
        )

        emit_activity(
            "tool_result",
            f"Uploaded video {path.name} to X",
            detail=f"media_id={media_id}",
            meta={"tool": self.name, "media_id": media_id},
        )
        return media_id

    @staticmethod
    def _load_thread_progress(ledger: Any, effective_key: str) -> dict[int, str]:  # noqa: ANN401
        """Load any durable ``{tweet_index: tweet_id}`` progress for *effective_key*."""
        posted_by_index: dict[int, str] = {}
        if not effective_key:
            return posted_by_index
        progress = ledger.get_progress(effective_key)
        raw_posted = progress.get("posted") if isinstance(progress, dict) else None
        if isinstance(raw_posted, dict):
            for raw_idx, raw_tid in raw_posted.items():
                if str(raw_idx).isdigit() and str(raw_tid).strip():
                    posted_by_index[int(raw_idx)] = str(raw_tid).strip()
        return posted_by_index

    async def _upload_thread_media(
        self,
        client: httpx.AsyncClient,
        auth: XWriteAuth,
        request: PublishRequest,
        num_posts: int,
        posted_by_index: dict[int, str],
    ) -> dict[int, list[str]]:
        """Upload images/videos for unposted tweets, skipping already-posted indices."""
        uploaded_ids_by_tweet: dict[int, list[str]] = {}
        if request.visuals is None or not request.visuals.assets:
            return uploaded_ids_by_tweet
        existing_assets, paths_by_id = await asyncio.to_thread(
            _filter_existing_assets,
            request.visuals.assets,
        )
        assigned = _assign_media_to_tweets(existing_assets, num_posts)
        for tweet_idx, tweet_assets in assigned.items():
            if tweet_idx in posted_by_index:
                continue
            media_ids: list[str] = []
            for asset in tweet_assets:
                path = paths_by_id[str(asset.asset_id)]
                if asset.kind == "video":
                    media_id = await self._upload_video_v2(client, auth, path, asset.mime_type)
                else:
                    media_id = await self._upload_image_v2(client, auth, path, asset.mime_type)
                media_ids.append(media_id)
            if media_ids:
                uploaded_ids_by_tweet[tweet_idx] = media_ids
        return uploaded_ids_by_tweet

    async def _post_single_tweet(
        self,
        client: httpx.AsyncClient,
        auth: XWriteAuth,
        *,
        idx: int,
        total: int,
        text: str,
        reply_to_id: str | None,
        media_ids: list[str] | None,
    ) -> str:
        """Post one tweet to ``POST /2/tweets`` and return its newly minted tweet ID."""
        emit_activity(
            "tool_progress",
            f"Posting tweet {idx + 1}/{total} to X...",
            detail=text[:80],
            meta={"tweet_index": idx, "total_tweets": total},
        )
        body: dict[str, Any] = {"text": text}
        if reply_to_id is not None:
            body["reply"] = {"in_reply_to_tweet_id": reply_to_id}
        if media_ids:
            body["media"] = {"media_ids": media_ids}

        headers = {
            **auth.auth_headers("POST", X_TWEETS_URL),
            "Content-Type": "application/json",
        }
        resp = await client.post(X_TWEETS_URL, json=body, headers=headers)
        _raise_for_x_status(resp, context=f"X tweet #{idx + 1}/{total} publish")
        resp_json = resp.json() if resp.content else {}
        data = resp_json.get("data") if isinstance(resp_json, dict) else None
        tid = str(data.get("id", "")).strip() if isinstance(data, dict) else ""
        if not tid:
            msg = f"X API create_tweet returned no tweet id for post #{idx + 1}"
            raise RuntimeError(msg)
        return tid

    async def _post_via_x_api_v2(
        self,
        request: PublishRequest,
        *,
        idempotency_key: str | None = None,
    ) -> dict[str, Any]:
        """Publish an X thread with media attachments via native async X API v2.

        Tracks posted ``(tweet_index, tweet_id)`` progress in ``SideEffectLedger``
        keyed by ``idempotency_key`` so retries after a mid-thread failure
        (e.g. HTTP 429/500 on tweet #k) resume from tweet #k replying to
        tweet #(k-1) instead of posting duplicates of tweets #1..#(k-1).
        """
        from openxagent.tools.idempotency import get_ledger

        t0 = time.monotonic()
        effective_key = idempotency_key or request.idempotency_key
        ledger = get_ledger()
        posted_by_index = self._load_thread_progress(ledger, effective_key)

        owns_client = self._http_client is None
        client = (
            self._http_client
            if self._http_client is not None
            else build_x_http_client(timeout=_DEFAULT_HTTP_TIMEOUT_S)
        )
        try:
            auth = await self._resolve_write_auth(client)
            posts = list(request.draft.x_thread.thread_posts)
            uploaded_ids_by_tweet = await self._upload_thread_media(
                client,
                auth,
                request,
                len(posts),
                posted_by_index,
            )

            tweet_ids: list[str] = []
            reply_to_id: str | None = None
            total = len(posts)

            for idx, text in enumerate(posts):
                existing_tid = posted_by_index.get(idx)
                if existing_tid is not None:
                    logger.info(
                        "x_thread_tweet_resumed_from_progress",
                        tweet_index=idx,
                        tweet_id=existing_tid,
                        idempotency_key=effective_key,
                    )
                    tweet_ids.append(existing_tid)
                    reply_to_id = existing_tid
                    continue

                tid = await self._post_single_tweet(
                    client,
                    auth,
                    idx=idx,
                    total=total,
                    text=text,
                    reply_to_id=reply_to_id,
                    media_ids=uploaded_ids_by_tweet.get(idx),
                )
                tweet_ids.append(tid)
                reply_to_id = tid
                posted_by_index[idx] = tid
                if effective_key:
                    ledger.set_progress(
                        effective_key,
                        {"posted": {str(k): v for k, v in sorted(posted_by_index.items())}},
                    )

            tweet_urls = [_build_tweet_url(tid, auth.username) for tid in tweet_ids]
            root_id = tweet_ids[0]
            root_url = tweet_urls[0]
            latency_ms = int((time.monotonic() - t0) * 1000)
            emit_activity(
                "tool_result",
                f"Published {len(tweet_ids)} tweet(s) to X",
                detail=root_url,
                meta={"tweet_ids": tweet_ids, "tweet_urls": tweet_urls},
            )
            return {
                "tweet_id": root_id,
                "tweet_ids": tweet_ids,
                "tweet_urls": tweet_urls,
                "url": root_url,
                "username": auth.username,
                "latency_ms": latency_ms,
            }
        finally:
            if owns_client:
                await client.aclose()

    @staticmethod
    def _replayed_envelope(
        idempotency_key: str,
        entry: Any,  # noqa: ANN401 — LedgerEntry
    ) -> ToolEnvelope[PublisherOutputEnvelope]:
        """Rebuild the recorded envelope from the durable ledger (BR-11)."""
        if entry is None or not entry.result_json:
            msg = (
                f"ledger entry for '{idempotency_key}' has no result payload; "
                "cannot reconstruct receipt (BR-11: refusing to re-publish)"
            )
            raise ValueError(msg)
        return ToolEnvelope[PublisherOutputEnvelope].model_validate_json(entry.result_json)

    @staticmethod
    def _error_envelope(
        error: str,
        idempotency_key: str,
        *,
        code: str = "tool.publisher.x.failed",
        retryable: bool = True,
    ) -> ToolEnvelope[PublisherOutputEnvelope]:
        """Build a structured failure ToolEnvelope."""
        return ToolEnvelope[PublisherOutputEnvelope](
            ok=False,
            error=ErrorEnvelope(
                code=code,
                message=error,
                severity="high",
                retryable=retryable,
                occurred_at=datetime.now(UTC),
            ),
            cost=CostBreakdown(llm_usd=0.0, tools_usd=0.0, total_usd=0.0),
            latency_ms=0,
            idempotency_key=idempotency_key,
            tool_name="publisher.x",
            tool_version="1.0",
        )

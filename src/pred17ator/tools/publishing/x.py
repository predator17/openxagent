"""X (Twitter) Publisher adapter — real Tweepy v2 + honest dry-run + fail-closed.

Supports two explicit modes on ``PublishRequest.dry_run``:
- ``dry_run=True``: validates the X thread (post count, 280-char limits,
  safety approval) without calling X API or mutating the side-effect ledger,
  and returns an honest ``PublishReceipt(status="dry_run_ok")``.
- ``dry_run=False``: enforces durable ``SideEffectLedger`` idempotency
  (BR-11/AT-105), posts the thread via injected ``post_fn`` or real
  ``tweepy.Client`` (v2) with v1.1 media upload, and raises
  ``CredentialsMissingError`` if credentials are absent (NEVER fabricates
  ``"published"``).

References:
    - PRD §Tech Stack (X)
    - Doc #4 F-10
    - Doc #7 §19.3 (Publisher adapters)
"""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime
import os
from pathlib import Path
import time
from typing import TYPE_CHECKING, Any, ClassVar
from urllib.parse import unquote, urlparse
from uuid import uuid4

import structlog

from pred17ator.models.base import CostBreakdown, TraceMetadata
from pred17ator.models.errors import CredentialsMissingError, ErrorEnvelope
from pred17ator.models.publisher import PublishReceipt
from pred17ator.models.tools import (
    PublisherInput,
    PublisherOutputEnvelope,
    ToolEnvelope,
)

if TYPE_CHECKING:
    from collections.abc import Awaitable, Callable

    from pred17ator.models.publisher import PublishRequest

logger = structlog.get_logger(__name__)

_X_MAX_CHARS = 280
_MAX_MEDIA_PER_TWEET = 4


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
    """Convert a ``file://`` URI or local path string to a ``Path``, else ``None``."""
    if uri.startswith("file://"):
        parsed = urlparse(uri)
        return Path(unquote(parsed.path))
    if "://" not in uri and uri.strip():
        return Path(uri)
    return None


class XPublisher:
    """X (Twitter) publisher adapter — honest dry-run + real Tweepy v2 posting."""

    name: ClassVar[str] = "publisher.x"
    version: ClassVar[str] = "1.0"
    input_model: ClassVar[type[PublisherInput]] = PublisherInput
    output_model: ClassVar[type[PublisherOutputEnvelope]] = PublisherOutputEnvelope
    is_idempotent: ClassVar[bool] = True
    idempotency_key_template: ClassVar[str] = "{thread_id}:publisher.x:{iteration}"

    def __init__(
        self,
        post_fn: Callable[[PublishRequest], Awaitable[dict[str, Any]]] | None = None,
        *,
        api_key: str | None = None,
        api_secret: str | None = None,
        access_token: str | None = None,
        access_token_secret: str | None = None,
        bearer_token: str | None = None,
    ) -> None:
        """Initialise XPublisher with optional injectable ``post_fn`` or X credentials.

        Args:
            post_fn: Optional async callable ``(request) -> dict`` for tests/DI.
            api_key: X OAuth1 consumer key (fallback ``PRED17_X_API_KEY``).
            api_secret: X OAuth1 consumer secret (fallback ``PRED17_X_API_SECRET``).
            access_token: X OAuth1 access token (fallback ``PRED17_X_ACCESS_TOKEN``).
            access_token_secret: X OAuth1 access token secret
                (fallback ``PRED17_X_ACCESS_TOKEN_SECRET``).
            bearer_token: Optional X bearer token (fallback ``PRED17_X_BEARER_TOKEN``).
        """
        self._post_fn = post_fn
        self._api_key = api_key
        self._api_secret = api_secret
        self._access_token = access_token
        self._access_token_secret = access_token_secret
        self._bearer_token = bearer_token

    def _resolve_credentials(self) -> tuple[str, str, str, str, str | None]:
        """Resolve X OAuth1 credentials or raise ``CredentialsMissingError``."""
        env = os.environ  # noqa: TID251
        api_key = self._api_key or env.get("PRED17_X_API_KEY", "").strip()
        api_secret = self._api_secret or env.get("PRED17_X_API_SECRET", "").strip()
        access_token = self._access_token or env.get("PRED17_X_ACCESS_TOKEN", "").strip()
        access_token_secret = (
            self._access_token_secret or env.get("PRED17_X_ACCESS_TOKEN_SECRET", "").strip()
        )
        bearer_token = self._bearer_token or env.get("PRED17_X_BEARER_TOKEN", "").strip() or None

        missing = [
            name
            for name, val in (
                ("PRED17_X_API_KEY", api_key),
                ("PRED17_X_API_SECRET", api_secret),
                ("PRED17_X_ACCESS_TOKEN", access_token),
                ("PRED17_X_ACCESS_TOKEN_SECRET", access_token_secret),
            )
            if not val
        ]
        if missing:
            raise CredentialsMissingError(
                ErrorEnvelope(
                    code="tool.publisher.x.credentials_missing",
                    message=(
                        "Live X publish requires configured OAuth1 credentials; "
                        f"missing: {', '.join(missing)}. Set dry_run=True to validate "
                        "without publishing."
                    ),
                    severity="high",
                    retryable=False,
                    occurred_at=datetime.now(UTC),
                )
            )
        return api_key, api_secret, access_token, access_token_secret, bearer_token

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

    async def __call__(
        self,
        payload: PublisherInput,
        *,
        idempotency_key: str,
    ) -> ToolEnvelope[PublisherOutputEnvelope]:
        """Validate (dry-run) or publish (live) an X thread."""
        t0 = time.monotonic()
        request: PublishRequest = payload.request

        # Honest dry-run: validate everything, make zero external calls,
        # do NOT write to the live SideEffectLedger.
        if request.dry_run:
            try:
                posts = self._validate_request(request)
            except Exception as exc:
                logger.warning("x_dry_run_validation_failed", error=str(exc))
                return self._error_envelope(str(exc), idempotency_key, retryable=False)

            latency_ms = int((time.monotonic() - t0) * 1000)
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
            logger.info(
                "x_dry_run_ok",
                idempotency_key=idempotency_key,
                tweet_count=len(posts),
            )
            return ToolEnvelope[PublisherOutputEnvelope](
                ok=True,
                value=PublisherOutputEnvelope(receipt=receipt),
                cost=CostBreakdown(llm_usd=0.0, tools_usd=0.0, total_usd=0.0),
                latency_ms=latency_ms,
                idempotency_key=idempotency_key,
                tool_name=self.name,
                tool_version=self.version,
            )

        # Live publish: durable SideEffectLedger is the idempotency authority
        # (BR-11 / AT-105 crash-replay protection).
        from pred17ator.tools.idempotency import get_ledger

        ledger = get_ledger()
        if ledger.has(idempotency_key):
            logger.info("x_replay_suppressed", idempotency_key=idempotency_key)
            return self._replayed_envelope(idempotency_key, ledger.get(idempotency_key))

        try:
            self._validate_request(request)
            if self._post_fn is not None:
                result = await self._post_fn(request)
            else:
                result = await self._post_via_tweepy(request)
        except CredentialsMissingError:
            raise
        except Exception as exc:
            logger.warning("x_publish_failed", error=str(exc))
            return self._error_envelope(str(exc), idempotency_key, retryable=True)

        latency_ms = int(result.get("latency_ms", int((time.monotonic() - t0) * 1000)))
        tweet_id = str(result.get("tweet_id", ""))
        url = result.get("url") or (f"https://x.com/i/web/status/{tweet_id}" if tweet_id else None)
        receipt = PublishReceipt(
            platform="x",
            external_id=tweet_id or idempotency_key,
            url=url,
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

    async def _post_via_tweepy(self, request: PublishRequest) -> dict[str, Any]:
        """Publish an X thread via Tweepy v2 (with v1.1 media uploads if attached)."""
        creds = self._resolve_credentials()
        return await asyncio.to_thread(self._post_via_tweepy_sync, request, creds)

    @staticmethod
    def _post_via_tweepy_sync(
        request: PublishRequest,
        creds: tuple[str, str, str, str, str | None],
    ) -> dict[str, Any]:
        """Synchronous Tweepy v2 thread posting executed inside a worker thread."""
        import tweepy

        api_key, api_secret, access_token, access_token_secret, bearer_token = creds
        t0 = time.monotonic()

        client = tweepy.Client(
            bearer_token=bearer_token,
            consumer_key=api_key,
            consumer_secret=api_secret,
            access_token=access_token,
            access_token_secret=access_token_secret,
        )

        # Group attached local visual assets by target tweet index.
        media_by_tweet: dict[int, list[Path]] = {}
        if request.visuals is not None:
            for asset in request.visuals.assets:
                path = _file_uri_to_path(asset.uri)
                if path is not None and path.is_file():
                    idx = (
                        asset.attached_tweet_index if asset.attached_tweet_index is not None else 0
                    )
                    media_by_tweet.setdefault(idx, []).append(path)

        uploaded_ids_by_tweet: dict[int, list[str]] = {}
        if media_by_tweet:
            auth = tweepy.OAuth1UserHandler(api_key, api_secret, access_token, access_token_secret)
            api_v1 = tweepy.API(auth)
            for idx, paths in media_by_tweet.items():
                media_ids: list[str] = []
                for p in paths[:_MAX_MEDIA_PER_TWEET]:
                    uploaded = api_v1.media_upload(filename=str(p))
                    media_ids.append(str(uploaded.media_id))
                if media_ids:
                    uploaded_ids_by_tweet[idx] = media_ids

        posts = request.draft.x_thread.thread_posts
        tweet_ids: list[str] = []
        reply_to_id: str | None = None

        for idx, text in enumerate(posts):
            kwargs: dict[str, Any] = {"text": text}
            if reply_to_id is not None:
                kwargs["in_reply_to_tweet_id"] = reply_to_id
            if idx in uploaded_ids_by_tweet:
                kwargs["media_ids"] = uploaded_ids_by_tweet[idx]
            resp = client.create_tweet(**kwargs)
            data = getattr(resp, "data", None) or {}
            tid = (
                str(data.get("id", "")) if isinstance(data, dict) else str(getattr(data, "id", ""))
            )
            if not tid:
                msg = f"X API create_tweet returned no tweet id for post #{idx + 1}"
                raise RuntimeError(msg)
            tweet_ids.append(tid)
            reply_to_id = tid

        root_id = tweet_ids[0]
        latency_ms = int((time.monotonic() - t0) * 1000)
        return {
            "tweet_id": root_id,
            "tweet_ids": tweet_ids,
            "url": f"https://x.com/i/web/status/{root_id}",
            "latency_ms": latency_ms,
        }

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
        retryable: bool = True,
    ) -> ToolEnvelope[PublisherOutputEnvelope]:
        """Build a structured failure ToolEnvelope."""
        return ToolEnvelope[PublisherOutputEnvelope](
            ok=False,
            error=ErrorEnvelope(
                code="tool.publisher.x.failed",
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


# Backwards-compatible alias.
XPublisherStub = XPublisher

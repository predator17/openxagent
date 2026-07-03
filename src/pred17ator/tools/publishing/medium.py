"""Medium Publisher adapter — real implementation (TASK-024).

Publishes approved drafts to Medium via the Medium API.
Implements the Tool protocol with idempotency, retry-once on 5xx,
rollback to drafts folder on failure, and cost tracking.

References:
    - Doc #7 ss19.3 (Publisher adapters)
    - TASK-024 acceptance criteria
"""

from __future__ import annotations

from datetime import UTC, datetime
import time
from typing import TYPE_CHECKING, Any, ClassVar, Literal

import structlog

from pred17ator.models.base import CostBreakdown, TraceMetadata
from pred17ator.models.errors import ErrorEnvelope
from pred17ator.models.publisher import PublishReceipt
from pred17ator.models.tools import (
    PublisherInput,
    PublisherOutputEnvelope,
    ToolEnvelope,
)

if TYPE_CHECKING:
    from pathlib import Path

    import httpx

logger = structlog.get_logger(__name__)

# HTTP status code thresholds
_SUCCESS_THRESHOLD = 400
_RATE_LIMITED_STATUS = 429
_SERVER_ERROR_THRESHOLD = 500
_MAX_RETRIES = 2  # Initial + 1 retry


# ---------------------------------------------------------------------------
# HTTP helper (patched in tests)
# ---------------------------------------------------------------------------


async def _http_post(
    url: str,
    *,
    headers: dict[str, str],
    json_body: dict[str, Any],
) -> httpx.Response:
    """Post JSON to URL. Patched in tests to avoid real HTTP calls."""
    import httpx as _httpx  # noqa: PLC0415

    async with _httpx.AsyncClient() as client:
        return await client.post(
            url,
            headers=headers,
            json=json_body,
        )


# ---------------------------------------------------------------------------
# MediumPublisher — real adapter
# ---------------------------------------------------------------------------


class MediumPublisher:
    """Medium publishing adapter implementing Tool protocol.

    Publishes approved WriterOutput drafts to the Medium API.
    Features idempotency caching, retry-once on 5xx, and rollback
    to a configurable drafts folder on persistent failure.

    Args:
        api_token: Medium integration token (env var in prod).
        drafts_dir: Directory for rollback .md + _error.json files.
    """

    name: ClassVar[str] = "publisher.medium"
    version: ClassVar[str] = "1.0"
    input_model: ClassVar[type[PublisherInput]] = PublisherInput
    output_model: ClassVar[type[PublisherOutputEnvelope]] = PublisherOutputEnvelope
    is_idempotent: ClassVar[bool] = True
    idempotency_key_template: ClassVar[str] = "{thread_id}:publisher.medium:{iteration}"

    # Medium API endpoint for creating posts under the authenticated user.
    # See: https://github.com/Medium/medium-api-docs#create-a-post
    _MEDIUM_API_URL: ClassVar[str] = "https://api.medium.com/v1/me/posts"

    def __init__(
        self,
        api_token: str = "",  # nosec B107
        drafts_dir: Path | None = None,
    ) -> None:
        """Initialise adapter with optional token and drafts dir."""
        self._api_token = api_token
        self._drafts_dir = drafts_dir
        self._cache: dict[str, ToolEnvelope[PublisherOutputEnvelope]] = {}

    async def __call__(
        self,
        payload: PublisherInput,
        *,
        idempotency_key: str,
    ) -> ToolEnvelope[PublisherOutputEnvelope]:
        """Execute the Medium publish with idempotency + retry.

        Args:
            payload: PublisherInput wrapping PublishRequest.
            idempotency_key: Unique key for deduplication.

        Returns:
            ToolEnvelope with PublishReceipt on success.
        """
        # Audit F-54: the per-instance self._cache dies with the process —
        # crash-replay produced DUPLICATE PUBLISHES (BR-11/AT-105 void).
        # The durable SideEffectLedger is now the authority; the local
        # cache remains as a same-process fast path.
        from pred17ator.tools.idempotency import get_ledger  # noqa: PLC0415

        ledger = get_ledger()
        # Idempotency: return cached result for same key
        if idempotency_key in self._cache:
            logger.debug(
                "medium_idempotent_hit",
                idempotency_key=idempotency_key,
            )
            return self._cache[idempotency_key]
        if ledger.has(idempotency_key):
            logger.info(
                "medium_replay_suppressed",
                idempotency_key=idempotency_key,
            )
            return self._replayed_envelope(idempotency_key, ledger.get(idempotency_key))

        request = payload.request
        draft = request.draft
        start = time.monotonic()
        attempts = 0
        last_status: int = 0
        network_error: str | None = None

        headers = self._build_headers()
        body = self._build_body(draft)

        # Retry loop: up to _MAX_RETRIES attempts on 5xx
        response_data: dict[str, Any] | None = None
        for attempt in range(1, _MAX_RETRIES + 1):
            attempts = attempt
            try:
                resp = await _http_post(
                    self._MEDIUM_API_URL,
                    headers=headers,
                    json_body=body,
                )
                last_status = resp.status_code
                network_error = None  # Clear on successful HTTP response

                if last_status < _SUCCESS_THRESHOLD:
                    # Success
                    response_data = resp.json()
                    break

                if last_status >= _SERVER_ERROR_THRESHOLD:
                    # Server error — retry once
                    if attempt < _MAX_RETRIES:
                        logger.info(
                            "medium_5xx_retry",
                            status=last_status,
                            attempt=attempt,
                        )
                        continue
                    # Exhausted retries
                    break

                # 4xx — no retry
                break

            except Exception as exc:
                logger.warning(
                    "medium_http_exception",
                    error=str(exc),
                    attempt=attempt,
                )
                network_error = str(exc)
                last_status = 0
                if attempt >= _MAX_RETRIES:
                    break
        # End retry loop

        elapsed_ms = int((time.monotonic() - start) * 1000)
        cost = CostBreakdown(llm_usd=0.0, total_usd=0.0)

        # Success path
        if response_data is not None and last_status < _SUCCESS_THRESHOLD:
            envelope = self._build_success_envelope(
                response_data,
                idempotency_key,
                cost,
                elapsed_ms,
                attempts,
            )
            self._cache[idempotency_key] = envelope
            # Audit F-54: record the executed side effect durably (success
            # only — failures must remain retryable).
            ledger.record(idempotency_key, "publisher.medium", envelope.model_dump(mode="json"))
            return envelope

        # Failure path — rollback to drafts
        error_env = self._build_error_envelope(last_status, network_error)
        self._rollback_to_drafts(
            draft.draft_markdown,
            idempotency_key,
            error_env,
        )
        envelope = ToolEnvelope[PublisherOutputEnvelope](
            ok=False,
            value=None,
            error=error_env,
            attempts=attempts,
            cost=cost,
            latency_ms=elapsed_ms,
            idempotency_key=idempotency_key,
            tool_name=self.name,
            tool_version=self.version,
        )
        self._cache[idempotency_key] = envelope
        return envelope

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------

    def _replayed_envelope(
        self,
        idempotency_key: str,
        entry: Any,  # noqa: ANN401 — LedgerEntry
    ) -> ToolEnvelope[PublisherOutputEnvelope]:
        """Rebuild the original envelope from the durable ledger (F-54).

        Crash-replay returns the recorded receipt instead of re-publishing;
        the rebuilt envelope is cached for same-process fast-path hits.

        Raises:
            ValueError: if the ledger entry carries no payload — BR-11:
                refusing to re-publish is safer than duplicating.
        """
        import json  # noqa: PLC0415

        if entry is None or not entry.result_json:
            msg = (
                f"ledger entry for '{idempotency_key}' has no result payload; "
                "cannot reconstruct receipt (BR-11: refusing to re-publish)"
            )
            raise ValueError(msg)
        envelope = ToolEnvelope[PublisherOutputEnvelope].model_validate(
            json.loads(entry.result_json)
        )
        self._cache[idempotency_key] = envelope
        return envelope

    def _build_headers(self) -> dict[str, str]:
        """Build HTTP headers for Medium API."""
        headers: dict[str, str] = {
            "Content-Type": "application/json",
        }
        if self._api_token:
            headers["Authorization"] = f"Bearer {self._api_token}"
        return headers

    @staticmethod
    def _build_body(
        draft: Any,  # noqa: ANN401 — WriterOutput
    ) -> dict[str, Any]:
        """Build JSON body from WriterOutput for Medium API."""
        return {
            "title": draft.medium.title,
            "contentFormat": "markdown",
            "content": draft.draft_markdown,
            "tags": draft.medium.tags,
        }

    @staticmethod
    def _build_success_envelope(
        response_data: dict[str, Any],
        idempotency_key: str,
        cost: CostBreakdown,
        latency_ms: int,
        attempts: int,
    ) -> ToolEnvelope[PublisherOutputEnvelope]:
        """Build a success ToolEnvelope from API response."""
        data = response_data.get("data", response_data)
        receipt = PublishReceipt(
            platform="medium",
            external_id=data.get("id", "unknown"),
            url=data.get("url"),
            status="published",
            cost_usd=0.0,
            latency_ms=latency_ms,
            idempotency_key=idempotency_key,
            trace=TraceMetadata.unset(),
        )
        output = PublisherOutputEnvelope(receipt=receipt)
        return ToolEnvelope[PublisherOutputEnvelope](
            ok=True,
            value=output,
            error=None,
            attempts=attempts,
            cost=cost,
            latency_ms=latency_ms,
            idempotency_key=idempotency_key,
            tool_name="publisher.medium",
            tool_version="1.0",
        )

    @staticmethod
    def _build_error_envelope(
        status_code: int,
        network_error: str | None = None,
    ) -> ErrorEnvelope:
        """Build an ErrorEnvelope from HTTP status code or network error."""
        if network_error is not None:
            return ErrorEnvelope(
                code="tool.publisher.network_error",
                message=f"Medium API network error: {network_error}",
                severity="high",
                retryable=True,
                occurred_at=datetime.now(UTC),
            )

        if status_code in (401, 403):
            code = "tool.publisher.auth_failed"
            message = f"Medium API auth failed: {status_code}"
            severity: Literal["low", "medium", "high"] = "high"
            retryable = False
        elif status_code == _RATE_LIMITED_STATUS:
            code = "tool.publisher.medium.rate_limited"
            message = f"Medium API rate limited: {status_code}"
            severity = "medium"
            retryable = True
        elif status_code >= _SERVER_ERROR_THRESHOLD:
            code = "tool.publisher.medium.server_error"
            message = f"Medium API server error: {status_code}"
            severity = "medium"
            retryable = True
        else:
            code = "tool.publisher.medium.unknown"
            message = f"Medium API returned {status_code}"
            severity = "high"
            retryable = False

        return ErrorEnvelope(
            code=code,
            message=message,
            severity=severity,
            retryable=retryable,
            occurred_at=datetime.now(UTC),
        )

    def _rollback_to_drafts(
        self,
        markdown: str,
        idempotency_key: str,
        error: ErrorEnvelope,
    ) -> None:
        """Write draft + error JSON to drafts folder on failure."""
        if self._drafts_dir is None:
            logger.warning(
                "medium_no_drafts_dir",
                idempotency_key=idempotency_key,
            )
            return

        self._drafts_dir.mkdir(parents=True, exist_ok=True)
        ts = datetime.now(UTC).strftime("%Y%m%d%H%M%S")
        # Derive safe filename from idempotency_key
        safe_key = idempotency_key.replace(":", "_")
        base_name = f"{safe_key}_{ts}"

        md_path = self._drafts_dir / f"{base_name}.md"
        json_path = self._drafts_dir / f"{base_name}_error.json"

        try:
            md_path.write_text(markdown, encoding="utf-8")
            json_path.write_text(
                error.model_dump_json(indent=2),
                encoding="utf-8",
            )
            logger.info(
                "medium_rollback_saved",
                md_path=str(md_path),
                json_path=str(json_path),
            )
        except Exception as exc:
            logger.warning(
                "medium_rollback_failed",
                error=str(exc),
            )

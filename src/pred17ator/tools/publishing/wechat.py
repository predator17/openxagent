"""WeChat Publisher adapter (TASK-035).

Publishes to WeChat via the WeChat Official Account API. Enforces the
``wechat_policy_safe`` gate (AC-02.4, ADR-0027) before publishing. The
adapter is **injectable** — ci-fast tests inject a mock; production uses
the real httpx client.

References:
    - PRD §Tech Stack (WeChat)
    - Doc #4 F-10, AC-02.4
    - Doc #7 §19.3 (Publisher adapters)
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any, ClassVar

import structlog

from pred17ator.models.base import CostBreakdown, TraceMetadata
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


def _trace() -> TraceMetadata:
    """Build a minimal TraceMetadata for receipts."""
    from uuid import uuid4

    return TraceMetadata(
        run_id=uuid4(),
        node_name="publisher",
        iteration=0,
        cost=CostBreakdown(llm_usd=0.0, total_usd=0.0),
        latency_ms=1,
    )


class WeChatPublisher:
    """WeChat Official Account publisher adapter (TASK-035).

    Enforces ``wechat_policy_safe`` before publishing. Uses an injectable
    ``_post_fn`` for the HTTP call (real httpx in production, mock in tests).
    """

    name: ClassVar[str] = "publisher.wechat"
    version: ClassVar[str] = "1.0"
    input_model: ClassVar[type[PublisherInput]] = PublisherInput
    output_model: ClassVar[type[PublisherOutputEnvelope]] = PublisherOutputEnvelope
    is_idempotent: ClassVar[bool] = True
    idempotency_key_template: ClassVar[str] = "{thread_id}:publisher.wechat:{iteration}"

    def __init__(
        self,
        post_fn: Callable[..., Awaitable[dict[str, Any]]] | None = None,
        *,
        require_policy_safe: bool = True,
        allow_stub: bool = True,
    ) -> None:
        """Initialise with an injectable HTTP post function.

        Args:
            post_fn: async callable (request) -> receipt_dict. If None,
                uses the stub (returns a canned receipt) when ``allow_stub``
                is True; otherwise raises (fail-closed).
            require_policy_safe: enforce wechat_policy_safe gate (default True).
            allow_stub: permit the credential-less stub receipt when no
                ``post_fn`` is supplied (default True for CI/dev). Production
                wiring MUST set ``allow_stub=False`` (or inject a real
                ``post_fn``) so a missing adapter surfaces loudly instead of
                fabricating a publish (BR-01 / AT-104).
        """
        self._post_fn = post_fn
        self._require_policy_safe = require_policy_safe
        self._allow_stub = allow_stub

    async def __call__(
        self,
        payload: PublisherInput,
        *,
        idempotency_key: str,
    ) -> ToolEnvelope[PublisherOutputEnvelope]:
        """Publish to WeChat."""
        # Audit F-54: the durable SideEffectLedger is the idempotency
        # authority — crash-replay must not re-post (BR-11/AT-105).
        from pred17ator.tools.idempotency import get_ledger

        ledger = get_ledger()
        if ledger.has(idempotency_key):
            logger.info("wechat_replay_suppressed", idempotency_key=idempotency_key)
            return self._replayed_envelope(idempotency_key, ledger.get(idempotency_key))

        request: PublishRequest = payload.request

        # AC-02.4: enforce wechat_policy_safe gate.
        if self._require_policy_safe:
            safety = getattr(request, "safety", None)
            if safety is not None and not getattr(safety, "wechat_policy_safe", True):
                logger.warning("wechat_policy_gate_blocked")
                return self._error_envelope(
                    "wechat_policy_safe is False; publication blocked (AC-02.4)",
                    idempotency_key,
                )

        try:
            if self._post_fn is not None:
                result = await self._post_fn(request)
            elif self._allow_stub:
                result = self._stub_receipt(idempotency_key)
            else:
                # Fail-closed: no real post_fn and stubs disabled (production).
                raise NotImplementedError(  # noqa: TRY301
                    "WeChatPublisher has no post_fn and allow_stub=False; "
                    "inject a real post_fn or enable the stub only in CI/dev."
                )

            receipt = PublishReceipt(
                platform="wechat",
                external_id=result.get("media_id", "wc-stub"),
                url=result.get("url", "https://mp.weixin.qq.com/s/stub"),
                status="published",
                cost_usd=0.0,
                latency_ms=int(result.get("latency_ms", 10)),
                idempotency_key=idempotency_key,
                trace=_trace(),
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
            # Audit F-54: record the executed side effect durably (success
            # only — failures must remain retryable).
            ledger.record(idempotency_key, "publisher.wechat", envelope.model_dump(mode="json"))
            return envelope
        except Exception as exc:
            logger.warning("wechat_publish_failed", error=str(exc))
            return self._error_envelope(str(exc), idempotency_key)

    @staticmethod
    def _replayed_envelope(
        idempotency_key: str,
        entry: Any,  # noqa: ANN401 — LedgerEntry
    ) -> ToolEnvelope[PublisherOutputEnvelope]:
        """Rebuild the recorded envelope from the durable ledger (F-54).

        Raises:
            ValueError: if the ledger entry carries no payload — BR-11:
                refusing to re-publish is safer than duplicating.
        """
        import json

        if entry is None or not entry.result_json:
            msg = (
                f"ledger entry for '{idempotency_key}' has no result payload; "
                "cannot reconstruct receipt (BR-11: refusing to re-publish)"
            )
            raise ValueError(msg)
        return ToolEnvelope[PublisherOutputEnvelope].model_validate(json.loads(entry.result_json))

    @staticmethod
    def _stub_receipt(_idempotency_key: str) -> dict[str, Any]:
        return {"media_id": "wc-stub", "url": "https://mp.weixin.qq.com/s/stub", "latency_ms": 10}

    @staticmethod
    def _error_envelope(error: str, idempotency_key: str) -> ToolEnvelope[PublisherOutputEnvelope]:
        from datetime import UTC, datetime

        from pred17ator.models.errors import ErrorEnvelope

        return ToolEnvelope[PublisherOutputEnvelope](
            ok=False,
            error=ErrorEnvelope(
                code="publisher.wechat_failed",
                message=error,
                severity="high",
                retryable=True,
                occurred_at=datetime.now(UTC),
            ),
            cost=CostBreakdown(llm_usd=0.0, tools_usd=0.0, total_usd=0.0),
            latency_ms=0,
            idempotency_key=idempotency_key,
            tool_name="publisher.wechat",
            tool_version="1.0",
        )


# Backwards-compatible alias.
WeChatPublisherStub = WeChatPublisher

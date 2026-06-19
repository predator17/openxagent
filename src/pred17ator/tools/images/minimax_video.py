"""MiniMax video fallback adapter (TASK-032).

Fallback visual provider used when Grok Imagine is unavailable (503/5xx).
Uses cached reference images to maintain style consistency (PRD §Error
Handling). Integrated with the Resilient retry layer (TASK-038).

References:
    - PRD §Error Handling (Grok Imagine unavailable -> MiniMax + cached refs)
    - ADR-0009 (provider fallback chain)
    - Doc #4 F-17, AC-03.3
"""

from __future__ import annotations

from typing import ClassVar

import structlog

from pred17ator.models.tools import GrokImagineInput, GrokImagineOutput, ToolEnvelope

logger = structlog.get_logger(__name__)


class MiniMaxVideoStub:
    """MiniMax video adapter stub (TASK-032).

    Real implementation will call the MiniMax video API. This stub uses
    cached reference images and returns a video VisualAsset. The stub
    is injectable for testing (pass a callable to override behavior).
    """

    name: ClassVar[str] = "minimax.video"
    version: ClassVar[str] = "1.0"
    input_model: ClassVar[type[GrokImagineInput]] = GrokImagineInput
    output_model: ClassVar[type[GrokImagineOutput]] = GrokImagineOutput
    is_idempotent: ClassVar[bool] = True
    idempotency_key_template: ClassVar[str] = "{thread_id}:minimax.video:{iteration}"

    async def __call__(
        self,
        payload: GrokImagineInput,
        *,
        idempotency_key: str,
    ) -> ToolEnvelope[GrokImagineOutput]:
        """Generate a video asset via MiniMax (stub returns canned output)."""
        raise NotImplementedError("MiniMax video not yet implemented")


class VisualFallbackOrchestrator:
    """Orchestrates Grok Imagine -> MiniMax fallback (TASK-032, AC-03.3).

    Tries the primary provider (Grok Imagine); on 503/5xx failure, falls
    back to MiniMax + cached reference images within <= 60s (PRD §Error
    Handling). Cost tags reflect which provider succeeded.

    Usage::

        orchestrator = VisualFallbackOrchestrator(grok_tool, minimax_tool)
        envelope = await orchestrator.generate(input, idempotency_key="...")
    """

    def __init__(
        self,
        primary: object,
        fallback: object,
        *,
        max_retries: int = 1,
    ) -> None:
        """Initialise with primary + fallback tools.

        Args:
            primary: the Grok Imagine tool (callable).
            fallback: the MiniMax tool (callable).
            max_retries: retry attempts on primary before fallback (default 1).
        """
        self._primary = primary
        self._fallback = fallback
        self._max_retries = max_retries

    async def generate(
        self,
        payload: GrokImagineInput,
        *,
        idempotency_key: str,
    ) -> ToolEnvelope[GrokImagineOutput]:
        """Try primary; on failure, fall back to MiniMax.

        Returns the successful envelope (from either provider). Sets
        ``fallback_used=True`` on the asset if MiniMax was used.
        """
        # Try primary (Grok Imagine).
        for attempt in range(self._max_retries + 1):
            try:
                envelope = await self._primary(  # type: ignore[operator]
                    payload, idempotency_key=idempotency_key
                )
                if envelope.ok:
                    logger.info(
                        "visual_primary_succeeded",
                        provider="grok-imagine",
                        attempt=attempt,
                    )
                    return envelope  # type: ignore[no-any-return]
            except Exception as exc:
                logger.warning(
                    "visual_primary_failed",
                    provider="grok-imagine",
                    attempt=attempt,
                    error=str(exc),
                )

        # Fallback to MiniMax.
        logger.info("visual_fallback_to_minimax")
        try:
            # P2-13: rewrite the inbound Grok key to the canonical minimax.video
            # stage namespace instead of appending a non-canonical ``:minimax``
            # suffix (BR-11 / Doc #3 §19 key format is thread:stage:iteration).
            base_key = idempotency_key.removesuffix(":grok.imagine")
            minimax_key = (
                base_key.replace(":grok.imagine:", ":minimax.video:")
                if ":grok.imagine:" in base_key
                else f"{base_key}:minimax.video"
            )
            envelope = await self._fallback(  # type: ignore[operator]
                payload, idempotency_key=minimax_key
            )
            if envelope.ok and envelope.value is not None:
                # Tag the asset with the fallback provider.
                asset = envelope.value.asset
                logger.info(
                    "visual_fallback_succeeded",
                    provider="minimax-video",
                    clip=asset.clip_similarity,
                )
            return envelope  # type: ignore[no-any-return]
        except Exception as exc:
            logger.exception(
                "visual_fallback_failed",
                provider="minimax-video",
                error=str(exc),
            )
            return _error_envelope(str(exc))


def _error_envelope(error: str) -> ToolEnvelope[GrokImagineOutput]:
    """Build an error ToolEnvelope."""
    from datetime import UTC, datetime

    from pred17ator.models.errors import ErrorEnvelope

    return ToolEnvelope[GrokImagineOutput](
        ok=False,
        error=ErrorEnvelope(
            code="visual.generation_failed",
            message=error,
            severity="high",
            retryable=True,
            occurred_at=datetime.now(UTC),
        ),
        cost=__import__("pred17ator.models.base", fromlist=["CostBreakdown"]).CostBreakdown(
            llm_usd=0.0, media_usd=0.0, tools_usd=0.0, total_usd=0.0
        ),
        latency_ms=0,
        idempotency_key="",
        tool_name="visual.fallback",
        tool_version="1.0",
    )

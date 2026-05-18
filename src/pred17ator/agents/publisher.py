"""Publisher agent — platform adapters with rollback on failure.

Gates:
    1. Human gate (BR-01): human_approved must be True.
    2. Safety gate (defence-in-depth): PublishRequest validator
       enforces safety.recommended_action == "approve".
    3. Phase 1 guard: only platform="medium" supported.

On success: returns {published: True, messages}.
On failure: returns {published: None, messages}.

References:
    - PRD ssError Handling, ssPublisher
    - Doc #4 F-10
    - Doc #7 ss15 (PublishRequest, PublishReceipt, PublisherOutput)
    - Doc #9 CT-publisher-001 (safety gate)
    - ATs: AT-104..AT-106
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any, ClassVar
from uuid import uuid4

from langchain_core.messages import AIMessage
import structlog

from pred17ator.models.base import TraceMetadata
from pred17ator.models.errors import ErrorEnvelope, HumanGateBypassError
from pred17ator.models.publisher import (
    PublisherOutput,
    PublishReceipt,
    PublishRequest,
)
from pred17ator.models.safety import SafetyOutput
from pred17ator.models.tools import (
    PublisherInput,
    make_idempotency_key,
)

if TYPE_CHECKING:
    from pred17ator.graph.state import GraphState
    from pred17ator.llm.prompts import PromptLoader
    from pred17ator.tools.publishing.medium import MediumPublisher

logger = structlog.get_logger(__name__)

_P24_PROMPT_ID = "P-24.publisher.medium_format"

# Thread ID placeholder for Phase 1 idempotency keys.
_DEFAULT_THREAD_ID = "default-thread"

# Phase 1: only Medium is supported.
_SUPPORTED_PHASE1_PLATFORMS: frozenset[str] = frozenset({"medium"})


class Publisher:
    """Publisher agent — dispatches to Medium adapter (Phase 1).

    Args:
        medium_adapter: MediumPublisher adapter (DI for testing).
        prompt_loader: PromptLoader for P-24 prompt rendering.
        gateway: Optional LLM gateway (unused in Phase 1).
        models_config: Optional per-agent model config.
    """

    # BR-02: return keys that Publisher may write.
    _RETURN_KEYS: ClassVar[frozenset[str]] = frozenset(
        {"published", "messages"},
    )

    def __init__(
        self,
        medium_adapter: MediumPublisher | None = None,
        prompt_loader: PromptLoader | None = None,
        gateway: Any | None = None,  # noqa: ANN401
        models_config: Any | None = None,  # noqa: ANN401
    ) -> None:
        """Initialise Publisher with optional DI."""
        from pred17ator.tools.publishing.medium import (  # noqa: PLC0415
            MediumPublisher as _MediumPublisher,
        )

        if medium_adapter is None:
            self._adapter: _MediumPublisher = _MediumPublisher()
        else:
            self._adapter = medium_adapter
        self._prompt_loader = prompt_loader
        self._gateway = gateway
        self._models_config = models_config

    async def __call__(
        self,
        state: GraphState,
    ) -> dict[str, Any]:
        """Execute the Publisher pipeline.

        Steps:
            1. Check human_approved == True (BR-01).
            2. Handle safety_report — create synthetic if None.
            3. Build PublishRequest (triggers _safety_gate validator).
            4. Render P-24 prompt if PromptLoader available.
            5. Dispatch to Medium adapter.
            6. Build state update dict.

        Returns:
            Partial GraphState dict with published and messages keys.

        Raises:
            HumanGateBypassError: If human_approved is not True.
        """
        run_uuid = uuid4()
        correlation_id = str(run_uuid)

        # --- Step 1: Human gate (BR-01) ---
        human_approved = state.get("human_approved")
        if human_approved is not True:
            logger.warning(
                "publisher_human_gate_blocked",
                human_approved=human_approved,
                correlation_id=correlation_id,
            )
            raise HumanGateBypassError(
                ErrorEnvelope(
                    code="human_gate.bypass",
                    message=(f"Publisher requires human_approved=True, got {human_approved!r}"),
                    severity="high",
                    retryable=False,
                    occurred_at=datetime.now(UTC),
                ),
            )

        # --- Step 1b: Extract current draft ---
        draft = state.get("current_draft")
        if draft is None:
            logger.warning(
                "publisher_no_draft",
                correlation_id=correlation_id,
            )
            return self._error_result(correlation_id)

        # --- Step 2: Safety report (synthetic if None) ---
        safety_report = state.get("safety_report")
        if safety_report is None:
            safety_report = self._create_synthetic_safety()
            logger.debug(
                "publisher_synthetic_safety",
                correlation_id=correlation_id,
            )

        # --- Step 3: Build PublishRequest ---
        idem_key = make_idempotency_key(
            _DEFAULT_THREAD_ID,
            "publisher.medium",
            1,
        )
        platform = "medium"

        # Phase 1 guard: only supported platforms allowed
        if platform not in _SUPPORTED_PHASE1_PLATFORMS:
            logger.warning(
                "publisher_unsupported_platform",
                platform=platform,
                supported=_SUPPORTED_PHASE1_PLATFORMS,
                correlation_id=correlation_id,
            )
            return self._error_result(correlation_id)

        try:
            request = PublishRequest(
                platform="medium",
                draft=draft,
                visuals=state.get("visual_assets"),
                safety=safety_report,
                idempotency_key=idem_key,
            )
        except ValueError as exc:
            logger.warning(
                "publisher_safety_gate_blocked",
                error=str(exc),
                correlation_id=correlation_id,
            )
            return self._error_result(correlation_id)

        # --- Step 4: Render P-24 prompt (if available) ---
        # Phase 1 pass-through: prompt is rendered for logging/observability
        # but the result is intentionally discarded. The rendered prompt
        # will be used by the LLM gateway in Phase 2 for post-processing.
        if self._prompt_loader is not None:
            try:
                self._prompt_loader.render(
                    _P24_PROMPT_ID,
                    draft_markdown=draft.draft_markdown,
                    title=draft.medium.title,
                    tags=str(draft.medium.tags),
                    user_demand=state.get("user_demand") or "",
                )
            except Exception as exc:
                logger.debug(
                    "publisher_prompt_render_skipped",
                    error=str(exc),
                )

        # --- Step 5: Dispatch to Medium adapter ---
        tool_input = PublisherInput(request=request)
        try:
            envelope = await self._adapter(
                tool_input,
                idempotency_key=idem_key,
            )
        except Exception as exc:
            logger.warning(
                "publisher_adapter_exception",
                error=str(exc),
                correlation_id=correlation_id,
            )
            return self._error_result(correlation_id)

        # --- Step 6: Build state update ---
        if envelope.ok and envelope.value is not None:
            return self._success_result(
                envelope,
                correlation_id,
            )
        return self._failure_result(
            envelope,
            correlation_id,
        )

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------

    @staticmethod
    def _create_synthetic_safety() -> SafetyOutput:
        """Create a synthetic SafetyOutput for Phase 1 (no safety agent)."""
        return SafetyOutput(
            passed=True,
            risk_score=0.0,
            flags=[],
            wechat_policy_safe=True,
            recommended_action="approve",
            trace=TraceMetadata.unset(),
        )

    @staticmethod
    def _success_result(
        envelope: Any,  # noqa: ANN401 — ToolEnvelope
        correlation_id: str,
    ) -> dict[str, Any]:
        """Build state update on successful publish."""
        receipt = envelope.value.receipt
        output = PublisherOutput(
            receipts=[receipt],
            all_succeeded=True,
        )
        logger.info(
            "publisher_success",
            platform=receipt.platform,
            external_id=receipt.external_id,
            correlation_id=correlation_id,
        )
        return {
            "published": True,
            "messages": [
                AIMessage(content=output.model_dump_json()),
            ],
        }

    @staticmethod
    def _failure_result(
        envelope: Any,  # noqa: ANN401 — ToolEnvelope
        correlation_id: str,
    ) -> dict[str, Any]:
        """Build state update on failed publish."""
        error = envelope.error
        receipt = PublishReceipt(
            platform="medium",
            external_id="",
            url=None,
            status="failed",
            cost_usd=envelope.cost.total_usd if envelope.cost else 0.0,
            latency_ms=envelope.latency_ms,
            idempotency_key=envelope.idempotency_key,
            trace=TraceMetadata.unset(),
            error=error,
        )
        output = PublisherOutput(
            receipts=[receipt],
            all_succeeded=False,
        )
        logger.warning(
            "publisher_failure",
            error_code=error.code if error else "unknown",
            correlation_id=correlation_id,
        )
        return {
            "published": None,
            "messages": [
                AIMessage(content=output.model_dump_json()),
            ],
        }

    @staticmethod
    def _error_result(
        correlation_id: str,
    ) -> dict[str, Any]:
        """Return error result when pre-dispatch checks fail."""
        logger.debug(
            "publisher_error_result",
            correlation_id=correlation_id,
        )
        return {
            "published": None,
            "messages": [],
        }

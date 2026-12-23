"""Publisher agent — X-only dispatcher with Human + Safety gates and Dry-Run.

Fixes audit H-10:
- 100% X-only (dispatches exclusively to ``XPublisher`` + ``SideEffectLedger``).
- Honors ``state.get("dry_run", True)`` so runs safely validate by default
  and only hit Live X API v2 when explicitly confirmed.
- Enforces both ``human_approved is True`` (BR-01) and
  ``safety_report.recommended_action == "approve"`` (default ``require_safety=True``).
- Surfaces ``CredentialsMissingError`` honestly in a failed ``PublishReceipt``
  without ever fabricating ``status="published"``.
"""

from __future__ import annotations

from datetime import UTC, datetime
import json
from typing import TYPE_CHECKING, Any, ClassVar
from uuid import uuid4

from langchain_core.messages import AIMessage
import structlog

from openxagent.models.activity import activity_node, emit_activity
from openxagent.models.base import TraceMetadata
from openxagent.models.errors import (
    CredentialsMissingError,
    ErrorEnvelope,
    HumanGateBypassError,
)
from openxagent.models.publisher import (
    PublisherOutput,
    PublishReceipt,
    PublishRequest,
)
from openxagent.models.safety import SafetyOutput
from openxagent.models.tools import PublisherInput, make_idempotency_key

if TYPE_CHECKING:
    from openxagent.graph.state import GraphState
    from openxagent.llm.prompts import PromptLoader

logger = structlog.get_logger(__name__)

_P24_PROMPT_ID = "P-24.publisher.x_format"
_DEFAULT_THREAD_ID = "default-thread"


class Publisher:
    """Publisher agent — X-only publisher with safety + human approval gates."""

    _RETURN_KEYS: ClassVar[frozenset[str]] = frozenset({"published", "messages"})

    def __init__(
        self,
        x_adapter: Any | None = None,  # noqa: ANN401
        prompt_loader: PromptLoader | None = None,
        gateway: Any | None = None,  # noqa: ANN401
        models_config: Any | None = None,  # noqa: ANN401
        *,
        require_safety: bool = True,
        thread_id: str | None = None,
    ) -> None:
        """Initialise X Publisher with optional DI."""
        if x_adapter is None:
            from openxagent.tools.publishing.x import XPublisher  # noqa: PLC0415

            self._adapter: Any = XPublisher()
        else:
            self._adapter = x_adapter
        self._prompt_loader = prompt_loader
        self._gateway = gateway
        self._models_config = models_config
        self._require_safety = require_safety
        self._thread_id = thread_id

    async def __call__(  # noqa: PLR0911
        self,
        state: GraphState,
    ) -> dict[str, Any]:
        """Execute the X Publisher pipeline."""
        with activity_node("publisher"):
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
                        message=f"Publisher requires human_approved=True, got {human_approved!r}",
                        severity="high",
                        retryable=False,
                        occurred_at=datetime.now(UTC),
                    ),
                )

            # --- Step 1b: Extract current draft ---
            draft = state.get("current_draft")
            if draft is None:
                logger.warning("publisher_no_draft", correlation_id=correlation_id)
                return self._error_result(correlation_id)

            # --- Step 2: Safety report gate ---
            safety_report = state.get("safety_report")
            if safety_report is None:
                if self._require_safety:
                    logger.warning(
                        "publisher_safety_required_missing",
                        correlation_id=correlation_id,
                    )
                    return self._error_result(correlation_id)
                safety_report = self._create_explicit_bypass_safety()

            # --- Step 3: Build X PublishRequest ---
            thread_id = state.get("thread_id") or self._thread_id or _DEFAULT_THREAD_ID
            ic = state.get("iteration_count") or {}
            publisher_iter = int(ic.get("publisher", 1))
            idem_key = make_idempotency_key(str(thread_id), "publisher.x", publisher_iter)
            dry_run = bool(state.get("dry_run", True))

            try:
                request = PublishRequest(
                    platform="x",
                    draft=draft,
                    visuals=state.get("visual_assets"),
                    safety=safety_report,
                    idempotency_key=idem_key,
                    dry_run=dry_run,
                )
            except ValueError as exc:
                logger.warning(
                    "publisher_safety_gate_blocked",
                    error=str(exc),
                    correlation_id=correlation_id,
                )
                return self._error_result(correlation_id)

            # --- Step 4: Render P-24 prompt (observability / validation) ---
            if self._prompt_loader is not None:
                try:
                    self._prompt_loader.render(
                        _P24_PROMPT_ID,
                        thread_posts=json.dumps(draft.x_thread.thread_posts),
                        hashtags=json.dumps(draft.x_thread.hashtags),
                        user_demand=state.get("user_demand") or "",
                    )
                except Exception as exc:
                    logger.debug("publisher_prompt_render_skipped", error=str(exc))

            tweet_count = len(draft.x_thread.thread_posts)
            emit_activity(
                "activity",
                (
                    "Validating X publish payload (dry-run)"
                    if dry_run
                    else "Publishing approved thread to X"
                ),
                detail=f"{tweet_count} post(s)",
                meta={"dry_run": dry_run, "tweet_count": tweet_count},
            )

            # --- Step 5: Dispatch to X adapter ---
            tool_input = PublisherInput(request=request)
            try:
                envelope = await self._adapter(tool_input, idempotency_key=idem_key)
            except CredentialsMissingError as exc:
                logger.warning(
                    "publisher_x_credentials_missing",
                    error=str(exc),
                    correlation_id=correlation_id,
                )
                emit_activity(
                    "activity",
                    "X publish skipped — credentials missing",
                    detail=str(exc)[:140],
                    meta={"dry_run": dry_run, "ok": False},
                )
                return self._exception_failure_result(
                    exc.envelope,
                    idem_key,
                    correlation_id,
                )
            except Exception as exc:
                logger.warning(
                    "publisher_adapter_exception",
                    error=str(exc),
                    correlation_id=correlation_id,
                )
                emit_activity(
                    "activity",
                    "X publish failed",
                    detail=str(exc)[:140],
                    meta={"dry_run": dry_run, "ok": False},
                )
                return self._error_result(correlation_id)

            # --- Step 6: Build state update ---
            if envelope.ok and envelope.value is not None:
                receipt = envelope.value.receipt
                emit_activity(
                    "activity",
                    f"X publish complete ({receipt.status})",
                    detail=receipt.url or receipt.external_id,
                    meta={"dry_run": dry_run, "status": receipt.status},
                )
                return self._success_result(envelope, correlation_id)
            emit_activity(
                "activity",
                "X publish failed",
                detail=envelope.error.message[:140] if envelope.error else "Unknown error",
                meta={"dry_run": dry_run, "ok": False},
            )
            return self._failure_result(envelope, correlation_id)

    @staticmethod
    def _create_explicit_bypass_safety() -> SafetyOutput:
        """Create explicit opt-out SafetyOutput only when require_safety=False."""
        return SafetyOutput(
            passed=True,
            risk_score=0.0,
            flags=[],
            recommended_action="approve",
            trace=TraceMetadata.unset(),
        )

    @staticmethod
    def _success_result(
        envelope: Any,  # noqa: ANN401
        correlation_id: str,
    ) -> dict[str, Any]:
        """Build state update on successful X publish or dry-run."""
        receipt = envelope.value.receipt
        output = PublisherOutput(receipts=[receipt], all_succeeded=True)
        logger.info(
            "publisher_success",
            platform=receipt.platform,
            status=receipt.status,
            external_id=receipt.external_id,
            correlation_id=correlation_id,
        )
        return {
            "published": True,
            "messages": [AIMessage(content=output.model_dump_json())],
        }

    @staticmethod
    def _failure_result(
        envelope: Any,  # noqa: ANN401
        correlation_id: str,
    ) -> dict[str, Any]:
        """Build state update on failed X publish."""
        error = envelope.error
        receipt = PublishReceipt(
            platform="x",
            external_id="",
            url=None,
            status="failed",
            cost_usd=envelope.cost.total_usd if envelope.cost else 0.0,
            latency_ms=envelope.latency_ms,
            idempotency_key=envelope.idempotency_key,
            trace=TraceMetadata.unset(),
            error=error,
        )
        output = PublisherOutput(receipts=[receipt], all_succeeded=False)
        logger.warning(
            "publisher_failure",
            error_code=error.code if error else "unknown",
            correlation_id=correlation_id,
        )
        return {
            "published": None,
            "messages": [AIMessage(content=output.model_dump_json())],
        }

    @staticmethod
    def _exception_failure_result(
        error: ErrorEnvelope,
        idem_key: str,
        correlation_id: str,
    ) -> dict[str, Any]:
        """Build honest failed PublisherOutput on CredentialsMissingError."""
        receipt = PublishReceipt(
            platform="x",
            external_id="",
            url=None,
            status="failed",
            cost_usd=0.0,
            latency_ms=0,
            idempotency_key=idem_key,
            trace=TraceMetadata.unset(),
            error=error,
        )
        output = PublisherOutput(receipts=[receipt], all_succeeded=False)
        logger.warning(
            "publisher_credentials_failure",
            error_code=error.code,
            correlation_id=correlation_id,
        )
        return {
            "published": None,
            "messages": [AIMessage(content=output.model_dump_json())],
        }

    @staticmethod
    def _error_result(correlation_id: str) -> dict[str, Any]:
        """Return error result when pre-dispatch checks fail."""
        logger.debug("publisher_error_result", correlation_id=correlation_id)
        return {"published": None, "messages": []}

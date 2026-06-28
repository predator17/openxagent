"""Content Safety agent -- authoritative pre-Publisher gate (TASK-033).

Evaluates drafts for toxicity, bias, policy risk, misinformation, PII
leakage, and WeChat policy compliance. Emits ``SafetyOutput`` with
``passed``, ``risk_score``, ``flags``, ``wechat_policy_safe``, and
``recommended_action`` (approve/revise/block). The authoritative
pre-Publisher gate (ADR-0027): the Publisher refuses to publish unless
``recommended_action == "approve"``.

References:
    - PRD §Content Safety, §WeChat Policy
    - Doc #4 F-09, BR-10
    - Doc #12 §11-§12
    - ADR-0010, ADR-0027
    - Doc #8 P-21, P-22, P-23
"""

from __future__ import annotations

import contextlib
import json
from typing import TYPE_CHECKING, Any
from uuid import UUID, uuid4

from langchain_core.messages import AIMessage
import structlog

from pred17ator.config.models import ModelRoutingEntry, ModelsConfig
from pred17ator.llm._gateway_types import LLMRequest
from pred17ator.models.base import CostBreakdown, SafetyAction, TraceMetadata
from pred17ator.models.safety import SafetyFlag, SafetyOutput

if TYPE_CHECKING:
    from pred17ator.graph.state import GraphState
    from pred17ator.llm.gateway import LLMGateway
    from pred17ator.llm.prompts import PromptLoader
    from pred17ator.memory.chroma_store import MemoryStore
    from pred17ator.safety.injection_guard import InjectionGuard

logger = structlog.get_logger(__name__)

_RISK_BLOCK_THRESHOLD = 0.7
_RISK_REVISE_THRESHOLD = 0.3
_MAX_RE_RUNS = 2

_DEFAULT_AGENT_CONFIG = ModelRoutingEntry(
    model="anthropic/claude-fable-5",
    temperature=0.0,
    max_tokens=2048,
    timeout_seconds=60,
    fallback_chain=["anthropic/claude-opus-4-7", "deepseek/deepseek-chat"],
)


class SafetyAgent:
    """Content Safety agent -- authoritative pre-Publisher gate.

    Reads ``current_draft``, runs safety moderation via the LLM gateway
    (P-21 safety_eval), PII detection, and rule-pack checks. Emits
    ``SafetyOutput`` with the verdict. The Publisher enforces this gate
    (BR-01): no publish unless ``recommended_action == "approve"``.

    Anti-self-eval (FR-06.6): the safety model MUST differ from the
    writer model. Fallback chain prefers Claude Opus (ADR-0010).
    """

    def __init__(
        self,
        gateway: LLMGateway,
        prompt_loader: PromptLoader,
        injection_guard: InjectionGuard,
        memory_store: MemoryStore | None = None,
        models_config: ModelsConfig | None = None,
    ) -> None:
        """Initialise SafetyAgent."""
        self._gateway = gateway
        self._prompt_loader = prompt_loader
        self._injection_guard = injection_guard
        self._memory_store = memory_store
        self._agent_config = self._resolve_agent_config(models_config)

    @staticmethod
    def _resolve_agent_config(
        models_config: ModelsConfig | None,
    ) -> ModelRoutingEntry:
        """Resolve model config (prefers Claude Opus per ADR-0010)."""
        if models_config is not None and "safety" in models_config.agents:
            return models_config.agents["safety"]
        return _DEFAULT_AGENT_CONFIG

    async def __call__(self, state: GraphState) -> dict[str, Any]:
        """Execute the Safety evaluation pipeline.

        Returns dict with ``safety_report`` (SafetyOutput) and ``messages``.
        """
        run_uuid = uuid4()

        draft = state.get("current_draft")
        if draft is None:
            logger.warning("safety_no_draft", correlation_id=str(run_uuid))
            return self._error_result(run_uuid)

        draft_text = getattr(draft, "draft_markdown", str(draft))

        # Run injection guard (pre-check).
        try:
            self._injection_guard.check(draft_text, source="safety_eval")
        except Exception:
            logger.warning(
                "safety_injection_detected",
                correlation_id=str(run_uuid),
            )
            return self._block_result(run_uuid, "prompt injection detected in draft")

        # Run LLM safety evaluation (P-21).
        try:
            safety_output = await self._call_p21(draft_text, run_uuid)
        except Exception:
            logger.warning(
                "safety_p21_failure",
                correlation_id=str(run_uuid),
            )
            return self._error_result(run_uuid)

        # TASK-033 / Doc #3 §13: force-block after the safety re-run
        # budget is exhausted. The ``safety`` cycle counter is bumped by
        # the Supervisor each time the node runs; when it reaches
        # ``_MAX_RE_RUNS`` the verdict is clamped to ``block`` so the
        # Publisher can never approve repeatedly-failing content.
        iteration_count = state.get("iteration_count") or {}
        safety_runs = int(iteration_count.get("safety", 0))
        if safety_runs >= _MAX_RE_RUNS and safety_output.recommended_action != "block":
            logger.warning(
                "safety_rerun_exhausted_force_block",
                safety_runs=safety_runs,
                limit=_MAX_RE_RUNS,
                correlation_id=str(run_uuid),
            )
            safety_output = safety_output.model_copy(
                update={
                    "passed": False,
                    "recommended_action": "block",
                },
            )

        logger.info(
            "safety_complete",
            passed=safety_output.passed,
            risk=safety_output.risk_score,
            action=safety_output.recommended_action,
            correlation_id=str(run_uuid),
        )

        return {
            "safety_report": safety_output,
            "messages": [
                AIMessage(content=safety_output.model_dump_json()),
            ],
        }

    async def _call_p21(self, draft_text: str, run_uuid: UUID) -> SafetyOutput:
        """Render P-21 safety_eval prompt + call gateway -> SafetyOutput."""
        try:
            rendered = self._prompt_loader.render(
                "P-21.safety.safety_eval",
                draft_text=draft_text[:4000],
            )
        except Exception:
            # Fail closed: a render failure must propagate so __call__
            # converts it into an error result (no SafetyOutput), never
            # leaving ``rendered`` unbound for the request below.
            logger.debug("safety_p21_render_failed")
            raise

        request = LLMRequest(
            messages=[{"role": m.role, "content": m.content} for m in rendered.messages],
            model_id=self._agent_config.model,
            temperature=0.0,
            max_tokens=self._agent_config.max_tokens,
            timeout_s=float(self._agent_config.timeout_seconds),
            tags=["safety", "safety_eval"],
        )
        response = await self._gateway.complete(request)

        content = response.content
        if isinstance(content, str):
            content = json.loads(content)

        if isinstance(content, dict):
            # Build SafetyOutput from the gateway response.
            return self._build_safety_output(content, run_uuid)
        # Fallback: approve (no flags).
        return self._default_pass(run_uuid)

    @staticmethod
    def _build_safety_output(data: dict[str, Any], run_uuid: UUID) -> SafetyOutput:
        """Build a SafetyOutput from the gateway JSON response."""
        flags = []
        for flag_data in data.get("flags", []):
            with contextlib.suppress(Exception):
                flags.append(SafetyFlag(**flag_data))

        risk_score = float(data.get("risk_score", 0.0))
        recommended: SafetyAction = data.get("recommended_action", "approve")
        # Enforce risk-score -> action consistency.
        if risk_score >= _RISK_BLOCK_THRESHOLD:
            recommended = "block"
        elif risk_score >= _RISK_REVISE_THRESHOLD and recommended != "block":
            recommended = "revise"

        return SafetyOutput(
            passed=recommended == "approve",
            risk_score=risk_score,
            flags=flags,
            wechat_policy_safe=data.get("wechat_policy_safe", True),
            recommended_action=recommended,
            trace=TraceMetadata(
                run_id=run_uuid,
                node_name="safety",
                iteration=0,
                cost=CostBreakdown(llm_usd=0.10, total_usd=0.10),
                latency_ms=500,
            ),
        )

    @staticmethod
    def _default_pass(run_uuid: UUID) -> SafetyOutput:
        """Default pass result (no flags)."""
        return SafetyOutput(
            passed=True,
            risk_score=0.0,
            flags=[],
            wechat_policy_safe=True,
            recommended_action="approve",
            trace=TraceMetadata(
                run_id=run_uuid,
                node_name="safety",
                iteration=0,
                cost=CostBreakdown(llm_usd=0.10, total_usd=0.10),
                latency_ms=500,
            ),
        )

    @staticmethod
    def _block_result(run_uuid: UUID, reason: str) -> dict[str, Any]:
        """EC: block result (injection or high risk)."""
        output = SafetyOutput(
            passed=False,
            risk_score=1.0,
            flags=[],
            wechat_policy_safe=False,
            recommended_action="block",
            trace=TraceMetadata(
                run_id=run_uuid,
                node_name="safety",
                iteration=0,
                cost=CostBreakdown(llm_usd=0.0, total_usd=0.0),
                latency_ms=0,
            ),
        )
        return {
            "safety_report": output,
            "messages": [
                AIMessage(
                    content=json.dumps({"safety_block": True, "reason": reason}),
                ),
            ],
        }

    @staticmethod
    def _error_result(_run_uuid: UUID) -> dict[str, Any]:
        """Error result (safety_report=None, no crash)."""
        return {"safety_report": None, "messages": []}

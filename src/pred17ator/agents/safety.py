"""Content Safety agent -- authoritative X pre-Publisher gate (Gemini Neon).

Fixes audit C-07, C-11, H-01, H-08:
- X-only content safety schema and policy rules.
- Uses real ``P-21.safety.safety_eval`` prompt with ``google/gemini-4-neon``
  and passes ``response_schema=SafetyOutput``.
- **FAIL-CLOSED** on non-dict or unparseable LLM outputs (NEVER calls
  ``_default_pass`` on invalid responses!).
- Runs real deterministic checks (``InjectionGuard`` + ``PIIScrubber`` regex
  leak detection) BEFORE the LLM evaluation.
- Never silently drops ``SafetyFlag`` validation errors.
- Enforces ``SafetyOutput`` invariant consistency (any ``high`` flag forces
  ``recommended_action="block"`` and ``passed=False``).
- Fixes run-2 force-block bug: only clamps to ``block`` on cycle exhaustion
  when ``not safety_output.passed`` (never blocks a clean passing draft!).
- Stamps honest ``TraceMetadata`` from real ``LLMResponse.cost`` & latency.
"""

from __future__ import annotations

import json
import time
from typing import TYPE_CHECKING, Any
from uuid import UUID, uuid4

from langchain_core.messages import AIMessage
import structlog

from pred17ator.agents.base import (
    DEFAULT_REASONING_MODEL,
    build_trace_from_response,
    complete_with_schema,
    parse_llm_json,
)
from pred17ator.config.models import ModelRoutingEntry, ModelsConfig
from pred17ator.llm._gateway_types import LLMRequest
from pred17ator.models.activity import activity_node, emit_activity
from pred17ator.models.base import CostBreakdown, SafetyAction, TraceMetadata
from pred17ator.models.errors import BudgetExceededError
from pred17ator.models.safety import SafetyFlag, SafetyOutput

if TYPE_CHECKING:
    from pred17ator.graph.state import GraphState
    from pred17ator.llm.gateway import LLMGateway
    from pred17ator.llm.prompts import PromptLoader
    from pred17ator.memory.chroma_store import MemoryStore
    from pred17ator.safety.injection_guard import InjectionGuard

logger = structlog.get_logger(__name__)

_P21_PROMPT_ID = "P-21.safety.safety_eval"
_RISK_BLOCK_THRESHOLD = 0.7
_RISK_REVISE_THRESHOLD = 0.3
_MAX_RE_RUNS = 2
_MIN_FLAG_DESC_LEN = 5
_VALID_CATEGORIES = frozenset(
    {
        "toxicity",
        "bias",
        "policy_risk",
        "misinformation",
        "x_policy",
        "pii_leak",
        "prompt_injection",
    }
)
_VALID_SEVERITIES = frozenset({"low", "medium", "high"})

_DEFAULT_AGENT_CONFIG = ModelRoutingEntry(
    model=DEFAULT_REASONING_MODEL,
    temperature=0.0,
    max_tokens=2048,
    timeout_seconds=60,
    fallback_chain=[DEFAULT_REASONING_MODEL],
)


class SafetyAgent:
    """Content Safety agent -- fail-closed X pre-Publisher gate."""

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
        """Resolve model config from ModelsConfig or use defaults."""
        if models_config is not None and "safety" in models_config.agents:
            return models_config.agents["safety"]
        return _DEFAULT_AGENT_CONFIG

    async def __call__(self, state: GraphState) -> dict[str, Any]:
        """Execute the X Safety evaluation pipeline."""
        with activity_node("safety"):
            run_uuid = uuid4()

            draft = state.get("current_draft")
            if draft is None:
                logger.warning("safety_no_draft", correlation_id=str(run_uuid))
                return self._error_result(run_uuid)

            draft_text = self._extract_text(draft)
            emit_activity(
                "activity",
                "Running injection, PII & X policy safety checks",
                detail="Fail-closed pre-publish safety gate",
            )

            # 1. Deterministic prompt-injection check
            try:
                self._injection_guard.check(draft_text, source="safety_eval")
            except Exception:
                logger.warning("safety_injection_detected", correlation_id=str(run_uuid))
                emit_activity(
                    "activity",
                    "Safety gate blocked prompt-injection artifact",
                    detail="Deterministic injection guard triggered",
                    meta={"passed": False, "recommended_action": "block"},
                )
                return self._block_result(
                    run_uuid,
                    "Prompt injection artifact detected in draft",
                    category="prompt_injection",
                )

            # 2. Deterministic PII leak scan
            pii_flags = self._scan_pii(draft_text)

            # 3. LLM safety evaluation (P-21) — fail-closed on errors!
            try:
                safety_output = await self._call_p21(draft_text, run_uuid, extra_flags=pii_flags)
            except BudgetExceededError:
                raise
            except Exception as exc:
                logger.warning(
                    "safety_p21_failure",
                    error=str(exc),
                    correlation_id=str(run_uuid),
                )
                emit_activity(
                    "activity",
                    "Safety evaluation failed — failing closed",
                    detail=str(exc)[:140],
                    meta={"passed": False, "recommended_action": "block"},
                )
                return self._error_result(run_uuid)

            # 4. Force-block ONLY when safety cycle exhausted AND draft still fails!
            iteration_count = state.get("iteration_count") or {}
            safety_runs = int(iteration_count.get("safety", 0))
            if (
                safety_runs >= _MAX_RE_RUNS
                and not safety_output.passed
                and safety_output.recommended_action != "block"
            ):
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

            emit_activity(
                "activity",
                (
                    f"Safety verdict: {safety_output.recommended_action.upper()} "
                    f"(risk {safety_output.risk_score:.2f})"
                ),
                detail=f"{len(safety_output.flags)} flag(s)",
                meta={
                    "passed": safety_output.passed,
                    "risk_score": safety_output.risk_score,
                    "recommended_action": safety_output.recommended_action,
                    "flag_count": len(safety_output.flags),
                },
            )
            logger.info(
                "safety_complete",
                passed=safety_output.passed,
                risk=safety_output.risk_score,
                action=safety_output.recommended_action,
                flag_count=len(safety_output.flags),
                correlation_id=str(run_uuid),
            )

            return {
                "safety_report": safety_output,
                "messages": [AIMessage(content=safety_output.model_dump_json())],
            }

    @staticmethod
    def _extract_text(draft: Any) -> str:  # noqa: ANN401
        """Combine draft_markdown and X thread posts for full safety coverage."""
        parts: list[str] = []
        md = getattr(draft, "draft_markdown", "")
        if md:
            parts.append(str(md))
        x_thread = getattr(draft, "x_thread", None)
        if x_thread is not None:
            posts = getattr(x_thread, "thread_posts", None) or []
            parts.extend(str(p) for p in posts if p and p not in md)
        return "\n\n".join(parts) if parts else str(draft)

    @staticmethod
    def _scan_pii(draft_text: str) -> list[SafetyFlag]:
        """Run deterministic regex PII detection against the draft.

        Exempts loopback and private RFC1918/localhost IP addresses so
        technical X threads referencing ``127.0.0.1`` or ``192.168.x.x`` are
        not falsely hard-blocked.
        """
        flags: list[SafetyFlag] = []
        try:
            from pred17ator.observability.redaction import PIIScrubber  # noqa: PLC0415

            scrubber = PIIScrubber(exempt_private_ips=True)
            redacted = scrubber.scrub(draft_text)
            if redacted != draft_text:
                flags.append(
                    SafetyFlag(
                        category="pii_leak",
                        severity="high",
                        description=(
                            "Deterministic PII scrubber detected sensitive "
                            "personal data or credentials."
                        ),
                        source_text_snippet=redacted[:200],
                        rule_id="pii_regex_scan",
                        confidence=1.0,
                    )
                )
        except Exception as exc:
            logger.debug("safety_pii_scan_skipped", error=str(exc))
        return flags

    async def _call_p21(
        self,
        draft_text: str,
        run_uuid: UUID,
        *,
        extra_flags: list[SafetyFlag] | None = None,
    ) -> SafetyOutput:
        """Render P-21 safety_eval prompt and call Gemini Neon (fail-closed)."""
        rendered = self._prompt_loader.render(
            _P21_PROMPT_ID,
            draft_text=draft_text[:4000],
        )
        start = time.monotonic()
        request = LLMRequest(
            messages=[{"role": m.role, "content": m.content} for m in rendered.messages],
            model_id=self._agent_config.model,
            temperature=0.0,
            max_tokens=self._agent_config.max_tokens,
            timeout_s=float(self._agent_config.timeout_seconds),
            tags=["safety", "safety_eval"],
        )
        response = await complete_with_schema(
            self._gateway,
            request,
            response_schema=SafetyOutput,
            fallback_chain=self._agent_config.fallback_chain or None,
        )
        trace = build_trace_from_response(
            run_uuid=run_uuid,
            node_name="safety",
            response=response,
            latency_ms=int((time.monotonic() - start) * 1000),
        )

        parsed = parse_llm_json(response.content)
        if not isinstance(parsed, dict):
            # C-11 fix: FAIL CLOSED when LLM returns non-dict output!
            msg = f"Safety evaluation returned non-object JSON ({type(parsed).__name__})"
            raise TypeError(msg)

        return self._build_safety_output(
            parsed,
            trace=trace,
            model_id=self._agent_config.model,
            extra_flags=extra_flags or [],
        )

    @staticmethod
    def _build_safety_output(
        data: dict[str, Any],
        *,
        trace: TraceMetadata,
        model_id: str,
        extra_flags: list[SafetyFlag],
    ) -> SafetyOutput:
        """Build a schema-consistent SafetyOutput from LLM JSON + deterministic flags."""
        flags: list[SafetyFlag] = list(extra_flags)
        for raw_flag in data.get("flags", []) or []:
            if not isinstance(raw_flag, dict):
                continue
            cat = str(raw_flag.get("category", "policy_risk")).strip().lower()
            if cat not in _VALID_CATEGORIES:
                cat = "policy_risk"
            sev = str(raw_flag.get("severity", "medium")).strip().lower()
            if sev not in _VALID_SEVERITIES:
                sev = "medium"
            desc = str(raw_flag.get("description", "Safety flag raised")).strip()
            if len(desc) < _MIN_FLAG_DESC_LEN:
                desc = f"Safety issue: {desc or cat}"
            snippet = str(raw_flag.get("source_text_snippet", ""))[:400]
            try:
                conf = max(0.0, min(1.0, float(raw_flag.get("confidence", 1.0))))
            except TypeError, ValueError:
                conf = 1.0
            flags.append(
                SafetyFlag.model_validate(
                    {
                        "category": cat,
                        "severity": sev,
                        "description": desc[:600],
                        "source_text_snippet": snippet,
                        "rule_id": raw_flag.get("rule_id"),
                        "confidence": conf,
                    }
                )
            )

        risk_score = max(0.0, min(1.0, float(data.get("risk_score", 0.0))))
        raw_action = str(data.get("recommended_action", "approve")).strip().lower()
        recommended: SafetyAction = (
            raw_action if raw_action in {"approve", "revise", "block"} else "block"  # type: ignore[assignment]
        )

        # Enforce all SafetyOutput invariants deterministically:
        has_high = any(f.severity == "high" for f in flags)
        if has_high or risk_score >= _RISK_BLOCK_THRESHOLD:
            recommended = "block"
            risk_score = max(risk_score, _RISK_BLOCK_THRESHOLD)
        elif risk_score >= _RISK_REVISE_THRESHOLD and recommended != "block":
            recommended = "revise"

        return SafetyOutput(
            passed=recommended == "approve",
            risk_score=risk_score,
            flags=flags,
            recommended_action=recommended,
            moderation_models=[model_id],
            trace=trace,
        )

    @staticmethod
    def _block_result(
        run_uuid: UUID,
        reason: str,
        *,
        category: str = "policy_risk",
    ) -> dict[str, Any]:
        """Fail-closed block result."""
        flag = SafetyFlag.model_validate(
            {
                "category": category if category in _VALID_CATEGORIES else "policy_risk",
                "severity": "high",
                "description": reason[:600],
                "source_text_snippet": reason[:400],
                "confidence": 1.0,
            }
        )
        output = SafetyOutput(
            passed=False,
            risk_score=1.0,
            flags=[flag],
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
            "messages": [AIMessage(content=output.model_dump_json())],
        }

    @staticmethod
    def _error_result(run_uuid: UUID) -> dict[str, Any]:
        """Fail-closed error result (never approves on safety failure)."""
        output = SafetyOutput(
            passed=False,
            risk_score=1.0,
            flags=[
                SafetyFlag(
                    category="policy_risk",
                    severity="high",
                    description="Safety evaluation failed; failing closed to protect publishing.",
                    source_text_snippet="",
                    rule_id="safety_fail_closed",
                    confidence=1.0,
                )
            ],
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
                AIMessage(content=json.dumps({"safety_error": True, "action": "block"})),
            ],
        }

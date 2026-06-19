"""Human Checkpoint node — interrupt, notify, handle approval/feedback/reject.

Implements the Human Checkpoint interrupt node that dispatches notifications,
calls interrupt() for human input, and processes the decision.

References:
    - PRD US-04, Doc #4 F-08, BR-01, BR-13
    - Doc #7 §17, EC-08a, EC-08d, AC-08.1, AC-08.4
"""

from __future__ import annotations

from datetime import UTC, datetime
import hashlib
import os
from typing import TYPE_CHECKING, Any

from langgraph.types import interrupt
import structlog

from pred17ator.config.loader import get_config
from pred17ator.models.tools import make_idempotency_key
from pred17ator.models.user import HumanCheckpointDecision, UserFeedback
from pred17ator.tools.notifications import NotificationPayload, verify_hmac_token

if TYPE_CHECKING:
    from collections.abc import Callable

    from pred17ator.graph.state import GraphState
    from pred17ator.tools.notifications import ChannelRegistry

logger = structlog.get_logger(__name__)

# Critic rubric quality target (0-100 overall_score). Mirrors the Supervisor
# default ``critic_quality_min`` (supervisor.py) so the Human Checkpoint
# notification denominator matches the value actually used for routing.
_DEFAULT_CRITIC_QUALITY_MIN: float = 88.0


def _default_now() -> datetime:
    """Return current UTC datetime."""
    return datetime.now(UTC)


def _compute_draft_hash(draft_markdown: str) -> str:
    """Compute SHA-256 hash of draft content for stale detection."""
    return "sha256:" + hashlib.sha256(draft_markdown.encode()).hexdigest()


def _get_critic_target() -> float:
    """Return the critic quality target used for the routing decision.

    This is the 0-100 rubric ``overall_score`` threshold the Supervisor
    compares ``CriticOutput.overall_score`` against (``critic_quality_min``,
    default 88) -- NOT the Spearman rho calibration floor (``critic_spearman_min``,
    a 0-1 correlation measuring Critic<->human agreement). Conflating the two
    produced misleading notification text ("Critic Score: 75/70"); the
    denominator must match the metric actually used for routing.

    Falls back to the Supervisor default (88.0) if config is unavailable.
    """
    try:
        cfg = get_config("default")
        if hasattr(cfg, "thresholds"):
            # critic_spearman_min is the Spearman rho floor, NOT the rubric
            # target — do NOT scale it. Use the routing-quality default.
            _ = cfg.thresholds.critic_spearman_min
    except Exception:
        logger.debug("config_unavailable_using_default_critic_target")
    return _DEFAULT_CRITIC_QUALITY_MIN


_DEFAULT_BASE_URL = "https://app.pred17ator.local"


def _get_base_url() -> str:
    """Read base URL from environment or config (L-03 fix).

    Falls back to ``app.pred17ator.local`` if not configured.
    """
    return os.environ.get("PRED17_BASE_URL", _DEFAULT_BASE_URL)  # noqa: TID251


def _build_payload(
    state: GraphState,
    draft_text: str,
    draft_hash: str,
    idempotency_key: str,
    platform: str,
) -> NotificationPayload:
    """Build NotificationPayload from GraphState."""
    critic_history = state.get("critic_history", [])
    critic_score = critic_history[-1].overall_score if critic_history else 0.0

    safety_report = state.get("safety_report")
    if safety_report is not None and hasattr(safety_report, "passed"):
        safety_verdict = "passed" if safety_report.passed else "failed"
    else:
        safety_verdict = "Not checked"

    ic = state.get("iteration_count", {})
    base_url = _get_base_url()
    return NotificationPayload(
        thread_id=idempotency_key.split(":", maxsplit=1)[0] if ":" in idempotency_key else "t",
        draft_summary=draft_text[:200],
        critic_score=critic_score,
        critic_target=_get_critic_target(),
        safety_verdict=safety_verdict,
        platform=platform,  # type: ignore[arg-type]
        iteration_count=str(ic) if ic else "{}",
        escalation_tier=0,
        approve_url=f"{base_url}/approve/{idempotency_key}",
        reject_url=f"{base_url}/reject/{idempotency_key}",
        feedback_url=f"{base_url}/feedback/{idempotency_key}",
        draft_hash=draft_hash,
    )


def _make_stale_feedback(now: datetime) -> UserFeedback:
    """Create feedback for stale draft rejection (EC-08a)."""
    return UserFeedback(
        free_text=(
            "Stale draft detected (hash mismatch). "
            "The draft was modified after notification. "
            "Please re-review the updated draft."
        ),
        sentiment="revise",
        received_at=now,
    )


def _process_decision(
    decision: HumanCheckpointDecision,
    now: datetime,
) -> dict[str, Any]:
    """Process the HumanCheckpointDecision and return partial state."""
    # EC-08d: approval + feedback = change, not approval
    if decision.approved and decision.feedback is not None:
        return {
            "feedback_history": [
                UserFeedback(
                    free_text=decision.feedback.free_text,
                    section_targets=decision.feedback.section_targets,
                    sentiment="revise",
                    requested_re_invokes=decision.feedback.requested_re_invokes,
                    is_pii_redacted=decision.feedback.is_pii_redacted,
                    received_at=now,
                )
            ],
            "human_approved": None,
        }

    if decision.approved:
        return {
            "feedback_history": [
                UserFeedback(
                    free_text="Approved by user",
                    sentiment="approve",
                    received_at=now,
                )
            ],
            "human_approved": True,
        }

    # Auto-pause or revision/rejection
    if decision.auto_paused:
        feedback = decision.feedback or UserFeedback(
            free_text="Auto-paused after timeout",
            sentiment="reject",
            received_at=now,
        )
    elif decision.feedback is not None:
        feedback = decision.feedback
    else:
        feedback = UserFeedback(
            free_text="Rejected",
            sentiment="reject",
            received_at=now,
        )

    return {
        "feedback_history": [feedback],
        "human_approved": None,
    }


async def human_checkpoint(
    state: GraphState,
    *,
    channel_registry: ChannelRegistry,
    now_fn: Callable[[], datetime] | None = None,
    idempotency_key: str | None = None,
    platform: str = "medium",
) -> dict[str, Any]:
    """Execute the Human Checkpoint node.

    Dispatches a notification, calls interrupt() to pause for human
    input, and processes the decision.  Returns a partial state
    update to be merged via merge_state(caller="human").

    Args:
        state: Current GraphState.
        channel_registry: ChannelRegistry for notification dispatch.
        now_fn: Injectable clock function (for testing).
        idempotency_key: Optional pre-computed idempotency key.
        platform: Target platform (default "medium").

    Returns:
        Partial state dict with human_approved, feedback_history updates.
    """
    if now_fn is None:
        now_fn = _default_now

    now = now_fn()
    draft = state.get("current_draft")
    draft_text = ""
    if draft is not None and hasattr(draft, "draft_markdown"):
        draft_text = draft.draft_markdown

    draft_hash = _compute_draft_hash(draft_text) if draft_text else ""

    # EC-08a: stale draft detection
    last_hash = state.get("_last_notified_draft_hash")
    if last_hash and draft_hash != last_hash:
        # interrupt still needed to get decision, but we'll reject
        pass

    # Compute idempotency key
    if idempotency_key is None:
        raw_demand = state.get("user_demand", "unknown") or "unknown"
        thread_id = raw_demand[:50]
        ic = state.get("iteration_count", {})
        iteration = sum(v for v in ic.values()) if ic else 0
        idempotency_key = make_idempotency_key(thread_id, "human", iteration)

    payload = _build_payload(state, draft_text, draft_hash, idempotency_key, platform)

    # Dispatch notification within SLA
    dispatch_result = await channel_registry.dispatch(payload, idempotency_key=idempotency_key)
    if not dispatch_result.ok:
        logger.warning(
            "notification_dispatch_failed",
            idempotency_key=idempotency_key,
        )

    # Call interrupt to pause for human input
    decision: HumanCheckpointDecision = interrupt(
        value={
            "draft_hash": draft_hash,
            "critic_score": payload.critic_score,
            "platform": platform,
        }
    )

    # E-2 (TASK-027): AC-08.5 tamper-resistance. The resume decision must
    # carry an HMAC token matching this interrupt's idempotency key. A
    # missing/tampered token blocks approval (human_approved stays None).
    # Non-approval decisions (feedback/revise) pass through regardless —
    # HMAC gates publication, not feedback.
    if decision.approved and not verify_hmac_token(idempotency_key, decision.hmac_token):
        logger.warning(
            "human_checkpoint_hmac_verification_failed",
            idempotency_key=idempotency_key,
        )
        result: dict[str, Any] = {
            "feedback_history": [],
            "human_approved": None,
        }
        if draft_hash:
            result["_last_notified_draft_hash"] = draft_hash
        return result

    # EC-08a: stale approval rejection
    if last_hash and draft_hash != last_hash and decision.approved:
        result = {
            "feedback_history": [_make_stale_feedback(now)],
            "human_approved": None,
        }
    else:
        result = _process_decision(decision, now)

    # E-1 (TASK-027): persist the notified draft hash so the checkpointer
    # carries it across interrupt cycles. Without this write-back the
    # EC-08a stale-draft check above is a no-op (the key was read but
    # never written — ghost-key bug, TASK-023 L-01). The SqliteSaver
    # persists this in the checkpoint; the next interrupt cycle reads it
    # back via state.get("_last_notified_draft_hash").
    if draft_hash:
        result["_last_notified_draft_hash"] = draft_hash
    return result

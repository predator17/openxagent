"""Checkpoint interrupt nodes — topic_checkpoint & human_checkpoint (X-only).

Fixes audit C-08:
1. Declares and uses ``last_notified_draft_hash`` on ``GraphState`` (never
   dropped by LangGraph); Editor clears it on revision so legitimate post-edit
   approvals are never rejected as stale.
2. Includes ``kind`` and ``idempotency_key`` (derived from ``thread_id``) inside
   the ``interrupt()`` payload so the FastAPI studio can sign HMAC tokens cleanly.
3. Adds ``topic_checkpoint`` for 3-angle user topic selection.
4. Supports inline ``edited_posts`` inside ``HumanCheckpointDecision``.
5. Unifies critic quality target denominator to ``85.0`` and platform to ``"x"``.
"""

from __future__ import annotations

from datetime import UTC, datetime
import hashlib
from typing import TYPE_CHECKING, Any

from langgraph.types import interrupt
import structlog

from openxagent.models.base import evolve
from openxagent.models.tools import make_idempotency_key
from openxagent.models.user import (
    HumanCheckpointDecision,
    TopicSelectionDecision,
    UserFeedback,
)
from openxagent.settings import get_settings
from openxagent.tools.notifications import (
    NotificationPayload,
    generate_hmac_token,
    verify_hmac_token,
)

if TYPE_CHECKING:
    from collections.abc import Callable

    from openxagent.graph.state import GraphState
    from openxagent.models.scout import TopicProposal
    from openxagent.models.writer import WriterOutput
    from openxagent.tools.notifications import ChannelRegistry

logger = structlog.get_logger(__name__)

_DEFAULT_CRITIC_QUALITY_MIN: float = 85.0
_X_POST_LIMIT = 280


def _default_now() -> datetime:
    """Return current UTC datetime."""
    return datetime.now(UTC)


def _compute_draft_hash(draft_markdown: str) -> str:
    """Compute SHA-256 hash of draft content for stale detection."""
    return "sha256:" + hashlib.sha256(draft_markdown.encode()).hexdigest()


def _get_critic_target() -> float:
    """Return the unified 0-100 critic quality target (85.0)."""
    return _DEFAULT_CRITIC_QUALITY_MIN


def _get_base_url() -> str:
    """Read studio base URL from typed Settings."""
    try:
        return get_settings().base_url
    except Exception:
        return "http://127.0.0.1:8000"


def _resolve_thread_id(state: GraphState) -> str:
    """Return real thread_id from GraphState, falling back to demand prefix."""
    tid = state.get("thread_id")
    if tid:
        return str(tid)
    raw_demand = state.get("user_demand", "unknown") or "unknown"
    return raw_demand[:50]


def _build_payload(
    state: GraphState,
    draft_text: str,
    draft_hash: str,
    idempotency_key: str,
    platform: str = "x",
) -> NotificationPayload:
    """Build NotificationPayload from GraphState."""
    _ = platform
    critic_history = state.get("critic_history", [])
    critic_score = critic_history[-1].overall_score if critic_history else 0.0

    safety_report = state.get("safety_report")
    if safety_report is not None and hasattr(safety_report, "passed"):
        safety_verdict = "passed" if safety_report.passed else "failed"
    else:
        safety_verdict = "Not checked"

    ic = state.get("iteration_count", {})
    base_url = _get_base_url().rstrip("/")
    thread_id = _resolve_thread_id(state)
    approve_token = generate_hmac_token(
        idempotency_key,
        thread_id=thread_id,
        decision="approve",
    )
    reject_token = generate_hmac_token(
        idempotency_key,
        thread_id=thread_id,
        decision="reject",
    )
    return NotificationPayload(
        thread_id=thread_id,
        draft_summary=draft_text[:200],
        critic_score=critic_score,
        critic_target=_get_critic_target(),
        safety_verdict=safety_verdict,
        platform="x",
        iteration_count=str(ic) if ic else "{}",
        escalation_tier=0,
        approve_url=(
            f"{base_url}/api/campaigns/{thread_id}/approve"
            f"?key={idempotency_key}&token={approve_token}"
        ),
        reject_url=(
            f"{base_url}/api/campaigns/{thread_id}/reject"
            f"?key={idempotency_key}&token={reject_token}"
        ),
        feedback_url=f"{base_url}/?campaign={thread_id}",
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


def _apply_edited_posts(
    draft: WriterOutput | None,
    edited_posts: list[str] | None,
) -> WriterOutput | None:
    """Return updated WriterOutput when user submitted inline edited X posts."""
    if draft is None or not edited_posts:
        return draft
    cleaned = [p.strip()[:_X_POST_LIMIT] for p in edited_posts if p and p.strip()]
    if not cleaned:
        return draft
    new_x = evolve(draft.x_thread, thread_posts=cleaned)
    new_md = "\n\n".join(f"## Post {i + 1}\n{post}" for i, post in enumerate(cleaned))
    return evolve(
        draft,
        x_thread=new_x,
        draft_markdown=new_md,
        word_count=len(new_md.split()),
    )


def _process_decision(
    decision: HumanCheckpointDecision,
    now: datetime,
    draft: WriterOutput | None = None,
) -> dict[str, Any]:
    """Process the HumanCheckpointDecision and return partial state."""
    updated_draft = _apply_edited_posts(draft, decision.edited_posts)
    draft_updates: dict[str, Any] = {}
    if updated_draft is not None and updated_draft is not draft:
        draft_updates["current_draft"] = updated_draft
        draft_updates["draft_history"] = [updated_draft]
        draft_updates["edited_thread_posts"] = list(updated_draft.x_thread.thread_posts)

    # EC-08d: approval + feedback = change request, not immediate approval
    if decision.approved and decision.feedback is not None:
        return {
            **draft_updates,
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
            "revision_requested": True,
        }

    if decision.approved:
        return {
            **draft_updates,
            "feedback_history": [
                UserFeedback(
                    free_text="Approved by user",
                    sentiment="approve",
                    received_at=now,
                )
            ],
            "human_approved": True,
            "revision_requested": False,
        }

    # Auto-pause, revision, or explicit rejection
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

    is_revise = feedback.sentiment == "revise"
    return {
        **draft_updates,
        "feedback_history": [feedback],
        "human_approved": None if is_revise else False,
        "revision_requested": is_revise,
    }


async def topic_checkpoint(
    state: GraphState,
    *,
    idempotency_key: str | None = None,
) -> dict[str, Any]:
    """Pause after TopicSelector so the user can choose 1 of 3 X angles.

    Resumed with ``Command(resume=TopicSelectionDecision(...))`` (or a dict
    matching ``TopicSelectionDecision``).
    """
    alternatives: list[TopicProposal] = list(state.get("topic_alternatives") or [])
    current_topic = state.get("topic_proposal")
    if not alternatives and current_topic is not None:
        alternatives = [current_topic]

    thread_id = _resolve_thread_id(state)
    idem_key = idempotency_key or make_idempotency_key(thread_id, "topic_checkpoint", 0)

    raw_decision: Any = interrupt(
        value={
            "kind": "topic_selection",
            "idempotency_key": idem_key,
            "alternatives": [p.model_dump(mode="json") for p in alternatives],
        }
    )

    if isinstance(raw_decision, TopicSelectionDecision):
        decision = raw_decision
    elif isinstance(raw_decision, dict):
        decision = TopicSelectionDecision.model_validate(raw_decision)
    elif isinstance(raw_decision, int):
        decision = TopicSelectionDecision(selected_index=max(0, raw_decision))
    else:
        decision = TopicSelectionDecision(selected_index=0)

    if not alternatives:
        return {
            "selected_topic_index": 0,
            "topic_confirmed": True,
        }

    idx = min(max(decision.selected_index, 0), len(alternatives) - 1)
    chosen = alternatives[idx]
    updates: dict[str, Any] = {}
    if decision.custom_title and decision.custom_title.strip():
        updates["title"] = decision.custom_title.strip()
    if decision.custom_angle and decision.custom_angle.strip():
        updates["angle"] = decision.custom_angle.strip()
    if updates:
        chosen = evolve(chosen, **updates)

    return {
        "topic_proposal": chosen,
        "selected_topic_index": idx,
        "topic_confirmed": True,
    }


async def human_checkpoint(  # noqa: PLR0912
    state: GraphState,
    *,
    channel_registry: ChannelRegistry | None = None,
    now_fn: Callable[[], datetime] | None = None,
    idempotency_key: str | None = None,
    platform: str = "x",
) -> dict[str, Any]:
    """Execute the Human Review Checkpoint interrupt node (X-only)."""
    if now_fn is None:
        now_fn = _default_now

    now = now_fn()
    draft = state.get("current_draft")
    draft_text = ""
    if draft is not None and hasattr(draft, "draft_markdown"):
        draft_text = draft.draft_markdown

    draft_hash = _compute_draft_hash(draft_text) if draft_text else ""
    last_hash = state.get("last_notified_draft_hash")

    thread_id = _resolve_thread_id(state)
    if idempotency_key is None:
        ic = state.get("iteration_count", {})
        iteration = sum(v for v in ic.values()) if ic else 0
        idempotency_key = make_idempotency_key(thread_id, "human", iteration)

    payload = _build_payload(state, draft_text, draft_hash, idempotency_key, platform)

    if channel_registry is not None:
        dispatch_result = await channel_registry.dispatch(payload, idempotency_key=idempotency_key)
        if not dispatch_result.ok:
            logger.warning(
                "notification_dispatch_failed",
                idempotency_key=idempotency_key,
            )

    # Expose idempotency_key & kind so FastAPI studio / callbacks can sign HMAC.
    raw_decision: Any = interrupt(
        value={
            "kind": "human_review",
            "idempotency_key": idempotency_key,
            "draft_hash": draft_hash,
            "critic_score": payload.critic_score,
            "platform": "x",
        }
    )

    if isinstance(raw_decision, HumanCheckpointDecision):
        decision = raw_decision
    elif isinstance(raw_decision, dict):
        decision = HumanCheckpointDecision.model_validate(raw_decision)
    else:
        msg = f"Unexpected human_checkpoint resume payload: {type(raw_decision).__name__}"
        raise TypeError(msg)

    # AC-08.5 tamper-resistance: approval requires valid decision+thread bound HMAC token.
    if decision.approved and not verify_hmac_token(
        idempotency_key,
        decision.hmac_token,
        thread_id=thread_id,
        decision="approve",
    ):
        logger.warning(
            "human_checkpoint_hmac_verification_failed",
            idempotency_key=idempotency_key,
        )
        result: dict[str, Any] = {
            "feedback_history": [],
            "human_approved": None,
            "revision_requested": False,
        }
        if draft_hash:
            result["last_notified_draft_hash"] = draft_hash
        return result

    # EC-08a: stale approval rejection (Editor clears last_notified_draft_hash on edit)
    if last_hash and draft_hash and draft_hash != last_hash and decision.approved:
        result = {
            "feedback_history": [_make_stale_feedback(now)],
            "human_approved": None,
            "revision_requested": True,
        }
    else:
        result = _process_decision(decision, now, draft=draft)

    if draft_hash:
        result["last_notified_draft_hash"] = draft_hash
    return result

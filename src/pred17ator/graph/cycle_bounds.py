"""Cycle-bounds guard — differentiated exhaustion + delta-Critic escalation.

Fixes audit C-04:
1. ``NODE_TO_COUNTER`` maps ``editor`` (NOT both ``editor`` and ``critic``) to
   ``editor_critic``, so a limit of 3 grants 3 completed refinement rounds
   instead of exhausting after 1 edit.
2. ``CycleBoundsGuard._check_exhaustion`` scopes each counter to its guarded
   node set so an exhausted ``editor_critic`` / ``researcher`` / ``safety``
   counter NEVER overrides ``publisher`` / ``analyst`` / ``end`` once the
   human approves!
3. Overridden reasons are safely truncated to <= 400 chars so
   ``RoutingDecision`` stays schema-valid.

References:
    - PRD §Cycle Bounds; HLD §7.2-7.3; ADR-0007
    - Doc #7 §12.2; AT-039, AT-094
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any

import structlog
import yaml

if TYPE_CHECKING:
    from collections.abc import Sequence

    from pred17ator.models.critic import CriticOutput
    from pred17ator.models.routing import RoutingDecision
    from pred17ator.models.writer import WriterOutput

logger = structlog.get_logger(__name__)

# ---------------------------------------------------------------------------
# Single source of truth
# ---------------------------------------------------------------------------

CYCLE_LIMITS: dict[str, int] = {
    "editor_critic": 3,
    "researcher": 2,
    "human_editor": 5,
    "safety": 2,
}

# Only count completed revision rounds (editor -> critic counts 1 cycle on editor).
NODE_TO_COUNTER: dict[str, str] = {
    "editor": "editor_critic",
    "researcher": "researcher",
    "safety": "safety",
    "human": "human_editor",
}

# Nodes guarded by each cycle counter (audit C-04: never hijack publisher/end/analyst).
_COUNTER_GUARDED_NODES: dict[str, frozenset[str]] = {
    "editor_critic": frozenset({"editor", "critic"}),
    "researcher": frozenset({"researcher"}),
    "human_editor": frozenset({"human", "editor"}),
    "safety": frozenset({"safety", "editor"}),
}

CYCLE_EXHAUSTION_BEHAVIORS: dict[str, dict[str, str]] = {
    "editor_critic": {
        "next_node": "human",
        "reason_signal": "cycle_exhausted_editor_critic",
    },
    "researcher": {
        "next_node": "human",
        "reason_signal": "publish-blocked: researcher cycle exhausted",
    },
    "human_editor": {
        "next_node": "end",
        "reason_signal": "human_editor cycle exhausted",
    },
    "safety": {
        "next_node": "human",
        "reason_signal": "safety cycle exhausted: force block",
    },
}

_DELTA_CRITIC_THRESHOLD: float = 5.0
_MAX_REASON_LEN = 400


def _clamp_reason(text: str) -> str:
    """Ensure RoutingDecision.reason respects max_length=400."""
    if len(text) <= _MAX_REASON_LEN:
        return text
    return text[: _MAX_REASON_LEN - 3] + "..."


# ---------------------------------------------------------------------------
# Config loader — reads cycle-policy-v1.0.yaml when present
# ---------------------------------------------------------------------------


def load_cycle_policy(
    path: Path,
) -> dict[str, Any] | None:
    """Load cycle policy from an external YAML config file."""
    if not path.exists():
        return None

    with path.open("r") as f:
        data = yaml.safe_load(f)

    if data is None:
        return None

    return {
        "limits": data.get("limits", {}),
        "delta_critic_threshold": data.get("delta_critic_threshold", 5.0),
        "exhaustion_behaviors": data.get("exhaustion_behaviors", {}),
    }


def apply_cycle_policy(path: Path | None = None) -> None:
    """Apply an external cycle policy, mutating module-level defaults in place."""
    global _DELTA_CRITIC_THRESHOLD  # noqa: PLW0603

    if path is None:
        path = Path(__file__).resolve()
        for _ in range(10):
            candidate = path / "config" / "cycle-policy-v1.0.yaml"
            if candidate.exists():
                path = candidate
                break
            path = path.parent
        else:
            return

    result = load_cycle_policy(path)
    if result is None:
        return

    CYCLE_LIMITS.update(result["limits"])
    _DELTA_CRITIC_THRESHOLD = result["delta_critic_threshold"]
    CYCLE_EXHAUSTION_BEHAVIORS.update(result["exhaustion_behaviors"])


# ---------------------------------------------------------------------------
# CycleBudget — frozen dataclass for typed iteration counters
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class CycleBudget:
    """Immutable snapshot of cycle iteration counters."""

    editor_critic: int = 0
    researcher: int = 0
    human_editor: int = 0
    safety: int = 0

    @classmethod
    def from_dict(cls, data: dict[str, int]) -> CycleBudget:
        """Create a CycleBudget from an iteration_count dict."""
        return cls(
            editor_critic=data.get("editor_critic", 0),
            researcher=data.get("researcher", 0),
            human_editor=data.get("human_editor", 0),
            safety=data.get("safety", 0),
        )


# ---------------------------------------------------------------------------
# Delta-Critic helper
# ---------------------------------------------------------------------------


def compute_critic_delta(
    critic_history: Sequence[CriticOutput],
) -> float | None:
    """Compute the delta between the last two critic overall_score values."""
    if len(critic_history) < 2:
        return None
    last = critic_history[-1].overall_score
    prev = critic_history[-2].overall_score
    return last - prev


# ---------------------------------------------------------------------------
# CycleBoundsGuard — stateless check
# ---------------------------------------------------------------------------


class CycleBoundsGuard:
    """Stateless guard that enforces cycle-bounds and delta-Critic escalation."""

    @staticmethod
    def check(
        routing: RoutingDecision,
        iteration_count: dict[str, int],
        critic_history: Sequence[CriticOutput] | None = None,
    ) -> RoutingDecision:
        """Check cycle bounds and delta-Critic escalation."""
        routing = CycleBoundsGuard._check_exhaustion(routing, iteration_count)

        if critic_history is not None:
            routing = CycleBoundsGuard._check_delta_escalation(
                routing,
                critic_history,
            )

        return routing

    @staticmethod
    def _check_exhaustion(
        routing: RoutingDecision,
        iteration_count: dict[str, int],
    ) -> RoutingDecision:
        """Check differentiated cycle exhaustion scoped to the target node.

        Audit C-04: never override forward/terminal nodes (``publisher``,
        ``analyst``, ``end``) due to an earlier exhausted refinement cycle.
        """
        # Forward post-approval nodes and terminal end are never blocked by
        # earlier refinement cycle exhaustion.
        if routing.next_node in {"publisher", "analyst", "end"}:
            return routing

        for counter_key, behavior in CYCLE_EXHAUSTION_BEHAVIORS.items():
            limit = CYCLE_LIMITS[counter_key]
            current_val = iteration_count.get(counter_key, 0)

            if current_val < limit:
                continue

            guarded_nodes = _COUNTER_GUARDED_NODES.get(counter_key, frozenset())
            if routing.next_node not in guarded_nodes:
                continue

            target_node = behavior["next_node"]
            reason_signal = behavior["reason_signal"]

            if routing.next_node == target_node:
                continue

            logger.info(
                "cycle_exhausted",
                counter=counter_key,
                value=current_val,
                limit=limit,
                target=target_node,
            )
            return routing.model_copy(
                update={
                    "next_node": target_node,
                    "reason": _clamp_reason(f"{reason_signal}. Original: {routing.reason}"),
                },
            )

        return routing

    @staticmethod
    def _check_delta_escalation(
        routing: RoutingDecision,
        critic_history: Sequence[CriticOutput],
    ) -> RoutingDecision:
        """Check delta-Critic escalation per AT-039."""
        if routing.next_node not in {"editor", "critic"}:
            return routing
        delta = compute_critic_delta(critic_history)
        if delta is None:
            return routing

        if delta < _DELTA_CRITIC_THRESHOLD:
            logger.info(
                "delta_critic_escalation",
                delta=delta,
                threshold=_DELTA_CRITIC_THRESHOLD,
            )
            return routing.model_copy(
                update={
                    "next_node": "human",
                    "reason": _clamp_reason(
                        f"Delta-Critic escalation: improvement {delta:.1f} "
                        f"< {_DELTA_CRITIC_THRESHOLD}. "
                        f"Original: {routing.reason}"
                    ),
                },
            )

        return routing


# ---------------------------------------------------------------------------
# Best-draft derivation (EC-04d)
# ---------------------------------------------------------------------------


def derive_last_best_draft(
    critic_history: Sequence[CriticOutput],
    draft_history: Sequence[WriterOutput],
) -> WriterOutput | None:
    """Find the draft with the highest critic score (EC-04d)."""
    if not critic_history or not draft_history:
        return None

    best_idx: int | None = None
    best_score: float = -1.0
    for i, critic in enumerate(critic_history):
        if i < len(draft_history) and critic.overall_score > best_score:
            best_score = critic.overall_score
            best_idx = i

    if best_idx is not None and best_idx < len(draft_history):
        return draft_history[best_idx]

    return None


# ---------------------------------------------------------------------------
# Auto-load external cycle policy on module import
# ---------------------------------------------------------------------------

try:
    apply_cycle_policy()
except Exception:
    logger.warning("cycle_policy_load_failed", exc_info=True)

"""Cycle-bounds guard — differentiated exhaustion + delta-Critic escalation.

Consumed by the Supervisor to enforce PRD §Cycle Bounds and differentiated
exhaustion behaviours (Doc #7 §12.2). Extracted from supervisor.py into
a dedicated, stateless module with typed contracts.

References:
    - PRD §Cycle Bounds (L80-90); HLD §7.2-7.3; ADR-0007
    - Doc #4 F-04 §8, F-09 §13, F-12 §16, BR-04 (L129)
    - Doc #7 §12.2 (L613-622); Doc #9 AT-039 (L614), AT-094 (L617)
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
# Single source of truth — moved from supervisor.py
# ---------------------------------------------------------------------------

CYCLE_LIMITS: dict[str, int] = {
    "editor_critic": 3,
    "researcher": 2,
    "human_editor": 5,
    "safety": 2,
}

NODE_TO_COUNTER: dict[str, str] = {
    "editor": "editor_critic",
    "critic": "editor_critic",
    "researcher": "researcher",
    "safety": "safety",
    "human": "human_editor",
}

# Differentiated exhaustion behaviours per Doc #7 §12.2.
# Each entry maps a cycle counter to the target next_node and the reason
# signal to embed when that counter exceeds its limit.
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

# Delta-Critic escalation threshold (AT-039).
# Escalate to human when the improvement between consecutive CriticOutput
# overall_score values is strictly less than this value.
_DELTA_CRITIC_THRESHOLD: float = 5.0


# ---------------------------------------------------------------------------
# Config loader — reads cycle-policy-v1.0.yaml when present
# ---------------------------------------------------------------------------


def load_cycle_policy(
    path: Path,
) -> dict[str, Any] | None:
    """Load cycle policy from an external YAML config file.

    Returns a dict with keys ``limits``, ``delta_critic_threshold``,
    and ``exhaustion_behaviors`` when the file exists and parses
    successfully.  Returns ``None`` when the file does not exist,
    allowing callers to fall back to hardcoded defaults.

    Args:
        path: Path to ``config/cycle-policy-v1.0.yaml``.

    Returns:
        Dict with ``limits``, ``delta_critic_threshold``,
        ``exhaustion_behaviors`` keys, or ``None``.
    """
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
    """Apply an external cycle policy, mutating module-level defaults in place.

    When *path* is ``None``, looks for ``config/cycle-policy-v1.0.yaml``
    relative to the repo root.  When the file is missing, the hardcoded
    defaults remain in effect.

    Audit F-06/F-35: partial YAML is *merged* over the defaults with
    in-place mutation.  Rebinding the module globals desyncs consumers
    that did ``from cycle_bounds import CYCLE_LIMITS`` (the supervisor
    does exactly this), and wholesale replacement orphans counters
    iterated by ``CYCLE_EXHAUSTION_BEHAVIORS`` (KeyError on a partial
    ``limits:`` block).  Only ``_DELTA_CRITIC_THRESHOLD`` is rebound
    (immutable float) and must be read via the module namespace.

    Args:
        path: Explicit path to the YAML policy file.
    """
    global _DELTA_CRITIC_THRESHOLD  # noqa: PLW0603

    if path is None:
        # Walk up to find config/ directory (repo root).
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
    """Immutable snapshot of cycle iteration counters.

    A plain frozen dataclass (not Pydantic) to avoid over-engineering a
    simple counter container.

    Attributes:
        editor_critic: Editor-Critic cycle counter (limit 3).
        researcher: Researcher cycle counter (limit 2).
        human_editor: Human-Editor cycle counter (limit 5).
        safety: Safety cycle counter (limit 2).
    """

    editor_critic: int = 0
    researcher: int = 0
    human_editor: int = 0
    safety: int = 0

    @classmethod
    def from_dict(cls, data: dict[str, int]) -> CycleBudget:
        """Create a CycleBudget from an iteration_count dict.

        Missing keys default to zero.

        Args:
            data: Dict with optional ``editor_critic``, ``researcher``,
                ``human_editor``, ``safety`` integer values.

        Returns:
            Frozen CycleBudget instance.
        """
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
    """Compute the delta between the last two critic overall_score values.

    Returns ``None`` when fewer than two entries exist (delta impossible).

    Args:
        critic_history: Chronological list of CriticOutput instances.

    Returns:
        ``last.overall_score - second_last.overall_score``, or ``None``
        when ``len(critic_history) < 2``.
    """
    if len(critic_history) < 2:
        return None
    last = critic_history[-1].overall_score
    prev = critic_history[-2].overall_score
    return last - prev


# ---------------------------------------------------------------------------
# CycleBoundsGuard — stateless check
# ---------------------------------------------------------------------------


class CycleBoundsGuard:
    """Stateless guard that enforces cycle-bounds and delta-Critic escalation.

    All state is passed as arguments; no instance state is held.
    The ``check`` method evaluates differentiated exhaustion per Doc #7 §12.2
    and delta-Critic escalation per AT-039.
    """

    @staticmethod
    def check(
        routing: RoutingDecision,
        iteration_count: dict[str, int],
        critic_history: Sequence[CriticOutput] | None = None,
    ) -> RoutingDecision:
        """Check cycle bounds and delta-Critic escalation.

        Evaluation order (per HLD §7.3):
            1. Differentiated cycle exhaustion (Doc #7 §12.2)
            2. Delta-Critic escalation (AT-039)

        If any cycle counter exceeds its limit, the routing is overridden
        with the differentiated next_node and reason_signal. Otherwise,
        if the critic delta is strictly less than 5.0, the routing is
        escalated to human.

        Terminal nodes (``"human"``, ``"end"``) are never overridden by
        cycle exhaustion but can still be overridden by a *different*
        exhaustion path (e.g. human_editor exhaustion overrides a
        ``"human"`` routing to ``"end"``).

        Args:
            routing: Current RoutingDecision from rule engine or LLM fallback.
            iteration_count: Current iteration counters dict.
            critic_history: Chronological CriticOutput list.  ``None`` or
                fewer than 2 entries disables delta-Critic escalation.

        Returns:
            Possibly overridden RoutingDecision.
        """
        # Phase 1: Differentiated cycle exhaustion (Doc #7 §12.2)
        routing = CycleBoundsGuard._check_exhaustion(routing, iteration_count)

        # Phase 2: Delta-Critic escalation (AT-039)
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
        """Check differentiated cycle exhaustion per Doc #7 §12.2.

        Each counter has its own limit and target next_node. The first
        exhausted counter wins. Terminal nodes are only overridden when
        the exhaustion target differs from the current next_node.

        Args:
            routing: Current RoutingDecision.
            iteration_count: Current iteration counters.

        Returns:
            Possibly overridden RoutingDecision.
        """
        for counter_key, behavior in CYCLE_EXHAUSTION_BEHAVIORS.items():
            limit = CYCLE_LIMITS[counter_key]
            current_val = iteration_count.get(counter_key, 0)

            if current_val < limit:
                continue

            target_node = behavior["next_node"]
            reason_signal = behavior["reason_signal"]

            # Skip if already at a terminal node, UNLESS this exhaustion
            # targets a different terminal (e.g. human -> end for human_editor).
            if routing.next_node in {"human", "end"}:
                if routing.next_node == target_node:
                    continue
                # Allow human_editor exhaustion to override "human" -> "end"
                # and other cross-terminal overrides per spec.
                # But for most cases, if already at human/end, skip.
                # Only override if target is different.
                if counter_key != "human_editor":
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
                    "reason": (f"{reason_signal}. Original: {routing.reason}"),
                },
            )

        return routing

    @staticmethod
    def _check_delta_escalation(
        routing: RoutingDecision,
        critic_history: Sequence[CriticOutput],
    ) -> RoutingDecision:
        """Check delta-Critic escalation per AT-039.

        When the improvement between consecutive critic scores is
        strictly less than 5.0, escalate to human regardless of iteration
        count. Only applies when at least 2 critic entries exist.

        Args:
            routing: Current RoutingDecision (possibly already overridden).
            critic_history: Chronological CriticOutput list.

        Returns:
            Possibly overridden RoutingDecision.
        """
        # AT-039 scope (audit F-31): delta escalation exists to pre-empt
        # CONTINUING the editor<->critic cycle on a plateau. It must never
        # hijack terminal/forward routing (publisher/end/human) — doing so
        # livelocked the approve->publish path whenever the last refinement
        # gained < 5 points.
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
                    "reason": (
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
    """Find the draft with the highest critic score (EC-04d).

    Each entry in ``draft_history`` corresponds to the same index in
    ``critic_history`` (each edit produces one critic evaluation).
    Returns the ``draft_history`` entry whose matching
    ``critic_history`` entry has the highest ``overall_score``.

    Args:
        critic_history: Chronological CriticOutput list.
        draft_history: Chronological WriterOutput list.

    Returns:
        Best-scoring ``WriterOutput`` or ``None`` when insufficient
        data exists.
    """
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

# Audit F-35: import-time policy load failures must be LOUD —
# contextlib.suppress(Exception) hid malformed change-controlled YAML
# (the policy silently reverted to hardcoded defaults). Import still
# survives, but never silently.
try:
    apply_cycle_policy()
except Exception:
    logger.warning("cycle_policy_load_failed", exc_info=True)

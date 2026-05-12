"""Deterministic YAML rule engine for Supervisor routing.

Loads routing rules from ``config/routing-v*.yaml``, pre-compiles
condition expressions, and evaluates them against a flat state dict
extracted from GraphState.  Returns the highest-priority matching
rule or ``None`` (ambiguous) to trigger LLM fallback.

References:
    - PRD SSupervisor Design
    - HLD S7.1 deterministic router
    - ADR-0002 (YAML rule engine + LLM fallback)
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path  # noqa: TC003
from types import CodeType  # noqa: TC003
from typing import Any

import structlog
import yaml

logger = structlog.get_logger(__name__)


# ---------------------------------------------------------------------------
# Data structures
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class Rule:
    """A single routing rule loaded from YAML.

    Attributes:
        condition: Raw condition string from YAML.
        next_node: Target node when condition matches.
        priority: Higher priority rules are evaluated first.
        description: Human-readable rule description.
        compiled: Pre-compiled condition bytecode (set after init).
    """

    condition: str
    next_node: str
    priority: int
    description: str
    compiled: CodeType | None = None


@dataclass(frozen=True)
class RuleMatch:
    """Result of a successful rule evaluation.

    Attributes:
        next_node: Target node from the matched rule.
        rule_id: Identifier (``"P<priority>"``) of the matched rule.
        description: Human-readable description of the matched rule.
        priority: Priority value of the matched rule.
    """

    next_node: str
    rule_id: str
    description: str
    priority: int


# ---------------------------------------------------------------------------
# _RuleEngine
# ---------------------------------------------------------------------------

# Namespace for eval: only state variables + true/false aliases.
# YAML condition strings use ``true``/``false`` (lowercase) which
# are not Python keywords, so we inject them as aliases.
_RESTRICTED_GLOBALS: dict[str, Any] = {
    "__builtins__": {},
    "true": True,
    "false": False,
}


class _RuleEngine:
    """Deterministic YAML rule engine for Supervisor routing.

    Loads rules from a YAML file, pre-compiles condition expressions
    for performance, and evaluates them against a flat state dict
    using a restricted namespace (no builtins, no imports).

    Args:
        yaml_path: Path to the routing YAML file.
    """

    def __init__(self, yaml_path: Path) -> None:
        """Load, parse, sort, and pre-compile routing rules."""
        self._yaml_path = yaml_path
        self._rules: list[Rule] = []
        self._default_node: str = "scout"

        _yaml_not_found = f"Routing YAML not found: {yaml_path}"
        if not yaml_path.exists():
            raise FileNotFoundError(_yaml_not_found)

        with yaml_path.open("r") as f:
            data = yaml.safe_load(f)

        if data is None:
            return

        raw_rules = data.get("rules", [])
        self._default_node = data.get("default_node", "scout")

        for raw in raw_rules:
            cond_str = raw["condition"]
            compiled = compile(cond_str, "<rule>", "eval")
            rule = Rule(
                condition=cond_str,
                next_node=raw["next_node"],
                priority=int(raw["priority"]),
                description=raw.get("description", ""),
                compiled=compiled,
            )
            self._rules.append(rule)

        # Sort descending by priority (highest first).
        self._rules.sort(key=lambda r: r.priority, reverse=True)

        logger.debug(
            "rule_engine_loaded",
            rules=len(self._rules),
            default_node=self._default_node,
            yaml_path=str(yaml_path),
        )

    @property
    def rules(self) -> list[Rule]:
        """Return the sorted list of loaded rules."""
        return self._rules

    @property
    def default_node(self) -> str:
        """Return the default node from the YAML config."""
        return self._default_node

    def evaluate(self, state: dict[str, Any]) -> RuleMatch | None:
        """Evaluate rules against *state* and return highest-priority match.

        Iterates rules in priority-descending order; the first rule
        whose condition evaluates to ``True`` wins.  Returns ``None``
        when no rule matches (ambiguous state, triggers LLM fallback).

        Args:
            state: Flat dict of state variables extracted from
                GraphState (booleans, counters, thresholds).

        Returns:
            RuleMatch on success, or ``None`` if ambiguous.
        """
        for rule in self._rules:
            if rule.compiled is None:
                continue
            try:
                result = eval(  # noqa: S307  # nosec B307
                    rule.compiled,
                    _RESTRICTED_GLOBALS,
                    state,
                )
            except Exception:
                logger.warning(
                    "rule_condition_error",
                    condition=rule.condition,
                    rule_id=f"P{rule.priority}",
                )
                continue

            if result:
                return RuleMatch(
                    next_node=rule.next_node,
                    rule_id=f"P{rule.priority}",
                    description=rule.description,
                    priority=rule.priority,
                )

        return None

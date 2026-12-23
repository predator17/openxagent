"""Deterministic YAML rule engine for Supervisor routing.

Loads routing rules from ``config/routing-v*.yaml``, validates & pre-parses
condition expressions into a strictly allowlisted AST (zero ``eval()`` or
``compile()``), and evaluates them against a flat state dict extracted from
GraphState. Returns the highest-priority matching rule or ``None`` (ambiguous)
to trigger LLM fallback.
"""

from __future__ import annotations

import ast
from dataclasses import dataclass
import operator
from typing import TYPE_CHECKING, Any

import structlog
import yaml

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping
    from pathlib import Path

logger = structlog.get_logger(__name__)

# YAML condition strings use lowercase boolean/null literals.
_LITERAL_NAME_ALIASES: dict[str, object] = {
    "true": True,
    "false": False,
    "True": True,
    "False": False,
    "none": None,
    "None": None,
}

_ALLOWED_BOOL_OP_TYPES: frozenset[type[ast.boolop]] = frozenset({ast.And, ast.Or})
_ALLOWED_UNARY_OP_TYPES: frozenset[type[ast.unaryop]] = frozenset({ast.Not, ast.USub, ast.UAdd})
_ALLOWED_CONSTANT_TYPES: frozenset[type[object]] = frozenset({bool, int, float, str, type(None)})

_CMP_DISPATCH: dict[type[ast.cmpop], Callable[[Any, Any], bool]] = {
    ast.Eq: lambda a, b: bool(operator.eq(a, b)),
    ast.NotEq: lambda a, b: bool(operator.ne(a, b)),
    ast.Lt: lambda a, b: bool(operator.lt(a, b)),
    ast.LtE: lambda a, b: bool(operator.le(a, b)),
    ast.Gt: lambda a, b: bool(operator.gt(a, b)),
    ast.GtE: lambda a, b: bool(operator.ge(a, b)),
    ast.In: lambda a, b: bool(a in b),
    ast.NotIn: lambda a, b: bool(a not in b),
    ast.Is: operator.is_,
    ast.IsNot: operator.is_not,
}


# ---------------------------------------------------------------------------
# AST-safe condition parser & evaluator (zero eval / compile / getattr / calls)
# ---------------------------------------------------------------------------


def _validate_operator_node(node: ast.BoolOp | ast.UnaryOp | ast.Compare) -> None:
    """Validate an allowlisted operator AST node and its child expressions."""
    if isinstance(node, ast.BoolOp):
        if type(node.op) not in _ALLOWED_BOOL_OP_TYPES:
            msg = f"Disallowed boolean operator: {type(node.op).__name__}"
            raise ValueError(msg)
        for value in node.values:
            _validate_ast_node(value)
        return
    if isinstance(node, ast.UnaryOp):
        if type(node.op) not in _ALLOWED_UNARY_OP_TYPES:
            msg = f"Disallowed unary operator: {type(node.op).__name__}"
            raise ValueError(msg)
        _validate_ast_node(node.operand)
        return
    _validate_ast_node(node.left)
    for op in node.ops:
        if type(op) not in _CMP_DISPATCH:
            msg = f"Disallowed comparison operator: {type(op).__name__}"
            raise ValueError(msg)
    for comparator in node.comparators:
        _validate_ast_node(comparator)


def _validate_leaf_node(node: ast.Name | ast.Constant) -> None:
    """Validate an allowlisted identifier or literal constant node."""
    if isinstance(node, ast.Name):
        if type(node.ctx) is not ast.Load:
            msg = f"Disallowed name context for '{node.id}'"
            raise ValueError(msg)
        if node.id.startswith("_") or "__" in node.id:
            msg = f"Disallowed identifier in rule condition: '{node.id}'"
            raise ValueError(msg)
        return
    if type(node.value) not in _ALLOWED_CONSTANT_TYPES:
        msg = f"Disallowed constant type: {type(node.value).__name__}"
        raise ValueError(msg)


def _validate_ast_node(node: ast.AST) -> None:
    """Recursively validate *node* against the strict boolean expression allowlist."""
    if isinstance(node, ast.Expression):
        _validate_ast_node(node.body)
        return
    if isinstance(node, (ast.BoolOp, ast.UnaryOp, ast.Compare)):
        _validate_operator_node(node)
        return
    if isinstance(node, (ast.Name, ast.Constant)):
        _validate_leaf_node(node)
        return
    if isinstance(node, (ast.List, ast.Tuple, ast.Set)):
        for elt in node.elts:
            _validate_ast_node(elt)
        return
    msg = f"Disallowed syntax in rule condition: {type(node).__name__}"
    raise ValueError(msg)


def compile_rule_condition(condition: str) -> ast.Expression:
    """Parse and validate a routing rule condition into an allowlisted AST.

    Rejects function calls, attribute access, subscripting, comprehensions,
    lambdas, and dunder identifiers with ``ValueError``.
    """
    if not isinstance(condition, str) or not condition.strip():
        msg = "Rule condition must be a non-empty string"
        raise ValueError(msg)
    try:
        tree = ast.parse(condition, mode="eval")
    except SyntaxError as exc:
        msg = f"Invalid rule condition syntax: {exc}"
        raise ValueError(msg) from exc
    _validate_ast_node(tree)
    return tree


def _eval_bool_op(node: ast.BoolOp, state: Mapping[str, object]) -> object:
    """Evaluate an ``and`` / ``or`` AST boolean operator with Python short-circuiting."""
    if isinstance(node.op, ast.And):
        result: object = True
        for value_node in node.values:
            result = _eval_ast_node(value_node, state)
            if not result:
                return result
        return result
    if isinstance(node.op, ast.Or):
        result = False
        for value_node in node.values:
            result = _eval_ast_node(value_node, state)
            if result:
                return result
        return result
    msg = f"Disallowed boolean operator: {type(node.op).__name__}"
    raise ValueError(msg)


def _eval_unary_op(node: ast.UnaryOp, state: Mapping[str, object]) -> object:
    """Evaluate ``not``, unary ``-``, or unary ``+`` on a validated operand."""
    operand = _eval_ast_node(node.operand, state)
    if isinstance(node.op, ast.Not):
        return not operand
    if isinstance(node.op, ast.USub) and isinstance(operand, (int, float)):
        return -operand
    if isinstance(node.op, ast.UAdd) and isinstance(operand, (int, float)):
        return +operand
    msg = f"Disallowed unary operation: {type(node.op).__name__} on {type(operand).__name__}"
    raise ValueError(msg)


def _eval_compare(node: ast.Compare, state: Mapping[str, object]) -> bool:
    """Evaluate chained comparisons using the allowlisted comparison table."""
    left = _eval_ast_node(node.left, state)
    for op, comparator in zip(node.ops, node.comparators, strict=True):
        cmp_fn = _CMP_DISPATCH.get(type(op))
        if cmp_fn is None:
            msg = f"Disallowed comparison operator: {type(op).__name__}"
            raise ValueError(msg)
        right = _eval_ast_node(comparator, state)
        if not cmp_fn(left, right):
            return False
        left = right
    return True


def _eval_ast_node(node: ast.AST, state: Mapping[str, object]) -> object:  # noqa: PLR0911
    """Recursively evaluate a validated AST node against *state*."""
    if isinstance(node, ast.Expression):
        return _eval_ast_node(node.body, state)
    if isinstance(node, ast.Constant):
        return node.value
    if isinstance(node, ast.Name):
        if node.id.startswith("_") or "__" in node.id:
            msg = f"Disallowed identifier in rule condition: '{node.id}'"
            raise ValueError(msg)
        if node.id in state:
            return state[node.id]
        if node.id in _LITERAL_NAME_ALIASES:
            return _LITERAL_NAME_ALIASES[node.id]
        msg = f"Unknown rule state variable: '{node.id}'"
        raise KeyError(msg)
    if isinstance(node, ast.List):
        return [_eval_ast_node(elt, state) for elt in node.elts]
    if isinstance(node, ast.Tuple):
        return tuple(_eval_ast_node(elt, state) for elt in node.elts)
    if isinstance(node, ast.Set):
        return {_eval_ast_node(elt, state) for elt in node.elts}
    if isinstance(node, ast.UnaryOp):
        return _eval_unary_op(node, state)
    if isinstance(node, ast.BoolOp):
        return _eval_bool_op(node, state)
    if isinstance(node, ast.Compare):
        return _eval_compare(node, state)
    msg = f"Disallowed AST node during evaluation: {type(node).__name__}"
    raise ValueError(msg)


def evaluate_rule_condition(
    condition: ast.Expression | str,
    state: Mapping[str, object],
) -> bool:
    """Safely evaluate a validated AST or raw condition string against *state*."""
    tree = compile_rule_condition(condition) if isinstance(condition, str) else condition
    return bool(_eval_ast_node(tree, state))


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
        compiled: Pre-validated AST expression tree.
    """

    condition: str
    next_node: str
    priority: int
    description: str
    compiled: ast.Expression | None = None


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


class _RuleEngine:
    """Deterministic YAML rule engine for Supervisor routing.

    Loads rules from a YAML file, validates and pre-parses condition
    expressions into an allowlisted AST, and evaluates them against a flat
    state dict with zero ``eval()`` or ``compile()`` calls.

    Args:
        yaml_path: Path to the routing YAML file.
    """

    def __init__(self, yaml_path: Path) -> None:
        """Load, parse, validate, and sort routing rules."""
        self._yaml_path = yaml_path
        self._rules: list[Rule] = []
        self._default_node: str = "scout"

        _yaml_not_found = f"Routing YAML not found: {yaml_path}"
        if not yaml_path.exists():
            raise FileNotFoundError(_yaml_not_found)

        with yaml_path.open("r", encoding="utf-8") as f:
            data = yaml.safe_load(f)

        if data is None:
            return

        raw_rules = data.get("rules", [])
        self._default_node = data.get("default_node", "scout")

        for raw in raw_rules:
            cond_str = raw["condition"]
            parsed_ast = compile_rule_condition(cond_str)
            rule = Rule(
                condition=cond_str,
                next_node=raw["next_node"],
                priority=int(raw["priority"]),
                description=raw.get("description", ""),
                compiled=parsed_ast,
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

        Iterates rules in priority-descending order; the first rule whose
        validated AST evaluates truthy wins. Returns ``None`` when no rule
        matches (ambiguous state, triggers LLM fallback).

        Args:
            state: Flat dict of state variables extracted from GraphState.

        Returns:
            RuleMatch on success, or ``None`` if ambiguous.
        """
        for rule in self._rules:
            if rule.compiled is None:
                continue
            try:
                result = evaluate_rule_condition(rule.compiled, state)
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

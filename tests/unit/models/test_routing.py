"""Tests for RoutingDecision.

References:
    - Doc #7 §12 (RoutingDecision)
    - Doc #9 CT-routing-001..002 (next_node literals, re_invoke whitelist)
    - PRD §Supervisor Design lines 116-121
"""

from __future__ import annotations

from pydantic import ValidationError
import pytest

from pred17ator.models.routing import RoutingDecision

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

_EXPECTED_NEXT_NODES = [
    "scout",
    "topic",
    "researcher",
    "writer",
    "visual",
    "editor",
    "critic",
    "safety",
    "publisher",
    "analyst",
    "human",
    "end",
]


# ---------------------------------------------------------------------------
# RoutingDecision
# ---------------------------------------------------------------------------


class TestRoutingDecision:
    @pytest.mark.parametrize("node", _EXPECTED_NEXT_NODES)
    def test_next_node_twelve_prd_literals_ct_routing_001(self, node: str) -> None:
        """CT-routing-001: next_node ∈ exactly the 12 PRD v1.4 literals."""
        rd = RoutingDecision(
            next_node=node,  # type: ignore[arg-type]
            reason=f"Routing to {node}",
            max_iterations_remaining=5,
        )
        assert rd.next_node == node

    def test_next_node_literal_count_is_twelve(self) -> None:
        """Verify NextNode Literal has exactly 12 values per PRD v1.4."""
        json_schema = RoutingDecision.model_json_schema()
        ref = json_schema["properties"]["next_node"]["$ref"]
        def_name = ref.split("/")[-1]
        enum_values = json_schema["$defs"][def_name]["enum"]
        msg = f"NextNode should have 12 values, got {len(enum_values)}: {enum_values}"
        assert len(enum_values) == 12, msg

    def test_invalid_next_node_rejected(self) -> None:
        with pytest.raises(ValidationError, match="literal"):
            RoutingDecision(
                next_node="invalid_node",  # type: ignore[arg-type]
                reason="Bad route",
                max_iterations_remaining=5,
            )

    def test_re_invoke_nodes_subset_ct_routing_002(self) -> None:
        """CT-routing-002: re_invoke_nodes subset of allowed set."""
        rd = RoutingDecision(
            next_node="writer",
            reason="Re-run writer",
            max_iterations_remaining=3,
            re_invoke_nodes=["researcher", "writer"],
        )
        assert rd.re_invoke_nodes == ["researcher", "writer"]

    def test_re_invoke_nodes_invalid_rejected(self) -> None:
        with pytest.raises(ValidationError, match="invalid nodes"):
            RoutingDecision(
                next_node="writer",
                reason="Bad re-invoke",
                max_iterations_remaining=3,
                re_invoke_nodes=["publisher", "analyst"],
            )

    def test_reason_min_length_boundary(self) -> None:
        rd = RoutingDecision(
            next_node="end",
            reason="abc",
            max_iterations_remaining=0,
        )
        assert len(rd.reason) == 3

    def test_reason_below_min_rejected(self) -> None:
        with pytest.raises(ValidationError, match="at least 3"):
            RoutingDecision(
                next_node="end",
                reason="ab",
                max_iterations_remaining=0,
            )

    def test_reason_max_length(self) -> None:
        with pytest.raises(ValidationError, match="at most 400"):
            RoutingDecision(
                next_node="end",
                reason="x" * 401,
                max_iterations_remaining=0,
            )

    def test_reason_at_max_ok(self) -> None:
        rd = RoutingDecision(
            next_node="end",
            reason="x" * 400,
            max_iterations_remaining=0,
        )
        assert len(rd.reason) == 400

    def test_max_iterations_remaining_non_negative(self) -> None:
        with pytest.raises(ValidationError, match="greater than or equal to 0"):
            RoutingDecision(
                next_node="end",
                reason="Done",
                max_iterations_remaining=-1,
            )

    def test_cost_so_far_usd_non_negative(self) -> None:
        with pytest.raises(ValidationError, match="greater than or equal to 0"):
            RoutingDecision(
                next_node="end",
                reason="Done",
                max_iterations_remaining=0,
                cost_so_far_usd=-1.0,
            )

    def test_cost_cap_usd_non_negative(self) -> None:
        with pytest.raises(ValidationError, match="greater than or equal to 0"):
            RoutingDecision(
                next_node="end",
                reason="Done",
                max_iterations_remaining=0,
                cost_cap_usd=-1.0,
            )

    def test_non_breaking_additions_defaults(self) -> None:
        rd = RoutingDecision(
            next_node="end",
            reason="Complete",
            max_iterations_remaining=0,
        )
        assert rd.re_invoke_nodes == []
        assert rd.rule_id is None
        assert rd.fallback_to_llm is False
        assert rd.cost_so_far_usd == 0.0
        assert rd.cost_cap_usd == 20.0

    def test_fallback_to_llm_true(self) -> None:
        rd = RoutingDecision(
            next_node="writer",
            reason="LLM fallback",
            max_iterations_remaining=5,
            fallback_to_llm=True,
        )
        assert rd.fallback_to_llm is True

    def test_cost_so_far_exceeds_cap_rejected(self) -> None:
        with pytest.raises(ValidationError, match="budget exceeded"):
            RoutingDecision(
                next_node="end",
                reason="Over budget",
                max_iterations_remaining=0,
                cost_so_far_usd=25.0,
                cost_cap_usd=20.0,
            )

    def test_cost_so_far_equals_cap_ok(self) -> None:
        rd = RoutingDecision(
            next_node="end",
            reason="At budget",
            max_iterations_remaining=0,
            cost_so_far_usd=20.0,
            cost_cap_usd=20.0,
        )
        assert rd.cost_so_far_usd == 20.0

    def test_versioned_model_defaults(self) -> None:
        rd = RoutingDecision(
            next_node="end",
            reason="Done",
            max_iterations_remaining=0,
        )
        assert rd.schema_version == "1.0"
        assert rd.correlation_id is not None

    def test_extra_rejected(self) -> None:
        with pytest.raises(ValidationError, match="Extra inputs"):
            RoutingDecision(
                next_node="end",
                reason="Done",
                max_iterations_remaining=0,
                extra=True,  # type: ignore[call-arg]
            )

    def test_re_invoke_nodes_duplicates_ok(self) -> None:
        """Duplicates in re_invoke_nodes are accepted (validator only checks subset)."""
        rd = RoutingDecision(
            next_node="writer",
            reason="Re-run writer twice",
            max_iterations_remaining=3,
            re_invoke_nodes=["writer", "writer"],
        )
        assert rd.re_invoke_nodes == ["writer", "writer"]

    def test_reason_whitespace_strip_interaction(self) -> None:
        """str_strip_whitespace runs before min_length check: '  ab  ' -> 'ab' (len 2) rejected."""
        with pytest.raises(ValidationError, match="at least 3"):
            RoutingDecision(
                next_node="end",
                reason="  ab  ",
                max_iterations_remaining=0,
            )

    def test_reason_whitespace_strip_accepted(self) -> None:
        """str_strip_whitespace strips to 'abc' (len 3) which satisfies min_length."""
        rd = RoutingDecision(
            next_node="end",
            reason="  abc  ",
            max_iterations_remaining=0,
        )
        assert rd.reason == "abc"

    def test_json_roundtrip(self) -> None:
        rd = RoutingDecision(
            next_node="writer",
            reason="Proceed to writing",
            max_iterations_remaining=10,
            re_invoke_nodes=["researcher"],
            cost_so_far_usd=5.5,
            cost_cap_usd=20.0,
        )
        json_str = rd.model_dump_json()
        restored = RoutingDecision.model_validate_json(json_str)
        assert restored.next_node == rd.next_node
        assert restored.reason == rd.reason
        assert restored.max_iterations_remaining == rd.max_iterations_remaining
        assert restored.re_invoke_nodes == rd.re_invoke_nodes
        assert restored.cost_so_far_usd == rd.cost_so_far_usd
        assert restored.cost_cap_usd == rd.cost_cap_usd
        assert restored.schema_version == "1.0"

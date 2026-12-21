"""CI workflow validation test — asserts pr.yml gate contracts.

Parses .github/workflows/pr.yml and verifies every required quality gate
is present, has the correct command, and continues-on-error is false.

References:
    - TASK-002 Acceptance Criteria #3
    - Doc #6 §19 (CI/CD Quality Gates)
    - Doc #9 §21 (CI/CD Pipeline)
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
import yaml

WORKFLOW_PATH = Path(__file__).resolve().parents[2] / ".github" / "workflows" / "pr.yml"

EXPECTED_GATES = {
    "Check formatting (ruff)": "ruff format --check",
    "Check formatting (black)": "black --check",
    "Lint (ruff)": "ruff check",
    "Type check (mypy --strict)": "mypy --strict",
    "Architecture (import-linter)": "lint-imports",
    "Security (bandit)": "bandit",
    "Security (pip-audit)": "pip-audit",
}


def _load_workflow() -> dict[str, Any]:
    """Load and parse the CI workflow YAML."""
    assert WORKFLOW_PATH.is_file(), f"CI workflow not found at {WORKFLOW_PATH}"
    with WORKFLOW_PATH.open() as f:
        data: dict[str, Any] = yaml.safe_load(f)
    return data


def _get_lint_steps(
    workflow: dict[str, Any],
) -> list[dict[str, Any]]:
    steps: list[dict[str, Any]] = workflow["jobs"]["lint"]["steps"]
    return steps


def _find_step(steps: list[dict[str, Any]], name: str) -> dict[str, Any] | None:
    return next((s for s in steps if s.get("name") == name), None)


def _get_triggers(
    workflow: dict[str, Any],
) -> dict[str, Any]:
    # YAML "on" key is parsed as Python True by PyYAML;
    # try both keys to handle either representation.
    raw: dict[Any, Any] = workflow
    on_val: Any = raw.get("on") or raw.get(True)
    return on_val  # type: ignore[no-any-return]


@pytest.fixture(scope="module")
def workflow() -> dict[str, Any]:
    return _load_workflow()


@pytest.fixture(scope="class")
def lint_steps(
    workflow: dict[str, Any],
) -> list[dict[str, Any]]:
    return _get_lint_steps(workflow)


class TestWorkflowStructure:
    """Assert the workflow file has correct triggers and structure."""

    def test_triggers_on_push(self, workflow: dict[str, Any]) -> None:
        triggers = _get_triggers(workflow)
        assert triggers is not None, "No triggers found in workflow"
        assert "push" in triggers

    def test_triggers_on_pull_request(self, workflow: dict[str, Any]) -> None:
        triggers = _get_triggers(workflow)
        assert triggers is not None, "No triggers found in workflow"
        assert "pull_request" in triggers

    def test_has_lint_job(self, workflow: dict[str, Any]) -> None:
        assert "lint" in workflow["jobs"]

    def test_has_test_job(self, workflow: dict[str, Any]) -> None:
        assert "test" in workflow["jobs"]

    def test_has_meta_job(self, workflow: dict[str, Any]) -> None:
        assert "meta" in workflow["jobs"]

    def test_test_depends_on_lint(self, workflow: dict[str, Any]) -> None:
        assert workflow["jobs"]["test"]["needs"] == "lint"

    def test_meta_depends_on_lint(self, workflow: dict[str, Any]) -> None:
        assert workflow["jobs"]["meta"]["needs"] == "lint"

    def test_concurrency_group(self, workflow: dict[str, Any]) -> None:
        assert workflow["concurrency"]["cancel-in-progress"] is True


class TestLintGates:
    """Assert every required lint gate exists with continue-on-error: false."""

    @pytest.mark.parametrize(
        "gate_name",
        list(EXPECTED_GATES.keys()),
        ids=list(EXPECTED_GATES.keys()),
    )
    def test_gate_exists(
        self,
        lint_steps: list[dict[str, Any]],
        gate_name: str,
    ) -> None:
        names = [s.get("name", "") for s in lint_steps]
        assert gate_name in names, f"Missing gate: {gate_name}. Found: {names}"

    @pytest.mark.parametrize(
        "gate_name",
        list(EXPECTED_GATES.keys()),
        ids=list(EXPECTED_GATES.keys()),
    )
    def test_gate_is_hard_fail(
        self,
        lint_steps: list[dict[str, Any]],
        gate_name: str,
    ) -> None:
        step = _find_step(lint_steps, gate_name)
        assert step is not None, f"Gate '{gate_name}' not found in lint steps"
        is_hard = step.get("continue-on-error") is False
        assert is_hard, f"Gate '{gate_name}' has continue-on-error != false"

    @pytest.mark.parametrize(
        ("gate_name", "cmd"),
        list(EXPECTED_GATES.items()),
        ids=list(EXPECTED_GATES.keys()),
    )
    def test_gate_cmd(
        self,
        lint_steps: list[dict[str, Any]],
        gate_name: str,
        cmd: str,
    ) -> None:
        step = _find_step(lint_steps, gate_name)
        assert step is not None, f"Gate '{gate_name}' not found"
        run_cmd = step.get("run", "")
        assert cmd in run_cmd, f"Gate '{gate_name}' missing '{cmd}'"


class TestToolchainGate:
    """Assert toolchain version verification step."""

    def test_python_version_check(self, lint_steps: list[dict[str, Any]]) -> None:
        verify_step = _find_step(lint_steps, "Verify toolchain versions")
        assert verify_step is not None, "Missing toolchain verification step"
        run_cmd = verify_step["run"]
        assert "3.14.11" in run_cmd, "Toolchain check missing Python 3.14.11"

    def test_uv_version_check(self, lint_steps: list[dict[str, Any]]) -> None:
        verify_step = _find_step(lint_steps, "Verify toolchain versions")
        assert verify_step is not None
        run_cmd = verify_step["run"]
        assert "uv --version" in run_cmd


class TestTestJob:
    """Assert test job has coverage gate."""

    def test_test_step_is_hard_fail(self, workflow: dict[str, Any]) -> None:
        for step in workflow["jobs"]["test"]["steps"]:
            if "pytest" in step.get("run", ""):
                is_hard = step.get("continue-on-error") is False
                assert is_hard, "pytest step has continue-on-error != false"
                return
        pytest.fail("No pytest step found in test job")

    def test_coverage_flag(self, workflow: dict[str, Any]) -> None:
        for step in workflow["jobs"]["test"]["steps"]:
            if "pytest" in step.get("run", ""):
                assert "--cov" in step["run"], "pytest step missing --cov flag"
                return
        pytest.fail("No pytest step found in test job")

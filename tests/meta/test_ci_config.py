"""CI workflow validation test — asserts .github/workflows/pr.yml contracts.

Validates required jobs (``lint``, ``test``, ``frontend``, ``ui-e2e``, ``meta``),
required quality-gate commands (without brittle exact step-name lock-in),
Python 3.14 toolchain setup, and hard-fail semantics.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
import yaml

WORKFLOW_PATH = Path(__file__).resolve().parents[2] / ".github" / "workflows" / "pr.yml"

REQUIRED_LINT_COMMANDS = (
    "ruff format --check",
    "black --check",
    "ruff check",
    "mypy --strict",
    "lint-imports",
    "bandit",
    "pip-audit",
)


def _load_workflow() -> dict[str, Any]:
    """Load and parse the CI workflow YAML."""
    assert WORKFLOW_PATH.is_file(), f"CI workflow not found at {WORKFLOW_PATH}"
    with WORKFLOW_PATH.open(encoding="utf-8") as f:
        data: dict[str, Any] = yaml.safe_load(f)
    return data


def _get_job_steps(workflow: dict[str, Any], job_name: str) -> list[dict[str, Any]]:
    steps: list[dict[str, Any]] = workflow["jobs"][job_name]["steps"]
    return steps


def _find_step_by_cmd(steps: list[dict[str, Any]], cmd_substring: str) -> dict[str, Any] | None:
    return next((s for s in steps if cmd_substring in str(s.get("run", ""))), None)


def _get_triggers(workflow: dict[str, Any]) -> dict[str, Any]:
    raw: dict[Any, Any] = workflow
    on_val: Any = raw.get("on") or raw.get(True)
    return on_val  # type: ignore[no-any-return]


def _needs_set(job: dict[str, Any]) -> set[str]:
    needs = job.get("needs", [])
    if isinstance(needs, str):
        return {needs}
    return set(needs)


@pytest.fixture(scope="module")
def workflow() -> dict[str, Any]:
    return _load_workflow()


@pytest.fixture(scope="class")
def lint_steps(workflow: dict[str, Any]) -> list[dict[str, Any]]:
    return _get_job_steps(workflow, "lint")


class TestWorkflowStructure:
    """Assert triggers, concurrency, and required CI jobs."""

    def test_triggers_on_push_and_pull_request(self, workflow: dict[str, Any]) -> None:
        triggers = _get_triggers(workflow)
        assert triggers is not None
        assert "push" in triggers
        assert "pull_request" in triggers

    @pytest.mark.parametrize("job_name", ["lint", "test", "frontend", "ui-e2e", "meta"])
    def test_required_job_exists(self, workflow: dict[str, Any], job_name: str) -> None:
        assert job_name in workflow["jobs"], f"Missing required CI job: {job_name}"

    def test_job_dependencies(self, workflow: dict[str, Any]) -> None:
        jobs = workflow["jobs"]
        assert "lint" in _needs_set(jobs["test"])
        assert "lint" in _needs_set(jobs["meta"])
        assert {"lint", "frontend"}.issubset(_needs_set(jobs["ui-e2e"]))

    def test_concurrency_group(self, workflow: dict[str, Any]) -> None:
        assert workflow["concurrency"]["cancel-in-progress"] is True


class TestLintGates:
    """Assert every required lint/security command runs with continue-on-error: false."""

    @pytest.mark.parametrize("cmd", REQUIRED_LINT_COMMANDS)
    def test_lint_command_present_and_hard_fail(
        self,
        lint_steps: list[dict[str, Any]],
        cmd: str,
    ) -> None:
        step = _find_step_by_cmd(lint_steps, cmd)
        assert step is not None, f"No lint step invokes '{cmd}'"
        assert step.get("continue-on-error") is False, f"Step running '{cmd}' must hard-fail"


class TestPythonToolchain:
    """Assert Python 3.14 is installed across Python CI jobs."""

    @pytest.mark.parametrize("job_name", ["lint", "test", "ui-e2e", "meta"])
    def test_job_installs_python_3_14(self, workflow: dict[str, Any], job_name: str) -> None:
        steps = _get_job_steps(workflow, job_name)
        py_step = _find_step_by_cmd(steps, "uv python install 3.14")
        assert py_step is not None, f"Job '{job_name}' missing Python 3.14 install step"


class TestTestAndE2EJobs:
    """Assert test, frontend, ui-e2e, and meta jobs enforce real gates."""

    def test_test_job_runs_pytest_with_coverage_and_no_meta_duplication(
        self, workflow: dict[str, Any]
    ) -> None:
        steps = _get_job_steps(workflow, "test")
        step = _find_step_by_cmd(steps, "pytest")
        assert step is not None, "No pytest step found in test job"
        run_cmd = str(step["run"])
        assert step.get("continue-on-error") is False
        assert "--cov=openxagent" in run_cmd
        assert "--ignore=tests/meta" in run_cmd
        assert "not live_llm" in run_cmd
        assert "not ui" in run_cmd

    def test_frontend_job_typechecks_and_builds(self, workflow: dict[str, Any]) -> None:
        steps = _get_job_steps(workflow, "frontend")
        combined = "\n".join(str(s.get("run", "")) for s in steps)
        assert "tsc --noEmit" in combined
        assert "npm run build" in combined
        build_step = _find_step_by_cmd(steps, "npm run build")
        assert build_step is not None
        assert build_step.get("continue-on-error") is False

    def test_ui_e2e_job_installs_chromium_and_runs_playwright(
        self, workflow: dict[str, Any]
    ) -> None:
        steps = _get_job_steps(workflow, "ui-e2e")
        combined = "\n".join(str(s.get("run", "")) for s in steps)
        assert "playwright install" in combined
        assert "chromium" in combined
        assert "tests/ui/test_studio_human_e2e.py" in combined
        e2e_step = _find_step_by_cmd(steps, "tests/ui/test_studio_human_e2e.py")
        assert e2e_step is not None
        assert e2e_step.get("continue-on-error") is False

    def test_meta_job_runs_meta_tests(self, workflow: dict[str, Any]) -> None:
        steps = _get_job_steps(workflow, "meta")
        step = _find_step_by_cmd(steps, "tests/meta/")
        assert step is not None
        assert step.get("continue-on-error") is False

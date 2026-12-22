"""Release hardening & documentation tests (TASK-049).

Verifies the release-readiness checklist: runbook exists, config governance
intact, all 13 numbered docs present, CI gates configured.

References:
    - Doc #11 (Operations Runbook)
    - Doc #9 §20 (Regression Gates)
    - PRD §Implementation Phases
"""

from __future__ import annotations

from pathlib import Path
import typing

import pytest
import yaml

REPO_ROOT = Path(__file__).resolve().parents[2]
DOCS_DIR = REPO_ROOT / "docs"


class TestDocumentationCompleteness:
    """All 13 numbered project documents exist."""

    REQUIRED_DOCS: typing.ClassVar[list[str]] = [
        "product_requirements_document.md",
        "02_system_architecture_hld.md",
        "03_data_pipeline_and_flow_specification.md",
        "04_detailed_feature_specifications.md",
        "05_ui_ux_design_specifications_and_mockup_deck.md",
        "06_project_directory_structure_and_coding_standards.md",
        "07_interface_and_contract_specifications.md",
        "08_prompt_library_catalog.md",
        "09_test_strategy_and_acceptance_test_plan.md",
        "10_architecture_decision_records.md",
        "11_deployment_and_operations_runbook.md",
        "12_security_and_compliance_specification.md",
        "13_evaluation_and_monitoring_plan.md",
    ]

    @pytest.mark.parametrize("doc_name", REQUIRED_DOCS)
    def test_doc_exists(self, doc_name: str) -> None:
        assert (DOCS_DIR / doc_name).exists(), f"missing required doc: {doc_name}"


class TestConfigGovernance:
    """Config files have CHANGELOG entries."""

    def test_config_changelog_exists(self) -> None:
        assert (REPO_ROOT / "config" / "CHANGELOG-config.md").exists()

    def test_prompts_changelog_exists(self) -> None:
        assert (REPO_ROOT / "prompts" / "CHANGELOG-prompts.md").exists()


class TestReleaseReadinessChecklist:
    """Doc #9 §20 regression gates are configured."""

    def test_precommit_config_exists(self) -> None:
        assert (REPO_ROOT / ".pre-commit-config.yaml").exists()

    def test_pyproject_exists(self) -> None:
        assert (REPO_ROOT / "pyproject.toml").exists()

    def test_uv_lock_exists(self) -> None:
        assert (REPO_ROOT / "uv.lock").exists()

    def test_env_example_exists(self) -> None:
        assert (REPO_ROOT / ".env.example").exists()

    def test_helm_chart_exists(self) -> None:
        """TASK-045: K8s deployment manifests exist."""
        assert (REPO_ROOT / "deploy" / "helm" / "pred17ator" / "Chart.yaml").exists()

    def test_perf_budgets_config_exists(self) -> None:
        """TASK-046: performance budgets config exists."""
        assert (REPO_ROOT / "config" / "perf-budgets-v1.0.yaml").exists()

    def test_resilience_config_exists(self) -> None:
        """TASK-038: resilience config exists."""
        assert (REPO_ROOT / "config" / "resilience-v1.0.yaml").exists()

    def test_at_catalogue_exists(self) -> None:
        """TASK-028: acceptance test catalogue exists."""
        assert (REPO_ROOT / "tests" / "acceptance" / "at_catalogue.yaml").exists()


class TestLivingDocsAndCatalogueIntegrity:
    """Supporting living docs exist and every AT catalogue pointer resolves."""

    def test_supporting_living_docs_exist(self) -> None:
        assert (REPO_ROOT / "README.md").is_file()
        assert (DOCS_DIR / "document_inventory.md").is_file()
        assert (DOCS_DIR / "forensic_auditor_report.md").is_file()
        assert (DOCS_DIR / "notes" / "x-api-firewall-block.md").is_file()

    def test_at_catalogue_pointers_exist_on_disk(self) -> None:
        raw = yaml.safe_load(
            (REPO_ROOT / "tests" / "acceptance" / "at_catalogue.yaml").read_text(encoding="utf-8")
        )
        entries = [
            *raw.get("phase1_e2e_marker", []),
            *raw.get("phase1_coverage_pointers", []),
            *raw.get("phase2_coverage_pointers", []),
        ]
        assert entries, "at_catalogue.yaml must contain coverage entries"
        for entry in entries:
            file_part = str(entry["test_path"]).split("::", 1)[0]
            msg = f"{entry['at_id']} points to missing test file: {file_part}"
            assert (REPO_ROOT / file_part).is_file(), msg

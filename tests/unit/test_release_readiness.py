"""Release readiness & living documentation verification tests.

Verifies the 5 consolidated living docs under ``docs/``, root ``README.md``,
``config/CHANGELOG-config.md``, active ``config/*.yaml`` files, and core
toolchain/test entry points.
"""

from __future__ import annotations

from pathlib import Path
import typing

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
DOCS_DIR = REPO_ROOT / "docs"
CONFIG_DIR = REPO_ROOT / "config"

ACTIVE_CONFIG_YAMLS = [
    "cycle-policy-v1.0.yaml",
    "default.yaml",
    "models.yaml",
    "pii-rules-v1.0.yaml",
    "prompts.lock.yaml",
    "resilience-v1.0.yaml",
    "routing-v1.0.yaml",
    "thresholds.yaml",
    "visual-providers.yaml",
]


class TestDocumentationCompleteness:
    """Verify the 5 canonical living documents under docs/ and root README."""

    REQUIRED_DOCS: typing.ClassVar[list[str]] = [
        "architecture.md",
        "studio-and-api.md",
        "operations.md",
        "security.md",
        "testing-and-eval.md",
    ]

    @pytest.mark.parametrize("doc_name", REQUIRED_DOCS)
    def test_living_doc_exists_and_non_empty(self, doc_name: str) -> None:
        path = DOCS_DIR / doc_name
        assert path.is_file(), f"missing living doc: {doc_name}"
        assert path.read_text(encoding="utf-8").strip(), f"living doc is empty: {doc_name}"

    def test_docs_dir_contains_only_living_docs(self) -> None:
        found = sorted(p.name for p in DOCS_DIR.rglob("*.md"))
        assert found == sorted(self.REQUIRED_DOCS)

    def test_root_readme_exists(self) -> None:
        readme = REPO_ROOT / "README.md"
        assert readme.is_file()
        assert readme.read_text(encoding="utf-8").strip()


class TestConfigGovernance:
    """Verify active config YAMLs and CHANGELOG-config.md."""

    def test_config_changelog_exists(self) -> None:
        changelog = CONFIG_DIR / "CHANGELOG-config.md"
        assert changelog.is_file()
        assert changelog.read_text(encoding="utf-8").strip()

    @pytest.mark.parametrize("filename", ACTIVE_CONFIG_YAMLS)
    def test_active_config_yaml_exists(self, filename: str) -> None:
        assert (CONFIG_DIR / filename).is_file(), f"missing active config: {filename}"

    def test_retired_config_files_removed(self) -> None:
        assert not (CONFIG_DIR / "critic-rubric-v1.0.yaml").exists()
        assert not (CONFIG_DIR / "perf-budgets-v1.0.yaml").exists()
        assert not (REPO_ROOT / "prompts" / "CHANGELOG-prompts.md").exists()


class TestReleaseReadinessChecklist:
    """Verify required toolchain, schema, frontend, and test suite entry points."""

    @pytest.mark.parametrize(
        "rel_path",
        [
            ".pre-commit-config.yaml",
            ".github/workflows/pr.yml",
            "LICENSE",
            "pyproject.toml",
            "uv.lock",
            ".env.example",
            "frontend/package.json",
            "src/openxagent/memory/memory_export.schema.json",
            "tests/conftest.py",
            "tests/meta/test_ci_config.py",
            "tests/eval/test_critic_calibration.py",
            "tests/security/test_red_team_battery.py",
            "tests/ui/test_studio_human_e2e.py",
        ],
    )
    def test_required_release_artifact_exists(self, rel_path: str) -> None:
        assert (REPO_ROOT / rel_path).is_file(), f"missing release artifact: {rel_path}"

    def test_root_license_exists_and_is_mit(self) -> None:
        license_path = REPO_ROOT / "LICENSE"
        assert license_path.is_file(), "Root LICENSE file missing"
        text = license_path.read_text(encoding="utf-8")
        assert "MIT License" in text
        assert "OpenXAgent Contributors" in text

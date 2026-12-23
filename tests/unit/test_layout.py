"""Layout verification test — asserts canonical restructured project layout.

Validates that active directories, packages, core modules, and root files exist,
retired bloat/stub directories are absent, and Python >= 3.14 is active.
"""

from __future__ import annotations

import importlib
from pathlib import Path
import sys

import pytest

import pred17ator

REPO_ROOT = Path(__file__).resolve().parents[2]
SRC_ROOT = REPO_ROOT / "src"
PKG_ROOT = SRC_ROOT / "pred17ator"

REQUIRED_TOP_DIRS = [
    "src/pred17ator",
    "src/pred17ator/config",
    "src/pred17ator/models",
    "src/pred17ator/graph",
    "src/pred17ator/agents",
    "src/pred17ator/tools",
    "src/pred17ator/tools/search",
    "src/pred17ator/tools/images",
    "src/pred17ator/tools/videos",
    "src/pred17ator/tools/publishing",
    "src/pred17ator/llm",
    "src/pred17ator/memory",
    "src/pred17ator/safety",
    "src/pred17ator/observability",
    "src/pred17ator/web",
    "src/pred17ator/web/static",
    "frontend",
    "frontend/src",
    "config",
    "prompts",
    "prompts/v1.0",
    "docs",
    "tests/unit",
    "tests/unit/web",
    "tests/integration",
    "tests/e2e",
    "tests/eval",
    "tests/meta",
    "tests/security",
    "tests/ui",
]

RETIRED_DIRS = [
    "deploy",
    "eval",
    "schemas",
    "docs/notes",
    "src/pred17ator/scripts",
    "src/pred17ator/llm/providers",
    "src/pred17ator/tools/memory",
    "src/pred17ator/tools/analytics",
    "tests/unit/tools/publishing",
    "tests/acceptance",
    "tests/perf",
]

REQUIRED_INIT_PACKAGES = [
    "pred17ator",
    "pred17ator.config",
    "pred17ator.models",
    "pred17ator.graph",
    "pred17ator.agents",
    "pred17ator.tools",
    "pred17ator.tools.search",
    "pred17ator.tools.images",
    "pred17ator.tools.videos",
    "pred17ator.tools.publishing",
    "pred17ator.llm",
    "pred17ator.memory",
    "pred17ator.safety",
    "pred17ator.observability",
    "pred17ator.web",
]

REQUIRED_CORE_MODULES = [
    "cli.py",
    "settings.py",
    "config/loader.py",
    "config/models.py",
    "models/base.py",
    "models/writer.py",
    "models/critic.py",
    "models/safety.py",
    "models/routing.py",
    "models/memory.py",
    "models/enums.py",
    "graph/state.py",
    "graph/builder.py",
    "graph/reducers.py",
    "graph/checkpointer.py",
    "graph/interrupts.py",
    "agents/base.py",
    "agents/supervisor.py",
    "agents/scout.py",
    "agents/topic_selector.py",
    "agents/researcher.py",
    "agents/writer.py",
    "agents/visual_artist.py",
    "agents/editor.py",
    "agents/critic.py",
    "agents/safety.py",
    "agents/publisher.py",
    "agents/analyst.py",
    "tools/base.py",
    "tools/idempotency.py",
    "tools/images/openrouter_image.py",
    "tools/videos/openrouter_video.py",
    "tools/publishing/x.py",
    "tools/publishing/x_oauth.py",
    "llm/gateway.py",
    "llm/prompts.py",
    "llm/_json_fixer.py",
    "memory/chroma_store.py",
    "memory/chunking.py",
    "memory/retention.py",
    "memory/backup.py",
    "memory/memory_export.schema.json",
    "safety/pii.py",
    "safety/injection_guard.py",
    "observability/logging_config.py",
    "observability/redaction.py",
    "observability/langfuse_exporter.py",
    "observability/cost.py",
    "web/app.py",
    "web/errors.py",
    "web/graph_wiring.py",
    "web/manager.py",
    "web/projections.py",
    "web/routes.py",
    "web/schemas.py",
    "web/store.py",
    "web/stream_hub.py",
    "web/x_service.py",
]

REQUIRED_ROOT_FILES = [
    ".python-version",
    ".gitignore",
    ".editorconfig",
    ".env.example",
    "pyproject.toml",
    "README.md",
    "tests/conftest.py",
]


class TestDirectoryLayout:
    """Assert required directories exist and retired bloat dirs are gone."""

    @pytest.mark.parametrize("rel_path", REQUIRED_TOP_DIRS)
    def test_directory_exists(self, rel_path: str) -> None:
        directory = REPO_ROOT / rel_path
        assert directory.is_dir(), f"Required directory missing: {rel_path}"

    @pytest.mark.parametrize("rel_path", RETIRED_DIRS)
    def test_retired_directory_removed(self, rel_path: str) -> None:
        assert not (REPO_ROOT / rel_path).exists(), f"Retired directory still exists: {rel_path}"

    def test_frontend_flattened_to_root_frontend_dir(self) -> None:
        assert (REPO_ROOT / "frontend" / "package.json").is_file()
        assert not (REPO_ROOT / "frontend" / "studio").exists()


class TestInitPyFiles:
    """Assert every required __init__.py exists and the package is importable."""

    @pytest.mark.parametrize("package_name", REQUIRED_INIT_PACKAGES)
    def test_init_py_exists(self, package_name: str) -> None:
        parts = package_name.split(".")
        init_path = SRC_ROOT / Path(*parts) / "__init__.py"
        assert init_path.is_file(), f"Missing __init__.py for {package_name}"

    @pytest.mark.parametrize("package_name", REQUIRED_INIT_PACKAGES)
    def test_package_importable(self, package_name: str) -> None:
        mod = importlib.import_module(package_name)
        assert mod.__name__ == package_name
        assert mod.__file__ is not None


class TestCoreModules:
    """Assert every required core module/data file exists."""

    @pytest.mark.parametrize("rel_path", REQUIRED_CORE_MODULES)
    def test_core_module_exists(self, rel_path: str) -> None:
        module_path = PKG_ROOT / rel_path
        assert module_path.is_file(), f"Required module missing: {rel_path}"


class TestRootFiles:
    """Assert every required root-level file exists."""

    @pytest.mark.parametrize("filename", REQUIRED_ROOT_FILES)
    def test_root_file_exists(self, filename: str) -> None:
        file_path = REPO_ROOT / filename
        assert file_path.is_file(), f"Required root file missing: {filename}"


class TestPythonVersion:
    """Assert the active Python version satisfies >= 3.14."""

    def test_python_version_at_least_3_14(self) -> None:
        actual = sys.version_info[:2]
        assert actual >= (3, 14), f"Expected Python >= 3.14, got {sys.version_info[:3]}"


class TestPackageVersion:
    """Assert the top-level package exposes a valid __version__."""

    def test_version_is_semver(self) -> None:
        version = pred17ator.__version__
        parts = version.split(".")
        assert len(parts) >= 2, f"Version '{version}' is not semver-like"
        for p in parts[:3]:
            if p:
                assert p.isdigit(), f"Version '{version}' has non-numeric component: '{p}'"

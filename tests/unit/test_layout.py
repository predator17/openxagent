"""Layout verification test — asserts TASK-001 scaffold contracts.

Validates that every required directory, __init__.py, and stub module
exists under the canonical layout from Doc #6 §5 and HLD §4.2.

References:
    - Doc #6 §5 (Canonical Repository Layout)
    - HLD §4.2 (Package & Module Boundaries)
    - TASK-001 Acceptance Criteria
"""

import importlib
from pathlib import Path
import sys

import pytest

import pred17ator

REPO_ROOT = Path(__file__).resolve().parents[2]
SRC_ROOT = REPO_ROOT / "src"
PKG_ROOT = SRC_ROOT / "pred17ator"

# --- Required directories (top-level) ---
REQUIRED_TOP_DIRS = [
    "src/pred17ator",
    "src/pred17ator/models",
    "src/pred17ator/graph",
    "src/pred17ator/agents",
    "src/pred17ator/tools",
    "src/pred17ator/tools/search",
    "src/pred17ator/tools/images",
    "src/pred17ator/tools/publishing",
    "src/pred17ator/tools/memory",
    "src/pred17ator/tools/analytics",
    "src/pred17ator/llm",
    "src/pred17ator/llm/providers",
    "src/pred17ator/memory",
    "src/pred17ator/safety",
    "src/pred17ator/observability",
    "src/pred17ator/ui",
    "src/pred17ator/ui/components",
    "src/pred17ator/ui/pages",
    "src/pred17ator/utils",
    "tests/unit",
    "tests/integration",
    "tests/e2e",
    "tests/eval",
    "tests/golden",
    "tests/fixtures",
    "tests/cassettes",
    "prompts",
    "config",
    "eval",
    "scripts",
    "deploy",
    "frontend/icons/agents",
]

# --- Required __init__.py packages ---
REQUIRED_INIT_PACKAGES = [
    "pred17ator",
    "pred17ator.models",
    "pred17ator.graph",
    "pred17ator.agents",
    "pred17ator.tools",
    "pred17ator.tools.search",
    "pred17ator.tools.images",
    "pred17ator.tools.publishing",
    "pred17ator.tools.memory",
    "pred17ator.tools.analytics",
    "pred17ator.llm",
    "pred17ator.llm.providers",
    "pred17ator.memory",
    "pred17ator.safety",
    "pred17ator.observability",
    "pred17ator.ui",
    "pred17ator.ui.components",
    "pred17ator.ui.pages",
    "pred17ator.utils",
]

# --- Required stub modules (relative to src/pred17ator/) ---
REQUIRED_STUB_MODULES = [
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
    "llm/gateway.py",
    "llm/budget.py",
    "llm/prompts.py",
    "memory/chroma_store.py",
    "memory/chunking.py",
    "memory/retention.py",
    "memory/backup.py",
    "safety/pii.py",
    "safety/injection_guard.py",
    "safety/wechat_policy.py",
    "observability/logging_config.py",
    "observability/redaction.py",
    "observability/langfuse_exporter.py",
    "observability/metrics.py",
    "observability/cost.py",
    "ui/theme.py",
    "ui/state_binding.py",
    "ui/components/agent_card.py",
    "ui/components/chat_lane.py",
    "ui/components/cost_meter.py",
    "ui/components/cycle_meter.py",
    "ui/components/review_panel.py",
    "ui/components/safety_banner.py",
    "ui/components/score_chip.py",
    "ui/components/topic_proposal_grid.py",
    "ui/pages/01_Home.py",
    "ui/pages/02_New_Run.py",
    "ui/pages/03_Cockpit.py",
    "ui/pages/04_Review.py",
    "ui/pages/05_Publish.py",
    "ui/pages/06_Cost.py",
    "utils/ids.py",
    "utils/retry.py",
    "utils/time.py",
    "app.py",
    "cli.py",
    "settings.py",
]

# --- Required root-level files ---
REQUIRED_ROOT_FILES = [
    ".python-version",
    ".gitignore",
    ".editorconfig",
    ".env.example",
    "pyproject.toml",
    "tests/conftest.py",
    ".streamlit/config.toml",
]


class TestDirectoryLayout:
    """Assert every required directory exists."""

    @pytest.mark.parametrize("rel_path", REQUIRED_TOP_DIRS)
    def test_directory_exists(self, rel_path: str) -> None:
        directory = REPO_ROOT / rel_path
        assert directory.is_dir(), f"Required directory missing: {rel_path}"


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
        # Verify the module object has a valid __name__ matching the import.
        assert hasattr(mod, "__name__")
        assert mod.__name__ == package_name
        # Verify __file__ points to a real path (not a namespace package).
        assert hasattr(mod, "__file__")
        assert mod.__file__ is not None


class TestStubModules:
    """Assert every required stub module file exists."""

    @pytest.mark.parametrize("rel_path", REQUIRED_STUB_MODULES)
    def test_stub_module_exists(self, rel_path: str) -> None:
        module_path = PKG_ROOT / rel_path
        assert module_path.is_file(), f"Required stub module missing: {rel_path}"


class TestRootFiles:
    """Assert every required root-level file exists."""

    @pytest.mark.parametrize("filename", REQUIRED_ROOT_FILES)
    def test_root_file_exists(self, filename: str) -> None:
        file_path = REPO_ROOT / filename
        assert file_path.is_file(), f"Required root file missing: {filename}"


class TestPythonVersion:
    """Assert the active Python version matches the project requirement."""

    def test_python_version_is_3_13_13(self) -> None:
        expected = (3, 13, 13)
        actual = sys.version_info[:3]
        assert actual == expected, f"Expected Python 3.13.13, got {actual}"


class TestPackageVersion:
    """Assert the top-level package exposes a valid __version__."""

    def test_version_is_semver(self) -> None:
        version = pred17ator.__version__
        parts = version.split(".")
        assert len(parts) >= 2, f"Version '{version}' is not semver-like"
        # Check that major/minor/patch parts are numeric
        for p in parts[:3]:
            if p:
                is_digit = p.isdigit()
                msg = f"Version '{version}' has non-numeric component: '{p}'"
                assert is_digit, msg

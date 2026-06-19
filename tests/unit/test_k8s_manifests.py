"""K8s deployment manifests tests (TASK-045).

Verifies the Helm chart structure is valid (not a real kind-cluster test —
that requires a CI environment with kind/minikube).
"""

from __future__ import annotations

from pathlib import Path

import yaml

REPO_ROOT = Path(__file__).resolve().parents[2]
CHART_DIR = REPO_ROOT / "deploy" / "helm" / "pred17ator"


class TestHelmChart:
    """Helm chart structural integrity."""

    def test_chart_yaml_exists(self) -> None:
        assert (CHART_DIR / "Chart.yaml").exists()

    def test_values_yaml_exists(self) -> None:
        assert (CHART_DIR / "values.yaml").exists()

    def test_deployment_template_exists(self) -> None:
        assert (CHART_DIR / "templates" / "deployment.yaml").exists()

    def test_hpa_template_exists(self) -> None:
        assert (CHART_DIR / "templates" / "hpa.yaml").exists()

    def test_chart_yaml_valid(self) -> None:
        data = yaml.safe_load((CHART_DIR / "Chart.yaml").read_text())
        assert data["apiVersion"] == "v2"
        assert data["name"] == "pred17ator"

    def test_values_has_resource_limits(self) -> None:
        data = yaml.safe_load((CHART_DIR / "values.yaml").read_text())
        assert "resources" in data
        assert "limits" in data["resources"]
        assert "cpu" in data["resources"]["limits"]

    def test_values_has_checkpointer_config(self) -> None:
        data = yaml.safe_load((CHART_DIR / "values.yaml").read_text())
        assert "checkpointer" in data
        assert "backend" in data["checkpointer"]

    def test_values_has_autoscaling_config(self) -> None:
        data = yaml.safe_load((CHART_DIR / "values.yaml").read_text())
        assert "autoscaling" in data
        assert data["autoscaling"]["enabled"] is False  # optional by default

    def test_deployment_has_image_tag(self) -> None:
        # Template uses Helm templating; verify it contains image reference
        content = (CHART_DIR / "templates" / "deployment.yaml").read_text()
        assert "image.repository" in content or "image" in content
        assert "tag" in content

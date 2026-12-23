"""Critic calibration harness tests — AT-070 (TASK-029).

Covers the 3 acceptance criteria:
    (a) Spearman rho computed correctly on synthetic monotonic data.
    (b) Gate fails CI when rho < 0.7 (AT-070) on a synthetic-bad model.
    (c) Report artifact stored under ``reports/critic_calibration_<date>.json``.

References:
    - PRD §Evaluation Strategy (rho ≥ 0.7 gate)
    - Doc #9 AT-070 (Spearman §19.2 canonical entry), §13.2
    - Doc #13 §6.2 (procedure), §6.3 (pass/fail rules)
"""

from __future__ import annotations

import json
import math
from pathlib import Path
from typing import TYPE_CHECKING

import numpy as np
import pytest

pytest.importorskip("scipy")  # eval extra; skip if not installed

from .calibration.runner import (
    load_dataset,
    run_calibration,
)
from .calibration.stats import (
    compute_verdict,
    mean_absolute_deviation,
    spearman_with_ci,
)
from .schemas import GoldenDataset, GoldenQualityItem, RubricHuman

if TYPE_CHECKING:
    from collections.abc import Awaitable, Callable

REPO_ROOT = Path(__file__).resolve().parents[2]
DATASET_PATH = REPO_ROOT / "tests" / "eval" / "datasets" / "golden_dataset.json"


# ---------------------------------------------------------------------------
# Helpers — build synthetic datasets + scorers with known rho
# ---------------------------------------------------------------------------


def _synthetic_dataset(n: int = 50) -> GoldenDataset:
    """Build an in-memory dataset with monotonic human overall scores."""
    items = []
    for i in range(n):
        base = 30 + (i / max(1, n - 1)) * 65
        dims = {
            "engagement_potential": base,
            "clarity_readability": base,
            "emotional_resonance": base,
            "trend_mood_alignment": base,
            "factual_accuracy": base,
            "platform_optimization": base,
            "visual_synergy": base,
        }
        items.append(
            GoldenQualityItem(
                id=f"S-{i:03d}",
                locale="en",
                platform="x",
                topic=f"synthetic {i}",
                raw_text_redacted=f"draft {i}",
                rubric_human=RubricHuman(**dims, overall=round(base, 1)),
                raters=["test"],
                krippendorff_alpha=1.0,
            )
        )
    return GoldenDataset(schema_version="1.0.0", items=items)


def _write_temp_dataset(tmp_path: Path, dataset: GoldenDataset) -> Path:
    """Write a GoldenDataset to a temp file and return its path."""
    p = tmp_path / "golden_dataset.json"
    p.write_text(json.dumps(dataset.model_dump(mode="json"), indent=2))
    return p


def _good_scorer(
    dataset: GoldenDataset, *, noise_sigma: float = 2.0, seed: int = 42
) -> Callable[[str], Awaitable[float]]:
    """A scorer that tracks human scores + small noise → high rho (≥ 0.7)."""
    rng = np.random.default_rng(seed)
    by_text = {it.raw_text_redacted: it.rubric_human.overall for it in dataset.items}

    async def _score(text: str) -> float:
        human = by_text[text]
        return float(max(0.0, min(100.0, human + rng.normal(0, noise_sigma))))

    return _score


def _bad_scorer(*, seed: int = 7) -> Callable[[str], Awaitable[float]]:
    """A scorer that returns random scores → low rho (< 0.7)."""
    rng = np.random.default_rng(seed)

    async def _score(text: str) -> float:  # noqa: ARG001
        return float(rng.uniform(0, 100))

    return _score


# ---------------------------------------------------------------------------
# AC (a) — Spearman rho computed correctly on synthetic data
# ---------------------------------------------------------------------------


class TestSpearmanComputation:
    """AC-a: the Spearman + bootstrap helpers are mathematically correct."""

    def test_perfect_monotonic_rho_is_one(self) -> None:
        """Perfect monotonic data → rho == 1.0."""
        critic = list(range(1, 21))
        human = [2 * x for x in critic]  # monotonic
        result = spearman_with_ci(critic, human, n_resamples=200)
        assert result.rho == pytest.approx(1.0, abs=1e-9)

    def test_anticorrelated_rho_is_negative_one(self) -> None:
        """Inverted data → rho ~ -1.0."""
        critic = list(range(1, 21))
        human = list(reversed(critic))
        result = spearman_with_ci(critic, human, n_resamples=200)
        assert result.rho == pytest.approx(-1.0, abs=1e-9)

    def test_noisy_positive_rho_in_expected_band(self) -> None:
        """Noisy-but-positive data → 0.5 < rho < 1.0."""
        rng = np.random.default_rng(99)
        critic = np.arange(1, 51, dtype=float)
        human = critic + rng.normal(0, 8, 50)
        result = spearman_with_ci(critic.tolist(), human.tolist())
        assert 0.5 < result.rho < 1.0

    def test_bootstrap_ci_brackets_rho(self) -> None:
        """With enough noisy data, CI bounds are finite and bracket rho."""
        rng = np.random.default_rng(5)
        critic = np.arange(1, 51, dtype=float)
        human = critic + rng.normal(0, 5, 50)
        result = spearman_with_ci(critic.tolist(), human.tolist())
        assert not math.isnan(result.rho)
        assert not math.isnan(result.ci_lower)
        assert not math.isnan(result.ci_upper)
        assert -1.0 <= result.ci_lower <= result.rho + 0.01
        assert result.rho - 0.01 <= result.ci_upper <= 1.0


# ---------------------------------------------------------------------------
# AC (b) — gate fails when rho < 0.7 (AT-070)
# ---------------------------------------------------------------------------


class TestCalibrationGate:
    """AC-b / AT-070: the gate enforces rho ≥ 0.7."""

    @pytest.mark.asyncio
    async def test_good_critic_passes_gate(self, tmp_path: Path) -> None:
        """A scorer that tracks human scores → rho ≥ 0.7 → verdict 'pass'."""
        ds = _synthetic_dataset(50)
        path = _write_temp_dataset(tmp_path, ds)
        scorer = _good_scorer(ds, noise_sigma=2.0)
        report = await run_calibration(scorer, dataset_path=path, write_report=False)
        msg = f"good critic should pass gate; got rho={report.overall_rho:.3f}"
        assert report.overall_rho >= 0.7, msg
        assert report.verdict is not None
        assert report.verdict.status == "pass", report.verdict.reason

    @pytest.mark.asyncio
    async def test_bad_critic_fails_gate(self, tmp_path: Path) -> None:
        """A random scorer → rho < 0.7 → verdict 'soft_fail' or 'hard_fail'."""
        ds = _synthetic_dataset(50)
        path = _write_temp_dataset(tmp_path, ds)
        scorer = _bad_scorer()
        report = await run_calibration(scorer, dataset_path=path, write_report=False)
        msg = f"random scorer should fail gate; got rho={report.overall_rho:.3f}"
        assert report.overall_rho < 0.7, msg
        assert report.verdict is not None
        assert report.verdict.status in (
            "soft_fail",
            "hard_fail",
        ), f"expected fail verdict; got {report.verdict.status}"

    def test_verdict_pass_rule(self) -> None:
        """compute_verdict: rho ≥ 0.7 + CI ≥ 0.6 → pass."""
        v = compute_verdict(0.85, 0.70)
        assert v.status == "pass"

    def test_verdict_soft_fail_rule(self) -> None:
        """compute_verdict: 0.6 ≤ rho < 0.7 → soft_fail."""
        v = compute_verdict(0.65, 0.55)
        assert v.status == "soft_fail"

    def test_verdict_hard_fail_rule(self) -> None:
        """compute_verdict: rho < 0.6 → hard_fail."""
        v = compute_verdict(0.50, 0.40)
        assert v.status == "hard_fail"

    def test_verdict_nan_rho_is_hard_fail(self) -> None:
        """compute_verdict: NaN rho (constant predictions) must NEVER pass."""
        v = compute_verdict(float("nan"), float("nan"))
        assert v.status == "hard_fail"
        assert "NaN" in v.reason

    def test_verdict_mad_warning(self) -> None:
        """compute_verdict: MAD > 12 adds a warning to the reason."""
        v = compute_verdict(0.85, 0.70, mad=15.0)
        assert v.status == "pass"
        assert "WARNING" in v.reason or "MAD" in v.reason


# ---------------------------------------------------------------------------
# AC (c) — report artifact written to reports/
# ---------------------------------------------------------------------------


class TestReportArtifact:
    """AC-c: report written to ``reports/critic_calibration_<date>.json``."""

    @pytest.mark.asyncio
    async def test_report_written_to_reports_dir(self, tmp_path: Path) -> None:
        ds = _synthetic_dataset(20)
        path = _write_temp_dataset(tmp_path, ds)
        reports = tmp_path / "reports"
        await run_calibration(
            _good_scorer(ds),
            dataset_path=path,
            reports_dir=reports,
            write_report=True,
        )
        files = list(reports.glob("critic_calibration_*.json"))
        assert len(files) == 1, f"expected 1 report; got {files}"
        # The filename is date-stamped.
        assert files[0].name.startswith("critic_calibration_")
        assert files[0].name.endswith(".json")
        # The report content is valid JSON with the expected fields.
        payload = json.loads(files[0].read_text())
        assert "overall_rho" in payload
        assert "verdict" in payload
        assert "ci_lower" in payload
        assert "dataset_hash" in payload

    @pytest.mark.asyncio
    async def test_report_includes_bootstrap_ci(self, tmp_path: Path) -> None:
        ds = _synthetic_dataset(50)
        path = _write_temp_dataset(tmp_path, ds)
        report = await run_calibration(_good_scorer(ds), dataset_path=path, write_report=False)
        assert not math.isnan(report.overall_rho)
        assert not math.isnan(report.ci_lower)
        assert not math.isnan(report.ci_upper)
        assert -1.0 <= report.ci_lower <= report.overall_rho <= report.ci_upper <= 1.0
        assert report.ci_lower >= 0.6


# ---------------------------------------------------------------------------
# AC (refactor) — dataset versioned with semver + loads
# ---------------------------------------------------------------------------


class TestGoldenDatasetIntegrity:
    """The production golden dataset loads + validates + is versioned."""

    def test_production_dataset_loads(self) -> None:
        """tests/eval/datasets/golden_dataset.json loads via GoldenDataset schema."""
        ds = load_dataset(DATASET_PATH)
        assert isinstance(ds, GoldenDataset)
        assert len(ds.items) == 50, f"expected 50 items; got {len(ds.items)}"

    def test_production_dataset_has_semver(self) -> None:
        """schema_version is a semver string (AC refactor criterion)."""
        ds = load_dataset(DATASET_PATH)
        parts = ds.schema_version.split(".")
        assert len(parts) == 3, f"semver MAJOR.MINOR.PATCH; got {ds.schema_version}"
        assert all(p.isdigit() for p in parts)

    def test_mad_computed_correctly(self) -> None:
        """mean_absolute_deviation is mathematically correct."""
        mad = mean_absolute_deviation([80, 90, 100], [85, 85, 95])
        # |80-85| + |90-85| + |100-95| = 15; /3 = 5.0
        assert mad == pytest.approx(5.0)

    def test_production_items_anti_leakage_shape(self) -> None:
        """Each item has raw_text (Critic input) separate from rubric_human."""
        ds = load_dataset(DATASET_PATH)
        for item in ds.items:
            assert item.raw_text_redacted  # non-empty text for the Critic
            assert item.rubric_human.overall >= 0  # human label present
            # The rubric_human must NOT appear inside raw_text (anti-leakage).
            assert "rubric_human" not in item.raw_text_redacted

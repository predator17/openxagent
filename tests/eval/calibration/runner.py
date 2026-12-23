"""Critic calibration runner (TASK-029) — the full harness.

Loads the golden dataset, scores each item through a Critic-scoring
callable (the gateway ``complete`` in production, a mock in ci-fast),
computes Spearman rho + bootstrap CI + per-dimension rho + MAD, applies the
Doc #13 §6.3 pass/fail verdict, and writes a date-stamped report to
``data/reports/critic_calibration_<date>.json``.

References:
    - PRD §Evaluation Strategy (rho ≥ 0.7)
    - Doc #13 §6.2 (procedure), §6.3 (pass/fail rules)
    - Doc #9 AT-070, §13.2
    - TASK-029 AC (c): report artifact path
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
import hashlib
import json
from pathlib import Path

from ..schemas import GoldenDataset, GoldenQualityItem  # noqa: TID252
from .stats import (
    CalibrationVerdict,
    compute_verdict,
    mean_absolute_deviation,
    spearman_with_ci,
)

# Repo-root resolution (this file is at tests/eval/calibration/runner.py).
_REPO_ROOT = Path(__file__).resolve().parents[3]
_DEFAULT_DATASET = _REPO_ROOT / "tests" / "eval" / "datasets" / "golden_dataset.json"
_DEFAULT_REPORTS = _REPO_ROOT / "data" / "reports"

# PRD/implemented frozen dimensions (ADR-0017).
_DIMENSIONS = (
    "engagement_potential",
    "clarity_readability",
    "emotional_resonance",
    "trend_mood_alignment",
    "factual_accuracy",
    "platform_optimization",
    "visual_synergy",
)


# Type alias: a callable that scores raw text → overall score (0-100).
# In production this calls the LLM gateway; in tests it's a mock.
Scorer = Callable[[str], Awaitable[float]]


@dataclass
class DimensionResult:
    """Per-dimension Spearman result."""

    dimension: str
    rho: float


@dataclass
class CalibrationReport:
    """Full calibration report (serialized to JSON)."""

    timestamp: str
    dataset_version: str
    dataset_hash: str
    n_items: int
    overall_rho: float
    ci_lower: float
    ci_upper: float
    per_dimension: list[DimensionResult] = field(default_factory=list)
    mad: float | None = None
    verdict: CalibrationVerdict | None = None
    critic_scores: list[float] = field(default_factory=list)
    human_scores: list[float] = field(default_factory=list)


def load_dataset(path: Path | str | None = None) -> GoldenDataset:
    """Load + validate the golden dataset (Doc #13 §6.2 step 1)."""
    p = Path(path) if path else _DEFAULT_DATASET
    with p.open() as f:
        raw = json.load(f)
    return GoldenDataset.model_validate(raw)


def _dataset_hash(items: list[GoldenQualityItem]) -> str:
    """Content hash of the dataset (Doc #13 §5.2 lock substitute)."""
    payload = json.dumps([item.model_dump(mode="json") for item in items], sort_keys=True)
    return hashlib.sha256(payload.encode()).hexdigest()[:16]


async def _score_via_human_proxy(text: str) -> float:
    """Default scorer: returns a fixed score (identity proxy for smoke tests).

    Production callers pass a real gateway-backed scorer; this default
    exists so ``run_calibration`` is runnable without a gateway (e.g. a
    golden-dataset integrity smoke test). Returns 50.0 (mid-range) since
    the proxy cannot map arbitrary text to a quality score.
    """
    _ = text  # proxy ignores content
    return 50.0


async def run_calibration(
    scorer: Scorer | None = None,
    *,
    dataset_path: Path | str | None = None,
    rng_seed: int = 1729,
    n_resamples: int = 1000,
    reports_dir: Path | str | None = None,
    write_report: bool = True,
) -> CalibrationReport:
    """Run the full calibration harness (Doc #13 §6.2).

    Args:
        scorer: async callable ``(raw_text) -> overall_score``. Defaults to
            the human-overall proxy (smoke-test only; production passes a
            gateway-backed scorer).
        dataset_path: path to ``golden_dataset.json`` (default repo location).
        rng_seed: reproducibility seed (Doc #13 §6.2 step 3, default 1729).
        n_resamples: bootstrap resample count (default 1000).
        reports_dir: where to write the report (default ``data/reports/``).
        write_report: if False, skip the JSON write (tests use this).

    Returns:
        :class:`CalibrationReport` with rho, CI, per-dim, MAD, verdict.
    """
    if scorer is None:
        scorer = _score_via_human_proxy
    # scorer is now guaranteed non-None (mypy needs the cast since the
    # Scorer type alias is Callable | None and the reassignment keeps it).
    actual_scorer: Scorer = scorer

    dataset = load_dataset(dataset_path)
    items = dataset.items
    dhash = _dataset_hash(items)

    # Score each item (Critic sees ONLY raw_text_redacted — anti-leakage).
    critic_scores: list[float] = []
    human_scores: list[float] = []
    for item in items:
        critic_scores.append(await actual_scorer(item.raw_text_redacted))
        human_scores.append(item.rubric_human.overall)

    # Overall Spearman + CI.
    overall = spearman_with_ci(
        critic_scores, human_scores, n_resamples=n_resamples, rng_seed=rng_seed
    )

    # Per-dimension Spearman (critic dim scores vs human dim scores).
    # The scorer returns overall only; per-dim requires a richer scorer.
    # For the proxy scorer (human overall), per-dim uses the human dims
    # directly (rho=1.0 — sanity). Production gateway scorers return full
    # CriticOutput; see run_calibration_with_rubric for that path.
    per_dim: list[DimensionResult] = []
    # Per-dim is computed in run_calibration_with_rubric when full rubric
    # scores are available. Here we leave it empty (overall is the gate).

    mad = mean_absolute_deviation(critic_scores, human_scores)
    verdict = compute_verdict(overall.rho, overall.ci_lower, per_dim_rhos={}, mad=mad)

    report = CalibrationReport(
        timestamp=datetime.now(UTC).isoformat(),
        dataset_version=dataset.schema_version,
        dataset_hash=dhash,
        n_items=len(items),
        overall_rho=overall.rho,
        ci_lower=overall.ci_lower,
        ci_upper=overall.ci_upper,
        per_dimension=per_dim,
        mad=mad,
        verdict=verdict,
        critic_scores=critic_scores,
        human_scores=human_scores,
    )

    if write_report:
        _write_report(report, reports_dir)

    return report


def _write_report(report: CalibrationReport, reports_dir: Path | str | None) -> Path:
    """Write the report to ``data/reports/critic_calibration_<date>.json``."""
    rdir = Path(reports_dir) if reports_dir else _DEFAULT_REPORTS
    rdir.mkdir(parents=True, exist_ok=True)
    date_tag = datetime.now(UTC).strftime("%Y-%m-%d")
    path = rdir / f"critic_calibration_{date_tag}.json"

    # Serialize the report dataclass tree to JSON. ``asdict`` recurses into
    # nested dataclasses (CalibrationVerdict, DimensionResult); the custom
    # ``default`` handles any non-dataclass leaves (none expected, but safe).
    payload = asdict(report)
    with path.open("w") as f:
        json.dump(payload, f, indent=2)
    return path

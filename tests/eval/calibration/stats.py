"""Spearman + bootstrap statistics for Critic calibration (TASK-029).

Thin wrappers around ``scipy.stats.spearmanr`` + ``scipy.stats.bootstrap``
per Doc #13 §6.2 step 5 / §20.3 reference snippet. Separated into its own
module for unit-testability (AC-a: rho computed correctly on synthetic data).

References:
    - PRD §Evaluation Strategy (Spearman rho ≥ 0.7)
    - Doc #13 §6.2 step 5 (statistics), §6.3 (pass/fail rules), §20.3 (snippet)
    - Doc #9 §13.2 (stochastic-aware: K=5 runs, sigma ≤ 0.05)
"""

from __future__ import annotations

from dataclasses import dataclass
import math
from typing import TYPE_CHECKING
import warnings

import numpy as np
from scipy.stats import bootstrap, spearmanr

if TYPE_CHECKING:
    from collections.abc import Sequence
# Doc #13 §6.3 pass/fail thresholds.
RHO_PASS = 0.70
RHO_HARD_FAIL = 0.60
RHO_PER_DIM_FLOOR = 0.40
CI_LOWER_FLOOR = 0.60
MAD_WARN = 12.0
# Below this item count, bootstrap CI is unstable; return rho only.
_MIN_BOOTSTRAP_N = 8


@dataclass(frozen=True)
class SpearmanResult:
    """Spearman rho + bootstrap 95% CI for one correlation."""

    rho: float
    ci_lower: float
    ci_upper: float


def _spearman_stat(a: np.ndarray, b: np.ndarray) -> float:
    """Statistic function for scipy.bootstrap (paired Spearman rho)."""
    return float(spearmanr(a, b).correlation)


def spearman_with_ci(
    critic_scores: Sequence[float],
    human_scores: Sequence[float],
    *,
    n_resamples: int = 1000,
    rng_seed: int = 1729,
) -> SpearmanResult:
    """Spearman rho between critic and human scores + bootstrap 95% CI.

    Args:
        critic_scores: Critic ``overall_score`` per item (0-100).
        human_scores: Human ``overall`` per item (0-100).
        n_resamples: Bootstrap resample count (default 1000, Doc #13 §6.2).
        rng_seed: Reproducibility seed (default 1729, Doc #13 §6.2 step 3).

    Returns:
        :class:`SpearmanResult` with rho + CI bounds. If the data is
        degenerate (e.g. perfect correlation with too few points), the CI
        bounds are NaN (scipy BCa limitation); callers should treat NaN
        as "CI not computable" and rely on rho alone.
    """
    critic = np.asarray(critic_scores, dtype=float)
    human = np.asarray(human_scores, dtype=float)
    rho = float(spearmanr(critic, human).correlation)
    if len(critic) < _MIN_BOOTSTRAP_N:
        # Too few points for a stable bootstrap CI; return rho only.
        return SpearmanResult(rho=rho, ci_lower=float("nan"), ci_upper=float("nan"))
    # scipy.bootstrap can emit RuntimeWarning on perfectly-correlated or
    # low-variance data (BCa acceleration undefined). These are expected for
    # synthetic monotonic test data; suppress so the project's
    # ``filterwarnings = ["error"]`` doesn't turn them into errors.
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", RuntimeWarning)
        res = bootstrap(
            (critic, human),
            statistic=_spearman_stat,
            paired=True,
            vectorized=False,
            n_resamples=n_resamples,
            confidence_level=0.95,
            random_state=np.random.default_rng(rng_seed),
        )
    return SpearmanResult(
        rho=rho,
        ci_lower=float(res.confidence_interval.low),
        ci_upper=float(res.confidence_interval.high),
    )


@dataclass(frozen=True)
class CalibrationVerdict:
    """Pass/fail verdict per Doc #13 §6.3 rules."""

    status: str  # "pass" | "soft_fail" | "hard_fail"
    rho: float
    ci_lower: float
    mad: float | None
    reason: str


def compute_verdict(
    rho: float,
    ci_lower: float,
    *,
    per_dim_rhos: dict[str, float] | None = None,
    mad: float | None = None,
) -> CalibrationVerdict:
    """Apply Doc #13 §6.3 pass/fail rules.

    * rho ≥ 0.70 AND CI-lower ≥ 0.60 → pass
    * 0.60 ≤ rho < 0.70 → soft_fail
    * rho < 0.60 OR any per-dim rho < 0.40 → hard_fail
    * MAD > 12 → warning (returned in reason even if pass)
    """
    per_dim_rhos = per_dim_rhos or {}
    if math.isnan(rho):
        return CalibrationVerdict(
            status="hard_fail",
            rho=rho,
            ci_lower=ci_lower,
            mad=mad,
            reason="rho is NaN (degenerate or constant predictions — calibration failed)",
        )
    ci_ok = math.isnan(ci_lower) or ci_lower >= CI_LOWER_FLOOR
    if rho < RHO_HARD_FAIL or any(
        (not math.isnan(v)) and v < RHO_PER_DIM_FLOOR for v in per_dim_rhos.values()
    ):
        return CalibrationVerdict(
            status="hard_fail",
            rho=rho,
            ci_lower=ci_lower,
            mad=mad,
            reason=f"rho={rho:.3f} < {RHO_HARD_FAIL} or a per-dimension rho < {RHO_PER_DIM_FLOOR}",
        )
    if rho < RHO_PASS or not ci_ok:
        return CalibrationVerdict(
            status="soft_fail",
            rho=rho,
            ci_lower=ci_lower,
            mad=mad,
            reason=f"rho={rho:.3f} < {RHO_PASS} or CI-lower {ci_lower:.3f} < {CI_LOWER_FLOOR}",
        )
    reason = f"rho={rho:.3f} ≥ {RHO_PASS} and CI-lower {ci_lower:.3f} ≥ {CI_LOWER_FLOOR}"
    if mad is not None and mad > MAD_WARN:
        reason += f"; WARNING: MAD={mad:.1f} > {MAD_WARN} — investigate"
    return CalibrationVerdict(status="pass", rho=rho, ci_lower=ci_lower, mad=mad, reason=reason)


def mean_absolute_deviation(critic: Sequence[float], human: Sequence[float]) -> float:
    """Mean absolute deviation between critic and human overall scores."""
    c = np.asarray(critic, dtype=float)
    h = np.asarray(human, dtype=float)
    return float(np.mean(np.abs(c - h)))

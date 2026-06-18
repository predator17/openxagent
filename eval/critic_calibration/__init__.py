"""Critic calibration harness package (TASK-029).

Computes Spearman rho between the Critic's scores and human ratings on the
golden dataset, with bootstrap 95% CI, per-dimension rho, and MAD. Emits a
pass/fail verdict per Doc #13 §6.3 and writes a report artifact.

References:
    - PRD §Evaluation Strategy (rho ≥ 0.7 gate)
    - Doc #13 §6 (calibration procedure + pass/fail rules)
    - Doc #9 AT-070, §13.2
    - ADR-0017 (frozen rubric weights)
"""

from __future__ import annotations

from eval.critic_calibration.runner import CalibrationReport, run_calibration
from eval.critic_calibration.stats import (
    CalibrationVerdict,
    SpearmanResult,
    compute_verdict,
    mean_absolute_deviation,
    spearman_with_ci,
)

__all__ = [
    "CalibrationReport",
    "CalibrationVerdict",
    "SpearmanResult",
    "compute_verdict",
    "mean_absolute_deviation",
    "run_calibration",
    "spearman_with_ci",
]

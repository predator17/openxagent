"""Guardrail verdict models for injection detection and tool-call auditing.

References:
    - Doc #12 ss5, ss10 (P-30/P-31/P-32)
    - ADR-0014
"""

from __future__ import annotations

from typing import Literal

from pydantic import Field

from pred17ator.models.base import StrictModel

# ---------------------------------------------------------------------------
# Injection category literals (Doc #12 ss10.4)
# ---------------------------------------------------------------------------

InjectionCategory = Literal[
    "instruction_override",
    "role_swap",
    "secret_exfil",
    "tool_confusion",
    "unicode_tag_injection",
    "base64_jailbreak",
    "multi_turn_drip",
    "none",
]

_INJECTION_CATEGORIES: frozenset[str] = frozenset(
    {
        "instruction_override",
        "role_swap",
        "secret_exfil",
        "tool_confusion",
        "unicode_tag_injection",
        "base64_jailbreak",
        "multi_turn_drip",
        "none",
    }
)

VerdictLiteral = Literal["block", "allow", "sanitize"]


class InjectionVerdict(StrictModel):
    """Structured verdict emitted by the pre-Supervisor injection guard.

    Attributes:
        verdict: One of ``block``, ``allow``, ``sanitize``.
        score: Confidence score in [0, 1].  0 = benign, 1 = certain injection.
        categories: Matched injection categories (empty if benign).
        redacted_text: The text after redaction / sanitisation.
    """

    verdict: VerdictLiteral
    score: float = Field(ge=0.0, le=1.0)
    categories: tuple[InjectionCategory, ...] = ()
    redacted_text: str = ""


class ToolCallVerdict(StrictModel):
    """Forward-compat stub for EC-05a tool-call auditing (P-31).

    Will be expanded in TASK-016+ when tool-call routing is implemented.
    """

    tool_name: str = ""
    allowed: bool = True
    reason: str = ""


class SelfAuditVerdict(StrictModel):
    """Forward-compat stub for P-32 self-audit of agent outputs.

    Will be expanded when the critic loop needs output-level auditing.
    """

    passed: bool = True
    details: str = ""

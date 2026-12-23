"""openxagent.safety -- prompt injection guard and PII redaction.

Re-exports the public API from sub-modules per Doc #6 ss5.

References:
    - PRD ssSecurity
    - Doc #12 ss13, ss18.1
"""

from openxagent.models.errors import InjectionBlockedError
from openxagent.safety.injection_guard import (
    CanaryToken,
    InjectionGuard,
)
from openxagent.safety.pii import (
    AuditEntry,
    AuditLog,
    LLMModerationPass,
    MemoryPIIRedactor,
    NERPass,
    RedactionPass,
    RedactionResult,
    RegexPass,
)

__all__ = [
    "AuditEntry",
    "AuditLog",
    "CanaryToken",
    "InjectionBlockedError",
    "InjectionGuard",
    "LLMModerationPass",
    "MemoryPIIRedactor",
    "NERPass",
    "RedactionPass",
    "RedactionResult",
    "RegexPass",
]

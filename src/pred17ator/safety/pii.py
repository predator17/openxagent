"""PII redactor facade — re-exports from memory.pii.

This module provides a backward-compatible import path for the full
PII redaction pipeline. The actual implementation lives in
``memory/pii.py`` per Doc #12 §18.1.

Three-layer separation:
    - ``observability/redaction.py`` — trace-level regex scrubber (Langfuse)
    - ``memory/pii.py`` — storage-level full pipeline (regex + NER + LLM)
    - ``safety/pii.py`` — facade re-export (this file)

References:
    - PRD §Security
    - Doc #12 §13, §18.1
    - BR-06
"""

from pred17ator.memory.pii import (
    TOKEN_ADDR,
    TOKEN_API_KEY,
    TOKEN_CC,
    TOKEN_DOB,
    TOKEN_EMAIL,
    TOKEN_ID,
    TOKEN_IP,
    TOKEN_NAME,
    TOKEN_PHONE,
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
    "TOKEN_ADDR",
    "TOKEN_API_KEY",
    "TOKEN_CC",
    "TOKEN_DOB",
    "TOKEN_EMAIL",
    "TOKEN_ID",
    "TOKEN_IP",
    "TOKEN_NAME",
    "TOKEN_PHONE",
    "AuditEntry",
    "AuditLog",
    "LLMModerationPass",
    "MemoryPIIRedactor",
    "NERPass",
    "RedactionPass",
    "RedactionResult",
    "RegexPass",
]

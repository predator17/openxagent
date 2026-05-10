"""Tool protocol and base — re-exports from models/tools.py.

This module provides convenient access to the Tool protocol and related
types from the tools package namespace, so tool implementers can import
from ``pred17ator.tools.base`` rather than ``pred17ator.models.tools``.

References:
    - PRD §Agent Tool Registry
    - HLD §9
    - ADR-0014
    - Doc #6 §17 (Tool Protocol)
"""

from __future__ import annotations

from pred17ator.models.tools import (
    In_,
    Out_,
    Tool,
    ToolEnvelope,
    ToolSpec,
    make_idempotency_key,
)

__all__ = [
    "In_",
    "Out_",
    "Tool",
    "ToolEnvelope",
    "ToolSpec",
    "make_idempotency_key",
]

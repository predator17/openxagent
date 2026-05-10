"""pred17ator.tools — typed, mockable tool contracts and registry.

Re-exports ToolRegistry for convenience; protocol and I/O models live in
``pred17ator.models.tools``.
"""

from pred17ator.tools.registry import ToolRegistry

__all__ = ["ToolRegistry"]

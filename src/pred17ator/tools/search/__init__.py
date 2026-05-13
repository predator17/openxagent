"""Search tool adapters -- X (Twitter) search and related tools.

Public API:
    XSearchTool -- httpx-based X v2 search adapter.
    XSearchStub -- Stub adapter for testing (raises NotImplementedError).
"""

from pred17ator.tools.search.x_search import XSearchStub, XSearchTool

__all__ = ["XSearchStub", "XSearchTool"]

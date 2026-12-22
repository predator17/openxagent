"""Search tool adapters -- Grok 4.7 live X Search and X API v2 tools.

Public API:
    GrokXSearchClient -- OpenRouter Responses API client for Grok 4.7 live X Search.
    GrokXSearchResult -- Structured result envelope returned by GrokXSearchClient.
    XSearchTool -- Unified X search adapter (Grok 4.7 live X Search + X API v2).
    XSearchStub -- Stub adapter for testing (raises NotImplementedError).
"""

from pred17ator.tools.search.grok_x_search import (
    DEFAULT_GROK_X_SEARCH_MODEL,
    GrokXSearchClient,
    GrokXSearchResult,
)
from pred17ator.tools.search.x_search import XSearchStub, XSearchTool

__all__ = [
    "DEFAULT_GROK_X_SEARCH_MODEL",
    "GrokXSearchClient",
    "GrokXSearchResult",
    "XSearchStub",
    "XSearchTool",
]

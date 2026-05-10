"""X (Twitter) Search stub adapter.

Stub tool for x.search — raises NotImplementedError until real impl lands.

References:
    - Doc #7 §19.1 (X Search)
"""

from __future__ import annotations

from typing import ClassVar

from pred17ator.models.tools import (
    ToolEnvelope,
    XSearchInput,
    XSearchOutput,
)


class XSearchStub:
    """Stub adapter for X (Twitter) search.

    Real implementation will be added in a later task.
    """

    name: ClassVar[str] = "x.search"
    version: ClassVar[str] = "1.0"
    input_model: ClassVar[type[XSearchInput]] = XSearchInput
    output_model: ClassVar[type[XSearchOutput]] = XSearchOutput
    is_idempotent: ClassVar[bool] = True
    idempotency_key_template: ClassVar[str] = "{thread_id}:x.search:{iteration}"

    async def __call__(
        self,
        payload: XSearchInput,
        *,
        idempotency_key: str,
    ) -> ToolEnvelope[XSearchOutput]:
        """Stub — raises NotImplementedError."""
        raise NotImplementedError("not yet implemented")

"""Grok Imagine stub adapter.

Stub tool for grok.imagine — raises NotImplementedError until real impl lands.

References:
    - Doc #7 §19.2 (Grok Imagine)
"""

from __future__ import annotations

from typing import ClassVar

from pred17ator.models.tools import (
    GrokImagineInput,
    GrokImagineOutput,
    ToolEnvelope,
)


class GrokImagineStub:
    """Stub adapter for Grok Imagine image generation.

    Real implementation will be added in a later task.
    """

    name: ClassVar[str] = "grok.imagine"
    version: ClassVar[str] = "1.0"
    input_model: ClassVar[type[GrokImagineInput]] = GrokImagineInput
    output_model: ClassVar[type[GrokImagineOutput]] = GrokImagineOutput
    is_idempotent: ClassVar[bool] = True
    idempotency_key_template: ClassVar[str] = "{thread_id}:grok.imagine:{iteration}"

    async def __call__(
        self,
        payload: GrokImagineInput,
        *,
        idempotency_key: str,
    ) -> ToolEnvelope[GrokImagineOutput]:
        """Stub — raises NotImplementedError."""
        raise NotImplementedError("not yet implemented")

"""CLIP Similarity stub adapter.

Stub tool for clip.similarity — raises NotImplementedError until real impl lands.

References:
    - Doc #7 §19.5 (CLIP Similarity Checker)
"""

from __future__ import annotations

from typing import ClassVar

from pred17ator.models.tools import (
    ClipSimilarityInput,
    ClipSimilarityOutput,
    ToolEnvelope,
)


class ClipSimilarityStub:
    """Stub adapter for CLIP similarity checking.

    Real implementation will be added in a later task.
    """

    name: ClassVar[str] = "clip.similarity"
    version: ClassVar[str] = "1.0"
    input_model: ClassVar[type[ClipSimilarityInput]] = ClipSimilarityInput
    output_model: ClassVar[type[ClipSimilarityOutput]] = ClipSimilarityOutput
    is_idempotent: ClassVar[bool] = True
    idempotency_key_template: ClassVar[str] = "{thread_id}:clip.similarity:{iteration}"

    async def __call__(
        self,
        payload: ClipSimilarityInput,
        *,
        idempotency_key: str,
    ) -> ToolEnvelope[ClipSimilarityOutput]:
        """Stub — raises NotImplementedError."""
        raise NotImplementedError("not yet implemented")

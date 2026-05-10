"""Medium Publisher stub adapter.

Stub tool for publisher.medium — raises NotImplementedError until real impl lands.

References:
    - Doc #7 §19.3 (Publisher adapters)
"""

from __future__ import annotations

from typing import ClassVar

from pred17ator.models.tools import (
    PublisherInput,
    PublisherOutputEnvelope,
    ToolEnvelope,
)


class MediumPublisherStub:
    """Stub adapter for Medium publishing.

    Real implementation will be added in a later task.
    """

    name: ClassVar[str] = "publisher.medium"
    version: ClassVar[str] = "1.0"
    input_model: ClassVar[type[PublisherInput]] = PublisherInput
    output_model: ClassVar[type[PublisherOutputEnvelope]] = PublisherOutputEnvelope
    is_idempotent: ClassVar[bool] = True
    idempotency_key_template: ClassVar[str] = "{thread_id}:publisher.medium:{iteration}"

    async def __call__(
        self,
        payload: PublisherInput,
        *,
        idempotency_key: str,
    ) -> ToolEnvelope[PublisherOutputEnvelope]:
        """Stub — raises NotImplementedError."""
        raise NotImplementedError("not yet implemented")

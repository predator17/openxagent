"""WeChat Publisher stub adapter.

Stub tool for publisher.wechat — raises NotImplementedError until real impl lands.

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


class WeChatPublisherStub:
    """Stub adapter for WeChat publishing.

    Real implementation will be added in a later task.
    """

    name: ClassVar[str] = "publisher.wechat"
    version: ClassVar[str] = "1.0"
    input_model: ClassVar[type[PublisherInput]] = PublisherInput
    output_model: ClassVar[type[PublisherOutputEnvelope]] = PublisherOutputEnvelope
    is_idempotent: ClassVar[bool] = True
    idempotency_key_template: ClassVar[str] = "{thread_id}:publisher.wechat:{iteration}"

    async def __call__(
        self,
        payload: PublisherInput,
        *,
        idempotency_key: str,
    ) -> ToolEnvelope[PublisherOutputEnvelope]:
        """Stub — raises NotImplementedError."""
        raise NotImplementedError("not yet implemented")

"""Content Safety Moderation stub adapter.

Stub tool for safety.moderate — raises NotImplementedError until real impl lands.

References:
    - Doc #7 §19.4 (Content Safety Moderation)
"""

from __future__ import annotations

from typing import ClassVar

from pred17ator.models.tools import (
    SafetyModerationInput,
    SafetyModerationOutput,
    ToolEnvelope,
)


class SafetyModerationStub:
    """Stub adapter for content safety moderation.

    Real implementation will be added in a later task.
    """

    name: ClassVar[str] = "safety.moderate"
    version: ClassVar[str] = "1.0"
    input_model: ClassVar[type[SafetyModerationInput]] = SafetyModerationInput
    output_model: ClassVar[type[SafetyModerationOutput]] = SafetyModerationOutput
    is_idempotent: ClassVar[bool] = True
    idempotency_key_template: ClassVar[str] = "{thread_id}:safety.moderate:{iteration}"

    async def __call__(
        self,
        payload: SafetyModerationInput,
        *,
        idempotency_key: str,
    ) -> ToolEnvelope[SafetyModerationOutput]:
        """Stub — raises NotImplementedError."""
        raise NotImplementedError("not yet implemented")

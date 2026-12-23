"""Domain exceptions and dependency-injection protocols for the Web API layer."""

from __future__ import annotations

from collections.abc import AsyncIterator, Awaitable, Callable
from pathlib import Path
from typing import Protocol

from pred17ator.models.safety import SafetyOutput
from pred17ator.tools.publishing.x_oauth import (
    XOAuthConfigurationError as XOAuthConfigurationError,  # noqa: PLC0414
)
from pred17ator.web.schemas import (
    CampaignConfig,
    CampaignDetail,
    MediaAssetItem,
    ProviderName,
    PublishReceiptItem,
    RegenerateMediaRequest,
    SafetyDetail,
)

# ---------------------------------------------------------------------------
# Domain exceptions (mapped cleanly to HTTP statuses in routes.py)
# ---------------------------------------------------------------------------


class CampaignNotFoundError(Exception):
    """Raised when a requested campaign thread_id does not exist."""


class CampaignConflictError(Exception):
    """Raised when an operation is invalid for the campaign's current state."""


class CampaignValidationError(Exception):
    """Raised when user input violates domain rules (e.g. >280 chars on X)."""


class HmacVerificationError(Exception):
    """Raised when an HMAC approval/rejection signature is missing or invalid."""


class CampaignBudgetError(Exception):
    """Raised when the global or campaign OpenRouter budget cap is reached."""


class MediaGenerationError(Exception):
    """Raised when image or video generation fails upstream."""


class PublishExecutionError(Exception):
    """Raised when publishing to X fails or credentials are unconfigured."""

    def __init__(self, message: str, *, code: str = "publish_failed") -> None:
        """Initialise with a human-readable message and machine error code."""
        super().__init__(message)
        self.code = code


# ---------------------------------------------------------------------------
# Protocols for clean offline dependency injection
# ---------------------------------------------------------------------------


class CompiledGraphProtocol(Protocol):
    """Minimal LangGraph CompiledStateGraph interface consumed by CampaignManager."""

    def astream(
        self,
        input_data: object,
        config: dict[str, object] | None = None,
        *,
        stream_mode: str = "updates",
    ) -> AsyncIterator[dict[str, object]]:
        """Stream state updates and interrupt markers for a thread."""
        ...

    async def aget_state(self, config: dict[str, object]) -> object:
        """Return the latest LangGraph StateSnapshot for a thread."""
        ...


class ModelCatalogProtocol(Protocol):
    """Minimal catalog service interface consumed by ``CampaignManager``."""

    async def get_catalog(
        self,
        provider: ProviderName = "openrouter",
        *,
        refresh: bool = False,
    ) -> object:
        """Fetch reasoning, image, and video model entries for ``provider``."""
        ...


GraphFactory = Callable[
    [str, CampaignConfig, object],
    CompiledGraphProtocol | Awaitable[CompiledGraphProtocol],
]
PolishFn = Callable[[list[str], str, int | None, str], Awaitable[list[str]]]
MediaGeneratorFn = Callable[[RegenerateMediaRequest, str, Path], Awaitable[MediaAssetItem]]
XPublishFn = Callable[[CampaignDetail, bool, str], Awaitable[PublishReceiptItem]]
SafetyEvaluatorFn = Callable[[CampaignDetail], Awaitable[SafetyDetail | SafetyOutput]]
EnvStatusFn = Callable[[], tuple[bool, bool] | tuple[bool, bool, bool]]

__all__ = [
    "CampaignBudgetError",
    "CampaignConflictError",
    "CampaignNotFoundError",
    "CampaignValidationError",
    "CompiledGraphProtocol",
    "EnvStatusFn",
    "GraphFactory",
    "HmacVerificationError",
    "MediaGenerationError",
    "MediaGeneratorFn",
    "ModelCatalogProtocol",
    "PolishFn",
    "PublishExecutionError",
    "SafetyEvaluatorFn",
    "XOAuthConfigurationError",
    "XPublishFn",
]

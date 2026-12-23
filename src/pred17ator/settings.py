"""Pydantic-Settings configuration — typed runtime settings (X-only, Dual Provider).

Loads environment variables (prefix ``PRED17_``) and optional ``.env`` file into
a single typed :class:`Settings` singleton so runtime code avoids scattered raw
``os.environ`` reads.

Env-var overrides (prefix ``PRED17_``):
    * ``PRED17_ENV``                        — ``dev`` | ``test`` | ``ci`` | ``production``
    * ``PRED17_LLM_PROVIDER``               — ``openrouter`` (default) | ``gemini``
    * ``PRED17_THINKING_LEVEL``             — ``minimal``..``max`` (default ``max``)
    * ``PRED17_OPENROUTER_API_KEY``         — OpenRouter API key
    * ``PRED17_GEMINI_API_KEY``             — Direct Google Gemini API key
    * ``PRED17_X_BEARER_TOKEN``             — X API v2 bearer token (search only)
    * ``PRED17_X_API_KEY``                  — X OAuth 1.0a consumer API key
    * ``PRED17_X_API_SECRET``               — X OAuth 1.0a consumer API secret
    * ``PRED17_X_ACCESS_TOKEN``             — X OAuth 1.0a user access token
    * ``PRED17_X_ACCESS_TOKEN_SECRET``      — X OAuth 1.0a user access token secret
    * ``PRED17_X_OAUTH2_CLIENT_ID``         — X OAuth 2.0 PKCE app client ID
    * ``PRED17_X_OAUTH2_CLIENT_SECRET``     — X OAuth 2.0 PKCE app client secret (optional)
    * ``PRED17_X_OAUTH2_ACCESS_TOKEN``      — Optional env-injected OAuth 2.0 user token
    * ``PRED17_X_OAUTH2_REFRESH_TOKEN``     — Optional env-injected OAuth 2.0 refresh token
    * ``PRED17_X_OAUTH2_REDIRECT_URI``      — OAuth 2.0 callback URI (defaults from ``base_url``)
    * ``PRED17_DATA_DIR``                   — runtime state dir (default ``data``)
    * ``PRED17_CAMPAIGNS_DB_PATH``          — campaigns SQLite (default ``data/campaigns.sqlite``)
    * ``PRED17_DRAFTS_DIR``                 — generated media dir (default ``data/drafts``)
    * ``PRED17_X_TOKEN_STORE_PATH``         — X tokens SQLite (default ``data/x_tokens.sqlite``)
    * ``PRED17_GROK_X_SEARCH_MODEL``        — default ``x-ai/grok-4.7``
    * ``PRED17_X_SEARCH_BACKEND``           — ``auto`` (default) | ``grok`` | ``x_api``
    * ``PRED17_COST_CAP_USD``               — per-run cost ceiling (default ``5.0``)
    * ``PRED17_GLOBAL_COST_CAP_USD``        — global cumulative cost ceiling (default ``5.0``)
    * ``PRED17_COST_WARN_PCT``              — warning fraction (default ``0.80``)
    * ``PRED17_REASONING_MODEL``            — default ``google/gemini-4-neon``
    * ``PRED17_IMAGE_MODEL``                — default ``google/gemini-nano-banana-3``
    * ``PRED17_VIDEO_MODEL``                — default ``google/gemini-omni-1.2-flash``
    * ``PRED17_VISUAL_PROVIDER``            — default ``openrouter.image``
    * ``PRED17_VIDEO_PROVIDER``             — default ``openrouter.video``
    * ``PRED17_BASE_URL``                   — studio URL (default ``http://127.0.0.1:8000``)
    * ``PRED17_STUDIO_API_TOKEN``           — optional Bearer token protecting ``/api/*`` & WS
    * ``PRED17_HMAC_SECRET``                — HMAC secret for checkpoint callbacks
    * ``PRED17_CHROMA_PATH``                — Chroma dir (default ``./data/chroma``)
    * ``PRED17_COST_LEDGER_PATH``           — cost ledger DB (default ``data/cost_ledger.sqlite``)
    * ``PRED17_CHECKPOINTER__BACKEND``      — ``sqlite`` (default) | ``postgres``
    * ``PRED17_CHECKPOINTER__SQLITE_PATH``  — sqlite DB path (default ``data/checkpoints.sqlite``)
    * ``PRED17_CHECKPOINTER__POSTGRES_DSN`` — Postgres DSN (optional)
"""

from __future__ import annotations

from functools import lru_cache
import os
from pathlib import Path
from typing import Literal

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict
import structlog

from pred17ator.config.models import CheckpointerConfig

logger = structlog.get_logger(__name__)

LLMProvider = Literal["openrouter", "gemini"]
ThinkingLevel = Literal["minimal", "low", "medium", "high", "xhigh", "max"]
XSearchBackend = Literal["auto", "grok", "x_api"]


class Settings(BaseSettings):
    """Top-level typed runtime settings."""

    model_config = SettingsConfigDict(
        env_prefix="PRED17_",
        env_nested_delimiter="__",
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    env: str = "dev"
    data_dir: str = "data"
    campaigns_db_path: str = "data/campaigns.sqlite"
    drafts_dir: str = "data/drafts"
    llm_provider: LLMProvider = "openrouter"
    thinking_level: ThinkingLevel = "max"
    openrouter_api_key: str = Field(default="", repr=False)
    gemini_api_key: str = Field(default="", repr=False)
    x_bearer_token: str = Field(default="", repr=False)
    x_api_key: str = Field(default="", repr=False)
    x_api_secret: str = Field(default="", repr=False)
    x_access_token: str = Field(default="", repr=False)
    x_access_token_secret: str = Field(default="", repr=False)
    x_oauth2_client_id: str = Field(default="", repr=False)
    x_oauth2_client_secret: str = Field(default="", repr=False)
    x_oauth2_access_token: str = Field(default="", repr=False)
    x_oauth2_refresh_token: str = Field(default="", repr=False)
    x_oauth2_redirect_uri: str = ""
    x_token_store_path: str = "data/x_tokens.sqlite"  # noqa: S105
    grok_x_search_model: str = "x-ai/grok-4.7"
    x_search_backend: XSearchBackend = "auto"
    cost_cap_usd: float = 5.0
    global_cost_cap_usd: float = 5.0
    cost_warn_pct: float = 0.80
    reasoning_model: str = "google/gemini-4-neon"
    image_model: str = "google/gemini-nano-banana-3"
    video_model: str = "google/gemini-omni-1.2-flash"
    visual_provider: str = "openrouter.image"
    video_provider: str = "openrouter.video"
    base_url: str = "http://127.0.0.1:8000"
    studio_api_token: str = Field(default="", repr=False)
    hmac_secret: str = Field(default="", repr=False)
    chroma_path: str = "./data/chroma"
    cost_ledger_path: str = "data/cost_ledger.sqlite"
    checkpointer: CheckpointerConfig = Field(default_factory=CheckpointerConfig)

    @property
    def resolved_x_oauth2_redirect_uri(self) -> str:
        """Return explicit OAuth 2.0 redirect URI or derive it dynamically from ``base_url``."""
        explicit = self.x_oauth2_redirect_uri.strip()
        if explicit:
            return explicit
        return f"{self.base_url.rstrip('/')}/api/x/oauth/callback"


def resolve_data_path(configured: str, legacy_root_name: str) -> Path:
    """Resolve a runtime storage path under ``data/`` with legacy root fallback.

    When *configured* matches the default ``data/<legacy_root_name>`` path and
    that location does not yet exist on disk while a legacy root entry
    ``./<legacy_root_name>`` exists, emit a warning and fall back to the legacy
    path so unmigrated clones never silently lose state.
    """
    cleaned = configured.strip()
    if cleaned == ":memory:":
        return Path(":memory:")
    target = Path(cleaned)
    default_target = Path("data") / legacy_root_name
    if target == default_target and not target.exists():
        legacy = Path(legacy_root_name)
        if legacy.exists():
            logger.warning(
                "legacy_data_path_fallback",
                configured=cleaned,
                fallback=str(legacy),
            )
            return legacy
    return target


def resolve_openrouter_api_key(
    settings: Settings | None = None,
    *,
    explicit: str | None = None,
) -> str | None:
    """Resolve OpenRouter API key from explicit value, optional Settings, or env vars."""
    candidates: list[str] = []
    if explicit:
        candidates.append(explicit)
    if settings is not None and settings.openrouter_api_key:
        candidates.append(settings.openrouter_api_key)
    candidates.extend(
        (
            os.environ.get("PRED17_OPENROUTER_API_KEY", ""),  # noqa: TID251
            os.environ.get("OPENROUTER_API_KEY", ""),  # noqa: TID251
        )
    )
    for raw in candidates:
        val = raw.strip()
        if val:
            return val
    return None


def resolve_gemini_api_key(
    settings: Settings | None = None,
    *,
    explicit: str | None = None,
) -> str | None:
    """Resolve Direct Google Gemini API key from explicit value, optional Settings, or env vars."""
    candidates: list[str] = []
    if explicit:
        candidates.append(explicit)
    if settings is not None and settings.gemini_api_key:
        candidates.append(settings.gemini_api_key)
    candidates.extend(
        (
            os.environ.get("PRED17_GEMINI_API_KEY", ""),  # noqa: TID251
            os.environ.get("GEMINI_API_KEY", ""),  # noqa: TID251
            os.environ.get("GOOGLE_API_KEY", ""),  # noqa: TID251
        )
    )
    for raw in candidates:
        val = raw.strip()
        if val:
            return val
    return None


def resolve_x_bearer_token(
    settings: Settings | None = None,
    *,
    explicit: str | None = None,
) -> str | None:
    """Resolve X API v2 bearer token from explicit value, optional Settings, or env vars.

    Checks ``PRED17_X_BEARER_TOKEN`` first, then ``X_BEARER_TOKEN``.
    """
    candidates: list[str] = []
    if explicit:
        candidates.append(explicit)
    if settings is not None and settings.x_bearer_token:
        candidates.append(settings.x_bearer_token)
    candidates.extend(
        (
            os.environ.get("PRED17_X_BEARER_TOKEN", ""),  # noqa: TID251
            os.environ.get("X_BEARER_TOKEN", ""),  # noqa: TID251
        )
    )
    for raw in candidates:
        val = raw.strip()
        if val:
            return val
    return None


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Return a cached :class:`Settings` singleton."""
    return Settings()

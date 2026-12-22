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
    * ``PRED17_X_TOKEN_STORE_PATH``         — SQLite path for X OAuth 2.0 tokens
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
    * ``PRED17_BASE_URL``                   — studio URL (default ``http://localhost:8000``)
    * ``PRED17_HMAC_SECRET``                — HMAC secret for checkpoint callbacks
    * ``PRED17_CHROMA_PATH``                — Chroma persistence path
    * ``PRED17_COST_LEDGER_PATH``           — SQLite cost ledger path
    * ``PRED17_CHECKPOINTER__BACKEND``      — ``sqlite`` (default) | ``postgres``
    * ``PRED17_CHECKPOINTER__SQLITE_PATH``  — sqlite DB path (default ``checkpoints.sqlite``)
    * ``PRED17_CHECKPOINTER__POSTGRES_DSN`` — Postgres DSN (optional)
"""

from __future__ import annotations

from functools import lru_cache
import os
from typing import Literal

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

from pred17ator.config.models import CheckpointerConfig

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
    x_token_store_path: str = "x_tokens.sqlite"  # noqa: S105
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
    base_url: str = "http://localhost:8000"
    hmac_secret: str = Field(default="", repr=False)
    chroma_path: str = "./chroma_data"
    cost_ledger_path: str = "cost_ledger.sqlite"
    checkpointer: CheckpointerConfig = CheckpointerConfig()

    @property
    def resolved_x_oauth2_redirect_uri(self) -> str:
        """Return explicit OAuth 2.0 redirect URI or derive it dynamically from ``base_url``."""
        explicit = self.x_oauth2_redirect_uri.strip()
        if explicit:
            return explicit
        return f"{self.base_url.rstrip('/')}/api/x/oauth/callback"


def resolve_openrouter_api_key(settings: Settings | None = None) -> str | None:
    """Resolve OpenRouter API key from typed Settings or standard env vars."""
    cfg = settings if settings is not None else get_settings()
    candidates = (
        cfg.openrouter_api_key,
        os.environ.get("PRED17_OPENROUTER_API_KEY", ""),  # noqa: TID251
        os.environ.get("OPENROUTER_API_KEY", ""),  # noqa: TID251
    )
    for raw in candidates:
        val = raw.strip()
        if val:
            return val
    return None


def resolve_gemini_api_key(settings: Settings | None = None) -> str | None:
    """Resolve Direct Google Gemini API key from Settings or standard env vars."""
    cfg = settings if settings is not None else get_settings()
    candidates = (
        cfg.gemini_api_key,
        os.environ.get("PRED17_GEMINI_API_KEY", ""),  # noqa: TID251
        os.environ.get("GEMINI_API_KEY", ""),  # noqa: TID251
        os.environ.get("GOOGLE_API_KEY", ""),  # noqa: TID251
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

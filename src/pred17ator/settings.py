"""Pydantic-Settings configuration — typed runtime settings (X-only, OpenRouter).

Loads environment variables (prefix ``PRED17_``) and optional ``.env`` file into
a single typed :class:`Settings` singleton so runtime code avoids scattered raw
``os.environ`` reads.

Env-var overrides (prefix ``PRED17_``):
    * ``PRED17_ENV``                        — ``dev`` | ``test`` | ``ci`` | ``production``
    * ``PRED17_OPENROUTER_API_KEY``         — OpenRouter API key
    * ``PRED17_X_BEARER_TOKEN``             — X API v2 bearer token (search)
    * ``PRED17_COST_CAP_USD``               — per-run cost ceiling (default ``5.0``)
    * ``PRED17_GLOBAL_COST_CAP_USD``        — global cumulative cost ceiling (default ``5.0``)
    * ``PRED17_COST_WARN_PCT``              — warning fraction (default ``0.80``)
    * ``PRED17_REASONING_MODEL``            — default ``google/gemini-4-neon``
    * ``PRED17_IMAGE_MODEL``                — default ``google/gemini-nano-banana-3``
    * ``PRED17_VIDEO_MODEL``                — default ``google/veo-3.1-lite``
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

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

from pred17ator.config.models import CheckpointerConfig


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
    openrouter_api_key: str = Field(default="", repr=False)
    x_bearer_token: str = Field(default="", repr=False)
    cost_cap_usd: float = 5.0
    global_cost_cap_usd: float = 5.0
    cost_warn_pct: float = 0.80
    reasoning_model: str = "google/gemini-4-neon"
    image_model: str = "google/gemini-nano-banana-3"
    video_model: str = "google/veo-3.1-lite"
    visual_provider: str = "openrouter.image"
    video_provider: str = "openrouter.video"
    base_url: str = "http://localhost:8000"
    hmac_secret: str = Field(default="", repr=False)
    chroma_path: str = "./chroma_data"
    cost_ledger_path: str = "cost_ledger.sqlite"
    checkpointer: CheckpointerConfig = CheckpointerConfig()


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Return a cached :class:`Settings` singleton."""
    return Settings()

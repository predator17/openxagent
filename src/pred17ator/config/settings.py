"""Notification credential settings — env-var loading for push channels.

Loads bot tokens, webhook URLs, and SMTP credentials from environment
variables.  Credentials are accessed via the ``NotificationSettings``
instance returned by ``load_notification_settings()``.

References:
    - PRD US-04 (Human Checkpoint)
    - Doc #4 F-08 (Push Notification Channels)
    - Doc #12 §15 (Secret Management)
"""

from __future__ import annotations

import os
from typing import Any, ClassVar

from pydantic import ConfigDict

from pred17ator.models.base import StrictModel


class NotificationSettings(StrictModel):
    """Notification channel credentials loaded from environment variables.

    All fields are optional — a missing credential means the channel is
    disabled at runtime.  The ChannelRegistry only registers adapters
    for channels that have non-empty credentials.
    """

    telegram_bot_token: str = ""
    telegram_chat_id: str = ""
    discord_webhook_url: str = ""
    slack_webhook_url: str = ""
    smtp_host: str = ""
    smtp_port: int = 587
    smtp_user: str = ""
    smtp_password: str = ""
    email_from: str = ""
    email_to: str = ""

    model_config: ClassVar[ConfigDict] = ConfigDict(
        frozen=True,
        extra="forbid",
        strict=True,
        validate_assignment=True,
        validate_default=True,
    )


def load_notification_settings(
    environ: dict[str, str] | None = None,
) -> NotificationSettings:
    """Load notification credentials from environment variables.

    Args:
        environ: Optional dict to use instead of ``os.environ``.
            Primarily used for testing with isolated env vars.

    Returns:
        Frozen NotificationSettings instance with loaded credentials.
    """
    env = environ if environ is not None else dict(os.environ)  # noqa: TID251
    data: dict[str, Any] = {}
    mapping: dict[str, str] = {
        "telegram_bot_token": "PRED17_TELEGRAM_BOT_TOKEN",
        "telegram_chat_id": "PRED17_TELEGRAM_CHAT_ID",
        "discord_webhook_url": "PRED17_DISCORD_WEBHOOK_URL",
        "slack_webhook_url": "PRED17_SLACK_WEBHOOK_URL",
        "smtp_host": "PRED17_SMTP_HOST",
        "smtp_port": "PRED17_SMTP_PORT",
        "smtp_user": "PRED17_SMTP_USER",
        "smtp_password": "PRED17_SMTP_PASSWORD",  # pragma: allowlist secret
        "email_from": "PRED17_EMAIL_FROM",
        "email_to": "PRED17_EMAIL_TO",
    }
    for field_name, env_key in mapping.items():
        value = env.get(env_key, "")
        if field_name == "smtp_port" and value:
            data[field_name] = int(value)
        else:
            data[field_name] = value
    return NotificationSettings(**data)

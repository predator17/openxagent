"""openxagent.tools — typed, mockable tool contracts and registry.

Re-exports ToolRegistry for convenience; protocol and I/O models live in
``openxagent.models.tools``.  Notification system re-exports from
``openxagent.tools.notifications``.
"""

from openxagent.tools.notifications import (
    ChannelRegistry,
    DiscordAdapter,
    EmailAdapter,
    NotificationPayload,
    NotificationReceipt,
    Notifier,
    SlackAdapter,
    TelegramAdapter,
)
from openxagent.tools.registry import ToolRegistry

__all__ = [
    "ChannelRegistry",
    "DiscordAdapter",
    "EmailAdapter",
    "NotificationPayload",
    "NotificationReceipt",
    "Notifier",
    "SlackAdapter",
    "TelegramAdapter",
    "ToolRegistry",
]

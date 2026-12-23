"""Notification system — Protocol, adapters, and registry for push channels.

Defines the Notifier Protocol, NotificationPayload model, channel adapters
(Telegram, Discord, Slack, Email), and ChannelRegistry with priority-based
dispatch, round-robin on failure, and idempotency tracking.

References:
    - PRD US-04 (Human Checkpoint)
    - Doc #4 F-08 (Push Notification Channels)
    - Doc #7 §18 (Tool Protocol), §21 (Idempotency Keys)
    - EC-08b (channel priority), BR-11 (idempotent notifications)
    - FR-08.1, FR-08.2
"""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime
from email.message import EmailMessage
import hashlib
import hmac
import os
import secrets
import smtplib
import ssl
from typing import TYPE_CHECKING, Any, Literal, Protocol, runtime_checkable

import httpx
from pydantic import Field
import structlog

from openxagent._paths import resolve_config_dir, resolve_prompts_dir
from openxagent.models.base import CostBreakdown, StrictModel, UTCDatetime
from openxagent.models.errors import ErrorEnvelope
from openxagent.models.tools import ToolEnvelope

if TYPE_CHECKING:
    from openxagent.llm.prompts import PromptLoader

logger = structlog.get_logger(__name__)

# ---------------------------------------------------------------------------
# Prompt template integration (P-27)
# ---------------------------------------------------------------------------

_PROMPT_ROOT = resolve_prompts_dir("v1.0")
_LOCKFILE = resolve_config_dir() / "prompts.lock.yaml"

_PROMPT_LOADER: PromptLoader | None = None


def _get_prompt_loader() -> PromptLoader:
    """Lazy-initialise and cache the PromptLoader for P-27."""
    global _PROMPT_LOADER  # noqa: PLW0603
    if _PROMPT_LOADER is None:
        from openxagent.llm.prompts import PromptLoader as _PromptLoader  # noqa: PLC0415

        _PROMPT_LOADER = _PromptLoader(
            root=_PROMPT_ROOT,
            lockfile=_LOCKFILE,
        )
    return _PROMPT_LOADER


def set_prompt_loader(loader: PromptLoader | None) -> None:
    """Inject a custom PromptLoader (for testing)."""
    global _PROMPT_LOADER  # noqa: PLW0603
    _PROMPT_LOADER = loader


# ---------------------------------------------------------------------------
# HMAC-signed URL tokens (AC-08.5)
# ---------------------------------------------------------------------------

_HMAC_SECRET_ENV = "OPENXAGENT_HMAC_SECRET"  # noqa: S105  # nosec B105  # pragma: allowlist secret
_LEGACY_HMAC_ENV = "PRED17_HMAC_SECRET"  # pragma: allowlist secret
_DEV_ENVS: frozenset[str] = frozenset({"dev", "test", "ci", ""})
_EPHEMERAL_DEV_HMAC_SECRET: str | None = None

# SMTPS implicit-TLS port (P2-12): STARTTLS must be skipped on this port.
_SMTPS_PORT = 465


def _get_hmac_secret() -> str:
    """Return the HMAC signing secret from the environment.

    * When ``OPENXAGENT_HMAC_SECRET`` (or legacy ``PRED17_HMAC_SECRET``) is set,
      return it directly.
    * When unset in non-dev/test/ci environments (e.g., ``production`` or
      ``staging``), fail closed with ``RuntimeError`` so tokens can never be
      signed with an unconfigured secret.
    * In explicit dev/test/ci/unset environments, generate a process-local
      cryptographically random ephemeral secret via ``secrets.token_hex(32)``
      (never a hardcoded string).
    """
    global _EPHEMERAL_DEV_HMAC_SECRET  # noqa: PLW0603

    secret = (
        os.environ.get(_HMAC_SECRET_ENV, "").strip()  # noqa: TID251
        or os.environ.get(_LEGACY_HMAC_ENV, "").strip()  # noqa: TID251
    )
    if secret:
        return secret

    env = (
        os.environ.get("OPENXAGENT_ENV", "").strip()  # noqa: TID251
        or os.environ.get("PRED17_ENV", "").strip()  # noqa: TID251
    ).lower()
    if env not in _DEV_ENVS:
        logger.error(
            "hmac_secret_missing_in_non_dev",
            env=env,
            advice="Set OPENXAGENT_HMAC_SECRET before starting in non-dev environments.",
        )
        msg = (
            f"OPENXAGENT_HMAC_SECRET must be set when OPENXAGENT_ENV={env!r} "
            "(refusing to use an ephemeral secret outside dev/test/ci)."
        )
        raise RuntimeError(msg)

    if _EPHEMERAL_DEV_HMAC_SECRET is None:
        _EPHEMERAL_DEV_HMAC_SECRET = secrets.token_hex(32)
        logger.warning("hmac_ephemeral_dev_secret_active", env=env or "dev")
    return _EPHEMERAL_DEV_HMAC_SECRET


def _build_hmac_message(
    idempotency_key: str,
    *,
    thread_id: str = "",
    decision: str = "",
) -> str:
    """Construct the canonical HMAC payload, binding thread_id and decision when supplied."""
    if thread_id or decision:
        return f"{thread_id}:{decision}:{idempotency_key}"
    return idempotency_key


def generate_hmac_token(
    idempotency_key: str,
    *,
    thread_id: str = "",
    decision: str = "",
) -> str:
    """Generate an HMAC-SHA256 token for checkpoint URL signing (AC-08.5).

    Binds ``thread_id`` and ``decision`` (e.g., ``"approve"`` vs ``"reject"``)
    into the signed payload whenever supplied so a reject token can never be
    replayed against an approve endpoint or another campaign thread.

    Args:
        idempotency_key: The unique checkpoint idempotency key to sign.
        thread_id: Optional campaign thread identifier to bind.
        decision: Optional decision verb (``"approve"`` / ``"reject"`` / ``"revise"``).

    Returns:
        Hex-encoded HMAC-SHA256 digest.
    """
    secret = _get_hmac_secret()
    message = _build_hmac_message(idempotency_key, thread_id=thread_id, decision=decision)
    return hmac.new(
        secret.encode("utf-8"),
        message.encode("utf-8"),
        hashlib.sha256,
    ).hexdigest()


def verify_hmac_token(
    idempotency_key: str,
    token: str | None,
    *,
    thread_id: str = "",
    decision: str = "",
) -> bool:
    """Verify an HMAC-SHA256 token for a Human Checkpoint resume payload.

    Uses ``hmac.compare_digest`` for constant-time comparison and verifies the
    bound ``thread_id`` and ``decision`` when supplied.

    Args:
        idempotency_key: The idempotency key the token was signed with.
        token: The token supplied on the resume payload. ``None`` or empty
            fails verification.
        thread_id: Optional campaign thread identifier bound into the token.
        decision: Optional decision verb bound into the token.

    Returns:
        ``True`` iff *token* matches the expected HMAC-SHA256 signature.
    """
    if not token:
        return False
    expected = generate_hmac_token(
        idempotency_key,
        thread_id=thread_id,
        decision=decision,
    )
    return hmac.compare_digest(expected, token)


# Type aliases (100% X-only)
_Platform = Literal["x"]
_EscalationTier = Literal[0, 1, 2, 3]


# ---------------------------------------------------------------------------
# Models
# ---------------------------------------------------------------------------


class NotificationReceipt(StrictModel):
    """Receipt for a successfully-sent notification."""

    channel: str
    message_id: str = ""
    sent_at: UTCDatetime = Field(
        default_factory=lambda: datetime.now(UTC),
    )
    already_sent: bool = False


class NotificationPayload(StrictModel):
    """Structured notification payload for Human Checkpoint messages.

    Contains all data required to render and dispatch a notification
    across any channel (Telegram, Discord, Slack, Email).
    """

    thread_id: str
    draft_summary: str
    critic_score: float
    critic_target: float
    safety_verdict: str
    platform: _Platform
    iteration_count: str
    escalation_tier: _EscalationTier = 0
    approve_url: str
    reject_url: str
    feedback_url: str
    draft_hash: str

    def render_body(self) -> str:
        """Render notification body using P-27 Jinja2 template (Doc #8).

        Uses PromptLoader to render the P-27 template from
        ``prompts/v1.0/human_checkpoint/notification.yaml``. Falls back
        to inline rendering on prompt-load failure.
        """
        try:
            loader = _get_prompt_loader()
            rendered = loader.render(
                "P-27.human_checkpoint.notification",
                draft_summary=self.draft_summary,
                critic_score=self.critic_score,
                critic_target=self.critic_target,
                safety_verdict=self.safety_verdict,
                platform=self.platform,
                iteration_count=self.iteration_count,
                escalation_tier=self.escalation_tier,
                approve_url=self.approve_url,
                reject_url=self.reject_url,
                feedback_url=self.feedback_url,
                draft_hash=self.draft_hash,
            )
            if rendered.messages:
                return str(rendered.messages[0].content)
        except Exception:
            logger.warning("prompt_render_failed_using_fallback")
        return self._render_fallback()

    def _render_fallback(self) -> str:
        """Inline fallback when P-27 PromptLoader is unavailable."""
        tier_labels = {
            0: "Content Review Required",
            1: "Reminder: Content Review Pending (30 min)",
            2: "URGENT: Content Review Pending (60 min)",
            3: "AUTO-PAUSED: Content Review (120 min — pipeline paused)",
        }
        header = tier_labels.get(self.escalation_tier, "Content Review")
        body = (
            f"{header}\n\n"
            f"Platform: {self.platform.upper()}\n"
            f"Critic Score: {self.critic_score}/{self.critic_target}\n"
            f"Safety: {self.safety_verdict}\n"
            f"Draft Preview:\n"
            f"> {self.draft_summary[:_DRAFT_PREVIEW_LENGTH]}"
        )
        if len(self.draft_summary) >= _DRAFT_PREVIEW_LENGTH:
            body += "..."
        body += (
            f"\n\nApprove: {self.approve_url}\n"
            f"Reject: {self.reject_url}\n"
            f"Feedback: {self.feedback_url}\n\n"
            f"Draft hash: {self.draft_hash}"
        )
        return body


# ---------------------------------------------------------------------------
# Notifier Protocol
# ---------------------------------------------------------------------------


@runtime_checkable
class Notifier(Protocol):
    """Protocol for notification channel adapters."""

    adapter_name: str

    async def send(
        self,
        payload: NotificationPayload,
        **kwargs: Any,  # noqa: ANN401
    ) -> ToolEnvelope:  # type: ignore[type-arg]
        """Send a notification payload through this channel."""
        ...


# ---------------------------------------------------------------------------
# Adapter helper
# ---------------------------------------------------------------------------


def _build_envelope(  # noqa: PLR0917
    ok: bool,
    adapter_name: str,
    ikey: str,
    latency_ms: int = 0,
    error_msg: str = "",
    retryable: bool = True,
) -> ToolEnvelope:  # type: ignore[type-arg]
    """Build a ToolEnvelope for adapter responses."""
    if ok:
        return ToolEnvelope(
            ok=True,
            value=NotificationReceipt(
                channel=adapter_name,
                sent_at=datetime.now(UTC),
            ),
            cost=CostBreakdown(llm_usd=0.0, total_usd=0.0),
            latency_ms=latency_ms,
            idempotency_key=ikey,
            tool_name=adapter_name,
            tool_version="1.0",
        )
    return ToolEnvelope(
        ok=False,
        error=ErrorEnvelope(
            code=f"notification.{adapter_name}.failed",
            message=error_msg,
            severity="high",
            retryable=retryable,
            occurred_at=datetime.now(UTC),
        ),
        cost=CostBreakdown(llm_usd=0.0, total_usd=0.0),
        latency_ms=latency_ms,
        idempotency_key=ikey,
        tool_name=adapter_name,
        tool_version="1.0",
    )


_DRAFT_PREVIEW_LENGTH = 200
_HTTP_5XX_THRESHOLD = 500
_HTTP_TIMEOUT_S = 15.0
_SMTP_TIMEOUT_S = 15.0


async def _http_send(
    url: str,
    data: dict[str, Any],
    success_codes: tuple[int, ...],
    adapter_name: str,
    ikey: str,
) -> ToolEnvelope:  # type: ignore[type-arg]
    """Send an HTTP POST and return ToolEnvelope based on response."""
    start = datetime.now(UTC)
    try:
        async with httpx.AsyncClient(timeout=httpx.Timeout(_HTTP_TIMEOUT_S)) as client:
            resp = await client.post(url, json=data)
        latency = int((datetime.now(UTC) - start).total_seconds() * 1000)
        if resp.status_code in success_codes:
            return _build_envelope(True, adapter_name, ikey, latency)
        return _build_envelope(
            False,
            adapter_name,
            ikey,
            latency,
            f"{adapter_name} returned {resp.status_code}",
            resp.status_code >= _HTTP_5XX_THRESHOLD,
        )
    except Exception as exc:
        return _build_envelope(
            False,
            adapter_name,
            ikey,
            0,
            str(exc),
        )


# ---------------------------------------------------------------------------
# Channel Adapters
# ---------------------------------------------------------------------------


class TelegramAdapter:
    """Telegram Bot API notification adapter (FR-08.1)."""

    adapter_name: str = "telegram"

    def __init__(self, bot_token: str, chat_id: str) -> None:
        """Initialise with bot credentials."""
        self._bot_token = bot_token
        self._chat_id = chat_id

    async def send(
        self,
        payload: NotificationPayload,
        **kw: Any,  # noqa: ANN401
    ) -> ToolEnvelope:  # type: ignore[type-arg]
        """Send via Telegram Bot API."""
        url = f"https://api.telegram.org/bot{self._bot_token}/sendMessage"
        ikey = kw.get("idempotency_key", f"tg:{payload.thread_id}")
        data = {
            "chat_id": self._chat_id,
            "text": payload.render_body(),
            "parse_mode": "Markdown",
        }
        return await _http_send(url, data, (200,), self.adapter_name, ikey)


class DiscordAdapter:
    """Discord webhook notification adapter (FR-08.1)."""

    adapter_name: str = "discord"

    def __init__(self, webhook_url: str) -> None:
        """Initialise with webhook URL."""
        self._webhook_url = webhook_url

    async def send(
        self,
        payload: NotificationPayload,
        **kw: Any,  # noqa: ANN401
    ) -> ToolEnvelope:  # type: ignore[type-arg]
        """Send via Discord webhook."""
        ikey = kw.get("idempotency_key", f"dc:{payload.thread_id}")
        data = {
            "embeds": [
                {
                    "title": "Content Review Required",
                    "description": payload.render_body()[:2048],
                    "color": 0x3498DB,
                }
            ]
        }
        return await _http_send(
            self._webhook_url,
            data,
            (200, 204),
            self.adapter_name,
            ikey,
        )


class SlackAdapter:
    """Slack webhook notification adapter (FR-08.1)."""

    adapter_name: str = "slack"

    def __init__(self, webhook_url: str) -> None:
        """Initialise with webhook URL."""
        self._webhook_url = webhook_url

    async def send(
        self,
        payload: NotificationPayload,
        **kw: Any,  # noqa: ANN401
    ) -> ToolEnvelope:  # type: ignore[type-arg]
        """Send via Slack webhook."""
        ikey = kw.get("idempotency_key", f"sl:{payload.thread_id}")
        data = {
            "blocks": [
                {
                    "type": "section",
                    "text": {"type": "mrkdwn", "text": payload.render_body()[:3000]},
                }
            ]
        }
        return await _http_send(
            self._webhook_url,
            data,
            (200,),
            self.adapter_name,
            ikey,
        )


class EmailAdapter:
    """SMTP email notification adapter (FR-08.1)."""

    adapter_name: str = "email"

    def __init__(  # noqa: PLR0917
        self,
        smtp_host: str,
        smtp_port: int,
        smtp_user: str,
        smtp_password: str,
        email_from: str,
        email_to: str,
        *,
        use_starttls: bool | None = None,
    ) -> None:
        """Initialise with SMTP credentials.

        Args:
            smtp_host: SMTP server hostname.
            smtp_port: SMTP server port.
            smtp_user: SMTP auth username.
            smtp_password: SMTP auth password.
            email_from: From address.
            email_to: To address.
            use_starttls: whether to issue STARTTLS. When ``None`` (default),
                STARTTLS is issued for all ports except 465 (implicit TLS /
                SMTPS), where it must be skipped or the server rejects it.
        """
        self._smtp_host = smtp_host
        self._smtp_port = smtp_port
        self._smtp_user = smtp_user
        self._smtp_password = smtp_password
        self._email_from = email_from
        self._email_to = email_to
        # P2-12: port 465 (SMTPS) wraps the connection in TLS already, so
        # starttls() would fail; only STARTTLS on opportunistic-TLS ports.
        self._use_starttls = smtp_port != _SMTPS_PORT if use_starttls is None else use_starttls

    def _send_smtp_sync(self, msg: EmailMessage) -> None:
        """Deliver *msg* via implicit TLS (SMTP_SSL on 465) or verified STARTTLS."""
        tls_context = ssl.create_default_context()
        if self._smtp_port == _SMTPS_PORT:
            with smtplib.SMTP_SSL(
                self._smtp_host,
                self._smtp_port,
                timeout=_SMTP_TIMEOUT_S,
                context=tls_context,
            ) as smtp:
                if self._smtp_user and self._smtp_password:
                    smtp.login(self._smtp_user, self._smtp_password)
                smtp.send_message(msg)
            return

        with smtplib.SMTP(
            self._smtp_host,
            self._smtp_port,
            timeout=_SMTP_TIMEOUT_S,
        ) as smtp:
            if self._use_starttls:
                smtp.starttls(context=tls_context)
            if self._smtp_user and self._smtp_password:
                smtp.login(self._smtp_user, self._smtp_password)
            smtp.send_message(msg)

    async def send(
        self,
        payload: NotificationPayload,
        **kw: Any,  # noqa: ANN401
    ) -> ToolEnvelope:  # type: ignore[type-arg]
        """Send via SMTP email without blocking the asyncio event loop."""
        ikey = kw.get("idempotency_key", f"em:{payload.thread_id}")
        msg = EmailMessage()
        msg["From"] = self._email_from
        msg["To"] = self._email_to
        msg["Subject"] = "Content Review Required"
        msg.set_content(payload.render_body())
        start = datetime.now(UTC)
        try:
            await asyncio.to_thread(self._send_smtp_sync, msg)
            latency = int((datetime.now(UTC) - start).total_seconds() * 1000)
            return _build_envelope(True, self.adapter_name, ikey, latency)
        except Exception as exc:
            return _build_envelope(False, self.adapter_name, ikey, 0, str(exc))


# ---------------------------------------------------------------------------
# ChannelRegistry — priority dispatch, round-robin, idempotency
# ---------------------------------------------------------------------------


class ChannelRegistry:
    """Priority-based channel registry with round-robin fallback.

    Dispatches to highest-priority available channel first. On 5xx
    failure, tries next channel. Tracks sent keys for BR-11 dedup.

    Args:
        channels: Ordered list of (name, Notifier) pairs.
    """

    def __init__(self, channels: list[tuple[str, Notifier]]) -> None:
        """Initialise with ordered channel list."""
        self._channels = channels
        self._sent_keys: set[str] = set()

    async def dispatch(
        self,
        payload: NotificationPayload,
        *,
        idempotency_key: str | None = None,
    ) -> ToolEnvelope:  # type: ignore[type-arg]
        """Dispatch notification through available channels (BR-11).

        Args:
            payload: Notification content.
            idempotency_key: Unique key for deduplication.

        Returns:
            ToolEnvelope from the successful channel, or last error.
        """
        if idempotency_key and idempotency_key in self._sent_keys:
            return _build_envelope(True, "registry", idempotency_key or "", 0)
        last_result: ToolEnvelope | None = None  # type: ignore[type-arg]
        for name, adapter in self._channels:
            try:
                result = await adapter.send(
                    payload,
                    idempotency_key=idempotency_key or "",
                )
            except Exception as exc:
                last_result = _build_envelope(
                    False,
                    name,
                    idempotency_key or "",
                    0,
                    str(exc),
                )
                continue
            if result.ok:
                if idempotency_key:
                    self._sent_keys.add(idempotency_key)
                return result
            last_result = result
        if last_result is not None:
            return last_result
        return _build_envelope(
            False,
            "registry",
            idempotency_key or "",
            0,
            "No channels registered",
            False,
        )

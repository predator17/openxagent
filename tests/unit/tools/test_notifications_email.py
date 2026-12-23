"""Unit tests for Notifier Protocol, NotificationPayload, adapters, and ChannelRegistry.

Covers:
    - NotificationPayload validation (X-only platform literal, escalation tier 0..3, body render).
    - Notifier Protocol runtime checkability.
    - Telegram, Discord, Slack, and Email (STARTTLS port 587, implicit SMTPS port 465,
      explicit use_starttls=False) adapters.
    - HMAC dev secret fallback warning in non-dev environments.
    - ChannelRegistry priority dispatch, 5xx fallback, email final fallback, and BR-11 idempotency.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch

import pydantic
import pytest

from openxagent.models.base import CostBreakdown
from openxagent.models.errors import ErrorEnvelope
from openxagent.models.tools import ToolEnvelope
from openxagent.tools.notifications import (
    ChannelRegistry,
    DiscordAdapter,
    EmailAdapter,
    NotificationPayload,
    NotificationReceipt,
    Notifier,
    SlackAdapter,
    TelegramAdapter,
    _get_hmac_secret,
)


def _cost() -> CostBreakdown:
    return CostBreakdown(llm_usd=0.0, total_usd=0.0)


def _envelope(ok: bool, **kw: Any) -> ToolEnvelope:  # type: ignore[type-arg]
    defaults: dict[str, Any] = {
        "ok": ok,
        "cost": _cost(),
        "latency_ms": 50,
        "idempotency_key": "test-key",
        "tool_name": "test-tool",
        "tool_version": "1.0",
    }
    if ok:
        defaults["value"] = NotificationReceipt(channel="test")
    else:
        defaults["error"] = ErrorEnvelope(
            code="notification.failed",
            message="send failed",
            severity="high",
            retryable=True,
            occurred_at=datetime.now(UTC),
        )
    defaults.update(kw)
    return ToolEnvelope(**defaults)


@pytest.fixture
def payload() -> NotificationPayload:
    return NotificationPayload(
        thread_id="t1",
        draft_summary="Test draft",
        critic_score=80.0,
        critic_target=85.0,
        safety_verdict="passed",
        platform="x",
        iteration_count="{}",
        approve_url="https://a.com",
        reject_url="https://r.com",
        feedback_url="https://f.com",
        draft_hash="sha256:abc",
    )


class TestNotificationPayload:
    """NotificationPayload StrictModel validation and X-only contract."""

    def test_payload_validates_with_all_required_fields(self) -> None:
        p = NotificationPayload(
            thread_id="thread-123",
            draft_summary="A great thread about AI",
            critic_score=85.0,
            critic_target=85.0,
            safety_verdict="passed",
            platform="x",
            iteration_count="{}",
            escalation_tier=0,
            approve_url="https://app.example.com/approve/abc",
            reject_url="https://app.example.com/reject/abc",
            feedback_url="https://app.example.com/feedback/abc",
            draft_hash="sha256:abc123",
        )
        assert p.thread_id == "thread-123"
        assert p.critic_score == 85.0
        assert p.platform == "x"
        assert p.escalation_tier == 0
        assert p.draft_hash == "sha256:abc123"

    def test_payload_rejects_missing_required_fields(self) -> None:
        with pytest.raises(pydantic.ValidationError, match="draft_summary"):
            NotificationPayload(thread_id="thread-123")  # type: ignore[call-arg]

    @pytest.mark.parametrize("bad_platform", ["wechat", "facebook"])
    def test_payload_rejects_non_x_platforms(self, bad_platform: str) -> None:
        with pytest.raises(pydantic.ValidationError, match="platform"):
            NotificationPayload(
                thread_id="t1",
                draft_summary="summary",
                critic_score=80.0,
                critic_target=85.0,
                safety_verdict="passed",
                platform=bad_platform,
                iteration_count="{}",
                approve_url="https://a.com",
                reject_url="https://r.com",
                feedback_url="https://f.com",
                draft_hash="sha256:abc",
            )

    def test_payload_rejects_invalid_escalation_tier(self) -> None:
        with pytest.raises(pydantic.ValidationError, match="escalation_tier"):
            NotificationPayload(
                thread_id="t1",
                draft_summary="summary",
                critic_score=80.0,
                critic_target=85.0,
                safety_verdict="passed",
                platform="x",
                iteration_count="{}",
                escalation_tier=5,
                approve_url="https://a.com",
                reject_url="https://r.com",
                feedback_url="https://f.com",
                draft_hash="sha256:abc",
            )

    def test_payload_notification_body_rendered(self) -> None:
        p = NotificationPayload(
            thread_id="t1",
            draft_summary="AI is transforming everything",
            critic_score=90.0,
            critic_target=85.0,
            safety_verdict="passed",
            platform="x",
            iteration_count="{}",
            escalation_tier=0,
            approve_url="https://a.com",
            reject_url="https://r.com",
            feedback_url="https://f.com",
            draft_hash="sha256:abc",
        )
        body = p.render_body()
        assert "X" in body
        assert "90.0" in body
        assert "passed" in body
        assert "AI is transforming everything" in body
        assert "Approve" in body
        assert "Reject" in body
        assert "Feedback" in body
        assert "sha256:abc" in body


class TestNotifierProtocol:
    """Notifier Protocol runtime checkability."""

    def test_notifier_protocol_is_runtime_checkable(self) -> None:
        class FakeNotifier:
            adapter_name: str = "fake"

            async def send(
                self,
                _payload: NotificationPayload,
                **_kwargs: Any,
            ) -> ToolEnvelope:  # type: ignore[type-arg]
                return _envelope(ok=True)

        assert isinstance(FakeNotifier(), Notifier)


class TestPushChannelAdapters:
    """Telegram, Discord, and Slack webhook adapters."""

    @pytest.mark.asyncio
    async def test_telegram_sends_payload(self, payload: NotificationPayload) -> None:
        mock_response = MagicMock(status_code=200)
        mock_response.json.return_value = {"ok": True}
        mock_client = AsyncMock()
        mock_client.post = AsyncMock(return_value=mock_response)
        mock_client.__aenter__ = AsyncMock(return_value=mock_client)
        mock_client.__aexit__ = AsyncMock(return_value=False)

        with patch("openxagent.tools.notifications.httpx.AsyncClient", return_value=mock_client):
            adapter = TelegramAdapter(
                bot_token="123456:ABC-DEF",  # noqa: S106
                chat_id="987654321",
            )
            result = await adapter.send(payload)

        assert result.ok is True
        mock_client.post.assert_called_once()
        call_args = mock_client.post.call_args
        url = call_args[0][0] if call_args[0] else call_args[1].get("url", "")
        assert "123456:ABC-DEF" in url
        assert "sendMessage" in url
        body = call_args[1].get("json", {})
        assert body.get("chat_id") == "987654321"
        assert body.get("parse_mode") in {"Markdown", "MarkdownV2"}

    @pytest.mark.asyncio
    async def test_discord_sends_embed(self, payload: NotificationPayload) -> None:
        mock_response = MagicMock(status_code=204)
        mock_client = AsyncMock()
        mock_client.post = AsyncMock(return_value=mock_response)
        mock_client.__aenter__ = AsyncMock(return_value=mock_client)
        mock_client.__aexit__ = AsyncMock(return_value=False)

        with patch("openxagent.tools.notifications.httpx.AsyncClient", return_value=mock_client):
            adapter = DiscordAdapter(webhook_url="https://discord.com/api/webhooks/test")
            result = await adapter.send(payload)

        assert result.ok is True
        mock_client.post.assert_called_once()
        body = mock_client.post.call_args[1].get("json", {})
        assert len(body.get("embeds", [])) >= 1

    @pytest.mark.asyncio
    async def test_slack_sends_blocks(self, payload: NotificationPayload) -> None:
        mock_response = MagicMock(status_code=200, text="ok")
        mock_client = AsyncMock()
        mock_client.post = AsyncMock(return_value=mock_response)
        mock_client.__aenter__ = AsyncMock(return_value=mock_client)
        mock_client.__aexit__ = AsyncMock(return_value=False)

        with patch("openxagent.tools.notifications.httpx.AsyncClient", return_value=mock_client):
            adapter = SlackAdapter(webhook_url="https://hooks.slack.com/services/test")
            result = await adapter.send(payload)

        assert result.ok is True
        mock_client.post.assert_called_once()
        body = mock_client.post.call_args[1].get("json", {})
        assert len(body.get("blocks", [])) >= 1


class TestEmailAdapterTLS:
    """Verify EmailAdapter SMTP_SSL on port 465, STARTTLS on 587, and use_starttls=False."""

    @pytest.mark.asyncio
    async def test_port_587_uses_starttls_and_headers(self, payload: NotificationPayload) -> None:
        mock_plain_ctx = MagicMock()
        mock_plain_cls = MagicMock(return_value=mock_plain_ctx)

        adapter = EmailAdapter(
            smtp_host="smtp.example.com",
            smtp_port=587,
            smtp_user="u",
            smtp_password="p",  # noqa: S106
            email_from="from@example.com",
            email_to="to@example.com",
        )
        with patch("openxagent.tools.notifications.smtplib.SMTP", mock_plain_cls):
            env = await adapter.send(payload)

        assert env.ok is True
        mock_plain_cls.assert_called_once()
        smtp_conn = mock_plain_ctx.__enter__.return_value
        smtp_conn.starttls.assert_called_once()
        starttls_ctx = smtp_conn.starttls.call_args.kwargs.get("context")
        import ssl

        assert isinstance(starttls_ctx, ssl.SSLContext)
        smtp_conn.send_message.assert_called_once()
        msg = smtp_conn.send_message.call_args[0][0]
        assert msg["From"] == "from@example.com"
        assert msg["To"] == "to@example.com"
        assert "Content Review" in str(msg["Subject"])

    @pytest.mark.asyncio
    async def test_port_465_uses_smtp_ssl_and_skips_starttls(
        self, payload: NotificationPayload
    ) -> None:
        """SMTPS port 465 uses implicit TLS via SMTP_SSL, succeeds, and never calls starttls."""
        mock_ssl_ctx = MagicMock()
        mock_ssl_cls = MagicMock(return_value=mock_ssl_ctx)
        mock_plain_cls = MagicMock()

        adapter = EmailAdapter(
            smtp_host="smtp.example.com",
            smtp_port=465,
            smtp_user="u",
            smtp_password="p",  # noqa: S106
            email_from="from@example.com",
            email_to="to@example.com",
        )
        with (
            patch("openxagent.tools.notifications.smtplib.SMTP_SSL", mock_ssl_cls),
            patch("openxagent.tools.notifications.smtplib.SMTP", mock_plain_cls),
        ):
            res = await adapter.send(payload)

        assert res.ok is True
        mock_ssl_cls.assert_called_once()
        import ssl

        assert isinstance(mock_ssl_cls.call_args.kwargs.get("context"), ssl.SSLContext)
        mock_plain_cls.assert_not_called()
        ssl_conn = mock_ssl_ctx.__enter__.return_value
        ssl_conn.starttls.assert_not_called()
        ssl_conn.send_message.assert_called_once()

    @pytest.mark.asyncio
    async def test_use_starttls_false_skips_starttls(self, payload: NotificationPayload) -> None:
        """Explicit use_starttls=False sends successfully without issuing STARTTLS."""
        mock_plain_ctx = MagicMock()
        mock_plain_cls = MagicMock(return_value=mock_plain_ctx)

        adapter = EmailAdapter(
            smtp_host="smtp.test.com",
            smtp_port=2525,
            smtp_user="u",
            smtp_password="p",  # noqa: S106
            email_from="from@test.com",
            email_to="to@test.com",
            use_starttls=False,
        )
        with patch("openxagent.tools.notifications.smtplib.SMTP", mock_plain_cls):
            res = await adapter.send(payload)

        assert res.ok is True
        smtp_conn = mock_plain_ctx.__enter__.return_value
        smtp_conn.starttls.assert_not_called()
        smtp_conn.send_message.assert_called_once()


class TestHmacSecretFallback:
    """Dev HMAC fallback generates an ephemeral random secret in dev and fails closed in prod."""

    def test_dev_fallback_returns_ephemeral_secret_in_dev(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.delenv("OPENXAGENT_HMAC_SECRET", raising=False)
        monkeypatch.setenv("OPENXAGENT_ENV", "dev")
        secret = _get_hmac_secret()
        assert len(secret) >= 64
        legacy_default = "dev-only-hmac-secret-change-in-prod"  # pragma: allowlist secret
        assert secret != legacy_default

    def test_missing_secret_fails_closed_in_production(
        self,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        monkeypatch.delenv("OPENXAGENT_HMAC_SECRET", raising=False)
        monkeypatch.setenv("OPENXAGENT_ENV", "production")
        with pytest.raises(RuntimeError, match="OPENXAGENT_HMAC_SECRET"):
            _get_hmac_secret()


class TestChannelRegistry:
    """ChannelRegistry priority dispatch, fallback, and BR-11 idempotency."""

    def _make_mock_adapter(self, name: str, ok: bool = True) -> Any:
        class MockAdapter:
            adapter_name: str = name
            call_count: int = 0

            async def send(self, _payload: NotificationPayload, **_kw: Any) -> ToolEnvelope:  # type: ignore[type-arg]
                self.call_count += 1
                if ok:
                    return _envelope(ok=True)
                return _envelope(
                    ok=False,
                    tool_name=name,
                    error=ErrorEnvelope(
                        code="notification.failed",
                        message="5xx error",
                        severity="high",
                        retryable=True,
                        occurred_at=datetime.now(UTC),
                    ),
                )

        return MockAdapter()

    @pytest.mark.asyncio
    async def test_registry_dispatches_to_highest_priority(
        self, payload: NotificationPayload
    ) -> None:
        telegram = self._make_mock_adapter("telegram")
        discord = self._make_mock_adapter("discord")
        registry = ChannelRegistry(channels=[("telegram", telegram), ("discord", discord)])

        result = await registry.dispatch(payload)
        assert result.ok is True
        assert telegram.call_count == 1
        assert discord.call_count == 0

    @pytest.mark.asyncio
    async def test_registry_round_robin_on_5xx(self, payload: NotificationPayload) -> None:
        telegram = self._make_mock_adapter("telegram", ok=False)
        discord = self._make_mock_adapter("discord", ok=True)
        registry = ChannelRegistry(channels=[("telegram", telegram), ("discord", discord)])

        result = await registry.dispatch(payload)
        assert result.ok is True
        assert telegram.call_count == 1
        assert discord.call_count == 1

    @pytest.mark.asyncio
    async def test_registry_fallback_to_email(self, payload: NotificationPayload) -> None:
        telegram = self._make_mock_adapter("telegram", ok=False)
        discord = self._make_mock_adapter("discord", ok=False)
        slack = self._make_mock_adapter("slack", ok=False)
        email = self._make_mock_adapter("email", ok=True)
        registry = ChannelRegistry(
            channels=[
                ("telegram", telegram),
                ("discord", discord),
                ("slack", slack),
                ("email", email),
            ]
        )

        result = await registry.dispatch(payload)
        assert result.ok is True
        assert telegram.call_count == 1
        assert discord.call_count == 1
        assert slack.call_count == 1
        assert email.call_count == 1

    @pytest.mark.asyncio
    async def test_same_idempotency_key_no_duplicate_send(
        self, payload: NotificationPayload
    ) -> None:
        adapter = self._make_mock_adapter("telegram")
        registry = ChannelRegistry(channels=[("telegram", adapter)])

        r1 = await registry.dispatch(payload, idempotency_key="thread-1:human:0")
        assert r1.ok is True
        assert adapter.call_count == 1

        r2 = await registry.dispatch(payload, idempotency_key="thread-1:human:0")
        assert r2.ok is True
        assert adapter.call_count == 1

        r3 = await registry.dispatch(payload, idempotency_key="thread-1:human:1")
        assert r3.ok is True
        assert adapter.call_count == 2

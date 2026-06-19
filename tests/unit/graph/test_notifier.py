"""Unit tests for Notifier Protocol, NotificationPayload, channel adapters, and ChannelRegistry.

References:
    - PRD US-04 (Human Checkpoint)
    - Doc #4 F-08 (Push Notification Channels)
    - Doc #7 §18 (Tool Protocol)
    - FR-08.1, FR-08.2, EC-08b, AC-08.4, BR-11
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from pred17ator.models.base import CostBreakdown
from pred17ator.models.errors import ErrorEnvelope
from pred17ator.models.tools import ToolEnvelope
from pred17ator.tools.notifications import NotificationPayload, NotificationReceipt

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _cost() -> CostBreakdown:
    """Return a minimal zero-cost CostBreakdown."""
    return CostBreakdown(llm_usd=0.0, total_usd=0.0)


def _envelope(ok: bool, **kw: Any) -> ToolEnvelope:  # type: ignore[type-arg]
    """Build a ToolEnvelope for test assertions."""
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
    """A valid NotificationPayload for adapter tests."""
    return NotificationPayload(
        thread_id="t1",
        draft_summary="Test draft",
        critic_score=80.0,
        critic_target=80.0,
        safety_verdict="passed",
        platform="medium",
        iteration_count="{}",
        approve_url="https://a.com",
        reject_url="https://r.com",
        feedback_url="https://f.com",
        draft_hash="sha256:abc",
    )


# ===================================================================
# Test 1: NotificationPayload validates required fields
# ===================================================================


class TestNotificationPayload:
    """Tests for NotificationPayload StrictModel validation."""

    def test_payload_validates_with_all_required_fields(self) -> None:
        """Test 1: NotificationPayload with all required fields passes."""
        from pred17ator.tools.notifications import NotificationPayload

        payload = NotificationPayload(
            thread_id="thread-123",
            draft_summary="A great article about AI",
            critic_score=85.0,
            critic_target=80.0,
            safety_verdict="passed",
            platform="medium",
            iteration_count="{}",
            escalation_tier=0,
            approve_url="https://app.example.com/approve/abc",
            reject_url="https://app.example.com/reject/abc",
            feedback_url="https://app.example.com/feedback/abc",
            draft_hash="sha256:abc123",
        )
        assert payload.thread_id == "thread-123"
        assert payload.critic_score == 85.0
        assert payload.platform == "medium"
        assert payload.escalation_tier == 0
        assert payload.draft_hash == "sha256:abc123"

    def test_payload_rejects_missing_required_fields(self) -> None:
        """Test 2: Missing required field raises ValidationError."""
        from pydantic import ValidationError

        from pred17ator.tools.notifications import NotificationPayload

        with pytest.raises(ValidationError, match="draft_summary"):
            NotificationPayload(  # type: ignore[call-arg]
                thread_id="thread-123",
                # Missing draft_summary, critic_score, etc.
            )

    def test_payload_rejects_invalid_platform(self) -> None:
        """Test: Invalid platform value raises ValidationError."""
        from pydantic import ValidationError

        from pred17ator.tools.notifications import NotificationPayload

        with pytest.raises(ValidationError, match="platform"):
            NotificationPayload(
                thread_id="t1",
                draft_summary="summary",
                critic_score=80.0,
                critic_target=80.0,
                safety_verdict="passed",
                platform="facebook",  # type: ignore[arg-type]
                iteration_count="{}",
                approve_url="https://a.com",
                reject_url="https://r.com",
                feedback_url="https://f.com",
                draft_hash="sha256:abc",
            )

    def test_payload_rejects_invalid_escalation_tier(self) -> None:
        """Test: escalation_tier outside 0-3 raises ValidationError."""
        from pydantic import ValidationError

        from pred17ator.tools.notifications import NotificationPayload

        with pytest.raises(ValidationError, match="escalation_tier"):
            NotificationPayload(
                thread_id="t1",
                draft_summary="summary",
                critic_score=80.0,
                critic_target=80.0,
                safety_verdict="passed",
                platform="medium",
                iteration_count="{}",
                escalation_tier=5,  # type: ignore[arg-type]
                approve_url="https://a.com",
                reject_url="https://r.com",
                feedback_url="https://f.com",
                draft_hash="sha256:abc",
            )

    def test_payload_notification_body_rendered(self) -> None:
        """Test 11: Payload includes all notification content."""
        from pred17ator.tools.notifications import NotificationPayload

        payload = NotificationPayload(
            thread_id="t1",
            draft_summary="AI is transforming everything",
            critic_score=90.0,
            critic_target=80.0,
            safety_verdict="passed",
            platform="medium",
            iteration_count="{}",
            escalation_tier=0,
            approve_url="https://a.com",
            reject_url="https://r.com",
            feedback_url="https://f.com",
            draft_hash="sha256:abc",
        )
        body = payload.render_body()
        # Must include key content (FR-08.2)
        assert "MEDIUM" in body
        assert "90.0" in body
        assert "passed" in body
        assert "AI is transforming everything" in body
        assert "Approve" in body
        assert "Reject" in body
        assert "Feedback" in body
        assert "sha256:abc" in body


# ===================================================================
# Test 3: Notifier Protocol interface
# ===================================================================


class TestNotifierProtocol:
    """Tests for the Notifier Protocol."""

    def test_notifier_protocol_is_runtime_checkable(self) -> None:
        """Test 3: A class implementing send() satisfies the Protocol."""
        from pred17ator.tools.notifications import Notifier

        class FakeNotifier:
            adapter_name: str = "fake"

            async def send(
                self,
                _payload: NotificationPayload,
                **_kwargs: Any,
            ) -> ToolEnvelope:  # type: ignore[type-arg]
                return _envelope(ok=True)

        fake = FakeNotifier()
        assert isinstance(fake, Notifier)  # type: ignore[unreachable]


# ===================================================================
# Test 4-7: Channel adapter unit tests
# ===================================================================


class TestTelegramAdapter:
    """Test 4: Telegram adapter sends via httpx POST."""

    @pytest.mark.asyncio
    async def test_sends_payload_to_telegram_api(self) -> None:
        """Telegram adapter POSTs to Bot API with chat_id + parse_mode."""
        from pred17ator.tools.notifications import (
            NotificationPayload,
            TelegramAdapter,
        )

        payload = NotificationPayload(
            thread_id="t1",
            draft_summary="Test draft",
            critic_score=80.0,
            critic_target=80.0,
            safety_verdict="passed",
            platform="medium",
            iteration_count="{}",
            approve_url="https://a.com",
            reject_url="https://r.com",
            feedback_url="https://f.com",
            draft_hash="sha256:abc",
        )

        mock_response = MagicMock()
        mock_response.status_code = 200
        mock_response.json.return_value = {"ok": True}

        # Create a mock that works as async context manager
        mock_client = AsyncMock()
        mock_client.post = AsyncMock(return_value=mock_response)
        mock_client.__aenter__ = AsyncMock(return_value=mock_client)
        mock_client.__aexit__ = AsyncMock(return_value=False)

        with patch(
            "pred17ator.tools.notifications.httpx.AsyncClient",
            return_value=mock_client,
        ):
            adapter = TelegramAdapter(
                bot_token="123456:ABC-DEF",  # noqa: S106
                chat_id="987654321",
            )
            result = await adapter.send(payload)

        assert result.ok
        mock_client.post.assert_called_once()
        call_args = mock_client.post.call_args
        url = call_args[0][0] if call_args[0] else call_args[1].get("url", "")
        assert "123456:ABC-DEF" in url
        assert "sendMessage" in url
        body = call_args[1].get("json", {})
        assert body.get("chat_id") == "987654321"
        assert body.get("parse_mode") in {"Markdown", "MarkdownV2"}


class TestDiscordAdapter:
    """Test 5: Discord adapter sends via httpx POST."""

    @pytest.mark.asyncio
    async def test_sends_payload_to_discord_webhook(self) -> None:
        """Discord adapter POSTs embed format to webhook URL."""
        from pred17ator.tools.notifications import (
            DiscordAdapter,
            NotificationPayload,
        )

        payload = NotificationPayload(
            thread_id="t1",
            draft_summary="Test draft",
            critic_score=80.0,
            critic_target=80.0,
            safety_verdict="passed",
            platform="medium",
            iteration_count="{}",
            approve_url="https://a.com",
            reject_url="https://r.com",
            feedback_url="https://f.com",
            draft_hash="sha256:abc",
        )

        mock_response = MagicMock()
        mock_response.status_code = 204

        mock_client = AsyncMock()
        mock_client.post = AsyncMock(return_value=mock_response)
        mock_client.__aenter__ = AsyncMock(return_value=mock_client)
        mock_client.__aexit__ = AsyncMock(return_value=False)

        with patch(
            "pred17ator.tools.notifications.httpx.AsyncClient",
            return_value=mock_client,
        ):
            adapter = DiscordAdapter(webhook_url="https://discord.com/api/webhooks/test")
            result = await adapter.send(payload)

        assert result.ok
        mock_client.post.assert_called_once()
        body = mock_client.post.call_args[1].get("json", {})
        assert "embeds" in body
        assert len(body["embeds"]) >= 1


class TestSlackAdapter:
    """Test 6: Slack adapter sends via httpx POST."""

    @pytest.mark.asyncio
    async def test_sends_payload_to_slack_webhook(self) -> None:
        """Slack adapter POSTs block format to webhook URL."""
        from pred17ator.tools.notifications import (
            NotificationPayload,
            SlackAdapter,
        )

        payload = NotificationPayload(
            thread_id="t1",
            draft_summary="Test draft",
            critic_score=80.0,
            critic_target=80.0,
            safety_verdict="passed",
            platform="medium",
            iteration_count="{}",
            approve_url="https://a.com",
            reject_url="https://r.com",
            feedback_url="https://f.com",
            draft_hash="sha256:abc",
        )

        mock_response = MagicMock()
        mock_response.status_code = 200
        mock_response.text = "ok"

        mock_client = AsyncMock()
        mock_client.post = AsyncMock(return_value=mock_response)
        mock_client.__aenter__ = AsyncMock(return_value=mock_client)
        mock_client.__aexit__ = AsyncMock(return_value=False)

        with patch(
            "pred17ator.tools.notifications.httpx.AsyncClient",
            return_value=mock_client,
        ):
            adapter = SlackAdapter(webhook_url="https://hooks.slack.com/services/test")
            result = await adapter.send(payload)

        assert result.ok
        mock_client.post.assert_called_once()
        body = mock_client.post.call_args[1].get("json", {})
        assert "blocks" in body
        assert len(body["blocks"]) >= 1


class TestEmailAdapter:
    """Test 7: Email adapter sends via smtplib SMTP."""

    @pytest.mark.asyncio
    async def test_sends_payload_via_smtp(self) -> None:
        """Email adapter sends via SMTP with correct headers."""
        from pred17ator.tools.notifications import EmailAdapter, NotificationPayload

        payload = NotificationPayload(
            thread_id="t1",
            draft_summary="Test draft",
            critic_score=80.0,
            critic_target=80.0,
            safety_verdict="passed",
            platform="medium",
            iteration_count="{}",
            approve_url="https://a.com",
            reject_url="https://r.com",
            feedback_url="https://f.com",
            draft_hash="sha256:abc",
        )

        with patch("pred17ator.tools.notifications.smtplib.SMTP") as mock_smtp_cls:
            mock_smtp = MagicMock()
            mock_smtp.__enter__ = MagicMock(return_value=mock_smtp)
            mock_smtp.__exit__ = MagicMock(return_value=False)
            mock_smtp_cls.return_value = mock_smtp

            adapter = EmailAdapter(
                smtp_host="smtp.test.com",
                smtp_port=587,
                smtp_user="user@test.com",
                smtp_password="pass",  # noqa: S106  # pragma: allowlist secret
                email_from="from@test.com",
                email_to="to@test.com",
            )
            result = await adapter.send(payload)

        assert result.ok
        mock_smtp.send_message.assert_called_once()
        msg = mock_smtp.send_message.call_args[0][0]
        assert msg["From"] == "from@test.com"
        assert msg["To"] == "to@test.com"
        assert "Content Review" in str(msg["Subject"])

    @pytest.mark.asyncio
    async def test_port_465_skips_starttls(self, payload: NotificationPayload) -> None:
        """P2-12: SMTPS port 465 (implicit TLS) must NOT issue STARTTLS."""
        from pred17ator.tools.notifications import EmailAdapter

        with patch("pred17ator.tools.notifications.smtplib.SMTP") as mock_smtp_cls:
            mock_smtp = MagicMock()
            mock_smtp.__enter__ = MagicMock(return_value=mock_smtp)
            mock_smtp.__exit__ = MagicMock(return_value=False)
            mock_smtp_cls.return_value = mock_smtp

            adapter = EmailAdapter(
                smtp_host="smtp.test.com",
                smtp_port=465,
                smtp_user="user@test.com",
                smtp_password="pass",  # noqa: S106  # pragma: allowlist secret
                email_from="from@test.com",
                email_to="to@test.com",
            )
            await adapter.send(payload)

        # starttls must NOT be called on the implicit-TLS port.
        mock_smtp.starttls.assert_not_called()

    @pytest.mark.asyncio
    async def test_use_starttls_false_skips_starttls(self, payload: NotificationPayload) -> None:
        """P2-12: explicit use_starttls=False disables STARTTLS on any port."""
        from pred17ator.tools.notifications import EmailAdapter

        with patch("pred17ator.tools.notifications.smtplib.SMTP") as mock_smtp_cls:
            mock_smtp = MagicMock()
            mock_smtp.__enter__ = MagicMock(return_value=mock_smtp)
            mock_smtp.__exit__ = MagicMock(return_value=False)
            mock_smtp_cls.return_value = mock_smtp

            adapter = EmailAdapter(
                smtp_host="smtp.test.com",
                smtp_port=2525,
                smtp_user="u",
                smtp_password="p",  # noqa: S106
                email_from="from@test.com",
                email_to="to@test.com",
                use_starttls=False,
            )
            await adapter.send(payload)

        mock_smtp.starttls.assert_not_called()


class TestHmacSecretFallback:
    """P2-14: the dev HMAC fallback must be loud outside dev/test/ci."""

    def test_dev_fallback_warns_in_dev(self, monkeypatch) -> None:
        from pred17ator.tools.notifications import _get_hmac_secret

        monkeypatch.delenv("PRED17_HMAC_SECRET", raising=False)
        monkeypatch.setenv("PRED17_ENV", "dev")
        # Must not raise; returns the dev secret.
        assert _get_hmac_secret()

    def test_dev_fallback_loud_in_production(self, monkeypatch, capsys) -> None:
        """Using the dev secret in a non-dev env emits an error log (AC-08.5)."""
        from pred17ator.tools.notifications import _get_hmac_secret

        monkeypatch.delenv("PRED17_HMAC_SECRET", raising=False)
        monkeypatch.setenv("PRED17_ENV", "production")
        _get_hmac_secret()
        # structlog renders to stderr/stdout; assert the loud event fired.
        captured = capsys.readouterr()
        combined = captured.out + captured.err
        assert "hmac_dev_secret_used_in_non_dev" in combined


# ===================================================================
# Test 8-10: ChannelRegistry
# ===================================================================


class TestChannelRegistry:
    """Tests for ChannelRegistry priority dispatch and fallback."""

    def _make_mock_adapter(self, name: str, ok: bool = True) -> Any:
        """Create a mock adapter (consolidated, used by all subclasses)."""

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
    async def test_registry_dispatches_to_highest_priority(self) -> None:
        """Test 8: Registry dispatches to highest-priority channel."""
        from pred17ator.tools.notifications import ChannelRegistry, NotificationPayload

        telegram = self._make_mock_adapter("telegram")
        discord = self._make_mock_adapter("discord")

        registry = ChannelRegistry(channels=[("telegram", telegram), ("discord", discord)])

        payload = NotificationPayload(
            thread_id="t1",
            draft_summary="s",
            critic_score=80.0,
            critic_target=80.0,
            safety_verdict="passed",
            platform="medium",
            iteration_count="{}",
            approve_url="https://a.com",
            reject_url="https://r.com",
            feedback_url="https://f.com",
            draft_hash="sha256:abc",
        )

        result = await registry.dispatch(payload)
        assert result.ok
        assert telegram.call_count == 1
        assert discord.call_count == 0

    @pytest.mark.asyncio
    async def test_registry_round_robin_on_5xx(self) -> None:
        """Test 9: On 500 from primary, registry tries next channel."""
        from pred17ator.tools.notifications import ChannelRegistry, NotificationPayload

        telegram = self._make_mock_adapter("telegram", ok=False)
        discord = self._make_mock_adapter("discord", ok=True)

        registry = ChannelRegistry(channels=[("telegram", telegram), ("discord", discord)])

        payload = NotificationPayload(
            thread_id="t1",
            draft_summary="s",
            critic_score=80.0,
            critic_target=80.0,
            safety_verdict="passed",
            platform="medium",
            iteration_count="{}",
            approve_url="https://a.com",
            reject_url="https://r.com",
            feedback_url="https://f.com",
            draft_hash="sha256:abc",
        )

        result = await registry.dispatch(payload)
        assert result.ok
        assert telegram.call_count == 1
        assert discord.call_count == 1

    @pytest.mark.asyncio
    async def test_registry_fallback_to_email(self) -> None:
        """Test 10: All push channels fail, email is final fallback."""
        from pred17ator.tools.notifications import ChannelRegistry, NotificationPayload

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

        payload = NotificationPayload(
            thread_id="t1",
            draft_summary="s",
            critic_score=80.0,
            critic_target=80.0,
            safety_verdict="passed",
            platform="medium",
            iteration_count="{}",
            approve_url="https://a.com",
            reject_url="https://r.com",
            feedback_url="https://f.com",
            draft_hash="sha256:abc",
        )

        result = await registry.dispatch(payload)
        assert result.ok
        assert email.call_count == 1
        # All push channels tried
        assert telegram.call_count == 1
        assert discord.call_count == 1
        assert slack.call_count == 1


# ===================================================================
# Test 12: Notification idempotency
# ===================================================================


class TestNotificationIdempotency(TestChannelRegistry):
    """Tests for BR-11 idempotency on notification dispatch.

    Inherits _make_mock_adapter from TestChannelRegistry (I-02 fix).
    """

    @pytest.mark.asyncio
    async def test_same_idempotency_key_no_duplicate_send(self) -> None:
        """Test 12: Same idempotency_key does not trigger duplicate send."""
        from pred17ator.tools.notifications import ChannelRegistry, NotificationPayload

        adapter = self._make_mock_adapter("telegram")

        # The registry should track sent keys and skip duplicates
        registry = ChannelRegistry(
            channels=[("telegram", adapter)],
        )

        payload = NotificationPayload(
            thread_id="t1",
            draft_summary="s",
            critic_score=80.0,
            critic_target=80.0,
            safety_verdict="passed",
            platform="medium",
            iteration_count="{}",
            approve_url="https://a.com",
            reject_url="https://r.com",
            feedback_url="https://f.com",
            draft_hash="sha256:abc",
        )

        # First dispatch
        result1 = await registry.dispatch(payload, idempotency_key="thread-1:human:0")
        assert result1.ok
        assert adapter.call_count == 1

        # Second dispatch with same key — should be skipped
        result2 = await registry.dispatch(payload, idempotency_key="thread-1:human:0")
        assert result2.ok  # Still ok (cached/no-op)
        assert adapter.call_count == 1  # NOT incremented

        # Third dispatch with different key — should be sent
        result3 = await registry.dispatch(payload, idempotency_key="thread-1:human:1")
        assert result3.ok
        assert adapter.call_count == 2

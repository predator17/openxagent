"""Unit tests for notifications EmailAdapter TLS/async and X-only payload."""

from __future__ import annotations

from unittest.mock import MagicMock, patch

import pydantic
import pytest

from pred17ator.tools.notifications import EmailAdapter, NotificationPayload


def _make_payload() -> NotificationPayload:
    return NotificationPayload(
        thread_id="t-1",
        draft_summary="X thread summary",
        critic_score=88.0,
        critic_target=85.0,
        safety_verdict="approve",
        platform="x",
        iteration_count="1/3",
        approve_url="https://example.com/approve",
        reject_url="https://example.com/reject",
        feedback_url="https://example.com/feedback",
        draft_hash="abc123",
    )


class TestNotificationXOnlyAndEmailTLS:
    """Verify X-only platform literal and SMTP_SSL on port 465 vs STARTTLS on 587."""

    def test_legacy_platforms_rejected(self) -> None:
        with pytest.raises(pydantic.ValidationError):
            NotificationPayload(
                thread_id="t-1",
                draft_summary="s",
                critic_score=80.0,
                critic_target=80.0,
                safety_verdict="approve",
                platform="wechat",
                iteration_count="1/3",
                approve_url="https://a",
                reject_url="https://r",
                feedback_url="https://f",
                draft_hash="h",
            )

    @pytest.mark.asyncio
    async def test_email_port_465_uses_smtp_ssl_not_plaintext(self) -> None:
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
            patch("pred17ator.tools.notifications.smtplib.SMTP_SSL", mock_ssl_cls),
            patch("pred17ator.tools.notifications.smtplib.SMTP", mock_plain_cls),
        ):
            env = await adapter.send(_make_payload())

        assert env.ok is True
        mock_ssl_cls.assert_called_once()
        mock_plain_cls.assert_not_called()
        mock_ssl_ctx.__enter__.return_value.send_message.assert_called_once()

    @pytest.mark.asyncio
    async def test_email_port_587_uses_starttls(self) -> None:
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
        with patch("pred17ator.tools.notifications.smtplib.SMTP", mock_plain_cls):
            env = await adapter.send(_make_payload())

        assert env.ok is True
        mock_plain_cls.assert_called_once()
        mock_plain_ctx.__enter__.return_value.starttls.assert_called_once()
        mock_plain_ctx.__enter__.return_value.send_message.assert_called_once()

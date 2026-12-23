"""Unit tests for PII redaction — PIIScrubber and NullScrubber.

Tests verify AT-093: email/phone/API key/IP/CC redaction, no-op scrubber,
redaction tokens match Doc #12 §13.1, and scrubber failure raises TypeError.

References:
    - Doc #12 §13.1 (PII taxonomy with exact regex and redaction tokens)
    - Doc #12 §18.1 (Observability Privacy — pre-export redaction)
    - Doc #9 §8 (AT-093: PII redaction before trace export)
"""

from __future__ import annotations

import pytest

# ---------------------------------------------------------------------------
# Import guard — all tests should fail on import at RED phase
# ---------------------------------------------------------------------------
from pred17ator.observability.redaction import (
    NullScrubber,
    PIIScrubber,
)

# ===========================================================================
# PIIScrubber tests
# ===========================================================================


class TestPIIScrubberEmail:
    """Email redaction — Doc #12 §13.1 token: ``[REDACTED:EMAIL]``."""

    def test_simple_email(self) -> None:
        scrubber = PIIScrubber()
        result = scrubber.scrub("Contact user@example.com for details")
        assert "[REDACTED:EMAIL]" in result
        assert "user@example.com" not in result

    def test_email_with_dots_and_plus(self) -> None:
        scrubber = PIIScrubber()
        result = scrubber.scrub("Email: first.last+tag@sub.domain.co.uk")
        assert "[REDACTED:EMAIL]" in result

    def test_multiple_emails(self) -> None:
        scrubber = PIIScrubber()
        text = "Cc: a@b.com and x@y.org"
        result = scrubber.scrub(text)
        assert result.count("[REDACTED:EMAIL]") >= 2


class TestPIIScrubberPhone:
    """Phone redaction — US, CN, intl formats. Token: ``[REDACTED:PHONE]``."""

    def test_us_phone(self) -> None:
        scrubber = PIIScrubber()
        result = scrubber.scrub("Call +1-555-123-4567 now")
        assert "[REDACTED:PHONE]" in result
        assert "555-123-4567" not in result

    def test_cn_phone(self) -> None:
        scrubber = PIIScrubber()
        result = scrubber.scrub("CN: +86 138 0013 8000")
        assert "[REDACTED:PHONE]" in result

    def test_intl_phone(self) -> None:
        scrubber = PIIScrubber()
        result = scrubber.scrub("UK: +44 20 7946 0958")
        assert "[REDACTED:PHONE]" in result


class TestPIIScrubberAPIKey:
    """API key redaction — sk-/key-/api-key patterns. Token: ``[REDACTED:API_KEY]``."""

    def test_sk_prefix(self) -> None:
        scrubber = PIIScrubber()
        result = scrubber.scrub("key=sk-abc123def456")
        assert "[REDACTED:API_KEY]" in result
        assert "sk-abc123" not in result

    def test_api_key_prefix(self) -> None:
        scrubber = PIIScrubber()
        result = scrubber.scrub("Authorization: api-key-xyz789")
        assert "[REDACTED:API_KEY]" in result


class TestPIIScrubberIP:
    """IP redaction — v4, v6 loopback, v6 full. Token: ``[REDACTED:IP]``."""

    def test_ipv4(self) -> None:
        scrubber = PIIScrubber()
        result = scrubber.scrub("Server at 192.168.1.1 responded")
        assert "[REDACTED:IP]" in result
        assert "192.168.1.1" not in result

    def test_ipv6_loopback(self) -> None:
        scrubber = PIIScrubber()
        result = scrubber.scrub("Localhost ::1 is up")
        assert "[REDACTED:IP]" in result

    def test_ipv6_full(self) -> None:
        scrubber = PIIScrubber()
        result = scrubber.scrub("Address 2001:db8::1 is valid")
        assert "[REDACTED:IP]" in result

    def test_double_colon_code_tokens_not_corrupted(self) -> None:
        """Regression: C++ / pytest :: syntax must NEVER be redacted as IPv6."""
        scrubber = PIIScrubber()
        for snippet in (
            "std::vector<int> values;",
            "tests/test_app.py::TestSuite::test_ok",
            "namespace a::b::c",
            "bare :: separator",
        ):
            assert scrubber.scrub(snippet) == snippet


class TestPIIScrubberMAC:
    """MAC address redaction — hex octets. Token: ``[REDACTED:IP]``.

    Doc #12 §13.1 lists "IP / MAC" as a single row with token
    ``[REDACTED:IP]``.
    """

    def test_standard_mac(self) -> None:
        scrubber = PIIScrubber()
        result = scrubber.scrub("Device 00:1A:2B:3C:4D:5E online")
        assert "[REDACTED:IP]" in result
        assert "00:1A:2B:3C:4D:5E" not in result

    def test_lowercase_mac(self) -> None:
        scrubber = PIIScrubber()
        result = scrubber.scrub("MAC aa:bb:cc:dd:ee:ff detected")
        assert "[REDACTED:IP]" in result
        assert "aa:bb:cc:dd:ee:ff" not in result

    def test_mac_in_context(self) -> None:
        scrubber = PIIScrubber()
        result = scrubber.scrub("arp: 192.168.1.1 -> 00:1A:2B:3C:4D:5E")
        assert "[REDACTED:IP]" in result
        assert "00:1A:2B:3C:4D:5E" not in result


class TestPIIScrubberCreditCard:
    """Credit card redaction with Luhn validation. Token: ``[REDACTED:CC]``."""

    def test_luhn_valid_visa(self) -> None:
        """4111 1111 1111 1111 is Luhn-valid (standard test number)."""
        scrubber = PIIScrubber()
        result = scrubber.scrub("Card: 4111111111111111")
        assert "[REDACTED:CC]" in result
        assert "4111111111111111" not in result

    def test_luhn_invalid_not_redacted(self) -> None:
        """A non-Luhn number should NOT be redacted as CC."""
        scrubber = PIIScrubber()
        result = scrubber.scrub("Number: 1234567890123456")
        assert "[REDACTED:CC]" not in result


class TestPIIScrubberCombined:
    """Combined PII in a single string — all types scrubbed."""

    def test_multiple_pii_types(self) -> None:
        scrubber = PIIScrubber()
        text = "User alice@evil.com called +1-555-123-4567 from 10.0.0.1 using key sk-deadbeef"
        result = scrubber.scrub(text)
        assert "[REDACTED:EMAIL]" in result
        assert "[REDACTED:PHONE]" in result
        assert "[REDACTED:IP]" in result
        assert "[REDACTED:API_KEY]" in result

    def test_no_false_positives_on_clean_text(self) -> None:
        scrubber = PIIScrubber()
        text = "The quick brown fox jumps over the lazy dog."
        result = scrubber.scrub(text)
        assert result == text

    def test_iso_timestamps_and_grouped_numbers_not_redacted_as_phone(self) -> None:
        """Wave 2B: ISO timestamps and space-grouped integers must never trigger phone PII."""
        scrubber = PIIScrubber()
        samples = [
            "Released on 2026-12-23 14:30:00 UTC with 10 000 000 tokens.",
            "Timestamp 2026-12-23T14:30:00Z processed 1 250 000 requests.",
            "Model checkpoint 2026/12/23 09:15 achieved 99.4% accuracy.",
        ]
        for text in samples:
            result = scrubber.scrub(text)
            assert "[REDACTED:PHONE]" not in result
            assert result == text

    def test_loopback_unspecified_and_invalid_octets_not_redacted(self) -> None:
        """Wave 2B: 127.0.0.1, 0.0.0.0, and invalid >255 quads are never redacted."""
        scrubber = PIIScrubber()
        text = "Bind uvicorn to 127.0.0.1:8000 or 0.0.0.0; version 999.999.999.999."
        result = scrubber.scrub(text)
        assert "[REDACTED:IP]" not in result
        assert "127.0.0.1" in result
        assert "0.0.0.0" in result  # noqa: S104

    def test_exempt_private_ips_preserves_rfc1918_but_redacts_public_ip(self) -> None:
        """Wave 2B: PIIScrubber(exempt_private_ips=True) spares RFC1918 while redacting public."""
        scrubber = PIIScrubber(exempt_private_ips=True)
        text = "Local 192.168.1.42 and 10.0.0.5 connect to public 8.8.8.8."
        result = scrubber.scrub(text)
        assert "192.168.1.42" in result
        assert "10.0.0.5" in result
        assert "8.8.8.8" not in result
        assert "[REDACTED:IP]" in result

    def test_safety_agent_scan_pii_does_not_block_localhost_or_iso_timestamp(self) -> None:
        """Wave 2B: SafetyAgent._scan_pii allows technical posts with localhost/RFC1918/ISO."""
        from pred17ator.agents.safety import SafetyAgent

        technical_post = (
            "Shipped at 2026-12-23 14:30 UTC: run FastAPI on 127.0.0.1:8000 "
            "or LAN 192.168.1.10 handling 10 000 000 events/day."
        )
        assert SafetyAgent._scan_pii(technical_post) == []

        leaky_post = "Email alice@example.com or SSH to 8.8.8.8"
        flags = SafetyAgent._scan_pii(leaky_post)
        assert len(flags) == 1
        assert "[REDACTED:EMAIL]" in flags[0].source_text_snippet
        assert "[REDACTED:IP]" in flags[0].source_text_snippet


class TestPIIScrubberEdgeCases:
    """Edge cases — None input, empty string, redaction token format."""

    def test_none_input_raises_type_error(self) -> None:
        scrubber = PIIScrubber()
        with pytest.raises(TypeError, match="requires a str"):
            scrubber.scrub(None)  # type: ignore[arg-type]

    def test_empty_string_returns_empty(self) -> None:
        scrubber = PIIScrubber()
        result = scrubber.scrub("")
        assert result == ""


# ===========================================================================
# NullScrubber tests
# ===========================================================================


class TestNullScrubber:
    """NullScrubber returns text unchanged (no-op fallback)."""

    def test_returns_text_unchanged(self) -> None:
        scrubber = NullScrubber()
        text = "alice@evil.com sk-secret 192.168.0.1"
        result = scrubber.scrub(text)
        assert result == text

    def test_scrub_is_identity(self) -> None:
        scrubber = NullScrubber()
        assert scrubber.scrub("anything") == "anything"

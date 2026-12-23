"""Unit tests for CitationLedger -- tracking, verification, coverage.

Validates:
- TestCitationLedger: tracking, unverified marking, 100% coverage,
  paywalled tag, internal status tracking

References:
    - Doc #7 ss13 (Citation schema)
    - Doc #8 ss13.4 (unverified claim convention)
    - TASK-018 ss2.7 Decision 3 (confidence=0.0 convention)
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from openxagent.agents._citation_ledger import CitationLedger
from openxagent.models.base import Citation
from openxagent.models.research import ResearchClaim

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

_DT = datetime(2026, 5, 15, 12, 0, tzinfo=UTC)


def _citation(**kw: Any) -> Citation:
    """Build a valid Citation with sensible defaults."""
    defaults: dict[str, Any] = {
        "url": "https://example.com/research/ai",
        "title": "AI research",
        "accessed_at": _DT,
        "snippet": "Advances in AI",
        "source_type": "web",
    }
    defaults.update(kw)
    return Citation(**defaults)


def _claim(**kw: Any) -> ResearchClaim:
    """Build a valid ResearchClaim with sensible defaults."""
    defaults: dict[str, Any] = {
        "claim": "AI agents can automate workflows",
        "citations": [_citation()],
        "confidence": 0.85,
    }
    defaults.update(kw)
    return ResearchClaim(**defaults)


# ---------------------------------------------------------------------------
# TestCitationLedger (5 tests)
# ---------------------------------------------------------------------------


class TestCitationLedger:
    """Verify CitationLedger tracks and verifies citations."""

    def test_track_citations(self) -> None:
        """CitationLedger tracks all citations from claims."""
        c1 = _citation(url="https://a.com")
        c2 = _citation(url="https://b.com")
        c3 = _citation(url="https://c.com")
        claims = [
            _claim(claim="A", citations=[c1, c2]),
            _claim(claim="B", citations=[c3]),
        ]
        ledger = CitationLedger()
        ledger.track(claims)
        assert len(ledger.entries) == 3

    def test_mark_unverified(self) -> None:
        """mark_unverified sets claim confidence to 0.0."""
        c1 = _citation(url="https://a.com")
        claim = _claim(claim="Test", citations=[c1], confidence=0.85)
        ledger = CitationLedger()
        ledger.track([claim])
        ledger.mark_unverified("https://a.com")
        # After marking unverified, the entry should reflect it
        entry = ledger.entries.get("https://a.com")
        assert entry is not None
        assert entry.verified is False

    def test_coverage_is_100_percent_when_all_verified(self) -> None:
        """coverage_percent returns 100.0 when all citations verified."""
        c1 = _citation(url="https://a.com")
        c2 = _citation(url="https://b.com")
        claim = _claim(citations=[c1, c2])
        ledger = CitationLedger()
        ledger.track([claim])
        # By default, entries start as verified=True
        assert ledger.coverage_percent() == 100.0

    def test_coverage_decreases_when_unverified(self) -> None:
        """coverage_percent decreases when citations are unverified."""
        c1 = _citation(url="https://a.com")
        c2 = _citation(url="https://b.com")
        claim = _claim(citations=[c1, c2])
        ledger = CitationLedger()
        ledger.track([claim])
        ledger.mark_unverified("https://a.com")
        assert ledger.coverage_percent() == 50.0

    def test_paywalled_tag(self) -> None:
        """Citations can be tagged as paywalled in the ledger."""
        c1 = _citation(url="https://paywalled.com/article")
        claim = _claim(citations=[c1])
        ledger = CitationLedger()
        ledger.track([claim])
        ledger.mark_paywalled("https://paywalled.com/article")
        entry = ledger.entries.get("https://paywalled.com/article")
        assert entry is not None
        assert entry.paywalled is True
        # Paywalled entries are still counted as verified
        assert ledger.coverage_percent() == 100.0

    def test_placeholder_example_com_flagged_unverified(self) -> None:
        """Honest CitationLedger flags example.com placeholder URLs as unverified."""
        c1 = _citation(url="https://example.com/fake")
        c2 = _citation(url="https://x.com/real/status/123")
        claim = _claim(citations=[c1, c2])
        ledger = CitationLedger()
        ledger.track([claim])
        assert ledger.entries["https://example.com/fake"].verified is False
        assert ledger.entries["https://x.com/real/status/123"].verified is True
        assert ledger.coverage_percent() == 50.0

"""CitationLedger -- tracks citation verification status honestly.

Flags placeholder or non-URL citations (e.g., ``example.com``) as unverified
instead of blindly defaulting everything to 100% verified.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from pred17ator.models.research import ResearchClaim

_UNVERIFIED_MARKERS: tuple[str, ...] = (
    "example.com",
    "example.org",
    "placeholder",
    "localhost",
)


def _is_plausible_source_url(url: str) -> bool:
    """Return True only when *url* looks like a real external/memory source."""
    cleaned = url.strip().lower()
    if not cleaned:
        return False
    if any(marker in cleaned for marker in _UNVERIFIED_MARKERS):
        return False
    return cleaned.startswith(("http://", "https://", "memory://"))


@dataclass
class _LedgerEntry:
    """Internal tracking for a single citation URL."""

    verified: bool = False
    paywalled: bool = False
    claim_text: str = ""


class CitationLedger:
    """Track citation coverage and verification status."""

    def __init__(self) -> None:
        """Initialise with empty entries."""
        self.entries: dict[str, _LedgerEntry] = {}

    def track(self, claims: list[ResearchClaim]) -> None:
        """Register all citations from a list of claims."""
        for claim in claims:
            for citation in claim.citations:
                if citation.url not in self.entries:
                    self.entries[citation.url] = _LedgerEntry(
                        verified=_is_plausible_source_url(citation.url),
                        claim_text=claim.claim,
                    )

    def mark_unverified(self, url: str) -> None:
        """Mark a citation as unverified (e.g., 404)."""
        if url in self.entries:
            self.entries[url] = _LedgerEntry(
                verified=False,
                claim_text=self.entries[url].claim_text,
            )

    def mark_paywalled(self, url: str) -> None:
        """Mark a citation as paywalled (still counts as verified)."""
        if url in self.entries:
            self.entries[url] = _LedgerEntry(
                verified=True,
                paywalled=True,
                claim_text=self.entries[url].claim_text,
            )

    def coverage_percent(self) -> float:
        """Return percentage of citations that are verified."""
        if not self.entries:
            return 0.0
        verified = sum(1 for e in self.entries.values() if e.verified)
        return (verified / len(self.entries)) * 100.0

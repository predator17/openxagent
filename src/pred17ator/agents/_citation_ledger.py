"""CitationLedger -- tracks citation verification status.

Used by the Researcher to ensure every claim has at least one
verifiable citation. Unverified claims get ``confidence=0.0``
per TASK-018 ss2.7 Decision 3.

References:
    - Doc #7 ss13 (Citation schema)
    - Doc #8 ss13.4 (unverified claim convention)
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from pred17ator.models.research import ResearchClaim


@dataclass
class _LedgerEntry:
    """Internal tracking for a single citation URL."""

    verified: bool = True
    paywalled: bool = False
    claim_text: str = ""


class CitationLedger:
    """Track citation coverage and verification status.

    Used internally by the Researcher to ensure every claim has at
    least one verifiable citation. Unverified claims get
    ``confidence=0.0`` per TASK-018 ss2.7 Decision 3.

    Attributes:
        entries: Mapping of citation URL to _LedgerEntry.
    """

    def __init__(self) -> None:
        """Initialise with empty entries."""
        self.entries: dict[str, _LedgerEntry] = {}

    def track(self, claims: list[ResearchClaim]) -> None:
        """Register all citations from a list of claims."""
        for claim in claims:
            for citation in claim.citations:
                if citation.url not in self.entries:
                    self.entries[citation.url] = _LedgerEntry(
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
            return 100.0
        verified = sum(1 for e in self.entries.values() if e.verified)
        return (verified / len(self.entries)) * 100.0

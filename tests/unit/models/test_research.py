"""Tests for ResearchClaim and ResearchBrief.

References:
    - Doc #7 §13 (ResearchClaim, ResearchBrief)
"""

from __future__ import annotations

from datetime import UTC, datetime
from uuid import UUID, uuid4

from pydantic import ValidationError
import pytest

from openxagent.models.base import Citation, CostBreakdown, TraceMetadata
from openxagent.models.research import (
    ResearchBrief,
    ResearchClaim,
)

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _utc_now() -> datetime:
    return datetime.now(UTC)


def _citation() -> Citation:
    return Citation(
        url="https://example.com",
        title="Source",
        accessed_at=_utc_now(),
        snippet="A snippet",
        source_type="web",
    )


def _claim(
    text: str = "AI adoption has doubled",
    confidence: float = 0.85,
) -> ResearchClaim:
    return ResearchClaim(
        claim=text,
        confidence=confidence,
        citations=[_citation()],
    )


def _trace() -> TraceMetadata:
    return TraceMetadata(
        run_id=UUID("00000000-0000-0000-0000-000000000001"),
        node_name="researcher",
        iteration=1,
        cost=CostBreakdown(llm_usd=0.02, total_usd=0.02),
        latency_ms=1000,
    )


# ---------------------------------------------------------------------------
# ResearchClaim
# ---------------------------------------------------------------------------


class TestResearchClaim:
    def test_citations_min_length_1(self) -> None:
        with pytest.raises(ValidationError, match="at least 1"):
            ResearchClaim(
                claim="AI is growing",
                confidence=0.9,
                citations=[],
            )

    def test_confidence_upper_bound(self) -> None:
        with pytest.raises(ValidationError, match="less than or equal to 1"):
            ResearchClaim(
                claim="Test",
                confidence=1.5,
                citations=[_citation()],
            )

    def test_confidence_lower_bound(self) -> None:
        with pytest.raises(ValidationError, match="greater than or equal to 0"):
            ResearchClaim(
                claim="Test",
                confidence=-0.1,
                citations=[_citation()],
            )

    def test_confidence_zero_ok(self) -> None:
        rc = ResearchClaim(
            claim="Uncertain claim",
            confidence=0.0,
            citations=[_citation()],
        )
        assert rc.confidence == 0.0

    def test_confidence_one_ok(self) -> None:
        rc = ResearchClaim(
            claim="Certain claim",
            confidence=1.0,
            citations=[_citation()],
        )
        assert rc.confidence == 1.0

    def test_construction(self) -> None:
        rc = _claim()
        assert rc.claim == "AI adoption has doubled"
        assert rc.confidence == 0.85
        assert len(rc.citations) == 1

    def test_extra_rejected(self) -> None:
        with pytest.raises(ValidationError, match="Extra inputs"):
            ResearchClaim(
                claim="Test",
                confidence=0.5,
                citations=[_citation()],
                extra=True,  # type: ignore[call-arg]
            )

    def test_claim_empty_rejected(self) -> None:
        with pytest.raises(ValidationError, match="at least 1"):
            ResearchClaim(
                claim="",
                confidence=0.5,
                citations=[_citation()],
            )

    def test_json_roundtrip(self) -> None:
        rc = _claim(text="Test claim", confidence=0.7)
        json_str = rc.model_dump_json()
        restored = ResearchClaim.model_validate_json(json_str)
        assert restored.claim == rc.claim
        assert restored.confidence == rc.confidence
        assert len(restored.citations) == 1
        assert restored.citations[0].url == rc.citations[0].url


# ---------------------------------------------------------------------------
# ResearchBrief
# ---------------------------------------------------------------------------


class TestResearchBrief:
    def test_key_facts_min_length_3(self) -> None:
        rc = _claim()
        with pytest.raises(ValidationError, match="at least 3"):
            ResearchBrief(
                topic_id=uuid4(),
                key_facts=[rc, rc],
                summary="A" * 100,
                trace=_trace(),
            )

    def test_key_facts_are_research_claims(self) -> None:
        rb = ResearchBrief(
            topic_id=uuid4(),
            key_facts=[_claim("A"), _claim("B"), _claim("C")],
            summary="A" * 100,
            trace=_trace(),
        )
        assert len(rb.key_facts) == 3
        assert rb.key_facts[0].claim == "A"

    def test_summary_max_length(self) -> None:
        with pytest.raises(ValidationError, match="at most 4000"):
            ResearchBrief(
                topic_id=uuid4(),
                key_facts=[_claim("A"), _claim("B"), _claim("C")],
                summary="x" * 4001,
                trace=_trace(),
            )

    def test_summary_at_max_ok(self) -> None:
        rb = ResearchBrief(
            topic_id=uuid4(),
            key_facts=[_claim("A"), _claim("B"), _claim("C")],
            summary="x" * 4000,
            trace=_trace(),
        )
        assert len(rb.summary) == 4000

    def test_summary_empty_ok(self) -> None:
        rb = ResearchBrief(
            topic_id=uuid4(),
            key_facts=[_claim("A"), _claim("B"), _claim("C")],
            summary="",
            trace=_trace(),
        )
        assert rb.summary == ""

    def test_topic_id_uuid(self) -> None:
        tid = uuid4()
        rb = ResearchBrief(
            topic_id=tid,
            key_facts=[_claim("A"), _claim("B"), _claim("C")],
            summary="A" * 100,
            trace=_trace(),
        )
        assert rb.topic_id == tid

    def test_open_questions_default_empty(self) -> None:
        rb = ResearchBrief(
            topic_id=uuid4(),
            key_facts=[_claim("A"), _claim("B"), _claim("C")],
            summary="A" * 100,
            trace=_trace(),
        )
        assert rb.open_questions == []

    def test_open_questions_with_empty_strings_ok(self) -> None:
        rb = ResearchBrief(
            topic_id=uuid4(),
            key_facts=[_claim("A"), _claim("B"), _claim("C")],
            summary="A" * 100,
            open_questions=["", "What about X?"],
            trace=_trace(),
        )
        assert rb.open_questions == ["", "What about X?"]

    def test_style_tone_hints_default_empty(self) -> None:
        rb = ResearchBrief(
            topic_id=uuid4(),
            key_facts=[_claim("A"), _claim("B"), _claim("C")],
            summary="A" * 100,
            trace=_trace(),
        )
        assert rb.style_tone_hints == []

    def test_construction(self) -> None:
        rb = ResearchBrief(
            topic_id=uuid4(),
            key_facts=[_claim("Fact A"), _claim("Fact B"), _claim("Fact C")],
            summary="A comprehensive research summary about AI trends.",
            open_questions=["What about X?"],
            style_tone_hints=["professional"],
            trace=_trace(),
        )
        assert len(rb.key_facts) == 3
        assert rb.open_questions == ["What about X?"]
        assert rb.style_tone_hints == ["professional"]

    def test_versioned_model_defaults(self) -> None:
        rb = ResearchBrief(
            topic_id=uuid4(),
            key_facts=[_claim("A"), _claim("B"), _claim("C")],
            summary="Summary",
            trace=_trace(),
        )
        assert rb.schema_version == "1.0"
        assert rb.correlation_id is not None

    def test_extra_rejected(self) -> None:
        with pytest.raises(ValidationError, match="Extra inputs"):
            ResearchBrief(
                topic_id=uuid4(),
                key_facts=[_claim("A"), _claim("B"), _claim("C")],
                summary="Summary",
                trace=_trace(),
                extra=True,  # type: ignore[call-arg]
            )

    def test_json_roundtrip(self) -> None:
        rb = ResearchBrief(
            topic_id=uuid4(),
            key_facts=[_claim("Fact A"), _claim("Fact B"), _claim("Fact C")],
            summary="Summary text",
            open_questions=["Q1"],
            style_tone_hints=["hint1"],
            trace=_trace(),
        )
        json_str = rb.model_dump_json()
        restored = ResearchBrief.model_validate_json(json_str)
        assert restored.topic_id == rb.topic_id
        assert len(restored.key_facts) == 3
        assert restored.summary == rb.summary
        assert restored.open_questions == ["Q1"]
        assert restored.style_tone_hints == ["hint1"]
        assert restored.schema_version == "1.0"

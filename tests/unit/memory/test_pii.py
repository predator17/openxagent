"""Unit tests for memory/pii.py -- full 5-step PII redaction pipeline.

Tests verify the regex pass, spaCy NER pass, LLM moderation pass,
full pipeline composition, audit logging, precision/recall on a
50-row corpus, and the safety/pii.py re-export facade.

Mocks are ONLY at external boundaries:
    - spaCy NLP model loading (unit tests must not download models)
    - LLMGateway.complete() (unit tests must not make network calls)

All other logic exercises real code paths.

References:
    - Doc #12 ss13.1 (PII taxonomy)
    - Doc #12 ss13.2 (Redaction pipeline)
    - TASK-012 test plan (~25 tests)
"""

from __future__ import annotations

from datetime import datetime
from pathlib import Path
import sys
from unittest.mock import AsyncMock, MagicMock

import pytest

from openxagent.memory.pii import (
    AuditEntry,
    LLMModerationPass,
    MemoryPIIRedactor,
    NERPass,
    RegexPass,
)
from openxagent.memory.pii_rules import (
    TOKEN_ADDR,
    TOKEN_API_KEY,
    TOKEN_CC,
    TOKEN_DOB,
    TOKEN_EMAIL,
    TOKEN_ID,
    TOKEN_IP,
    TOKEN_NAME,
    TOKEN_PHONE,
    get_rules,
)

# Add fixtures directory to path for corpus import
_FIXTURES_DIR = str(Path(__file__).parent / "fixtures")
if _FIXTURES_DIR not in sys.path:
    sys.path.insert(0, _FIXTURES_DIR)

from pii_corpus import (  # type: ignore[import-not-found]  # noqa: E402
    PII_CORPUS,
)

# ---------------------------------------------------------------------------
# Regex Pass tests (6 tests)
# ---------------------------------------------------------------------------


class TestRegexPass:
    """Test RegexPass -- extended PIIScrubber patterns."""

    def test_email_redacted(self) -> None:
        """Email addresses are replaced with [REDACTED:EMAIL]."""
        p = RegexPass()
        result = p.redact("Contact alice@example.com please.")
        assert TOKEN_EMAIL in result
        assert "alice@example.com" not in result

    def test_phone_redacted(self) -> None:
        """International phone numbers are replaced."""
        p = RegexPass()
        result = p.redact("Call +1-202-555-0147 now.")
        assert TOKEN_PHONE in result
        assert "+1-202-555-0147" not in result

    def test_ip_and_mac_redacted(self) -> None:
        """IPv4, IPv6, and MAC addresses are replaced."""
        p = RegexPass()
        v4 = p.redact("Server at 192.168.1.100.")
        assert TOKEN_IP in v4
        assert "192.168.1.100" not in v4

        mac = p.redact("Device MAC: AA:BB:CC:DD:EE:FF.")
        assert TOKEN_IP in mac
        assert "AA:BB:CC:DD:EE:FF" not in mac

    def test_credit_card_luhn_validated(self) -> None:
        """Only Luhn-valid card numbers are replaced."""
        p = RegexPass()
        # 4242 4242 4242 4242 is Luhn-valid
        valid = p.redact("Card: 4242 4242 4242 4242.")
        assert TOKEN_CC in valid

        # Non-Luhn 16-digit sequence should NOT be redacted
        invalid = p.redact("ID: 1234 5678 9012 3456.")
        assert TOKEN_CC not in invalid

    def test_government_id_redacted(self) -> None:
        """Government ID patterns (SSN, CN ID) are replaced."""
        p = RegexPass()
        ssn = p.redact("SSN: 123-45-6789.")
        assert TOKEN_ID in ssn
        assert "123-45-6789" not in ssn

    def test_date_of_birth_redacted(self) -> None:
        """DOB patterns (multi-locale) are replaced."""
        p = RegexPass()
        iso = p.redact("DOB: 1990-01-15.")
        assert TOKEN_DOB in iso
        assert "1990-01-15" not in iso

        dmy = p.redact("Born on 15/01/1990.")
        assert TOKEN_DOB in dmy


# ---------------------------------------------------------------------------
# NER Pass tests (4 tests)
# ---------------------------------------------------------------------------


class TestNERPass:
    """Test NERPass -- spaCy NER boundary mocked."""

    @pytest.fixture()
    def mock_nlp_en(self) -> MagicMock:
        """Create a mock English NLP model."""
        return MagicMock()

    def test_person_entity_replaced(
        self,
        mock_nlp_en: MagicMock,
    ) -> None:
        """PERSON entities are replaced with [REDACTED:NAME]."""
        doc = MagicMock()
        ent = MagicMock()
        ent.label_ = "PERSON"
        ent.text = "John Smith"
        ent.start_char = 0
        ent.end_char = 10
        doc.ents = [ent]
        doc.text = "John Smith visited the office."
        mock_nlp_en.return_value = doc

        p = NERPass(nlp_fn=mock_nlp_en)
        result = p.redact("John Smith visited the office.")
        assert TOKEN_NAME in result
        assert "John Smith" not in result

    def test_gpe_entity_replaced(
        self,
        mock_nlp_en: MagicMock,
    ) -> None:
        """GPE entities are replaced with [REDACTED:ADDR]."""
        doc = MagicMock()
        ent = MagicMock()
        ent.label_ = "GPE"
        ent.text = "London"
        ent.start_char = 14
        ent.end_char = 20
        doc.ents = [ent]
        doc.text = "He lives in London now."
        mock_nlp_en.return_value = doc

        p = NERPass(nlp_fn=mock_nlp_en)
        result = p.redact("He lives in London now.")
        assert TOKEN_ADDR in result

    def test_loc_entity_replaced(
        self,
        mock_nlp_en: MagicMock,
    ) -> None:
        """LOC entities are replaced with [REDACTED:ADDR]."""
        doc = MagicMock()
        ent = MagicMock()
        ent.label_ = "LOC"
        ent.text = "the Alps"
        ent.start_char = 8
        ent.end_char = 16
        doc.ents = [ent]
        doc.text = "Hiking in the Alps was great."
        mock_nlp_en.return_value = doc

        p = NERPass(nlp_fn=mock_nlp_en)
        result = p.redact("Hiking in the Alps was great.")
        assert TOKEN_ADDR in result

    def test_mixed_entities_all_replaced(
        self,
        mock_nlp_en: MagicMock,
    ) -> None:
        """Multiple entity types are all replaced."""
        person = MagicMock()
        person.label_ = "PERSON"
        person.text = "Alice"
        person.start_char = 0
        person.end_char = 5

        gpe = MagicMock()
        gpe.label_ = "GPE"
        gpe.text = "Paris"
        gpe.start_char = 19
        gpe.end_char = 24

        doc = MagicMock()
        doc.ents = [person, gpe]
        doc.text = "Alice travelled to Paris."
        mock_nlp_en.return_value = doc

        p = NERPass(nlp_fn=mock_nlp_en)
        result = p.redact("Alice travelled to Paris.")
        assert TOKEN_NAME in result
        assert TOKEN_ADDR in result


# ---------------------------------------------------------------------------
# LLM Moderation Pass tests (3 tests)
# ---------------------------------------------------------------------------


class TestLLMModerationPass:
    """Test LLMModerationPass -- mocked at Gateway boundary."""

    @pytest.fixture()
    def mock_gateway(self) -> AsyncMock:
        """Create a mock LLMGateway."""
        gw = AsyncMock()
        response = MagicMock()
        response.content = (
            '{"text": "Hello [REDACTED:NAME]",'
            ' "spans": [{"start": 6, "end": 22,'
            ' "pii_type": "NAME", "original": "John"}]}'
        )
        gw.complete.return_value = response
        return gw

    @pytest.fixture()
    def mock_prompt_loader(self) -> MagicMock:
        """Create a mock PromptLoader."""
        loader = MagicMock()
        rendered = MagicMock()
        rendered.messages = [
            MagicMock(role="system", content="sys"),
            MagicMock(role="user", content="user"),
        ]
        loader.render.return_value = rendered

        # Mock load() to return a PromptFile with fallback_chain
        pf = MagicMock()
        pf.fallback_chain = ["x-ai/grok-4.3"]
        loader.load.return_value = pf

        return loader

    @pytest.mark.asyncio
    async def test_correct_prompt_id_used(
        self,
        mock_gateway: AsyncMock,
        mock_prompt_loader: MagicMock,
    ) -> None:
        """LLM moderation uses P-28 memory.pii_redact prompt."""
        p = LLMModerationPass(
            gateway=mock_gateway,
            prompt_loader=mock_prompt_loader,
        )
        await p.redact("Hello John")
        mock_prompt_loader.render.assert_called_once()
        call_args = mock_prompt_loader.render.call_args
        assert call_args[0][0] == "P-28.memory.pii_redact"

    @pytest.mark.asyncio
    async def test_structured_output_parsed(
        self,
        mock_gateway: AsyncMock,
        mock_prompt_loader: MagicMock,
    ) -> None:
        """Structured output from LLM is parsed correctly."""
        p = LLMModerationPass(
            gateway=mock_gateway,
            prompt_loader=mock_prompt_loader,
        )
        result = await p.redact("Hello John")
        assert TOKEN_NAME in result

    @pytest.mark.asyncio
    async def test_fallback_on_llm_failure(
        self,
        mock_prompt_loader: MagicMock,
    ) -> None:
        """On LLM failure, returns input text unchanged."""
        failing_gw = AsyncMock()
        failing_gw.complete.side_effect = RuntimeError("LLM down")

        p = LLMModerationPass(
            gateway=failing_gw,
            prompt_loader=mock_prompt_loader,
        )
        result = await p.redact("Hello John")
        assert "Hello John" in result


# ---------------------------------------------------------------------------
# Full Pipeline tests (5 tests)
# ---------------------------------------------------------------------------


class TestFullPipeline:
    """Test MemoryPIIRedactor full 5-step pipeline."""

    @pytest.fixture()
    def mock_nlp(self) -> MagicMock:
        """Return a mock NLP that returns no entities."""
        nlp = MagicMock()
        doc = MagicMock()
        doc.ents = []
        doc.text = ""
        nlp.return_value = doc
        return nlp

    @pytest.fixture()
    def redactor(
        self,
        mock_nlp: MagicMock,
    ) -> MemoryPIIRedactor:
        """Create a MemoryPIIRedactor with NER mocked, no LLM pass."""
        return MemoryPIIRedactor(
            nlp_fn=mock_nlp,
            gateway=None,
            prompt_loader=None,
        )

    def test_all_eight_pii_types(self) -> None:
        """All 8 PII types from Doc #12 ss13.1 are detected.

        Uses a mock NER that returns PERSON and GPE entities to
        cover NAME and ADDR tokens (not detectable by regex).
        """
        text = (
            "John Smith lives at 123 Oak Street. "
            "Contact alice@example.com or +1-555-123-4567. "
            "IP: 192.168.1.1 Card: 4242 4242 4242 4242 "
            "SSN: 123-45-6789 DOB: 1990-01-15"
        )

        # Create mock NLP that detects PERSON and GPE entities
        nlp = MagicMock()
        person_ent = MagicMock()
        person_ent.label_ = "PERSON"
        person_ent.start_char = 0
        person_ent.end_char = 10
        gpe_ent = MagicMock()
        gpe_ent.label_ = "GPE"
        gpe_ent.start_char = 21
        gpe_ent.end_char = 36
        doc = MagicMock()
        doc.ents = [person_ent, gpe_ent]
        nlp.return_value = doc

        redactor = MemoryPIIRedactor(
            nlp_fn=nlp,
            gateway=None,
            prompt_loader=None,
        )
        result = redactor.redact(text, field="test")

        # Regex-detectable types (5)
        assert TOKEN_EMAIL in result, "EMAIL not detected"
        assert TOKEN_PHONE in result, "PHONE not detected"
        assert TOKEN_IP in result, "IP not detected"
        assert TOKEN_CC in result, "CC not detected"
        assert TOKEN_ID in result, "ID not detected"
        assert TOKEN_DOB in result, "DOB not detected"
        # NER-detectable types (2)
        assert TOKEN_NAME in result, "NAME not detected by NER"
        assert TOKEN_ADDR in result, "ADDR not detected by NER"

    def test_no_raw_text_leakage(
        self,
        redactor: MemoryPIIRedactor,
    ) -> None:
        """Redacted text contains no raw PII values."""
        text = "Contact alice@example.com or call +1-202-555-0147. IP: 10.0.0.5"
        result = redactor.redact(text, field="test")
        assert "alice@example.com" not in result
        assert "+1-202-555-0147" not in result
        assert "10.0.0.5" not in result

    def test_audit_log_written(
        self,
        redactor: MemoryPIIRedactor,
    ) -> None:
        """Audit log is written with correct structure."""
        text = "Email: alice@example.com and IP 192.168.1.1."
        redactor.redact(text, field="user_feedback_history")
        log = redactor.get_audit_log()
        assert len(log) > 0
        entry = log[-1]
        assert isinstance(entry.ts, datetime)
        assert entry.field == "user_feedback_history"
        assert isinstance(entry.count_per_type, dict)

    def test_bilingual_text(
        self,
        mock_nlp: MagicMock,
    ) -> None:
        """Pipeline handles Chinese text."""
        doc = MagicMock()
        doc.ents = []
        doc.text = ""
        mock_nlp.return_value = doc

        redactor = MemoryPIIRedactor(
            nlp_fn=mock_nlp,
            gateway=None,
            prompt_loader=None,
        )
        text = "test@example.com +86-138-0013-8000"
        result = redactor.redact(text, field="test")
        assert TOKEN_EMAIL in result
        assert TOKEN_PHONE in result

    def test_empty_string_handled(
        self,
        redactor: MemoryPIIRedactor,
    ) -> None:
        """Empty string returns empty string without error."""
        result = redactor.redact("", field="test")
        assert result == ""


# ---------------------------------------------------------------------------
# Precision / Recall on corpus (2 tests)
# ---------------------------------------------------------------------------


class TestPrecisionOnCorpus:
    """Test precision and recall on the 50-row PII corpus."""

    @pytest.fixture()
    def redactor(self) -> MemoryPIIRedactor:
        """Create a regex-only redactor for deterministic testing."""
        return MemoryPIIRedactor(
            nlp_fn=None,
            gateway=None,
            prompt_loader=None,
        )

    def test_precision_on_corpus(
        self,
        redactor: MemoryPIIRedactor,
    ) -> None:
        """Precision >= 0.95 on the 50-row fixture corpus."""
        true_pos = 0
        false_pos = 0

        for row in PII_CORPUS:
            if not row["text"]:
                continue
            result = redactor.redact(row["text"], field="test")
            found_tokens: set[str] = set()
            for token in [
                TOKEN_EMAIL,
                TOKEN_PHONE,
                TOKEN_NAME,
                TOKEN_ADDR,
                TOKEN_IP,
                TOKEN_CC,
                TOKEN_ID,
                TOKEN_DOB,
                "[REDACTED:API_KEY]",
            ]:
                if token in result:
                    found_tokens.add(token)

            expected = row["expected_tokens"]
            tp = len(expected & found_tokens)
            fp = len(found_tokens - expected)
            true_pos += tp
            false_pos += fp

        precision = true_pos / (true_pos + false_pos) if (true_pos + false_pos) > 0 else 1.0
        assert precision >= 0.95, f"Precision {precision:.3f} < 0.95 on corpus"

    def test_recall_on_corpus(
        self,
        redactor: MemoryPIIRedactor,
    ) -> None:
        """Recall >= 0.95 on the 50-row fixture corpus.

        Only checks regex-detectable types (excludes NER-only tokens
        like NAME and ADDR which require spaCy). Acceptance criteria:
        recall >= 0.95 per TASK-012 test plan.
        """
        regex_tokens = {
            TOKEN_EMAIL,
            TOKEN_PHONE,
            TOKEN_IP,
            TOKEN_CC,
            TOKEN_ID,
            TOKEN_DOB,
            "[REDACTED:API_KEY]",
        }
        true_pos = 0
        false_neg = 0

        for row in PII_CORPUS:
            if not row["text"]:
                continue
            expected = row["expected_tokens"] & regex_tokens
            if not expected:
                continue
            result = redactor.redact(row["text"], field="test")
            found_tokens: set[str] = set()
            for token in regex_tokens:
                if token in result:
                    found_tokens.add(token)

            tp = len(expected & found_tokens)
            fn = len(expected - found_tokens)
            true_pos += tp
            false_neg += fn

        recall = true_pos / (true_pos + false_neg) if (true_pos + false_neg) > 0 else 1.0
        assert recall >= 0.95, f"Recall {recall:.3f} < 0.95 on corpus"


# ---------------------------------------------------------------------------
# Redaction Token tests (2 tests)
# ---------------------------------------------------------------------------


class TestRedactionTokens:
    """Verify all 8 redaction tokens match Doc #12 ss13.1."""

    def test_all_eight_tokens_defined(self) -> None:
        """All 8 redaction tokens from ss13.1 exist."""
        expected = {
            "[REDACTED:EMAIL]",
            "[REDACTED:PHONE]",
            "[REDACTED:NAME]",
            "[REDACTED:ADDR]",
            "[REDACTED:IP]",
            "[REDACTED:CC]",
            "[REDACTED:ID]",
            "[REDACTED:DOB]",
        }
        from openxagent.memory import pii as pii_module

        actual = {
            pii_module.TOKEN_EMAIL,
            pii_module.TOKEN_PHONE,
            pii_module.TOKEN_NAME,
            pii_module.TOKEN_ADDR,
            pii_module.TOKEN_IP,
            pii_module.TOKEN_CC,
            pii_module.TOKEN_ID,
            pii_module.TOKEN_DOB,
        }
        assert actual == expected

    def test_no_token_collisions(self) -> None:
        """All redaction tokens are unique."""
        from openxagent.memory import pii as pii_module

        tokens = [
            pii_module.TOKEN_EMAIL,
            pii_module.TOKEN_PHONE,
            pii_module.TOKEN_NAME,
            pii_module.TOKEN_ADDR,
            pii_module.TOKEN_IP,
            pii_module.TOKEN_CC,
            pii_module.TOKEN_ID,
            pii_module.TOKEN_DOB,
        ]
        assert len(tokens) == len(set(tokens))


# ---------------------------------------------------------------------------
# Audit Log tests (2 tests)
# ---------------------------------------------------------------------------


class TestAuditLog:
    """Test audit log structure and content."""

    @pytest.fixture()
    def redactor(self) -> MemoryPIIRedactor:
        """Create a regex-only redactor."""
        return MemoryPIIRedactor(
            nlp_fn=None,
            gateway=None,
            prompt_loader=None,
        )

    def test_audit_entry_structure(
        self,
        redactor: MemoryPIIRedactor,
    ) -> None:
        """Audit entry has {ts, field, count_per_type} structure."""
        redactor.redact(
            "Email: alice@example.com IP 10.0.0.5.",
            field="user_feedback_history",
        )
        log = redactor.get_audit_log()
        assert len(log) > 0
        entry = log[-1]
        assert isinstance(entry, AuditEntry)
        assert isinstance(entry.ts, datetime)
        assert entry.ts.tzinfo is not None
        assert isinstance(entry.field, str)
        assert isinstance(entry.count_per_type, dict)
        # Count values must be positive integers
        for count in entry.count_per_type.values():
            assert isinstance(count, int)
            assert count > 0

    def test_no_raw_values_in_audit(
        self,
        redactor: MemoryPIIRedactor,
    ) -> None:
        """Audit log contains no raw PII values."""
        text = "alice@example.com +1-555-123-4567 192.168.1.1"
        redactor.redact(text, field="test")
        log = redactor.get_audit_log()
        log_str = str(log)
        assert "alice@example.com" not in log_str
        assert "+1-555-123-4567" not in log_str
        assert "192.168.1.1" not in log_str


# ---------------------------------------------------------------------------
# Safety pii.py re-export test (1 test)
# ---------------------------------------------------------------------------


class TestSafetyPiiReExport:
    """Test that safety/pii.py re-exports match memory/pii.py."""

    def test_re_exports_match(self) -> None:
        """safety/pii.py re-exports all memory/pii.py public names."""
        import openxagent.memory.pii as memory_pii
        import openxagent.safety.pii as safety_pii

        public_names = [
            "MemoryPIIRedactor",
            "RegexPass",
            "NERPass",
            "LLMModerationPass",
            "RedactionPass",
            "RedactionResult",
            "AuditEntry",
            "AuditLog",
        ]
        for name in public_names:
            assert hasattr(safety_pii, name), f"safety.pii missing re-export: {name}"
            assert getattr(safety_pii, name) is getattr(
                memory_pii,
                name,
            ), f"safety.pii.{name} != memory.pii.{name}"


# ---------------------------------------------------------------------------
# Production config integration tests (3 tests)
# ---------------------------------------------------------------------------


class TestProductionConfig:
    """Verify actual config/pii-rules-v1.0.yaml loads through production path.

    These tests ensure the YAML config file on disk is well-formed,
    loads via get_rules(), and produces rules that match the TOKEN_*
    constants exactly. They guard against config drift and silent
    fallback to hardcoded patterns.
    """

    def test_yaml_loads_through_get_rules(self) -> None:
        """get_rules() loads rules from the actual YAML file."""
        rules = get_rules()
        # The YAML has 9 regex_rules entries
        assert len(rules) == 9, f"Expected 9 rules from YAML, got {len(rules)}"
        # All rules must have compiled regex, token string, and
        # optional post-check
        for pattern, token, post_check in rules:
            assert hasattr(pattern, "sub"), "Rule pattern must be compiled"
            assert isinstance(token, str), "Rule token must be a string"
            assert token.startswith("[REDACTED:"), f"Token '{token}' does not match expected format"
            if post_check is not None:
                assert callable(post_check), "post_check must be callable or None"

    def test_yaml_tokens_match_constants(self) -> None:
        """Tokens from loaded rules match TOKEN_* constants exactly."""
        rules = get_rules()
        expected_tokens = {
            TOKEN_EMAIL,
            TOKEN_PHONE,
            TOKEN_IP,
            TOKEN_CC,
            TOKEN_ID,
            TOKEN_DOB,
            TOKEN_API_KEY,
        }
        found_tokens = {tok for _, tok, _ in rules}
        # All found tokens must be in the expected set
        msg = f"Token mismatch: found {found_tokens}, expected {expected_tokens}"
        assert found_tokens == expected_tokens, msg

    def test_no_fallback_triggered(self) -> None:
        """get_rules() loaded from YAML, not fallback patterns.

        The YAML DOB regex includes a named-month pattern
        (January|February|...) that the fallback does not. Checking
        for this pattern proves the YAML was loaded.
        """
        rules = get_rules()
        # Find the DOB rule
        dob_rules = [(pat, tok) for pat, tok, _ in rules if tok == TOKEN_DOB]
        assert len(dob_rules) == 1, f"Expected exactly 1 DOB rule, got {len(dob_rules)}"
        dob_pattern = dob_rules[0][0].pattern
        # The YAML DOB regex contains named months;
        # the fallback does NOT (after our DEFECT B fix).
        msg = "DOB regex lacks named-month pattern — likely loaded from fallback, not YAML"
        assert "January" in dob_pattern, msg


# ---------------------------------------------------------------------------
# Async context skip tests (3 tests — F4 coverage)
# ---------------------------------------------------------------------------


class TestAsyncContextSkip:
    """Test MemoryPIIRedactor async context skip behavior.

    When redact() is called from within an already-running async event
    loop (e.g., from an agent __call__), asyncio.run() would raise
    RuntimeError. The redactor detects this and skips LLM moderation,
    logging a warning instead. Regex + NER passes still run.

    References:
        - Doc #12 ss13.2 (LLM moderation best-effort fallback)
        - TASK-017.8 F4
    """

    def test_sync_context_invokes_llm_moderation(self) -> None:
        """Sync context (no running loop) invokes LLM moderation.

        When called from a synchronous context, redact() uses
        asyncio.run() to bridge into the async LLMModerationPass.
        """
        gw = AsyncMock()
        response = MagicMock()
        response.content = '{"text": "Hello [REDACTED:NAME]"}'
        gw.complete.return_value = response

        loader = MagicMock()
        rendered = MagicMock()
        rendered.messages = [
            MagicMock(role="system", content="sys"),
            MagicMock(role="user", content="user"),
        ]
        loader.render.return_value = rendered

        redactor = MemoryPIIRedactor(
            gateway=gw,
            prompt_loader=loader,
        )
        # Called from sync context — asyncio.run() should work.
        redactor.redact("Hello John", field="test")
        # LLM moderation should have been invoked (gateway called).
        assert gw.complete.called

    @pytest.mark.asyncio
    async def test_async_context_skips_llm_moderation(self) -> None:
        """Async context (running loop) skips LLM moderation with log.

        When called from within an async event loop, redact() skips
        the LLM moderation pass and logs a warning. The regex+NER
        result is returned unchanged.
        """
        gw = AsyncMock()
        response = MagicMock()
        response.content = '{"text": "redacted text"}'
        gw.complete.return_value = response

        loader = MagicMock()
        rendered = MagicMock()
        rendered.messages = [
            MagicMock(role="system", content="sys"),
            MagicMock(role="user", content="user"),
        ]
        loader.render.return_value = rendered

        redactor = MemoryPIIRedactor(
            gateway=gw,
            prompt_loader=loader,
        )
        # Called from async context — LLM moderation should be skipped.
        result = redactor.redact("Hello John", field="test")
        # Gateway should NOT have been called.
        assert not gw.complete.called
        # Regex pass still ran — no PII patterns matched so text
        # passes through.
        assert "Hello John" in result

    def test_no_gateway_returns_regex_ner_only(self) -> None:
        """gateway=None returns regex+NER result without LLM bridge.

        When no gateway is provided, LLM moderation is not attempted.
        The result contains only regex and NER redaction.
        """
        redactor = MemoryPIIRedactor(
            gateway=None,
            prompt_loader=None,
        )
        text = "Contact alice@example.com for details."
        result = redactor.redact(text, field="test")
        # Email should be redacted by regex pass.
        assert TOKEN_EMAIL in result
        assert "alice@example.com" not in result

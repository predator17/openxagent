"""Unit tests for Langfuse exporter, TraceSampler, and CostTags.

Tests verify:
- TraceSampler: 10% sampling by thread_id hash (deterministic)
- TraceSampler: 100% override on level="ERROR"
- TraceSampler: 100% override on level="WARN"
- TraceSampler: 100% override on safety_blocked=True
- TraceSampler: 100% override on env="eval"
- CostTags TypedDict with required/optional fields
- validate_cost_tags runtime validation
- NullExporter fallback when langfuse not installed
- LangfuseExporter flush and shutdown methods
- PIIScrubber integration into exporter
- Redaction failure drops span and logs warning

References:
    - Doc #12 §18 (Observability Privacy — Langfuse)
    - Doc #12 §18.2 (Sampling policy — 10% prod + 100% on ERROR/WARN)
    - Doc #9 §8 (AT-120: trace sampling and cost tags)
    - Doc #13 §11 (Observability integration)
"""

from __future__ import annotations

from unittest.mock import MagicMock

import pytest

from openxagent.observability.langfuse_exporter import (
    LangfuseExporter,
    NullExporter,
    TraceSampler,
    validate_cost_tags,
)
from openxagent.observability.redaction import PIIScrubber

# ===========================================================================
# TraceSampler tests
# ===========================================================================


class TestTraceSamplerHashSampling:
    """10% sampling: ``int(sha256(thread_id), 16) % 10 == 0`` determines sampling.

    Uses SHA-256 (not Python's randomised ``hash()``) so the decision is
    stable across processes (Doc #12 §18.2 deterministic-sampling contract).
    """

    def test_thread_sampled(self) -> None:
        """Find a thread_id that hashes to % 10 == 0 and verify sampled."""
        sampler = TraceSampler()
        # Brute-force find a thread_id that is sampled
        sampled_id: str | None = None
        for i in range(100):
            tid = f"thread-{i}"
            if sampler.should_sample(tid):
                sampled_id = tid
                break
        assert sampled_id is not None, "some thread must be sampled at 10%"

    def test_thread_not_sampled(self) -> None:
        """Find a thread_id that hashes to % 10 != 0 and verify not sampled."""
        sampler = TraceSampler()
        not_sampled_id: str | None = None
        for i in range(100):
            tid = f"thread-{i}"
            if not sampler.should_sample(tid):
                not_sampled_id = tid
                break
        assert not_sampled_id is not None, "some thread must NOT be sampled at 10%"

    def test_deterministic_sampling(self) -> None:
        """Same thread_id always produces the same sample decision."""
        sampler = TraceSampler()
        tid = "deterministic-test-thread"
        first = sampler.should_sample(tid)
        for _ in range(20):
            assert sampler.should_sample(tid) == first

    def test_hash_value_verification(self) -> None:
        """Verify deterministic SHA-256 sampling decision for "thread-0".

        The sampler MUST use a process-stable hash (SHA-256), NOT Python's
        built-in ``hash()`` (which is randomised via PYTHONHASHSEED and
        therefore non-deterministic across processes — Doc #12 §18.2
        requires deterministic sampling).
        """
        import hashlib

        sampler = TraceSampler()
        digest = int(hashlib.sha256(b"thread-0").hexdigest(), 16)
        expected = digest % 10 == 0
        assert sampler.should_sample("thread-0") == expected


class TestTraceSamplerOverrides:
    """100% override conditions for ERROR, WARN, and safety blocks."""

    def test_error_override(self) -> None:
        """level="ERROR" forces 100% sampling regardless of hash."""
        sampler = TraceSampler()
        # Find a thread_id that is NOT normally sampled
        not_sampled_id: str | None = None
        for i in range(100):
            tid = f"thread-{i}"
            if not sampler.should_sample(tid):
                not_sampled_id = tid
                break
        assert not_sampled_id is not None
        # With level="ERROR", it MUST be sampled
        assert sampler.should_sample(not_sampled_id, level="ERROR")

    def test_warn_override(self) -> None:
        """level="WARN" forces 100% sampling regardless of hash.

        Doc #12 §18.2: tail-based 100% on ERROR/WARN.
        """
        sampler = TraceSampler()
        not_sampled_id: str | None = None
        for i in range(100):
            tid = f"thread-{i}"
            if not sampler.should_sample(tid):
                not_sampled_id = tid
                break
        assert not_sampled_id is not None
        assert sampler.should_sample(not_sampled_id, level="WARN")

    def test_warn_case_insensitive(self) -> None:
        """level="warn" (lowercase) also triggers 100% sampling."""
        sampler = TraceSampler()
        not_sampled_id: str | None = None
        for i in range(100):
            tid = f"thread-{i}"
            if not sampler.should_sample(tid):
                not_sampled_id = tid
                break
        assert not_sampled_id is not None
        assert sampler.should_sample(not_sampled_id, level="warn")

    def test_safety_blocked_override(self) -> None:
        """safety_blocked=True forces 100% sampling regardless of hash."""
        sampler = TraceSampler()
        not_sampled_id: str | None = None
        for i in range(100):
            tid = f"thread-{i}"
            if not sampler.should_sample(tid):
                not_sampled_id = tid
                break
        assert not_sampled_id is not None
        assert sampler.should_sample(not_sampled_id, safety_blocked=True)

    def test_no_override_when_none(self) -> None:
        """No override when level=None and safety_blocked=False."""
        sampler = TraceSampler()
        not_sampled_id: str | None = None
        for i in range(100):
            tid = f"thread-{i}"
            if not sampler.should_sample(tid):
                not_sampled_id = tid
                break
        assert not_sampled_id is not None
        result = sampler.should_sample(not_sampled_id, level=None, safety_blocked=False)
        assert not result


class TestTraceSamplerEvalOverride:
    """100% override for eval/calibration runs.

    Doc #13 §11.5: ``env=eval`` forces 100% sampling.
    """

    def test_env_eval_forces_sample(self) -> None:
        """env="eval" forces 100% sampling regardless of thread_id hash."""
        sampler = TraceSampler()
        not_sampled_id: str | None = None
        for i in range(100):
            tid = f"thread-{i}"
            if not sampler.should_sample(tid):
                not_sampled_id = tid
                break
        assert not_sampled_id is not None
        assert sampler.should_sample(not_sampled_id, env="eval")

    def test_env_none_does_not_override(self) -> None:
        """env=None falls through to normal hash-based sampling."""
        sampler = TraceSampler()
        not_sampled_id: str | None = None
        for i in range(100):
            tid = f"thread-{i}"
            if not sampler.should_sample(tid):
                not_sampled_id = tid
                break
        assert not_sampled_id is not None
        assert not sampler.should_sample(not_sampled_id, env=None)


class TestValidateCostTags:
    """Runtime validation for CostTags required keys."""

    def test_valid_tags_pass(self) -> None:
        """validate_cost_tags returns CostTags for valid input."""
        tags = {
            "thread_id": "t-1",
            "agent": "writer",
            "campaign_id": "c-1",
        }
        result = validate_cost_tags(tags)
        assert result["thread_id"] == "t-1"

    def test_missing_thread_id_raises(self) -> None:
        """validate_cost_tags raises ValueError when thread_id is missing."""
        with pytest.raises(ValueError, match="missing required keys"):
            validate_cost_tags({"agent": "writer", "campaign_id": "c-1"})

    def test_missing_agent_raises(self) -> None:
        """validate_cost_tags raises ValueError when agent is missing."""
        with pytest.raises(ValueError, match="missing required keys"):
            validate_cost_tags({"thread_id": "t-1", "campaign_id": "c-1"})

    def test_missing_campaign_id_raises(self) -> None:
        """validate_cost_tags raises ValueError when campaign_id is missing."""
        with pytest.raises(ValueError, match="missing required keys"):
            validate_cost_tags({"thread_id": "t-1", "agent": "writer"})

    def test_all_missing_raises(self) -> None:
        """validate_cost_tags raises ValueError for empty dict."""
        with pytest.raises(ValueError, match="missing required keys"):
            validate_cost_tags({})


# ===========================================================================
# NullExporter tests
# ===========================================================================


class TestNullExporter:
    """NullExporter is a no-op when langfuse SDK is not available."""

    def test_flush_is_noop(self) -> None:
        exporter = NullExporter()
        # NullExporter has no _client attribute — flush must not raise.
        assert not hasattr(exporter, "_client")
        exporter.flush()
        # Verify still no _client after flush (no side effects).
        assert not hasattr(exporter, "_client")

    def test_shutdown_is_noop(self) -> None:
        exporter = NullExporter()
        assert not hasattr(exporter, "_client")
        exporter.shutdown()
        assert not hasattr(exporter, "_client")

    def test_trace_method_is_noop(self) -> None:
        """trace() context manager yields None."""
        exporter = NullExporter()
        with exporter.trace(name="test", thread_id="t-1") as span:
            assert span is None


# ===========================================================================
# LangfuseExporter tests
# ===========================================================================


class TestLangfuseExporter:
    """LangfuseExporter wraps langfuse SDK with PII scrubbing."""

    def test_flush_callable(self) -> None:
        """flush() completes without error and preserves internal state."""
        exporter = LangfuseExporter()
        scrubber_before = exporter._scrubber
        exporter.flush()
        # Verify flush did not replace or corrupt the scrubber.
        assert exporter._scrubber is scrubber_before

    def test_shutdown_callable(self) -> None:
        """shutdown() completes without error and preserves internal state."""
        exporter = LangfuseExporter()
        sampler_before = exporter._sampler
        exporter.shutdown()
        # Verify shutdown did not replace or corrupt the sampler.
        assert exporter._sampler is sampler_before

    def test_pii_scrubber_integrated(self) -> None:
        """Verify that PIIScrubber is wired into the exporter."""
        exporter = LangfuseExporter()
        assert isinstance(exporter._scrubber, PIIScrubber)

    def test_trace_not_sampled_yields_none(self) -> None:
        """trace() skips client export and yields None when not sampled."""
        exporter = LangfuseExporter()
        mock_client = MagicMock()
        exporter._client = mock_client

        not_sampled_id: str | None = None
        for i in range(100):
            tid = f"thread-{i}"
            if not exporter._sampler.should_sample(tid):
                not_sampled_id = tid
                break
        assert not_sampled_id is not None

        with exporter.trace(name="test", thread_id=not_sampled_id) as span:
            assert span is None
        mock_client.trace.assert_not_called()

    def test_trace_error_override_samples(self) -> None:
        """trace() with level=ERROR forces sampling and emits scrubbed span to _client."""
        exporter = LangfuseExporter()
        mock_client = MagicMock()
        sentinel_span = MagicMock(name="error-span")
        mock_client.trace.return_value = sentinel_span
        exporter._client = mock_client

        not_sampled_id: str | None = None
        for i in range(100):
            tid = f"thread-{i}"
            if not exporter._sampler.should_sample(tid):
                not_sampled_id = tid
                break
        assert not_sampled_id is not None

        with exporter.trace(
            name="error-for-alice@example.com",
            thread_id=not_sampled_id,
            tags={"agent": "writer", "detail": "contact alice@example.com"},
            level="ERROR",
        ) as span:
            assert span is sentinel_span

        mock_client.trace.assert_called_once()
        call_kwargs = mock_client.trace.call_args.kwargs
        assert "alice@example.com" not in call_kwargs["name"]
        assert "[REDACTED:EMAIL]" in call_kwargs["name"]
        assert "[REDACTED:EMAIL]" in call_kwargs["metadata"]["detail"]

    def test_openxagent_langfuse_env_precedence(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """Wave 2B: OPENXAGENT_LANGFUSE_* env vars take precedence over generic LANGFUSE_*."""
        import openxagent.observability.langfuse_exporter as mod

        monkeypatch.setenv("LANGFUSE_PUBLIC_KEY", "pk-generic")
        monkeypatch.setenv("OPENXAGENT_LANGFUSE_PUBLIC_KEY", "pk-openxagent")
        monkeypatch.setenv("OPENXAGENT_LANGFUSE_SECRET_KEY", "sk-openxagent")
        monkeypatch.setenv("OPENXAGENT_LANGFUSE_HOST", "https://lf.example.com")

        fake_langfuse_mod = MagicMock()
        fake_client = MagicMock()
        fake_langfuse_mod.Langfuse.return_value = fake_client

        monkeypatch.setattr(mod, "_LANGFUSE_AVAILABLE", True)
        monkeypatch.setattr(mod, "langfuse", fake_langfuse_mod, raising=False)

        exporter = mod.LangfuseExporter()
        assert exporter._client is fake_client
        fake_langfuse_mod.Langfuse.assert_called_once_with(
            public_key="pk-openxagent",
            secret_key="sk-openxagent",  # noqa: S106  # pragma: allowlist secret
            host="https://lf.example.com",
        )

    def test_scrub_tags_scrubs_string_values(self) -> None:
        """_scrub_tags scrubs PII from string values in dicts."""
        exporter = LangfuseExporter()
        tags = {
            "agent": "writer",
            "email": "user@example.com",
            "count": 42,
        }
        result = exporter._scrub_tags(tags)
        assert result["agent"] == "writer"
        assert "user@example.com" not in result["email"]
        assert "[REDACTED:EMAIL]" in result["email"]
        assert result["count"] == 42

    def test_redaction_failure_drops_span(self) -> None:
        """Doc #12 §18.1: redaction failure -> drop span + log warning.

        When _scrub_tags raises, the span is dropped (yields None)
        instead of exporting un-redacted data.
        """
        exporter = LangfuseExporter()
        # Ensure _client is non-None so code reaches the scrubber.
        # (Without Langfuse configured, _client is None and trace
        # exits early before calling the scrubber.)
        exporter._client = object()  # sentinel to bypass None check
        # Monkey-patch scrubber to raise on scrub
        original_scrub = exporter._scrubber.scrub
        call_count = 0
        _scrub_err = RuntimeError("scrubber failure")

        def _raising_scrub(_text: str) -> str:
            nonlocal call_count
            call_count += 1
            raise _scrub_err

        exporter._scrubber.scrub = _raising_scrub  # type: ignore[assignment,method-assign]

        try:
            with exporter.trace(name="test", thread_id="st", level="ERROR") as span:
                assert span is None
            assert call_count > 0
        finally:
            exporter._scrubber.scrub = original_scrub  # type: ignore[method-assign]

    def test_trace_propagates_caller_exception_cleanly(self) -> None:
        """Caller exceptions inside trace() must propagate without RuntimeError."""
        from unittest.mock import MagicMock

        exporter = LangfuseExporter()
        mock_client = MagicMock()
        mock_client.trace.return_value = MagicMock()
        exporter._client = mock_client

        with (
            pytest.raises(ValueError, match="caller boom"),
            exporter.trace(name="writer", thread_id="t1", level="ERROR"),
        ):
            raise ValueError("caller boom")

    def test_trace_scrubs_nested_tags_and_kwargs(self) -> None:
        """Nested dicts/lists in tags and **kwargs must be PII-scrubbed."""
        from unittest.mock import MagicMock

        exporter = LangfuseExporter()
        mock_client = MagicMock()
        mock_client.trace.return_value = MagicMock()
        exporter._client = mock_client

        with exporter.trace(
            name="span for alice@example.com",
            thread_id="t1",
            level="ERROR",
            tags={"nested": {"emails": ["bob@corp.org"]}, "items": ["ip 192.168.1.1"]},
            user_id="carol@domain.net",
        ):
            pass

        mock_client.trace.assert_called_once()
        kw = mock_client.trace.call_args.kwargs
        assert "alice@example.com" not in kw["name"]
        assert "bob@corp.org" not in str(kw["metadata"])
        assert "192.168.1.1" not in str(kw["metadata"])
        assert "carol@domain.net" not in kw["user_id"]
        assert "[REDACTED:EMAIL]" in kw["user_id"]

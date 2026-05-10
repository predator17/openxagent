"""Unit tests for structlog logging configuration.

Tests verify:
- JSON output in prod mode
- Console renderer in dev mode
- correlation_id binding via bind_context
- Custom context binding (node_name, iteration)
- Message formatting includes bound context
- configure_logging is idempotent

References:
    - Doc #12 §17.1 (Application logs — structlog JSON)
    - Doc #6 §11 (Logging: structlog with correlation_id)
    - HLD §14
"""

from __future__ import annotations

import io
import json
import logging
from typing import TYPE_CHECKING

import pytest
import structlog

if TYPE_CHECKING:
    from collections.abc import Generator

from pred17ator.observability.logging_config import (
    bind_context,
    configure_logging,
)

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


@pytest.fixture(autouse=True)
def _reset_structlog() -> Generator[None]:
    """Reset structlog configuration between tests."""
    structlog.reset_defaults()
    structlog.contextvars.clear_contextvars()
    yield
    structlog.reset_defaults()
    structlog.contextvars.clear_contextvars()


@pytest.fixture()
def capture_stream() -> io.StringIO:
    """Provide a StringIO that configure_logging will write to."""
    return io.StringIO()


def _patch_and_configure(
    capture_stream: io.StringIO,
    level: str = "INFO",
    dev: bool = False,
) -> None:
    """Monkey-patch StreamHandler to use our StringIO, then configure."""
    _original_init = logging.StreamHandler.__init__

    def _patched_init(
        self: logging.StreamHandler,  # type: ignore[type-arg]
        stream: object | None = None,  # noqa: ARG001
    ) -> None:
        _original_init(self, capture_stream)

    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(logging.StreamHandler, "__init__", _patched_init)
        configure_logging(level=level, dev=dev)


def _parse_last_json(output: str) -> dict[str, object]:
    """Parse the last non-empty JSON line from output."""
    lines = [line for line in output.split("\n") if line.strip()]
    return json.loads(lines[-1])  # type: ignore[no-any-return]


# ===========================================================================
# Tests
# ===========================================================================


class TestConfigureLoggingProd:
    """Production mode — JSON renderer."""

    def test_json_output(
        self,
        capture_stream: io.StringIO,
    ) -> None:
        _patch_and_configure(capture_stream, level="INFO", dev=False)
        log = structlog.get_logger("pred17ator.test_logging")
        log.info("hello_prod")
        output = capture_stream.getvalue().strip()
        parsed = json.loads(output)
        assert parsed["event"] == "hello_prod"
        assert "timestamp" in parsed or "ts" in parsed

    def test_json_includes_level(
        self,
        capture_stream: io.StringIO,
    ) -> None:
        _patch_and_configure(capture_stream, level="INFO", dev=False)
        log = structlog.get_logger("pred17ator.test_logging")
        log.info("level_test")
        output = capture_stream.getvalue().strip()
        parsed = _parse_last_json(output)
        assert parsed.get("level") == "info"


class TestConfigureLoggingDev:
    """Dev mode — ConsoleRenderer (human-readable key-value)."""

    def test_console_output(
        self,
        capture_stream: io.StringIO,
    ) -> None:
        _patch_and_configure(capture_stream, level="DEBUG", dev=True)
        log = structlog.get_logger("pred17ator.test_logging")
        log.info("hello_dev")
        output = capture_stream.getvalue().strip()
        assert "hello_dev" in output


class TestBindContext:
    """bind_context adds context variables to log entries."""

    def test_correlation_id_binding(
        self,
        capture_stream: io.StringIO,
    ) -> None:
        _patch_and_configure(capture_stream, level="INFO", dev=False)
        bind_context(correlation_id="abc-123")
        log = structlog.get_logger("pred17ator.test_logging")
        log.info("with_corr_id")
        output = capture_stream.getvalue().strip()
        parsed = _parse_last_json(output)
        assert parsed.get("correlation_id") == "abc-123"

    def test_node_name_binding(
        self,
        capture_stream: io.StringIO,
    ) -> None:
        _patch_and_configure(capture_stream, level="INFO", dev=False)
        bind_context(node_name="writer")
        log = structlog.get_logger("pred17ator.test_logging")
        log.info("with_node")
        output = capture_stream.getvalue().strip()
        parsed = _parse_last_json(output)
        assert parsed.get("node_name") == "writer"

    def test_iteration_binding(
        self,
        capture_stream: io.StringIO,
    ) -> None:
        _patch_and_configure(capture_stream, level="INFO", dev=False)
        bind_context(iteration=3)
        log = structlog.get_logger("pred17ator.test_logging")
        log.info("with_iter")
        output = capture_stream.getvalue().strip()
        parsed = _parse_last_json(output)
        assert parsed.get("iteration") == 3


class TestConfigureLoggingIdempotent:
    """Calling configure_logging twice does not break logging."""

    def test_idempotent(
        self,
        capture_stream: io.StringIO,
    ) -> None:
        _patch_and_configure(capture_stream, level="INFO", dev=False)
        _patch_and_configure(capture_stream, level="INFO", dev=False)
        log = structlog.get_logger("pred17ator.test_logging")
        log.info("idempotent_test")
        output = capture_stream.getvalue().strip()
        parsed = _parse_last_json(output)
        assert parsed["event"] == "idempotent_test"

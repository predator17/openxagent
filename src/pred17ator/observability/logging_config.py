"""Structlog configuration — JSON output in prod, key-value in dev.

Configures structlog processors and renderers for structured logging.
In production mode, logs are emitted as JSON for machine parsing.
In development mode, logs use ConsoleRenderer for human readability.

Bound context processors: ``correlation_id``, ``node_name``,
``iteration`` — added via ``bind_context()`` and propagated through
structlog's context variable mechanism.

References:
    - PRD §Observability
    - HLD §14
    - Doc #12 §17.1 (Application logs — structlog JSON)
    - Doc #6 §11 (Logging: structlog with correlation_id)
    - ADR-0019
"""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING, Any

import structlog

if TYPE_CHECKING:
    from structlog.types import Processor

# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------


def configure_logging(
    level: str = "INFO",
    *,
    dev: bool = False,
) -> None:
    """Configure structlog for the application.

    Sets up JSON rendering in production and ConsoleRenderer in dev
    mode. Configures both structlog and the stdlib logging bridge so
    that all log output is structured.

    Args:
        level: Logging level string (e.g. ``"DEBUG"``, ``"INFO"``).
        dev: If True, use human-readable ConsoleRenderer instead of
            JSON.
    """
    renderer: Processor
    _console = structlog.dev.ConsoleRenderer
    _json = structlog.processors.JSONRenderer
    renderer = _console() if dev else _json()

    structlog.configure(
        processors=[
            structlog.contextvars.merge_contextvars,
            structlog.stdlib.filter_by_level,
            structlog.stdlib.add_log_level,
            structlog.stdlib.PositionalArgumentsFormatter(),
            structlog.processors.TimeStamper(fmt="iso"),
            structlog.processors.StackInfoRenderer(),
            structlog.processors.format_exc_info,
            structlog.processors.UnicodeDecoder(),
            structlog.stdlib.ProcessorFormatter.wrap_for_formatter,
        ],
        context_class=dict,
        logger_factory=structlog.stdlib.LoggerFactory(),
        wrapper_class=structlog.stdlib.BoundLogger,
        cache_logger_on_first_use=False,
    )

    formatter = structlog.stdlib.ProcessorFormatter(
        processors=[
            structlog.stdlib.ProcessorFormatter.remove_processors_meta,
            renderer,
        ],
    )

    handler = logging.StreamHandler()
    handler.setFormatter(formatter)

    root = logging.getLogger()
    # Idempotent: clear existing handlers to avoid duplicates
    root.handlers.clear()
    root.addHandler(handler)
    root.setLevel(getattr(logging, level.upper(), logging.INFO))


def bind_context(**kwargs: Any) -> None:  # noqa: ANN401
    """Bind context variables for structured logging.

    Values are added to structlog's context variable store and will
    appear in every subsequent log entry until cleared.

    Common keys: ``correlation_id``, ``node_name``, ``iteration``.

    Args:
        **kwargs: Key-value pairs to bind to the logging context.
    """
    structlog.contextvars.bind_contextvars(**kwargs)

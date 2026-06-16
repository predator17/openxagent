"""Playwright E2E conftest — Streamlit server + isolated browser fixtures.

Launches the test fixture app (:mod:`tests.ui._test_app`) as a headless
Streamlit subprocess on a free port, polls the health endpoint until it
is ready, yields the base URL, and tears the process down on session end.

**``time.sleep`` exemption (Doc #9 §6.4 invariant 1).**  This module uses
``time.sleep`` inside ``_wait_ready`` to poll the Streamlit subprocess
health endpoint.  This is **E2E infrastructure** — it waits for a real
external OS process to bind a port and serve HTTP — not test-timing
logic.  A clock fixture (freezegun) or ``asyncio.wait_for`` cannot
replace waiting for a live subprocess.  The usage is therefore exempt
from the "No ``time.sleep`` in tests" rule.  See the inline comment at
the call site and ``implementation_summary.md`` TASK-026 §Phase C-3.

The ``page`` fixture is overridden to be **fully function-scoped and
self-contained** (it manages its own ``sync_playwright()`` lifecycle).
This is deliberate: ``pytest-playwright``'s default ``playwright`` /
``browser`` fixtures are *session*-scoped, which keeps a Playwright event
loop alive for the entire session.  Because Playwright's sync API runs
its event loop in the main thread, that leaked loop makes any later
test that calls ``asyncio.run()`` (e.g. the async tool-stub tests) fail
with ``RuntimeError: ... event loop is running``.  By owning the
``sync_playwright()`` context per test, the loop is closed at the end of
every E2E test and no state leaks into the rest of the suite — so the
default ``uv run pytest`` run stays green while E2E tests run via
``pytest tests/ui/ -m ui``.

References:
    - Doc #9 §12 (Layer 6 E2E)
    - TASK-026 Phase C-3, KD-6
"""

from __future__ import annotations

from pathlib import Path
import socket
import subprocess
import sys
import time
from typing import TYPE_CHECKING
import urllib.error
import urllib.request

from playwright.sync_api import Page, sync_playwright
import pytest

if TYPE_CHECKING:
    from collections.abc import Iterator

_DIR = Path(__file__).resolve().parent
_TEST_APP = _DIR / "_test_app.py"
_REPO_ROOT = _DIR.parents[1]

# Server readiness tuning.
_READY_TIMEOUT_S = 90.0
_READY_INTERVAL_S = 0.5
_TEARDOWN_TIMEOUT_S = 10.0


def _free_port() -> int:
    """Return an OS-assigned free TCP port on localhost.

    Uses an ephemeral bind then closes the socket; a small TOCTOU window
    exists but is acceptable for a single test session.
    """
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("", 0))
        return sock.getsockname()[1]


def _wait_ready(url: str, timeout: float = _READY_TIMEOUT_S) -> None:
    """Poll the Streamlit health endpoint until it responds ``ok``.

    Args:
        url: Base URL (``http://localhost:<port>``).
        timeout: Maximum seconds to wait before raising.

    Raises:
        RuntimeError: If the server does not become healthy in time.
    """
    health = f"{url}/_stcore/health"
    deadline = time.monotonic() + timeout
    last_err: BaseException | None = None
    while time.monotonic() < deadline:
        try:
            with urllib.request.urlopen(health, timeout=2) as resp:  # noqa: S310
                if resp.status == 200:
                    return
        except (urllib.error.URLError, ConnectionError, OSError) as exc:
            last_err = exc
            # E2E infrastructure: exponential-style polling backoff for
            # real Streamlit subprocess readiness.  This is NOT test-
            # timing logic — it waits for an external OS process to bind
            # a TCP port and respond on HTTP.  A clock fixture (freezegun)
            # or asyncio.wait_for cannot substitute for waiting on a live
            # subprocess.  Exempt from Doc #9 §6.4 invariant 1.
            # Rationale: implementation_summary.md TASK-026 §Phase C-3.
            time.sleep(_READY_INTERVAL_S)
    msg = f"Streamlit did not become ready at {url} within {timeout}s: {last_err}"
    raise RuntimeError(msg)


@pytest.fixture(scope="session")
def streamlit_url() -> Iterator[str]:
    """Start a headless Streamlit server for E2E tests; yield its URL.

    The server runs the fixture app ``tests/ui/_test_app.py`` from the repo
    root so its file-resolution context matches production (both load page
    modules under ``src/pred17ator/ui/pages/``).  It is terminated
    deterministically at session teardown.
    """
    port = _free_port()
    url = f"http://localhost:{port}"
    proc = subprocess.Popen(  # noqa: S603 (trusted interpreter + argv)
        [
            sys.executable,
            "-m",
            "streamlit",
            "run",
            str(_TEST_APP),
            "--server.port",
            str(port),
            "--server.headless",
            "true",
            "--server.runOnSave",
            "false",
            "--browser.gatherUsageStats",
            "false",
        ],
        cwd=str(_REPO_ROOT),
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
    )
    try:
        _wait_ready(url)
        yield url
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=_TEARDOWN_TIMEOUT_S)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait()


@pytest.fixture()
def page() -> Iterator[Page]:
    """Yield a fresh Chromium page with a fully scoped Playwright lifecycle.

    Overrides ``pytest-playwright``'s ``page`` fixture so the Playwright
    event loop is started *and stopped* around this single test (function
    scope) rather than persisted session-wide.  This prevents the
    Playwright main-thread event loop from leaking into other tests that
    call ``asyncio.run()`` (see module docstring).
    """
    with sync_playwright() as pw:
        browser = pw.chromium.launch(headless=True)
        try:
            context = browser.new_context()
            try:
                pg = context.new_page()
                yield pg
            finally:
                context.close()
        finally:
            browser.close()

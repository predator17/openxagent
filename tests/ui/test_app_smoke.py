"""Smoke test: launch the REAL app.py and verify the home page renders.

This integration test closes the gap that let the ``KeyError:
'url_pathname'`` bug slip through:

    - The unit tests in ``tests/unit/ui/test_app.py`` mock ``st``
      entirely, so a broken ``st.page_link`` call was invisible.
    - The Playwright E2E tests in ``tests/ui/test_e2e_flow.py`` run a
      *fixture* app (``_test_app.py``) that imports page modules and
      calls ``render()`` directly — they never exercise the real entry
      point ``src/pred17ator/app.py`` or its navigation wiring.

This test launches the production entry point as a real Streamlit
subprocess and drives it with a headless browser.  **A plain HTTP
``GET /`` is insufficient** as a regression guard: Streamlit serves the
static bootstrap shell on the initial HTTP request and only executes
the script when a WebSocket (browser) connects, so the original
``KeyError`` never appears in the HTTP body.  Driving a browser is what
actually triggers the script run and surfaces the error (Streamlit
renders it inside a ``[data-testid='stException']`` element).

References:
    - Doc #5 §7 (Navigation), §18 (Streamlit Implementation Guidance)
    - Doc #9 §12 (Layer 6 E2E), §6.4 (time.sleep exemption)
    - TASK-026 Phase C-1/C-3
"""

from __future__ import annotations

from contextlib import contextmanager
from pathlib import Path
import socket
import subprocess
import sys
import time
from typing import TYPE_CHECKING
import urllib.error
import urllib.request

from playwright.sync_api import expect, sync_playwright
import pytest

if TYPE_CHECKING:
    from collections.abc import Iterator

_REPO_ROOT = Path(__file__).resolve().parents[2]
_APP = _REPO_ROOT / "src" / "pred17ator" / "app.py"

# Server readiness + rendering tuning (mirrors tests/ui/conftest.py).
_READY_TIMEOUT_S = 90.0
_READY_INTERVAL_S = 0.5
_TEARDOWN_TIMEOUT_S = 10.0
_SHELL_TIMEOUT_MS = 20_000
_CONTENT_TIMEOUT_MS = 15_000

# A heading that only the Home page's render() emits — proving the page
# actually executed via st.navigation().run() (and therefore the
# ``if __name__ == "__main__"`` guard fired).
_HOME_RENDERED_TEXT = "Active Runs"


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
            # E2E infrastructure: polling backoff for a real Streamlit
            # subprocess to bind a TCP port and serve HTTP.  This is NOT
            # test-timing logic — a clock fixture (freezegun) or
            # asyncio.wait_for cannot substitute for waiting on a live
            # subprocess.  Exempt from Doc #9 §6.4 invariant 1.
            # Rationale: implementation_summary.md TASK-026 §Phase C-3.
            time.sleep(_READY_INTERVAL_S)
    msg = f"Streamlit did not become ready at {url} within {timeout}s: {last_err}"
    raise RuntimeError(msg)


@contextmanager
def _start_app() -> Iterator[tuple[subprocess.Popen[bytes], str]]:
    """Start the real app.py headless; yield (proc, url); tear down after.

    Yields:
        A ``(subprocess.Popen, base_url)`` tuple.  The subprocess is
        terminated deterministically on exit.
    """
    port = _free_port()
    url = f"http://localhost:{port}"
    proc = subprocess.Popen(  # noqa: S603 (trusted interpreter + argv)
        [
            sys.executable,
            "-m",
            "streamlit",
            "run",
            str(_APP),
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
        yield proc, url
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=_TEARDOWN_TIMEOUT_S)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait()


@pytest.mark.ui
class TestAppSmoke:
    """Launch the real entry point and assert the home page renders."""

    def test_home_page_renders_without_exception(self) -> None:
        """The real app.py loads and the Home page renders cleanly.

        Asserts:
            - The server responds on the health endpoint.
            - Driving the page with a browser triggers the script run
              with NO Streamlit exception (the original ``KeyError``
              would surface here).
            - The Home page content renders, proving
              ``st.navigation().run()`` executed ``01_Home.py`` and its
              ``if __name__ == "__main__"`` guard fired.
        """
        with _start_app() as (_proc, url):
            self._assert_home_renders(url)

    @staticmethod
    def _assert_home_renders(url: str) -> None:
        """Open ``url`` in a browser and assert clean Home rendering.

        Uses a self-contained ``sync_playwright()`` context (function
        scope) so the Playwright event loop is closed at the end of the
        test and cannot leak into the rest of the suite — mirroring the
        pattern in ``tests/ui/conftest.py``'s ``page`` fixture.
        """
        with sync_playwright() as pw:
            browser = pw.chromium.launch(headless=True)
            try:
                context = browser.new_context()
                try:
                    page = context.new_page()
                    page.goto(url, wait_until="domcontentloaded")
                    page.wait_for_selector(
                        "[data-testid='stAppViewContainer']",
                        timeout=_SHELL_TIMEOUT_MS,
                    )

                    # The Home page heading only appears once the page
                    # script has run.  If app.py raises (e.g. the
                    # KeyError), this element never appears.
                    content = page.get_by_text(
                        _HOME_RENDERED_TEXT,
                        exact=False,
                    )
                    try:
                        expect(content.first).to_be_visible(
                            timeout=_CONTENT_TIMEOUT_MS,
                        )
                    except AssertionError:
                        exc = page.locator(
                            "[data-testid='stException']",
                        )
                        if exc.count() > 0:
                            detail = exc.first.inner_text()
                            raise AssertionError(
                                "app.py rendered a Streamlit exception "
                                "on the home page:\n" + detail,
                            ) from None
                        raise

                    # Final guard: no exception element may be present
                    # even when content rendered.
                    exc_count = page.locator(
                        "[data-testid='stException']",
                    ).count()
                    assert exc_count == 0, "Streamlit exception rendered on the home page"
                finally:
                    context.close()
            finally:
                browser.close()

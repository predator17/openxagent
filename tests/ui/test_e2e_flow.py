"""Playwright E2E acceptance tests for the pred17ator Streamlit UI (TASK-026).

Six browser-driven tests cover the four TASK-026 acceptance criteria plus
two supporting scenarios.  Each test navigates to the fixture app with a
``?scenario=`` query parameter that injects a deterministic GraphState
snapshot (KD-6), then asserts on the rendered DOM of the **real**
production page modules.

Acceptance criteria mapping:
    - AC-a → test_demand_renders_three_proposals
    - AC-b → test_approve_button_progresses_graph
    - AC-c → test_feedback_round_trips_to_user_feedback
    - AC-d → test_all_11_agent_icons_present
    - UI-S01-001 → test_home_empty_state_shows_cta
    - UI-S09-001 → test_cost_dashboard_warns_at_80pct

References:
    - Doc #5 §3-§7, §6.3 (components)
    - Doc #9 §12 (Layer 6 E2E)
    - TASK-026 Phase C-3
"""

from __future__ import annotations

from playwright.sync_api import Page, expect
import pytest

# All eleven front-of-house agent display names rendered in the Cockpit
# (Doc #5 §4.3).  The icons themselves are gated by the assets-coverage
# unit tests (tests/unit/ui/test_icons.py); this test gates their presence
# in the live UI.
_AGENT_DISPLAY_NAMES = [
    "Supervisor",
    "Scout",
    "Topic Selector",
    "Researcher",
    "Writer",
    "Visual Artist",
    "Editor",
    "Critic",
    "Safety",
    "Publisher",
    "Analyst",
]

# Generous timeouts: Streamlit renders client-side after a WebSocket
# handshake (1-4 s).  Per TASK-026 Risk table, UI tests use long timeouts.
_SHELL_TIMEOUT = 20_000
_CONTENT_TIMEOUT = 15_000


def _open_scenario(page: Page, url: str, scenario: str) -> None:
    """Navigate to the fixture app and wait for the Streamlit shell.

    Args:
        page: Playwright page fixture.
        url: Base URL of the Streamlit server.
        scenario: Scenario query parameter (``new_run``, ``review``, …).
    """
    page.goto(
        f"{url}/?scenario={scenario}",
        wait_until="domcontentloaded",
    )
    page.wait_for_selector(
        "[data-testid='stAppViewContainer']",
        timeout=_SHELL_TIMEOUT,
    )


@pytest.mark.ui
def test_demand_renders_three_proposals(page: Page, streamlit_url: str) -> None:
    """AC-a: Sending demand renders exactly three topic-proposal cards."""
    _open_scenario(page, streamlit_url, "new_run")

    # The TopicProposalGrid emits one st.columns(3) row → three columns.
    page.wait_for_selector("[data-testid='stColumn']", timeout=_CONTENT_TIMEOUT)
    columns = page.locator("[data-testid='stColumn']")
    expect(columns).to_have_count(3, timeout=_CONTENT_TIMEOUT)

    # Each card carries a cyan "Virality" pill (Doc #5 §6.3).
    virality = page.get_by_text("Virality", exact=False)
    expect(virality.first).to_be_visible(timeout=_CONTENT_TIMEOUT)
    assert virality.count() == 3, f"Expected 3 Virality pills, found {virality.count()}"

    # Each card has a "Choose" button (Doc #5 §6.3).
    choose = page.get_by_role("button", name="Choose")
    assert choose.count() == 3, f"Expected 3 Choose buttons, found {choose.count()}"


@pytest.mark.ui
def test_approve_button_progresses_graph(
    page: Page,
    streamlit_url: str,
) -> None:
    """AC-b: Clicking Approve advances graph state (human_approved)."""
    _open_scenario(page, streamlit_url, "review")

    approve = page.get_by_role("button", name="Approve")
    expect(approve).to_be_enabled(timeout=_CONTENT_TIMEOUT)
    approve.click()

    # The Approve on_click writes human_approved=True to session_state
    # (Doc #5 S-06).  The fixture app exposes this mutation for assertion.
    status = page.get_by_text(
        "E2E_STATUS: human_approved=True",
        exact=False,
    )
    expect(status).to_be_visible(timeout=_CONTENT_TIMEOUT)


@pytest.mark.ui
def test_feedback_round_trips_to_user_feedback(
    page: Page,
    streamlit_url: str,
) -> None:
    """AC-c: Feedback box round-trips text into a UserFeedback-shaped dict."""
    _open_scenario(page, streamlit_url, "review")

    feedback_area = page.locator(
        "[data-testid='stTextArea'] textarea",
    ).first
    expect(feedback_area).to_be_visible(timeout=_CONTENT_TIMEOUT)
    feedback_area.fill("Make the intro more engaging")

    submit = page.get_by_role("button", name="Submit Feedback")
    expect(submit).to_be_enabled(timeout=_CONTENT_TIMEOUT)
    submit.click()

    # The page stores {free_text, sentiment, section_targets} into
    # session_state["user_feedback"] (AC-c).  Assert the round-trip landed.
    status = page.get_by_text(
        "E2E_STATUS: user_feedback stored",
        exact=False,
    )
    expect(status).to_be_visible(timeout=_CONTENT_TIMEOUT)


@pytest.mark.ui
def test_all_11_agent_icons_present(page: Page, streamlit_url: str) -> None:
    """AC-d: All 11 front-of-house agents render in the Cockpit (CI gate).

    The agent-icon SVG assets themselves are gated by the
    assets-coverage unit tests (``test_icons.py``); this test gates their
    presence in the live UI by asserting every agent name renders inside
    an ``agent-card__name`` element.
    """
    _open_scenario(page, streamlit_url, "cockpit")

    cards = page.locator("span.agent-card__name")
    expect(cards).to_have_count(11, timeout=_CONTENT_TIMEOUT)

    missing: list[str] = []
    for name in _AGENT_DISPLAY_NAMES:
        card = page.locator("span.agent-card__name").filter(has_text=name)
        if card.count() == 0:
            missing.append(name)
    assert not missing, f"Agent cards missing from cockpit: {missing}"


@pytest.mark.ui
def test_home_empty_state_shows_cta(page: Page, streamlit_url: str) -> None:
    """UI-S01-001: Empty home state shows a "Start one" call-to-action."""
    _open_scenario(page, streamlit_url, "empty")

    cta = page.get_by_text("Start one", exact=False)
    expect(cta.first).to_be_visible(timeout=_CONTENT_TIMEOUT)


@pytest.mark.ui
def test_cost_dashboard_warns_at_80pct(page: Page, streamlit_url: str) -> None:
    """UI-S09-001: Cost at >=80% of cap shows an amber warning indicator."""
    _open_scenario(page, streamlit_url, "cost_warning")

    warning = page.get_by_text("Approaching budget cap", exact=False)
    expect(warning.first).to_be_visible(timeout=_CONTENT_TIMEOUT)
